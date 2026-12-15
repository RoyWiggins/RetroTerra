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

from . import formats

NOISE_SIZE = 64.0      # the coverage noise's largest features, grid units (gpu3d.js)
# A layer covers the ground where noise N ~ Normal(mean, sd) is below its threshold (coverage less
# its limits' terms).  Measured on the engine: the snow of GrassAndSnow2.srf over flat ground at
# altitudes from -60 to +10 grid units covers Normal(0.28, 0.17) of the threshold, of which about
# 0.08 is the slope term the fine terrain detail adds there (the preview's 0.486, 0.24 was fitted
# with its own engine-made density maps, which this does without).
NOISE_MEAN, NOISE_SD = 0.2, 0.17
# Standard deviation of Blender's normalised fBm noise output, measured on renders of the noise
# over a plane (Blender 5.3); used to turn it into N ~ Normal(NOISE_MEAN, NOISE_SD).
FBM_SD = 0.06           # 3D noise on a plane, roughness 0.7071, detail 6 to 11
BUMP_SD = 0.072         # 3D, roughness 0.5, detail 8
TILT_SD = (0.075, 0.081)  # colour output, red and green, detail 4
MICRO_NOISE_SD = (0.094, 0.102)  # colour output, detail 1
# The engine adds fractal detail to the terrain as it renders, so slopes vary on the scale of a
# grid cell or two (gpu3d.js MICRO): about 0.36 per axis, which leaves gaps in snow and grass.
MICRO_SLOPE = 0.36
# Height of the bump noise, in grid units per unit of the layers' bump amount (set by eye).
BUMP_HEIGHT = 0.05
# The engine tests a layer's slope limits against the slope with its parent's bumps in, down to
# the layer's smallest features (gpu3d.js): about 0.42 per axis per octave of bump amount.
BUMP_K = 0.42


# -------------------------------------------------------------------------------- helpers
def _sock(sockets, *names):
    for n in names:
        if n in sockets:
            return sockets[n]
    raise KeyError(names)



# fitted to the engine's renders (Standard_average.atm, sun at 30 degrees); see README
SUN_TAU = (0.039, 0.06, 0.12)       # sun extinction per extra airmass, r g b
SKY_DECAY = (8.5, 10.0, 16.0)       # degrees over which the horizon colour fades to the zenith's
SKY_GLOW = 3.8                      # glow round the sun, times the sun colour
SKY_GLOW_WIDTH = 3.0                # degrees: glow = exp(-sqrt(angle / width)) * ...
SKY_GLOW_FALLOFF = 40.0             # ... * exp(-elevation / falloff)
HAZE_DISTANCE = 53.0               # grid units of haze at density 1 (by eye)
SKY_AMBIENT = 1.3                   # extra light the sky gives surfaces over what the camera sees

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
def build_terrain_mesh(name, terrain, step=1, smooth=True):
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
    co[..., 2] = z[np.ix_(ys, xs)]
    # quads, counter-clockwise seen from above
    idx = np.arange(nx * ny).reshape(ny, nx)
    a = idx[:-1, :-1].ravel(); b = idx[:-1, 1:].ravel(); c = idx[1:, 1:].ravel(); d = idx[1:, :-1].ravel()
    loops = np.stack([a, b, c, d], axis=1).ravel().astype(np.int32)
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


def build_surface_material(name, layers, terrain, edge=0.02, bump_strength=1.0, haze=None):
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
    T.link(_hazed(T, bsdf.outputs[0], haze), out.inputs['Surface'])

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

    geo = T.node('ShaderNodeNewGeometry', (-1800, -200))
    vt = T.node('ShaderNodeVectorTransform', (-1600, -200), vector_type='NORMAL',
                convert_from='WORLD', convert_to='OBJECT')
    T.link(geo.outputs['Normal'], vt.inputs[0])
    nsep = T.node('ShaderNodeSeparateXYZ', (-1400, -200))
    T.link(vt.outputs[0], nsep.inputs[0])
    nz = T.math('MAXIMUM', nsep.outputs[2], 0.01)
    slope = T.math('DIVIDE', T.math('SQRT', T.math('MAXIMUM', T.math('SUBTRACT', 1.0, T.math('MULTIPLY', nz, nz)), 0.0)), nz)
    # the ground's gradient (object space), and a random tilt standing in for the engine's bumps
    gxs = T.math('DIVIDE', T.math('MULTIPLY', nsep.outputs[0], -1.0), nz)
    gys = T.math('DIVIDE', T.math('MULTIPLY', nsep.outputs[1], -1.0), nz)
    tilt = T.node('ShaderNodeTexNoise', (-1400, -500))
    tilt.label = 'Bump tilt'
    if hasattr(tilt, 'normalize'):
        tilt.normalize = True
    T.link(grid3.outputs[0], tilt.inputs['Vector'])
    _sock(tilt.inputs, 'Scale').default_value = 1.0
    _sock(tilt.inputs, 'Detail').default_value = 4.0
    _sock(tilt.inputs, 'Roughness').default_value = 0.5
    tsep = T.node('ShaderNodeSeparateColor', (-1200, -500))
    T.link(_sock(tilt.outputs, 'Color'), tsep.inputs[0])
    tx = T.math('DIVIDE', T.math('SUBTRACT', tsep.outputs[0], 0.5), TILT_SD[0])
    ty = T.math('DIVIDE', T.math('SUBTRACT', tsep.outputs[1], 0.5), TILT_SD[1])

    micro = T.node('ShaderNodeTexNoise', (-1400, -700))
    micro.label = 'Fine terrain detail'
    if hasattr(micro, 'normalize'):
        micro.normalize = True
    T.link(grid3.outputs[0], micro.inputs['Vector'])
    _sock(micro.inputs, 'Scale').default_value = 0.7
    _sock(micro.inputs, 'Detail').default_value = 1.0
    _sock(micro.inputs, 'Roughness').default_value = 0.5
    msep = T.node('ShaderNodeSeparateColor', (-1200, -700))
    T.link(_sock(micro.outputs, 'Color'), msep.inputs[0])
    gxs = T.math('ADD', gxs, T.math('MULTIPLY', T.math('SUBTRACT', msep.outputs[0], 0.5), MICRO_SLOPE / MICRO_NOISE_SD[0]))
    gys = T.math('ADD', gys, T.math('MULTIPLY', T.math('SUBTRACT', msep.outputs[1], 0.5), MICRO_SLOPE / MICRO_NOISE_SD[1]))
    slope = T.math('SQRT', T.math('ADD', T.math('MULTIPLY', gxs, gxs), T.math('MULTIPLY', gys, gys)))

    def bumped_slope(sigma):
        ax = T.math('ADD', gxs, T.math('MULTIPLY', tx, sigma))
        ay = T.math('ADD', gys, T.math('MULTIPLY', ty, sigma))
        return T.math('SQRT', T.math('ADD', T.math('MULTIPLY', ax, ax), T.math('MULTIPLY', ay, ay)))

    rattr = T.node('ShaderNodeAttribute', (-1800, -400), attribute_name='tg_roughness')
    rough = _sock(rattr.outputs, 'Fac', 'Factor')

    def limits(lim, h):
        """sum of exp(-t) over a layer's enabled limits, or None when it has none."""
        if not lim:
            return None
        min_on, max_on, lo, hi, flo, fhi = lim
        terms = []
        if min_on:
            t = T.math('DIVIDE', T.math('SUBTRACT', h, lo), max(flo, 1e-4))
            terms.append(T.math('EXPONENT', T.math('MULTIPLY', T.math('MINIMUM', T.math('MAXIMUM', t, -5.0), 60.0), -1.0)))
        if max_on:
            t = T.math('DIVIDE', T.math('SUBTRACT', hi, h), max(fhi, 1e-4))
            terms.append(T.math('EXPONENT', T.math('MULTIPLY', T.math('MINIMUM', T.math('MAXIMUM', t, -5.0), 60.0), -1.0)))
        if not terms:
            return None
        return terms[0] if len(terms) == 1 else T.math('ADD', terms[0], terms[1])

    def amp_of(L):
        # ((roughness - 0.25) * MTER + 0.25) * BMAM
        return T.math('MULTIPLY', T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', rough, 0.25), L.mter), 0.25), L.bump)

    base = layers[0]
    colour = base.colour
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
        n = T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', fac, 0.5), NOISE_SD / FBM_SD), NOISE_MEAN)
        th = T.val(L.coverage)
        sl = slope
        if L.slope and (L.slope[0] or L.slope[1]) and 0 <= L.parent < len(layers):
            octaves = max(1, min(11, int(math.floor(math.log2(1.1 / smallest) + 0.01)) + 1))
            sl = bumped_slope(T.math('MULTIPLY', amp_of(layers[L.parent]), BUMP_K * math.sqrt(octaves + 0.4)))
        for lim, h in ((L.alt, alt), (L.slope, sl)):
            d = limits(lim, h)
            if d is not None:
                th = T.math('SUBTRACT', th, d)
        x = T.math('DIVIDE', T.math('SUBTRACT', th, n), max(edge, 1e-4))
        cov = T.math('DIVIDE', 1.0, T.math('ADD', 1.0, T.math('EXPONENT', T.math('MULTIPLY', T.math('MINIMUM', T.math('MAXIMUM', x, -60.0), 60.0), -1.0))))
        pm = masks[L.parent] if 0 <= L.parent < len(masks) else None
        if pm is not None:
            cov = T.math('MULTIPLY', cov, pm)
        masks[i] = cov
        colour = T.mix_rgb(cov, colour, tuple(L.colour))
        amp = T.mix_f(cov, amp, amp_of(L))
    if isinstance(colour, tuple):
        _sock(bsdf.inputs, 'Base Color').default_value = (*colour, 1.0)
    else:
        T.link(colour, _sock(bsdf.inputs, 'Base Color'))

    # bumps: fractal noise from about 4 grid units down, as deep as the engine's octaves go
    bn = T.node('ShaderNodeTexNoise', (600, -400))
    bn.label = 'Bumps'
    if hasattr(bn, 'noise_type'):
        bn.noise_type = 'FBM'
    if hasattr(bn, 'normalize'):
        bn.normalize = True
    bn.noise_dimensions = '3D'
    T.link(grid3.outputs[0], bn.inputs['Vector'])
    _sock(bn.inputs, 'Scale').default_value = 0.25
    _sock(bn.inputs, 'Detail').default_value = 8.0
    _sock(bn.inputs, 'Roughness').default_value = 0.5
    _sock(bn.inputs, 'Lacunarity').default_value = 2.0
    hgt = T.math('MULTIPLY', T.math('SUBTRACT', _sock(bn.outputs, 'Fac', 'Factor'), 0.5), amp)
    bump = T.node('ShaderNodeBump', (1200, -300))
    _sock(bump.inputs, 'Strength').default_value = 1.0
    _sock(bump.inputs, 'Distance').default_value = BUMP_HEIGHT * scale * bump_strength / BUMP_SD
    T.link(hgt, _sock(bump.inputs, 'Height'))
    T.link(bump.outputs[0], _sock(bsdf.inputs, 'Normal'))
    m['terragen_layers'] = [L.name for L in layers]
    return m


# ---------------------------------------------------------------------------------- water
def haze_settings(s, scale):
    """(colour, distance in metres) for the aerial haze the engine adds to distant land and
    water: the horizon colour, reached as 1 - exp(-distance / d).  d is set by eye against the
    engine's renders (about 8 km for Standard_average.atm at 30 m a grid unit)."""
    _, hor = sky_colours(s)
    d = HAZE_DISTANCE / max(s['haze_density'], 1e-3) * scale
    return hor, d


def _hazed(T, shader, haze):
    """Mixes a surface shader towards the haze colour with distance from the camera."""
    if not haze:
        return shader
    colour, dist = haze
    cam = T.node('ShaderNodeCameraData')
    far = T.math('SUBTRACT', 1.0, T.math('EXPONENT', T.math('DIVIDE', _sock(cam.outputs, 'View Distance'), -dist)))
    em = T.node('ShaderNodeEmission')
    em.inputs['Color'].default_value = (*colour, 1.0)
    mix = T.node('ShaderNodeMixShader')
    T.link(far, mix.inputs[0])
    T.link(shader, mix.inputs[1])
    T.link(em.outputs[0], mix.inputs[2])
    return mix.outputs[0]


def build_water(name, terrain, s, collection, haze=None):
    ext_x, ext_y = (terrain.w - 1) * terrain.scale, (terrain.h - 1) * terrain.scale
    me = bpy.data.meshes.new(name)
    z = s['water_level']
    me.from_pydata([(0, 0, z), (ext_x, 0, z), (ext_x, ext_y, z), (0, ext_y, z)], [], [(0, 1, 2, 3)])
    me.update()
    ob = bpy.data.objects.new(name, me)
    collection.objects.link(ob)
    m = _new_material(name)
    T = _Tree(m.node_tree)
    out = T.node('ShaderNodeOutputMaterial', (800, 0))
    bsdf = T.node('ShaderNodeBsdfPrincipled', (500, 0))
    _sock(bsdf.inputs, 'Base Color').default_value = (*s['water_colour'], 1.0)
    _sock(bsdf.inputs, 'Roughness').default_value = 0.02
    _sock(bsdf.inputs, 'IOR').default_value = 1.333
    T.link(_hazed(T, bsdf.outputs[0], haze), out.inputs['Surface'])
    tc = T.node('ShaderNodeTexCoord', (-600, 0))
    wn = T.node('ShaderNodeTexNoise', (-300, 0))
    wn.label = 'Waves'
    if hasattr(wn, 'normalize'):
        wn.normalize = True
    T.link(tc.outputs['Object'], wn.inputs['Vector'])
    ws = max(s['wave_size'], 1e-3)
    _sock(wn.inputs, 'Scale').default_value = 1.0 / ws
    _sock(wn.inputs, 'Detail').default_value = 6.0
    _sock(wn.inputs, 'Roughness').default_value = 0.5
    bump = T.node('ShaderNodeBump', (200, -200))
    _sock(bump.inputs, 'Distance').default_value = s['wave_amp'] * ws
    T.link(_sock(wn.outputs, 'Fac', 'Factor'), _sock(bump.inputs, 'Height'))
    T.link(bump.outputs[0], _sock(bsdf.inputs, 'Normal'))
    me.materials.append(m)
    return ob


# ------------------------------------------------------------------------------- sun, sky
def sun_transmittance(alt):
    """The engine's sun on flat ground dims and yellows as it sinks: per-channel transmittance
    fitted to the engine's renders under Standard_average.atm (airmass 1 at the zenith)."""
    m = 1.0 / math.sin(math.radians(max(alt, 2.0)))
    return tuple(math.exp(-tau * (m - 1.0)) for tau in SUN_TAU)


def build_sun(name, s, collection):
    light = bpy.data.lights.new(name, 'SUN')
    tr = sun_transmittance(s['sun_alt'])
    light.color = tuple(min(1.0, c * t) for c, t in zip(s['sun_colour'], tr))
    # measured: the engine's standard sun (strength 1.5) lights flat white ground to
    # 0.9 * LIGC * sin(altitude) in its light units; a Blender sun of strength E gives E/pi
    light.energy = math.pi * 0.9 * s['sun_strength'] / 1.5
    light.angle = math.radians(max(s['sun_diameter'], 0.01))
    ob = bpy.data.objects.new(name, light)
    collection.objects.link(ob)
    d = Vector(formats.sun_direction(s['sun_heading'], s['sun_alt']))
    ob.rotation_mode = 'QUATERNION'
    ob.rotation_quaternion = (-d).to_track_quat('-Z', 'Y')
    ob.location = (0, 0, 0)
    return ob


def build_world(name, s, style='TERRAGEN', sun_obj=None, strength=1.0):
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
            # the sky texture's rotation is measured from +x, counter-clockwise
            sky.sun_rotation = math.radians(90.0 - s['sun_heading'])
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
    T.link(comb.outputs[0], bg.inputs['Color'])
    # the engine's ambient light on open ground is about 1.3 times what its visible sky gives
    lp = T.node('ShaderNodeLightPath', (200, 300))
    amb = T.math('ADD', T.math('MULTIPLY', T.math('SUBTRACT', 1.0, lp.outputs['Is Camera Ray']), SKY_AMBIENT - 1.0), 1.0)
    T.link(T.math('MULTIPLY', amb, strength), bg.inputs['Strength'])
    return world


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


def render_settings(scene, s):
    w, h = s['image']
    if w > 0 and h > 0:
        scene.render.resolution_x, scene.render.resolution_y = w, h
        scene.render.resolution_percentage = 100
    if s['pixel_aspect'] > 0:
        scene.render.pixel_aspect_x = 1.0
        scene.render.pixel_aspect_y = 1.0
    # Terragen multiplies the light by its Exposure before its tone curve (close to sRGB's)
    try:
        scene.view_settings.view_transform = 'Standard'
    except TypeError:
        pass
    # and its tone curve is close to sRGB applied to 1.4 times the light
    scene.view_settings.exposure = math.log2(max(s['exposure'], 1e-3) * 1.4)


# ----------------------------------------------------------------------------------- all
def import_scene(context, terrain, layers=None, world=None, atmosphere=None, name='Terragen',
                 step=1, smooth=True, material=True, water='AUTO', sun=True, sky='TERRAGEN',
                 camera=True, settings=True, edge=0.02, bump_strength=1.0, haze=True):
    """Adds the scene to a new collection and returns it.  water: 'AUTO' (when the world has a
    water level, or the terrain dips below the default one), 'ON' or 'OFF'."""
    s = formats.scene_settings(terrain, world, atmosphere)
    hz = haze_settings(s, terrain.scale) if (haze and sky == 'TERRAGEN') else None
    coll = bpy.data.collections.new(name)
    context.scene.collection.children.link(coll)
    me = build_terrain_mesh(name + ' terrain', terrain, step=step, smooth=smooth)
    ter = bpy.data.objects.new(name + ' terrain', me)
    coll.objects.link(ter)
    ter['terragen_scale'] = terrain.scale
    if material:
        mat = build_surface_material(name + ' surface', layers or default_layers(), terrain, edge, bump_strength, hz)
        me.materials.append(mat)
    made = {'terrain': ter}
    lo = min(float(v) for v in terrain.heights)
    if water == 'ON' or (water == 'AUTO' and (s['has_water'] or lo < s['water_level'])):
        made['water'] = build_water(name + ' water', terrain, s, coll, hz)
    sun_ob = None
    if sun:
        sun_ob = made['sun'] = build_sun(name + ' sun', s, coll)
    if sky != 'NONE':
        context.scene.world = build_world(name + ' sky', s, sky, sun_ob)
    if camera:
        made['camera'] = build_camera(name + ' camera', terrain, s, coll)
        context.scene.camera = made['camera']
    if settings:
        render_settings(context.scene, s)
    return made
