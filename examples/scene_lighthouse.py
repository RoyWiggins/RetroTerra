"""A lighthouse on a small island in a misty lake at dusk (seed 2, GrassAndSand2 ground cover,
the LowMist atmosphere with the sun just above the horizon).  Its lamp sweeps two beams
through a layer of real volume mist, lights the tower top and the island, and its windows and
beams show in the water."""
import math
import common  # imports bpy first
import bpy
import bmesh
from mathutils import Vector

OUT, W, H, N = common.args()
S = 30.0
SEED = 2
WATER = -300.0
z, ground = common.heights(SEED)
TX, TY = 127 * S, 128 * S          # the island's top
base = ground(TX, TY) - 1.5
lamp = Vector((TX, TY, base + 33.5))
cam = Vector((135 * S, 115 * S, WATER + 80.0))
look = Vector((TX, TY, base - 12.0))
sc = common.Scene(seed=SEED, surface='GrassAndSand2.srf', atmosphere='LowMist.atm', sun=(-78.0, 2.5),
                  water_level=WATER, camera=cam, target=look, zoom=2.6, image=(W, H), exposure=1.5,
                  name='Lighthouse')

def lathe(name, profile, mat, loc, n=96, cap=True):
    bm = bmesh.new()
    rings = [[bm.verts.new((r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), zz)) for i in range(n)]
             for r, zz in profile]
    for k in range(len(rings) - 1):
        a, b = rings[k], rings[k + 1]
        for i in range(n):
            bm.faces.new([a[i], a[(i + 1) % n], b[(i + 1) % n], b[i]])
    if cap:
        bm.faces.new(rings[0][::-1])
        bm.faces.new(rings[-1])
    return sc.mesh_from_bmesh(name, bm, mat, loc=loc)

def box(name, size, loc, mat, rot=0.0):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    ob = sc.mesh_from_bmesh(name, bm, mat, smooth=False, loc=loc, scale=size)
    ob.rotation_euler = (0, 0, rot)
    return ob

# the tower: white with red bands, by height
def striped(T):
    geo = T.node('ShaderNodeNewGeometry')
    sep = T.node('ShaderNodeSeparateXYZ')
    T.link(geo.outputs['Position'], sep.inputs[0])
    band = T.math('MODULO', T.math('FLOOR', T.math('DIVIDE', T.math('SUBTRACT', sep.outputs[2], base), 6.5)), 2.0)
    mix = T.node('ShaderNodeMix', data_type='RGBA')
    T.link(band, mix.inputs['Factor'])
    mix.inputs['A'].default_value = (0.85, 0.84, 0.8, 1)
    mix.inputs['B'].default_value = (0.55, 0.05, 0.04, 1)
    b = T.node('ShaderNodeBsdfPrincipled')
    T.link(mix.outputs['Result'], b.inputs['Base Color'])
    b.inputs['Roughness'].default_value = 0.55
    return b.outputs[0]
tower_mat = sc.material('tower paint', striped)
iron = sc.metal('black iron', (0.05, 0.05, 0.055), 0.45)
glass = sc.glass('lantern glass', (0.95, 0.97, 1.0), 0.0, 1.5)
bulb = sc.glow('lamp', (1.0, 0.88, 0.62), 90.0)
wall = sc.plastic('cottage wall', (0.78, 0.76, 0.7), 0.8)
roof = sc.plastic('roof', (0.22, 0.09, 0.07), 0.6)
window = sc.glow('window', (1.0, 0.7, 0.35), 4.0)

tower = lathe('tower', [(4.6, 0), (4.3, 6), (3.9, 15), (3.4, 24), (3.1, 29.8)], tower_mat, (TX, TY, base))
gallery = lathe('gallery', [(4.4, 29.8), (4.4, 30.4)], iron, (TX, TY, base))
rail = lathe('railing', [(4.25, 31.3), (4.35, 31.3), (4.35, 31.45), (4.25, 31.45)], iron, (TX, TY, base))
for k in range(24):
    a = 2 * math.pi * k / 24
    box('rail post %d' % k, (0.12, 0.12, 1.0), (TX + 4.3 * math.cos(a), TY + 4.3 * math.sin(a), base + 30.9), iron)
lantern = lathe('lantern room', [(2.4, 30.4), (2.4, 36.2)], glass, (TX, TY, base), cap=False)
lantern.visible_shadow = False          # the lamp shines out through it
for k in range(8):
    a = 2 * math.pi * k / 8
    box('mullion %d' % k, (0.12, 0.12, 5.8), (TX + 2.42 * math.cos(a), TY + 2.42 * math.sin(a), base + 33.3), iron)
cap = lathe('dome', [(2.8, 36.2)] + [(2.8 * math.cos(math.radians(d)), 36.2 + 2.2 * math.sin(math.radians(d))) for d in range(10, 91, 10)],
            iron, (TX, TY, base))
bm = bmesh.new(); bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=0.4)
sc.mesh_from_bmesh('finial', bm, iron, loc=(TX, TY, base + 38.7))
bm = bmesh.new(); bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=0.8)
lens = sc.mesh_from_bmesh('lamp', bm, bulb, loc=lamp)
lens.visible_shadow = False

# the keeper's cottage beside it, windows lit
cx, cy = TX + 11.0, TY - 6.0
cz = ground(cx, cy)
box('cottage', (11, 6.5, 5), (cx, cy, cz + 2.0), wall, 0.35)
bm = bmesh.new()
v = [bm.verts.new(p) for p in [(-5.8, -3.6, 0), (5.8, -3.6, 0), (5.8, 3.6, 0), (-5.8, 3.6, 0), (-5.8, 0, 2.8), (5.8, 0, 2.8)]]
for f in ([0, 1, 5, 4], [2, 3, 4, 5], [0, 4, 3], [1, 2, 5], [0, 3, 2, 1]):
    bm.faces.new([v[i] for i in f])
r = sc.mesh_from_bmesh('cottage roof', bm, roof, smooth=False, loc=(cx, cy, cz + 4.5))
r.rotation_euler = (0, 0, 0.35)
c, s_ = math.cos(0.35), math.sin(0.35)
for k, u in enumerate((-3.2, 0.0, 3.2)):
    # windows on the long side facing the camera (local -y)
    p = Vector((cx + u * c + 3.28 * s_, cy + u * s_ - 3.28 * c, cz + 2.4))
    box('window %d' % k, (1.1, 0.08, 1.3), p, window, 0.35)
sc.light('cottage glow', 'POINT', (cx + 3.5 * s_, cy - 3.5 * c - 1.5, cz + 2.4), 400.0, (1.0, 0.7, 0.35), radius=0.8)

# the lamp: two narrow beams (a turning lens), and its glow on the tower top
for k, head in enumerate((248.0, 68.0)):
    d = Vector((math.sin(math.radians(head)), math.cos(math.radians(head)), -0.03)).normalized()
    L = sc.light('beam %d' % k, 'SPOT', lamp, 9.0e7, (1.0, 0.9, 0.7), radius=0.6,
                 spot_size=math.radians(7.0), spot_blend=0.5)
    sc.aim(L, lamp + d)
sc.light('lamp glow', 'POINT', lamp, 6000.0, (1.0, 0.88, 0.62), radius=0.8)

# mist over the lake, thinning upward, for the beams to shine through
sc.mist_box('mist', Vector((TX, TY, WATER + 100.0)), Vector((2200.0, 2200.0, 210.0)), 0.0005,
            colour=(0.9, 0.93, 1.0), anisotropy=0.45, height_falloff=55.0)

sc.render(OUT, W, H, N, volume=0)
