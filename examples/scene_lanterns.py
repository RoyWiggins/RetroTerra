"""My choice: sky lanterns rising over a lake at sunset (seed 6, GrassAndSand2 ground cover,
the Sunset atmosphere).  Each paper lantern glows and carries a small flame light; they light
one another and the water, sit in the sunset haze (far ones fade into it), and shine back
from the lake, with a few lanterns floating on the water."""
import math
import random
import common  # imports bpy first
import bpy
import bmesh
from mathutils import Vector

OUT, W, H, N = common.args()
S = 30.0
SEED = 6
WATER = -300.0
# found by a search for open water toward the sunset: 2.5 km of lake ahead, hills beyond
CX, CY, HEAD = 180 * S, 90 * S, 318.0
fwd = Vector((math.sin(math.radians(HEAD)), math.cos(math.radians(HEAD)), 0.0))
right = Vector((fwd.y, -fwd.x, 0.0))
cam = Vector((CX, CY, WATER + 3.5))
look = cam + fwd * 300.0 + Vector((0, 0, 14.0))
ZOOM = 1.5
sc = common.Scene(seed=SEED, surface='GrassAndSand2.srf', atmosphere='Sunset.atm', water_level=WATER,
                  camera=cam, target=look, zoom=ZOOM, image=(W, H), name='Lanterns')

def paper(T):
    """Rice paper lit from inside: warm glow, brightest low down near the flame."""
    geo = T.node('ShaderNodeNewGeometry')
    tc = T.node('ShaderNodeTexCoord')
    sep = T.node('ShaderNodeSeparateXYZ')
    T.link(tc.outputs['Generated'], sep.inputs[0])
    glow = T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', 1.0, sep.outputs[2]), 2.2), 0.5)
    em = T.node('ShaderNodeEmission')
    em.inputs['Color'].default_value = (1.0, 0.36, 0.07, 1)
    T.link(glow, em.inputs['Strength'])
    # the glow is the flame's light through the paper; the paper's outside takes the sky's light
    # (a translucent paper would also take the point light inside it and burn white)
    tr = T.node('ShaderNodeBsdfDiffuse')
    tr.inputs['Color'].default_value = (0.8, 0.6, 0.42, 1)
    add = T.node('ShaderNodeAddShader')
    T.link(em.outputs[0], add.inputs[0])
    T.link(tr.outputs[0], add.inputs[1])
    return add.outputs[0]

mat_paper = sc.material('lantern paper', paper)
mat_rim = sc.plastic('lantern frame', (0.12, 0.07, 0.04), 0.7)

def lantern_mesh(name, h, r0, r1):
    bm = bmesh.new()
    n = 24
    prof = [(r0, 0.0), (r0 * 1.02, 0.15 * h), (r1 * 1.05, 0.7 * h), (r1, h)]
    rings = [[bm.verts.new((r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), zz)) for i in range(n)]
             for r, zz in prof]
    for k in range(len(rings) - 1):
        for i in range(n):
            bm.faces.new([rings[k][i], rings[k][(i + 1) % n], rings[k + 1][(i + 1) % n], rings[k + 1][i]])
    bm.faces.new(rings[-1])                  # closed top, open bottom
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me); bm.free()
    me.shade_smooth()
    me.materials.append(mat_paper)
    return me

sky_me = lantern_mesh('sky lantern', 1.5, 0.42, 0.62)
water_me = lantern_mesh('water lantern', 0.45, 0.3, 0.3)

rng = random.Random(7)
half = 1.0 / ZOOM                      # half the view's width over distance
def place(dist, side, up, me, energy, scale=1.0, tilt=0.08):
    p = cam + fwd * dist + right * side + Vector((0, 0, up))
    ob = bpy.data.objects.new(me.name, me)
    ob.location = p
    ob.rotation_euler = (rng.uniform(-tilt, tilt), rng.uniform(-tilt, tilt), rng.uniform(0, 6.3))
    ob.scale = (scale,) * 3
    ob.visible_shadow = False          # the flame's light shines out through the paper
    sc.add(ob)
    sc.light('flame', 'POINT', p + Vector((0, 0, 0.25 * scale * (1.5 if me is sky_me else 0.45))), energy,
             (1.0, 0.55, 0.2), radius=0.12 * scale)
    return ob

# sky lanterns: a loose drifting crowd, many near, thinning out over the lake and upward
for k in range(85):
    d = 18.0 * math.exp(rng.uniform(0.0, math.log(700.0 / 18.0)))
    side = rng.uniform(-1.15, 1.15) * half * d
    up = 2.0 + rng.uniform(0.0, 1.0) ** 1.6 * (0.55 * d * 9 / 16 / ZOOM + 25.0) + 0.02 * d
    place(d, side, up, sky_me, 120.0)
# lanterns floating on the water near the camera
for k in range(30):
    d = rng.uniform(9.0, 140.0)
    side = rng.uniform(-1.2, 1.2) * half * d
    place(d, side, 0.0, water_me, 25.0, scale=1.0, tilt=0.03).location.z = WATER - 0.05

sc.render(OUT, W, H, N)
