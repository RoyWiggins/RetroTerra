"""Import a Terragen scene with the add-on and render it, without Blender's window.

    blender --background --factory-startup --python blender_smoke.py -- SCENE.ter|SCENE.tgw OUT.png [W H SAMPLES]
or, with the bpy module from PyPI (pip install bpy):
    python blender_smoke.py SCENE.ter|SCENE.tgw OUT.png [W H SAMPLES]

Prints what was made, and the spread of Blender's fBm noise (the FBM_SD constant in build.py).
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
scene_file, out_png = argv[0], argv[1]
W, H, SAMPLES = (int(v) for v in (argv[2:5] if len(argv) >= 5 else (320, 240, 16)))

bpy.ops.wm.read_factory_settings(use_empty=True)
import addon_utils  # noqa: E402
addon_utils.enable('cycles', default_set=True)
import io_import_terragen  # noqa: E402
io_import_terragen.register()

# extra import options as JSON, e.g. TG_OPTS='{"haze": false}'; TG_BUILD overrides build.py's
# fitted constants for a trial, e.g. TG_BUILD='{"CLOUD_SUN": 1.2}'
import json  # noqa: E402
for k, v in json.loads(os.environ.get('TG_BUILD', '{}')).items():
    setattr(io_import_terragen.build, k, v)
res = bpy.ops.import_scene.terragen(filepath=os.path.abspath(scene_file), **json.loads(os.environ.get('TG_OPTS', '{}')))
print('import:', res)
scene = bpy.context.scene
for ob in scene.collection.children[0].objects:
    extra = ''
    if ob.type == 'MESH':
        extra = '%d verts, %d faces, materials %s' % (len(ob.data.vertices), len(ob.data.polygons),
                                                      [m.name for m in ob.data.materials])
    print(' ', ob.type, ob.name, tuple(round(v, 1) for v in ob.location), extra)
mat = bpy.data.materials.get(os.path.splitext(os.path.basename(scene_file))[0] + ' surface')
if mat:
    print('  layers:', list(mat['terragen_layers']), 'nodes:', len(mat.node_tree.nodes))
print('  camera', scene.camera and tuple(round(v, 1) for v in scene.camera.location),
      'lens angle %.1f deg' % (scene.camera.data.angle * 57.2958) if scene.camera else '')
print('  render %dx%d, exposure %.2f, view %s' % (scene.render.resolution_x, scene.render.resolution_y,
                                                  scene.view_settings.exposure, scene.view_settings.view_transform))

scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = SAMPLES
scene.cycles.use_denoising = False
if hasattr(scene.render, 'compositor_device'):
    scene.render.compositor_device = 'CPU'     # no GPU here
for k, v in json.loads(os.environ.get('TG_CYCLES', '{}')).items():
    setattr(scene.cycles, k, v)
# the scores compare with the engine's render at the world's own width, rendered bigger and shrunk
scene.terragen_detail = os.environ.get('TG_DETAIL', 'WORLD')
scene.render.resolution_x, scene.render.resolution_y = W, H
scene.render.filepath = os.path.abspath(out_png)
scene.render.image_settings.file_format = 'PNG'
bpy.ops.render.render(write_still=True)
print('wrote', out_png)
