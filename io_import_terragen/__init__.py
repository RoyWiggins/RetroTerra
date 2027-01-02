"""Import Terragen Classic (0.9.x) scenes into Blender: File > Import > Terragen (.ter, .tgw);
or make a new one with Terragen's own terrain generator: Add > Terragen Landscape.  The 3D view's
sidebar (Terragen tab) holds your own ground cover, with the settings Terragen's surface maps have.

A terrain (.ter) becomes a mesh in metres; a surface map (.srf) becomes its material; a world
file (.tgw) and an atmosphere (.atm) set the sun, the sky, the water and the camera.  Files with
the same name as the one picked, in the same folder, are found by themselves.
"""
import os

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from . import build, cover, foliage, formats, landscape, panorama, realplace, water_anim, water_effects

bl_info = {
    'name': 'Terragen Classic importer',
    'author': 'RetroTerra',
    'version': (0, 1, 0),
    'blender': (4, 2, 0),
    'location': 'File > Import > Terragen (.ter, .tgw); Add > Terragen Landscape',
    'description': 'Import Terragen 0.9 terrains, surface maps, worlds and atmospheres',
    'category': 'Import-Export',
}


def _sibling(path, ext):
    """A file next to path with the same name and extension ext, or the only file with that
    extension in the folder."""
    folder, base = os.path.split(path)
    stem = os.path.splitext(base)[0]
    try:
        names = os.listdir(folder or '.')
    except OSError:
        return ''
    same = [n for n in names if os.path.splitext(n)[0].lower() == stem.lower() and n.lower().endswith(ext)]
    if same:
        return os.path.join(folder, same[0])
    only = [n for n in names if n.lower().endswith(ext)]
    if len(only) == 1:
        return os.path.join(folder, only[0])
    return ''


class IMPORT_SCENE_OT_terragen(bpy.types.Operator, ImportHelper):
    """Import a Terragen Classic terrain, with its surface map, world and atmosphere"""
    bl_idname = 'import_scene.terragen'
    bl_label = 'Import Terragen'
    bl_options = {'REGISTER', 'UNDO', 'PRESET'}

    filename_ext = '.ter'
    filter_glob: StringProperty(default='*.ter;*.tgw', options={'HIDDEN'})

    terrain_path: StringProperty(name='Terrain', subtype='FILE_PATH',
                                 description='Terrain (.ter); found by name when a world file is picked')
    surface_path: StringProperty(name='Surface map', subtype='FILE_PATH',
                                 description='Surface map (.srf); empty: same name, or the only one in the folder')
    world_path: StringProperty(name='World', subtype='FILE_PATH',
                               description='World file (.tgw): camera, sun, water, render size')
    atmosphere_path: StringProperty(name='Atmosphere', subtype='FILE_PATH',
                                    description='Atmosphere (.atm): sun and sky; overrides the world file\'s')
    custom_cover: BoolProperty(name='Your own ground cover', default=False,
                               description="Use the ground cover in the 3D view's sidebar (Terragen tab) instead of a surface map")
    find_files: BoolProperty(name='Find matching files', default=True,
                             description='Look for a .srf, .tgw and .atm with the same name in the same folder')
    step: IntProperty(name='Mesh step', default=1, min=1, max=16,
                      description='Use every Nth grid point (1: every point)')
    smooth: BoolProperty(name='Smooth shading', default=True)
    large: BoolProperty(name='Large terrain', default=False,
                        description='A coarse mesh that Cycles subdivides to about a pixel and lifts to the heights as it '
                                    'renders: far less memory, for terrains of 2049 points and more (renders in Cycles only)')
    tiles: IntProperty(name='Repeat terrain', default=0, min=0, max=16,
                       description='Repeat the terrain this many times further out on every side, so land reaches the horizon '
                                   "(turns on Large terrain; the generator's terrains join without a seam)")
    horizon_water: BoolProperty(name='Water to the horizon', default=False,
                                description='The water reaches the horizon, curving with the planet, instead of ending with the terrain')
    material: BoolProperty(name='Surface material', default=True)
    edge: FloatProperty(name='Layer edge softness', default=1.0, min=0.05, max=10.0,
                        description="How soft the edges between surface layers are, times the engine's")
    bump_strength: FloatProperty(name='Bump strength', default=1.0, min=0.0, max=10.0)
    haze: BoolProperty(name='Distance haze', default=True,
                       description='Fade distant land and water to the haze colour (Terragen sky only)')
    water: EnumProperty(name='Water', default='AUTO', items=[
        ('AUTO', 'Auto', 'When the world file sets a water level or the terrain dips below the default one'),
        ('ON', 'On', 'Always add the water plane'),
        ('OFF', 'Off', 'No water plane')])
    water_effects: EnumProperty(name='Water effects', default='WORLD', items=water_effects.WHICH,
                                description='Surf, whitecaps, ice, lava and ripples on the water')
    clouds: EnumProperty(name='Clouds', default='AUTO', items=[
        ('AUTO', 'Auto', 'The atmosphere\'s cloud layer, unless the world file turns clouds off (Terragen sky only)'),
        ('ON', 'On', 'Always add the cloud layer'),
        ('OFF', 'Off', 'No clouds')])
    sun: BoolProperty(name='Sun', default=True)
    sky: EnumProperty(name='Sky', default='TERRAGEN', items=[
        ('TERRAGEN', 'Terragen colours', 'A sky from the atmosphere\'s sky and haze colours'),
        ('PHYSICAL', 'Physical sky', 'Blender\'s sky texture, with the sun where Terragen has it'),
        ('NONE', 'Keep', 'Leave the scene\'s world as it is')])
    twilight: BoolProperty(name='Twilight sky', default=False,
                           description="Light the air by where the sun's own rays reach it, so the sky keeps a sunset's glow toward the sun, the Earth's shadow and the pink band above it after the sun has gone down (Terragen's own sky goes one plain colour all round once the sun sets). The atmosphere's colours, haze, sunset reddening, glow and sky light all still apply; a little slower to prepare (Terragen colours sky only)")
    camera: BoolProperty(name='Camera', default=True)
    settings: BoolProperty(name='Render settings', default=True,
                           description='Image size and exposure from the world file')
    foliage: BoolProperty(name='Foliage', default=False,
                          description='Scatter trees, bushes and grass by the rules in the sidebar\'s Foliage list '
                                      '(the defaults when it is empty)')

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        col = lay.column(heading='Files')
        col.prop(self, 'find_files')
        col.prop(self, 'terrain_path')
        col.prop(self, 'custom_cover')
        sub = col.column(); sub.active = not self.custom_cover
        sub.prop(self, 'surface_path')
        col.prop(self, 'world_path')
        col.prop(self, 'atmosphere_path')
        col = lay.column(heading='Terrain')
        col.prop(self, 'large')
        col.prop(self, 'tiles')
        sub = col.column(); sub.active = not (self.large or self.tiles)
        sub.prop(self, 'step')
        col.prop(self, 'smooth')
        col.prop(self, 'material')
        sub = col.column(); sub.active = self.material
        sub.prop(self, 'edge'); sub.prop(self, 'bump_strength')
        col = lay.column(heading='Scene')
        col.prop(self, 'water')
        sub = col.column(); sub.active = self.water != 'OFF'
        sub.prop(self, 'horizon_water')
        sub.prop(self, 'water_effects')
        col.prop(self, 'clouds')
        col.prop(self, 'sun')
        col.prop(self, 'sky')
        sub = col.column(); sub.active = self.sky == 'TERRAGEN'
        sub.prop(self, 'twilight')
        col.prop(self, 'haze')
        col.prop(self, 'camera')
        col.prop(self, 'settings')
        col.prop(self, 'foliage')

    def execute(self, context):
        picked = bpy.path.abspath(self.filepath)
        ext = os.path.splitext(picked)[1].lower()
        ter = bpy.path.abspath(self.terrain_path) if self.terrain_path else (picked if ext == '.ter' else '')
        tgw = bpy.path.abspath(self.world_path) if self.world_path else (picked if ext == '.tgw' else '')
        srf = bpy.path.abspath(self.surface_path) if self.surface_path else ''
        atm = bpy.path.abspath(self.atmosphere_path) if self.atmosphere_path else ''
        if self.find_files:
            ter = ter or _sibling(picked, '.ter')
            tgw = tgw or _sibling(picked, '.tgw')
            srf = srf or _sibling(picked, '.srf')
            atm = atm or _sibling(picked, '.atm')
        if not ter:
            self.report({'ERROR'}, 'No terrain (.ter) found: pick one under Terrain')
            return {'CANCELLED'}
        try:
            terrain = formats.read_ter(ter)
            layers = formats.read_srf(srf) if srf else None
            if self.custom_cover:
                layers = cover.layers_from_scene(context.scene) or layers
            world = formats.read_chunks(tgw) if tgw else None
            atmos = formats.read_chunks(atm) if atm else None
        except (OSError, formats.TerragenFormatError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        effects, unknown = {'WORLD': lambda: water_effects.from_world(world), 'NONE': lambda: ([], []),
                            'CUSTOM': lambda: (water_effects.from_scene(context.scene), [])}[self.water_effects]()
        if self.water_effects == 'WORLD' and effects:
            water_effects.fill_scene(context.scene, effects)      # to change them from the sidebar
        name = os.path.splitext(os.path.basename(ter))[0]
        made = build.import_scene(context, terrain, layers, world, atmos, name=name, step=self.step,
                           smooth=self.smooth, material=self.material, water=self.water, sun=self.sun,
                           sky=self.sky, camera=self.camera, settings=self.settings, edge=self.edge,
                           bump_strength=self.bump_strength, haze=self.haze,
                           clouds=self.clouds, large=self.large, horizon_water=self.horizon_water,
                           tiles=self.tiles, effects=effects,
                           foliage=foliage.layers_for_build(context.scene) if self.foliage else None,
                           twilight=self.twilight)
        cover.remember(made, 'import', self)
        if self.custom_cover and context.scene.terragen_cover:
            cover.mark_custom(made)
            srf = ''
        used = ', '.join(os.path.basename(p) for p in (ter, srf, tgw, atm) if p)
        self.report({'INFO'}, 'Imported ' + used)
        if unknown:
            self.report({'WARNING'}, 'Left out water effects from plugins this add-on does not have: ' + ', '.join(unknown))
        return {'FINISHED'}


def menu_func_import(self, context):
    self.layout.operator(IMPORT_SCENE_OT_terragen.bl_idname, text='Terragen (.ter, .tgw)')


def register():
    bpy.utils.register_class(IMPORT_SCENE_OT_terragen)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
    cover.register()
    water_effects.register()
    foliage.register()
    water_anim.register()
    panorama.register()
    landscape.register()
    realplace.register()


def unregister():
    realplace.unregister()
    landscape.unregister()
    panorama.unregister()
    water_anim.unregister()
    foliage.unregister()
    water_effects.unregister()
    cover.unregister()
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    bpy.utils.unregister_class(IMPORT_SCENE_OT_terragen)
