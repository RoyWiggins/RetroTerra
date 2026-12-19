"""Mount Rainier from the northwest at 2,700 m: USGS heights (see rainier_heights.py, 2049 points
26 m apart), a ground cover of rock, forest, meadow and snow made from GrassAndSnow2's layers, and
Terragen's Standard atmosphere, without clouds.

    python examples/rainier_heights.py                 (once: fetches the heights)
    python examples/scene_rainier.py OUT.png [W H SAMPLES]      the README's: 1920 1080 64

CAM (metres from the summit), TZ (the height looked at), ZOOM, SUN and ATM change the view.
"""
import copy
import os
import sys

ADDON = os.environ.get('TG_ADDON', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, ADDON)
import bpy  # noqa: E402
import numpy as np  # noqa: E402

a = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
OUT = a[0] if a else 'rainier.png'
W, H, N = (int(v) for v in (a[1:4] if len(a) >= 4 else (1920, 1080, 64)))
HERE = os.path.dirname(os.path.abspath(__file__))
HGT = np.load(os.path.join(HERE, os.environ.get('HGT', 'rainier_2049.npy')))
SCALE = float(os.environ.get('SCALE', '26.136931455715935'))
n = HGT.shape[0]
SUM = ((n // 2) * SCALE, (n // 2) * SCALE, float(HGT.max()))
CAM = tuple(float(v) for v in os.environ.get('CAM', '-15000,9000,2700').split(','))     # from the summit, metres
TZ = float(os.environ.get('TZ', '2700'))
ZOOM = float(os.environ.get('ZOOM', '2.1'))
SUN = tuple(float(v) for v in os.environ.get('SUN', '225,22').split(','))
ATM = os.environ.get('ATM', 'Standard_average.atm')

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
# grass (meadow) up to about 1900 m, off steep ground (the preset's slope limit)
grass.alt = (False, True, 0.0, 1900.0 / g, 5.76, 150.0 / g)
# forest: the dark grass, thick below about 1500 m
dark.coverage = 1.0
dark.alt = (False, True, 0.0, 1450.0 / g, 5.76, 200.0 / g)
dark.colour = (0.035, 0.06, 0.03)
# light meadow patches higher up
light.alt = (True, False, 1500.0 / g, 0.0, 200.0 / g, 5.76)
# snow and ice from about 1900 m, off the steepest rock
snow.alt = (True, False, 1950.0 / g, 0.0, 250.0 / g, 5.76)
snow.slope = (False, True, 0.0, float(os.environ.get('SNOWSLOPE', '0.95')), 0.0, 0.3)
layers = [rock, grass, light, dark, snow]

atmos = formats.read_chunks(os.path.join(landscape.PRESETS, ATM))
world = landscape.landscape_world(SUN, None, SCALE)
wl = world.setdefault('WLDG', {})
cam = (SUM[0] + CAM[0], SUM[1] + CAM[1], CAM[2])
for k, v in zip(('CAMX', 'CAMY', 'CAMZ'), cam):
    wl[k] = v / SCALE
for k, v in zip(('TARX', 'TARY', 'TARZ'), (SUM[0], SUM[1], TZ)):
    wl[k] = v / SCALE
wl['ZOOM'] = ZOOM
wl['IMWI'], wl['IMHI'] = W, H
wl['CLAC'] = 0
build.import_scene(bpy.context, terrain, layers, world, atmos, name='Rainier', water='OFF', clouds='OFF')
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
sc.render.filepath = os.path.abspath(OUT)
bpy.ops.render.render(write_still=True)
print('wrote', OUT)
