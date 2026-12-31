"""Detailed conifers for the trees nearest the camera, grown with Modular Tree.

Modular Tree (https://extensions.blender.org/add-ons/modular-tree/) is a Blender extension that
grows trees from branching rules.  Its core library, m_tree (MIT licence, a compiled module that
the extension installs), grows the trunk and branches; this module asks it for alpine spruce and
fir, meshes the trunk and boughs coarsely, and clothes the finest twigs with its own needle
shoots.  The shoots carry what this add-on's plant material reads: 'tg depth' (0 at the trunk,
1 at the edge of the crown), 'tg nrm' (the crown's own normal, so the shoots shade like the
crown's surface rather than like loose cards) and 'tg exposed' (1 where nothing lies above a
shoot, so the snow settles in clumps on the tops of the boughs).

When m_tree is missing (Modular Tree isn't installed) available() is False and every tree is
this add-on's own.  The trees are 1 m tall like the others (the scatter scales them); material
0 is the needles, 1 the trunk.
"""
import math

import bpy

# (height m, trunk radius, bough length, boughs per metre, their angle from the trunk, gravity,
#  shoot-bearing twigs: length and density of the second and third orders)
SPECS = {
    'CONIFER': dict(height=20.0, trunk_r=0.35, b_len=3.6, b_density=2.5, b_angle=95.0, b_grav=9.0,
                    s_len=1.6, s_density=7.0, t_len=0.5, t_density=6.0, shoots=60000, shoot_len=0.28),
    'FIR': dict(height=16.0, trunk_r=0.28, b_len=2.4, b_density=2.8, b_angle=88.0, b_grav=5.0,
                s_len=1.2, s_density=7.0, t_len=0.4, t_density=6.0, shoots=44000, shoot_len=0.24),
}
EXPOSE_WINDOW = 0.8          # metres above a shoot in which other shoots shade it from the snow
EXPOSE_SOFT = 2.0            # the rank's power: higher, fewer shoots count as open
COMB_TEETH = 5                # needle teeth down each side of a spray
NEEDLE_ROWS = 7               # rows of four needles along a shoot, for the nearest trees
FINE_SHOOTS = 2.0             # shoots on the nearest trees, times the others'
FINE_DISTANCE = 30.0          # metres from the camera within which trees get single needles
CROSS_DEG = 40.0             # the second card of each shoot, turned this far about it from the first
FINE_VARIANTS = 1            # of those with single needles
VARIANTS = 3                 # detailed trees of each kind
RADIAL = 5                   # sides of the boughs' tubes
TWIG_DEPTH = 3               # branch orders from here on are left to the shoots
NEAR_DISTANCE = 400.0        # metres from the camera within which the detailed trees stand


def available():
    try:
        from m_tree import m_tree  # noqa: F401
        return True
    except ImportError:
        return False


def _branch(M, seed, start, end, length, density, angle, grav, stiff, up, flat, split_p, split_a,
            crown=None, rnd=0.4, radius=0.4, res=3, brk=0.0):
    def prop(v):
        return M.PropertyWrapper(M.ConstantProperty(float(v)))
    b = M.BranchFunction()
    b.seed = seed
    b.distribution.start, b.distribution.end, b.distribution.density = start, end, density
    b.distribution.phillotaxis = 137.5
    b.length, b.start_angle, b.randomness, b.start_radius = prop(length), prop(angle), prop(rnd), prop(radius)
    b.gravity.strength, b.gravity.stiffness, b.gravity.up_attraction = grav, stiff, up
    b.flatness = flat
    b.split.probability, b.split.angle, b.split.radius = split_p, split_a, 0.8
    b.break_chance = brk
    b.resolution = res
    if crown:
        b.crown.shape = getattr(M.CrownShape, crown)
    return b


def _skeleton(kind, variant):
    """the tree's trunk and branches as m_tree's mesh: vertices, quads and per-vertex radius,
    direction and branch order"""
    import numpy as np
    from m_tree import m_tree as M
    p = SPECS[kind]
    seed = 1000 * (1 if kind == 'FIR' else 0) + 37 * variant + 5
    tree = M.Tree()
    tr = M.TrunkFunction()
    tr.seed = seed
    tr.length, tr.start_radius, tr.end_radius = p['height'], p['trunk_r'], 0.03
    tr.shape, tr.up_attraction, tr.randomness, tr.resolution = 0.8, 0.7, 0.1, 3
    b1 = _branch(M, seed + 1, 0.08, 0.98, p['b_len'], p['b_density'], p['b_angle'], p['b_grav'], 0.15, 0.05, 0.3,
                 0.1, 20, crown='Conical', rnd=0.35, radius=0.25, res=2, brk=0.03)
    b2 = _branch(M, seed + 2, 0.05, 0.98, p['s_len'], p['s_density'], 60, 12.0, 0.1, 0.0, 0.85, 0.2, 25,
                 rnd=0.5, radius=0.5, res=2)
    b3 = _branch(M, seed + 3, 0.05, 1.0, p['t_len'], p['t_density'], 50, 8.0, 0.1, 0.0, 0.9, 0.0, 20,
                 rnd=0.6, radius=0.5, res=1)
    b2.add_child(b3)
    b1.add_child(b2)
    tr.add_child(b1)
    tree.set_trunk_function(tr)
    tree.execute_functions()
    mesher = M.ManifoldMesher()
    mesher.radial_n_points = RADIAL
    mesher.smooth_iterations = 1
    cm = mesher.mesh_tree(tree)
    v = np.asarray(cm.get_vertices(), dtype=np.float64).reshape(-1, 3)
    f = np.asarray(cm.get_polygons(), dtype=np.int64).reshape(-1, 4)[:, ::-1]
    r = np.asarray(cm.get_float_attribute('radius'))
    d = np.asarray(cm.get_vector3_attribute('direction')).reshape(-1, 3)
    h = np.asarray(cm.get_float_attribute('hierarchy_depth'))
    return p, v, f, r, d, h


def shoot_template(style):
    """A shoot's points (along 0-1 of its length, across and up in its widths), quads,
    triangles and how much of the shoot plane's flatness each point takes for the snow.
    'card': two crossed diamonds (the lightest); 'comb': a flat spray, a narrow twig with
    saw teeth of needles down each side; 'needles': the twig and single needles all round it,
    for the trees right by the camera."""
    import numpy as np
    vs, qs, ts, up = [], [], [], []
    if style == 'card':
        for k, ang in enumerate((0.0, math.radians(CROSS_DEG))):
            c, s_ = math.cos(ang), math.sin(ang)
            o = len(vs)
            for t, w in ((0, -0.25), (0, 0.25), (0.45, 1.0 if k == 0 else 0.8), (1.0, 0.0), (0.45, -(1.0 if k == 0 else 0.8))):
                vs.append((t, w * c, w * s_)); up.append(c)
            qs.append((o, o + 1, o + 2, o + 4)); ts.append((o + 4, o + 2, o + 3))
    elif style == 'comb':
        K = COMB_TEETH
        for j in range(K + 1):
            t = j / K
            w0 = 0.07 * (1 - 0.6 * t)
            vs += [(t, -w0, 0.0), (t, w0, 0.0)]; up += [1.0, 1.0]
        for j in range(K):
            a, b = 2 * j, 2 * j + 2
            qs.append((a, a + 1, b + 1, b))
            t = (j + 0.75) / K
            reach = 0.35 + 0.75 * (1 - j / K)
            for sgn, e0, e1 in ((-1, a, b), (1, a + 1, b + 1)):
                vs.append((t + 0.35 / K, sgn * reach, -0.12 * reach)); up.append(0.9)
                ts.append((e0, e1, len(vs) - 1) if sgn > 0 else (e1, e0, len(vs) - 1))
    else:
        # a thin twig and needles: rows along it, four needles a row, pointing forward and out
        vs += [(0.0, -0.025, 0.0), (0.0, 0.025, 0.0), (1.0, 0.012, 0.0), (1.0, -0.012, 0.0)]; up += [1.0] * 4
        qs.append((0, 1, 2, 3))
        M = NEEDLE_ROWS
        for m in range(M):
            t = 0.06 + 0.9 * m / (M - 1)
            reach = 0.8 + 0.6 * (1 - t)
            for az in (-70, 70, -20, 20):
                ca, sa = math.cos(math.radians(az)), math.sin(math.radians(az))
                dx, dy, dz = 0.35, ca * reach * (1 if az > 0 else -1) * 0 + (reach if az > 0 else -reach) * abs(ca), sa * reach * 0.6 + 0.0
                # base on the twig, tip forward and out; width a small fraction of the shoot's
                e = 0.018
                b = (t, 0.0, 0.0)
                tip = (t + dx * reach * 0.4, dy, abs(dz) * (1 if abs(az) < 45 else 0.3))
                o = len(vs)
                vs += [(b[0], b[1] - e, b[2]), (b[0], b[1] + e, b[2]), (tip[0], tip[1] + e * 0.3, tip[2]), (tip[0], tip[1] - e * 0.3, tip[2])]
                up += [0.8] * 4
                qs.append((o, o + 1, o + 2, o + 3))
    return (np.array(vs, float), np.array(qs, np.int64).reshape(-1, 4), np.array(ts, np.int64).reshape(-1, 3),
            np.array(up, float))


def tree_mesh(kind, name, variant, style='comb'):
    """A detailed conifer 1 m tall, as a mesh (see the module's notes)."""
    import numpy as np
    p, v, f, r, d, hd = _skeleton(kind, variant)
    H = p['height']
    rng = np.random.default_rng(variant * 7 + (11 if kind == 'FIR' else 3))
    # the boughs up to the second order as tubes; the finer twigs only bear the shoots
    keep = hd[f].max(axis=1) < TWIG_DEPTH - 0.5
    bf = f[keep]
    # shoots on the twigs: on the outer two orders, chosen at random
    cand = np.nonzero(hd >= TWIG_DEPTH - 1.5)[0]
    n = min(p['shoots'], len(cand))
    at = cand[rng.choice(len(cand), n, replace=False)]
    pos, dirs = v[at], d[at]
    dirs = dirs / np.maximum(np.linalg.norm(dirs, axis=1, keepdims=True), 1e-9)
    # spruce shoots lie fairly flat, drooping at the tips of the boughs
    dirs[:, 2] = dirs[:, 2] * 0.35 - 0.15
    dirs /= np.maximum(np.linalg.norm(dirs, axis=1, keepdims=True), 1e-9)
    up = np.array([0.0, 0.0, 1.0])
    side = np.cross(dirs, up)
    side /= np.maximum(np.linalg.norm(side, axis=1, keepdims=True), 1e-9)
    if style == 'needles':
        # more shoots than twig points: some points carry two, a little apart along the twig
        n = int(p['shoots'] * FINE_SHOOTS)
        at = cand[rng.choice(len(cand), n, replace=n > len(cand))]
        pos, dirs = v[at], d[at]
        pos = pos + dirs / np.maximum(np.linalg.norm(dirs, axis=1, keepdims=True), 1e-9) * \
            ((rng.random(n) - 0.5) * 0.3)[:, None]
        dirs = dirs / np.maximum(np.linalg.norm(dirs, axis=1, keepdims=True), 1e-9)
        dirs[:, 2] = dirs[:, 2] * 0.35 - 0.15
        dirs /= np.maximum(np.linalg.norm(dirs, axis=1, keepdims=True), 1e-9)
        side = np.cross(dirs, up)
        side /= np.maximum(np.linalg.norm(side, axis=1, keepdims=True), 1e-9)
    L = p['shoot_len'] * (0.7 + 0.6 * rng.random(n))
    W = L * (0.30 + 0.15 * rng.random(n))
    tilt = (rng.random(n) - 0.5) * 0.25
    # each shoot from a template (shoot_template): points in (along, across, up) units of the
    # shoot's length, width and width, placed on the shoot's frame
    tv, tq, tt, tup = shoot_template(style)
    hv = np.cross(side, dirs)
    hv = hv * np.cos(tilt)[:, None] + side * np.sin(tilt)[:, None]
    sd = side * np.cos(tilt)[:, None] - np.cross(side, dirs) * np.sin(tilt)[:, None]
    pts = (pos[:, None, :] + dirs[:, None, :] * (L[:, None, None] * tv[None, :, 0:1])
           + sd[:, None, :] * (W[:, None, None] * tv[None, :, 1:2]) + hv[:, None, :] * (W[:, None, None] * tv[None, :, 2:3]))
    nt = len(tv)
    sv = [pts.reshape(-1, 3)]
    off = (np.arange(n) * nt)[:, None] + len(v)
    sf = [((off[:, :, None] + tq[None]).reshape(-1, 4), (off[:, :, None] + tt[None]).reshape(-1, 3))]
    plane_up = np.abs(hv[:, 2])                          # how flat the shoot's plane lies
    shoot_up = (plane_up[:, None] * tup[None, :]).ravel()
    allv = np.concatenate([v] + sv, 0) / H
    # the crown's envelope: its radius at each height, from the shoots
    sp = pos / H
    rad = np.hypot(sp[:, 0], sp[:, 1])
    bands = np.clip((sp[:, 2] * 20).astype(int), 0, 19)
    env = np.array([np.percentile(rad[bands == b], 95) if (bands == b).sum() > 5 else 0.0 for b in range(20)])
    env = np.maximum.accumulate(env[::-1])[::-1] * 0 + env      # as measured
    for b in range(18, -1, -1):
        env[b] = max(env[b], env[b + 1] * 0.0)
    env = np.maximum(env, 0.01)

    def env_at(z):
        x = np.clip(z * 20 - 0.5, 0, 19)
        i0 = np.floor(x).astype(int)
        i1 = np.minimum(i0 + 1, 19)
        t = x - i0
        return env[i0] * (1 - t) + env[i1] * t

    vr = np.hypot(allv[:, 0], allv[:, 1])
    depth = np.clip(vr / env_at(allv[:, 2]), 0.0, 1.0)
    # the crown's own normal: out from the trunk and a little up
    nr = np.stack([allv[:, 0], allv[:, 1], np.zeros(len(allv))], 1)
    nr /= np.maximum(np.linalg.norm(nr, axis=1, keepdims=True), 1e-9)
    nrm = nr * 0.8 + np.array([0.0, 0.0, 0.6])
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
    # how open a shoot is to the sky: shoots in the same column within a few metres above it
    cell = 0.45 / H
    key = np.floor(sp[:, 0] / cell).astype(np.int64) * 100003 + np.floor(sp[:, 1] / cell).astype(np.int64)
    order = np.lexsort((sp[:, 2], key))
    above = np.zeros(n)
    ks, zs = key[order], sp[order, 2]
    win = EXPOSE_WINDOW / H
    start = 0
    while start < n:
        end = start
        while end < n and ks[end] == ks[start]:
            end += 1
        z = zs[start:end]
        hi = np.searchsorted(z, z + win, side='right')
        above[order[start:end]] = hi - np.arange(1, end - start + 1)
        start = end
    # as a rank: the least covered shoots of the tree 1, the most covered 0
    rank = np.empty(n)
    rank[np.argsort(above, kind='stable')] = np.arange(n) / max(n - 1, 1)
    exposed_s = (1.0 - rank) ** EXPOSE_SOFT
    # snow lies in patches, not shoot by shoot: averaged over the shoots about a metre round
    for cell3 in (1.0 / H, 0.6 / H):
        k3 = np.floor(sp / cell3).astype(np.int64)
        k3 = (k3[:, 0] * 73856093) ^ (k3[:, 1] * 19349663) ^ (k3[:, 2] * 83492791)
        uk, inv = np.unique(k3, return_inverse=True)
        mean = np.bincount(inv, exposed_s, len(uk)) / np.bincount(inv, None, len(uk))
        exposed_s = 0.25 * exposed_s + 0.75 * mean[inv]
    # snow on the cards that lie flat and open to the sky
    exposed = np.concatenate([np.zeros(len(v)), exposed_s.repeat(nt) * shoot_up])
    # the mesh: the boughs' quads, then each card's quad and its tip's triangle; vertices that
    # only the left-out twigs used are dropped
    quads = np.concatenate([bf] + [q for q, t in sf], 0)
    tris = np.concatenate([t for q, t in sf], 0)
    used = np.zeros(len(allv), bool)
    used[quads.ravel()] = True
    used[tris.ravel()] = True
    remap = np.cumsum(used) - 1
    allv, depth, exposed, nrm = allv[used], depth[used], exposed[used], nrm[used]
    quads, tris = remap[quads], remap[tris]
    loops = np.concatenate([quads.ravel(), tris.ravel()])
    totals = np.concatenate([np.full(len(quads), 4, np.int32), np.full(len(tris), 3, np.int32)])
    starts = np.concatenate([[0], np.cumsum(totals)[:-1]]).astype(np.int32)
    mats = np.concatenate([np.ones(len(bf), np.int32), np.zeros(len(quads) - len(bf) + len(tris), np.int32)])
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(allv))
    me.vertices.foreach_set('co', allv.astype(np.float32).ravel())
    me.loops.add(len(loops))
    me.loops.foreach_set('vertex_index', loops.astype(np.int32))
    me.polygons.add(len(totals))
    me.polygons.foreach_set('loop_start', starts)
    me.polygons.foreach_set('loop_total', totals)
    me.update(calc_edges=True)
    me.polygons.foreach_set('material_index', mats)
    me.polygons.foreach_set('use_smooth', np.ones(len(totals), bool))
    for nm, data, typ in (('tg depth', depth, 'FLOAT'), ('tg exposed', exposed, 'FLOAT'), ('tg nrm', nrm, 'FLOAT_VECTOR')):
        a = me.attributes.new(nm, typ, 'POINT')
        a.data.foreach_set('vector' if typ == 'FLOAT_VECTOR' else 'value', data.astype(np.float32).ravel())
    me.validate(clean_customdata=False)
    me.update()
    return me
