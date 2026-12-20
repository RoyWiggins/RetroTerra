"""Three bright lights in a level equilateral triangle, spinning as they orbit Mount Rainier's summit
at dusk, lighting the snow below and throwing moving shadows off the ridges.  The heights are
rainier_heights.py's (run it first); the ground cover is scene_rainier.py's.

    python examples/scene_rainier_lights.py OUTDIR [W H SAMPLES FRAMES]      854 480 24 120
    ffmpeg -framerate 24 -i OUTDIR/frame_%04d.png -c:v libx264 -crf 18 -pix_fmt yuv420p lights.mp4

The triangle spins three times for each orbit, and the frames make a loop.  FIRST and LAST render
part of the frames; SUN sets the sun's heading and altitude (6 degrees below the horizon),
POWER the lights' strength (watts), AMB the sky's light (times the Sunset preset's, 0.3) and ORBIT, HEIGHT and SIZE the orbit's radius, the lights'
height over the summit and the triangle's radius, in metres.
"""
import math
import os
import sys

ADDON = os.environ.get('TG_ADDON', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, ADDON)
import bpy  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Vector  # noqa: E402

a = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
OUT = a[0] if a else 'lights'
W, H, N, FRAMES = (int(v) for v in (a[1:5] if len(a) >= 5 else (854, 480, 24, 120)))
FIRST = int(os.environ.get('FIRST', 0))
LAST = int(os.environ.get('LAST', FRAMES - 1))
os.makedirs(OUT, exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
HGT = np.load(os.path.join(HERE, 'rainier_2049.npy'))
SCALE = 26.136931455715935
n = HGT.shape[0]
SUM = Vector(((n // 2) * SCALE, (n // 2) * SCALE, float(HGT.max())))
SUN = tuple(float(v) for v in os.environ.get('SUN', '250,-6').split(','))
POWER = float(os.environ.get('POWER', '5e7'))
ORBIT = float(os.environ.get('ORBIT', '1600'))
HEIGHT = float(os.environ.get('HEIGHT', '300'))
SIZE = float(os.environ.get('SIZE', '400'))
CAM = Vector(tuple(float(v) for v in os.environ.get('CAM', '-8000,5500,6600').split(',')))
TZ = float(os.environ.get('TZ', '3900'))
ZOOM = float(os.environ.get('ZOOM', '2.0'))
AMB = float(os.environ.get('AMB', '0.3'))       # the sky's light, times the Sunset preset's: night is darker

bpy.ops.wm.read_factory_settings(use_empty=True)
import addon_utils  # noqa: E402
addon_utils.enable('cycles', default_set=True)
import io_import_terragen  # noqa: E402
io_import_terragen.register()
from io_import_terragen import build, formats, landscape  # noqa: E402

build.PIXEL_FILTER = None
build.PIXEL_BOX = False

terrain = formats.Terrain(n, n, SCALE, HGT.astype(np.float64).ravel())
pre = formats.read_srf(os.path.join(landscape.PRESETS, 'GrassAndSnow2.srf'))
g = SCALE
rock, grass, light, dark, snow = pre
rock.colour = (0.20, 0.19, 0.18)
grass.colour = (0.07, 0.11, 0.05)
grass.alt = (False, True, 0.0, 1900.0 / g, 5.76, 150.0 / g)
dark.coverage = 1.0
dark.alt = (False, True, 0.0, 1450.0 / g, 5.76, 200.0 / g)
dark.colour = (0.035, 0.06, 0.03)
light.alt = (True, False, 1500.0 / g, 0.0, 200.0 / g, 5.76)
snow.alt = (True, False, 1950.0 / g, 0.0, 250.0 / g, 5.76)
snow.slope = (False, True, 0.0, 0.95, 0.0, 0.3)

atmos = formats.read_chunks(os.path.join(landscape.PRESETS, 'Sunset.atm'))
atmos['ATLI']['BGLI']['BRSC'] *= AMB
world = landscape.landscape_world(SUN, None, SCALE)
wl = world.setdefault('WLDG', {})
cam = SUM + CAM
for k, v in zip(('CAMX', 'CAMY', 'CAMZ'), (cam.x, cam.y, CAM.z)):
    wl[k] = v / SCALE
for k, v in zip(('TARX', 'TARY', 'TARZ'), (SUM.x, SUM.y, TZ)):
    wl[k] = v / SCALE
wl['ZOOM'] = ZOOM
wl['IMWI'], wl['IMHI'] = W, H
wl['CLAC'] = 0
made = build.import_scene(bpy.context, terrain, [rock, grass, light, dark, snow], world, atmos, name='Rainier',
                          water='OFF', clouds='OFF')
coll = made['terrain'].users_collection[0]

# the lights: a point lamp in each corner, and a small glowing ball the camera sees there
COLOUR = (1.0, 0.86, 0.66)
glow = bpy.data.materials.new('light glow')
glow.use_nodes = True
nt = glow.node_tree
nt.nodes.clear()
em = nt.nodes.new('ShaderNodeEmission')
em.inputs['Color'].default_value = (*COLOUR, 1.0)
em.inputs['Strength'].default_value = 200.0
out = nt.nodes.new('ShaderNodeOutputMaterial')
nt.links.new(em.outputs[0], out.inputs['Surface'])
lamps, balls = [], []
for i in range(3):
    ld = bpy.data.lights.new('orbit light %d' % i, 'POINT')
    ld.energy = POWER
    ld.color = COLOUR
    ld.shadow_soft_size = 12.0
    lo = bpy.data.objects.new(ld.name, ld)
    coll.objects.link(lo)
    lamps.append(lo)
    me = bpy.data.meshes.new('orbit ball %d' % i)
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=30.0)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(glow)
    bo = bpy.data.objects.new(me.name, me)
    bo.visible_shadow = False
    bo.visible_diffuse = False
    bo.visible_glossy = False
    bo.visible_transmission = False
    bo.visible_volume_scatter = False
    coll.objects.link(bo)
    balls.append(bo)


def place(f):
    t = f / FRAMES
    orb = 2.0 * math.pi * t
    spin = 3.0 * orb
    c = SUM + Vector((ORBIT * math.cos(orb), ORBIT * math.sin(orb), HEIGHT))
    for i in range(3):
        a_ = spin + 2.0 * math.pi * i / 3.0
        p = c + Vector((SIZE * math.cos(a_), SIZE * math.sin(a_), 0.0))
        lamps[i].location = p
        balls[i].location = p


sc = bpy.context.scene
sc.render.engine = 'CYCLES'
sc.cycles.device = 'CPU'
sc.cycles.samples = N
sc.cycles.use_adaptive_sampling = True
sc.cycles.use_denoising = True
try:
    sc.cycles.pixel_filter_type = 'BLACKMAN_HARRIS'
    sc.cycles.filter_width = 1.5
except Exception:
    pass
sc.render.resolution_x, sc.render.resolution_y = W, H
sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = 'PNG'
if hasattr(sc.render, 'compositor_device'):
    sc.render.compositor_device = 'CPU'
for f in range(FIRST, LAST + 1):
    place(f)
    sc.render.filepath = os.path.join(os.path.abspath(OUT), 'frame_%04d.png' % f)
    bpy.ops.render.render(write_still=True)
    print('RENDERED', f, flush=True)
