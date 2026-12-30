"""Animated water: the engine's waves set moving.

Terragen 0.9's water is still: its waves (wave_noise) are a fixed sum of octaves of Perlin's noise
with no time in them.  Here each octave drifts on its own, at the speed of deep-water waves of its
length (c = sqrt(g L / 2 pi), so long swells run faster than short ripples) times the panel's
Speed, each in its own direction within DIR_SPREAD of the wind's.  Since the octaves move apart,
the surface changes shape as it goes rather than sliding as one pattern.  With Animate off (the
default) or at Speed 0 the water is exactly the engine's.  It does not loop: the noise's lattice
repeats only after hundreds of wave sizes, so no short period brings every octave back at once.

The Moving Water panel in the sidebar (Terragen tab) sets Animate, Speed and the wind's heading; they
change every water material of the file at once, and time is the frame over the scene's frame
rate.
"""
import math

import bpy
from bpy.props import BoolProperty, FloatProperty

G_ACC = 9.81
# each octave's direction off the wind's, degrees: fixed, so animations repeat exactly
DIR_SPREAD = [0.0, 23.0, -31.0, 41.0, -17.0, 37.0, -44.0, 12.0, -27.0, 33.0, -9.0, 29.0]


def drift_nodes(G, wave_size):
    """Inside a waves group: a function (k, fk) -> (dx, dy), the k-th octave's drift in its own
    coordinates (xf = x fk), or None.  The group holds Value nodes labelled 'tg water time'
    (driven by the frame), 'tg water speed' and 'tg water heading' (degrees, the direction the
    waves run, 0 east, 90 north)."""
    t = G.node('ShaderNodeValue')
    t.label = 'tg water time'
    t.outputs[0].default_value = 0.0
    _time_driver(t)
    sp = G.node('ShaderNodeValue'); sp.label = 'tg water speed'
    hd = G.node('ShaderNodeValue'); hd.label = 'tg water heading'
    sc = bpy.context.scene if bpy.context else None
    wa = getattr(sc, 'terragen_water_motion', None) if sc else None
    sp.outputs[0].default_value = float(wa.speed) if wa is not None and wa.animate else 0.0
    hd.outputs[0].default_value = float(wa.heading) if wa is not None else 225.0
    st = G.math('MULTIPLY', t.outputs[0], sp.outputs[0])
    hr = G.math('MULTIPLY', hd.outputs[0], math.pi / 180.0)

    def drift(k, fk):
        # the octave's features are about wave_size / fk metres across; its drift in its own
        # units per second is c / L = sqrt(g / (2 pi L)); the noise is read at x + drift, so the
        # pattern moves by -drift: hence the minus, for the waves to run toward the heading
        L = wave_size / fk
        rate = math.sqrt(G_ACC / (2.0 * math.pi * max(L, 1e-4)))
        a = G.math('ADD', hr, math.radians(DIR_SPREAD[k % len(DIR_SPREAD)]))
        d = G.math('MULTIPLY', st, -rate)
        return G.math('MULTIPLY', d, G.math('COSINE', a)), G.math('MULTIPLY', d, G.math('SINE', a))

    return drift


def _time_driver(node):
    """the node's value = the frame over the frame rate (seconds)"""
    try:
        fc = node.outputs[0].driver_add('default_value')
    except (TypeError, AttributeError):
        return
    d = fc.driver
    d.type = 'SCRIPTED'
    v = d.variables.new()
    v.name = 'fps'
    v.type = 'SINGLE_PROP'
    v.targets[0].id_type = 'SCENE'
    v.targets[0].id = bpy.context.scene
    v.targets[0].data_path = 'render.fps'
    d.expression = 'frame / fps'


def _update(self, context):
    """set every water group's speed and heading from the panel"""
    sp = float(self.speed) if self.animate else 0.0
    for ng in bpy.data.node_groups:
        if ng.bl_idname != 'ShaderNodeTree':
            continue
        for n in ng.nodes:
            if n.label == 'tg water speed':
                n.outputs[0].default_value = sp
            elif n.label == 'tg water heading':
                n.outputs[0].default_value = float(self.heading)
    for m in bpy.data.materials:
        if m.node_tree:
            m.node_tree.update_tag()


class TerragenWaterMotion(bpy.types.PropertyGroup):
    animate: BoolProperty(name='Animate water', default=False, update=_update,
                          description='Set the waves moving over the frames (off: the still water of Terragen)')
    speed: FloatProperty(name='Speed', default=1.0, min=0.0, soft_max=4.0, update=_update,
                         description='How fast the waves run, times the speed of real deep-water waves of their size')
    heading: FloatProperty(name='Wind heading', default=225.0, soft_min=0.0, soft_max=360.0, update=_update,
                           description='The direction the waves run, degrees (0 east, 90 north)')


class VIEW3D_PT_terragen_water_motion(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Terragen'
    bl_label = 'Moving Water'

    def draw(self, context):
        wa = context.scene.terragen_water_motion
        lay = self.layout
        lay.use_property_split = True
        lay.prop(wa, 'animate')
        col = lay.column(); col.active = wa.animate
        col.prop(wa, 'speed'); col.prop(wa, 'heading')


CLASSES = (TerragenWaterMotion, VIEW3D_PT_terragen_water_motion)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.terragen_water_motion = bpy.props.PointerProperty(type=TerragenWaterMotion)


def unregister():
    del bpy.types.Scene.terragen_water_motion
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
