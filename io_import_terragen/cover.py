"""Your own ground cover: a list of surface layers with the same settings as Terragen's surface
maps (.srf), in the 3D view's sidebar (Terragen tab), for Add > Terragen Landscape and the importer.

A layer covers its parent (the layer it sits inside; the first layer covers everywhere) where its
noise, height and slope tests let it, later layers painting over earlier ones, as in Terragen.
Heights are in grid points (metres over the grid spacing), slopes as rise over run, as the
presets keep them.  Colour, coverage, variation and the height and slope limits change a built
landscape's material at once; the rest (layers added, removed or moved, a limit turned on or off,
the parent, sizes, bumps and noise origins) take effect with Rebuild.
"""
import os

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, StringProperty)

from . import formats

PRESETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'presets')


def _presets(self, context):
    try:
        names = sorted(n for n in os.listdir(PRESETS) if n.lower().endswith('.srf'))
    except OSError:
        names = []
    return [('DEFAULT', 'Importer default', 'One plain layer')] + \
        [(n, os.path.splitext(n)[0].replace('_', ' '), '') for n in names]


_PRESET_ITEMS = []


def _preset_items(self, context):
    _PRESET_ITEMS[:] = _presets(self, context)
    return _PRESET_ITEMS


# ------------------------------------------------------------------ live settings
def _layer_index(layer):
    sc = layer.id_data
    for i, L in enumerate(sc.terragen_cover):
        if L.as_pointer() == layer.as_pointer():
            return i
    return -1


def _materials():
    return [m for m in bpy.data.materials if m.get('terragen_custom') and m.node_tree]


def _set(i, key, value):
    lab = 'tg L%d %s' % (i, key)
    for m in _materials():
        for n in m.node_tree.nodes:
            if n.label == lab:
                if key == 'colour':
                    sock = next(s for s in n.inputs if s.identifier == 'B_Color') if n.bl_idname == 'ShaderNodeMix' else n.outputs[0]
                    sock.default_value = (*value[:3], 1.0)
                else:
                    n.outputs[0].default_value = float(value)


def _live(key, attr=None):
    def update(self, context):
        i = _layer_index(self)
        if i < 0:
            return
        v = getattr(self, attr or key)
        if key == 'variation':
            v = max(v, 0.0) if v else 1.0        # as the importer reads a layer's VARI
        _set(i, key.replace('_', ' '), v)
    return update


class TerragenCoverLayer(bpy.types.PropertyGroup):
    name: StringProperty(name='Name', default='Layer')
    parent: IntProperty(name='Inside layer', default=0, min=-1,
                        description='The layer this one sits inside (its number in the list); the first layer has none')
    colour: FloatVectorProperty(name='Colour', subtype='COLOR', size=3, min=0.0, max=1.0, default=(0.5, 0.5, 0.5),
                                update=_live('colour'), description="The layer's colour (Terragen's DIFC)")
    coverage: FloatProperty(name='Coverage', default=0.5, min=0.0, max=1.0, update=_live('coverage'),
                            description='How much of its parent the layer covers (COVR)')
    variation: FloatProperty(name='Variation', default=1.0, min=0.0, soft_max=4.0, update=_live('variation'),
                             description="Strength of the coverage noise: high gives sharp-edged patches (DENS VARI)")
    smallest: FloatProperty(name='Smallest features', default=0.1, min=0.0001, soft_max=4.0,
                            description='Size of its smallest patches, grid points (SMSZ)')
    bump: FloatProperty(name='Bumps', default=1.0, min=0.0, soft_max=8.0, description='Bump amount (BMAM)')
    mter: FloatProperty(name='Bumps follow roughness', default=0.3, min=0.0, max=1.0,
                        description="How much the bumps grow with the terrain's own roughness (MTER)")
    bump_vari: FloatProperty(name='Bump variation', default=0.0, soft_min=0.0, soft_max=4.0,
                             description="How much the bumps' strength varies across the land (BMTX VARI)")
    bump_isol: FloatProperty(name='Bump isolation', default=0.0, soft_min=0.0, soft_max=4.0,
                             description='A second variation of the bumps (BMTX ISOL)')
    bump_nega: BoolProperty(name='Bumps inverted', default=False, description='Bumps turned inside out (BMTX NEGA)')
    origin: FloatVectorProperty(name='Noise origin', size=3, default=(0.0, 0.0, 0.0),
                                description='Where its coverage noise starts: moves the patches (DENS ORIG)')
    bump_origin: FloatVectorProperty(name='Bump origin', size=2, default=(0.0, 0.0),
                                     description='Where its bump noise starts (BMTX ORIG)')
    alt_min_on: BoolProperty(name='Minimum height', default=False)
    alt_max_on: BoolProperty(name='Maximum height', default=False)
    alt_min: FloatProperty(name='Minimum', default=0.0, update=_live('alt_min', 'alt_min'),
                           description='Lowest height it covers, grid points (ALTL)')
    alt_max: FloatProperty(name='Maximum', default=0.0, update=_live('alt_max', 'alt_max'),
                           description='Highest height it covers, grid points (ALTL)')
    alt_fuzz_min: FloatProperty(name='Fuzz below', default=5.76, min=0.0, update=_live('alt_fuzz_min', 'alt_fuzz_min'),
                                description='How far below the minimum it fades out, grid points (ALTF)')
    alt_fuzz_max: FloatProperty(name='Fuzz above', default=5.76, min=0.0, update=_live('alt_fuzz_max', 'alt_fuzz_max'),
                                description='How far above the maximum it fades out, grid points (ALTF)')
    slope_min_on: BoolProperty(name='Minimum slope', default=False)
    slope_max_on: BoolProperty(name='Maximum slope', default=False)
    slope_min: FloatProperty(name='Minimum', default=1.0, min=0.0, update=_live('slope_min', 'slope_min'),
                             description='Gentlest slope it covers, rise over run (1 is 45 degrees) (SLPL)')
    slope_max: FloatProperty(name='Maximum', default=2.0, min=0.0, update=_live('slope_max', 'slope_max'),
                             description='Steepest slope it covers, rise over run (SLPL)')
    slope_fuzz_min: FloatProperty(name='Fuzz below', default=0.36, min=0.0, update=_live('slope_fuzz_min', 'slope_fuzz_min'),
                                  description='How far below the minimum slope it fades out (SLPF)')
    slope_fuzz_max: FloatProperty(name='Fuzz above', default=0.36, min=0.0, update=_live('slope_fuzz_max', 'slope_fuzz_max'),
                                  description='How far above the maximum slope it fades out (SLPF)')


def layers_from_scene(scene):
    """The sidebar's layers as formats.Layer objects, parents before children."""
    out = []
    for i, c in enumerate(scene.terragen_cover):
        L = formats.Layer(-1 if i == 0 else min(max(c.parent, 0), i - 1))
        L.name = c.name
        L.colour = tuple(c.colour)
        L.coverage = c.coverage
        L.variation = c.variation
        L.smallest = c.smallest
        L.bump = c.bump
        L.mter = c.mter
        L.bump_vari, L.bump_isol, L.bump_nega = c.bump_vari, c.bump_isol, c.bump_nega
        L.origin = tuple(c.origin)
        L.bump_origin = tuple(c.bump_origin)
        L.alt = (c.alt_min_on, c.alt_max_on, c.alt_min, c.alt_max, c.alt_fuzz_min, c.alt_fuzz_max)
        L.slope = (c.slope_min_on, c.slope_max_on, c.slope_min, c.slope_max, c.slope_fuzz_min, c.slope_fuzz_max)
        out.append(L)
    return out


def fill_scene(scene, layers):
    """Put formats.Layer objects (a preset's) into the sidebar's list."""
    scene.terragen_cover.clear()
    for L in layers:
        c = scene.terragen_cover.add()
        c.name = L.name or 'Layer'
        c.parent = L.parent
        c.colour = tuple(min(max(v, 0.0), 1.0) for v in L.colour[:3])
        c.coverage = L.coverage
        c.variation = L.variation
        c.smallest = L.smallest
        c.bump, c.mter = L.bump, L.mter
        c.bump_vari, c.bump_isol, c.bump_nega = L.bump_vari, L.bump_isol, L.bump_nega
        c.origin = tuple(L.origin)
        c.bump_origin = tuple(L.bump_origin)
        for nm in ('alt', 'slope'):
            lim = getattr(L, nm)
            if lim:
                on_lo, on_hi, lo, hi, flo, fhi = lim
                setattr(c, nm + '_min_on', bool(on_lo)); setattr(c, nm + '_max_on', bool(on_hi))
                setattr(c, nm + '_min', lo); setattr(c, nm + '_max', hi)
                setattr(c, nm + '_fuzz_min', flo); setattr(c, nm + '_fuzz_max', fhi)
    scene.terragen_cover_index = 0


# ------------------------------------------------------------------ operators
class TERRAGEN_OT_cover_load(bpy.types.Operator):
    """Fill the ground cover list from one of Terragen's surface map presets"""
    bl_idname = 'terragen.cover_load'
    bl_label = 'Load Preset'
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name='Preset', items=_preset_items)

    def execute(self, context):
        if self.preset == 'DEFAULT':
            from . import build
            layers = build.default_layers()
        else:
            layers = formats.read_srf(os.path.join(PRESETS, self.preset))
        fill_scene(context.scene, layers)
        return {'FINISHED'}


class TERRAGEN_OT_cover_load_file(bpy.types.Operator):
    """Fill the ground cover list from a surface map file (.srf)"""
    bl_idname = 'terragen.cover_load_file'
    bl_label = 'Load Surface Map'
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default='*.srf', options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        try:
            layers = formats.read_srf(bpy.path.abspath(self.filepath))
        except (OSError, formats.TerragenFormatError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        fill_scene(context.scene, layers)
        return {'FINISHED'}


class TERRAGEN_OT_cover_add(bpy.types.Operator):
    """Add a layer inside the selected one"""
    bl_idname = 'terragen.cover_add'
    bl_label = 'Add Layer'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sc = context.scene
        cov = sc.terragen_cover
        i = sc.terragen_cover_index if len(cov) else -1
        c = cov.add()
        c.name = 'Layer %d' % len(cov)
        c.parent = max(i, 0) if len(cov) > 1 else -1
        c.origin = (len(cov) * 37.0, len(cov) * 11.0, 0.0)
        sc.terragen_cover_index = len(cov) - 1
        return {'FINISHED'}


class TERRAGEN_OT_cover_remove(bpy.types.Operator):
    """Remove the selected layer (layers inside it move to its parent)"""
    bl_idname = 'terragen.cover_remove'
    bl_label = 'Remove Layer'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return len(context.scene.terragen_cover) > 0

    def execute(self, context):
        sc = context.scene
        cov = sc.terragen_cover
        i = sc.terragen_cover_index
        if not 0 <= i < len(cov):
            return {'CANCELLED'}
        up = cov[i].parent
        for c in cov:
            if c.parent == i:
                c.parent = up
            elif c.parent > i:
                c.parent -= 1
        cov.remove(i)
        sc.terragen_cover_index = min(i, len(cov) - 1)
        return {'FINISHED'}


class TERRAGEN_OT_cover_move(bpy.types.Operator):
    """Move the selected layer up or down the list (a layer paints over those before it)"""
    bl_idname = 'terragen.cover_move'
    bl_label = 'Move Layer'
    bl_options = {'REGISTER', 'UNDO'}

    direction: EnumProperty(items=[('UP', 'Up', ''), ('DOWN', 'Down', '')])

    def execute(self, context):
        sc = context.scene
        cov = sc.terragen_cover
        i = sc.terragen_cover_index
        j = i - 1 if self.direction == 'UP' else i + 1
        if not (1 <= i < len(cov) and 1 <= j < len(cov)):
            return {'CANCELLED'}
        if cov[max(i, j)].parent == min(i, j):
            self.report({'WARNING'}, 'A layer stays after the layer it sits inside')
            return {'CANCELLED'}
        for c in cov:
            if c.parent == i:
                c.parent = j
            elif c.parent == j:
                c.parent = i
        cov.move(i, j)
        sc.terragen_cover_index = j
        return {'FINISHED'}


class TERRAGEN_OT_cover_rebuild(bpy.types.Operator):
    """Make the selected landscape again with the ground cover in the list"""
    bl_idname = 'terragen.cover_rebuild'
    bl_label = 'Rebuild Landscape'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _made_by(context) is not None

    def execute(self, context):
        return rebuild(context, cover='CUSTOM')


def rebuild(context, cover=None, water_effects=None):
    """Make the selected landscape again with the settings it was made with, but for the sidebar's
    ground cover (cover='CUSTOM') or water effects (water_effects='CUSTOM')."""
    coll, how = _made_by(context)
    kind, props = how['kind'], dict(how['props'])
    datas = [ob.data for ob in coll.objects if ob.data is not None]
    for ob in list(coll.objects):
        bpy.data.objects.remove(ob)
    for data in datas:
        try:
            if data.users == 0:
                for attr in ('meshes', 'lights', 'cameras'):
                    pool = getattr(bpy.data, attr)
                    if pool.get(data.name) == data:
                        pool.remove(data)
        except ReferenceError:          # already gone with its object
            pass
    for c in list(bpy.data.collections):
        if c.name.startswith(coll.name + ' sun lit'):
            bpy.data.collections.remove(c)
    bpy.data.collections.remove(coll)
    if cover:
        props.update({'surface': 'CUSTOM'} if kind in ('landscape', 'real') else {'custom_cover': True})
    if water_effects:
        props['water_effects'] = water_effects
    if kind == 'landscape':
        bpy.ops.object.terragen_landscape_add(**props)
    elif kind == 'real':
        bpy.ops.object.terragen_real_add(**props)
    else:
        bpy.ops.import_scene.terragen(**props)
    return {'FINISHED'}


def _made_by(context):
    ob = context.active_object
    for coll in (ob.users_collection if ob else ()):
        how = coll.get('terragen_made_by')
        if how:
            return coll, how.to_dict() if hasattr(how, 'to_dict') else how
    return None


def remember(made, kind, op):
    """Keep the operator's settings on the scene's collection, for Rebuild."""
    ter = made.get('terrain')
    if ter is None or not ter.users_collection:
        return
    props = {}
    for prop in op.properties.bl_rna.properties:
        k = prop.identifier
        if k in ('rna_type', 'filter_glob') or prop.type not in ('BOOLEAN', 'INT', 'FLOAT', 'STRING', 'ENUM'):
            continue
        v = getattr(op.properties, k)
        if prop.type == 'ENUM' and prop.is_enum_flag:
            continue
        props[k] = tuple(v) if getattr(prop, 'is_array', False) else v
    ter.users_collection[0]['terragen_made_by'] = {'kind': kind, 'props': props}


def mark_custom(made):
    ter = made.get('terrain')
    if ter is not None and ter.data.materials:
        ter.data.materials[0]['terragen_custom'] = True


# ------------------------------------------------------------------ the panel
class TERRAGEN_UL_cover(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, 'colour', text='')
        depth, p, seen = 0, item.parent, 0
        cov = data.terragen_cover
        while 0 <= p < len(cov) and seen < 32:
            depth += 1
            p = cov[p].parent
            seen += 1
        row.label(text='   ' * max(depth - (0 if index == 0 else 0), 0) + '%d  %s' % (index, item.name))


class VIEW3D_PT_terragen_cover(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Terragen'
    bl_label = 'Ground Cover'

    def draw(self, context):
        sc = context.scene
        lay = self.layout
        row = lay.row(align=True)
        row.operator_menu_enum('terragen.cover_load', 'preset', text='Load Preset')
        row.operator('terragen.cover_load_file', text='', icon='FILE_FOLDER')
        row = lay.row()
        row.template_list('TERRAGEN_UL_cover', '', sc, 'terragen_cover', sc, 'terragen_cover_index', rows=5)
        col = row.column(align=True)
        col.operator('terragen.cover_add', text='', icon='ADD')
        col.operator('terragen.cover_remove', text='', icon='REMOVE')
        col.separator()
        col.operator('terragen.cover_move', text='', icon='TRIA_UP').direction = 'UP'
        col.operator('terragen.cover_move', text='', icon='TRIA_DOWN').direction = 'DOWN'
        cov = sc.terragen_cover
        i = sc.terragen_cover_index
        if 0 <= i < len(cov):
            c = cov[i]
            lay.use_property_split = True
            lay.use_property_decorate = False
            col = lay.column()
            col.prop(c, 'name')
            if i > 0:
                col.prop(c, 'parent')
                p = c.parent
                col.label(text='Inside: ' + (cov[p].name if 0 <= p < i else 'not a layer above this one'),
                          icon='NONE' if 0 <= p < i else 'ERROR')
            col.prop(c, 'colour')
            if i > 0:
                col.prop(c, 'coverage')
                col.prop(c, 'variation')
                col.prop(c, 'smallest')
                box = lay.box().column()
                box.label(text='Height (grid points)')
                box.prop(c, 'alt_min_on')
                sub = box.column(); sub.active = c.alt_min_on
                sub.prop(c, 'alt_min'); sub.prop(c, 'alt_fuzz_min')
                box.prop(c, 'alt_max_on')
                sub = box.column(); sub.active = c.alt_max_on
                sub.prop(c, 'alt_max'); sub.prop(c, 'alt_fuzz_max')
                box = lay.box().column()
                box.label(text='Slope (rise over run)')
                box.prop(c, 'slope_min_on')
                sub = box.column(); sub.active = c.slope_min_on
                sub.prop(c, 'slope_min'); sub.prop(c, 'slope_fuzz_min')
                box.prop(c, 'slope_max_on')
                sub = box.column(); sub.active = c.slope_max_on
                sub.prop(c, 'slope_max'); sub.prop(c, 'slope_fuzz_max')
                col = lay.column()
                col.prop(c, 'origin')
            box = lay.box().column()
            box.label(text='Bumps')
            box.prop(c, 'bump'); box.prop(c, 'mter'); box.prop(c, 'bump_vari'); box.prop(c, 'bump_isol')
            box.prop(c, 'bump_nega'); box.prop(c, 'bump_origin')
        lay.use_property_split = False
        lay.separator()
        lay.label(text='Colours, coverage, variation and limits change at once;')
        lay.label(text='the rest with Rebuild.')
        lay.operator('terragen.cover_rebuild', icon='FILE_REFRESH')


CLASSES = (TerragenCoverLayer, TERRAGEN_OT_cover_load, TERRAGEN_OT_cover_load_file, TERRAGEN_OT_cover_add,
           TERRAGEN_OT_cover_remove, TERRAGEN_OT_cover_move, TERRAGEN_OT_cover_rebuild, TERRAGEN_UL_cover,
           VIEW3D_PT_terragen_cover)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.terragen_cover = CollectionProperty(type=TerragenCoverLayer)
    bpy.types.Scene.terragen_cover_index = IntProperty(default=0)


def unregister():
    del bpy.types.Scene.terragen_cover_index
    del bpy.types.Scene.terragen_cover
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
