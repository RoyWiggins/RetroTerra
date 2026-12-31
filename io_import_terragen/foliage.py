"""Foliage: trees, bushes and grass scattered over the terrain by rules like the ground cover's.

Each foliage layer has the ground cover's own rule (layer_coverage, 0x10026a20: Terragen's value
noise, a coverage, a variation, and height and slope limits with fuzz), worked out at every
point of the terrain mesh, times how much of the ground layers it grows on shows there (the
grass, say, and not the snow that lies over it).  That density is stored on the terrain as a
point attribute, and a geometry nodes modifier on a foliage object scatters the layer's plant
over it: so many plants per 100 square metres, out to a distance from the camera.

Terragen 0.9 has no foliage of its own, so there is nothing of the engine's to match here: the
plants are simple low-poly models made in code, lit by the scene's sun lamp (so they cast
shadows) and the engine's sky light, through the engine's haze.
"""
import math

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, StringProperty)

KINDS = [('CONIFER', 'Spruce', 'An alpine spruce: whorls of drooping boughs on a broad cone'),
         ('FIR', 'Fir', 'A subalpine fir: a narrow spire with level boughs'),
         ('DWARF_PINE', 'Dwarf pine', 'Krummholz: low crooked mountain pine, wider than tall'),
         ('BROADLEAF', 'Broadleaf tree', 'A tree with a round crown'),
         ('BUSH', 'Bush', 'A low rounded shrub'),
         ('GRASS', 'Grass tuft', 'A tuft of grass blades'),
         ('SIMPLE_CONIFER', 'Simple conifer', 'Stacked cones: the first, plainer conifer')]

# The defaults, chosen for alpine scenes like Terragen's GrassAndSnow: per 100 m2, metres.
# grows_on: ground layers whose names contain any of these words (comma separated); empty grows
# anywhere.  snow: how much of the snow on the ground around a plant lies on it.
DEFAULTS = [
    dict(name='Spruce', kind='CONIFER', density=3.0, height=20.0, height_var=0.4, coverage=0.6, variation=1.0,
         origin=(1234.0, 5678.0, 0.0), grows_on='grass', max_distance=0.0, colour=(0.026, 0.045, 0.034),
         slope_max_on=True, slope_max=1.3, slope_fuzz_max=0.2, snow=0.85),
    dict(name='Fir', kind='FIR', density=1.5, height=15.0, height_var=0.35, coverage=0.5,
         variation=1.0, origin=(8765.0, 4321.0, 0.0), grows_on='grass', max_distance=0.0, colour=(0.030, 0.050, 0.042),
         slope_max_on=True, slope_max=1.1, slope_fuzz_max=0.15, snow=0.85),
    dict(name='Dwarf pine', kind='DWARF_PINE', density=5.0, height=1.5, height_var=0.4, coverage=0.6, variation=1.0,
         origin=(3141.0, 2718.0, 0.0), grows_on='grass', max_distance=1200.0, colour=(0.035, 0.058, 0.030),
         slope_max_on=True, slope_max=1.6, slope_fuzz_max=0.2, snow=0.85),
    dict(name='Grass tufts', kind='GRASS', density=250.0, height=0.4, height_var=0.4, coverage=0.75, variation=1.0,
         origin=(1618.0, 1414.0, 0.0), grows_on='grass', max_distance=70.0, colour=(0.10, 0.13, 0.05), snow=0.45),
]
TRUNK = (0.10, 0.07, 0.045)
SHARE_LO, SHARE_HI = 0.25, 0.75   # how much of the ground layer must show for no plants, and for all
SNOW_WORDS = ('snow', 'ice', 'glacier')   # ground layers that count as snow for the snow on plants
PLANT_SHAPES = 12        # trees of each kind, each with its own outline
CROWN_BRIGHT = 1.0        # the detailed trees' needles over the colour of ours (matched by eye and measure)
CROWN_SNOW_UP = (0.1, 1.5)   # the detailed trees: 'up' for snow = a + b x how open the shoot is above
WATER_MARGIN = 0.3        # metres above the water a plant must stand
LEAN_DEG = 3.0            # plants lean up to this many degrees
INNER_SHADE = 0.3          # the colour at the trunk, inside the crown, over the colour at the tips
SNOW_COLOUR = (0.85, 0.86, 0.9)
SNOW_THRESHOLD = (1.3, 0.8)   # the upward tilt a bough's face needs for snow, with no snow on the ground and with all snow
SNOW_MAX = 0.65                 # at most this share of an upturned face is snow, so some dark always shows
SNOW_START = 0.08              # the share of snow on the ground below which the plants carry none
SNOW_NOISE = 0.9               # how patchy the snow on the boughs is
COLOUR_VAR = 0.25          # each plant's leaf colour varies by up to this share


# ------------------------------------------------------------------ the rule (numpy)
def noise_table():
    """The engine's 128 x 128 value-noise table (rand() after srand(1), less a half)."""
    import numpy as np
    st, t = 1, np.empty(0x4000, np.float32)
    for i in range(0x4000):
        st = (st * 214013 + 2531011) & 0xffffffff
        t[i] = np.float32(((st >> 16) & 0x7fff) * np.float32(1.0 / 32767.0)) - np.float32(0.5)
    return t.reshape(128, 128)


_TABLE = None


def value_fbm(gx, gy, origin, tsize, octaves):
    """The engine's coverage noise sum (value_fbm, 0x10020290) at grid coordinates gx, gy: the
    table smoothstep-interpolated, octaves of equal strength at (point / tsize) * 2^k plus the
    layer's origin, as build.py's engine_noise."""
    import numpy as np
    global _TABLE
    if _TABLE is None:
        _TABLE = noise_table()
    tb = _TABLE
    total = np.zeros_like(gx, dtype=np.float64)
    for k in range(octaves):
        f = 2.0 ** k
        uv = []
        for a, g in ((0, gx), (1, gy)):
            o = (math.floor(origin[a]) % 128) * f % 128 + (origin[a] - math.floor(origin[a])) * f
            uv.append(np.mod(g * (f / tsize) + o % 128.0, 128.0))
        u, v = uv
        iu, iv = np.floor(u).astype(int), np.floor(v).astype(int)
        fu, fv = u - iu, v - iv
        su, sv = fu * fu * (3 - 2 * fu), fv * fv * (3 - 2 * fv)
        i0, i1, j0, j1 = iu % 128, (iu + 1) % 128, iv % 128, (iv + 1) % 128
        a = tb[j0, i0] * (1 - su) + tb[j0, i1] * su
        b = tb[j1, i0] * (1 - su) + tb[j1, i1] * su
        total += a * (1 - sv) + b * sv
    return total


def _limits(on_lo, on_hi, lo, hi, flo, fhi, h):
    import numpy as np
    d = np.zeros_like(h)
    if on_lo:
        d += np.exp(-np.clip((h - lo) / max(flo, 1e-4), -5.0, 60.0))
    if on_hi:
        d += np.exp(-np.clip((hi - h) / max(fhi, 1e-4), -5.0, 60.0))
    return d


def coverage(L, gx, gy, alt, slope, tsize, octaves):
    """layer_coverage's sigmoid(4 (k n + 2 (1 + k) (COVR - limits - 0.5))) at the points, without
    the bumps (the plants stand on the terrain's own slope).  L: a dict, or an object, with
    coverage, variation, origin and alt / slope limits."""
    import numpy as np
    g = (lambda k, d=None: L.get(k, d)) if isinstance(L, dict) else (lambda k, d=None: getattr(L, k, d))
    k = max(float(g('variation', 1.0) or 0.0), 0.0)
    n = value_fbm(gx, gy, g('origin', (0.0, 0.0, 0.0)), tsize, octaves)
    th = np.full_like(gx, float(g('coverage', 0.5)), dtype=np.float64)
    alt_l, slope_l = g('alt'), g('slope')
    if alt_l is None:
        alt_l = (g('alt_min_on', False), g('alt_max_on', False), g('alt_min', 0.0), g('alt_max', 0.0),
                 g('alt_fuzz_min', 5.76), g('alt_fuzz_max', 5.76))
    if slope_l is None:
        slope_l = (g('slope_min_on', False), g('slope_max_on', False), g('slope_min', 1.0), g('slope_max', 2.0),
                   g('slope_fuzz_min', 0.36), g('slope_fuzz_max', 0.36))
    if alt_l:
        th = th - _limits(*alt_l, alt)
    if slope_l:
        th = th - _limits(*slope_l, slope)
    x = 4.0 * (k * n + 2.0 * (1.0 + k) * (th - 0.5))
    return 1.0 / (1.0 + np.exp(-np.clip(x, -60.0, 60.0)))


def ground_shares(layers, gx, gy, alt, slope, tsize, octaves):
    """How much of each ground cover layer shows at the points: the material mixes each layer
    over what is below it by its coverage (its parent's included), so layer j shows by
    cov_j times (1 - cov_i) for every later layer i."""
    import numpy as np
    covs = [np.ones_like(gx, dtype=np.float64)]
    for i, L in enumerate(layers):
        if i == 0:
            continue
        c = coverage(L, gx, gy, alt, slope, tsize, octaves)
        p = L.parent if not isinstance(L, dict) else L.get('parent', 0)
        if 0 < p < len(covs):
            c = c * covs[p]
        covs.append(c)
    shares = []
    for j in range(len(covs)):
        s = covs[j].copy()
        for i in range(j + 1, len(covs)):
            s *= 1.0 - covs[i]
        shares.append(s)
    return shares


def density(F, ground, gx, gy, alt, slope, tsize, octaves):
    """A foliage layer's density (0 to 1) at the points: its own coverage times the share of the
    ground layers it grows on.  ground: (names, shares)."""
    import numpy as np
    d = coverage(F, gx, gy, alt, slope, tsize, octaves)
    g = F.get('grows_on', '') if isinstance(F, dict) else F.grows_on
    words = [w.strip().lower() for w in (g or '').split(',') if w.strip()]
    if words and ground:
        names, shares = ground
        on = np.zeros_like(gx, dtype=np.float64)
        hit = False
        for nm, sh in zip(names, shares):
            if any(w in (nm or '').lower() for w in words):
                on += sh
                hit = True
        if hit:
            # plants need the layer to show clearly: none where it shows under a quarter, all
            # where it shows over three quarters (else bushes stand on snow over thin grass)
            t = np.clip((on - SHARE_LO) / (SHARE_HI - SHARE_LO), 0.0, 1.0)
            d = d * t * t * (3.0 - 2.0 * t)
    return d


def mesh_samples(me, scale, gradient=False):
    """Grid coordinates, height (grid units) and slope (rise over run) at the mesh's points;
    with gradient, the slope as (d/dx, d/dy) too."""
    import numpy as np
    n = len(me.vertices)
    co = np.empty(n * 3, np.float32); me.vertices.foreach_get('co', co); co = co.reshape(n, 3).astype(np.float64)
    nr = np.empty(n * 3, np.float32); me.vertices.foreach_get('normal', nr); nr = nr.reshape(n, 3).astype(np.float64)
    nz = np.where(np.abs(nr[:, 2]) < 1e-4, 1e-4, nr[:, 2])
    gx, gy = -nr[:, 0] / nz, -nr[:, 1] / nz
    slope = np.hypot(gx, gy)
    out = (co[:, 0] / scale, co[:, 1] / scale, co[:, 2] / scale, slope)
    return out + ((gx, gy),) if gradient else out


def store_densities(ter, foliage, ground_layers):
    """Work out each foliage layer's density on the terrain mesh and keep it as a point
    attribute named 'tg foliage <i>'."""
    import numpy as np
    me = ter.data
    scale = float(ter.get('terragen_scale', 1.0))
    tsize = float(ter.get('terragen_tsize', 256.0))
    gx, gy, alt, slope = mesh_samples(me, scale)
    step = float(ter.get('terragen_step', 1))
    octaves = max(1, int(math.floor(math.log2(4.0 * tsize / max(step, 1e-3)) + 0.01)) + 1)
    ground = None
    if ground_layers:
        ground = ([L.get('name', '') if isinstance(L, dict) else L.name for L in ground_layers],
                  ground_shares(ground_layers, gx, gy, alt, slope, tsize, octaves))
    def put(nm, d):
        a = me.attributes.get(nm)
        if a is None or a.domain != 'POINT' or a.data_type != 'FLOAT':
            if a is not None:
                me.attributes.remove(a)
            a = me.attributes.new(nm, 'FLOAT', 'POINT')
        a.data.foreach_set('value', d.astype(np.float32))

    for i, F in enumerate(foliage):
        put('tg foliage %d' % i, density(F, ground, gx, gy, alt, slope, tsize, octaves))
    # how much of the ground shows snow, for the snow on the plants
    snow = np.zeros_like(gx)
    if ground:
        for nm, sh in zip(*ground):
            if any(w in (nm or '').lower() for w in SNOW_WORDS):
                snow += sh
    put('tg snow', np.clip(snow, 0.0, 1.0))
    me.update()


# ------------------------------------------------------------------ plants (meshes)
def _mesh_from(name, parts, smooth=True):
    """A mesh from (verts, faces, material index[, depth per vertex]) parts.  depth, 0 at the
    trunk to 1 at the outside of the crown, is kept as the point attribute 'tg depth' for the
    material to darken the inside of the crown."""
    verts, faces, mats, depth = [], [], [], []
    for part in parts:
        vs, fs, mi = part[:3]
        dp = part[3] if len(part) > 3 else [1.0] * len(vs)
        o = len(verts)
        verts += vs
        depth += dp
        for f in fs:
            faces.append(tuple(o + i for i in f))
            mats.append(mi)
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.polygons.foreach_set('material_index', mats)
    me.polygons.foreach_set('use_smooth', [smooth] * len(faces))
    a = me.attributes.new('tg depth', 'FLOAT', 'POINT')
    a.data.foreach_set('value', depth)
    me.update()
    return me


# alpine conifers: (crown base, crown radius over height, whorls, branches per whorl, droop
# at the bottom and top in degrees, profile exponent: under 1 bulges, over 1 a spire)
CONIFER_SHAPES = {
    'CONIFER': (0.08, 0.21, 40, 7, 40.0, 12.0, 0.95),   # Norway spruce: drooping boughs, broad base
    'FIR': (0.12, 0.14, 38, 6, 22.0, 8.0, 1.1),         # subalpine fir: a narrow spire, level boughs
}


def _frond(base, az, length, droop, width, rnd, segs=4):
    """One bough: a ragged, drooping strip out from the trunk, arched along its middle, with
    side shoots that make its edge jagged.  Returns verts, faces and depth (0 in, 1 at the tip)."""
    vs, fs, dp = [], [], []
    ca, sa = math.cos(az), math.sin(az)
    px, py = -sa, ca                                   # across the bough
    bx, by, bz = base
    prev = None
    for k in range(segs + 1):
        t = k / segs
        r = length * t
        z = bz - length * t * math.sin(math.radians(droop)) * (0.4 + 0.6 * t)   # bends down more at the end
        z -= 0.04 * length * math.sin(math.pi * t) * rnd.random()
        w = width * (1.0 - 0.85 * t) * (0.7 + 0.6 * rnd.random()) if k < segs else 0.0
        if k % 2 == 1:
            w *= 1.35                                  # side shoots
        cx, cy = bx + ca * r, by + sa * r
        ridge = 0.25 * w
        row = [len(vs), len(vs) + 1, len(vs) + 2]
        vs += [(cx + px * w, cy + py * w, z - ridge), (cx, cy, z + ridge * 0.6), (cx - px * w, cy - py * w, z - ridge)]
        dp += [0.25 + 0.75 * t, 0.15 + 0.85 * t, 0.25 + 0.75 * t]
        if prev is not None:
            fs += [(prev[0], row[0], row[1], prev[1]), (prev[1], row[1], row[2], prev[2])]
        prev = row
    return vs, fs, dp


def conifer_mesh(kind, name, variant):
    """An alpine conifer 1 m tall: a thin trunk and whorls of ragged drooping boughs, shorter
    towards the top.  Each tree has its own outline, since a tree standing alone is seen by it:
    whorls of uneven size, gaps where branches died back, one side shorter (wind, a neighbour),
    some bare trunk below, and its own build (a cone, a narrow spire, a low skirt of boughs
    under a thin crown, or tattered) and top (a spike, broken, forked or bent)."""
    import random
    rnd = random.Random(variant * 104729 + 7)
    base, rad, nwh, nbr, droop0, droop1, ex = CONIFER_SHAPES.get(kind, CONIFER_SHAPES['CONIFER'])
    rad *= 0.8 + 0.4 * rnd.random()
    build = rnd.choice(['cone', 'cone', 'spire', 'skirt', 'tattered'])
    top = rnd.choice(['spike', 'spike', 'broken', 'fork', 'bent'])
    base = base * (0.6 + 0.8 * rnd.random()) + (0.12 if build in ('spire', 'tattered') else 0.0)
    crown_top = 0.985 if top != 'broken' else 0.78 + 0.12 * rnd.random()
    side_dir, side_amt = rnd.random() * 2 * math.pi, 0.15 + 0.35 * rnd.random()
    ph = [rnd.random() * 2 * math.pi for _ in range(3)]
    gap_p = 0.18 if build == 'tattered' else 0.07

    def width(t):
        """the crown's radius at t (0 at its base, 1 at the top), before each whorl's own jitter"""
        if build == 'spire':
            w = 0.62 * (1.0 - t) ** 0.55
        elif build == 'skirt':
            w = (1.0 - t) ** ex * (0.65 + 0.9 * max(0.0, 0.18 - t) / 0.18)
        else:
            w = (1.0 - t) ** ex
        # lumps up and down the tree: some stretches of boughs longer, some shorter
        w *= 1.0 + 0.22 * math.sin(7.0 * t + ph[0]) + 0.14 * math.sin(15.0 * t + ph[1])
        return rad * max(w, 0.0)

    trunk_r = 0.016 + 0.006 * rnd.random()
    parts = [(*_cone(trunk_r, 0.003, 0.0, crown_top if top == 'broken' else 0.97, 6, cap=False), 1, None)]
    parts[0] = (parts[0][0], parts[0][1], 1, [0.0] * len(parts[0][0]))
    lean = (0.03 * (rnd.random() - 0.5), 0.03 * (rnd.random() - 0.5))
    # a dark ragged core inside the boughs, so the crown does not show the sky through it
    nc = 10
    for ci in range(nc):
        t0, t1 = ci / nc, (ci + 1.6) / nc
        z0 = base + (crown_top - base) * t0
        z1 = min(crown_top + 0.01, base + (crown_top - base) * t1)
        rc = 0.55 * width(t0)
        if rc < 0.006:
            break
        vs, fs = _skirt(rc, z0, z1, 10, rnd)
        vs = [(x + lean[0] * t0, y + lean[1] * t0, z) for x, y, z in vs]
        parts.append((vs, fs, 0, [0.15] * (len(vs) - 2) + [0.3, 0.0]))
    for wi in range(nwh):
        t = (wi + 0.5 * rnd.random()) / nwh
        z = base + (crown_top - base) * t
        if rnd.random() < gap_p and 0.12 < t < 0.85:
            continue                                   # a gap where a whorl died back
        r = width(t) * (0.7 + 0.6 * rnd.random())
        if r < 0.008:
            continue
        droop = droop0 + (droop1 - droop0) * t
        off = rnd.random() * 2 * math.pi
        n = max(3, nbr - (1 if t > 0.7 else 0) + rnd.randint(-1, 1))
        cx, cy = lean[0] * t, lean[1] * t
        for b in range(n):
            az = off + 2 * math.pi * (b + 0.35 * rnd.random()) / n
            if build == 'tattered' and rnd.random() < 0.25:
                continue                               # a missing bough
            side = 1.0 - side_amt * 0.5 * (1.0 + math.cos(az - side_dir))
            L = r * side * (0.8 + 0.5 * rnd.random())
            vs, fs, dp = _frond((cx, cy, z), az, L, droop * (0.8 + 0.4 * rnd.random()), 0.55 * L + 0.008, rnd)
            parts.append((vs, fs, 0, dp))
    # the top
    tx, ty = lean[0], lean[1]
    if top == 'broken':
        # a dead snag above the last boughs
        vs, fs = _cone(0.006, 0.002, crown_top, crown_top + 0.06 + 0.05 * rnd.random(), 5)
        parts.append((vs, fs, 1, [0.0] * len(vs)))
    else:
        leaders = [(0.0, 0.0)]
        if top == 'fork':
            a = rnd.random() * 2 * math.pi
            leaders = [(0.035 * math.cos(a), 0.035 * math.sin(a)), (-0.03 * math.cos(a), -0.03 * math.sin(a))]
        elif top == 'bent':
            a = side_dir + math.pi
            leaders = [(0.05 * math.cos(a), 0.05 * math.sin(a))]
        for k, (lx, ly) in enumerate(leaders):
            z0 = 0.9 - 0.04 * k
            vs, fs = _skirt(0.02, z0, 1.0 - 0.06 * k, 6, rnd)
            vs = [(x + tx + lx * (z - z0) / (1.0 - z0), y + ty + ly * (z - z0) / (1.0 - z0), z) for x, y, z in vs]
            parts.append((vs, fs, 0, [1.0] * len(vs)))
    return _mesh_from(name, parts, smooth=False)


def dwarf_pine_mesh(name, variant):
    """Krummholz (dwarf mountain pine): several low crooked stems fanning out, each with tufts
    of needles, lying wider than tall."""
    import random
    rnd = random.Random(variant * 7121 + 3)
    parts = []
    for st in range(4 + variant % 3):
        az = rnd.random() * 2 * math.pi
        L = 0.6 + 0.5 * rnd.random()
        x1, y1 = L * math.cos(az), L * math.sin(az)
        h = 0.55 + 0.45 * rnd.random()
        for k in range(5):
            t = (k + 1) / 5.0
            cx, cy, cz = x1 * t, y1 * t, h * math.sin(math.pi * 0.5 * t) * (0.6 + 0.4 * rnd.random())
            if k % 2 == 1:
                # a dense clump of needles round the stem
                vs, fs = _blob(0.16 + 0.08 * rnd.random(), 0.0, 1.2, 1.2, 0.8, rings=4, segs=6, wobble=0.3,
                               seed=variant * 31 + st * 7 + k)
                parts.append(([(x + cx, y + cy, z + cz) for x, y, z in vs], fs, 0, [0.5] * len(vs)))
            for b in range(3):
                a2 = az + (rnd.random() - 0.5) * 2.2
                l2 = 0.22 + 0.18 * rnd.random()
                vs, fs, dp = _frond((cx, cy, cz), a2, l2, -20.0 + 40.0 * rnd.random(), 0.5 * l2, rnd, segs=3)
                parts.append((vs, fs, 0, dp))
    return _mesh_from(name, parts, smooth=False)


def _cone(r0, r1, z0, z1, n=8, cap=True):
    vs = [(r0 * math.cos(2 * math.pi * i / n), r0 * math.sin(2 * math.pi * i / n), z0) for i in range(n)]
    if r1 > 1e-6:
        vs += [(r1 * math.cos(2 * math.pi * i / n), r1 * math.sin(2 * math.pi * i / n), z1) for i in range(n)]
        fs = [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
        if cap:
            fs.append(tuple(range(n - 1, -1, -1)))
    else:
        vs.append((0.0, 0.0, z1))
        fs = [(i, (i + 1) % n, n) for i in range(n)]
        if cap:
            fs.append(tuple(range(n - 1, -1, -1)))
    return vs, fs


def _skirt(r, z0, z1, n, rnd):
    """One drooping tier of a conifer: a star of branch tips round a point, the tips lower than
    the notches between them, so it reads as boughs and not a smooth cone."""
    vs, fs = [], []
    for i in range(n):
        a = 2 * math.pi * (i + 0.3 * rnd.random()) / n
        k = r * (1.0 if i % 2 == 0 else 0.62) * (0.85 + 0.3 * rnd.random())
        dz = -0.05 * r / 0.3 if i % 2 == 0 else 0.03 * r / 0.3
        vs.append((k * math.cos(a), k * math.sin(a), z0 + dz))
    vs.append((0.0, 0.0, z1))
    vs.append((0.0, 0.0, z0 + 0.06))
    top, bot = n, n + 1
    for i in range(n):
        fs.append((i, (i + 1) % n, top))
        fs.append(((i + 1) % n, i, bot))
    return vs, fs


def _blob(r, cz, sx=1.0, sy=1.0, sz=1.0, rings=5, segs=8, wobble=0.12, seed=0):
    """A lumpy sphere: crown or bush."""
    import random
    rnd = random.Random(seed)
    vs = [(0.0, 0.0, cz - r * sz)]
    for j in range(1, rings):
        th = math.pi * j / rings
        for i in range(segs):
            ph = 2 * math.pi * i / segs + (0.5 * j)
            k = r * (1.0 + wobble * (rnd.random() * 2 - 1))
            vs.append((k * sx * math.sin(th) * math.cos(ph), k * sy * math.sin(th) * math.sin(ph), cz - k * sz * math.cos(th)))
    vs.append((0.0, 0.0, cz + r * sz))
    fs = [(0, 1 + (i + 1) % segs, 1 + i) for i in range(segs)]
    for j in range(rings - 2):
        a, b = 1 + j * segs, 1 + (j + 1) * segs
        fs += [(a + i, a + (i + 1) % segs, b + (i + 1) % segs, b + i) for i in range(segs)]
    top, last = len(vs) - 1, 1 + (rings - 2) * segs
    fs += [(last + i, last + (i + 1) % segs, top) for i in range(segs)]
    return vs, fs


def plant_mesh(kind, name, variant=0):
    """A plant 1 m tall (the modifier scales it); material 0 leaves, 1 trunk."""
    import random
    rnd = random.Random(variant * 7919 + 13)
    if kind in CONIFER_SHAPES:
        return conifer_mesh(kind, name, variant)
    if kind == 'DWARF_PINE':
        return dwarf_pine_mesh(name, variant)
    if kind == 'SIMPLE_CONIFER':
        parts = [(*_cone(0.03, 0.02, 0.0, 0.3, 6), 1)]
        tiers = 5 + variant % 3
        for t in range(tiers):
            z0 = 0.12 + 0.78 * t / tiers
            r0 = 0.30 * (1.0 - 0.8 * t / tiers) * (0.85 + 0.3 * rnd.random())
            parts.append((*_skirt(r0, z0, min(1.0, z0 + 0.32), 14, rnd), 0))
        return _mesh_from(name, parts)
    if kind == 'BROADLEAF':
        parts = [(*_cone(0.05, 0.03, 0.0, 0.5, 6), 1)]
        parts.append((*_blob(0.3, 0.66, 1.0 + 0.1 * rnd.random(), 1.0, 0.9, seed=variant), 0))
        parts.append((*_blob(0.2, 0.78, 0.9, 1.0, 0.9, seed=variant + 99), 0))
        # shift the second blob aside so the crowns are not round
        vs, fs, mi = parts[2]
        dx, dy = 0.12 * math.cos(variant), 0.12 * math.sin(variant)
        parts[2] = ([(x + dx, y + dy, z) for x, y, z in vs], fs, mi)
        return _mesh_from(name, parts)
    if kind == 'BUSH':
        return _mesh_from(name, [(*_blob(0.5, 0.45, 1.2, 1.0, 0.9, rings=4, segs=7, wobble=0.2, seed=variant), 0)])
    # grass: thin blades leaning out from the middle
    parts = []
    nb = 9
    for b in range(nb):
        a = 2 * math.pi * b / nb + rnd.random()
        lean = 0.15 + 0.25 * rnd.random()
        h = 0.7 + 0.3 * rnd.random()
        w = 0.025
        ca, sa = math.cos(a), math.sin(a)
        bx, by = 0.05 * ca, 0.05 * sa
        vs = [(bx - w * sa, by + w * ca, 0.0), (bx + w * sa, by - w * ca, 0.0), (bx + lean * ca, by + lean * sa, h)]
        parts.append((vs, [(0, 1, 2)], 0))
    return _mesh_from(name, parts)


# ------------------------------------------------------------------ materials
def plant_material(name, colour, s, hz, light_camera_only=True, snow=True, crown=False):
    """Leaves (or trunk) lit by the scene's sun lamp (Cycles, with shadows) plus the engine's sky
    light worked out in the shader, through the engine's haze, as the terrain.  crown: for the
    detailed trees (mtree_near.py): the needles shade by the crown's normal ('tg nrm') and the
    snow lies where nothing is above them ('tg exposed')."""
    from . import build
    m = build._new_material(name)
    T = build._Tree(m.node_tree)
    out = T.node('ShaderNodeOutputMaterial')
    rgb = T.node('ShaderNodeRGB')
    rgb.label = 'tg foliage colour'
    rgb.outputs[0].default_value = (*colour[:3], 1.0)
    # each plant a little lighter or darker, greener or yellower
    oi = T.node('ShaderNodeObjectInfo')
    hsv = T.node('ShaderNodeHueSaturation')
    T.link(rgb.outputs[0], hsv.inputs['Color'])
    T.link(T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', oi.outputs['Random'], 0.5), 0.06), 0.5), hsv.inputs['Hue'])
    rnd2 = T.node('ShaderNodeTexWhiteNoise')
    rnd2.noise_dimensions = '1D'
    T.link(oi.outputs['Random'], _in(rnd2, 'W'))
    T.link(T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', rnd2.outputs[0], 0.5), 2.0 * COLOUR_VAR), 1.0), hsv.inputs['Value'])
    colour_s = hsv.outputs[0]
    tc = T.node('ShaderNodeTexCoord')
    nz = T.node('ShaderNodeTexNoise')
    T.link(tc.outputs['Object'], nz.inputs['Vector'])
    _in(nz, 'Scale').default_value = 12.0
    _in(nz, 'Detail').default_value = 3.0
    mot = T.node('ShaderNodeVectorMath', operation='SCALE')
    T.link(colour_s, mot.inputs[0])
    T.link(T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', _out(nz, 'Fac'), 0.5), 1.2), 1.0), _in(mot, 'Scale'))
    colour_s = mot.outputs[0]
    # darker inside the crown, where the boughs shade each other: 'tg depth' runs from 0 at the
    # trunk to 1 at the tips
    dep = T.node('ShaderNodeAttribute'); dep.attribute_name = 'tg depth'
    dk = T.node('ShaderNodeVectorMath', operation='SCALE')
    T.link(colour_s, dk.inputs[0])
    T.link(T.math('ADD', T.math('MULTIPLY', T.math('POWER', T.math('MAXIMUM', _out(dep, 'Fac'), 0.0), 0.8), 1.0 - INNER_SHADE), INNER_SHADE),
           _in(dk, 'Scale'))
    colour_s = dk.outputs[0]
    crown_n = None
    if crown:
        cn = T.node('ShaderNodeAttribute'); cn.attribute_name = 'tg nrm'
        vt = T.node('ShaderNodeVectorTransform'); vt.vector_type = 'NORMAL'; vt.convert_from = 'OBJECT'; vt.convert_to = 'WORLD'
        T.link(cn.outputs['Vector'], vt.inputs[0])
        nn = T.node('ShaderNodeVectorMath', operation='NORMALIZE'); T.link(vt.outputs[0], nn.inputs[0])
        crown_n = nn.outputs[0]
        bright = T.node('ShaderNodeVectorMath', operation='SCALE'); T.link(colour_s, bright.inputs[0])
        _in(bright, 'Scale').default_value = CROWN_BRIGHT
        colour_s = bright.outputs[0]
    if snow:
        # snow on the boughs' upper sides, more and further down them the more snow lies on the
        # ground around the plant ('tg plant snow', from the scene's own snow layer)
        ps = T.node('ShaderNodeAttribute'); ps.attribute_type = 'INSTANCER'; ps.attribute_name = 'tg plant snow'
        amt = T.math('MINIMUM', T.math('MAXIMUM', _out(ps, 'Fac'), 0.0), 1.0)
        g2 = T.node('ShaderNodeNewGeometry')
        nsep = T.node('ShaderNodeSeparateXYZ'); T.link(g2.outputs['Normal'], nsep.inputs[0])
        nz2 = T.node('ShaderNodeTexNoise'); T.link(tc.outputs['Object'], nz2.inputs['Vector'])
        _in(nz2, 'Scale').default_value = 30.0
        if crown:
            # open to the sky stands in for a face turned up: snow in clumps on the boughs' tops
            ex = T.node('ShaderNodeAttribute'); ex.attribute_name = 'tg exposed'
            _in(nz2, 'Scale').default_value = 25.0
            up = T.math('ADD', T.math('ADD', CROWN_SNOW_UP[0], T.math('MULTIPLY', _out(ex, 'Fac'), CROWN_SNOW_UP[1])),
                        T.math('MULTIPLY', T.math('SUBTRACT', _out(nz2, 'Fac'), 0.5), SNOW_NOISE * 1.4))
        else:
            up = T.math('ADD', nsep.outputs[2], T.math('MULTIPLY', T.math('SUBTRACT', _out(nz2, 'Fac'), 0.5), SNOW_NOISE))
        thr = T.math('SUBTRACT', SNOW_THRESHOLD[0], T.math('MULTIPLY', amt, SNOW_THRESHOLD[0] - SNOW_THRESHOLD[1]))
        x = T.math('ADD', T.math('DIVIDE', T.math('SUBTRACT', up, thr), 0.2), 0.5, clamp=True)
        msk = T.math('MULTIPLY', T.math('MULTIPLY', x, x), T.math('SUBTRACT', 3.0, T.math('MULTIPLY', x, 2.0)))
        # on the outer boughs, not in the dark core
        xd = T.math('DIVIDE', T.math('SUBTRACT', _out(dep, 'Fac'), 0.35), 0.35, clamp=True)
        msk = T.math('MULTIPLY', msk, T.math('MULTIPLY', T.math('MULTIPLY', xd, xd), T.math('SUBTRACT', 3.0, T.math('MULTIPLY', xd, 2.0))))
        # less than lies on the ground around it, for contrast: none until a twelfth of the ground
        # shows snow, then rising to at most SNOW_MAX of each upturned face
        msk = T.math('MULTIPLY', msk, T.math('MULTIPLY', T.math('DIVIDE', T.math('SUBTRACT', amt, SNOW_START), 1.0 - SNOW_START, clamp=True), SNOW_MAX))
        colour_s = T.mix_rgb(msk, colour_s, SNOW_COLOUR)
    HZ = build._haze_nodes(T, hz) if hz and hz.get('engine') else None
    if HZ:
        colour_s = build.tint(T, colour_s, HZ)
    bsdf = T.node('ShaderNodeBsdfDiffuse')
    T.link(colour_s, bsdf.inputs['Color'])
    if crown_n is not None:
        T.link(crown_n, bsdf.inputs['Normal'])
    lit = bsdf.outputs[0]
    if s is not None and build.ANALYTIC_AMBIENT:
        geo = T.node('ShaderNodeNewGeometry')
        amb = build.ambient(T, s, colour_s, crown_n if crown_n is not None else geo.outputs['Normal'])
        if light_camera_only:
            mx = T.node('ShaderNodeMixShader')
            T.link(T.node('ShaderNodeLightPath').outputs['Is Diffuse Ray'], mx.inputs[0])
            T.link(amb, mx.inputs[1])
            amb = mx.outputs[0]
            cm = getattr(m, 'cycles', None)
            if cm is not None and hasattr(cm, 'emission_sampling'):
                cm.emission_sampling = 'NONE'
        add = T.node('ShaderNodeAddShader')
        T.link(lit, add.inputs[0]); T.link(amb, add.inputs[1])
        lit = add.outputs[0]
    T.link(build._hazed(T, lit, hz, HZ), out.inputs['Surface'])
    return m


def _in(node, name):
    for s in node.inputs:
        if s.name == name:
            return s
    return node.inputs[0]


# ------------------------------------------------------------------ the scattering (geometry nodes)
def _scatter_group():
    name = 'Terragen foliage scatter 5'
    ng = bpy.data.node_groups.get(name)
    if ng is not None:
        return ng
    ng = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    io = ng.interface
    io.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    for nm, kind in (('Terrain', 'NodeSocketObject'), ('Plants', 'NodeSocketCollection'),
                     ('Camera', 'NodeSocketObject'), ('Attribute', 'NodeSocketString'),
                     ('Per 100 m2', 'NodeSocketFloat'), ('Height', 'NodeSocketFloat'),
                     ('Height variation', 'NodeSocketFloat'), ('Max distance', 'NodeSocketFloat'),
                     ('Seed', 'NodeSocketInt'), ('Snow', 'NodeSocketFloat'),
                     ('Water', 'NodeSocketObject'), ('Water level', 'NodeSocketFloat'),
                     ('Near plants', 'NodeSocketCollection'), ('Near distance', 'NodeSocketFloat'),
                     ('Fine plants', 'NodeSocketCollection'), ('Fine distance', 'NodeSocketFloat')):
        io.new_socket(nm, in_out='INPUT', socket_type=kind)
    io.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = ng.nodes, ng.links
    gi = N.new('NodeGroupInput'); go = N.new('NodeGroupOutput')

    def mth(op, a, b):
        n = N.new('ShaderNodeMath'); n.operation = op
        for i, v in enumerate((a, b)):
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                L.new(v, n.inputs[i])
        return n.outputs[0]

    ter = N.new('GeometryNodeObjectInfo'); ter.transform_space = 'RELATIVE'
    L.new(gi.outputs['Terrain'], ter.inputs['Object'])
    cam = N.new('GeometryNodeObjectInfo'); cam.transform_space = 'RELATIVE'
    L.new(gi.outputs['Camera'], cam.inputs['Object'])
    att = N.new('GeometryNodeInputNamedAttribute'); att.data_type = 'FLOAT'
    L.new(gi.outputs['Attribute'], att.inputs['Name'])
    pos = N.new('GeometryNodeInputPosition')
    dist = N.new('ShaderNodeVectorMath'); dist.operation = 'DISTANCE'
    L.new(pos.outputs[0], dist.inputs[0]); L.new(cam.outputs['Location'], dist.inputs[1])
    # within the distance, or everywhere when it is 0
    near = mth('LESS_THAN', dist.outputs['Value'], gi.outputs['Max distance'])
    all_ = mth('LESS_THAN', gi.outputs['Max distance'], 0.001)
    keep = mth('MAXIMUM', near, all_)
    dens = mth('MULTIPLY', mth('MULTIPLY', _out(att, 'Attribute'), mth('DIVIDE', gi.outputs['Per 100 m2'], 100.0)), keep)
    dist_pts = N.new('GeometryNodeDistributePointsOnFaces')
    dist_pts.distribute_method = 'RANDOM'
    L.new(ter.outputs['Geometry'], dist_pts.inputs['Mesh'])
    L.new(dens, dist_pts.inputs['Density'])
    L.new(gi.outputs['Seed'], dist_pts.inputs['Seed'])
    col = N.new('GeometryNodeCollectionInfo')
    col.transform_space = 'ORIGINAL'
    L.new(gi.outputs['Plants'], col.inputs['Collection'])
    col.inputs['Separate Children'].default_value = True
    col.inputs['Reset Children'].default_value = True
    inst = N.new('GeometryNodeInstanceOnPoints')
    L.new(dist_pts.outputs['Points'], inst.inputs['Points'])
    L.new(col.outputs[0], inst.inputs['Instance'])
    inst.inputs['Pick Instance'].default_value = True
    ri = N.new('FunctionNodeRandomValue'); ri.data_type = 'INT'
    ri.inputs['Min'].default_value = 0
    _in_id(ri, 'Max_002', 'Max').default_value = 64
    L.new(gi.outputs['Seed'], ri.inputs['Seed'])
    L.new(_out(ri, 'Value', 'INT'), inst.inputs['Instance Index'])
    # turned at random about the vertical
    rz = N.new('FunctionNodeRandomValue'); rz.data_type = 'FLOAT'
    _in_id(rz, 'Min_001', 'Min').default_value = 0.0
    _in_id(rz, 'Max_001', 'Max').default_value = 2 * math.pi
    L.new(mth('ADD', gi.outputs['Seed'], 1.0), rz.inputs['Seed'])
    eul = N.new('ShaderNodeCombineXYZ')
    L.new(_out(rz, 'Value', 'FLOAT'), eul.inputs[2])
    # and leaning a few degrees, as trees on a slope do
    for ax, sd in ((0, 5.0), (1, 6.0)):
        rl = N.new('FunctionNodeRandomValue'); rl.data_type = 'FLOAT'
        _in_id(rl, 'Min_001', 'Min').default_value = -math.radians(LEAN_DEG)
        _in_id(rl, 'Max_001', 'Max').default_value = math.radians(LEAN_DEG)
        L.new(mth('ADD', gi.outputs['Seed'], sd), rl.inputs['Seed'])
        L.new(_out(rl, 'Value', 'FLOAT'), eul.inputs[ax])
    rot_in = inst.inputs['Rotation']
    if 'FunctionNodeEulerToRotation' in dir(bpy.types) or True:
        try:
            e2r = N.new('FunctionNodeEulerToRotation')
            L.new(eul.outputs[0], e2r.inputs[0])
            L.new(e2r.outputs[0], rot_in)
        except RuntimeError:
            L.new(eul.outputs[0], rot_in)
    # height times 1 +- the variation
    rs = N.new('FunctionNodeRandomValue'); rs.data_type = 'FLOAT'
    _in_id(rs, 'Min_001', 'Min').default_value = -1.0
    _in_id(rs, 'Max_001', 'Max').default_value = 1.0
    L.new(mth('ADD', gi.outputs['Seed'], 2.0), rs.inputs['Seed'])
    sc = mth('MULTIPLY', gi.outputs['Height'],
              mth('MAXIMUM', mth('ADD', 1.0, mth('MULTIPLY', _out(rs, 'Value', 'FLOAT'), gi.outputs['Height variation'])), 0.1))
    L.new(sc, inst.inputs['Scale'])
    # the snow on the ground where each plant stands, times the layer's Snow, for its material
    sat = N.new('GeometryNodeInputNamedAttribute'); sat.data_type = 'FLOAT'
    sat.inputs['Name'].default_value = 'tg snow'
    cap = N.new('GeometryNodeCaptureAttribute')
    try:
        cap.capture_items.new('FLOAT', 'snow')
    except (AttributeError, TypeError):
        cap.data_type = 'FLOAT'
    # nothing grows below the water, or right at its edge: the level the water was built at,
    # plus however far its object has been moved up or down since
    wat = N.new('GeometryNodeObjectInfo'); wat.transform_space = 'RELATIVE'
    L.new(gi.outputs['Water'], wat.inputs['Object'])
    wsep = N.new('ShaderNodeSeparateXYZ'); L.new(wat.outputs['Location'], wsep.inputs[0])
    psep = N.new('ShaderNodeSeparateXYZ'); L.new(N.new('GeometryNodeInputPosition').outputs[0], psep.inputs[0])
    wet = mth('LESS_THAN', psep.outputs[2], mth('ADD', mth('ADD', gi.outputs['Water level'], wsep.outputs[2]), WATER_MARGIN))
    dry = N.new('GeometryNodeDeleteGeometry'); dry.domain = 'POINT'
    L.new(dist_pts.outputs['Points'], dry.inputs['Geometry'])
    L.new(wet, dry.inputs['Selection'])
    L.new(dry.outputs[0], cap.inputs[0])
    L.new(_out(sat, 'Attribute'), cap.inputs[1])
    # within Near distance of the camera the plants come from Near plants (the detailed trees,
    # mtree_near.py), on the same points, turned and sized the same
    cd = N.new('ShaderNodeVectorMath'); cd.operation = 'DISTANCE'
    L.new(N.new('GeometryNodeInputPosition').outputs[0], cd.inputs[0]); L.new(cam.outputs['Location'], cd.inputs[1])
    isnear = mth('LESS_THAN', cd.outputs['Value'], gi.outputs['Near distance'])
    sep = N.new('GeometryNodeSeparateGeometry'); sep.domain = 'POINT'
    L.new(cap.outputs[0], sep.inputs['Geometry']); L.new(isnear, sep.inputs['Selection'])
    L.new(sep.outputs['Inverted'], inst.inputs['Points'])
    ncol = N.new('GeometryNodeCollectionInfo')
    ncol.transform_space = 'ORIGINAL'
    L.new(gi.outputs['Near plants'], ncol.inputs['Collection'])
    ncol.inputs['Separate Children'].default_value = True
    ncol.inputs['Reset Children'].default_value = True
    inst2 = N.new('GeometryNodeInstanceOnPoints')
    inst2.inputs['Pick Instance'].default_value = True
    # and nearer still, within Fine distance, from Fine plants (single needles)
    isfine = mth('LESS_THAN', cd.outputs['Value'], gi.outputs['Fine distance'])
    sep2 = N.new('GeometryNodeSeparateGeometry'); sep2.domain = 'POINT'
    L.new(sep.outputs['Selection'], sep2.inputs['Geometry']); L.new(isfine, sep2.inputs['Selection'])
    L.new(sep2.outputs['Inverted'], inst2.inputs['Points'])
    L.new(ncol.outputs[0], inst2.inputs['Instance'])
    fcol = N.new('GeometryNodeCollectionInfo')
    fcol.transform_space = 'ORIGINAL'
    L.new(gi.outputs['Fine plants'], fcol.inputs['Collection'])
    fcol.inputs['Separate Children'].default_value = True
    fcol.inputs['Reset Children'].default_value = True
    inst3 = N.new('GeometryNodeInstanceOnPoints')
    inst3.inputs['Pick Instance'].default_value = True
    L.new(sep2.outputs['Selection'], inst3.inputs['Points'])
    L.new(fcol.outputs[0], inst3.inputs['Instance'])
    for lk in list(L):
        if lk.to_node == inst and lk.to_socket.name not in ('Points', 'Instance'):
            L.new(lk.from_socket, inst2.inputs[lk.to_socket.name])
            L.new(lk.from_socket, inst3.inputs[lk.to_socket.name])
    both = N.new('GeometryNodeJoinGeometry')
    L.new(inst3.outputs[0], both.inputs[0]); L.new(inst2.outputs[0], both.inputs[0]); L.new(inst.outputs[0], both.inputs[0])
    st = N.new('GeometryNodeStoreNamedAttribute')
    st.data_type = 'FLOAT'; st.domain = 'INSTANCE'
    st.inputs['Name'].default_value = 'tg plant snow'
    L.new(both.outputs[0], st.inputs['Geometry'])
    L.new(mth('MULTIPLY', cap.outputs[1], gi.outputs['Snow']), _in_named(st, 'Value'))
    L.new(st.outputs[0], go.inputs[0])
    return ng


def _out(node, name, dtype=None):
    for s in node.outputs:
        if s.name == name and s.enabled and (dtype is None or s.type == dtype):
            return s
    for s in node.outputs:
        if s.name == name and (dtype is None or s.type == dtype):
            return s
    return node.outputs[0]


def _in_named(node, name):
    for s_ in node.inputs:
        if s_.name == name and s_.enabled:
            return s_
    return node.inputs[name]


def _in_id(node, ident, name):
    for s in node.inputs:
        if s.identifier == ident:
            return s
    for s in node.inputs:
        if s.name == name and s.enabled:
            return s
    return node.inputs[name]


def _set_input(mod, name, value):
    ng = mod.node_group
    for item in ng.interface.items_tree:
        if getattr(item, 'in_out', None) == 'INPUT' and item.name == name:
            props = getattr(mod, 'properties', None)
            if props is not None and hasattr(props, 'inputs'):       # Blender 5
                getattr(props.inputs, item.identifier).value = value
            else:
                mod[item.identifier] = value
            return


def _g(F, k, d=None):
    return F.get(k, d) if isinstance(F, dict) else getattr(F, k, d)


def grow(context, coll, ter, foliage, ground_layers, s, hz, camera=None, sun=None, water=None):
    """Make the foliage objects for the terrain object ter in collection coll.  foliage: dicts
    (DEFAULTS) or the panel's layers.  Returns the foliage objects."""
    from . import build, mtree_near
    store_densities(ter, foliage, ground_layers)
    ng = _scatter_group()
    trunk = plant_material('Terragen trunk', TRUNK, s, hz, build.LAND_LIGHT_CAMERA_ONLY, snow=False)
    made = []
    for i, F in enumerate(foliage):
        name = _g(F, 'name', 'Foliage %d' % i)
        kind = _g(F, 'kind', 'CONIFER')
        leaves = plant_material('Terragen ' + name, tuple(_g(F, 'colour', (0.1, 0.2, 0.05))), s, hz,
                                build.LAND_LIGHT_CAMERA_ONLY)
        pc = bpy.data.collections.new('Terragen plants: ' + name)
        for v in range(PLANT_SHAPES if kind in ('CONIFER', 'FIR', 'DWARF_PINE') else (3 if kind != 'GRASS' else 2)):
            me = plant_mesh(kind, '%s %d' % (name, v), v)
            me.materials.append(leaves)
            me.materials.append(trunk)
            ob = bpy.data.objects.new('%s %d' % (name, v), me)
            pc.objects.link(ob)
        near_pc = None
        near_d = float(getattr(context.scene, 'terragen_near_trees', mtree_near.NEAR_DISTANCE))
        if kind in mtree_near.SPECS and near_d > 0 and mtree_near.available():
            nleaves = plant_material('Terragen near ' + name, tuple(_g(F, 'colour', (0.1, 0.2, 0.05))), s, hz,
                                     build.LAND_LIGHT_CAMERA_ONLY, crown=True)
            near_pc = bpy.data.collections.new('Terragen near plants: ' + name)
            fine_pc = bpy.data.collections.new('Terragen fine plants: ' + name)
            for pc_, style, nv, lab in ((near_pc, 'comb', mtree_near.VARIANTS, 'Near'),
                                        (fine_pc, 'needles', mtree_near.FINE_VARIANTS, 'Fine')):
                for v in range(nv):
                    me = mtree_near.tree_mesh(kind, '%s %s %d' % (lab, name, v), v, style)
                    me.materials.append(nleaves)
                    me.materials.append(trunk)
                    pc_.objects.link(bpy.data.objects.new('%s %s %d' % (lab, name, v), me))
        fme = bpy.data.meshes.new(name + ' foliage')
        fob = bpy.data.objects.new(coll.name + ' ' + name, fme)
        coll.objects.link(fob)
        mod = fob.modifiers.new('Foliage', 'NODES')
        mod.node_group = ng
        _set_input(mod, 'Terrain', ter)
        _set_input(mod, 'Plants', pc)
        if camera is not None:
            _set_input(mod, 'Camera', camera)
        _set_input(mod, 'Attribute', 'tg foliage %d' % i)
        _set_input(mod, 'Per 100 m2', float(_g(F, 'density', 1.0)))
        _set_input(mod, 'Height', float(_g(F, 'height', 1.0)))
        _set_input(mod, 'Height variation', float(_g(F, 'height_var', 0.3)))
        _set_input(mod, 'Max distance', float(_g(F, 'max_distance', 0.0)))
        _set_input(mod, 'Seed', 17 + 31 * i)
        _set_input(mod, 'Snow', float(_g(F, 'snow', 1.0)))
        if near_pc is not None:
            _set_input(mod, 'Near plants', near_pc)
            _set_input(mod, 'Near distance', near_d)
            _set_input(mod, 'Fine plants', fine_pc)
            _set_input(mod, 'Fine distance', float(getattr(context.scene, 'terragen_fine_trees', mtree_near.FINE_DISTANCE)))
            fob['terragen_near_plants'] = near_pc.name
        if water is not None:
            _set_input(mod, 'Water', water)
            _set_input(mod, 'Water level', float(s['water_level']))
        else:
            _set_input(mod, 'Water level', -1e9)
        fob['terragen_foliage_index'] = i
        fob['terragen_plants'] = pc.name
        made.append(fob)
    ter['terragen_foliage'] = [_g(F, 'name', '') for F in foliage]
    return made


# ------------------------------------------------------------------ the panel
def _foliage_objects(scene):
    for ob in scene.objects:
        if 'terragen_foliage_index' in ob:
            yield ob


def _live_mod(key, sock):
    def upd(self, context):
        sc = context.scene
        i = list(sc.terragen_foliage).index(self) if self in list(sc.terragen_foliage) else -1
        for ob in _foliage_objects(sc):
            if ob['terragen_foliage_index'] == i:
                for m in ob.modifiers:
                    if m.type == 'NODES':
                        _set_input(m, sock, float(getattr(self, key)))
                ob.update_tag()
    return upd


def _live_rule(self, context):
    sc = context.scene
    ter = _terrain(sc)
    if ter is None or 'terragen_foliage' not in ter:
        return
    try:
        store_densities(ter, list(sc.terragen_foliage), _ground_layers(ter))
    except Exception as e:                    # keep the panel usable
        print('Terragen foliage:', e)
        return
    for ob in _foliage_objects(sc):
        ob.update_tag()


def _live_colour(self, context):
    sc = context.scene
    i = list(sc.terragen_foliage).index(self) if self in list(sc.terragen_foliage) else -1
    for ob in _foliage_objects(sc):
        if ob['terragen_foliage_index'] == i:
            pc = bpy.data.collections.get(ob.get('terragen_plants', ''))
            for p in (pc.objects if pc else ()):
                m = p.data.materials[0] if p.data.materials else None
                if m and m.node_tree:
                    for n in m.node_tree.nodes:
                        if n.label == 'tg foliage colour':
                            n.outputs[0].default_value = (*self.colour, 1.0)


def _terrain(scene):
    for ob in scene.objects:
        if 'terragen_foliage' in ob:
            return ob
    return None


def _ground_layers(ter):
    import json
    try:
        return json.loads(ter.get('terragen_layers_json', '[]'))
    except ValueError:
        return []


class TerragenFoliageLayer(bpy.types.PropertyGroup):
    name: StringProperty(name='Name', default='Plants')
    kind: EnumProperty(name='Plant', items=KINDS, default='CONIFER',
                       description='Which plant to scatter (changes with Rebuild)')
    density: FloatProperty(name='Per 100 m²', default=3.0, min=0.0, soft_max=1000.0, update=_live_mod('density', 'Per 100 m2'),
                           description='Plants per 100 square metres where the layer fully covers')
    height: FloatProperty(name='Height', default=10.0, min=0.01, soft_max=60.0, unit='LENGTH',
                          update=_live_mod('height', 'Height'), description="The plants' height, metres")
    height_var: FloatProperty(name='Height variation', default=0.3, min=0.0, max=0.9,
                              update=_live_mod('height_var', 'Height variation'),
                              description='How much the height varies from plant to plant, as a share')
    max_distance: FloatProperty(name='Out to', default=0.0, min=0.0, soft_max=5000.0, unit='LENGTH',
                                update=_live_mod('max_distance', 'Max distance'),
                                description='Only within this distance of the camera, metres (0: everywhere)')
    colour: FloatVectorProperty(name='Colour', subtype='COLOR', size=3, min=0.0, max=1.0, default=(0.08, 0.15, 0.05),
                                update=_live_colour)
    snow: FloatProperty(name='Snow', default=0.85, min=0.0, soft_max=2.0, update=_live_mod('snow', 'Snow'),
                        description='How much of the snow on the ground around a plant lies on it '
                                    '(from the ground cover layers named snow, ice or glacier)')
    grows_on: StringProperty(name='Grows on', default='grass', update=_live_rule,
                             description='Ground cover layers it grows on: words in their names, comma separated '
                                         '(empty: anywhere). It grows only where those layers show')
    coverage: FloatProperty(name='Coverage', default=0.5, min=0.0, max=1.0, update=_live_rule,
                            description='How much of the ground it covers, as the ground cover layers')
    variation: FloatProperty(name='Variation', default=1.0, min=0.0, soft_max=4.0, update=_live_rule,
                             description='Strength of the coverage noise: high gives sharp-edged woods and clearings')
    origin: FloatVectorProperty(name='Noise origin', size=3, default=(0.0, 0.0, 0.0), update=_live_rule,
                                description='Where its coverage noise starts: moves the woods and clearings')
    alt_min_on: BoolProperty(name='Minimum height', default=False, update=_live_rule)
    alt_max_on: BoolProperty(name='Maximum height', default=False, update=_live_rule)
    alt_min: FloatProperty(name='Minimum', default=0.0, update=_live_rule, description='Lowest height, grid points')
    alt_max: FloatProperty(name='Maximum', default=20.0, update=_live_rule, description='Highest height, grid points')
    alt_fuzz_min: FloatProperty(name='Fuzz below', default=2.0, min=0.0, update=_live_rule)
    alt_fuzz_max: FloatProperty(name='Fuzz above', default=2.0, min=0.0, update=_live_rule)
    slope_min_on: BoolProperty(name='Minimum slope', default=False, update=_live_rule)
    slope_max_on: BoolProperty(name='Maximum slope', default=False, update=_live_rule)
    slope_min: FloatProperty(name='Minimum', default=0.0, min=0.0, update=_live_rule,
                             description='Gentlest slope, rise over run (1 is 45 degrees)')
    slope_max: FloatProperty(name='Maximum', default=0.7, min=0.0, update=_live_rule,
                             description='Steepest slope, rise over run')
    slope_fuzz_min: FloatProperty(name='Fuzz below', default=0.15, min=0.0, update=_live_rule)
    slope_fuzz_max: FloatProperty(name='Fuzz above', default=0.15, min=0.0, update=_live_rule)


def fill_defaults(scene):
    scene.terragen_foliage.clear()
    for D in DEFAULTS:
        f = scene.terragen_foliage.add()
        for k, v in D.items():
            setattr(f, k, v)
    scene.terragen_foliage_index = 0


def layers_for_build(scene):
    """The panel's foliage layers, or the defaults when the list is empty."""
    if len(scene.terragen_foliage):
        return [{p.identifier: (tuple(getattr(f, p.identifier)) if getattr(p, 'is_array', False) else getattr(f, p.identifier))
                 for p in f.bl_rna.properties if p.identifier not in ('rna_type',)} for f in scene.terragen_foliage]
    return [dict(D) for D in DEFAULTS]


class TERRAGEN_OT_foliage_defaults(bpy.types.Operator):
    """Fill the foliage list with the default trees, bushes and grass"""
    bl_idname = 'terragen.foliage_defaults'
    bl_label = 'Default Foliage'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        fill_defaults(context.scene)
        _live_rule(context.scene.terragen_foliage[0], context) if len(context.scene.terragen_foliage) else None
        return {'FINISHED'}


class TERRAGEN_OT_foliage_add(bpy.types.Operator):
    """Add a foliage layer"""
    bl_idname = 'terragen.foliage_add'
    bl_label = 'Add Foliage Layer'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        f = context.scene.terragen_foliage.add()
        f.name = 'Plants %d' % len(context.scene.terragen_foliage)
        context.scene.terragen_foliage_index = len(context.scene.terragen_foliage) - 1
        return {'FINISHED'}


class TERRAGEN_OT_foliage_remove(bpy.types.Operator):
    """Remove the selected foliage layer (takes effect with Rebuild)"""
    bl_idname = 'terragen.foliage_remove'
    bl_label = 'Remove Foliage Layer'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sc = context.scene
        if 0 <= sc.terragen_foliage_index < len(sc.terragen_foliage):
            sc.terragen_foliage.remove(sc.terragen_foliage_index)
            sc.terragen_foliage_index = max(0, sc.terragen_foliage_index - 1)
        return {'FINISHED'}


class TERRAGEN_UL_foliage(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, 'colour', text='')
        row.label(text='%s  (%s)' % (item.name, dict((k, n) for k, n, _ in KINDS)[item.kind]))


def _near_update(self, context):
    for ob in _foliage_objects(context.scene):
        for m in ob.modifiers:
            if m.type == 'NODES' and 'terragen_near_plants' in ob:
                _set_input(m, 'Near distance', float(self.terragen_near_trees))
                _set_input(m, 'Fine distance', float(self.terragen_fine_trees))
        ob.update_tag()


class VIEW3D_PT_terragen_foliage(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Terragen'
    bl_label = 'Foliage'

    def draw(self, context):
        sc = context.scene
        lay = self.layout
        lay.operator('terragen.foliage_defaults', icon='OUTLINER_OB_POINTCLOUD')
        from . import mtree_near
        if mtree_near.available():
            lay.prop(sc, 'terragen_near_trees')
            lay.prop(sc, 'terragen_fine_trees')
        else:
            lay.label(text='Install Modular Tree for detailed near trees', icon='INFO')
        row = lay.row()
        row.template_list('TERRAGEN_UL_foliage', '', sc, 'terragen_foliage', sc, 'terragen_foliage_index', rows=4)
        col = row.column(align=True)
        col.operator('terragen.foliage_add', text='', icon='ADD')
        col.operator('terragen.foliage_remove', text='', icon='REMOVE')
        fl = sc.terragen_foliage
        i = sc.terragen_foliage_index
        if 0 <= i < len(fl):
            f = fl[i]
            lay.use_property_split = True
            lay.use_property_decorate = False
            col = lay.column()
            for k in ('name', 'kind', 'colour', 'snow', 'density', 'height', 'height_var', 'max_distance', 'grows_on',
                      'coverage', 'variation'):
                col.prop(f, k)
            box = lay.box().column()
            box.label(text='Height (grid points)')
            box.prop(f, 'alt_min_on')
            sub = box.column(); sub.active = f.alt_min_on
            sub.prop(f, 'alt_min'); sub.prop(f, 'alt_fuzz_min')
            box.prop(f, 'alt_max_on')
            sub = box.column(); sub.active = f.alt_max_on
            sub.prop(f, 'alt_max'); sub.prop(f, 'alt_fuzz_max')
            box = lay.box().column()
            box.label(text='Slope (rise over run)')
            box.prop(f, 'slope_min_on')
            sub = box.column(); sub.active = f.slope_min_on
            sub.prop(f, 'slope_min'); sub.prop(f, 'slope_fuzz_min')
            box.prop(f, 'slope_max_on')
            sub = box.column(); sub.active = f.slope_max_on
            sub.prop(f, 'slope_max'); sub.prop(f, 'slope_fuzz_max')
            lay.prop(f, 'origin')
        lay.use_property_split = False
        lay.separator()
        lay.label(text='Turn on Foliage when importing or adding a landscape.')
        lay.label(text='Changes show at once; new layers and plants with Rebuild.')
        lay.operator('terragen.cover_rebuild', icon='FILE_REFRESH')


CLASSES = (TerragenFoliageLayer, TERRAGEN_OT_foliage_defaults, TERRAGEN_OT_foliage_add, TERRAGEN_OT_foliage_remove,
           TERRAGEN_UL_foliage, VIEW3D_PT_terragen_foliage)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.terragen_foliage = CollectionProperty(type=TerragenFoliageLayer)
    bpy.types.Scene.terragen_foliage_index = IntProperty(default=0)
    bpy.types.Scene.terragen_near_trees = FloatProperty(
        name='Detailed trees within', default=400.0, min=0.0, soft_max=500.0, unit='LENGTH', update=_near_update,
        description='Spruce and fir closer than this to the camera are grown in detail with Modular Tree, '
                    'when that extension is installed (0: never)')
    bpy.types.Scene.terragen_fine_trees = FloatProperty(
        name='Single needles within', default=30.0, min=0.0, soft_max=200.0, unit='LENGTH', update=_near_update,
        description='Of the detailed trees, those closer than this have single needles (0: never)')


def unregister():
    del bpy.types.Scene.terragen_fine_trees
    del bpy.types.Scene.terragen_near_trees
    del bpy.types.Scene.terragen_foliage_index
    del bpy.types.Scene.terragen_foliage
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
