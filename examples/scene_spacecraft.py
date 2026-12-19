"""A spacecraft hovering over a Martian plain (seed 6, MartianPlain2 ground cover, Mars6dawn
air with the sun raised a little).  Its thrusters and running lights throw blue and amber
light on the dust below, a landing beam shines down through a thin dust cloud, and the
polished hull mirrors the red land and sky."""
import math
import common  # imports bpy first
import bpy
import bmesh
from mathutils import Vector, Matrix

OUT, W, H, N = common.args()
S = 30.0
SEED = 6
z, ground = common.heights(SEED)
# found by a search (shipsite.py): a flat patch 200 m from the camera, in plain view, with nothing
# behind it rising above the ship, so the ship stands against the dawn sky and its light falls
# on open ground; looking west-north-west, the low sun ahead and a little to the left
CX, CY, HEAD, D = 212 * S, 36 * S, 292.0, 200.0
fwd = Vector((math.sin(math.radians(HEAD)), math.cos(math.radians(HEAD)), 0.0))
right = Vector((fwd.y, -fwd.x, 0.0))
cam = Vector((CX, CY, ground(CX, CY) + 15.0))
p = cam + fwd * D
SX, SY = p.x, p.y
g0 = ground(SX, SY)
ship = Vector((SX, SY, g0 + 35.0))
look = ship + Vector((0, 0, -12.0)) + right * 15.0
print('ship over ground', ship.z - g0, 'camera', cam.z, 'ship', ship.z)
sc = common.Scene(seed=SEED, surface='MartianPlain2.srf', atmosphere='Mars6dawn.atm', sun=(-82.0, 6.0),
                  camera=cam, target=look, zoom=2.4, image=(W, H), exposure=0.95, name='Spacecraft')

hull = sc.metal('hull', (0.82, 0.83, 0.86), 0.16)
dark = sc.metal('dark metal', (0.18, 0.19, 0.21), 0.35)
canopy = sc.glass('canopy', (0.45, 0.65, 0.85), 0.03)
blue = sc.glow('thruster glow', (0.45, 0.7, 1.0), 6.0)
amber = sc.glow('running light', (1.0, 0.55, 0.15), 14.0)
cabin = sc.glow('cabin light', (1.0, 0.8, 0.55), 0.5)

def lathe(name, profile, mat, loc, n=128, rot=None):
    """A solid of revolution about z from (r, z) points, bottom to top."""
    bm = bmesh.new()
    rings = []
    for r, zz in profile:
        rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), zz))
                      if r > 1e-6 else None for i in range(n)])
    centres = {}
    for k, ring in enumerate(rings):
        if ring[0] is None:
            centres[k] = bm.verts.new((0, 0, profile[k][1]))
    for k in range(len(rings) - 1):
        a, b = rings[k], rings[k + 1]
        for i in range(n):
            j = (i + 1) % n
            if a[0] is None:
                bm.faces.new([centres[k], b[j], b[i]][::-1])
            elif b[0] is None:
                bm.faces.new([a[i], a[j], centres[k + 1]])
            else:
                bm.faces.new([a[i], a[j], b[j], b[i]])
    return sc.mesh_from_bmesh(name, bm, mat, loc=loc, rot=rot)

def tilt_matrix():
    return Matrix.Rotation(math.radians(-6), 4, 'X') @ Matrix.Rotation(math.radians(25), 4, 'Z')

# the saucer: a lens with a lip, a dark belly ring and a canopy
saucer = lathe('saucer hull', [(0, -3.2), (6, -3.1), (12, -2.4), (17, -1.2), (20.5, -0.2), (21, 0.2), (20.2, 0.7),
                               (16, 1.8), (11, 3.0), (7.5, 3.6), (7.0, 3.7), (0, 3.7)], hull, ship)
belly = lathe('belly ring', [(0, -3.9), (9, -3.6), (10.5, -3.0), (9.5, -2.6), (0, -2.6)], dark, ship)
dome = lathe('canopy', [(6.8, 3.6)] + [(6.8 * math.cos(a), 3.6 + 4.2 * math.sin(a)) for a in
                                     [math.radians(d) for d in range(5, 91, 5)]], canopy, ship)
inner = lathe('cabin', [(0, 3.5), (5.5, 3.5), (5.0, 5.0), (0, 5.6)], cabin, ship)
parts = [saucer, belly, dome, inner]

# three thruster pods under the hull, each a blue glowing nozzle with a lamp below
for k in range(3):
    a = 2 * math.pi * k / 3 + 0.4
    off = Vector((11 * math.cos(a), 11 * math.sin(a), -3.4))
    pod = lathe('thruster %d' % k, [(0, -1.6), (2.4, -1.6), (2.8, -0.8), (2.6, 0.4), (0, 0.6)], dark, ship + off)
    noz = lathe('nozzle %d' % k, [(0, -1.75), (2.0, -1.75), (2.0, -1.55), (0, -1.55)], blue, ship + off)
    parts += [pod, noz]
    L = sc.light('thruster lamp %d' % k, 'POINT', ship + off + Vector((0, 0, -5.0)), 40000.0, (0.45, 0.7, 1.0), radius=1.8)
    parts.append(L)

# running lights round the rim
for k in range(16):
    a = 2 * math.pi * k / 16
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=0.45)
    p = ship + Vector((21.1 * math.cos(a), 21.1 * math.sin(a), 0.0))
    parts.append(sc.mesh_from_bmesh('rim light %d' % k, bm, amber, loc=p))
    if k % 2 == 0:
        parts.append(sc.light('rim lamp %d' % k, 'POINT', ship + Vector((22.0 * math.cos(a), 22.0 * math.sin(a), 0.0)),
                              300.0, (1.0, 0.55, 0.15), radius=0.5))

# the landing beam: a spot straight down through a column of thin dust
beam = sc.light('landing beam', 'SPOT', ship + Vector((0, 0, -4.2)), 2.5e5, (0.75, 0.9, 1.0), radius=1.5,
                spot_size=math.radians(28), spot_blend=0.35)
beam.rotation_euler = (0, 0, 0)          # spots point down -z
parts.append(beam)
sc.mist_box('dust', Vector((SX, SY, g0 + 25.0)), Vector((260.0, 260.0, 70.0)), 0.004, colour=(1.0, 0.72, 0.55),
            anisotropy=0.2, height_falloff=14.0)

# tilt the whole ship a little, about its centre
bpy.context.view_layer.update()       # locations into matrix_world
M = Matrix.Translation(ship) @ tilt_matrix() @ Matrix.Translation(-ship)
for ob in parts:
    ob.matrix_world = M @ ob.matrix_world

sc.render(OUT, W, H, N, volume=0)
