"""Effects on the water: surf along the shore, whitecaps, ice shelves, lava and ripples, like those of
WaterWorks, Jo Meder's plugin for Terragen.  World files that used it name its effects and keep
their settings; the importer reads those, and the 3D view's sidebar (Terragen tab) has the same
settings for your own water.

Nothing here comes from the plugin.  The shaders are this add-on's own, with Blender's noise, made
to behave as the plugin's effects were measured to: how much foam there is at each depth and
setting, how large and how rough its patches are, how far it tilts the water.  So the amount and
look of the foam match, but each patch is somewhere else.  NOTES.md has the comparison.
"""
import math

import bpy
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty,
                       PointerProperty)

WHITE = (1.0, 1.0, 1.0)
_PCT = dict(min=0.0, max=100.0, subtype='PERCENTAGE')
_DEPTH = dict(min=0.001, soft_max=20.0, max=1000.0)

# (id, the plugin's name for it, label, settings); a setting is (key, tag in the world file, label,
# default, limits, description).  Depths are in grid points, as the plugin has them.
EFFECTS = [
    ('surf', 'WW - Sorta Surf', 'Surf', [
        ('depth', 'BRDE', 'Breaking depth', 1.5, _DEPTH, 'Foam covers water shallower than this (grid points)'),
        ('density', 'SUDE', 'Surf density', 100.0, _PCT, 'How much of the shallow water the foam covers'),
        ('froth', 'FROT', 'Frothiness', 70.0, _PCT, 'How much of the foam is rough'),
        ('reflect', 'REFL', 'Reflectiveness', 100.0, _PCT, 'How much the rough foam reflects'),
        ('pattern', 'PAT ', 'Pattern', 2, dict(min=1, max=2), '1: soft patches; 2: a web of thin lines'),
        ('colour', 'SCOL', 'Colour', WHITE, {}, "The foam's colour")]),
    ('surf_multi', 'WW - Sorta Surf Multi', 'Surf in waves', [
        ('depth', 'BRDE', 'Breaking depth', 1.5, _DEPTH, 'Foam covers water shallower than this (grid points)'),
        ('waves', 'NUMW', 'Number of waves', 3, dict(min=1, max=50), 'Lines of surf between the shore and the breaking depth'),
        ('width', 'WWID', 'Wave width', 1.0, dict(min=0.01, soft_max=10.0, max=100.0), 'How far each line of surf spreads'),
        ('density', 'SUDE', 'Surf density', 100.0, _PCT, 'How much of each line the foam covers'),
        ('froth', 'FROT', 'Frothiness', 70.0, _PCT, 'How much of the foam is rough'),
        ('reflect', 'REFL', 'Reflectiveness', 100.0, _PCT, 'How much the rough foam reflects'),
        ('smooth_shore', 'FWAV', 'Smooth shore break', False, {}, 'Fade the line at the shore in, like the others'),
        ('colour', 'SCOL', 'Colour', WHITE, {}, "The foam's colour")]),
    ('whitecaps', 'WW - Whitecaps', 'Whitecaps', [
        ('density', 'SUDE', 'Density', 10.0, _PCT, 'How much of the water has whitecaps'),
        ('colour', 'SCOL', 'Colour', WHITE, {}, "The caps' colour")]),
    ('ice', 'WW - Ice Shelf', 'Ice shelf', [
        ('depth', 'BRDE', 'Depth limit', 1.5, _DEPTH, 'Ice covers water shallower than this (grid points)'),
        ('patches', 'SUDE', 'Patchiness', 0.0, _PCT, 'How much of the ice is patchy'),
        ('colour', 'ICOL', 'Ice colour', WHITE, {}, "The ice's colour"),
        ('reflect', 'REFL', 'Ice reflectiveness', 50.0, _PCT, 'How much the ice reflects'),
        ('patch_colour', 'PCOL', 'Patch colour', (0.25, 0.25, 0.25), {}, "The patches' colour"),
        ('patch_reflect', 'PRFL', 'Patch reflectiveness', 100.0, _PCT, 'How much the patches reflect')]),
    ('lava', 'WW - Lava', 'Lava', [
        ('black', 'BLBI', 'Black', 45.0, _PCT, 'How much is black crust'),
        ('red', 'REBI', 'Red', 50.0, _PCT, 'How far the red spreads before it glows yellow'),
        ('yellow', 'YLBI', 'Yellow', 70.0, _PCT, 'How yellow the hottest lava is'),
        ('rough', 'RUGH', 'Roughness', 100.0, _PCT, 'How high the lava is heaped'),
        ('lumps', 'LUMP', 'Lumpiness', 50.0, _PCT, 'How much fine detail it has'),
        ('reflect', 'REFL', 'Reflectiveness', 0.0, _PCT, 'How much it reflects')]),
    ('ripples', 'WW - Height Ripples', 'Ripples', [
        ('scale', 'SCAL', 'Height', 1.0, dict(min=0.0, soft_max=10.0, max=100.0),
         "Ripples that follow the ground's height under the water (grid points)")]),
]
BY_NAME = {plugin: (eid, settings) for eid, plugin, _, settings in EFFECTS}


def defaults(eid):
    return {k: d for e, _, _, st in EFFECTS if e == eid for k, _, _, d, _, _ in st}


def from_world(world):
    """The effects a world file (formats.read_chunks) uses: ([(id, {setting: value})] in its order,
    [the names of plugins this add-on doesn't have])."""
    found, unknown = [], []
    wat = (world or {}).get('WATR')
    for e in (wat.get('PEFL') if isinstance(wat, dict) else None) or []:
        if e['name'] not in BY_NAME:
            unknown.append(e['name'])
            continue
        eid, settings = BY_NAME[e['name']]
        v = defaults(eid)
        for key, tag, _, d, lim, _ in settings:
            x = e['settings'].get(tag)
            if isinstance(d, tuple):
                if isinstance(x, tuple):
                    v[key] = x
            elif isinstance(d, bool):
                if x is not None:
                    v[key] = bool(x)
            elif isinstance(x, (int, float)) and math.isfinite(x):
                v[key] = type(d)(min(max(x, lim.get('min', x)), lim.get('max', x)))
        found.append((eid, v))
    return found, unknown


# ------------------------------------------------------------------------------- the shaders
# Fitted to the plugin's own output on flat and sloping sea beds (NOTES.md): the noise's scale and
# roughness to its patches' sizes, the rest to how much foam it makes at each depth and setting.
FOAM = dict(scale=0.8, rough=0.57, k=0.4025)           # soft patches: 0.5 + k * noise
WEB = dict(scale=1.0, rough=0.7, octaves=7, a=0.972, k=0.4335)     # thin lines: a - k * the sum of |noise|
TILT = 0.19                # height of the rough foam's bumps, over the soft patches' (grid points)
ICE_DENSITY = 0.25         # how thick the ice is
LAVA_DENSITY = 100.0


def _noise(T, x, y, scale, rough, detail, shift=0.0):
    """Blender's noise (Perlin octaves 2 apart, each rough times the last), about -1 to 1, at x, y"""
    v = T.node('ShaderNodeCombineXYZ')
    T.link(T.math('ADD', x, shift), v.inputs[0])
    T.link(T.math('ADD', y, shift), v.inputs[1])
    n = T.node('ShaderNodeTexNoise', noise_dimensions='2D')
    if hasattr(n, 'normalize'):
        n.normalize = False
    for k, val in (('Scale', scale), ('Detail', detail), ('Roughness', rough)):
        n.inputs[k].default_value = val
    T.link(v.outputs[0], n.inputs['Vector'])
    return n.outputs[0]


def _patches(T, x, y, shift=0.0):
    return T.math('MULTIPLY_ADD', _noise(T, x, y, FOAM['scale'], FOAM['rough'], 6.0, shift), FOAM['k'], 0.5)


def _web(T, x, y):
    total = None
    for k in range(WEB['octaves']):
        n = T.math('ABSOLUTE', _noise(T, x, y, WEB['scale'] * 2.0 ** k, 0.0, 0.0, 17.3 * k))
        n = T.math('MULTIPLY', n, WEB['rough'] ** k)
        total = n if total is None else T.math('ADD', total, n)
    return T.math('SUBTRACT', WEB['a'], T.math('MULTIPLY', total, WEB['k']))


def _cover(T, n, percent, stretch=True):
    """Noise n (0 to 1) with only its top percent left, stretched back to 0 to 1 (or not); may be below 0"""
    c = max(percent, 0.1) / 100.0
    n = T.math('SUBTRACT', n, 1.0 - c)
    return T.math('DIVIDE', n, c) if stretch else n


def _fade_soft(T, d):
    return T.math('DIVIDE', T.math('SUBTRACT', T.math('POWER', 100.0, d), 1.0), 79.0)


def _fade_web(T, d):
    return T.math('POWER', T.math('MAXIMUM', d, 0.0), 1.32)


class _Layer:
    """What lies on the water where the effects have been: how dense, its colour, what is left of
    the water's own reflection, and the heights the effects add at a facet's three points."""

    def __init__(self, T):
        self.T = T
        self.density = self.colour = self.reflect = None
        self.heights = [None, None, None]
        self.calm = False         # whether the water's own waves are gone

    def put(self, density, colour, where=None):
        T = self.T
        where = T.math('GREATER_THAN', density, 0.0) if where is None else where
        self.colour = T.mix_rgb(where, self.colour if self.colour is not None else (0.0, 0.0, 0.0), colour)
        self.density = density if self.density is None else T.math('MAXIMUM', self.density, density)

    def dim(self, factor):
        self.reflect = factor if self.reflect is None else self.T.math('MULTIPLY', self.reflect, factor)

    def lift(self, heights):
        self.heights = [h if o is None else self.T.math('ADD', o, h) for o, h in zip(self.heights, heights)]


def _froth(L, pts, density, v, shallow):
    """Foam over a threshold is rough: its facets lean about and reflect less"""
    T = L.T
    if v['froth'] <= 0.0:
        return
    rough = T.math('GREATER_THAN', density, 1.0 - v['froth'] / 100.0)
    if v['reflect'] < 100.0:
        L.dim(T.math('SUBTRACT', 1.0, T.math('MULTIPLY', rough, 1.0 - v['reflect'] / 100.0)))
    if shallow is not None:
        k = T.math('MULTIPLY', T.math('MULTIPLY', rough, TILT), shallow)
        L.lift([T.math('MULTIPLY', T.math('SUBTRACT', _patches(T, x, y, 41.0), 0.5), k) for x, y in pts])


def _surf(L, pts, depth, v):
    T = L.T
    d = T.math('DIVIDE', depth, v['depth'])
    x, y = pts[0]
    soft = v['pattern'] == 1
    n = _cover(T, _patches(T, x, y) if soft else _web(T, x, y), v['density'])
    n = T.math('SUBTRACT', n, (_fade_soft if soft else _fade_web)(T, d))
    n = T.math('MULTIPLY', T.math('MAXIMUM', n, 0.0), T.math('LESS_THAN', d, 1.0))
    L.put(n, v['colour'])
    shallow = T.math('SUBTRACT', 1.0, T.math('MULTIPLY', T.math('MULTIPLY', d, d), 0.8), clamp=True)
    _froth(L, pts, n, v, shallow)


def _surf_multi(L, pts, depth, v):
    T = L.T
    d = T.math('DIVIDE', depth, v['depth'])
    band = T.math('MULTIPLY', d, float(v['waves']))
    t = T.math('DIVIDE', T.math('FRACT', band), v['width'])     # from the shore side of a wave, outwards
    x, y = pts[0]
    n = T.math('SUBTRACT', _cover(T, _web(T, x, y), v['density'], stretch=False), _fade_web(T, t))
    edge = T.math('POWER', T.math('MAXIMUM', T.math('SUBTRACT', 1.0, T.math('MULTIPLY', t, 20.0)), 0.0), 1.6)
    if not v['smooth_shore']:
        edge = T.math('MULTIPLY', edge, T.math('GREATER_THAN', band, 1.0))
    n = T.math('SUBTRACT', n, edge)
    n = T.math('MULTIPLY', T.math('MAXIMUM', n, 0.0), T.math('LESS_THAN', d, 1.0))
    L.put(n, v['colour'])
    _froth(L, pts, n, v, None)


def _whitecaps(L, pts, depth, v):
    T = L.T
    if v['density'] <= 0.0:
        return
    L.put(T.math('MAXIMUM', _cover(T, _patches(T, *pts[0]), v['density']), 0.0), v['colour'])


def _ice(L, pts, depth, v):
    T = L.T
    on = T.math('LESS_THAN', depth, v['depth'])
    col, refl = v['colour'], T.val(v['reflect'] / 100.0)
    if v['patches'] > 0.0:
        p = _cover(T, _patches(T, *pts[0]), v['patches'])
        col = T.mix_rgb(T.math('MAXIMUM', p, 0.0, clamp=True), v['colour'], v['patch_colour'])
        refl = T.mix_f(T.math('GREATER_THAN', p, 0.0), v['reflect'] / 100.0, v['patch_reflect'] / 100.0)
    L.put(T.math('MULTIPLY', on, ICE_DENSITY), col, on)
    L.dim(T.mix_f(on, 1.0, refl))


def _lava(L, pts, depth, v):
    T = L.T
    lumps = v['lumps'] / 100.0
    n = T.math('MULTIPLY_ADD', _noise(T, *pts[0], 0.75, 0.45 * lumps, 4.0, 5.0), 0.32 + 0.08 * math.sqrt(lumps), 0.498)
    b = min(v['black'] / 100.0, 0.999)
    r = min(b + (1.0 - b) * v['red'] / 100.0, 0.9999)
    red = T.math('DIVIDE', T.math('SUBTRACT', n, b), max(r - b, 1e-4), clamp=True)
    yellow = T.math('MULTIPLY', T.math('DIVIDE', T.math('SUBTRACT', n, r), 1.0 - r, clamp=True), v['yellow'] / 100.0)
    col = T.node('ShaderNodeCombineColor')
    T.link(red, col.inputs[0])
    T.link(yellow, col.inputs[1])
    one = T.val(LAVA_DENSITY)
    L.put(one, col.outputs[0], T.val(1.0))
    L.dim(T.val(v['reflect'] / 100.0))
    if v['rough'] > 0.0:
        L.lift([T.math('MULTIPLY', _noise(T, x, y, 1.9, 0.55 * lumps, 5.0, 23.0), 0.78 * v['rough'] / 100.0) for x, y in pts])


def _ripples(L, pts, depth, v, height):
    # crests along the ground's contour lines, 2 pi grid points of height apart, with finer ones a
    # grid point apart on them; the ground is blurred over the water's depth, so deep water is
    # smoother
    T = L.T
    if v['scale'] <= 0.0:
        return
    out = []
    for x, y in pts:
        total = None
        for op in ('ADD', 'SUBTRACT'):
            for h in (height(T.math(op, x, depth), y), height(x, T.math(op, y, depth))):
                total = h if total is None else T.math('ADD', total, h)
        g = T.math('MULTIPLY', total, 0.25)
        fine = T.math('MULTIPLY', T.math('COSINE', T.math('SUBTRACT', T.math('MULTIPLY', g, 2.0 * math.pi), 0.57)), 0.083)
        out.append(T.math('MULTIPLY', T.math('ADD', T.math('SINE', g), fine), v['scale']))
    # they take the place of the waves, and of what the effects before them raised
    L.heights, L.calm = [None, None, None], True
    L.lift(out)


def shader(T, name, effects, pts, depth, height):
    """Adds the effects' nodes in a group of their own.  pts: a facet's three points (x, y sockets in
    grid points); depth: the water's there (socket, grid points); height(T, x, y): the ground's
    height at a point, in grid points.  Returns a dict of sockets: density, colour, reflect (None
    when nothing changes it) and heights (None, or the three points' heights to add), and calm: the
    heights take the place of the water's waves."""
    names = ['x0', 'y0', 'x1', 'y1', 'x2', 'y2']
    G = T.group(name, [(n, 'FLOAT', sk) for n, sk in zip(names, (c for p in pts for c in p))] + [('depth', 'FLOAT', depth)])
    gp = [(G.inp['x%d' % i], G.inp['y%d' % i]) for i in range(3)]
    L = _Layer(G)
    for eid, v in effects:
        if eid == 'ripples':
            _ripples(L, gp, G.inp['depth'], v, lambda x, y: height(G, x, y))
        else:
            {'surf': _surf, 'surf_multi': _surf_multi, 'whitecaps': _whitecaps, 'ice': _ice, 'lava': _lava}[eid](
                L, gp, G.inp['depth'], v)
    outs = []
    if L.density is not None:
        cv = G.node('ShaderNodeVectorMath', operation='ADD')      # as a vector, for the group's output
        G.link(L.colour, cv.inputs[0])
        outs += [('density', L.density), ('colour', cv.outputs[0])]
    if L.reflect is not None:
        outs.append(('reflect', L.reflect))
    if L.heights[0] is not None:
        outs += [('height %d' % i, h) for i, h in enumerate(L.heights)]
    if not outs:
        return {'density': None, 'colour': None, 'reflect': None, 'heights': None, 'calm': False}
    o = G.finish(outs)
    return {'density': o.get('density'), 'colour': o.get('colour'), 'reflect': o.get('reflect'),
            'heights': [o['height %d' % i] for i in range(3)] if 'height 0' in o else None, 'calm': L.calm}


# --------------------------------------------------------------------- settings in the sidebar
def _group(eid, label, settings):
    ann = {'on': BoolProperty(name=label, default=False), 'open': BoolProperty(name='Show settings', default=False)}
    for key, _, lab, d, lim, desc in settings:
        if key == 'pattern':
            ann[key] = EnumProperty(name=lab, default=str(d), items=[('1', 'Soft patches', ''), ('2', 'Thin lines', '')])
        elif isinstance(d, bool):
            ann[key] = BoolProperty(name=lab, default=d, description=desc)
        elif isinstance(d, tuple):
            ann[key] = FloatVectorProperty(name=lab, default=d, description=desc, subtype='COLOR', size=3, min=0.0, max=1.0)
        elif isinstance(d, int):
            ann[key] = IntProperty(name=lab, default=d, description=desc, **lim)
        else:
            ann[key] = FloatProperty(name=lab, default=d, description=desc, **lim)
    return type('Terragen_' + eid, (bpy.types.PropertyGroup,), {'__annotations__': ann})


GROUPS = {eid: _group(eid, label, st) for eid, _, label, st in EFFECTS}


class TerragenWaterEffects(bpy.types.PropertyGroup):
    __annotations__ = {eid: PointerProperty(type=g) for eid, g in GROUPS.items()}


def from_scene(scene):
    """The effects turned on in the sidebar, as from_world gives them"""
    out = []
    for eid, _, _, settings in EFFECTS:
        g = getattr(scene.terragen_water, eid)
        if g.on:
            out.append((eid, {k: tuple(getattr(g, k)) if isinstance(d, tuple) else type(d)(getattr(g, k))
                              for k, _, _, d, _, _ in settings}))
    return out


def fill_scene(scene, effects):
    """Puts effects (as from_world gives them) in the sidebar"""
    on = dict(effects)
    for eid, _, _, settings in EFFECTS:
        g = getattr(scene.terragen_water, eid)
        g.on = eid in on
        for k, _, _, d, _, _ in settings if g.on else ():
            setattr(g, k, str(on[eid][k]) if k == 'pattern' else on[eid][k])


class TERRAGEN_OT_water_rebuild(bpy.types.Operator):
    """Make the selected landscape again with the water effects above"""
    bl_idname = 'terragen.water_rebuild'
    bl_label = 'Rebuild Landscape'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        from . import cover
        return cover._made_by(context) is not None

    def execute(self, context):
        from . import cover
        return cover.rebuild(context, water_effects='CUSTOM')


class VIEW3D_PT_terragen_water(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Terragen'
    bl_label = 'Water Effects'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        lay = self.layout
        for eid, _, label, settings in EFFECTS:
            g = getattr(context.scene.terragen_water, eid)
            row = lay.row()
            row.prop(g, 'open', text='', emboss=False, icon='TRIA_DOWN' if g.open else 'TRIA_RIGHT')
            row.prop(g, 'on', text=label)
            if g.open:
                col = lay.box().column()
                col.use_property_split = True
                col.use_property_decorate = False
                col.active = g.on
                for s in settings:
                    col.prop(g, s[0])
        lay.separator()
        lay.operator('terragen.water_rebuild', icon='FILE_REFRESH')


CLASSES = tuple(GROUPS.values()) + (TerragenWaterEffects, TERRAGEN_OT_water_rebuild, VIEW3D_PT_terragen_water)
WHICH = [('WORLD', "The world file's", 'The effects the world file was saved with, if any'),
         ('CUSTOM', 'Your own', "The effects in the 3D view's sidebar (Terragen tab)"),
         ('NONE', 'None', 'Plain water')]


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.terragen_water = PointerProperty(type=TerragenWaterEffects)


def unregister():
    del bpy.types.Scene.terragen_water
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
