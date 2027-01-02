"""Builds the Blender scene from what formats.py reads: the terrain mesh, its surface material, the
water, the sun and sky, and the camera.

Coordinates are Terragen's: x east, y north, z up, in metres (1 Blender unit = 1 metre), with the
terrain's south-west corner at the object's origin.  The material works in the object's own
coordinates, so the terrain can be moved or scaled and keeps its look.

The surface material follows the rules of the page's 3D preview (static/terragen/gpu3d.js, its
LAND_FS fallback when it has no engine density maps): a layer covers a point where a fractal
noise N ~ Normal(NOISE_MEAN, NOISE_SD) is below

    COVR - sum of exp(-t) over the layer's enabled limits,

t = (h - min) / fuzz below the minimum, (max - h) / fuzz above the maximum, h the altitude in grid
units or the slope as a tangent (with the engine's fine terrain detail and the parent layer's bumps
in).  The noise's spread was measured on the engine itself.  Later layers paint over earlier ones, a child only inside its
parent, and the first layer is the base.  Each layer's bumps are ((roughness - 0.25) * MTER +
0.25) * BMAM, mixed between layers as the colour is.
"""
import math

import bpy
from mathutils import Matrix, Vector

from . import formats, water_effects

NOISE_SIZE = 64.0      # the coverage noise's largest features, grid units (gpu3d.js)
# A layer covers the ground where noise N ~ Normal(mean, sd) is below its threshold (coverage less
# its limits' terms).  Measured point by point against the engine's own shade_point: the snow of
# GrassAndSnow2.srf, with its limits off and its coverage set to 0.3, 0.5 and 0.7, over the
# snowy islands view's ground.  The old mean (0.2) took off a slope term for fine terrain detail
# that the engine does not have; at the same points it gave 79% snow where the engine has 55%.
NOISE_MEAN, NOISE_SD = 0.40, 0.17
# Standard deviation of Blender's normalised fBm noise output, measured on renders of the noise
# over a plane (Blender 5.3); used to turn it into N ~ Normal(NOISE_MEAN, NOISE_SD).
FBM_SD = 0.06           # 3D noise on a plane, roughness 0.7071, detail 6 to 11
# The engine tests a layer's slope limits against the slope with its parent's bumps in, down to
# the layer's smallest features (gpu3d.js): about 0.42 per axis per octave of bump amount.  The
# same bumps, all octaves the pixel resolves, tilt the shading normal.
BUMP_K = 0.42
SLOPE_TEST_K = 1.0                  # the bumps' share in the layers' slope tests, times BUMP_K: the
                                    # engine's own, once its roughness map is built (0.25 had been fitted
                                    # point by point against a shading run that lacked it, so had weak bumps)


# -------------------------------------------------------------------------------- helpers
def _sock(sockets, *names):
    for n in names:
        if n in sockets:
            return sockets[n]
    raise KeyError(names)



# fitted to the engine's renders (Standard_average.atm, sun at 30 degrees); see README
SUN_TAU = (0.039, 0.06, 0.08)       # sun extinction per extra airmass, r g b
SKY_DECAY = (8.5, 10.0, 16.0)       # degrees over which the horizon colour fades to the zenith's
SKY_GLOW = 3.8                      # glow round the sun, times the sun colour
SKY_GLOW_WIDTH = 3.0                # degrees: glow = exp(-sqrt(angle / width)) * ...
SKY_GLOW_FALLOFF = 40.0             # ... * exp(-elevation / falloff)
# Aerial haze, fitted to the engine's renders of black and grey flat ground seen from 30 grid
# units up, 25 to 350 away (Standard, Clear and Dense_average.atm; within about 10%).  Two parts,
# haze (HCOL, HVAL, half-height HHH) and blue sky (BCOL, BVAL, BHH), each with a density that
# halves every half-height (grid units) above sea level.  Per grid unit of path at density 1:
HAZE_SCATTER = (3.33e-3, 7.82e-3)   # light added, times the colour and the flat white ground's light
HAZE_EXTINCT = (0.93e-3, 1.0e-2)    # light taken away (haze grey; blue sky times its colour)
HAZE_LIGHT_K = (1.08, 1.14, 1.26)   # the engine's flat white ground over ground_light()'s
# (Rays that skim within a grid unit or so of the ground get much less haze in the engine; this
# model leaves that out, as views mostly look down on the land.)
# The engine's light on the ground dims and reddens in denser air: flat grey ground under
# Dense_average is (0.89, 0.81, 0.69) times its light under Standard_average at sun 30
ATM_DIM = (0.2, 1.45)               # per airmass, times (HVAL - 0.2) and (BVAL * BCOL - Standard's)
SKY_STD = (0.125, 0.3125, 1.0)      # Standard_average's blue sky colour
CELL_PIXELS = 1.0                   # the engine's shading cubes, in pixels across (power-of-two sizes)
TRI = 1.0                           # slopes for the layers' tests: 1 from the triangles, as the engine's, 0 smooth
BUMP_GRAD_SD = 0.44                 # spread of the slope of Blender's 2D noise (one octave), per axis
BUMP_EPS = 0.15                     # step for its slope, in the noise's own units
BUMP_SLOPE = 0.15                   # fine bumps' growth with slope (gpu3d.js 0.15; scored best with the rest)
SHADE_TRI = 1.0                     # the same for the shading normal (with ENGINE_GRAD, 1 scores best)
BUMP_SHADE = 0.7                    # the bumps' tilt of the shading normal, times the slope test's (FLIP)
# The engine's own bumps (layer_bumps, 0x10025d70): each level is the slope of the same value-noise
# table as the cover, by differences 0.005 either side, at 2^(l-4) cycles per grid unit from the
# layer's bump origin; the strength varies over the ground with a sum of that noise.
ENGINE_BUMPS = True
ANALYTIC_SUN = True                 # the sun on the land worked out in the shader, as the engine's (sun_light)
SUN_SHADOW_B = 0.125                # the engine's start of the walk over the point, grid units (0x1003c3f8)
SUN_SHADOW_W = 0.1                  # grid units of height over which the land's shadow edge fades
SHADER_SUN_K = 1.0                  # the shader's sun on the land, over the lamp's (FLIP)
LAND_LIGHT_CAMERA_ONLY = True       # the land's sky light and shader sun light nothing else (no land-to-land light)
BUMP_FBM_OCTAVES = 12               # octaves of the noise sum that varies each layer's bump strength
FINE_W = 0.9                        # share of the coverage noise's spread that changes cube to cube
FOLIAGE_SHADOWS = True              # with foliage, the terrain is lit by the sun lamp so the plants cast shadows on it
CELL_JITTER = True                  # each shading cube looked up at a random point inside it, as the engine's (cell_jitter)
TWO_PASS = True                     # surface_shade's second, finer coverage test (breaks up snow edges)
ENGINE_GRAD = True                  # slope as the engine's shade_point measures it, from a height texture
COV_OCTAVES = False                 # the coverage noise's octaves follow the footprint, as the engine's (scored worse so far)
COV_REF_OCTAVES = 9.0               # how many it had where NOISE_MEAN and NOISE_SD were measured
COV_MEAN_GROWS = True               # its mean grows with them too (False: fixed at NOISE_MEAN)
# The engine's own coverage noise (value_noise and value_fbm, 0x1001fc30 and 0x10020290): a
# 128 x 128 table of rand() values from srand(1), smoothstep-interpolated, summed over octaves of
# equal strength at (point / T + the layer's DENS origin) * 2^k, T the terrain's size in grid
# units (256 for a 257 grid; inferred from the engine on 257 grids).  Measured point by point on a
# one-layer scene: the octaves down to about T / footprint follow the table exactly (the last two
# fading out), and what is finer acts as white noise of spread ENG_WHITE in the same units.
ENGINE_NOISE = True
ENG_OCTAVES = True                  # value_fbm's own octave count, floor(log2(4 w / footprint) + 0.01) + 1,
                                    # w the terrain's width (0x10020290, 0x10026a20): no fade, no white noise
ENG_WHITE = 0.39                    # (ENG_OCTAVES off) the octaves past the fade, as white noise
PIXEL_FILTER = 0.01                 # Cycles' pixel filter width: one point per pixel, as the engine takes (None: Cycles' 1.5)
PIXEL_BOX = True                    # renders smaller than the world's image average each pixel's square (a box
                                    # filter of up to one pixel), as the engine's image shrunk to that size
                                    # would be; at the world's own size or more, one point per pixel
ENG_BIAS = 0.0                      # added to the noise sum
FBM_OCTAVE_SD = 0.25                # spread of one octave of Blender's unnormalised 3D noise on a plane
FINE_U = 0.03                       # bound on the cube noise's quantile; trims lone bright cubes
SUN_K = 0.97                        # flat white ground in full sun, fitted at 15, 30 and 60 degrees
SKY_AMBIENT = 1.0                   # extra light the sky gives surfaces over what the camera sees
GROUND_AMBIENT = 1.5                # the sky light on matt ground (ambient()) over SKY_AMBIENT's: the engine lights the ground with the sun off 1.3 to 1.9 times more in most views (FLIP over 29 views)

class _Tree:
    """Small helper for building node trees from code."""

    def __init__(self, tree):
        self.t = tree
        self.x = 0

    def node(self, kind, loc=None, **props):
        n = self.t.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        if loc:
            n.location = loc
        return n

    def link(self, a, b):
        self.t.links.new(a, b)

    def group(self, gname, inputs):
        """A new node group to build in, for a large piece of a tree: Blender's time to add a
        node or link grows with the size of the tree, so a big shader builds far faster in
        pieces.  inputs are (name, 'FLOAT' or 'VECTOR', socket in this tree); inside, G.inp
        holds them by name.  G.finish(outputs) adds the group here and returns its outputs."""
        ng = bpy.data.node_groups.new(gname, 'ShaderNodeTree')
        kinds = {'FLOAT': 'NodeSocketFloat', 'VECTOR': 'NodeSocketVector'}
        for nm, kind, _ in inputs:
            if hasattr(ng, 'interface'):
                ng.interface.new_socket(nm, in_out='INPUT', socket_type=kinds[kind])
            else:
                ng.inputs.new(kinds[kind], nm)
        G = _Tree(ng)
        G.parent, G.ng, G.inputs_from = self, ng, inputs
        gin = G.node('NodeGroupInput')
        G.inp = {nm: gin.outputs[nm] for nm, _, _ in inputs}
        return G

    def finish(self, outputs):
        """Close a group from group(): outputs are (name, socket inside); returns the group
        node's outputs in the parent tree, by name."""
        ng = self.ng
        for nm, sk in outputs:
            kind = 'NodeSocketVector' if sk.type == 'VECTOR' else 'NodeSocketFloat'
            if hasattr(ng, 'interface'):
                ng.interface.new_socket(nm, in_out='OUTPUT', socket_type=kind)
            else:
                ng.outputs.new(kind, nm)
        gout = self.node('NodeGroupOutput')
        for nm, sk in outputs:
            self.link(sk, gout.inputs[nm])
        P = self.parent
        gn = P.node('ShaderNodeGroup')
        gn.node_tree = ng
        for nm, _, src in self.inputs_from:
            P.link(src, gn.inputs[nm])
        return {nm: gn.outputs[nm] for nm, _ in outputs}

    def val(self, x, loc=None):
        """A socket for x: a socket passes through, a number becomes a Value node."""
        if not isinstance(x, (int, float)):
            return x
        n = self.node('ShaderNodeValue', loc)
        n.outputs[0].default_value = float(x)
        return n.outputs[0]

    def math(self, op, a, b=None, c=None, loc=None, clamp=False):
        n = self.node('ShaderNodeMath', loc, operation=op, use_clamp=clamp)
        for i, v in enumerate((a, b, c)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = float(v)
            else:
                self.link(v, n.inputs[i])
        return n.outputs[0]

    def mix_rgb(self, fac, a, b, loc=None):
        n = self.node('ShaderNodeMix', loc, data_type='RGBA', blend_type='MIX')
        fi, ai, bi = n.inputs['Factor'] if 'Factor' in n.inputs else n.inputs[0], None, None
        for s in n.inputs:
            if s.identifier == 'Factor_Float':
                fi = s
            elif s.identifier == 'A_Color':
                ai = s
            elif s.identifier == 'B_Color':
                bi = s
        for sock, v in ((fi, fac), (ai, a), (bi, b)):
            if isinstance(v, (int, float)):
                sock.default_value = float(v)
            elif isinstance(v, tuple):
                sock.default_value = (*v[:3], 1.0)
            else:
                self.link(v, sock)
        return next(s for s in n.outputs if s.identifier == 'Result_Color')

    def mix_f(self, fac, a, b):
        """a + (b - a) * fac, floats."""
        return self.math('ADD', a, self.math('MULTIPLY', self.math('SUBTRACT', b, a), fac))


def _new_material(name):
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True          # always on from Blender 5
    except Exception:
        pass
    m.node_tree.nodes.clear()
    return m


# ------------------------------------------------------------------------------------ mesh
def _flat_grid(name, x0, y0, x1, y1, nx, ny):
    """A flat grid of nx by ny quads at height 0 from (x0, y0) to (x1, y1), metres (tiling
    terrains: the material lifts it)."""
    import numpy as np
    xs = np.linspace(x0, x1, nx + 1, dtype=np.float32)
    ys = np.linspace(y0, y1, ny + 1, dtype=np.float32)
    gx, gy = np.meshgrid(xs, ys)
    co = np.stack([gx, gy, np.zeros_like(gx)], axis=-1).ravel()
    idx = np.arange((nx + 1) * (ny + 1)).reshape(ny + 1, nx + 1)
    a = idx[:-1, :-1].ravel(); b = idx[:-1, 1:].ravel(); c = idx[1:, 1:].ravel(); d = idx[1:, :-1].ravel()
    loops = np.stack([b, c, d, a], axis=1).ravel().astype(np.int32)
    nf = len(a)
    me = bpy.data.meshes.new(name)
    me.vertices.add((nx + 1) * (ny + 1))
    me.vertices.foreach_set('co', co)
    me.loops.add(len(loops))
    me.loops.foreach_set('vertex_index', loops)
    me.polygons.add(nf)
    me.polygons.foreach_set('loop_start', np.arange(0, 4 * nf, 4, dtype=np.int32))
    me.update(calc_edges=True)
    me.polygons.foreach_set('use_smooth', np.ones(nf, dtype=bool))
    me.update()
    return me


def build_terrain_mesh(name, terrain, step=1, smooth=True, flat=False):
    """flat: every point at height 0, for the material to lift (large terrains, see LARGE_*)"""
    import numpy as np
    w, h, s = terrain.w, terrain.h, terrain.scale
    xs = np.arange(0, w, step)
    ys = np.arange(0, h, step)
    if xs[-1] != w - 1:
        xs = np.append(xs, w - 1)
    if ys[-1] != h - 1:
        ys = np.append(ys, h - 1)
    nx, ny = len(xs), len(ys)
    z = np.asarray(terrain.heights, dtype=np.float32).reshape(h, w)
    gx, gy = np.meshgrid(xs, ys)
    co = np.empty((ny, nx, 3), dtype=np.float32)
    co[..., 0] = gx * s
    co[..., 1] = gy * s
    co[..., 2] = 0.0 if flat else z[np.ix_(ys, xs)]
    # quads, counter-clockwise seen from above
    idx = np.arange(nx * ny).reshape(ny, nx)
    a = idx[:-1, :-1].ravel(); b = idx[:-1, 1:].ravel(); c = idx[1:, 1:].ravel(); d = idx[1:, :-1].ravel()
    # Starting each quad at b makes Blender split it along b-d, from (x+1, y) to (x, y+1): the
    # engine's terrain_height uses that diagonal, and the cliffs' facets follow it
    loops = np.stack([b, c, d, a], axis=1).ravel().astype(np.int32)
    nf = len(a)
    me = bpy.data.meshes.new(name)
    me.vertices.add(nx * ny)
    me.vertices.foreach_set('co', co.ravel())
    me.loops.add(len(loops))
    me.loops.foreach_set('vertex_index', loops)
    me.polygons.add(nf)
    me.polygons.foreach_set('loop_start', np.arange(0, 4 * nf, 4, dtype=np.int32))
    me.update(calc_edges=True)
    me.validate()
    if smooth:
        me.polygons.foreach_set('use_smooth', np.ones(nf, dtype=bool))
    # the engine's roughness at each point, for the bumps
    rough = formats.roughness_map(terrain).reshape(h, w)[np.ix_(ys, xs)].ravel()
    attr = me.attributes.new('tg_roughness', 'FLOAT', 'POINT')
    attr.data.foreach_set('value', rough)
    # UVs over the whole terrain, for painting or textures added later
    uv = me.uv_layers.new(name='UVMap')
    uvs = np.empty((ny, nx, 2), dtype=np.float32)
    uvs[..., 0] = gx / max(w - 1, 1)
    uvs[..., 1] = gy / max(h - 1, 1)
    uv.data.foreach_set('uv', uvs.reshape(-1, 2)[loops].ravel())
    me.update()
    return me


# -------------------------------------------------------------------------------- surface
def default_layers():
    L = formats.Layer(-1)
    L.name = 'Default'
    L.colour = (0.18, 0.16, 0.12)
    return [L]


def _height_image(name, terrain):
    """The heightfield as a float image, one texel per grid point (for _engine_gradient)."""
    import numpy as np
    w, h = terrain.w, terrain.h
    z = np.asarray(terrain.heights, dtype=np.float32).reshape(h, w)
    img = bpy.data.images.new(name, w, h, alpha=False, float_buffer=True)
    try:
        img.colorspace_settings.name = 'Non-Color'   # first: setting it clears the pixels
    except TypeError:
        pass
    px = np.empty((h, w, 4), dtype=np.float32)
    px[..., 0] = px[..., 1] = px[..., 2] = z
    px[..., 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'OPEN_EXR'
    try:
        img.pack()
    except RuntimeError:
        pass
    return img


def _triangle_height(T, img, terrain, x, y):
    """terrain_height at grid coordinates (sockets) x, y, in metres: linear over the two triangles
    of a cell split from (x+1, y) to (x, y+1), read from the height image (_height_image)."""
    w, h = terrain.w, terrain.h

    def texel(i, j):
        if _TILE is not None:            # the point past the last is the first again
            i, j = T.math('WRAP', i, float(_TILE[0]), 0.0), T.math('WRAP', j, float(_TILE[1]), 0.0)
        v = T.node('ShaderNodeCombineXYZ')
        T.link(T.math('DIVIDE', T.math('ADD', i, 0.5), float(w)), v.inputs[0])
        T.link(T.math('DIVIDE', T.math('ADD', j, 0.5), float(h)), v.inputs[1])
        tex = T.node('ShaderNodeTexImage')
        tex.image = img
        tex.interpolation = 'Closest'
        tex.extension = 'EXTEND'
        T.link(v.outputs[0], tex.inputs['Vector'])
        sc = T.node('ShaderNodeSeparateColor')
        T.link(tex.outputs['Color'], sc.inputs[0])
        return sc.outputs[0]

    i, j = T.math('FLOOR', x), T.math('FLOOR', y)
    fx, fy = T.math('SUBTRACT', x, i), T.math('SUBTRACT', y, j)
    i1, j1 = T.math('ADD', i, 1.0), T.math('ADD', j, 1.0)
    h00, h10, h01, h11 = texel(i, j), texel(i1, j), texel(i, j1), texel(i1, j1)
    # fx + fy < 1: h00 + (h10 - h00) fx + (h01 - h00) fy
    lo = T.math('ADD', h00, T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', h10, h00), fx),
                                    T.math('MULTIPLY', T.math('SUBTRACT', h01, h00), fy)))
    # otherwise: h11 + (h01 - h11)(1 - fx) + (h10 - h11)(1 - fy)
    hi = T.math('ADD', h11, T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', h01, h11), T.math('SUBTRACT', 1.0, fx)),
                                    T.math('MULTIPLY', T.math('SUBTRACT', h10, h11), T.math('SUBTRACT', 1.0, fy))))
    upper = T.math('GREATER_THAN', T.math('ADD', fx, fy), 1.0)
    return T.mix_f(upper, lo, hi)


def _engine_gradient(T, img, terrain, gx, gy):
    """The ground's slope as the engine's shade_point takes it: central differences of
    terrain_height at +-0.5 grid, where terrain_height is linear over the two triangles of a
    cell split from (x+1, y) to (x, y+1).  So the slope is the triangles' own, blended across
    their edges over a grid unit, and never jumps.  Returns (dz/dx, dz/dy), metres per metre."""
    def height(x, y):
        return _triangle_height(T, img, terrain, x, y)

    inv = 1.0 / terrain.scale
    dx = T.math('SUBTRACT', height(T.math('ADD', gx, 0.5), gy), height(T.math('SUBTRACT', gx, 0.5), gy))
    dy = T.math('SUBTRACT', height(gx, T.math('ADD', gy, 0.5)), height(gx, T.math('SUBTRACT', gy, 0.5)))
    return T.math('MULTIPLY', dx, inv), T.math('MULTIPLY', dy, inv)


def _roughness_image(name, terrain):
    """formats.roughness_map as a float image, one texel per grid point (large terrains, whose
    coarse mesh can't carry it as a point attribute)."""
    import numpy as np
    w, h = terrain.w, terrain.h
    r = formats.roughness_map(terrain).reshape(h, w).astype(np.float32)
    img = bpy.data.images.new(name, w, h, alpha=False, float_buffer=True)
    try:
        img.colorspace_settings.name = 'Non-Color'
    except TypeError:
        pass
    px = np.empty((h, w, 4), dtype=np.float32)
    px[..., 0] = px[..., 1] = px[..., 2] = r
    px[..., 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'OPEN_EXR'
    try:
        img.pack()
    except RuntimeError:
        pass
    return img


def _noise_slope_image():
    """The noise table's differences, for the exact slope of the engine's value noise:
    R = table[j][i+1] - table[j][i], G = table[j+1][i] - table[j][i] (wrapping), B = table[j][i]."""
    import numpy as np
    img = bpy.data.images.get('Terragen noise slope')
    if img is not None and tuple(img.size) == (128, 128):
        return img
    src = _noise_table_image()
    t = np.empty(128 * 128 * 4, np.float32)
    src.pixels.foreach_get(t)
    t = t.reshape(128, 128, 4)[..., 0]
    img = bpy.data.images.new('Terragen noise slope', 128, 128, alpha=False, float_buffer=True)
    try:
        img.colorspace_settings.name = 'Non-Color'
    except TypeError:
        pass
    px = np.empty((128, 128, 4), np.float32)
    px[..., 0] = np.roll(t, -1, axis=1) - t
    px[..., 1] = np.roll(t, -1, axis=0) - t
    px[..., 2] = t
    px[..., 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'OPEN_EXR'
    try:
        img.pack()
    except RuntimeError:
        pass
    return img

def _noise_table_image():
    """The engine's value-noise table as a 128 x 128 float image (texel (i, j) = table[j][i])."""
    import numpy as np
    img = bpy.data.images.get('Terragen noise table')
    if img is not None and tuple(img.size) == (128, 128):
        return img
    st, t = 1, np.empty(0x4000, np.float32)
    for i in range(0x4000):                   # the C library's rand() after srand(1)
        st = (st * 214013 + 2531011) & 0xffffffff
        t[i] = np.float32(((st >> 16) & 0x7fff) * np.float32(1.0 / 32767.0)) - np.float32(0.5)
    img = bpy.data.images.new('Terragen noise table', 128, 128, alpha=False, float_buffer=True)
    try:
        img.colorspace_settings.name = 'Non-Color'
    except TypeError:
        pass
    px = np.empty((128, 128, 4), np.float32)
    px[..., 0] = px[..., 1] = px[..., 2] = t.reshape(128, 128)
    px[..., 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'OPEN_EXR'
    try:
        img.pack()
    except RuntimeError:
        pass
    return img


def build_surface_material(name, layers, terrain, edge=1.0, bump_strength=1.0, haze=None, pixel_angle=None, s=None,
                           sun_in_shader=False, large=False):
    """The terrain's material from its surface layers (see the module's notes)."""
    m = _new_material(name)
    T = _Tree(m.node_tree)
    scale = terrain.scale
    out = T.node('ShaderNodeOutputMaterial', (1800, 0))
    bsdf = T.node('ShaderNodeBsdfPrincipled', (1500, 0))
    _sock(bsdf.inputs, 'Roughness').default_value = 1.0
    try:
        _sock(bsdf.inputs, 'Specular IOR Level', 'Specular').default_value = 0.0
    except KeyError:
        pass
    HZ = _haze_nodes(T, haze) if haze and haze.get('engine') else None
    lit = bsdf.outputs[0]
    if ANALYTIC_AMBIENT and s is not None:
        add = T.node('ShaderNodeAddShader')
        T.link(bsdf.outputs[0], add.inputs[0])
        lit = add.outputs[0]
    T.link(_hazed(T, lit, haze, HZ), out.inputs['Surface'])

    # position in grid units (object space), altitude in grid units, slope as a tangent
    tc = T.node('ShaderNodeTexCoord', (-1800, 200))
    sep = T.node('ShaderNodeSeparateXYZ', (-1600, 200))
    T.link(tc.outputs['Object'], sep.inputs[0])
    gx = T.math('DIVIDE', sep.outputs[0], scale)
    gy = T.math('DIVIDE', sep.outputs[1], scale)
    alt = T.math('DIVIDE', sep.outputs[2], scale)
    grid = T.node('ShaderNodeCombineXYZ', (-1400, 200))
    T.link(gx, grid.inputs[0]); T.link(gy, grid.inputs[1])
    grid3 = T.node('ShaderNodeCombineXYZ', (-1400, 0))
    T.link(gx, grid3.inputs[0]); T.link(gy, grid3.inputs[1]); T.link(alt, grid3.inputs[2])

    # The engine shades the ground in small world-aligned cubes about a pixel across (sized by
    # powers of two), each one colour, and its layers' noise goes on down to that size: so the
    # layers are looked up at the centre of the cube holding the point, with a per-cube term.
    cell = grid3.outputs[0]
    fp = None
    if pixel_angle:
        camd = T.node('ShaderNodeCameraData', (-1800, 500))
        fp = _pixel_mul(T, _sock(camd.outputs, 'View Distance'), pixel_angle, CELL_PIXELS / scale)
        cs = T.math('POWER', 2.0, T.math('FLOOR', T.math('LOGARITHM', T.math('MAXIMUM', fp, 1e-3), 2.0)))
        v1 = T.node('ShaderNodeVectorMath', (-1200, 500), operation='SCALE')
        T.link(grid3.outputs[0], v1.inputs[0]); T.link(T.math('DIVIDE', 1.0, cs), _sock(v1.inputs, 'Scale'))
        v2 = T.node('ShaderNodeVectorMath', (-1000, 500), operation='FLOOR')
        T.link(v1.outputs[0], v2.inputs[0])
        v3 = T.node('ShaderNodeVectorMath', (-800, 500), operation='ADD')
        T.link(v2.outputs[0], v3.inputs[0]); v3.inputs[1].default_value = (0.5, 0.5, 0.5)
        if CELL_JITTER:
            # the engine shades each micropolygon at a random point inside it (cell_jitter,
            # 0x1001eb50: (hash + 0.5) * fp across and along), not its centre, so the finest
            # octaves of the cover noise differ from one cube to the next: snow on grass comes
            # out as single specks, not clumps
            wj = T.node('ShaderNodeTexWhiteNoise', (-1000, 700))
            wj.noise_dimensions = '3D'
            T.link(v2.outputs[0], wj.inputs['Vector'])
            jsep = T.node('ShaderNodeSeparateColor', (-900, 700))
            T.link(_sock(wj.outputs, 'Color'), jsep.inputs[0])
            jv = T.node('ShaderNodeCombineXYZ', (-850, 700))
            T.link(jsep.outputs[0], jv.inputs[0]); T.link(jsep.outputs[1], jv.inputs[1])
            jv.inputs[2].default_value = 0.5
            T.link(jv.outputs[0], v3.inputs[1])
        v4 = T.node('ShaderNodeVectorMath', (-600, 500), operation='SCALE')
        T.link(v3.outputs[0], v4.inputs[0]); T.link(cs, _sock(v4.inputs, 'Scale'))
        cell = v4.outputs[0]
        csep = T.node('ShaderNodeSeparateXYZ', (-400, 500))
        T.link(cell, csep.inputs[0])
        grid = T.node('ShaderNodeCombineXYZ', (-200, 500))
        T.link(csep.outputs[0], grid.inputs[0]); T.link(csep.outputs[1], grid.inputs[1])

    def fine_noise(seed):
        """Normal(0, 1) noise, one value per cube."""
        wn = T.node('ShaderNodeTexWhiteNoise')
        wn.noise_dimensions = '4D'
        T.link(cell, wn.inputs['Vector'])
        _sock(wn.inputs, 'W').default_value = seed * 7.31 + 0.17
        u = T.math('MINIMUM', T.math('MAXIMUM', _sock(wn.outputs, 'Value'), FINE_U), 1.0 - FINE_U)
        # the logistic quantile, scaled to unit spread
        return T.math('MULTIPLY', T.math('LOGARITHM', T.math('DIVIDE', u, T.math('SUBTRACT', 1.0, u)), math.e), 0.5513)

    tsize = float(max(terrain.w, terrain.h) - 1)

    def engine_noise(origin, fpv):
        """The engine's coverage noise sum at the cube centre, octaves faded out as it does
        (built in a node group of its own: Blender's time to add a node grows with the tree)."""
        ins = [('grid', 'VECTOR', grid.outputs[0])] + ([('fp', 'FLOAT', fpv)] if fpv is not None else [])
        G = T.group(name + ' cover noise', ins)
        fpv = G.inp.get('fp')
        img = _noise_table_image()
        sepg = G.node('ShaderNodeSeparateXYZ')
        G.link(G.inp['grid'], sepg.inputs[0])
        lv = G.math('LOGARITHM', G.math('DIVIDE', tsize, G.math('MAXIMUM', fpv, 1e-6)), 2.0) if fpv is not None else None
        if ENG_OCTAVES and fpv is not None:
            # the engine's last octave: floor(log2(4 w / fp) + 0.01), w the terrain's width in points
            nlast = G.math('FLOOR', G.math('ADD', G.math('LOGARITHM', G.math('DIVIDE', 4.0 * terrain.w, G.math('MAXIMUM', fpv, 1e-6)), 2.0), 0.01))
        total = None
        for k in range(22 if ENG_OCTAVES else 16):
            if lv is None and k > 10:
                break
            f = 2.0 ** k
            uv = []
            for a in range(2):
                o = (math.floor(origin[a]) % 128) * f % 128 + (origin[a] - math.floor(origin[a])) * f
                u = G.math('WRAP', G.math('MULTIPLY_ADD', sepg.outputs[a], f / tsize, o % 128.0), 128.0, 0.0)
                iu, sm, _ = axis(G, u)
                uv.append(G.math('ADD', iu, sm))
            v = lookup(G, img, uv[0], uv[1], 0)
            if lv is not None and ENG_OCTAVES:
                v = G.math('MULTIPLY', v, G.math('GREATER_THAN', G.math('ADD', nlast, 0.5), float(k)))
            elif lv is not None:
                w = G.math('MINIMUM', G.math('MAXIMUM', G.math('ADD', G.math('MULTIPLY', G.math('SUBTRACT', lv, float(k)), 0.5), 0.4), 0.0), 1.0)
                v = G.math('MULTIPLY', v, w)
            total = v if total is None else G.math('ADD', total, v)
        return G.finish([('n', total)])['n']

    def axis(G, u):
        """for a table coordinate u (already wrapped): its cell, smoothstep and the smoothstep's slope"""
        iu = G.math('FLOOR', u)
        fu = G.math('SUBTRACT', u, iu)
        f2 = G.math('MULTIPLY', fu, fu)
        sm = G.math('MULTIPLY', f2, G.math('MULTIPLY_ADD', fu, -2.0, 3.0))
        dsm = G.math('MULTIPLY', G.math('SUBTRACT', fu, f2), 6.0)
        return iu, sm, dsm

    def lookup(G, img, a, b, chan):
        """channel chan of img, Linear and wrapping, at table coordinates a, b (sockets); a linear
        lookup at a smoothstepped position is the engine's smoothstep blend"""
        cmb = G.node('ShaderNodeCombineXYZ')
        G.link(G.math('MULTIPLY_ADD', a, 1.0 / 128.0, 0.5 / 128.0), cmb.inputs[0])
        G.link(G.math('MULTIPLY_ADD', b, 1.0 / 128.0, 0.5 / 128.0), cmb.inputs[1])
        tex = G.node('ShaderNodeTexImage')
        tex.image = img; tex.interpolation = 'Linear'; tex.extension = 'REPEAT'
        G.link(cmb.outputs[0], tex.inputs['Vector'])
        bw = G.node('ShaderNodeSeparateColor') if 'ShaderNodeSeparateColor' in dir(bpy.types) else G.node('ShaderNodeSeparateRGB')
        G.link(_sock(tex.outputs, 'Color'), bw.inputs[0])
        return bw.outputs[chan]

    def tbl(G, ux, uy):
        """the engine's value noise at table coordinates (sockets, already wrapped)"""
        ix, sx_, _ = axis(G, ux)
        iy, sy_, _ = axis(G, uy)
        return lookup(G, _noise_table_image(), G.math('ADD', ix, sx_), G.math('ADD', iy, sy_), 0)

    def tbl_slope(G, ux, uy):
        """the exact slope (d/dx, d/dy) of the engine's value noise, from the difference table:
        along x the cell's x difference blended across y by its smoothstep, times the
        smoothstep's slope, and the same along y"""
        img = _noise_slope_image()
        ix, sx_, dx_ = axis(G, ux)
        iy, sy_, dy_ = axis(G, uy)
        ddx = lookup(G, img, ix, G.math('ADD', iy, sy_), 0)
        ddy = lookup(G, img, G.math('ADD', ix, sx_), iy, 1)
        return G.math('MULTIPLY', ddx, dx_), G.math('MULTIPLY', ddy, dy_)

    def table_coord(G, gs, a, f, off):
        """grid coordinate a (0 x, 1 y; gs its separated sockets) times f plus off, wrapped into
        the table (off folded first, so large origins keep their precision)"""
        o = (off * f) % 128.0
        return G.math('WRAP', G.math('MULTIPLY_ADD', gs.outputs[a], f, o), 128.0, 0.0)

    def bump_fbm(origin, fpv):
        """value_fbm at the cube: octaves 0 .. floor(log2(1/fp) + 0.01) of the table, gain 1"""
        ins = [('grid', 'VECTOR', grid.outputs[0])] + ([('fp', 'FLOAT', fpv)] if fpv is not None else [])
        G = T.group(name + ' bump strength noise', ins)
        fpv = G.inp.get('fp')
        gs = G.node('ShaderNodeSeparateXYZ')
        G.link(G.inp['grid'], gs.inputs[0])
        n = None if fpv is None else G.math('FLOOR', G.math('ADD', G.math('LOGARITHM', G.math('DIVIDE', 1.0, G.math('MAXIMUM', fpv, 1e-4)), 2.0), 0.01))
        total = None
        for k in range(BUMP_FBM_OCTAVES if fpv is not None else min(5, BUMP_FBM_OCTAVES)):
            f = 2.0 ** k
            v = tbl(G, table_coord(G, gs, 0, f, origin[0]), table_coord(G, gs, 1, f, origin[1]))
            if n is not None:
                v = G.math('MULTIPLY', v, G.math('GREATER_THAN', G.math('ADD', n, 0.5), float(k)))
            total = v if total is None else G.math('ADD', total, v)
        return G.finish([('n', total)])['n']

    himg = _height_image(name + ' heights', terrain) if (large or (ENGINE_GRAD and not terrain.curved)) else None
    gx_s, gy_s = _wrap_xy(T, gx, gy)       # for the terrain's shape (it may tile); the noise keeps gx, gy
    if large:
        # the coarse mesh can't carry the roughness at every point: read it from an image
        rv = T.node('ShaderNodeCombineXYZ')
        T.link(T.math('DIVIDE', T.math('ADD', gx_s, 0.5), float(terrain.w)), rv.inputs[0])
        T.link(T.math('DIVIDE', T.math('ADD', gy_s, 0.5), float(terrain.h)), rv.inputs[1])
        rtex = T.node('ShaderNodeTexImage')
        rtex.image = _roughness_image(name + ' roughness', terrain)
        rtex.interpolation = 'Linear'
        rtex.extension = 'EXTEND'
        T.link(rv.outputs[0], rtex.inputs['Vector'])
        rsep = T.node('ShaderNodeSeparateColor')
        T.link(rtex.outputs['Color'], rsep.inputs[0])
        rough = rsep.outputs[0]
        # the land itself: the flat coarse mesh lifted to the engine's triangles, diced by Cycles
        # to about a pixel (LARGE_PIXEL); grid units here are those of the undisplaced point
        disp = T.node('ShaderNodeDisplacement')
        disp.space = 'OBJECT'
        disp.inputs['Midlevel'].default_value = 0.0
        disp.inputs['Scale'].default_value = 1.0
        T.link(_triangle_height(T, himg, terrain, gx_s, gy_s),
               disp.inputs['Height'])
        T.link(disp.outputs[0], out.inputs['Displacement'])
        try:
            m.displacement_method = 'DISPLACEMENT'
        except AttributeError:
            m.cycles.displacement_method = 'DISPLACEMENT'
    else:
        rattr = T.node('ShaderNodeAttribute', (-1800, -400), attribute_name='tg_roughness')
        rough = _sock(rattr.outputs, 'Fac', 'Factor')

    # The slope the engine works with comes from its triangles (see _engine_gradient)
    geo = T.node('ShaderNodeNewGeometry', (-1800, -200))
    def obj_grad(normal_socket):
        vt = T.node('ShaderNodeVectorTransform', vector_type='NORMAL', convert_from='WORLD', convert_to='OBJECT')
        T.link(normal_socket, vt.inputs[0])
        ns = T.node('ShaderNodeSeparateXYZ')
        T.link(vt.outputs[0], ns.inputs[0])
        nz_ = T.math('MAXIMUM', ns.outputs[2], 0.01)
        return (T.math('DIVIDE', T.math('MULTIPLY', ns.outputs[0], -1.0), nz_),
                T.math('DIVIDE', T.math('MULTIPLY', ns.outputs[1], -1.0), nz_))
    sgx, sgy = obj_grad(geo.outputs['Normal'])                 # smooth surface
    tgx, tgy = obj_grad(_sock(geo.outputs, 'True Normal'))     # its triangles
    if ENGINE_GRAD and not terrain.curved:
        tgx, tgy = _engine_gradient(T, himg, terrain, gx_s, gy_s)
    gxs = T.math('ADD', T.math('MULTIPLY', tgx, TRI), T.math('MULTIPLY', sgx, 1.0 - TRI))
    gys = T.math('ADD', T.math('MULTIPLY', tgy, TRI), T.math('MULTIPLY', sgy, 1.0 - TRI))
    s_smooth = T.math('SQRT', T.math('ADD', T.math('MULTIPLY', sgx, sgx), T.math('MULTIPLY', sgy, sgy)))

    # (The engine also adds fractal detail to the terrain as it renders, which leaves small gaps
    # in snow and grass; drawing it here as noise in the slope scored worse against its renders.)
    cgx, cgy = gxs, gys
    slope = T.math('SQRT', T.math('ADD', T.math('MULTIPLY', cgx, cgx), T.math('MULTIPLY', cgy, cgy)))

    # The engine's bumps (0x10025d70): octaves l = 2 .. L of noise slope at 2^(l-4) cycles per
    # grid unit, each about BUMP_K * amp per axis (levels 2 and 3 at 0.2 and 0.6 of it), down to
    # L = max(4, floor(log2(1 / footprint)) + 6).  Each is read at the centre of the shading cube,
    # in x and y only: finer than the cube they change from cube to cube, and on a steep face
    # the cubes above one another read almost the same spot, so the grain runs down the face in
    # streaks.  Partial sums S[l] are kept so each slope test can stop at its own octave.
    if fp is not None:
        Lfin = T.math('MINIMUM', T.math('MAXIMUM', T.math('ADD', T.math('FLOOR', T.math('LOGARITHM', T.math('DIVIDE', 1.0, fp), 2.0)), 6.0), 4.0), 14.0)
    else:
        Lfin = T.val(10.0)
    S, E = {}, {}
    sx, sy = None, None
    bo = layers[0].bump_origin
    if ENGINE_BUMPS:
        # built in a node group of its own (Blender's time to add a node grows with the tree)
        G = T.group(name + ' bumps', [('grid', 'VECTOR', grid.outputs[0]), ('L', 'FLOAT', Lfin)])
        gs = G.node('ShaderNodeSeparateXYZ')
        G.link(G.inp['grid'], gs.inputs[0])
        gouts = []
    for l in range(2, 15):
        if ENGINE_BUMPS:
            # the engine's level l: the table's slope at 2^(l-4) cycles per grid unit, from the
            # base layer's bump origin, in units of BUMP_K (so the strengths below stay as fitted)
            on = G.math('GREATER_THAN', G.math('ADD', G.inp['L'], 0.5), float(l))     # octave drawn at all
            f = 2.0 ** (l - 4)
            gx_, gy_ = tbl_slope(G, table_coord(G, gs, 0, f, bo[0]), table_coord(G, gs, 1, f, bo[1]))
            # levels 2 and 3 come in at 0.2 and 0.6 (with the level below), then in full
            if l == 2:
                ex, ey = G.math('MULTIPLY', gx_, 0.2), G.math('MULTIPLY', gy_, 0.2)
            elif l == 3:
                ex = G.math('SUBTRACT', G.math('MULTIPLY', gx_, 0.6), G.math('MULTIPLY', S[2][0], 0.4))
                ey = G.math('SUBTRACT', G.math('MULTIPLY', gy_, 0.6), G.math('MULTIPLY', S[2][1], 0.4))
            else:
                ex, ey = gx_, gy_
            k = G.math('MULTIPLY', on, 1.0 / BUMP_K)
            ex, ey = G.math('MULTIPLY', ex, k), G.math('MULTIPLY', ey, k)
            E[l] = (ex, ey)
            sx = ex if sx is None else G.math('ADD', sx, ex)
            sy = ey if sy is None else G.math('ADD', sy, ey)
            S[l] = (sx, sy)
            gouts += [('S%dx' % l, sx), ('S%dy' % l, sy)] + ([('E%dx' % l, ex), ('E%dy' % l, ey)] if l >= 5 else [])
            continue
        on = T.math('GREATER_THAN', T.math('ADD', Lfin, 0.5), float(l))     # octave drawn at all
        # the engine's octave is the gradient of one noise (finite differences here), so a
        # cliff lit from the side shows thin light and dark lines that run down the face
        f = 2.0 ** (l - 4)
        vals = []
        for dx, dy in ((0.0, 0.0), (BUMP_EPS, 0.0), (0.0, BUMP_EPS)):
            nn = T.node('ShaderNodeTexNoise')
            nn.label = 'Bump octave %d' % l
            nn.noise_dimensions = '2D'
            if hasattr(nn, 'normalize'):
                nn.normalize = True
            v = T.node('ShaderNodeVectorMath', operation='MULTIPLY_ADD')
            T.link(grid.outputs[0], v.inputs[0])
            v.inputs[1].default_value = (f, f, f)
            v.inputs[2].default_value = (l * 7.31 + dx, l * 3.17 + dy, 0.0)
            T.link(v.outputs[0], nn.inputs['Vector'])
            _sock(nn.inputs, 'Scale').default_value = 1.0
            _sock(nn.inputs, 'Detail').default_value = 0.0
            vals.append(_sock(nn.outputs, 'Fac', 'Factor'))
        w = (0.2 if l == 2 else 0.6 if l == 3 else 1.0) / (BUMP_GRAD_SD * BUMP_EPS)
        ex = T.math('MULTIPLY', T.math('MULTIPLY', T.math('SUBTRACT', vals[1], vals[0]), w), on)
        ey = T.math('MULTIPLY', T.math('MULTIPLY', T.math('SUBTRACT', vals[2], vals[0]), w), on)
        E[l] = (ex, ey)
        sx = ex if sx is None else T.math('ADD', sx, ex)
        sy = ey if sy is None else T.math('ADD', sy, ey)
        S[l] = (sx, sy)
    if ENGINE_BUMPS:
        o = G.finish(gouts)
        S = {l: (o['S%dx' % l], o['S%dy' % l]) for l in range(2, 15)}
        E = {l: (o['E%dx' % l], o['E%dy' % l]) for l in range(5, 15)}


    def octave_sum(lev):
        """the bump octaves' slope (unit amp, x and y) from level 2 to min(lev, L)"""
        return S[max(2, min(14, lev))]

    def octave_sum_at(level):
        """octave_sum for a level that varies from point to point (a socket)"""
        bx, by = S[4]
        for l in range(5, 15):
            on = T.math('GREATER_THAN', T.math('ADD', level, 0.5), float(l))
            bx = T.math('ADD', bx, T.math('MULTIPLY', E[l][0], on))
            by = T.math('ADD', by, T.math('MULTIPLY', E[l][1], on))
        return bx, by

    def level_of(size):
        """surface_shade's octave for a feature size: floor(log2(1.1 / size) + 0.01) + 4, in [4, L]"""
        lv = T.math('ADD', T.math('FLOOR', T.math('ADD', T.math('LOGARITHM', T.math('DIVIDE', 1.1, T.math('MAXIMUM', size, 1e-6)), 2.0), 0.01)), 4.0)
        return T.math('MINIMUM', T.math('MAXIMUM', lv, 4.0), Lfin)

    def bumped_slope(level, amp_sock):
        bx, by = octave_sum(level) if isinstance(level, int) else octave_sum_at(level)
        k = T.math('MULTIPLY', amp_sock, BUMP_K * SLOPE_TEST_K)
        ax = T.math('ADD', cgx, T.math('MULTIPLY', bx, k))
        ay = T.math('ADD', cgy, T.math('MULTIPLY', by, k))
        return T.math('SQRT', T.math('ADD', T.math('MULTIPLY', ax, ax), T.math('MULTIPLY', ay, ay)))

    def knob(i, key, v):
        """a Value node holding one of layer i's settings, labelled so that the ground cover
        panel (cover.py) can change it in place: 'tg L<i> <key>'"""
        sock = T.val(float(v))
        sock.node.label = 'tg L%d %s' % (i, key)
        return sock

    def limits(lim, h, kn):
        """sum of exp(-t) over a layer's enabled limits, or None when it has none; kn: the
        limit's knobs (lo, hi, fuzz below, fuzz above), sockets."""
        if not lim:
            return None
        min_on, max_on = lim[0], lim[1]
        lo, hi, flo, fhi = kn
        terms = []
        if min_on:
            t = T.math('DIVIDE', T.math('SUBTRACT', h, lo), T.math('MAXIMUM', flo, 1e-4))
            terms.append(T.math('EXPONENT', T.math('MULTIPLY', T.math('MINIMUM', T.math('MAXIMUM', t, -5.0), 60.0), -1.0)))
        if max_on:
            t = T.math('DIVIDE', T.math('SUBTRACT', hi, h), T.math('MAXIMUM', fhi, 1e-4))
            terms.append(T.math('EXPONENT', T.math('MULTIPLY', T.math('MINIMUM', T.math('MAXIMUM', t, -5.0), 60.0), -1.0)))
        if not terms:
            return None
        return terms[0] if len(terms) == 1 else T.math('ADD', terms[0], terms[1])

    amp_cache = {}

    def amp_of(L):
        # ((roughness - 0.25) * MTER + 0.25) * BMAM, and in the engine times 2 sigmoid(4 (VARI *
        # fbm + 0.125)) at the bump origin plus (20, 30), and the same with ISOL at the origin
        if id(L) in amp_cache:
            return amp_cache[id(L)]
        a = T.math('MULTIPLY', T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', rough, 0.25), L.mter), 0.25), L.bump)
        if ENGINE_BUMPS:
            for var, (dx, dy) in ((L.bump_isol, (0.0, 0.0)), (L.bump_vari, (20.0, 30.0))):
                if var == 0.0:
                    continue
                q = T.math('MULTIPLY', T.math('ADD', T.math('MULTIPLY', bump_fbm((L.bump_origin[0] + dx, L.bump_origin[1] + dy), fp), var), 0.125), 4.0)
                q = T.math('MINIMUM', T.math('MAXIMUM', q, -100.0), 100.0)
                sig = T.math('DIVIDE', 1.0, T.math('ADD', 1.0, T.math('EXPONENT', T.math('MULTIPLY', q, -1.0))))
                a = T.math('MULTIPLY', a, T.math('MULTIPLY', sig, 2.0))
            if L.bump_nega:
                a = T.math('MULTIPLY', a, -1.0)
        amp_cache[id(L)] = a
        return a

    base = layers[0]
    rgb0 = T.node('ShaderNodeRGB')
    rgb0.label = 'tg L0 colour'
    rgb0.outputs[0].default_value = (*base.colour[:3], 1.0)
    colour = rgb0.outputs[0]
    amp = amp_of(base)
    masks = [None] * len(layers)          # None = covers everywhere (the base)
    for i, L in enumerate(layers):
        if i == 0:
            continue
        frame_y = -600 - 300 * i
        # coverage noise, seeded by the layer's noise origin
        noise = T.node('ShaderNodeTexNoise', (-1000, frame_y))
        noise.label = 'Coverage: ' + (L.name or 'layer %d' % i)
        if hasattr(noise, 'noise_type'):
            noise.noise_type = 'FBM'
        if hasattr(noise, 'normalize'):
            noise.normalize = True
        smallest = max(L.smallest, 1e-3)
        _sock(noise.inputs, 'Scale').default_value = 1.0 / NOISE_SIZE
        _sock(noise.inputs, 'Detail').default_value = max(0.0, min(15.0, math.log2(NOISE_SIZE / (smallest * 0.5))))
        _sock(noise.inputs, 'Roughness').default_value = 0.7071
        _sock(noise.inputs, 'Lacunarity').default_value = 2.0
        off = T.node('ShaderNodeVectorMath', (-1200, frame_y), operation='ADD')
        T.link(grid.outputs[0], off.inputs[0])
        o = L.origin
        off.inputs[1].default_value = tuple((v % 4096.0) * 1.3 for v in o)
        T.link(off.outputs[0], noise.inputs['Vector'])
        fac = _sock(noise.outputs, 'Fac', 'Factor')
        # The engine's coverage (0x10026a20) is sigmoid(4 (k n + 2 (1 + k) (th - 0.5))), k the
        # layer's VARI, n its noise: a threshold 0.5 - k n / (2 (1 + k)) and an edge 1 / (8 (1 + k))
        # in th.  n is scaled so that at k = 1 the threshold is Normal(NOISE_MEAN, NOISE_SD).
        k = max(L.variation, 0.0) if L.variation else 1.0
        kv = knob(i, 'variation', k)
        kk = T.math('MULTIPLY', T.math('DIVIDE', kv, T.math('ADD', kv, 1.0)), 2.0)
        kkf = (k / (1.0 + k)) / 0.5        # the same, fixed (the older noise models below)
        cov_k = knob(i, 'coverage', L.coverage)
        kn = {}
        for nm, lim in (('alt', L.alt), ('slope', L.slope)):
            if lim:
                kn[nm] = tuple(knob(i, '%s %s' % (nm, part), lim[j])
                               for j, part in ((2, 'min'), (3, 'max'), (4, 'fuzz min'), (5, 'fuzz max')))
        if ENGINE_NOISE:
            N = T.math('ADD', engine_noise(L.origin, fp), ENG_BIAS)
            if not (ENG_OCTAVES and fp is not None):
                N = T.math('ADD', N, T.math('MULTIPLY', fine_noise(i), ENG_WHITE))
            n = T.math('SUBTRACT', 0.5, T.math('MULTIPLY', N, T.math('MULTIPLY', kk, 0.25)))
        elif COV_OCTAVES and fp is not None:
            # The engine's noise (value_fbm, 0x10020290) adds octaves of equal strength from
            # NOISE_SIZE down to a quarter of the footprint, so close to the camera it has more
            # of them: a wider spread (and mean), and patches at every size down to the pixel.
            # Octaves no finer than the shading cube are Blender's fBm with roughness 1, read at
            # the cube's centre; the one or two finer ones change from cube to cube.
            if hasattr(noise, 'normalize'):
                noise.normalize = False
            _sock(noise.inputs, 'Roughness').default_value = 1.0
            n_c = T.math('ADD', T.math('FLOOR', T.math('LOGARITHM', T.math('DIVIDE', NOISE_SIZE, cs), 2.0)), 1.0)
            n_c = T.math('MINIMUM', T.math('MAXIMUM', n_c, 1.0), 16.0)
            T.link(T.math('SUBTRACT', n_c, 1.0), _sock(noise.inputs, 'Detail'))
            n_t = T.math('ADD', T.math('FLOOR', T.math('LOGARITHM', T.math('DIVIDE', 4.0 * NOISE_SIZE, T.math('MAXIMUM', fp, 1e-6)), 2.0)), 1.0)
            n_f = T.math('MAXIMUM', T.math('SUBTRACT', n_t, n_c), 0.0)
            sd1 = NOISE_SD * 4.0 / math.sqrt(COV_REF_OCTAVES)
            mu1 = (0.5 - NOISE_MEAN) * 4.0 / COV_REF_OCTAVES
            N = T.math('MULTIPLY', fac, sd1 / FBM_OCTAVE_SD)
            N = T.math('ADD', N, T.math('MULTIPLY', fine_noise(i), T.math('MULTIPLY', T.math('SQRT', n_f), sd1)))
            if COV_MEAN_GROWS:
                N = T.math('ADD', N, T.math('MULTIPLY', n_t, mu1))
            else:
                N = T.math('ADD', N, mu1 * COV_REF_OCTAVES)
            n = T.math('SUBTRACT', 0.5, T.math('MULTIPLY', N, kkf / 4.0))
        else:
            z = T.math('MULTIPLY', T.math('SUBTRACT', fac, 0.5), math.sqrt(1.0 - FINE_W) / FBM_SD)
            z = T.math('ADD', z, T.math('MULTIPLY', fine_noise(i), math.sqrt(FINE_W)))
            n = T.math('ADD', T.math('MULTIPLY', z, NOISE_SD * kkf), 0.5 - (0.5 - NOISE_MEAN) * kkf)
        layer_edge = T.math('DIVIDE', edge / 8.0, T.math('ADD', kv, 1.0))
        sloped = L.slope and (L.slope[0] or L.slope[1]) and 0 <= L.parent < len(layers)

        def coverage_at(level):
            th = cov_k
            sl = slope
            if sloped:
                # tested with the parent's bumps in, down to the given octave
                sl = bumped_slope(level, amp_of(layers[L.parent]))
            for nm, lim, h in (('alt', L.alt, alt), ('slope', L.slope, sl)):
                d = limits(lim, h, kn.get(nm))
                if d is not None:
                    th = T.math('SUBTRACT', th, d)
            x = T.math('DIVIDE', T.math('SUBTRACT', th, n), T.math('MAXIMUM', layer_edge, 1e-4))
            return T.math('DIVIDE', 1.0, T.math('ADD', 1.0, T.math('EXPONENT', T.math('MULTIPLY', T.math('MINIMUM', T.math('MAXIMUM', x, -60.0), 60.0), -1.0))))

        if sloped and fp is not None and TWO_PASS:
            # surface_shade (0x10026370) tests a child twice.  First at the octave of its smallest
            # features (or the footprint, if larger; 1 at most); layer_coverage then turns that
            # coverage c into a size r = -0.25 ln(1 - c) * smallest (smallest itself once c is
            # 0.98 or more), and the second test, the one used, is at r's octave: where the
            # layer barely covers, r is tiny and the test takes in every bump octave down to
            # the footprint, so the edges of snow and grass break up into specks.
            s1 = T.math('MINIMUM', T.math('MAXIMUM', fp, smallest), 1.0)
            c1 = coverage_at(level_of(s1))
            r = T.math('MULTIPLY', T.math('LOGARITHM', T.math('MAXIMUM', T.math('SUBTRACT', 1.0, T.math('MINIMUM', c1, 1.0 - math.exp(-4.0))), 1e-9), math.e), -0.25 * smallest)
            lev2 = level_of(r)
            cov = coverage_at(lev2)
        elif sloped:
            cov = coverage_at(max(4, int(math.floor(math.log2(1.1 / smallest) + 0.01)) + 4))
        else:
            cov = coverage_at(4)
        pm = masks[L.parent] if 0 <= L.parent < len(masks) else None
        if pm is not None:
            cov = T.math('MULTIPLY', cov, pm)
        masks[i] = cov
        colour = T.mix_rgb(cov, colour, tuple(L.colour))
        colour.node.label = 'tg L%d colour' % i
        amp = T.mix_f(cov, amp, amp_of(L))
    if HZ:
        colour = tint(T, colour, HZ)
        T.link(colour, _sock(bsdf.inputs, 'Base Color'))
    elif isinstance(colour, tuple):
        _sock(bsdf.inputs, 'Base Color').default_value = (*colour, 1.0)
    else:
        T.link(colour, _sock(bsdf.inputs, 'Base Color'))

    # The shading normal: the triangles' slope plus the bumps, all octaves to L; the fine ones
    # (from level 6) grow with the slope they sit on, so cliffs keep their grain
    k = T.math('MULTIPLY', amp, BUMP_K * BUMP_SHADE * bump_strength)
    bx, by = S[14]
    fx = T.math('SUBTRACT', bx, S[5][0])
    fy = T.math('SUBTRACT', by, S[5][1])
    kf = T.math('MULTIPLY', k, T.math('MULTIPLY', s_smooth, BUMP_SLOPE))
    shx = T.math('ADD', T.math('MULTIPLY', tgx, SHADE_TRI), T.math('MULTIPLY', sgx, 1.0 - SHADE_TRI))
    shy = T.math('ADD', T.math('MULTIPLY', tgy, SHADE_TRI), T.math('MULTIPLY', sgy, 1.0 - SHADE_TRI))
    mx = T.math('ADD', shx, T.math('ADD', T.math('MULTIPLY', bx, k), T.math('MULTIPLY', fx, kf)))
    my = T.math('ADD', shy, T.math('ADD', T.math('MULTIPLY', by, k), T.math('MULTIPLY', fy, kf)))
    nv = T.node('ShaderNodeCombineXYZ')
    T.link(T.math('MULTIPLY', mx, -1.0), nv.inputs[0]); T.link(T.math('MULTIPLY', my, -1.0), nv.inputs[1])
    nv.inputs[2].default_value = 1.0
    nrm = T.node('ShaderNodeVectorMath', operation='NORMALIZE')
    T.link(nv.outputs[0], nrm.inputs[0])
    tw = T.node('ShaderNodeVectorTransform', vector_type='NORMAL', convert_from='OBJECT', convert_to='WORLD')
    T.link(nrm.outputs[0], tw.inputs[0])
    T.link(tw.outputs[0], _sock(bsdf.inputs, 'Normal'))
    if ANALYTIC_AMBIENT and s is not None:
        amb = ambient(T, s, colour, tw.outputs[0])
        if sun_in_shader:
            a2 = T.node('ShaderNodeAddShader')
            T.link(amb, a2.inputs[0])
            T.link(sun_light(T, s, terrain, colour, tw.outputs[0]), a2.inputs[1])
            amb = a2.outputs[0]
        if LAND_LIGHT_CAMERA_ONLY:
            # the land's own light is for the camera and reflections only: Cycles would otherwise
            # take its lit slopes as lamps shining on the rest of it, which brightened faces in
            # shade (cu2's backlit rock, 29% over the engine's); the engine has no such light
            mx = T.node('ShaderNodeMixShader')
            T.link(T.node('ShaderNodeLightPath').outputs['Is Diffuse Ray'], mx.inputs[0])
            T.link(amb, mx.inputs[1])
            amb = mx.outputs[0]
            cm = getattr(m, 'cycles', None)
            if cm is not None and hasattr(cm, 'emission_sampling'):
                cm.emission_sampling = 'NONE'
            elif cm is not None and hasattr(cm, 'sample_as_light'):
                cm.sample_as_light = False
        T.link(amb, add.inputs[1])
    m['terragen_layers'] = [L.name for L in layers]
    return m


# ---------------------------------------------------------------------------------- water
def atmosphere_dim(s):
    """Per channel, how much the denser or thinner air of the atmosphere dims the light on the
    ground compared with Standard_average.atm's (1 for that)."""
    m = 1.0 / math.sin(math.radians(max(s['sun_alt'], 5.0)))
    out = []
    for c in range(3):
        t = ATM_DIM[0] * (s['haze_density'] - 0.2) + ATM_DIM[1] * (s['sky_density'] * s['sky_colour'][c] - 0.2 * SKY_STD[c])
        out.append(max(0.05, min(2.0, math.exp(-t * m))))
    return tuple(out)


def ground_light(s):
    """Light on flat white ground in this importer's units: the sun plus the sky's ambient."""
    tr = sun_transmittance(s['sun_alt'])
    dim = atmosphere_dim(s)
    zen, hor = sky_colours(s)
    sun = SUN_K * s['sun_strength'] / 1.5 * max(math.sin(math.radians(s['sun_alt'])), 0.0)
    return tuple(dim[c] * (sun * s['sun_colour'][c] * tr[c] + SKY_AMBIENT * (zen[c] + 0.06 * (hor[c] - zen[c])))
                 for c in range(3))


def engine_haze(s, terrain):
    """The engine's own haze terms (atmosphere.Atmosphere.haze_terms) for the shaders, with the
    sun's light taken halfway between the camera and the ground."""
    from . import atmosphere
    A = atmosphere.Atmosphere(s, terrain.w, terrain.h, terrain.scale)
    hs = sorted(float(v) for v in terrain.heights)
    ground = hs[len(hs) // 2] / terrain.scale
    h0 = 0.5 * (s['camera'][2] / terrain.scale + ground)
    out = {'scale': terrain.scale, 'engine': True, 'terms': A.haze_terms(h0), 'sun': A.sun,
           'sunrad': A.sunrad, 'glow': A.glow, 'glow_power': A.glow_power, 'atmosphere': A}
    if AIR_SHADOW and s.get('air_shadows', True) and s['sun_alt'] > 0.0:
        # the sun's part of the light each layer adds (what the terrain's shadows take away):
        # the haze's is the part times the glow (addp), the blue sky's is BCOL S of BCOL (S + K)
        S = [A.stre * c for c in A.sun_colour(h0)]
        sun_add = []
        for k in range(3):
            if A.on[k]:
                sun_add.append(tuple(A.blue[c] * S[c] / A.L[1] for c in range(3)) if k == 1 else (0.0,) * 3)
        out['sun_add'] = sun_add
        out['shadow'] = _shadow_image(terrain, s['sun_heading'], s['sun_alt'])
    return out


def shadow_heights(heights, heading, alt, upstream=False):
    """The engine's map of the terrain's shadow in the air (built at 0x1002a880, read by
    0x10032a40): for each grid point, the height (grid units) below which the air there is in the
    terrain's shadow.  It walks lines of grid points toward the sun, one column (or row) at a
    time, keeping the higher of the ground and the shadow from the point before, less the sun's
    rise over that step.  heights: (h, w) array in grid units.  upstream: instead, the shadow
    that reaches each grid point from the points toward the sun, not counting its own ground (the
    land's own shadow, as shadow_toward_sun at 0x1002cc50 walks it); very low where none does."""
    import numpy as np
    H = np.asarray(heights, dtype=np.float64)
    h, w = H.shape
    hd = math.radians(heading)
    sx, sy = math.sin(hd), math.cos(hd)          # toward the sun, in (column, row)
    rise = math.tan(math.radians(alt))
    out = H.copy()
    if abs(sx) >= abs(sy):
        n, H2, o2 = w, H.T, out.T                # walk columns: lines along x
        step, side, d = 1.0 / abs(sx), sx, sy / abs(sx)
    else:
        n, H2, o2 = h, H, out
        step, side, d = 1.0 / abs(sy), sy, sx / abs(sy)
    m = H2.shape[1]
    idx = np.arange(m, dtype=np.float64)
    order = range(n - 2, -1, -1) if side > 0 else range(1, n)
    prev = (lambda i: i + 1) if side > 0 else (lambda i: i - 1)
    up = np.full_like(out, -1e4)
    u2 = up.T if abs(sx) >= abs(sy) else up
    for i in order:
        p = o2[prev(i)]
        q = idx + d
        ok = (q >= 0) & (q <= m - 1)
        q0 = np.clip(np.floor(q).astype(int), 0, m - 2)
        f = np.clip(q - q0, 0.0, 1.0)
        v = p[q0] * (1 - f) + p[q0 + 1] * f - rise * step
        u2[i] = np.where(ok, v, -1e4)
        o2[i] = np.where(ok, np.maximum(H2[i], v), H2[i])
    return up if upstream else out


SHADOW_OFFSET = 1000.0      # stored in the shadow image above this, so that past the terrain (0) is lit


def _shadow_image(terrain, heading, alt, upstream=False):
    """shadow_heights as a float image, one texel per grid point: (image, w, h)."""
    import numpy as np
    w, h = terrain.w, terrain.h
    z = np.asarray(terrain.heights, dtype=np.float64).reshape(h, w) / terrain.scale
    if _TILE is not None:
        # the terrain repeats: work the shadows out on it padded with itself, so that shadows
        # cross the joins, and keep the middle
        M = min(TILE_SHADOW_PAD, w - 1, h - 1)
        zp = np.pad(z[:-1, :-1], M, mode='wrap')
        shp = shadow_heights(zp, heading, alt, upstream)
        sh_ = shp[M:M + h, M:M + w]
    else:
        sh_ = shadow_heights(z, heading, alt, upstream)
    sh = np.maximum(sh_, -SHADOW_OFFSET + 1.0).astype(np.float32) + SHADOW_OFFSET
    img = bpy.data.images.new('Terragen land shadow' if upstream else 'Terragen air shadow', w, h, alpha=False,
                              float_buffer=True)
    try:
        img.colorspace_settings.name = 'Non-Color'
    except TypeError:
        pass
    px = np.empty((h, w, 4), dtype=np.float32)
    px[..., 0] = px[..., 1] = px[..., 2] = sh
    px[..., 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'OPEN_EXR'
    try:
        img.pack()
    except RuntimeError:
        pass
    return img, w, h


def haze_settings(s, scale):
    """(Before the engine's haze was ported: kept for comparison.)  The engine's aerial haze, as two parts (haze and blue sky), each a list of
    (light added per grid unit, light taken away per grid unit, half-height) at sea level;
    see HAZE_SCATTER."""
    g = tuple(x * k for x, k in zip(ground_light(s), HAZE_LIGHT_K))
    hz = (tuple(HAZE_SCATTER[0] * s['haze_density'] * s['haze_colour'][c] * g[c] for c in range(3)),
          tuple(HAZE_EXTINCT[0] * s['haze_density'] for c in range(3)),
          max(s['haze_half_height'], 1e-3))
    sk = (tuple(HAZE_SCATTER[1] * s['sky_density'] * s['sky_colour'][c] * g[c] for c in range(3)),
          tuple(HAZE_EXTINCT[1] * s['sky_density'] * s['sky_colour'][c] for c in range(3)),
          max(s['sky_half_height'], 1e-3))
    return {'scale': scale, 'parts': (hz, sk)}


HAZE_RAY = True            # haze over the ray that reached the point (Ray Length): for land seen in the water
                          # that is from the water to the land, as the engine's water_reflected_colour has
                          # land_leaf haze it (the camera's haze on the water is added after); False: from the camera
HAZE_STEPS = True       # the haze's optical depth as the engine marches it (64-unit steps, each at its middle's height)
AIR_SHADOW = True       # the terrain's shadows in the air (ATSH): the sun's light in the haze, only where it reaches
AIR_SHADOW_N = 8        # points along the ray at which the shadow is looked up


def _stepped_depth(m, d, hc, s, hh):
    """The optical depth (times L) of one haze layer along a ray of length d from the camera at
    height hc, falling s per unit length, as the engine's march sums it (atmosphere.py):
    64-unit steps from the camera and a part step at the far end, each counting
    max(0.5 ** (h / hh) - 1/64, 0) times its length at its middle's height h.  The full steps'
    densities are a geometric series, summed in closed form from the densest end.  m(op, a, b)
    is ShaderNodeMath's operation (nodes, or numpy for the tests)."""
    ln2 = math.log(2.0)
    n = m('FLOOR', m('DIVIDE', d, STEP_LEN))
    rem = m('SUBTRACT', d, m('MULTIPLY', n, STEP_LEN))
    sp = m('GREATER_THAN', s, 0.0)
    ss = m('ADD', s, m('SUBTRACT', m('MULTIPLY', sp, 2e-6), 1e-6))         # never 0
    # step k counts while hc - s (64 k + 32) < 6 hh, i.e. k > A going down, k < A going up
    A = m('MINIMUM', m('MAXIMUM', m('DIVIDE', m('SUBTRACT', m('SUBTRACT', hc, m('MULTIPLY', s, 0.5 * STEP_LEN)), 6.0 * hh),
                                              m('MULTIPLY', ss, STEP_LEN)), -1e6), 1e6)
    last = m('SUBTRACT', n, 1.0)
    k0 = m('MULTIPLY', sp, m('MAXIMUM', m('ADD', m('FLOOR', A), 1.0), 0.0))
    up_k1 = m('MINIMUM', last, m('SUBTRACT', m('CEIL', A), 1.0))
    k1 = m('ADD', m('MULTIPLY', sp, last), m('MULTIPLY', m('SUBTRACT', 1.0, sp), up_k1))
    cnt = m('MAXIMUM', m('ADD', m('SUBTRACT', k1, k0), 1.0), 0.0)
    # the densest step: the last one going down, the first going up
    ke = m('ADD', m('MULTIPLY', sp, k1), m('MULTIPLY', m('SUBTRACT', 1.0, sp), k0))
    he = m('SUBTRACT', hc, m('MULTIPLY', s, m('ADD', m('MULTIPLY', ke, STEP_LEN), 0.5 * STEP_LEN)))
    rho_e = m('POWER', 2.0, m('MINIMUM', m('DIVIDE', he, -hh), 30.0))
    r = m('POWER', 2.0, m('DIVIDE', m('ABSOLUTE', s), -hh / STEP_LEN))      # 2 ** (-64 |s| / hh)
    one_r = m('SUBTRACT', 1.0, r)
    small = m('LESS_THAN', one_r, 1e-4)
    geo = m('DIVIDE', m('SUBTRACT', 1.0, m('POWER', r, cnt)), m('ADD', one_r, m('MULTIPLY', small, 1.0)))
    # near r = 1 (float precision): cnt (1 - (cnt - 1) (1 - r) / 2)
    near = m('MULTIPLY', cnt, m('SUBTRACT', 1.0, m('MULTIPLY', m('SUBTRACT', cnt, 1.0), m('MULTIPLY', one_r, 0.5))))
    geo = m('ADD', m('MULTIPLY', small, near), m('MULTIPLY', m('SUBTRACT', 1.0, small), geo))
    full = m('SUBTRACT', m('MULTIPLY', m('MULTIPLY', rho_e, geo), STEP_LEN), cnt)
    full = m('MULTIPLY', full, m('GREATER_THAN', cnt, 0.5))
    hm = m('SUBTRACT', hc, m('MULTIPLY', s, m('ADD', m('MULTIPLY', n, STEP_LEN), m('MULTIPLY', rem, 0.5))))
    part = m('MULTIPLY', m('MAXIMUM', m('SUBTRACT', m('POWER', 2.0, m('MINIMUM', m('DIVIDE', hm, -hh), 30.0)), 1.0 / 64.0), 0.0), rem)
    return m('MAXIMUM', m('ADD', full, part), 0.0)


STEP_LEN = 64.0


def _pixel_mul(T, dist, pixel_angle, k):
    """dist times the angle one pixel spans times k: a node labelled 'tg pixel angle' that
    keeps k, so that a change of projection (panorama.py) can set the pixel's angle again."""
    out = T.math('MULTIPLY', dist, pixel_angle * k)
    n = out.node
    n.label = 'tg pixel angle'
    n['tg_k'] = float(k)
    n['tg_pixel_angle'] = float(pixel_angle)
    return out


def _ray_distance(T):
    """How far the ray that reached the point came: from the camera, or (HAZE_RAY) from the
    water it was reflected off."""
    if HAZE_RAY:
        return T.node('ShaderNodeLightPath').outputs['Ray Length']
    return _sock(T.node('ShaderNodeCameraData').outputs, 'View Distance')


def _air_lit(T, haze, geo, psep, d):
    """How much of the ray to the point runs through air the sun reaches (0 to 1): the engine's
    haze steps along the ray and, where the air is lower than shadow_heights there (with a grid
    unit's ramp), leaves out the sun's light.  Here AIR_SHADOW_N points along the ray, weighted
    by the haze's density at their heights."""
    img, w, h = haze['shadow']
    scale = haze['scale']
    hh = haze['terms'][0][0]
    isep = T.node('ShaderNodeSeparateXYZ')
    T.link(geo.outputs['Incoming'], isep.inputs[0])
    px, py, pz = (T.math('DIVIDE', psep.outputs[i], scale) for i in range(3))     # grid units
    num = den = None
    for k in range(AIR_SHADOW_N):
        t = T.math('MULTIPLY', d, (k + 0.5) / AIR_SHADOW_N)
        x = T.math('ADD', px, T.math('MULTIPLY', isep.outputs[0], t))
        y = T.math('ADD', py, T.math('MULTIPLY', isep.outputs[1], t))
        z = T.math('ADD', pz, T.math('MULTIPLY', isep.outputs[2], t))
        x, y = _wrap_xy(T, x, y)
        v = T.node('ShaderNodeCombineXYZ')
        T.link(T.math('DIVIDE', T.math('ADD', x, 0.5), float(w)), v.inputs[0])
        T.link(T.math('DIVIDE', T.math('ADD', y, 0.5), float(h)), v.inputs[1])
        tex = T.node('ShaderNodeTexImage')
        tex.image = img
        tex.interpolation = 'Linear'
        tex.extension = 'CLIP'                       # past the terrain: 0, so lit
        T.link(v.outputs[0], tex.inputs['Vector'])
        sc = T.node('ShaderNodeSeparateColor')
        T.link(tex.outputs['Color'], sc.inputs[0])
        top = T.math('SUBTRACT', sc.outputs[0], SHADOW_OFFSET)
        lk = T.math('ADD', T.math('SUBTRACT', z, top), 1.0, clamp=True)
        wk = T.math('POWER', 2.0, T.math('MINIMUM', T.math('DIVIDE', z, -hh), 30.0))
        num = T.math('MULTIPLY', lk, wk) if num is None else T.math('MULTIPLY_ADD', lk, wk, num)
        den = wk if den is None else T.math('ADD', den, wk)
    return T.math('DIVIDE', num, T.math('MAXIMUM', den, 1e-9))


def _haze_nodes(T, haze):
    """The engine's haze between the camera and the shaded point (atmosphere.py), integrated
    along the ray through air that thins with height: per channel, the share of the point's light
    that gets through (trans) and the light added on the way (add, in Blender's units)."""
    scale = haze['scale']
    d = T.math('DIVIDE', _ray_distance(T), scale)            # grid units
    geo = T.node('ShaderNodeNewGeometry')
    psep = T.node('ShaderNodeSeparateXYZ')
    T.link(geo.outputs['Position'], psep.inputs[0])
    isep = T.node('ShaderNodeSeparateXYZ')
    T.link(geo.outputs['Incoming'], isep.inputs[0])
    hp = T.math('DIVIDE', psep.outputs[2], scale)
    rise = T.math('MULTIPLY', isep.outputs[2], d)          # camera height - point height
    hc = T.math('ADD', hp, rise)
    # the glow round the sun (0x1001b450), toward the point
    dot = T.node('ShaderNodeVectorMath', operation='DOT_PRODUCT')
    T.link(geo.outputs['Incoming'], dot.inputs[0])
    dot.inputs[1].default_value = tuple(-v for v in haze['sun'])
    ang = T.math('MAXIMUM', T.math('ARCCOSINE', T.math('MINIMUM', T.math('MAXIMUM', _sock(dot.outputs, 'Value'), -1.0), 1.0)),
                 haze['sunrad'])
    M = 256.0 * haze['glow']
    ph = T.math('MULTIPLY', T.math('SUBTRACT', 1.0, T.math('EXPONENT', T.math('DIVIDE', T.math(
        'POWER', T.math('DIVIDE', haze['glow'], ang), haze['glow_power']), -M))), M)
    lit = _air_lit(T, haze, geo, psep, d) if haze.get('shadow') and haze['terms'] else None   # no haze: nothing to shadow
    sun_add = haze.get('sun_add') or [(0.0,) * 3] * len(haze['terms'])
    tau, add = [None] * 3, [None] * 3
    acc = lambda a, b: b if a is None else T.math('ADD', a, b)
    for (hh, ext, a0, a1), sa in zip(haze['terms'], sun_add):
        # optical depth = d (rho(camera) (1 - exp(-x)) / x - 1/64), x = ln2 (h_point - h_camera) / hh
        if HAZE_STEPS:
            od = _stepped_depth(T.math, d, hc, T.math('DIVIDE', rise, T.math('MAXIMUM', d, 1e-6)), hh)
        else:
            rho_c = T.math('POWER', 2.0, T.math('MINIMUM', T.math('DIVIDE', hc, -hh), 30.0))
            x = T.math('MULTIPLY', rise, -math.log(2.0) / hh)
            x = T.math('MINIMUM', T.math('MAXIMUM', x, -30.0), 30.0)
            small = T.math('LESS_THAN', T.math('ABSOLUTE', x), 1e-3)
            xs = T.math('ADD', x, T.math('MULTIPLY', small, 1e-3))
            g = T.math('DIVIDE', T.math('SUBTRACT', 1.0, T.math('EXPONENT', T.math('MULTIPLY', xs, -1.0))), xs)
            od = T.math('MAXIMUM', T.math('MULTIPLY', d, T.math('SUBTRACT', T.math('MULTIPLY', rho_c, g), 1.0 / 64.0)), 0.0)
        for c in range(3):
            if ext[c]:
                tau[c] = acc(tau[c], T.math('MULTIPLY', od, ext[c]))
            if a0[c] or a1[c]:
                if lit is None:
                    q = T.math('MULTIPLY', od, T.math('ADD', T.math('MULTIPLY', ph, a1[c] / LIGHT_K), a0[c] / LIGHT_K))
                else:
                    # the sun's part only where the air is lit: ph a1 lit + a0 - sa (1 - lit)
                    sun = T.math('ADD', T.math('MULTIPLY', ph, a1[c] / LIGHT_K), sa[c] / LIGHT_K)
                    q = T.math('MULTIPLY', od, T.math('ADD', T.math('MULTIPLY', sun, lit), (a0[c] - sa[c]) / LIGHT_K))
                add[c] = acc(add[c], q)
    trans, light = [], []
    for c in range(3):
        if tau[c] is None:
            trans.append(T.val(1.0)); light.append(add[c] if add[c] is not None else T.val(0.0)); continue
        tc = T.math('MAXIMUM', tau[c], 1e-5)
        t = T.math('EXPONENT', T.math('MULTIPLY', tc, -1.0))
        trans.append(t)
        # light added along the way, less what is lost again before the camera
        light.append(T.math('DIVIDE', T.math('MULTIPLY', add[c], T.math('SUBTRACT', 1.0, t)), tc) if add[c] is not None else T.val(0.0))
    tavg = T.math('MAXIMUM', T.math('MULTIPLY', T.math('ADD', T.math('ADD', trans[0], trans[1]), trans[2]), 1.0 / 3.0), 1e-5)
    tint = T.node('ShaderNodeCombineXYZ')
    em = T.node('ShaderNodeCombineXYZ')
    lost = T.math('MAXIMUM', T.math('SUBTRACT', 1.0, tavg), 1e-5)
    for c, axis in enumerate('XYZ'):
        T.link(T.math('DIVIDE', trans[c], tavg), tint.inputs[axis])
        T.link(T.math('DIVIDE', light[c], lost), em.inputs[axis])
    return {'tavg': tavg, 'tint': tint.outputs[0], 'emit': em.outputs[0]}


def tint(T, colour, H):
    """colour (a socket or an rgb tuple) times the haze's per-channel tint (see _hazed)."""
    if not H:
        return colour
    n = T.node('ShaderNodeVectorMath', operation='MULTIPLY')
    if isinstance(colour, tuple):
        n.inputs[0].default_value = tuple(colour[:3])
    else:
        T.link(colour, n.inputs[0])
    T.link(H['tint'], n.inputs[1])
    return n.outputs[0]


def _hazed(T, shader, haze, H=None):
    """Adds the haze between the camera and the point: light scattered in along the way and
    light lost, through air that thins with height (integrated exactly along the ray).  With the
    engine's haze, H = _haze_nodes(); a shader can only be dimmed evenly, so the colour of what
    it takes away is put on the surface's colour beforehand (tint())."""
    if not haze:
        return shader
    if haze.get('engine'):
        H = H or _haze_nodes(T, haze)
        em = T.node('ShaderNodeEmission')
        T.link(H['emit'], em.inputs['Color'])
        mix = T.node('ShaderNodeMixShader')
        T.link(T.math('SUBTRACT', 1.0, H['tavg']), mix.inputs[0])
        T.link(shader, mix.inputs[1])
        T.link(em.outputs[0], mix.inputs[2])
        return mix.outputs[0]
    scale = haze['scale']
    d = T.math('DIVIDE', _ray_distance(T), scale)            # grid units
    geo = T.node('ShaderNodeNewGeometry')
    psep = T.node('ShaderNodeSeparateXYZ')
    T.link(geo.outputs['Position'], psep.inputs[0])
    isep = T.node('ShaderNodeSeparateXYZ')
    T.link(geo.outputs['Incoming'], isep.inputs[0])
    hp = T.math('DIVIDE', psep.outputs[2], scale)
    rise = T.math('MULTIPLY', isep.outputs[2], d)          # camera height - point height
    hc = T.math('ADD', hp, rise)
    scat, tau = [0.0] * 3, [0.0] * 3
    for add, ext, hh in haze['parts']:
        # optical depth = d * rho(camera) * (1 - exp(-x)) / x, x = ln2 (h_point - h_camera) / hh
        rho_c = T.math('POWER', 2.0, T.math('MINIMUM', T.math('DIVIDE', hc, -hh), 30.0))
        x = T.math('MULTIPLY', rise, -math.log(2.0) / hh)
        x = T.math('MINIMUM', T.math('MAXIMUM', x, -30.0), 30.0)
        small = T.math('LESS_THAN', T.math('ABSOLUTE', x), 1e-3)
        xs = T.math('ADD', x, T.math('MULTIPLY', small, 1e-3))
        g = T.math('DIVIDE', T.math('SUBTRACT', 1.0, T.math('EXPONENT', T.math('MULTIPLY', xs, -1.0))), xs)
        od = T.math('MULTIPLY', T.math('MULTIPLY', d, rho_c), g)
        for c in range(3):
            scat[c] = T.math('MULTIPLY', od, add[c]) if isinstance(scat[c], float) else T.math('ADD', scat[c], T.math('MULTIPLY', od, add[c]))
            tau[c] = T.math('MULTIPLY', od, ext[c]) if isinstance(tau[c], float) else T.math('ADD', tau[c], T.math('MULTIPLY', od, ext[c]))
    comb = T.node('ShaderNodeCombineXYZ')
    trans = []
    for c, axis in enumerate('XYZ'):
        t = T.math('EXPONENT', T.math('MULTIPLY', tau[c], -1.0))
        trans.append(t)
        # light scattered in, less what is lost again on the way: s (1 - t) / tau
        inl = T.math('DIVIDE', T.math('MULTIPLY', scat[c], T.math('SUBTRACT', 1.0, t)), T.math('MAXIMUM', tau[c], 1e-8))
        trans.append(inl)
    tavg = T.math('MULTIPLY', T.math('ADD', T.math('ADD', trans[0], trans[2]), trans[4]), 1.0 / 3.0)
    lost = T.math('MAXIMUM', T.math('SUBTRACT', 1.0, tavg), 1e-5)
    for c, axis in enumerate('XYZ'):
        T.link(T.math('DIVIDE', trans[2 * c + 1], lost), comb.inputs[axis])
    em = T.node('ShaderNodeEmission')
    T.link(comb.outputs[0], em.inputs['Color'])
    mix = T.node('ShaderNodeMixShader')
    T.link(T.math('SUBTRACT', 1.0, tavg), mix.inputs[0])
    T.link(shader, mix.inputs[1])
    T.link(em.outputs[0], mix.inputs[2])
    return mix.outputs[0]


WATER_OCTAVES = 10         # wave octaves at most (1.7 apart): the finest is the wave size / 118
WATER_NOISE_K = 0.676      # Blender's 2D noise, scaled to the engine's Perlin noise (as the clouds')
WATER_FRESNEL_K = 0.5      # reflectivity = (1 - cos)^(1 / this)
WATER_TURB_K = 1.0         # how far the normal is pulled to the eye, with the waves' height
WATER_GLINT_K = 1.0        # the sun's glint: e^(1 - (a / w)^2) * this / w^2 times the sun, a its angle
WATER_GLINT_W = 0.1        # ... w, radians
WATER_ENGINE = True        # the engine's water (water_sample); False: a plain glossy surface
WATER_THROUGH_K = 0.0      # the light through the surface, over the engine's lit water colour (FLIP: the
                           # engine's water shows almost none of it; its bottom is far down and dark)
WATER_WAVE_K = 1.0         # the waves' height, over the engine's (fitted)
REFL_SKY_DIM = True       # dim the sky the water reflects as the sky's light on the ground; the engine's
                          # water_reflected_colour takes the sky pixel itself (0x1001d430)
WATER_SKY = 'camera'       # the sky the water reflects (sky_texture's mode)
WATER_PULL = True          # reflect about the normal pulled to the eye, as the engine does (see build_water)
WATER_FILTER = 0.1         # the bump's finite difference, in pixels (Blender's default 0.1)
WATER_DETAIL = 4.0         # the micropolygon whose half the finest waves reach, in pixels (FLIP)
WATER_NOISE = 'engine'     # the waves' noise: 'engine', its own Perlin noise (perlin3, from its tables, as
                           # generate.wave_noise); 'blender', Blender's 2D noise scaled to it
WATER_FACETS = True        # as the engine: one flat normal per micropolygon, from the waves' height at three
                           # of its corners, with octaves down to half its size (wave_corner_heights);
                           # False: a smooth normal (bump), octaves faded out at WATER_DETAIL pixels
WATER_FACET_K = 2.0        # the micropolygons' size over the land's shading cubes (CELL_PIXELS): the engine's
                           # water leaves, logged in t2h, t3c, islands and t2f, are 2^floor(log2(2 fp)) for
                           # about two thirds of them (its crack-free split, L_1002F2B0, has no simple rule)


def _wave_gradient_image():
    """The engine's wave gradients on the plane z = 0 (generate.wave_gradients) as a 256 x 256
    float image: texel (bx, by) holds the x and y of the gradient at lattice point (bx, by)."""
    import numpy as np
    from . import generate
    name = 'Terragen wave gradients'
    img = bpy.data.images.get(name)
    if img is not None and tuple(img.size) == (256, 256):
        return img
    G = generate.wave_gradients()
    img = bpy.data.images.new(name, 256, 256, alpha=False, float_buffer=True)
    try:
        img.colorspace_settings.name = 'Non-Color'
    except TypeError:
        pass
    if hasattr(img, 'use_half_precision'):
        img.use_half_precision = False
    px = np.zeros((256, 256, 4), np.float32)
    px[..., 0], px[..., 1], px[..., 3] = G[..., 0], G[..., 1], 1.0
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'OPEN_EXR'
    try:
        img.pack()
    except RuntimeError:
        pass
    return img


def _engine_waves_group(T, name, x, y, lim):
    """The engine's wave_noise at (x, y) in wave sizes, octaves while 1.7^k <= lim, as nodes in a
    group of their own: Perlin's noise on the plane z = 0 from the engine's gradient table (one
    lattice cell: four gradients, s-curves t^2 (3 - 2 t)).  With the water animated (the
    sidebar's Moving Water panel, water_anim.py), each octave drifts at the speed of deep-water waves of
    its length, in a direction of its own near the wind's; at speed 0 the waves are the engine's."""
    import numpy as np
    G = T.group(name, [('x', 'FLOAT', x), ('y', 'FLOAT', y), ('lim', 'FLOAT', lim)])
    img = _wave_gradient_image()
    from . import water_anim
    drift = water_anim.drift_nodes(G, _WAVE.get('size', 1.0))
    waves = None
    f = np.float32(1.0)
    for k in range(WATER_OCTAVES):
        fk = float(f)
        xf, yf = G.math('MULTIPLY', G.inp['x'], fk), G.math('MULTIPLY', G.inp['y'], fk)
        if drift is not None:
            dx, dy = drift(k, fk)
            xf, yf = G.math('ADD', xf, dx), G.math('ADD', yf, dy)
        bx, by = G.math('FLOOR', xf), G.math('FLOOR', yf)
        fx, fy = G.math('SUBTRACT', xf, bx), G.math('SUBTRACT', yf, by)

        def grad(i, j):
            uv = G.node('ShaderNodeCombineXYZ')
            G.link(G.math('DIVIDE', G.math('ADD', bx, i + 0.5), 256.0), uv.inputs[0])
            G.link(G.math('DIVIDE', G.math('ADD', by, j + 0.5), 256.0), uv.inputs[1])
            tex = G.node('ShaderNodeTexImage', image=img, interpolation='Closest', extension='REPEAT')
            G.link(uv.outputs[0], tex.inputs['Vector'])
            sp = G.node('ShaderNodeSeparateXYZ')
            G.link(tex.outputs['Color'], sp.inputs[0])
            dx = G.math('SUBTRACT', fx, float(i)) if i else fx
            dy = G.math('SUBTRACT', fy, float(j)) if j else fy
            return G.math('ADD', G.math('MULTIPLY', sp.outputs[0], dx), G.math('MULTIPLY', sp.outputs[1], dy))

        def scurve(t):
            return G.math('MULTIPLY', G.math('MULTIPLY', t, t), G.math('SUBTRACT', 3.0, G.math('MULTIPLY', t, 2.0)))

        sx, sy = scurve(fx), scurve(fy)
        a = G.mix_f(sx, grad(0, 0), grad(1, 0))
        b = G.mix_f(sx, grad(0, 1), grad(1, 1))
        n = G.mix_f(sy, a, b)
        t = G.math('MULTIPLY', G.math('SUBTRACT', G.math('ABSOLUTE', n), 0.225), 1.0 / fk)
        if k:
            t = G.math('MULTIPLY', t, G.math('GREATER_THAN', G.inp['lim'], fk * (1.0 - 1e-6)))
        waves = t if waves is None else G.math('ADD', waves, t)
        f = np.float32(f * np.float32(1.7))
    return G.finish([('waves', waves)])['waves']


_WAVE = {}                    # the water being built: its wave size, metres
_TILE = None                  # while a tiling scene is built: the terrain's period (cells across, x and y)
TILE_SHADOW_PAD = 1024        # tiling: grid points of the terrain padded round itself for the shadow maps


def _wrap_xy(T, x, y):
    """grid coordinates (sockets) folded into the terrain when it tiles; unchanged otherwise"""
    if _TILE is None:
        return x, y
    return T.math('WRAP', x, float(_TILE[0]), 0.0), T.math('WRAP', y, float(_TILE[1]), 0.0)


LARGE_QUADS = 128             # large terrains: the coarse mesh's quads across, before Cycles dices them
LARGE_PIXEL = 1.0             # ... to about this many pixels (the engine shades one point per pixel)
HORIZON_RADIUS = 200000.0     # metres: the water to the horizon reaches this far from the terrain's middle
PLANET_RADIUS = 6370000.0     # metres: it curves down with the planet, r^2 / 2R


def _horizon_water_mesh(name, terrain, z):
    """A disc of water round the terrain's middle out to HORIZON_RADIUS, curving down with the
    planet, its rings wider apart further out (where a ring is a pixel or less anyway)."""
    cx = (terrain.w - 1) * terrain.scale / 2.0
    cy = (terrain.h - 1) * terrain.scale / 2.0
    r0 = max(cx, cy) * 0.05
    rings, r = [], r0
    while r < HORIZON_RADIUS:
        rings.append(r)
        r *= 1.2
    rings.append(HORIZON_RADIUS)
    seg = 256
    verts = [(cx, cy, z)]
    for r in rings:
        for k in range(seg):
            a = 2.0 * math.pi * k / seg
            verts.append((cx + r * math.cos(a), cy + r * math.sin(a), z - r * r / (2.0 * PLANET_RADIUS)))
    faces = [(0, 1 + k, 1 + (k + 1) % seg) for k in range(seg)]
    for ri in range(len(rings) - 1):
        b0, b1 = 1 + ri * seg, 1 + (ri + 1) * seg
        for k in range(seg):
            faces.append((b0 + k, b0 + (k + 1) % seg, b1 + (k + 1) % seg, b1 + k))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    return me


def build_water(name, terrain, s, collection, haze=None, pixel_angle=None, horizon=False, tiles=0, effects=None):
    """The water: a flat sheet at the water level shaded as the engine's water_sample (0x10035020).
    Waves are the engine's folded noise (generate.wave_noise) across the wave size, each octave
    as high as the wave amplitude times the wave size, down to the facet's size.  Each facet
    (2^floor(log2(WATER_FACET_K * pixel size)), measured) averages n samples (the world's water
    quality), each with one normal from three heights size / sqrt(n) apart, at a random point in it.  With c the cosine between that
    normal and the eye, pulled towards 1 by t = 1 - exp(-TURB_K * amplitude), the water reflects
    F = (1 - c)^2 of what lies along the mirrored ray (land, sky, clouds) and lets the rest
    through, where it takes the water's own colour lit like land.  The sun's glint is added on
    top, past the clouds and the land, as the engine does.  effects: surf, ice and so on over it
    (water_effects)."""
    ext_x, ext_y = (terrain.w - 1) * terrain.scale, (terrain.h - 1) * terrain.scale
    z = s['water_level']
    if horizon:
        # (an addition of this importer's: the engine's water ends with the terrain)
        me = _horizon_water_mesh(name, terrain, z)
    else:
        me = bpy.data.meshes.new(name)
        x0, y0, x1, y1 = -tiles * ext_x, -tiles * ext_y, (tiles + 1) * ext_x, (tiles + 1) * ext_y
        me.from_pydata([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)], [], [(0, 1, 2, 3)])
        me.update()
    ob = bpy.data.objects.new(name, me)
    collection.objects.link(ob)
    m = _new_material(name)
    me.materials.append(m)
    T = _Tree(m.node_tree)
    out = T.node('ShaderNodeOutputMaterial', (800, 0))
    HZ = _haze_nodes(T, haze) if haze and haze.get('engine') else None
    wcol = tuple(s['water_colour'])
    ws = max(s['wave_size'], 1e-3)
    amp = s['wave_amp']
    _WAVE['size'] = ws                   # for the waves' drift when animated (water_anim.py)
    tc = T.node('ShaderNodeTexCoord', (-1600, 0))
    sep = T.node('ShaderNodeSeparateXYZ', (-1400, 0))
    T.link(tc.outputs['Object'], sep.inputs[0])
    u = T.math('DIVIDE', sep.outputs[0], ws)
    v = T.math('DIVIDE', sep.outputs[1], ws)
    nrm = fx = None

    def water_fx(xu, yu, step):
        # the effects at a facet's point and a step along x and y (sockets in wave sizes)
        k_ = ws / terrain.scale
        x0_, y0_ = T.math('MULTIPLY', xu, k_), T.math('MULTIPLY', yu, k_)
        st = T.math('MULTIPLY', step, k_)
        img = _height_image(name + ' ground', terrain)

        def ground(G, x, y):
            x, y = _wrap_xy(G, x, y)
            uv = G.node('ShaderNodeCombineXYZ')
            G.link(G.math('DIVIDE', G.math('ADD', x, 0.5), float(terrain.w)), uv.inputs[0])
            G.link(G.math('DIVIDE', G.math('ADD', y, 0.5), float(terrain.h)), uv.inputs[1])
            tex = G.node('ShaderNodeTexImage', image=img, interpolation='Linear', extension='EXTEND')
            G.link(uv.outputs[0], tex.inputs['Vector'])
            sc = G.node('ShaderNodeSeparateColor')
            G.link(tex.outputs['Color'], sc.inputs[0])
            return G.math('DIVIDE', sc.outputs[0], terrain.scale)

        here = T.math('DIVIDE', _triangle_height(T, img, terrain, x0_, y0_), terrain.scale)
        depth = T.math('MAXIMUM', T.math('SUBTRACT', z / terrain.scale, here), 0.0)
        if horizon and _TILE is None:
            # past the terrain's edge the sea is deep
            for c_, n_ in ((x0_, terrain.w), (y0_, terrain.h)):
                out_ = T.math('MAXIMUM', T.math('LESS_THAN', c_, 0.0), T.math('GREATER_THAN', c_, n_ - 1.0))
                depth = T.math('ADD', depth, T.math('MULTIPLY', out_, 1e6))
        pts = [(x0_, y0_), (T.math('ADD', x0_, st), y0_), (x0_, T.math('ADD', y0_, st))]
        return water_effects.shader(T, name + ' effects', effects, pts, depth, ground)

    if WATER_NOISE == 'engine' and WATER_FACETS and pixel_angle:
        # the engine's micropolygon: the power-of-two square about WATER_FACET_K land cubes across
        # (the quadtree's leaf); each sample's normal comes from the waves' height at its point and
        # a step d along x and y (water_sample, quad_normal), the waves going down to half that
        # step: lim = max(2 ws / d, 1)
        cam = T.node('ShaderNodeCameraData', (-1600, -300))
        fp = _pixel_mul(T, _sock(cam.outputs, 'View Distance'), pixel_angle, CELL_PIXELS * WATER_FACET_K / terrain.scale)
        cs = T.math('MULTIPLY', T.math('POWER', 2.0, T.math('FLOOR', T.math('LOGARITHM', T.math('MAXIMUM', fp, 1e-4), 2.0))), terrain.scale / ws)
        x0 = T.math('MULTIPLY', T.math('FLOOR', T.math('DIVIDE', u, cs)), cs)
        y0 = T.math('MULTIPLY', T.math('FLOOR', T.math('DIVIDE', v, cs)), cs)
        # water_leaf averages n samples (the world's water quality, 3 by default), each at a point
        # random in the leaf (the engine's cell_jitter; its own hash isn't worth porting, since the
        # leaves themselves are only matched in size), each with its normal's step d = size / sqrt(n).
        # Here each ray takes one of the n at random (hashed from where it lands, which differs
        # from ray to ray), so the pixel's samples average them as the engine does
        n_ = max(1, int(s.get('water_samples', 3)))
        leaf = T.node('ShaderNodeCombineXYZ')
        T.link(x0, leaf.inputs[0]); T.link(y0, leaf.inputs[1]); T.link(cs, leaf.inputs[2])
        pick = None
        if n_ > 1:
            wp = T.node('ShaderNodeTexWhiteNoise')
            wp.noise_dimensions = '4D'
            T.link(tc.outputs['Object'], wp.inputs['Vector'])
            _sock(wp.inputs, 'W').default_value = 0.53
            pick = T.math('FLOOR', T.math('MULTIPLY', T.math('MINIMUM', _sock(wp.outputs, 'Value'), 0.999999), float(n_)))
        jit = []
        for seed in (0.31, 0.77):
            wn = T.node('ShaderNodeTexWhiteNoise')
            wn.noise_dimensions = '4D'
            T.link(leaf.outputs[0], wn.inputs['Vector'])
            if pick is not None:
                T.link(T.math('ADD', pick, seed), _sock(wn.inputs, 'W'))
            else:
                _sock(wn.inputs, 'W').default_value = seed
            jit.append(_sock(wn.outputs, 'Value'))
        xs = T.math('ADD', x0, T.math('MULTIPLY', jit[0], cs))
        ys = T.math('ADD', y0, T.math('MULTIPLY', jit[1], cs))
        cs = T.math('MULTIPLY', cs, 1.0 / math.sqrt(n_))
        lim = T.math('MAXIMUM', T.math('DIVIDE', 2.0, cs), 1.0)
        h0 = _engine_waves_group(T, name + ' waves 0', xs, ys, lim)
        h1 = _engine_waves_group(T, name + ' waves 1', T.math('ADD', xs, cs), ys, lim)
        h2 = _engine_waves_group(T, name + ' waves 2', xs, T.math('ADD', ys, cs), lim)
        # heights are -waves * amp * ws; in wave sizes the slope is -(dh) * amp / cs
        k_ = amp * WATER_WAVE_K
        nv = T.node('ShaderNodeCombineXYZ')
        dx_, dy_ = T.math('MULTIPLY', T.math('SUBTRACT', h1, h0), k_), T.math('MULTIPLY', T.math('SUBTRACT', h2, h0), k_)
        if effects:
            fx = water_fx(xs, ys, cs)
            if fx['heights']:
                if fx['calm']:
                    dx_ = dy_ = 0.0
                e0, e1, e2 = (T.math('MULTIPLY', e, terrain.scale / ws) for e in fx['heights'])
                dx_ = T.math('SUBTRACT', dx_, T.math('SUBTRACT', e1, e0))
                dy_ = T.math('SUBTRACT', dy_, T.math('SUBTRACT', e2, e0))
        T.link(T.math('DIVIDE', dx_, cs), nv.inputs[0])
        T.link(T.math('DIVIDE', dy_, cs), nv.inputs[1])
        nv.inputs[2].default_value = 1.0
        nn = T.node('ShaderNodeVectorMath', operation='NORMALIZE')
        T.link(nv.outputs[0], nn.inputs[0])
        nn.name = nn.label = 'Water normal'
        nrm = nn.outputs[0]
    else:
        # octave k is kept while 1.7^k <= 2 ws / (the micropolygon's size), faded over one octave
        lvl = None
        if pixel_angle:
            cam = T.node('ShaderNodeCameraData', (-1600, -300))
            size = T.math('MAXIMUM', _pixel_mul(T, _sock(cam.outputs, 'View Distance'), pixel_angle, WATER_DETAIL), 1e-4)
            lvl = T.math('DIVIDE', T.math('LOGARITHM', T.math('DIVIDE', 2.0 * ws, size), 1.7), 1.0)
        if WATER_NOISE == 'engine':
            lim = T.math('POWER', 1.7, T.math('ADD', lvl, 0.5)) if lvl is not None else 1e9
            waves = _engine_waves_group(T, name + ' waves', u, v, T.val(lim))
        else:
            waves = None
            for k in range(WATER_OCTAVES):
                f = 1.7 ** k
                vec = T.node('ShaderNodeCombineXYZ')
                T.link(T.math('MULTIPLY', u, f), vec.inputs[0])
                T.link(T.math('MULTIPLY', v, f), vec.inputs[1])
                nz = T.node('ShaderNodeTexNoise')
                nz.noise_dimensions = '2D'
                if hasattr(nz, 'normalize'):
                    nz.normalize = True
                _sock(nz.inputs, 'Scale').default_value = 1.0
                _sock(nz.inputs, 'Detail').default_value = 0.0
                T.link(vec.outputs[0], nz.inputs['Vector'])
                a = T.math('ABSOLUTE', T.math('MULTIPLY', T.math('SUBTRACT', _sock(nz.outputs, 'Fac', 'Factor'), 0.5), 2.0 * WATER_NOISE_K))
                t = T.math('MULTIPLY', T.math('SUBTRACT', a, 0.225), 1.0 / f)
                if lvl is not None:
                    t = T.math('MULTIPLY', t, T.math('ADD', lvl, 0.5 - k, clamp=True))
                waves = t if waves is None else T.math('ADD', waves, t)
        bump = T.node('ShaderNodeBump', (200, -300))
        _sock(bump.inputs, 'Distance').default_value = 1.0
        _sock(bump.inputs, 'Strength').default_value = 1.0
        if 'Filter Width' in bump.inputs:
            bump.inputs['Filter Width'].default_value = WATER_FILTER
        T.link(T.math('MULTIPLY', waves, -amp * ws * WATER_WAVE_K), _sock(bump.inputs, 'Height'))
        nrm = bump.outputs[0]
        if effects:
            fx = water_fx(u, v, T.val(0.1))         # (without the heights: there are no facets to tilt)
    geo = T.node('ShaderNodeNewGeometry', (-200, 300))
    if not WATER_ENGINE:
        bsdf = T.node('ShaderNodeBsdfPrincipled', (500, 0))
        _sock(bsdf.inputs, 'Base Color').default_value = (*wcol, 1.0)
        if HZ:
            T.link(tint(T, wcol, HZ), _sock(bsdf.inputs, 'Base Color'))
        _sock(bsdf.inputs, 'Roughness').default_value = 0.02
        _sock(bsdf.inputs, 'IOR').default_value = 1.333
        T.link(nrm, _sock(bsdf.inputs, 'Normal'))
        T.link(_hazed(T, bsdf.outputs[0], haze, HZ), out.inputs['Surface'])
        return ob
    dot = T.node('ShaderNodeVectorMath', operation='DOT_PRODUCT')
    T.link(nrm, dot.inputs[0])
    T.link(geo.outputs['Incoming'], dot.inputs[1])
    tt = 1.0 - math.exp(-WATER_TURB_K * amp)
    c = T.math('ADD', T.math('MULTIPLY', _sock(dot.outputs, 'Value'), 1.0 - tt), tt)
    F = T.math('POWER', T.math('SUBTRACT', 1.0, T.math('MINIMUM', T.math('ABSOLUTE', c), 1.0)), 1.0 / WATER_FRESNEL_K)
    lo, hi = s['water_reflect_normal'], s['water_reflect_grazing']
    if fx and fx['reflect'] is not None:
        refl = T.mix_f(F, T.val(lo), T.math('MULTIPLY', fx['reflect'], hi))
    else:
        refl = T.math('ADD', T.math('MULTIPLY', F, hi - lo), lo)
    # reflected: a sharp mirror (the sky adds the glint); the sun light itself is left out of it
    gl = T.node('ShaderNodeBsdfGlossy', (500, 200))
    if hasattr(gl, 'distribution'):
        gl.distribution = 'SHARP' if 'SHARP' in gl.bl_rna.properties['distribution'].enum_items.keys() else 'GGX'
    _sock(gl.inputs, 'Roughness').default_value = 0.0
    rc = T.node('ShaderNodeCombineXYZ')
    for axis in 'XYZ':
        T.link(refl, rc.inputs[axis])
    T.link(tint(T, rc.outputs[0], HZ) if HZ else rc.outputs[0], gl.inputs['Color'])
    if WATER_PULL:
        # the engine reflects about the normal pulled towards the eye: the ray is 2 c n - (to eye),
        # turned up if it points down (water_sample), so far water shows what lies higher up than a
        # mirror would.  The Glossy BSDF mirrors, so give it the normal halfway between that ray
        # and the eye
        def vm(op, a, b=None, sc=None):
            n_ = T.node('ShaderNodeVectorMath', operation=op)
            T.link(a, n_.inputs[0])
            if b is not None:
                T.link(b, n_.inputs[1])
            if sc is not None:
                T.link(sc, _sock(n_.inputs, 'Scale'))
            return n_.outputs[0]
        rd = vm('SUBTRACT', vm('SCALE', nrm, sc=T.math('MULTIPLY', c, 2.0)), geo.outputs['Incoming'])
        rs = T.node('ShaderNodeSeparateXYZ')
        T.link(rd, rs.inputs[0])
        rcz = T.node('ShaderNodeCombineXYZ')
        T.link(rs.outputs[0], rcz.inputs[0]); T.link(rs.outputs[1], rcz.inputs[1])
        T.link(T.math('ABSOLUTE', rs.outputs[2]), rcz.inputs[2])
        ray = vm('NORMALIZE', rcz.outputs[0])
        half = vm('NORMALIZE', vm('ADD', ray, geo.outputs['Incoming']))
        T.link(half, gl.inputs['Normal'])
    else:
        T.link(nrm, gl.inputs['Normal'])
        rf = T.node('ShaderNodeVectorMath', operation='REFLECT')
        ng = T.node('ShaderNodeVectorMath', operation='SCALE')
        T.link(geo.outputs['Incoming'], ng.inputs[0]); _sock(ng.inputs, 'Scale').default_value = -1.0
        T.link(ng.outputs[0], rf.inputs[0]); T.link(nrm, rf.inputs[1])
        ray = rf.outputs[0]
    # through: the water's colour, lit like land (sun and sky), on (1 - F) of the light
    through = T.node('ShaderNodeVectorMath', operation='SCALE')
    through.inputs[0].default_value = tuple(k * WATER_THROUGH_K for k in wcol)
    T.link(T.math('SUBTRACT', 1.0, F), _sock(through.inputs, 'Scale'))
    under, dnrm = through.outputs[0], geo.outputs['Normal']
    dif = T.node('ShaderNodeBsdfDiffuse', (500, -100))
    if fx and fx['density'] is not None:
        # a layer on the water (water_sample's scatter): it hides 1 - e^(-density (1 + 1 / c)) of
        # what is under it, more the lower the view, and is matt in its own colour, lit by the
        # facet's own normal, with what the water's reflection leaves
        hide = T.math('SUBTRACT', 1.0, T.math('EXPONENT', T.math('MULTIPLY', T.math('MULTIPLY', fx['density'], -1.0),
                      T.math('ADD', T.math('DIVIDE', 1.0, T.math('MAXIMUM', c, 1e-3)), 1.0))))
        on_ = T.node('ShaderNodeVectorMath', operation='SCALE')
        T.link(fx['colour'], on_.inputs[0])
        T.link(T.math('MULTIPLY', hide, T.math('SUBTRACT', 1.0, refl)), _sock(on_.inputs, 'Scale'))
        un_ = T.node('ShaderNodeVectorMath', operation='SCALE')
        T.link(under, un_.inputs[0])
        T.link(T.math('SUBTRACT', 1.0, hide), _sock(un_.inputs, 'Scale'))
        sum_ = T.node('ShaderNodeVectorMath', operation='ADD')
        T.link(on_.outputs[0], sum_.inputs[0]); T.link(un_.outputs[0], sum_.inputs[1])
        under, dnrm = sum_.outputs[0], nrm
        T.link(nrm, dif.inputs['Normal'])
    tcol = tint(T, under, HZ) if HZ else under
    T.link(tcol, dif.inputs['Color'])
    add = T.node('ShaderNodeAddShader')
    T.link(gl.outputs[0], add.inputs[0])
    T.link(dif.outputs[0], add.inputs[1])
    lit = add.outputs[0]
    if WATER_ENGINE:
        # the sun's glint along the reflected ray (sun_glint, 0x10034f90): e^(1 - (a / w)^2) GLINT_K / w^2
        # times the sun's light on flat white ground facing it, a the ray's angle from the sun.
        # water_reflected_colour adds it whatever the ray meets, land or cloud, so it is added
        # here and not in the sky the mirror sees; on reflectivity of it, as the rest
        sdot = T.node('ShaderNodeVectorMath', operation='DOT_PRODUCT')
        T.link(ray, sdot.inputs[0])
        sdot.inputs[1].default_value = tuple(formats.sun_direction(s['sun_heading'], s['sun_alt']))
        w = max(WATER_GLINT_W, 0.01)
        a = T.math('ARCCOSINE', T.math('MINIMUM', T.math('MAXIMUM', _sock(sdot.outputs, 'Value'), -1.0), 1.0))
        g = T.math('MULTIPLY', T.math('EXPONENT', T.math('SUBTRACT', 1.0, T.math('POWER', T.math('DIVIDE', a, w), 2.0))),
                   WATER_GLINT_K / (w * w))
        gv = T.node('ShaderNodeVectorMath', operation='SCALE')
        gv.inputs[0].default_value = tuple(sun_radiance(s, terrain, s['water_level'] / terrain.scale))
        T.link(T.math('MULTIPLY', g, refl), _sock(gv.inputs, 'Scale'))
        em = T.node('ShaderNodeEmission')
        T.link(tint(T, gv.outputs[0], HZ) if HZ else gv.outputs[0], em.inputs['Color'])
        # seen by the camera only: rays from the land would find it as a lamp and speckle the land
        T.link(T.node('ShaderNodeLightPath').outputs['Is Camera Ray'], em.inputs['Strength'])
        add3 = T.node('ShaderNodeAddShader')
        T.link(lit, add3.inputs[0]); T.link(em.outputs[0], add3.inputs[1])
        lit = add3.outputs[0]
        cm = getattr(m, 'cycles', None)
        if cm is not None and hasattr(cm, 'emission_sampling'):
            cm.emission_sampling = 'NONE'
        elif cm is not None and hasattr(cm, 'sample_as_light'):
            cm.sample_as_light = False
    if ANALYTIC_AMBIENT and haze:
        add2 = T.node('ShaderNodeAddShader')
        T.link(lit, add2.inputs[0])
        T.link(ambient(T, s, tcol, dnrm), add2.inputs[1])
        lit = add2.outputs[0]
    T.link(_hazed(T, lit, haze, HZ), out.inputs['Surface'])
    return ob


# ----------------------------------------------------------------------------------- clouds
CLOUD_MESH = 192          # quads across the cloud layer's mesh (it curves with the planet)
CLOUD_ENGINE = True       # shade the clouds as the engine's CloudShade (0x1001d430) does: its own noise,
                          # its march towards the sun and its colour; False: the earlier fitted version
CLOUD_TURB_OCTAVES = 7    # the most turbulence octaves (1.7 apart) drawn on the layer
CLOUD_QUAD_K = 3.0        # the engine's cloud polygons, 2^floor(log2(k * pixel size)) cells across,
                          # measured (65% of them under Sunset); their size is the turbulence's limit
CLOUD_MARCH_N = 16        # points sampled along the engine's march towards the sun (up to 128 steps)
CLOUD_OCTAVES = (1.0, 1.7, 2.89, 4.913)   # (CLOUD_ENGINE off) the engine's turbulence steps by 1.7
CLOUD_NOISE_K = 0.676     # (CLOUD_ENGINE off) Blender's 2D noise, scaled to the engine's Perlin noise
CLOUD_MARCH = True        # (CLOUD_ENGINE off) shade the clouds by a march towards the sun
CLOUD_MARCH_K = 4.0       # (CLOUD_ENGINE off) its shade over the engine's as read, fitted
CLOUD_SHADOW = 1.0        # (sun below the horizon) how much a cloud shades itself from the sun
CLOUD_SLANT = 1.0         # (sun below the horizon) how the self-shading grows as the sun sinks
CLOUD_TWILIGHT = 1.0      # the sun's light on the clouds against the rest of the sun's: Real Place's night
                          # sky dims the sun after sunset with the sky, but clouds high enough still catch it
CLOUD_SUNSET = None       # Real Place after sunset: the sunlight (r, g, b) that reaches the cloud layer from
                          # below the horizon, in place of the engine's own (which has none below it)
CLOUD_SUN = 1.0           # (CLOUD_ENGINE off) sunlight on the clouds, over the engine's
CLOUD_AMB = 1.0           # (CLOUD_ENGINE off) sky light on the clouds, over the engine's


def _noise2_gradient_image():
    """The engine's 2D noise gradients (generate.noise2) as a 256 x 256 float image: texel
    (bx, by) holds the gradient at lattice point (bx, by), g2[p[p[bx] + by]]."""
    import numpy as np
    from . import generate
    name = 'Terragen noise gradients'
    img = bpy.data.images.get(name)
    if img is not None and tuple(img.size) == (256, 256):
        return img
    p, g = generate.perlin_tables()
    bx = np.arange(256)
    G = g[p[p[bx][None, :] + bx[:, None]]]
    img = bpy.data.images.new(name, 256, 256, alpha=False, float_buffer=True)
    try:
        img.colorspace_settings.name = 'Non-Color'
    except TypeError:
        pass
    if hasattr(img, 'use_half_precision'):
        img.use_half_precision = False
    px = np.zeros((256, 256, 4), np.float32)
    px[..., 0], px[..., 1], px[..., 3] = G[..., 0], G[..., 1], 1.0
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'OPEN_EXR'
    try:
        img.pack()
    except RuntimeError:
        pass
    return img


def _cloud_turbulence_group(T, name, x, y, lim):
    """The engine's turbulence (0x10020b00, clouds.turbulence) at (x, y): octaves f = 1, 1.7 ...
    while f <= lim of (|noise2(f p)| - 0.225) / sqrt(f), noise2 being Perlin's 2D noise from the
    engine's gradient table, as nodes in a group of their own."""
    import numpy as np
    G = T.group(name, [('x', 'FLOAT', x), ('y', 'FLOAT', y), ('lim', 'FLOAT', lim)])
    img = _noise2_gradient_image()
    tot = None
    f = np.float32(1.0)
    for k in range(CLOUD_TURB_OCTAVES):
        fk = float(f)
        xf, yf = G.math('MULTIPLY', G.inp['x'], fk), G.math('MULTIPLY', G.inp['y'], fk)
        bx, by = G.math('FLOOR', xf), G.math('FLOOR', yf)
        fx, fy = G.math('SUBTRACT', xf, bx), G.math('SUBTRACT', yf, by)

        def grad(i, j):
            uv = G.node('ShaderNodeCombineXYZ')
            G.link(G.math('DIVIDE', G.math('ADD', bx, i + 0.5), 256.0), uv.inputs[0])
            G.link(G.math('DIVIDE', G.math('ADD', by, j + 0.5), 256.0), uv.inputs[1])
            tex = G.node('ShaderNodeTexImage', image=img, interpolation='Closest', extension='REPEAT')
            G.link(uv.outputs[0], tex.inputs['Vector'])
            sp = G.node('ShaderNodeSeparateXYZ')
            G.link(tex.outputs['Color'], sp.inputs[0])
            dx = G.math('SUBTRACT', fx, float(i)) if i else fx
            dy = G.math('SUBTRACT', fy, float(j)) if j else fy
            return G.math('ADD', G.math('MULTIPLY', sp.outputs[0], dx), G.math('MULTIPLY', sp.outputs[1], dy))

        def scurve(t):
            return G.math('MULTIPLY', G.math('MULTIPLY', t, t), G.math('SUBTRACT', 3.0, G.math('MULTIPLY', t, 2.0)))

        sx, sy = scurve(fx), scurve(fy)
        nz = G.mix_f(sy, G.mix_f(sx, grad(0, 0), grad(1, 0)), G.mix_f(sx, grad(0, 1), grad(1, 1)))
        t = G.math('MULTIPLY', G.math('SUBTRACT', G.math('ABSOLUTE', nz), 0.225), 1.0 / math.sqrt(fk))
        t = G.math('MULTIPLY', t, G.math('GREATER_THAN', G.inp['lim'], fk * (1.0 - 1e-6)))
        tot = t if tot is None else G.math('ADD', tot, t)
        f = np.float32(f * np.float32(1.7))
    return G.finish([('turb', tot)])['turb']


def _cloud_image(name, D, n):
    import numpy as np
    W = n + 1
    img = bpy.data.images.new(name, W, W, alpha=False, float_buffer=True)
    try:
        img.colorspace_settings.name = 'Non-Color'
    except TypeError:
        pass
    a = np.asarray(D, dtype=np.float32).reshape(W, W)
    px = np.empty((W, W, 4), dtype=np.float32)
    px[..., 0] = px[..., 1] = px[..., 2] = a
    px[..., 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'OPEN_EXR'
    try:
        img.pack()
    except RuntimeError:
        pass
    return img


def build_clouds(name, terrain, s, collection, haze=None, pixel_angle=None):
    """Terragen's cloud layer (see clouds.py): a sheet at the layer's altitude, curved down with
    the planet, showing the engine's own cloud pattern.  Following the engine's cloud shader
    (0x1001d430, its flat-layer branch): with q = max(0, pattern + bias), the layer is
    sqrt(q / 256) * contrast * q * depth thick and lets 0.99 ** thickness of the light through.
    It is lit by the sun (brightest looking towards it, dimmer where thick) and the sky, and
    hazed like everything else.  It casts no shadows: the engine dims the ground under clouds
    by a fixed amount instead, which the sun's strength already holds."""
    from . import clouds
    c = s['clouds']
    n = clouds.CELLS
    D, small = clouds.generate(c['seed'], c['persistence'], c['feature'])
    scale = terrain.scale
    size, alt = c['size'], c['altitude']
    cell = size / n
    off = (size - (terrain.w - 1)) / 2.0          # the layer's corner, in grid units
    cx, cy = (terrain.w - 1) / 2.0, (terrain.h - 1) / 2.0
    R = clouds.planet_radius(terrain.w)

    # the sheet, in metres, dropping R - sqrt(R^2 - d^2) below the layer's altitude
    M = CLOUD_MESH
    verts, faces = [], []
    for j in range(M + 1):
        for i in range(M + 1):
            gx, gy = -off + size * i / M, -off + size * j / M
            d2 = (gx - cx) ** 2 + (gy - cy) ** 2
            z = alt - (R - math.sqrt(max(R * R - d2, 0.0)))
            verts.append((gx * scale, gy * scale, z * scale))
    for j in range(M):
        for i in range(M):
            a = j * (M + 1) + i
            faces.append((a, a + 1, a + M + 2, a + M + 1))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    collection.objects.link(ob)
    for attr in ('visible_shadow', 'visible_diffuse', 'visible_transmission', 'visible_volume_scatter'):
        if hasattr(ob, attr):
            setattr(ob, attr, False)

    m = _new_material(name)
    try:
        m.blend_method = 'BLEND'
    except (AttributeError, TypeError):
        pass
    T = _Tree(m.node_tree)
    img = _cloud_image(name + ' pattern', D, n)
    out = T.node('ShaderNodeOutputMaterial', (1600, 0))
    tc = T.node('ShaderNodeTexCoord', (-1800, 0))
    sep = T.node('ShaderNodeSeparateXYZ', (-1600, 0))
    T.link(tc.outputs['Object'], sep.inputs[0])
    u = T.math('DIVIDE', T.math('ADD', T.math('DIVIDE', sep.outputs[0], scale), off), cell)
    v = T.math('DIVIDE', T.math('ADD', T.math('DIVIDE', sep.outputs[1], scale), off), cell)

    def texel(i, j):
        vec = T.node('ShaderNodeCombineXYZ')
        T.link(T.math('DIVIDE', T.math('ADD', i, 0.5), float(n + 1)), vec.inputs[0])
        T.link(T.math('DIVIDE', T.math('ADD', j, 0.5), float(n + 1)), vec.inputs[1])
        tex = T.node('ShaderNodeTexImage')
        tex.image = img
        tex.interpolation = 'Closest'
        tex.extension = 'EXTEND'
        T.link(vec.outputs[0], tex.inputs['Vector'])
        sc = T.node('ShaderNodeSeparateColor')
        T.link(tex.outputs['Color'], sc.inputs[0])
        return sc.outputs[0]

    def density(u, v, octaves=CLOUD_OCTAVES, lim=None):
        # the pattern, linear over each cell's two triangles (split as the terrain's are)
        i, j = T.math('FLOOR', u), T.math('FLOOR', v)
        fu, fv = T.math('SUBTRACT', u, i), T.math('SUBTRACT', v, j)
        i1, j1 = T.math('ADD', i, 1.0), T.math('ADD', j, 1.0)
        d00, d10, d01, d11 = texel(i, j), texel(i1, j), texel(i, j1), texel(i1, j1)
        lo = T.math('ADD', d00, T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', d10, d00), fu),
                                        T.math('MULTIPLY', T.math('SUBTRACT', d01, d00), fv)))
        hi = T.math('ADD', d11, T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', d01, d11), T.math('SUBTRACT', 1.0, fu)),
                                        T.math('MULTIPLY', T.math('SUBTRACT', d10, d11), T.math('SUBTRACT', 1.0, fv))))
        den = T.mix_f(T.math('GREATER_THAN', T.math('ADD', fu, fv), 1.0), lo, hi)
        if CLOUD_ENGINE:
            # CloudDensity (0x1001cd40): plus small times the engine's turbulence at (2 u, 2 v)
            turb = _cloud_turbulence_group(T, name + ' turbulence', T.math('MULTIPLY', u, 2.0), T.math('MULTIPLY', v, 2.0), lim)
            return T.math('ADD', den, T.math('MULTIPLY', turb, small))
        # plus turbulence at twice the cell rate: sum of (|perlin(f p)| - 0.225) / sqrt(f)
        turb = None
        for k, f in enumerate(octaves):
            vec = T.node('ShaderNodeCombineXYZ')
            T.link(T.math('ADD', T.math('MULTIPLY', u, 2.0 * f), 37.1 * k), vec.inputs[0])
            T.link(T.math('ADD', T.math('MULTIPLY', v, 2.0 * f), 11.7 * k), vec.inputs[1])
            nz = T.node('ShaderNodeTexNoise')
            nz.noise_dimensions = '2D'
            if hasattr(nz, 'normalize'):
                nz.normalize = True
            _sock(nz.inputs, 'Scale').default_value = 1.0
            _sock(nz.inputs, 'Detail').default_value = 0.0
            T.link(vec.outputs[0], nz.inputs['Vector'])
            a = T.math('ABSOLUTE', T.math('MULTIPLY', T.math('SUBTRACT', _sock(nz.outputs, 'Fac', 'Factor'), 0.5), 2.0 * CLOUD_NOISE_K))
            t = T.math('MULTIPLY', T.math('SUBTRACT', a, 0.225), 1.0 / math.sqrt(f))
            turb = t if turb is None else T.math('ADD', turb, t)
        return T.math('ADD', den, T.math('MULTIPLY', turb, small))

    geo = T.node('ShaderNodeNewGeometry')
    vsep = T.node('ShaderNodeSeparateXYZ')
    T.link(geo.outputs['Incoming'], vsep.inputs[0])
    vx, vy, vz = [T.math('MULTIPLY', vsep.outputs[k], -1.0) for k in range(3)]   # the view, camera to cloud
    vslant = 1.0
    lim = T.val(16.0)
    if CLOUD_ENGINE:
        # the engine's slant term (CloudShade): sqrt(1 + (view.xy / (altitude - camera height))^2)
        h0 = alt - s['camera'][2] / scale
        h0 = math.copysign(max(abs(h0), 1.0), h0)
        vslant = T.math('SQRT', T.math('ADD', 1.0, T.math('DIVIDE', T.math('ADD', T.math('MULTIPLY', vx, vx), T.math('MULTIPLY', vy, vy)),
                                                                  h0 * h0)))
        if pixel_angle:
            # the turbulence goes down to the engine's cloud polygon there (its limit is 1 / size)
            camd = T.node('ShaderNodeCameraData')
            fp = T.math('MAXIMUM', _pixel_mul(T, _sock(camd.outputs, 'View Distance'), pixel_angle, CLOUD_QUAD_K / (scale * cell)), 1e-6)
            lim = T.math('POWER', 2.0, T.math('MULTIPLY', T.math('FLOOR', T.math('LOGARITHM', fp, 2.0)), -1.0))
    den = density(u, v, lim=lim)
    inside = T.math('MULTIPLY', T.math('MULTIPLY', T.math('GREATER_THAN', u, 0.0), T.math('GREATER_THAN', v, 0.0)),
                    T.math('MULTIPLY', T.math('LESS_THAN', u, n - 0.001), T.math('LESS_THAN', v, n - 0.001)))
    q = T.math('MULTIPLY', T.math('MAXIMUM', T.math('ADD', den, float(c['bias'])), 0.0), inside)
    thick = T.math('MULTIPLY', T.math('MULTIPLY', T.math('SQRT', T.math('MULTIPLY', q, 1.0 / 256.0)), q),
                   c['contrast'] * c['depth'])
    if CLOUD_ENGINE:
        thick = T.math('MULTIPLY', thick, vslant)
    ln99 = math.log(0.99)
    trans = T.math('EXPONENT', T.math('MULTIPLY', thick, ln99))
    # the sun's light crosses more of the layer the lower it is (normalised to 30 degrees up)
    # after sunset (Real Place) the light reaches the layer level, from under the horizon
    c_alt = max(s['sun_alt'], 1.5) if CLOUD_SUNSET is not None else s['sun_alt']
    slant = (0.5 / max(math.sin(math.radians(c_alt)), 0.05)) ** CLOUD_SLANT   # (sun below the horizon)
    sd = formats.sun_direction(s['sun_heading'], c_alt)
    if CLOUD_ENGINE and sd[2] > 0.01:
        # CloudMarch's flat-layer branch (0x1001d020, clouds.sun_march): from depth
        # z0 = -view.z / cell (within half the layer's depth) up to its top in steps of sun.z / 8,
        # the sum of density + bias at points stepping (sun - view).xy / 8 cells sideways (at most
        # 128), times contrast / 8; the light through is 0.99 ** (that * slant / 4 /
        # |(sun - view).xy, 1|).  Sampled here at CLOUD_MARCH_N points along the path, from the
        # pattern (bilinear) and the turbulence's mean at the march's limit of 8, which over so many
        # steps is the engine's own to within a percent (checked against its log under Sunset)
        half = c['depth'] / 2.0
        z0 = T.math('MINIMUM', T.math('MAXIMUM', T.math('DIVIDE', vz, -cell), -half), half)
        dz = sd[2] / 8.0
        steps = T.math('MINIMUM', T.math('CEIL', T.math('DIVIDE', T.math('SUBTRACT', half, z0), dz)), 128.0)
        vzs = T.math('ADD', vz, T.math('MULTIPLY', T.math('SIGN', vz), 1e-6))
        x0 = T.math('ADD', u, T.math('MULTIPLY', T.math('DIVIDE', vx, vzs), z0))
        y0 = T.math('ADD', v, T.math('MULTIPLY', T.math('DIVIDE', vy, vzs), z0))
        ex, ey = T.math('SUBTRACT', sd[0], vx), T.math('SUBTRACT', sd[1], vy)
        ox, oy = T.math('MULTIPLY', ex, 1.0 / 8.0), T.math('MULTIPLY', ey, 1.0 / 8.0)
        const = float(c['bias']) + small * clouds.turbulence_mean(8.0)
        K = CLOUD_MARCH_N
        Gm = T.group(name + ' march', [('x0', 'FLOAT', x0), ('y0', 'FLOAT', y0), ('ox', 'FLOAT', ox),
                                       ('oy', 'FLOAT', oy), ('steps', 'FLOAT', steps)])
        tot = None
        for k in range(K):
            jk = Gm.math('SUBTRACT', Gm.math('MULTIPLY', Gm.inp['steps'], (k + 0.5) / K), 0.5)
            xk = Gm.math('ADD', Gm.inp['x0'], Gm.math('MULTIPLY', jk, Gm.inp['ox']))
            yk = Gm.math('ADD', Gm.inp['y0'], Gm.math('MULTIPLY', jk, Gm.inp['oy']))
            vec = Gm.node('ShaderNodeCombineXYZ')
            Gm.link(Gm.math('DIVIDE', Gm.math('ADD', xk, 0.5), float(n + 1)), vec.inputs[0])
            Gm.link(Gm.math('DIVIDE', Gm.math('ADD', yk, 0.5), float(n + 1)), vec.inputs[1])
            tex = Gm.node('ShaderNodeTexImage', image=img, interpolation='Linear', extension='EXTEND')
            Gm.link(vec.outputs[0], tex.inputs['Vector'])
            sc_ = Gm.node('ShaderNodeSeparateColor')
            Gm.link(tex.outputs['Color'], sc_.inputs[0])
            ins = Gm.math('MULTIPLY', Gm.math('MULTIPLY', Gm.math('GREATER_THAN', xk, -1e-6), Gm.math('GREATER_THAN', yk, -1e-6)),
                          Gm.math('MULTIPLY', Gm.math('LESS_THAN', xk, float(n)), Gm.math('LESS_THAN', yk, float(n))))
            val = Gm.math('MULTIPLY', Gm.math('ADD', sc_.outputs[0], const), ins)
            tot = val if tot is None else Gm.math('ADD', tot, val)
        tot = Gm.finish([('sum', Gm.math('DIVIDE', Gm.math('MULTIPLY', tot, Gm.inp['steps']), float(K)))])['sum']
        tot.node.name = tot.node.label = 'Cloud march'
        steps.node.name = steps.node.label = 'Cloud steps'
        lenxy = T.math('SQRT', T.math('ADD', T.math('ADD', T.math('MULTIPLY', ex, ex), T.math('MULTIPLY', ey, ey)), 1.0))
        tau = T.math('DIVIDE', T.math('MULTIPLY', T.math('MAXIMUM', T.math('MULTIPLY', tot, c['contrast'] / 8.0), 0.0),
                                      T.math('MULTIPLY', vslant, 0.25)), lenxy)
        sun_t = T.math('EXPONENT', T.math('MULTIPLY', tau, ln99))
    elif CLOUD_MARCH and sd[2] > 0.01 and not CLOUD_ENGINE:
        # the engine's flat layer (0x1001d430 with 0x1001d020): from height z0 = -view.z / 8 in a
        # slab of half thickness q depth / 256, steps of (sun - view) / 8 (cells, sideways) and
        # sun.z / 8 (up) to depth / 2, summing max(density, 0) where the step is inside the slab,
        # times contrast / 8; the light through is 0.99 ** (sum * 0.25 / |(sun - view).xy, 1|).
        # Sampled here at CLOUD_MARCH_N points along that path
        half = c['depth'] / 2.0
        z0 = T.math('MINIMUM', T.math('MAXIMUM', T.math('MULTIPLY', vz, -1.0 / 8.0), -half), half)
        dz = sd[2] / 8.0
        steps = T.math('MINIMUM', T.math('CEIL', T.math('DIVIDE', T.math('SUBTRACT', half, z0), dz)), 128.0)
        ox = T.math('MULTIPLY', T.math('SUBTRACT', sd[0], vx), 1.0 / 8.0)
        oy = T.math('MULTIPLY', T.math('SUBTRACT', sd[1], vy), 1.0 / 8.0)
        tot = None
        K = CLOUD_MARCH_N
        for k in range(K):
            jk = T.math('MULTIPLY', steps, (k + 0.5) / K)
            dk = T.math('ADD', density(T.math('ADD', u, T.math('MULTIPLY', jk, ox)), T.math('ADD', v, T.math('MULTIPLY', jk, oy)),
                                       CLOUD_OCTAVES[:2]), float(c['bias']))
            zk = T.math('ABSOLUTE', T.math('ADD', z0, T.math('MULTIPLY', jk, dz)))
            ins = T.math('LESS_THAN', zk, T.math('MULTIPLY', dk, c['depth'] / 256.0))
            val = T.math('MULTIPLY', T.math('MAXIMUM', dk, 0.0), ins)
            tot = val if tot is None else T.math('ADD', tot, val)
        lenxy = T.math('SQRT', T.math('ADD', T.math('ADD', T.math('MULTIPLY', T.math('MULTIPLY', ox, ox), 64.0),
                                                     T.math('MULTIPLY', T.math('MULTIPLY', oy, oy), 64.0)), 1.0))
        tau = T.math('DIVIDE', T.math('MULTIPLY', T.math('MULTIPLY', tot, steps),
                                      c['contrast'] / 8.0 / K * 0.25 * CLOUD_MARCH_K), lenxy)
        sun_t = T.math('EXPONENT', T.math('MULTIPLY', tau, ln99))
    else:
        sun_t = T.math('EXPONENT', T.math('MULTIPLY', thick, ln99 * 0.25 * CLOUD_SHADOW * slant))
    # brightest looking towards the sun: 256 (1 - exp(-(1 / angle) ** sqrt(T) / 256))
    dot = T.node('ShaderNodeVectorMath', operation='DOT_PRODUCT')
    T.link(geo.outputs['Incoming'], dot.inputs[0])
    dot.inputs[1].default_value = tuple(-x for x in sd)
    ang = T.math('MAXIMUM', T.math('ARCCOSINE', T.math('MINIMUM', T.math('MAXIMUM', _sock(dot.outputs, 'Value'), -1.0), 1.0)),
                 0.00872665)
    glow = T.math('POWER', T.math('DIVIDE', 1.0, ang), T.math('SQRT', trans))
    phase = T.math('MULTIPLY', T.math('SUBTRACT', 1.0, T.math('EXPONENT', T.math('DIVIDE', glow, -256.0))), 256.0)
    # light, in this importer's units: the engine's 1.5 * sun is the Blender sun's E / pi, and
    # the engine's other light terms (toward, up, away) are in its units, SUN_K / 1.2 of ours
    u0 = 1.0 / LIGHT_K if LIGHT_ENGINE else SUN_K / 1.2 * FIT_LIGHT   # the engine's light units in ours
    sl = s['sky_light_scale']
    if CLOUD_ENGINE and ENGINE_ATMOSPHERE:
        # CloudShade: (strength * sun colour at the layer * glow * sun_t + toward * sun_t + rest)
        # times the haze colour, the sun's colour being the atmosphere's at the layer's altitude
        # (sun_colour_at, 0x1001a100), all in the engine's units (u0 of this importer's)
        from . import atmosphere
        sca = atmosphere.Atmosphere(s, terrain.w, terrain.h, terrain.scale).sun_colour(alt) \
            if CLOUD_SUNSET is None else CLOUD_SUNSET
        sunc = [u0 * s['sun_strength'] * sca[k] * CLOUD_TWILIGHT for k in range(3)]
        tint_k = list(s['haze_colour'])
        ks, ka = 1.0, 1.0
    else:
        if CLOUD_SUNSET is not None:
            dm = CLOUD_SUNSET
        elif ENGINE_ATMOSPHERE:
            dm = sun_dimming(s, terrain, alt)
        else:
            dm = [t * d * 0.9 / 0.8 for t, d in zip(sun_transmittance(s['sun_alt']), atmosphere_dim(s))]
        sunc = [SUN_K * s['sun_strength'] / 1.5 * s['sun_colour'][k] * dm[k] * FIT_LIGHT * CLOUD_TWILIGHT for k in range(3)]
        tint_k = [0.5, 0.5, 0.5]
        ks, ka = CLOUD_SUN, CLOUD_AMB
    lit = T.math('MULTIPLY', phase, sun_t)
    comb = T.node('ShaderNodeCombineXYZ')
    tw_gain, tw_share = 1.0, 1.0
    if s.get('twilight'):
        # with the twilight sky the clouds' sky light fades as the sky's does, and the clouds
        # are drawn as bright as the sky behind them is
        from . import atmosphere
        A = haze['atmosphere'] if haze and haze.get('atmosphere') is not None else \
            atmosphere.Atmosphere(s, terrain.w, terrain.h, terrain.scale)
        camg = [v / scale for v in s['camera']]
        tw_gain, tw_share = A.twilight_gain(camg), A.twilight_share(camg)
    for k, axis in enumerate('XYZ'):
        toward = u0 * sl * s['sky_light_toward'][k] * tw_share
        rest = u0 * sl * (s['sky_light_up'][k] + s['sky_light_away'][k]) * tw_share
        col = T.math('ADD', T.math('MULTIPLY', lit, tint_k[k] * ks * sunc[k]),
                     T.math('MULTIPLY', T.math('ADD', T.math('MULTIPLY', sun_t, toward), rest), tint_k[k] * ka))
        T.link(col, comb.inputs[axis])
    for sock, lab in ((trans, 'Cloud trans'), (sun_t, 'Cloud sun_t'), (phase, 'Cloud phase')):
        sock.node.name = sock.node.label = lab
    comb.name = comb.label = 'Cloud colour'
    em = T.node('ShaderNodeEmission')
    if tw_gain != 1.0:
        em.inputs['Strength'].default_value = tw_gain
    see = T.node('ShaderNodeBsdfTransparent')
    mix = T.node('ShaderNodeMixShader')
    T.link(T.math('SUBTRACT', 1.0, trans), mix.inputs[0])
    T.link(see.outputs[0], mix.inputs[1])
    if CLOUD_ENGINE and haze and haze.get('engine') and s['camera'][2] / scale < alt - 0.5:
        # the air in front of the cloud as the sky's own march has it (the part of it below the
        # sheet, atmosphere.lower_haze): T * cloud + what that air adds, looked up by direction.
        # The analytic haze takes the sun's colour at one height, which under Sunset (no sun
        # below the cloud layer) left out the sunlit air just under the clouds
        import numpy as np
        A = haze['atmosphere']
        add, thr = A.lower_haze_images([v / scale for v in s['camera']])
        add[:, :, :3] /= LIGHT_K

        def env_image(nm, px):
            im = bpy.data.images.new(name + ' ' + nm, px.shape[1], px.shape[0], alpha=False, float_buffer=True)
            try:
                im.colorspace_settings.name = 'Non-Color'
            except TypeError:
                pass
            im.pixels.foreach_set(np.ascontiguousarray(px, np.float32).ravel())
            im.pack()
            env = T.node('ShaderNodeTexEnvironment')
            env.image = im
            env.interpolation = 'Linear'
            T.link(vdir.outputs[0], env.inputs['Vector'])
            return env.outputs['Color']
        vdir = T.node('ShaderNodeVectorMath', operation='SCALE')
        T.link(geo.outputs['Incoming'], vdir.inputs[0])
        _sock(vdir.inputs, 'Scale').default_value = -1.0
        mul = T.node('ShaderNodeVectorMath', operation='MULTIPLY')
        T.link(comb.outputs[0], mul.inputs[0])
        T.link(env_image('air through', thr), mul.inputs[1])
        addn = T.node('ShaderNodeVectorMath', operation='ADD')
        T.link(mul.outputs[0], addn.inputs[0])
        T.link(env_image('air added', add), addn.inputs[1])
        T.link(addn.outputs[0], em.inputs['Color'])
        T.link(em.outputs[0], mix.inputs[2])
    else:
        HZ = _haze_nodes(T, haze) if haze and haze.get('engine') else None
        T.link(tint(T, comb.outputs[0], HZ), em.inputs['Color'])
        # haze on the cloud's own light only: what shows through it is the sky, hazed already
        T.link(_hazed(T, em.outputs[0], haze, HZ), mix.inputs[2])
    T.link(mix.outputs[0], out.inputs['Surface'])
    me.materials.append(m)
    return ob


# ------------------------------------------------------------------------------- sun, sky
def _standard(s):
    """Standard_average.atm's settings with this scene's sun: what the fitted lights were fitted to."""
    std = formats.scene_settings()
    for k in ('sun_heading', 'sun_alt'):
        std[k] = s[k]
    std['clouds_on'] = True
    return std


def sun_dimming(s, terrain, hgt=None):
    """Per channel, how the air and the cloud layer dim and redden the sun at height hgt (grid
    units; the terrain's middle height if None): the fitted sun_transmittance() (Standard's air),
    times the engine's sun colour (atmosphere.sun_colour, from its table) over what it is in
    Standard_average.atm's air.  Overcast and sunset skies let no sun under the cloud layer."""
    tr = sun_transmittance(s['sun_alt'])
    if not ENGINE_ATMOSPHERE or terrain is None:
        return tuple(t * d for t, d in zip(tr, atmosphere_dim(s)))
    from . import atmosphere
    hs = sorted(float(v) for v in terrain.heights)
    ground = hs[len(hs) // 2] / terrain.scale
    hgt = ground if hgt is None else hgt
    this = atmosphere.Atmosphere(s, terrain.w, terrain.h, terrain.scale).sun_colour(hgt)
    std = atmosphere.Atmosphere(_standard(s), terrain.w, terrain.h, terrain.scale).sun_colour(ground)
    return tuple(t * a / max(b, 1e-6) for t, a, b in zip(tr, this, std))


def sun_transmittance(alt):
    """The engine's sun on flat ground dims and yellows as it sinks: per-channel transmittance
    fitted to the engine's renders under Standard_average.atm (airmass 1 at the zenith)."""
    m = 1.0 / math.sin(math.radians(max(alt, 2.0)))
    return tuple(math.exp(-tau * (m - 1.0)) for tau in SUN_TAU)


def _ground_height(terrain):
    hs = sorted(float(v) for v in terrain.heights)
    return hs[len(hs) // 2] / terrain.scale


def engine_sun(s, terrain, hgt=None):
    """The engine's sun on a face turned to it at height hgt (grid units; the terrain's middle
    height if None), STRE * sun_colour_at (atmosphere.sun_colour), in this importer's units."""
    from . import atmosphere
    hgt = _ground_height(terrain) if hgt is None else hgt
    sc = atmosphere.Atmosphere(s, terrain.w, terrain.h, terrain.scale).sun_colour(hgt)
    return [s['sun_strength'] * c / LIGHT_K for c in sc]


def _sun_table_image(s, terrain, n=256):
    """engine_sun by height as a row of n texels from below the terrain's lowest point to above
    its highest: (image, lowest, highest), in grid units."""
    import numpy as np
    from . import atmosphere
    lo = min(float(v) for v in terrain.heights) / terrain.scale - 1.0
    hi = max(float(v) for v in terrain.heights) / terrain.scale + 1.0
    A = atmosphere.Atmosphere(s, terrain.w, terrain.h, terrain.scale)
    img = bpy.data.images.new('Terragen sun by height', n, 1, alpha=False, float_buffer=True)
    try:
        img.colorspace_settings.name = 'Non-Color'
    except TypeError:
        pass
    if hasattr(img, 'use_half_precision'):
        img.use_half_precision = False
    px = np.zeros((1, n, 4), np.float32)
    for i in range(n):
        sc = A.sun_colour(lo + (hi - lo) * i / (n - 1))
        px[0, i, :3] = [s['sun_strength'] * c / LIGHT_K for c in sc]
        px[0, i, 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'OPEN_EXR'
    try:
        img.pack()
    except RuntimeError:
        pass
    return img, lo, hi


def sun_radiance(s, terrain=None, hgt=None):
    """The sun's light on flat white ground facing it (the sun lamp's strength / pi), per channel."""
    if LIGHT_ENGINE and ENGINE_ATMOSPHERE and terrain is not None:
        return engine_sun(s, terrain, hgt)
    col = [c * k for c, k in zip(s['sun_colour'], sun_dimming(s, terrain))]
    return [SUN_K * s['sun_strength'] / 1.5 * c * FIT_LIGHT for c in col]


def build_sun(name, s, collection, terrain=None):
    light = bpy.data.lights.new(name, 'SUN')
    if LIGHT_ENGINE and ENGINE_ATMOSPHERE and terrain is not None:
        # the engine's sun at the terrain's middle height; a Blender sun of strength E gives E/pi
        col = engine_sun(s, terrain)
        top = max(max(col), 1e-6)
        light.color = tuple(c / top for c in col)
        light.energy = math.pi * top
    else:
        col = [c * k for c, k in zip(s['sun_colour'], sun_dimming(s, terrain))]
        top = max(max(col), 1e-6)
        light.color = tuple(c / top for c in col)
        # measured: the engine's standard sun (strength 1.5) lights flat white ground to
        # SUN_K * LIGC * sin(altitude) in its light units; a Blender sun of strength E gives E/pi
        light.energy = math.pi * SUN_K * s['sun_strength'] / 1.5 * top * FIT_LIGHT
    light.angle = math.radians(max(s['sun_diameter'], 0.01))
    ob = bpy.data.objects.new(name, light)
    collection.objects.link(ob)
    d = Vector(formats.sun_direction(s['sun_heading'], s['sun_alt']))
    ob.rotation_mode = 'QUATERNION'
    ob.rotation_quaternion = (-d).to_track_quat('-Z', 'Y')
    ob.location = (0, 0, 0)
    return ob


def sky_texture(T, name, s, terrain, width=1024, height=512, mode='camera'):
    """The engine's sky as seen from the camera, baked into an equirectangular image, as an
    Environment Texture node (in Blender's units).  mode 'upper': only the air above the cloud
    layer's sheet; 'water': as seen from the water level below the camera."""
    from . import atmosphere
    import numpy as np
    A = atmosphere.Atmosphere(s, terrain.w, terrain.h, terrain.scale)
    cam = [v / terrain.scale for v in s['camera']]
    if mode == 'water':
        cam[2] = s['water_level'] / terrain.scale
    px = A.sky_image(cam, width, height, lower=(mode != 'upper'))
    px[:, :, :3] /= LIGHT_K
    img = bpy.data.images.new(name + ' sky ' + mode, width, height, alpha=False, float_buffer=True)
    img.pixels.foreach_set(px.ravel())
    img.pack()
    env = T.node('ShaderNodeTexEnvironment', (200, 200))
    env.image = img
    env.interpolation = 'Linear'
    return env.outputs['Color']


def build_world(name, s, style='TERRAGEN', sun_obj=None, strength=1.0, terrain=None):
    world = bpy.data.worlds.new(name)
    try:
        world.use_nodes = True
    except Exception:
        pass
    world.node_tree.nodes.clear()
    T = _Tree(world.node_tree)
    out = T.node('ShaderNodeOutputWorld', (900, 0))
    bg = T.node('ShaderNodeBackground', (650, 0))
    T.link(bg.outputs[0], out.inputs['Surface'])
    bg.inputs['Strength'].default_value = strength
    if style == 'PHYSICAL':
        sky = T.node('ShaderNodeTexSky', (300, 0))
        types = sky.bl_rna.properties['sky_type'].enum_items.keys()
        for t in ('MULTIPLE_SCATTERING', 'NISHITA', 'SINGLE_SCATTERING'):
            if t in types:
                sky.sky_type = t
                break
        if hasattr(sky, 'sun_disc'):
            sky.sun_disc = False      # the Sun light is the sun
        if hasattr(sky, 'sun_elevation'):
            sky.sun_elevation = math.radians(s['sun_alt'])
            # the sky texture's rotation is the sun's heading itself, clockwise from +y as
            # Terragen's is (checked against the sun lamp's shadows)
            sky.sun_rotation = math.radians(s['sun_heading'])
        if hasattr(sky, 'air_density'):
            sky.air_density = 1.0
        if hasattr(sky, 'dust_density'):
            sky.dust_density = max(0.0, min(10.0, s['haze_density'] * 5.0))
        T.link(sky.outputs[0], bg.inputs['Color'])
        # the physical sky is in physical units: bring it to the sun light's scale
        bg.inputs['Strength'].default_value = strength * 0.05
        return world
    # Terragen's sky, fitted to the engine's renders under Standard_average.atm: per channel,
    # zenith + (horizon - zenith) * exp(-elevation / k), plus a glow round the sun.  The zenith
    # and horizon colours are mixes of the atmosphere's blue sky colour and haze colour.
    zen, hor = sky_colours(s)
    ground = tuple(c * 0.5 for c in hor)
    tc = T.node('ShaderNodeTexCoord', (-1100, 0))
    nrm = T.node('ShaderNodeVectorMath', (-900, 0), operation='NORMALIZE')
    T.link(tc.outputs['Generated'], nrm.inputs[0])
    sep = T.node('ShaderNodeSeparateXYZ', (-700, 0))
    T.link(nrm.outputs[0], sep.inputs[0])
    z = sep.outputs[2]
    elev = T.math('MULTIPLY', T.math('ARCSINE', T.math('MAXIMUM', z, 0.0)), 180.0 / math.pi)
    comb = T.node('ShaderNodeCombineXYZ', (200, 0))
    sd = Vector(formats.sun_direction(s['sun_heading'], s['sun_alt']))
    dot = T.node('ShaderNodeVectorMath', (-700, -300), operation='DOT_PRODUCT')
    T.link(nrm.outputs[0], dot.inputs[0])
    dot.inputs[1].default_value = tuple(sd)
    cosang = T.math('MINIMUM', T.math('MAXIMUM', _sock(dot.outputs, 'Value'), -1.0), 1.0)
    theta = T.math('MULTIPLY', T.math('ARCCOSINE', cosang), 180.0 / math.pi)
    glow = T.math('MULTIPLY', T.math('EXPONENT', T.math('MULTIPLY', T.math('SQRT', T.math('DIVIDE', theta, SKY_GLOW_WIDTH)), -1.0)),
                  T.math('EXPONENT', T.math('DIVIDE', elev, -SKY_GLOW_FALLOFF)))
    if s['sun_alt'] < -4.6:
        glow = T.val(0.0)
    gscale = SKY_GLOW * s['sun_strength'] / 1.5
    below = T.math('MINIMUM', T.math('MAXIMUM', T.math('MULTIPLY', z, -20.0), 0.0), 1.0)
    for i, axis in enumerate('XYZ'):
        t = T.math('EXPONENT', T.math('DIVIDE', elev, -SKY_DECAY[i]))
        c = T.math('ADD', T.math('MULTIPLY', t, hor[i] - zen[i]), zen[i])
        c = T.math('ADD', c, T.math('MULTIPLY', glow, gscale * s['sun_colour'][i]))
        c = T.math('ADD', T.math('MULTIPLY', c, T.math('SUBTRACT', 1.0, below)), T.math('MULTIPLY', below, ground[i]))
        T.link(c, comb.inputs[axis])
    # The light the sky gives surfaces.  The engine's (light_setup, 0x1002af00) is per channel
    # toward (1 + d) / 2 + up (1 + n.z) / 2 + away (1 - d) / 2 on a face with normal n, d = n . sun:
    # most of the blue comes from straight up, so a cliff gets far less of it than flat ground and
    # its shade is darker and greyer.  A sky whose brightness is a + b (dir . sun) + c dir.z gives
    # a face just that (a + 2/3 (b d + c n.z), over pi), so the surfaces see such a sky, scaled to
    # give flat ground what SKY_AMBIENT times the visible sky would, dimmed in dense air.
    lp = T.node('ShaderNodeLightPath', (200, 300))
    terms, dim = sky_light_terms(s)
    amb = T.node('ShaderNodeCombineXYZ', (400, -200))
    for i, axis in enumerate('XYZ'):
        a, b, c = terms[i]
        v = T.math('ADD', T.math('ADD', T.math('MULTIPLY', _sock(dot.outputs, 'Value'), b), T.math('MULTIPLY', z, c)), a)
        T.link(T.math('MAXIMUM', v, 0.0), amb.inputs[axis])
    if ANALYTIC_AMBIENT:
        # the surfaces add the sky's light themselves (ambient()), without noise
        amb = T.node('ShaderNodeCombineXYZ', (400, -200))
    seen_sky = comb.outputs[0]
    if ENGINE_ATMOSPHERE and terrain is not None:
        seen_sky = sky_texture(T, name, s, terrain)
    # reflections (water) see the sky itself, dimmed as the rest of the sky's light
    vm = T.node('ShaderNodeVectorMath', (400, -400), operation='MULTIPLY')
    refl_sky = seen_sky
    if ENGINE_ATMOSPHERE and terrain is not None and WATER_SKY != 'camera':
        refl_sky = sky_texture(T, name, s, terrain, mode=WATER_SKY)
    T.link(refl_sky, vm.inputs[0])
    vm.inputs[1].default_value = tuple(SKY_AMBIENT * k for k in dim) if REFL_SKY_DIM else (1.0, 1.0, 1.0)
    refl = vm.outputs[0]
    if WATER_ENGINE and sun_obj is not None:
        # the water adds the sun's glint itself (build_water), as the engine does: past the clouds
        # and the land.  Its mirror shows neither the sun lamp nor a glint in the sky
        sun_obj.visible_glossy = False
    seen = T.mix_rgb(lp.outputs['Is Camera Ray'], refl, seen_sky)
    if ANALYTIC_AMBIENT:
        # nothing lights the surfaces through the sky as a lamp (they add its light themselves),
        # so Cycles needn't sample it as one: it would see the glint there and speckle the land
        cw = getattr(world, 'cycles', None)
        if cw is not None:
            if hasattr(cw, 'sampling_method'):
                cw.sampling_method = 'NONE'
            elif hasattr(cw, 'sample_as_light'):
                cw.sample_as_light = False
    T.link(T.mix_rgb(lp.outputs['Is Diffuse Ray'], seen, amb.outputs[0]), bg.inputs['Color'])
    bg.inputs['Strength'].default_value = strength
    return world


def sky_light_terms(s):
    """The sky light surfaces get, as a sky whose brightness is a + b (dir . sun) + c dir.z per
    channel: ([(a, b, c)] * 3, the dimming used for reflections)."""
    to, upc, aw = s['sky_light_toward'], s['sky_light_up'], s['sky_light_away']
    sd = Vector(formats.sun_direction(s['sun_heading'], s['sun_alt']))
    sz = max(math.sin(math.radians(s['sun_alt'])), 0.0)
    eng_of = lambda q, i: q['sky_light_toward'][i] * (1 + sz) / 2 + q['sky_light_up'][i] + q['sky_light_away'][i] * (1 - sz) / 2
    if ENGINE_ATMOSPHERE:
        # the engine's sky light depends on BGLI alone, not on the air: scale it as it is in
        # Standard_average.atm, where the fitted sky fixed it
        std = _standard(s)
        flat = sky_flat_light(std, *sky_colours(std), sd)
        dim = (1.0, 1.0, 1.0)
        ratio = [flat[i] / max(eng_of(std, i), 1e-6) * s['sky_light_scale'] / std['sky_light_scale'] for i in range(3)]
        mean = sum(ratio) / 3.0
        ratio = [FIT_LIGHT * (mean + AMB_TINT * (r - mean)) for r in ratio]
    else:
        flat = sky_flat_light(s, *sky_colours(s), sd)
        dim = atmosphere_dim(s)
        ratio = [dim[i] * flat[i] / max(eng_of(s, i), 1e-6) for i in range(3)]
    terms = []
    for i in range(3):
        k = SKY_AMBIENT * ratio[i]
        terms.append((k * (to[i] + upc[i] + aw[i]) / 2, k * 0.75 * (to[i] - aw[i]), k * 0.75 * upc[i]))
    return terms, dim


def ambient(T, s, colour, normal):
    """The sky's light off a matt surface of this colour with this (world) normal, as the light
    from the sky of sky_light_terms() gives it: colour (a + 2/3 (b n.sun + c n.z)).  Worked out
    here rather than sampled by Cycles, as the engine works it out, so shade has no speckle."""
    terms, _ = sky_light_terms(s)
    if LIGHT_ENGINE and ENGINE_ATMOSPHERE:
        # the engine's own (light_setup, apply_light_terms): BRSC (DIFC (1 + d) / 2 + UPSC (1 + n.z) / 2
        # + SDSC (1 - d) / 2), d = n . sun, in its units: a + b d + c n.z
        k = s['sky_light_scale'] / LIGHT_K
        to, upc, aw = s['sky_light_toward'], s['sky_light_up'], s['sky_light_away']
        terms = [(k * (to[i] + upc[i] + aw[i]) / 2, k * (to[i] - aw[i]) / 2 * 1.5, k * upc[i] / 2 * 1.5) for i in range(3)]
    sd = formats.sun_direction(s['sun_heading'], s['sun_alt'])
    dot = T.node('ShaderNodeVectorMath', operation='DOT_PRODUCT')
    T.link(normal, dot.inputs[0])
    dot.inputs[1].default_value = tuple(sd)
    sep = T.node('ShaderNodeSeparateXYZ')
    T.link(normal, sep.inputs[0])
    comb = T.node('ShaderNodeCombineXYZ')
    ga = 1.0 if LIGHT_ENGINE and ENGINE_ATMOSPHERE else GROUND_AMBIENT
    for i, axis in enumerate('XYZ'):
        a, b, c = [ga * t for t in terms[i]]
        v = T.math('ADD', T.math('ADD', T.math('MULTIPLY', _sock(dot.outputs, 'Value'), 2.0 / 3.0 * b),
                                  T.math('MULTIPLY', sep.outputs[2], 2.0 / 3.0 * c)), a)
        T.link(T.math('MAXIMUM', v, 0.0), comb.inputs[axis])
    mul = T.node('ShaderNodeVectorMath', operation='MULTIPLY')
    if isinstance(colour, tuple):
        mul.inputs[0].default_value = tuple(colour[:3])
    else:
        T.link(colour, mul.inputs[0])
    T.link(comb.outputs[0], mul.inputs[1])
    em = T.node('ShaderNodeEmission')
    T.link(mul.outputs[0], em.inputs['Color'])
    return em.outputs[0]


def sun_light(T, s, terrain, colour, normal):
    """The sun's light off a matt surface with this (world) normal, worked out here as the
    engine's light_terms (0x1002d2a0) does: lambert on the bumped normal alone, times the land's
    shadow (shadow_toward_sun, smoothstepped).  Cycles' own sun gives no light where the sun is
    behind the triangle itself, however far the bumps tilt the shading normal toward it, which
    left grass on slopes turned from the sun far darker than the engine's."""
    col = [c * k for c, k in zip(s['sun_colour'], sun_dimming(s, terrain))]
    k = SUN_K * s['sun_strength'] / 1.5 * FIT_LIGHT * SHADER_SUN_K     # what build_sun's lamp gives, over pi
    sd = formats.sun_direction(s['sun_heading'], s['sun_alt'])
    dot = T.node('ShaderNodeVectorMath', operation='DOT_PRODUCT')
    T.link(normal, dot.inputs[0])
    dot.inputs[1].default_value = tuple(sd)
    lam = T.math('MAXIMUM', _sock(dot.outputs, 'Value'), 0.0)
    if s.get('shadows', True):
        # the engine walks from 0.125 grid units over the point along the ray to the sun's lower
        # edge (half its diameter down): shaded from where the ground meets that ray
        img, w, h = _shadow_image(terrain, s['sun_heading'], s['sun_alt'] - s['sun_diameter'] / 2.0, upstream=True)
        geo = T.node('ShaderNodeNewGeometry')
        psep = T.node('ShaderNodeSeparateXYZ')
        T.link(geo.outputs['Position'], psep.inputs[0])
        px, py, pz = (T.math('DIVIDE', psep.outputs[i], terrain.scale) for i in range(3))
        px, py = _wrap_xy(T, px, py)
        v = T.node('ShaderNodeCombineXYZ')
        T.link(T.math('DIVIDE', T.math('ADD', px, 0.5), float(w)), v.inputs[0])
        T.link(T.math('DIVIDE', T.math('ADD', py, 0.5), float(h)), v.inputs[1])
        tex = T.node('ShaderNodeTexImage')
        tex.image = img
        tex.interpolation = 'Linear'
        tex.extension = 'CLIP'
        T.link(v.outputs[0], tex.inputs['Vector'])
        sc = T.node('ShaderNodeSeparateColor')
        T.link(tex.outputs['Color'], sc.inputs[0])
        top = T.math('SUBTRACT', sc.outputs[0], SHADOW_OFFSET)
        x = T.math('ADD', T.math('DIVIDE', T.math('SUBTRACT', T.math('SUBTRACT', top, pz), SUN_SHADOW_B), SUN_SHADOW_W), 0.5, clamp=True)
        sh = T.math('MULTIPLY', T.math('MULTIPLY', x, x), T.math('SUBTRACT', 3.0, T.math('MULTIPLY', x, 2.0)))
        lam = T.math('MULTIPLY', lam, T.math('SUBTRACT', 1.0, sh))
    mul = T.node('ShaderNodeVectorMath', operation='MULTIPLY')
    if isinstance(colour, tuple):
        mul.inputs[0].default_value = tuple(colour[:3])
    else:
        T.link(colour, mul.inputs[0])
    if LIGHT_ENGINE and ENGINE_ATMOSPHERE:
        # the engine's sun at the point's height (sun_light_at: sun_colour_at, from its table)
        img_s, lo, hi = _sun_table_image(s, terrain)
        g2 = T.node('ShaderNodeNewGeometry')
        ps = T.node('ShaderNodeSeparateXYZ')
        T.link(g2.outputs['Position'], ps.inputs[0])
        n_ = img_s.size[0]
        tv = T.node('ShaderNodeCombineXYZ')
        fr = T.math('DIVIDE', T.math('SUBTRACT', T.math('DIVIDE', ps.outputs[2], terrain.scale), lo), hi - lo)
        T.link(T.math('DIVIDE', T.math('ADD', T.math('MULTIPLY', fr, n_ - 1.0), 0.5), float(n_)), tv.inputs[0])
        tv.inputs[1].default_value = 0.5
        tt = T.node('ShaderNodeTexImage', image=img_s, interpolation='Linear', extension='EXTEND')
        T.link(tv.outputs[0], tt.inputs['Vector'])
        T.link(tt.outputs['Color'], mul.inputs[1])
    else:
        mul.inputs[1].default_value = tuple(k * c for c in col)
    scl = T.node('ShaderNodeVectorMath', operation='SCALE')
    T.link(mul.outputs[0], scl.inputs[0])
    T.link(lam, _sock(scl.inputs, 'Scale'))
    em = T.node('ShaderNodeEmission')
    T.link(scl.outputs[0], em.inputs['Color'])
    return em.outputs[0]


def sky_flat_light(s, zen, hor, sd):
    """The light flat ground gets from the sky as the camera sees it (over pi), per channel."""
    out = [0.0, 0.0, 0.0]
    ne, na = 45, 72
    for i in range(ne):
        el = (i + 0.5) / ne * math.pi / 2
        ce, se = math.cos(el), math.sin(el)
        w = ce * se * (math.pi / 2 / ne) * (2 * math.pi / na) / math.pi
        for j in range(na):
            az = (j + 0.5) / na * 2 * math.pi
            d = (ce * math.cos(az), ce * math.sin(az), se)
            cosang = max(-1.0, min(1.0, d[0] * sd[0] + d[1] * sd[1] + d[2] * sd[2]))
            theta = math.degrees(math.acos(cosang))
            eld = math.degrees(el)
            glow = 0.0 if s['sun_alt'] < -4.6 else math.exp(-math.sqrt(theta / SKY_GLOW_WIDTH)) * math.exp(-eld / SKY_GLOW_FALLOFF)
            for c in range(3):
                t = math.exp(-eld / SKY_DECAY[c])
                L = zen[c] + t * (hor[c] - zen[c]) + glow * SKY_GLOW * s['sun_strength'] / 1.5 * s['sun_colour'][c]
                out[c] += L * w
    return out


def sky_colours(s):
    """(zenith, horizon) linear colours from the atmosphere's blue sky and haze colours."""
    b, h = s['sky_colour'], s['haze_colour']
    zen = tuple(0.095 * bc + 0.036 * hc for bc, hc in zip(b, h))
    hor = tuple(0.38 * bc + 0.565 * hc for bc, hc in zip(b, h))
    return zen, hor


# --------------------------------------------------------------------------------- camera
def build_camera(name, terrain, s, collection):
    cam_data = bpy.data.cameras.new(name)
    cam_data.sensor_fit = 'HORIZONTAL'
    # Terragen's projection: screen x = (P - cam).right / depth * zoom, x from -1 to 1
    cam_data.angle = 2.0 * math.atan(1.0 / max(s['zoom'], 1e-3))
    ext = max(terrain.w, terrain.h) * terrain.scale
    cam_data.clip_start = max(0.05, terrain.scale / 300.0)
    cam_data.clip_end = ext * 8.0
    ob = bpy.data.objects.new(name, cam_data)
    collection.objects.link(ob)
    cam, tgt = s['camera'], s['target']
    if not s['has_camera']:
        # Terragen's new-world camera: middle of the south edge looking north, a little above
        # the ground there
        i = terrain.w // 2
        z0 = terrain.height(i, 0)
        cam = [i * terrain.scale, 0.0, z0 + 30.0]
        tgt = [i * terrain.scale, (terrain.h - 1) * terrain.scale * 0.5, z0 + 30.0]
    f, r, u = formats.camera_basis(cam, tgt, s['bank'])
    rot = Matrix((r, u, tuple(-v for v in f))).transposed()
    ob.matrix_world = Matrix.Translation(cam) @ rot.to_4x4()
    return ob


TONE_K = 1.38          # the engine's tone curve (0x10028aa0, mode 2): 255 (1 - exp(-1.38 x^2))^(1/4)
TONE_POWER = 0.25      # x = Exposure * light; fitted to its skies to half a level
LIGHT_K = 1.54         # the engine's light over this importer's (its fitted lights are in Blender units)
ENGINE_ATMOSPHERE = True   # the engine's own sky and haze (atmosphere.py); False: the fitted ones
FIT_LIGHT = 0.85       # the fitted lights (sun, sky light, clouds) over what they were fitted as (FLIP, with the engine's tone curve)
AMB_TINT = 0.5         # (LIGHT_ENGINE off) the sky light's colour: 1 as fitted under Standard_average.atm, 0 grey (FLIP)
LIGHT_ENGINE = True    # light the land, water and clouds with the engine's own terms (light_setup 0x1001b550,
                       # apply_light_terms 0x1001b710): the sky light BRSC (DIFC (1 + d) / 2 + UPSC (1 + n.z) / 2
                       # + SDSC (1 - d) / 2) and the sun STRE * sun_colour_at(height) * lambert, in the engine's
                       # units over LIGHT_K, in place of the lights fitted under Standard_average.atm
ANALYTIC_AMBIENT = True   # surfaces add the sky light themselves (no sampling noise in shade)
TONE = True            # False: Blender's Standard view on 1.4 times the light, as before


def tone_curve(x):
    """The engine's display value (0 to 1) for light x times Exposure, in its units."""
    return (1.0 - math.exp(-TONE_K * max(x, 0.0) ** 2)) ** TONE_POWER


def build_tone(scene, exposure):
    """The engine's tone curve as a compositor group: what Blender's Standard view then shows is
    the engine's tone curve applied to Exposure times the light (times LIGHT_K)."""
    name = 'Terragen tone'
    ng = bpy.data.node_groups.get(name)
    if ng:
        bpy.data.node_groups.remove(ng)
    ng = bpy.data.node_groups.new(name, 'CompositorNodeTree')
    ng.interface.new_socket('Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    T = _Tree(ng)
    rl = T.node('CompositorNodeRLayers', (-900, 0))
    sep = T.node('CompositorNodeSeparateColor', (-700, 0))
    T.link(rl.outputs['Image'], sep.inputs[0])
    comb = T.node('CompositorNodeCombineColor', (500, 0))
    k = exposure * LIGHT_K
    for i in range(3):
        x = T.math('MULTIPLY', T.math('MAXIMUM', sep.outputs[i], 0.0), k)
        t = T.math('POWER', T.math('SUBTRACT', 1.0, T.math('EXPONENT', T.math('MULTIPLY', T.math('MULTIPLY', x, x), -TONE_K))),
                   TONE_POWER)
        # back to linear for the Standard view's sRGB curve
        lin = T.math('POWER', T.math('DIVIDE', T.math('ADD', t, 0.055), 1.055), 2.4)
        lo = T.math('DIVIDE', t, 12.92)
        small = T.math('LESS_THAN', t, 0.04045)
        T.link(T.math('ADD', T.math('MULTIPLY', small, lo), T.math('MULTIPLY', T.math('SUBTRACT', 1.0, small), lin)),
               comb.inputs[i])
    T.link(sep.outputs[3], comb.inputs[3])
    out = T.node('NodeGroupOutput', (800, 0))
    T.link(comb.outputs[0], out.inputs[0])
    scene.compositing_node_group = ng
    scene.render.use_compositing = True


def pixel_box_driver(scene, w):
    """Cycles' pixel filter as a box from PIXEL_FILTER (one point) at the world's width w or more,
    up to one pixel across at half of it or less, following the render's size as it is changed."""
    cy = getattr(scene, 'cycles', None)
    if cy is None or not hasattr(cy, 'pixel_filter_type'):
        return
    cy.pixel_filter_type = 'BOX'
    cy.driver_remove('filter_width')
    d = cy.driver_add('filter_width').driver
    d.type = 'SCRIPTED'
    for nm, path in (('rx', 'render.resolution_x'), ('pc', 'render.resolution_percentage')):
        v = d.variables.new()
        v.name = nm
        v.type = 'SINGLE_PROP'
        v.targets[0].id_type = 'SCENE'
        v.targets[0].id = scene
        v.targets[0].data_path = path
    # a simple expression, so it runs without Python scripts allowed
    d.expression = '%r + %r * min(max(%r / max(rx * pc / 100, 1) - 1, 0), 1)' % (
        PIXEL_FILTER, 1.0 - PIXEL_FILTER, float(w))


def render_settings(scene, s):
    w, h = s['image']
    if w > 0 and h > 0:
        scene['terragen_world_width'] = int(w)      # the ground's detail can keep to it (panorama.py)
        scene.render.resolution_x, scene.render.resolution_y = w, h
        scene.render.resolution_percentage = 100
    if PIXEL_FILTER is not None:
        try:
            scene.cycles.filter_width = PIXEL_FILTER
        except AttributeError:
            pass
        if PIXEL_BOX and w > 0:
            pixel_box_driver(scene, w)
    if s['pixel_aspect'] > 0:
        scene.render.pixel_aspect_x = 1.0
        scene.render.pixel_aspect_y = 1.0
    try:
        scene.view_settings.view_transform = 'Standard'
        scene.view_settings.look = 'None'
    except TypeError:
        pass
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    cy = getattr(scene, 'cycles', None)
    if ANALYTIC_AMBIENT and cy is not None:
        # the engine's light paths: the sun and the sky's light (which the surfaces add
        # themselves), mirrored once by the water, and no light bounced off the ground; light
        # bounced in Cycles only adds speckle (sun glints carried onto the land)
        for k, v in (('diffuse_bounces', 0), ('glossy_bounces', 2), ('transmission_bounces', 0),
                     ('volume_bounces', 0), ('caustics_reflective', False), ('caustics_refractive', False)):
            if hasattr(cy, k):
                setattr(cy, k, v)
    if TONE and hasattr(scene, 'compositing_node_group'):
        build_tone(scene, max(s['exposure'], 1e-3))
    else:
        # no compositor groups (before Blender 5): sRGB on 1.4 times the light is close
        scene.view_settings.exposure = math.log2(max(s['exposure'], 1e-3) * 1.4)


# ----------------------------------------------------------------------------------- all
FOLIAGE_LARGE_RADIUS = 6000.0   # metres: on large terrains, plants stand this far round the camera


def _foliage_ground(name, terrain, s, collection):
    """The ground within FOLIAGE_LARGE_RADIUS of the camera as a real mesh (the large terrain's
    own is flat and lifted only as it renders), split into the same triangles as
    _triangle_height, in the terrain's own coordinates, and seen by no ray: for the foliage to
    stand on."""
    import numpy as np
    S = terrain.scale
    cx, cy = s['camera'][0] / S, s['camera'][1] / S
    r = FOLIAGE_LARGE_RADIUS / S
    j0, j1 = max(0, int(cx - r)), min(terrain.w - 1, int(cx + r) + 1)
    i0, i1 = max(0, int(cy - r)), min(terrain.h - 1, int(cy + r) + 1)
    hts = np.asarray(terrain.heights, dtype=np.float64).reshape(terrain.h, terrain.w)[i0:i1 + 1, j0:j1 + 1]
    nh, nw = hts.shape
    jj, ii = np.meshgrid(np.arange(j0, j1 + 1), np.arange(i0, i1 + 1))
    co = np.stack([jj * S, ii * S, hts], -1).reshape(-1, 3)
    a = (np.arange(nh - 1)[:, None] * nw + np.arange(nw - 1)[None, :]).ravel()
    # each cell's two triangles, split from (x+1, y) to (x, y+1)
    tris = np.concatenate([np.stack([a, a + 1, a + nw], 1), np.stack([a + 1, a + nw + 1, a + nw], 1)])
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(co))
    me.vertices.foreach_set('co', co.astype(np.float32).ravel())
    me.loops.add(tris.size)
    me.loops.foreach_set('vertex_index', tris.astype(np.int32).ravel())
    me.polygons.add(len(tris))
    me.polygons.foreach_set('loop_start', np.arange(0, tris.size, 3, dtype=np.int32))
    me.polygons.foreach_set('loop_total', np.full(len(tris), 3, np.int32))
    me.update(calc_edges=True)
    ob = bpy.data.objects.new(name, me)
    collection.objects.link(ob)
    for k in ('visible_camera', 'visible_diffuse', 'visible_glossy', 'visible_transmission', 'visible_volume_scatter', 'visible_shadow'):
        if hasattr(ob, k):
            setattr(ob, k, False)
    ob['terragen_scale'] = S
    ob['terragen_tsize'] = float(max(terrain.w, terrain.h) - 1)
    ob['terragen_step'] = 1
    return ob


FOLIAGE_LARGE_FADE = 0.3       # ... thinning out over this outer share of that radius, so no edge shows


def _fade_foliage(ob, s, scale, n):
    """thin the plants out toward FOLIAGE_LARGE_RADIUS, so that the forest has no edge"""
    import numpy as np
    me = ob.data
    co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    r = np.hypot(co[:, 0] - s['camera'][0], co[:, 1] - s['camera'][1]) / FOLIAGE_LARGE_RADIUS
    t = np.clip((1.0 - r) / FOLIAGE_LARGE_FADE, 0.0, 1.0)
    f = t * t * (3.0 - 2.0 * t)
    for i in range(n):
        a = me.attributes.get('tg foliage %d' % i)
        if a is None:
            continue
        d = np.empty(len(a.data), np.float32); a.data.foreach_get('value', d)
        a.data.foreach_set('value', d * f)
    me.update()


def import_scene(context, terrain, layers=None, world=None, atmosphere=None, name='Terragen',
                 step=1, smooth=True, material=True, water='AUTO', sun=True, sky='TERRAGEN',
                 camera=True, settings=True, edge=1.0, bump_strength=1.0, haze=True, clouds='AUTO',
                 large=False, horizon_water=False, tiles=0, effects=None, foliage=None, twilight=False):
    """Adds the scene to a new collection and returns it.  water: 'AUTO' (when the world has a
    water level, or the terrain dips below the default one), 'ON' or 'OFF'.  large: the terrain as
    a coarse flat mesh that Cycles dices to about a pixel and the material lifts to the heights
    (LARGE_*), for terrains too big for a mesh at every point; step is then worked out.
    horizon_water: the water reaches the horizon instead of ending with the terrain.  tiles: the
    terrain repeats this many times further out on every side (the generator's subdivide and
    displace terrains join seamlessly; others show a seam), as a large terrain.  effects: what is on
    the water, as water_effects.from_world gives it (None: what the world file has).  foliage:
    foliage layers (foliage.DEFAULTS or the panel's) to scatter over the terrain, or None.
    twilight: the twilight sky (atmosphere.Atmosphere._twilight_table): the air lit by the sun
    where its own ray reaches it, so the sky keeps the sunset's glow, the Earth's shadow and the
    pink band above it after the sun has set (Terragen's own sky has none of them)."""
    global _TILE
    if tiles > 0:
        large = True
        _TILE = (terrain.w - 1, terrain.h - 1)
    try:
        return _import_scene(context, terrain, layers, world, atmosphere, name, step, smooth, material, water, sun, sky,
                             camera, settings, edge, bump_strength, haze, clouds, large, horizon_water, tiles, effects,
                             foliage, twilight)
    finally:
        _TILE = None


def _import_scene(context, terrain, layers, world, atmosphere, name, step, smooth, material, water, sun, sky,
                  camera, settings, edge, bump_strength, haze, clouds, large, horizon_water, tiles, effects,
                  foliage=None, twilight=False):
    global CLOUD_SUNSET
    if effects is None:
        effects = water_effects.from_world(world)[0]
    s = formats.scene_settings(terrain, world, atmosphere)
    s['twilight'] = bool(twilight)
    old_sunset = CLOUD_SUNSET
    if twilight and CLOUD_SUNSET is None and s['sun_alt'] < 0.0:
        # the clouds catch the sun's reddened light until the Earth's shadow passes them, as on
        # a real place (realplace.py sets this itself, with the night's plan)
        import numpy as np
        from . import nightsky
        ground = float(np.median(np.asarray(terrain.heights, float)))
        CLOUD_SUNSET = nightsky.sunset_light(s['sun_alt'], s['clouds']['altitude'] * terrain.scale,
                                             nightsky.haze_extinction(s, ground))
    try:
        return _build_scene(context, terrain, layers, world, atmosphere, name, step, smooth, material, water, sun,
                            sky, camera, settings, edge, bump_strength, haze, clouds, large, horizon_water, tiles,
                            effects, foliage, s)
    finally:
        CLOUD_SUNSET = old_sunset


def _build_scene(context, terrain, layers, world, atmosphere, name, step, smooth, material, water, sun, sky,
                 camera, settings, edge, bump_strength, haze, clouds, large, horizon_water, tiles, effects,
                 foliage, s):
    hz = None
    if haze and sky == 'TERRAGEN':
        hz = engine_haze(s, terrain) if ENGINE_ATMOSPHERE else haze_settings(s, terrain.scale)
    coll = bpy.data.collections.new(name)
    context.scene.collection.children.link(coll)
    if large:
        step = max(1, (max(terrain.w, terrain.h) - 1) // LARGE_QUADS)
    if tiles > 0:
        ex, ey = (terrain.w - 1) * terrain.scale, (terrain.h - 1) * terrain.scale
        n = min(LARGE_QUADS * (2 * tiles + 1), 1024)
        me = _flat_grid(name + ' terrain', -tiles * ex, -tiles * ey, (tiles + 1) * ex, (tiles + 1) * ey, n, n)
    else:
        me = build_terrain_mesh(name + ' terrain', terrain, step=step, smooth=smooth, flat=large)
    ter = bpy.data.objects.new(name + ' terrain', me)
    coll.objects.link(ter)
    if large:
        mod = ter.modifiers.new('Dicing', 'SUBSURF')
        mod.subdivision_type = 'SIMPLE'
        mod.use_adaptive_subdivision = True
        mod.adaptive_pixel_size = LARGE_PIXEL
    ter['terragen_scale'] = terrain.scale
    ter['terragen_tsize'] = float(max(terrain.w, terrain.h) - 1)
    ter['terragen_step'] = step
    if foliage and tiles > 0:
        print('Terragen: foliage is not made for repeating terrains yet')
        foliage = None
    # with foliage the terrain takes the sun lamp's light, so that the plants shade it
    shader_sun = ANALYTIC_SUN and ANALYTIC_AMBIENT and sun and sky == 'TERRAGEN' and not (foliage and FOLIAGE_SHADOWS)
    if material:
        mat = build_surface_material(name + ' surface', layers or default_layers(), terrain, edge, bump_strength, hz,
                                     2.0 / (max(s['zoom'], 1e-3) * max(s['image'][0], 1)), s if sky == 'TERRAGEN' else None,
                                     sun_in_shader=shader_sun, large=large)
        me.materials.append(mat)
    made = {'terrain': ter}
    lo = min(float(v) for v in terrain.heights)
    if water == 'ON' or (water == 'AUTO' and (s['has_water'] or lo < s['water_level'])):
        made['water'] = build_water(name + ' water', terrain, s, coll, hz,
                                     2.0 / (max(s['zoom'], 1e-3) * max(s['image'][0], 1)), horizon=horizon_water,
                                     tiles=tiles, effects=effects)
    if clouds == 'ON' or (clouds == 'AUTO' and s['clouds_on'] and sky == 'TERRAGEN'):
        made['clouds'] = build_clouds(name + ' clouds', terrain, s, coll, hz,
                                      2.0 / (max(s['zoom'], 1e-3) * max(s['image'][0], 1)))
    sun_ob = None
    if sun:
        sun_ob = made['sun'] = build_sun(name + ' sun', s, coll, terrain)
        if material and shader_sun:
            # the terrain's shader has the sun already (sun_light): leave it out of the lamp's light
            rc = bpy.data.collections.new(name + ' sun lit')
            rc.objects.link(ter)
            sun_ob.light_linking.receiver_collection = rc
            rc.collection_objects[0].light_linking.link_state = 'EXCLUDE'
    if sky != 'NONE':
        context.scene.world = build_world(name + ' sky', s, sky, sun_ob, terrain=terrain)
    if camera:
        made['camera'] = build_camera(name + ' camera', terrain, s, coll)
        context.scene.camera = made['camera']
    if settings:
        render_settings(context.scene, s)
    if foliage:
        import json
        from . import foliage as fol
        used = layers or default_layers()
        ground = [dict(name=L.name, parent=L.parent, coverage=L.coverage, variation=L.variation,
                       origin=tuple(L.origin), alt=tuple(L.alt) if L.alt else None,
                       slope=tuple(L.slope) if L.slope else None) for L in used]
        ter['terragen_layers_json'] = json.dumps(ground)
        ground_ob = ter
        if large:
            # a large terrain takes its shape only as it renders: the plants stand on a mesh of
            # the ground round the camera instead, at every grid point, seen by no ray
            ground_ob = made['foliage_ground'] = _foliage_ground(name + ' foliage ground', terrain, s, coll)
            ground_ob['terragen_layers_json'] = ter['terragen_layers_json']
        made['foliage'] = fol.grow(context, coll, ground_ob, foliage, ground, s, hz, camera=made.get('camera'),
                                   sun=sun_ob, water=made.get('water'))
        if large:
            _fade_foliage(ground_ob, s, terrain.scale, len(foliage))
    return made
