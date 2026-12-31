"""Panoramic views: the scene's camera as a cylinder or a sphere round it.

Terragen 0.9 renders only its flat (perspective) view.  This sets Blender's own panoramic camera
(Cycles: central cylindrical, or equirectangular for the sphere) on the imported camera, with
the angle it takes in across and up and down, and makes the image's height match, so that its
pixels are square.  The camera is levelled (its heading kept, its pitch and bank set to 0) so
that the horizon runs straight across the image; back to Normal, the camera gets its own angle,
tilt and image height back (where it stands now is kept, in case it was moved).

The importer's materials set their detail by the angle one pixel spans (the ground cover's
point per pixel, the water's facets, the clouds' detail): every node labelled 'tg pixel angle'
gets the panorama's (its horizontal angle over the image's width).  In the normal view it
follows the camera's lens and the image's size as rendered, so a longer lens, a bigger image or
a crop gets finer detail; the import's own view is left exactly as imported.  Everything else (sky,
haze, sun, clouds, the tone curve) works by the ray's own direction and length, so holds all
round.  Panoramic cameras render in Cycles only.
"""
import math

import bpy
from bpy.props import EnumProperty, FloatProperty

KINDS = [('NORMAL', 'Normal', "Terragen's flat view, as imported"),
         ('CYLINDRICAL', 'Cylindrical', 'A cylinder round the camera: straight verticals, the horizon across the middle'),
         ('SPHERICAL', 'Spherical', 'A sphere round the camera (equirectangular): 360 by 180 degrees takes in every direction')]


def _cam(context):
    sc = context.scene
    ob = sc.camera
    return ob if ob is not None and ob.type == 'CAMERA' else None


def _keep(ob, sc):
    """remember the Terragen camera's own settings, once"""
    if 'tg_view' in ob:
        return
    cd = ob.data
    ob['tg_view'] = {'angle': cd.angle, 'type': cd.type, 'sensor_fit': cd.sensor_fit,
                     'matrix': [v for row in ob.matrix_world for v in row],
                     'res_y': sc.render.resolution_y}


def _level(ob):
    """heading kept, pitch and bank 0: looking along the horizontal part of its view"""
    from mathutils import Matrix, Vector
    m = ob.matrix_world
    f = -(m.to_3x3() @ Vector((0.0, 0.0, 1.0)))
    f.z = 0.0
    if f.length < 1e-6:
        f = m.to_3x3() @ Vector((0.0, 1.0, 0.0))
        f.z = 0.0
    f.normalize()
    up = Vector((0.0, 0.0, 1.0))
    r = f.cross(up)
    rot = Matrix((r, up, -f)).transposed()
    ob.matrix_world = Matrix.Translation(m.to_translation()) @ rot.to_4x4()


def pixel_angle_of(view, width):
    """the angle across one pixel at the middle of the image, radians"""
    return math.radians(view.angle_h) / max(width, 1)


def set_pixel_angle(pa):
    """every 'tg pixel angle' node: its distance times pa times its own k; pa None: as imported"""
    trees = [m.node_tree for m in bpy.data.materials if m.node_tree] + list(bpy.data.node_groups)
    for t in trees:
        for n in t.nodes:
            if n.label == 'tg pixel angle' and 'tg_k' in n:
                p = n['tg_pixel_angle'] if pa is None else pa
                n.inputs[1].default_value = p * n['tg_k']
        t.update_tag()


def flat_pixel_angle(scene):
    """the angle across one pixel at the middle of the image, radians, for the scene's camera as
    it stands, and the image's width as rendered now, or (Detail: World) the Terragen world's
    image width (None: no perspective camera)"""
    ob = scene.camera
    if ob is None or ob.type != 'CAMERA' or ob.data.type != 'PERSP':
        return None
    r = scene.render
    w = r.resolution_x * r.resolution_percentage / 100.0
    if getattr(scene, 'terragen_detail', 'IMAGE') == 'WORLD' and scene.get('terragen_world_width'):
        w = float(scene['terragen_world_width'])
    if w < 1:
        return None
    fr = ob.data.view_frame(scene=scene)
    xs = [v.x for v in fr]
    return (max(xs) - min(xs)) / abs(fr[0].z) / w


def _imported_angle():
    for m in bpy.data.materials:
        if m.node_tree:
            for n in m.node_tree.nodes:
                if n.label == 'tg pixel angle' and 'tg_pixel_angle' in n:
                    return float(n['tg_pixel_angle'])
    return None


def follow_camera(scene):
    """set the materials' detail by the pixel as the scene's camera and image size stand now, so
    that a longer lens or a bigger image gets finer detail, not the import's.  The import's own
    view is left exactly as imported (as matched to Terragen's renders)."""
    view = getattr(scene, 'terragen_view', None)
    if view is None or view.kind != 'NORMAL':
        return
    pa = flat_pixel_angle(scene)
    if pa is None:
        return
    now = scene.get('tg_pixel_angle_now')
    if now is not None and abs(pa - now) <= 1e-6 * now:
        return
    imp = _imported_angle()
    if imp is None:
        return
    scene['tg_pixel_angle_now'] = pa
    set_pixel_angle(None if abs(pa - imp) <= 1e-4 * imp else pa)


from bpy.app.handlers import persistent


@persistent
def _follow(scene, *args):
    try:
        follow_camera(scene)
    except (ReferenceError, AttributeError):
        pass


HANDLERS = ('render_pre', 'depsgraph_update_post', 'frame_change_pre')


def _detail_update(self, context):
    self.pop('tg_pixel_angle_now', None)
    follow_camera(self)


DETAILS = [('IMAGE', 'Image', "Detail down to a pixel of the image as it renders, through the camera's lens as it "
                               'stands: a bigger image or a longer lens gets finer detail'),
           ('WORLD', 'Terragen', "Detail as Terragen's own render at the world's image width (through the lens as it "
                                 'stands): renders bigger than that keep its coarser patches, as when comparing '
                                 "with Terragen's render shrunk from a bigger one")]


def apply(view, context):
    sc = context.scene
    ob = _cam(context)
    if ob is None:
        return
    context.view_layer.update()          # matrix_world as the camera stands now
    cd = ob.data
    if view.kind == 'NORMAL':
        if 'tg_view' in ob:
            from mathutils import Matrix
            k = ob['tg_view']
            mv = list(k['matrix'])
            rot = Matrix([mv[0:4], mv[4:8], mv[8:12], mv[12:16]]).to_3x3()
            ob.matrix_world = Matrix.Translation(ob.matrix_world.to_translation()) @ rot.to_4x4()
            cd.type = k['type']
            cd.angle = k['angle']
            cd.sensor_fit = k['sensor_fit']
            sc.render.resolution_y = int(k['res_y'])
            del ob['tg_view']
        set_pixel_angle(None)
        sc.pop('tg_pixel_angle_now', None)
        follow_camera(sc)
        return
    _keep(ob, sc)
    _level(ob)
    cd.type = 'PANO'
    h = math.radians(view.angle_h)
    v = math.radians(view.angle_v)
    w = sc.render.resolution_x
    if view.kind == 'SPHERICAL':
        cd.panorama_type = 'EQUIRECTANGULAR'
        cd.longitude_min, cd.longitude_max = -h / 2, h / 2
        v = min(v, math.pi)
        cd.latitude_min, cd.latitude_max = -v / 2, v / 2
        hgt = w * v / h
    else:
        cd.panorama_type = 'CENTRAL_CYLINDRICAL'
        cd.central_cylindrical_radius = 1.0
        cd.central_cylindrical_range_u_min, cd.central_cylindrical_range_u_max = -h / 2, h / 2
        v = min(v, math.radians(170.0))
        t = math.tan(v / 2)
        cd.central_cylindrical_range_v_min, cd.central_cylindrical_range_v_max = -t, t
        # square pixels at the horizon: the cylinder's height over its circumference's part
        hgt = w * 2.0 * t / h
    sc.render.resolution_y = max(2, int(round(hgt / 2)) * 2)
    set_pixel_angle(pixel_angle_of(view, w))


def _update(self, context):
    apply(self, context)


class TerragenView(bpy.types.PropertyGroup):
    kind: EnumProperty(name='Projection', items=KINDS, default='NORMAL', update=_update,
                       description="How the scene's camera takes in the view")
    angle_h: FloatProperty(name='Across', default=360.0, min=10.0, max=360.0, update=_update,
                           description='The angle the panorama takes in from left to right, degrees')
    angle_v: FloatProperty(name='Up and down', default=180.0, min=10.0, max=180.0, update=_update,
                           description='The angle it takes in from bottom to top, degrees (a cylinder: up to 170); '
                                       'the image height follows, for square pixels')


class VIEW3D_PT_terragen_view(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Terragen'
    bl_label = 'View'

    def draw(self, context):
        v = context.scene.terragen_view
        lay = self.layout
        lay.use_property_split = True
        lay.prop(v, 'kind')
        if v.kind == 'NORMAL':
            lay.prop(context.scene, 'terragen_detail')
        col = lay.column(); col.active = v.kind != 'NORMAL'
        col.prop(v, 'angle_h'); col.prop(v, 'angle_v')
        if v.kind != 'NORMAL':
            lay.label(text='Renders in Cycles only', icon='INFO')


CLASSES = (TerragenView, VIEW3D_PT_terragen_view)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.terragen_view = bpy.props.PointerProperty(type=TerragenView)
    bpy.types.Scene.terragen_detail = EnumProperty(name='Ground detail', items=DETAILS, default='IMAGE',
                                                   update=_detail_update,
                                                   description="How fine the ground cover, bumps, water and clouds go")
    for h in HANDLERS:
        lst = getattr(bpy.app.handlers, h)
        if _follow not in lst:
            lst.append(_follow)


def unregister():
    for h in HANDLERS:
        lst = getattr(bpy.app.handlers, h)
        if _follow in lst:
            lst.remove(_follow)
    del bpy.types.Scene.terragen_detail
    del bpy.types.Scene.terragen_view
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
