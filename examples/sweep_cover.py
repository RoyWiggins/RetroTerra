"""Renders the frames of an animation that sweeps the ground cover's settings, one at a time, on a
landscape built once (seed 9, GrassAndSnow2, the Clear atmosphere, seen from above a corner): the
snow line's height and its fuzz, how steep snow and grass may lie, how much dark grass there is,
and how sharp-edged the light grass patches are.  These settings are the ground cover panel's
live ones (cover.py), so each frame only changes values in the land's material.

    python examples/sweep_cover.py OUTDIR W H SAMPLES [FRAMES_PER_SWEEP]
    python examples/make_video.py OUTDIR sweep.mp4 --plain 16

Each frame is OUTDIR/step_NNNN.png with its caption in step_NNNN.json.  SWEEPS=0,2 renders only
those sweeps.
"""
import json
import math
import os
import sys

ADDON = os.environ.get('TG_ADDON', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, ADDON)
import bpy  # noqa: E402

a = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
OUT = a[0]
W, H, N = int(a[1]), int(a[2]), int(a[3])
PER = int(a[4]) if len(a) > 4 else 48
os.makedirs(OUT, exist_ok=True)

SEED, SIZE, SCALE = 9, 257, 30.0
SUN = (235.0, 28.0)
WATER = -300.0
CAM = (-3000.0, -2600.0, 6500.0)
TAR = (2900.0, 2600.0, 0.0)
ZOOM = 1.4

# (layer, setting, caption, unit, start, middle[, held]): each sweep runs start -> middle -> start,
# with held's settings ({(layer, setting): value}) kept for its length
LESS_SNOW = {(4, 'alt_min'): -6.0}       # the grass sweeps: snow on the high ground only, so the grass shows
SWEEPS = [
    (4, 'alt_min', 'Snow: lowest height', 'grid points', -30.0, 20.0),
    (4, 'alt_fuzz_min', 'Snow: fuzz below its lowest height', 'grid points', 31.36, 0.5),
    (4, 'slope_max', 'Snow: steepest slope', 'rise over run', 1.327, 0.15),
    (1, 'slope_max', 'Grass: steepest slope', 'rise over run', 1.963, 0.1, LESS_SNOW),
    (3, 'coverage', 'Dark grass: coverage', '', 0.4, 1.0, LESS_SNOW),
    (2, 'variation', 'Light grass: variation', '', 1.0, 6.0, LESS_SNOW),
]

bpy.ops.wm.read_factory_settings(use_empty=True)
import addon_utils  # noqa: E402
addon_utils.enable('cycles', default_set=True)
import io_import_terragen  # noqa: E402
io_import_terragen.register()
from io_import_terragen import build, cover  # noqa: E402

build.PIXEL_FILTER = None
build.PIXEL_BOX = False
sc = bpy.context.scene
bpy.ops.terragen.cover_load(preset='GrassAndSnow2.srf')
from io_import_terragen import formats, landscape  # noqa: E402
terrain = landscape.landscape_terrain(SIZE, SEED, landscape.generate.Settings(), SCALE)
atmos = formats.read_chunks(os.path.join(landscape.PRESETS, 'Clear_average.atm'))
world = landscape.landscape_world(SUN, WATER, SCALE)
wl = world.setdefault('WLDG', {})
for kk, v in zip(('CAMX', 'CAMY', 'CAMZ'), CAM):
    wl[kk] = v / SCALE
for kk, v in zip(('TARX', 'TARY', 'TARZ'), TAR):
    wl[kk] = v / SCALE
wl['ZOOM'] = ZOOM
wl['IMWI'], wl['IMHI'] = W, H
made = build.import_scene(bpy.context, terrain, cover.layers_from_scene(sc), world, atmos, name='Sweep', water='ON')
cover.mark_custom(made)
sc.render.engine = 'CYCLES'
sc.cycles.device = 'CPU'
sc.cycles.samples = N
sc.cycles.use_adaptive_sampling = True
sc.cycles.use_denoising = True
sc.cycles.seed = 0
sc.render.resolution_x, sc.render.resolution_y = W, H
sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = 'PNG'
if hasattr(sc.render, 'compositor_device'):
    sc.render.compositor_device = 'CPU'

only = os.environ.get('SWEEPS')
only = {int(v) for v in only.split(',')} if only else None
k = 0
for si, (layer, key, cap, unit, v0, v1, *rest) in enumerate(SWEEPS):
    c = sc.terragen_cover[layer]
    held = rest[0] if rest else {}
    before = {(li, kk): getattr(sc.terragen_cover[li], kk) for li, kk in held}
    if only is None or si in only:
        for (li, kk), v in held.items():
            setattr(sc.terragen_cover[li], kk, v)
    for f in range(PER):
        t = f / PER
        e = 0.5 - 0.5 * math.cos(2.0 * math.pi * t)       # 0 -> 1 -> 0, eased
        v = v0 + (v1 - v0) * e
        if only is None or si in only:
            setattr(c, key, v)                            # the panel's own update sets the material
            path = os.path.join(OUT, 'step_%04d.png' % k)
            sc.render.filepath = path
            bpy.ops.render.render(write_still=True)
            lab = '%s %.2f%s' % (cap, v, (' ' + unit) if unit else '')
            with open(os.path.join(OUT, 'step_%04d.json' % k), 'w') as fh:
                json.dump({'label': lab, 'topic': cap}, fh)
            print('RENDERED', k, lab, flush=True)
        k += 1
    setattr(c, key, v0)
    for (li, kk), v in before.items():
        setattr(sc.terragen_cover[li], kk, v)
