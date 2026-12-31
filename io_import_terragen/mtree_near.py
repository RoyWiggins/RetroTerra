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
CROSS_DEG = 40.0             # the second card of each shoot, turned this far about it from the first
VARIANTS = 3                 # detailed trees of each kind
RADIAL = 5                   # sides of the boughs' tubes
TWIG_DEPTH = 3               # branch orders from here on are left to the shoots
NEAR_DISTANCE = 100.0        # metres from the camera within which the detailed trees stand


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


def tree_mesh(kind, name, variant):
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
    L = p['shoot_len'] * (0.7 + 0.6 * rng.random(n))
    W = L * (0.30 + 0.15 * rng.random(n))
    tilt = (rng.random(n) - 0.5) * 0.25
    # each shoot: two flat cards crossed along its length (a bottle brush seen from any side),
    # each two quads: base, a wide middle, the tip
    cards = []
    card_up = []
    for k, ang in enumerate((0.0, math.radians(CROSS_DEG))):
        c, s_ = math.cos(ang + 0.0), math.sin(ang + 0.0)
        wv = side * c + np.cross(side, dirs) * s_
        wv = wv * np.cos(tilt)[:, None] + up * np.sin(tilt)[:, None] * (1 - k)
        cn = np.cross(wv, dirs)
        card_up.append(np.abs(cn[:, 2]) / np.maximum(np.linalg.norm(cn, axis=1), 1e-9))
        base = pos
        mid = pos + dirs * (L * 0.45)[:, None]
        tip = pos + dirs * L[:, None]
        w0 = (W * 0.25)[:, None]
        w1 = W[:, None] * (0.8 if k else 1.0)
        cards.append(np.stack([base - wv * w0, base + wv * w0, mid + wv * w1, tip, mid - wv * w1, mid - wv * w1 * 0.0], 1))
    # vertices per shoot: 2 cards x 5 points (the 6th unused); quads (0,1,2,4) and (4,2,3,3)->tri
    sv = []
    sf = []
    o = 0
    base_idx = len(v)
    for cd in cards:
        pts = cd[:, :5, :]
        sv.append(pts.reshape(-1, 3))
        i = (np.arange(n) * 5)[:, None] + base_idx + o
        sf.append((i + np.array([0, 1, 2, 4]), i + np.array([4, 2, 3])))
        o += n * 5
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
    exposed = np.concatenate([np.zeros(len(v))] + [(exposed_s * cu).repeat(5) for cu in card_up])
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
