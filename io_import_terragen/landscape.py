"""Add > Terragen Landscape: a new landscape from Terragen's own terrain generators (generate.py),
with a surface map and an atmosphere from Terragen's presets, built as the importer builds an
imported scene.  The same seed and settings give the heights Terragen's Generate Terrain gives.
"""
import os

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty

from . import build, cover, foliage, formats, generate, water_effects

PRESETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'presets')


def _presets(ext):
    try:
        names = sorted(n for n in os.listdir(PRESETS) if n.lower().endswith(ext))
    except OSError:
        names = []
    return [(n, os.path.splitext(n)[0].replace('_', ' ').strip(), '') for n in names]


# made once: Blender needs a dynamic enum's items kept alive while it shows them
SURFACES = [('DEFAULT', 'Importer default', 'Grass, rock and snow, as for a terrain with no surface map'),
            ('CUSTOM', 'Your own', "The ground cover in the 3D view's sidebar (Terragen tab), with the presets' settings")] + _presets('.srf')
ATMOSPHERES = [('DEFAULT', 'Terragen default', "Terragen's new-world atmosphere")] + _presets('.atm')


def landscape_terrain(points, seed, settings, scale):
    """A formats.Terrain from Terragen's generator: points across (a power of two plus one)."""
    z = generate.generate(points, seed, settings)
    return formats.Terrain(points, points, scale, (z.astype('float64') * scale).ravel())


def landscape_world(sun, water_level, scale):
    """The parts of a world file the generator's choices set: the sun (heading, altitude in
    degrees, or None for the atmosphere's) and the water level (metres, or None)."""
    world = {}
    if sun is not None:
        world['ATLI'] = {'SUN ': {'HEAD': float(sun[0]), 'ALT ': float(sun[1])}}
    if water_level is not None:
        world['WATR'] = {'LEVL': float(water_level) / scale}
    return world


class ADD_OT_terragen_landscape(bpy.types.Operator):
    """Make a landscape with Terragen's terrain generator, surface maps and atmospheres"""
    bl_idname = 'object.terragen_landscape_add'
    bl_label = 'Terragen Landscape'
    bl_options = {'REGISTER', 'UNDO', 'PRESET'}

    size: EnumProperty(name='Size', default='257', items=[
        ('129', '129 points', '128 cells across'),
        ('257', '257 points', "256 cells across, Terragen's default"),
        ('513', '513 points', '512 cells across'),
        ('1025', '1025 points', '1024 cells across'),
        ('2049', '2049 points', '2048 cells across: turn on Large terrain'),
        ('4097', '4097 points', '4096 cells across (123 km at 30 m): turn on Large terrain')])
    seed: IntProperty(name='Seed', default=1, min=0, max=2 ** 31 - 1,
                      description="The value Terragen gives the random number generator before generating")
    method: EnumProperty(name='Method', default='0', items=[
        ('0', 'Subdivide and displace', "Terragen's default"),
        ('1', 'Perlin noise', ''),
        ('2', 'Multi-Perlin noise', ''),
        ('3', 'Ridged Perlin noise', ''),
        ('4', 'Ridged multi-Perlin noise', '')])
    realism: FloatProperty(name='Realism', default=0.7, min=0.0, max=1.0)
    smoothing: FloatProperty(name='Smoothing', default=0.5, min=0.0, max=1.0)
    glaciation: FloatProperty(name='Glaciation', default=1.82, min=0.1, soft_max=5.0, max=20.0,
                              description='Flattens valley floors (1: none)')
    canyonism: FloatProperty(name='Canyonism', default=1.49, min=0.1, soft_max=5.0, max=20.0,
                             description='Cuts canyons into the middle heights (1: none)')
    feature_size: IntProperty(name='Size of features', default=-2, min=-6, max=0,
                              description='Largest features, as a power of two below the terrain (0: as big as the terrain)')
    post: BoolProperty(name='Canyons and glaciers', default=True,
                       description='Run the canyon and glacier passes after generating')
    origin: FloatVectorProperty(name='Origin', size=2, default=(0.0, 0.0),
                                description='Where the Perlin methods start in their noise')
    scale: FloatProperty(name='Grid spacing', default=30.0, min=0.1, max=10000.0, unit='LENGTH',
                         description='Metres between grid points')
    surface: EnumProperty(name='Ground cover', items=SURFACES, default='DEFAULT')
    atmosphere: EnumProperty(name='Atmosphere', items=ATMOSPHERES, default='DEFAULT')
    atmosphere_sun: BoolProperty(name='Sun from atmosphere', default=True,
                                 description="The atmosphere's own sun (a sunset's low sun); off: the heading and altitude below")
    sun_heading: FloatProperty(name='Sun heading', default=-60.0, min=-180.0, max=360.0,
                               description='Degrees, as in Terragen')
    sun_alt: FloatProperty(name='Sun altitude', default=25.0, min=-10.0, max=90.0,
                           description='Degrees above the horizon')
    water: BoolProperty(name='Water', default=True)
    water_level: FloatProperty(name='Water level', default=-300.0, unit='LENGTH',
                               description="Height of the water (Terragen's default: -10 grid points)")
    water_effects: EnumProperty(name='Water effects', default='NONE', items=water_effects.WHICH[1:],
                                description='Surf, whitecaps, ice, lava and ripples on the water')
    clouds: BoolProperty(name='Clouds', default=True, description="The atmosphere's cloud layer")
    twilight: BoolProperty(name='Twilight sky', default=False, description="Light the air by where the sun's own rays reach it, so the sky keeps a sunset's glow toward the sun, the Earth's shadow and the pink band above it after the sun has gone down (Terragen's own sky goes one plain colour all round once the sun sets). The atmosphere's colours, haze, sunset reddening, glow and sky light all still apply; a little slower to prepare")
    step: IntProperty(name='Mesh step', default=1, min=1, max=16,
                      description='Use every Nth grid point (1: every point)')
    large: BoolProperty(name='Large terrain', default=False,
                        description='A coarse mesh that Cycles subdivides to about a pixel and lifts to the heights as it '
                                    'renders: far less memory, for 2049 and 4097 points (renders in Cycles only)')
    tiles: IntProperty(name='Repeat terrain', default=0, min=0, max=16,
                       description='Repeat the terrain this many times further out on every side, so land reaches the horizon '
                                   "(turns on Large terrain; the generator's terrains join without a seam)")
    horizon_water: BoolProperty(name='Water to the horizon', default=False,
                                description="The water reaches the horizon, curving with the planet, instead of ending with the terrain")
    foliage: BoolProperty(name='Foliage', default=False,
                          description="Scatter trees, bushes and grass by the rules in the sidebar's Foliage list "
                                      '(the defaults when it is empty)')

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        col = lay.column(heading='Terrain')
        col.prop(self, 'size')
        col.prop(self, 'seed')
        col.prop(self, 'method')
        col.prop(self, 'feature_size')
        sub = col.column(); sub.active = self.method == '0'
        sub.prop(self, 'realism'); sub.prop(self, 'smoothing')
        col.prop(self, 'post')
        sub = col.column(); sub.active = self.post
        sub.prop(self, 'glaciation'); sub.prop(self, 'canyonism')
        sub = col.column(); sub.active = self.method != '0'
        sub.prop(self, 'origin')
        col.prop(self, 'scale')
        col.prop(self, 'large')
        col.prop(self, 'tiles')
        sub = col.column(); sub.active = not (self.large or self.tiles)
        sub.prop(self, 'step')
        col = lay.column(heading='Scene')
        col.prop(self, 'surface')
        col.prop(self, 'atmosphere')
        col.prop(self, 'atmosphere_sun')
        sub = col.column(); sub.active = not self.atmosphere_sun
        sub.prop(self, 'sun_heading'); sub.prop(self, 'sun_alt')
        col.prop(self, 'water')
        sub = col.column(); sub.active = self.water
        sub.prop(self, 'water_level')
        sub.prop(self, 'horizon_water')
        sub.prop(self, 'water_effects')
        col.prop(self, 'clouds')
        col.prop(self, 'twilight')
        col.prop(self, 'foliage')

    def execute(self, context):
        settings = generate.Settings(realism=self.realism, smoothing=self.smoothing,
                                     glaciation=self.glaciation, canyonism=self.canyonism,
                                     size=self.feature_size, origin=tuple(self.origin),
                                     method=int(self.method), post=self.post)
        try:
            terrain = landscape_terrain(int(self.size), self.seed, settings, self.scale)
            if self.surface == 'CUSTOM':
                layers = cover.layers_from_scene(context.scene) or None
            else:
                layers = None if self.surface == 'DEFAULT' else formats.read_srf(os.path.join(PRESETS, self.surface))
            atmos = None if self.atmosphere == 'DEFAULT' else formats.read_chunks(os.path.join(PRESETS, self.atmosphere))
        except (OSError, formats.TerragenFormatError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        world = landscape_world(None if self.atmosphere_sun else (self.sun_heading, self.sun_alt),
                                self.water_level if self.water else None, self.scale)
        name = 'Terragen %d' % self.seed
        made = build.import_scene(context, terrain, layers, world, atmos, name=name, step=self.step,
                                  water='ON' if self.water else 'OFF', clouds='AUTO' if self.clouds else 'OFF',
                                  large=self.large, horizon_water=self.horizon_water,
                                  tiles=self.tiles,
                                  effects=water_effects.from_scene(context.scene) if self.water_effects == 'CUSTOM' else [],
                                  foliage=foliage.layers_for_build(context.scene) if self.foliage else None,
                                  twilight=self.twilight)
        cover.remember(made, 'landscape', self)
        if self.surface == 'CUSTOM' and layers:
            cover.mark_custom(made)
        return {'FINISHED'}


def menu_func_add(self, context):
    self.layout.operator(ADD_OT_terragen_landscape.bl_idname, text='Terragen Landscape', icon='RNDCURVE')


def register():
    bpy.utils.register_class(ADD_OT_terragen_landscape)
    bpy.types.VIEW3D_MT_add.append(menu_func_add)


def unregister():
    bpy.types.VIEW3D_MT_add.remove(menu_func_add)
    bpy.utils.unregister_class(ADD_OT_terragen_landscape)
