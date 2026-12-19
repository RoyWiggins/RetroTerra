"""Floating metal spheres, tori and a torus knot over a mountain lake (seed 9), in the
GrassAndSnow2 ground cover under the Clear atmosphere.  They mirror the sky, the snowy hills,
the lake and each other, and throw shadows on the water."""
import math
import common  # imports bpy first
import bmesh
from mathutils import Vector

OUT, W, H, N = common.args()
S = 30.0
WATER = -300.0
look = Vector((90 * S, 36 * S, WATER + 30))
cam = Vector((90 * S, 36 * S - 170, WATER + 11))
sc = common.Scene(seed=9, surface='GrassAndSnow2.srf', atmosphere='Clear_average.atm', sun=(235.0, 28.0),
                  water_level=WATER, camera=cam, target=look, zoom=1.6, image=(W, H), name='Shapes')

chrome = sc.metal('chrome', (0.95, 0.95, 0.96), 0.02)
gold = sc.metal('gold', (1.0, 0.71, 0.29), 0.12)
copper = sc.metal('copper', (0.95, 0.55, 0.42), 0.22)
blue = sc.metal('blue anodised', (0.25, 0.42, 0.9), 0.18)

def sphere(name, c, r, mat):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=96, v_segments=48, radius=r)
    return sc.mesh_from_bmesh(name, bm, mat, loc=c)

def torus(name, c, R, r, mat, rot):
    bm = bmesh.new()
    nu, nv = 128, 48
    verts = []
    for i in range(nu):
        a = 2 * math.pi * i / nu
        for j in range(nv):
            b = 2 * math.pi * j / nv
            verts.append(bm.verts.new(((R + r * math.cos(b)) * math.cos(a), (R + r * math.cos(b)) * math.sin(a), r * math.sin(b))))
    for i in range(nu):
        for j in range(nv):
            q = [verts[(i * nv + j)], verts[((i + 1) % nu) * nv + j], verts[((i + 1) % nu) * nv + (j + 1) % nv], verts[i * nv + (j + 1) % nv]]
            bm.faces.new(q)
    return sc.mesh_from_bmesh(name, bm, mat, loc=c, rot=rot)

def knot(name, c, size, r, mat, p=2, q=3, rot=(0, 0, 0)):
    """A (p, q) torus knot tube."""
    bm = bmesh.new()
    nu, nv = 600, 32
    def P(t):
        rr = math.cos(q * t) + 2
        return Vector((rr * math.cos(p * t), rr * math.sin(p * t), -math.sin(q * t))) * size
    rings = []
    for i in range(nu):
        t = 2 * math.pi * i / nu
        p0, p1 = P(t), P(t + 1e-3)
        T = (p1 - p0).normalized()
        N_ = T.cross(Vector((0, 0, 1))).normalized()
        B = T.cross(N_)
        rings.append([bm.verts.new(p0 + (N_ * math.cos(2 * math.pi * j / nv) + B * math.sin(2 * math.pi * j / nv)) * r) for j in range(nv)])
    for i in range(nu):
        a, b = rings[i], rings[(i + 1) % nu]
        for j in range(nv):
            bm.faces.new([a[j], b[j], b[(j + 1) % nv], a[(j + 1) % nv]])
    return sc.mesh_from_bmesh(name, bm, mat, loc=c, rot=rot)

sphere('big chrome sphere', look + Vector((-6, 10, 4)), 16, chrome)
sphere('gold sphere', look + Vector((30, -25, -16)), 7, gold)
sphere('small chrome sphere', look + Vector((-38, -30, -20)), 5, chrome)
sphere('blue sphere', look + Vector((-55, 30, 18)), 9, blue)
torus('copper torus', look + Vector((26, 5, 22)), 13, 3.2, copper, (math.radians(65), 0, math.radians(30)))
torus('chrome torus', look + Vector((-30, -10, 12)), 9, 2.2, chrome, (math.radians(-20), math.radians(70), 0))
torus('gold ring', look + Vector((4, -40, -8)), 6, 1.2, gold, (math.radians(80), 0, math.radians(-40)))
knot('chrome knot', look + Vector((48, 40, 2)), 4.0, 1.6, chrome, rot=(math.radians(30), math.radians(-20), 0))

sc.render(OUT, W, H, N)
