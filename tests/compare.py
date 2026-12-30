"""Render the test scenes in Blender and score each against the Terragen engine's own render with
NVIDIA's FLIP (lower is closer; pip install flip-evaluator pillow numpy, plus bpy or Blender).

    python tests/compare.py TAG [VIEW ...]          the views in scenes/views.txt if none given
    python tests/compare.py TAG --closeups          the close-up set in scenes/closeups.txt
    python tests/compare.py TAG --effects           the water effects, in scenes/effects.txt

Each scene is in tests/scenes/VIEW: VIEW.ter and VIEW.tgw (the terrain and the world file), the
surface map and atmosphere it uses, and engine.png, the engine's 640 x 480 render of it.  (The
water effects' are 320 x 240, by the engine with the WaterWorks plugin; the add-on's foam falls in
other places, so they score higher than they look.)  Blender
renders at RW x RH (4 W x 4 H unless set) with SPP samples (2), through blender_smoke.py, and is
shrunk to W x H (320 x 240 by default) as the engine's render is (Lanczos) to score.  With MASK=1 the area the engine
leaves black past the terrain's edge is left out of the score.

Writes to OUT (tests/out by default): VIEW/blender_TAG.png, VIEW/panel_TAG.png (engine, Blender,
FLIP's error map), stack_TAG.png (all panels) and scores.json (every tag's scores), and prints each
view's FLIP and the mean.  PY sets the Python (or Blender) that renders: the one running this by
default; for Blender itself, PY="blender --background --factory-startup --python" works too.
"""
import json
import os
import shlex
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw

import flip_evaluator as flip

HERE = os.path.dirname(os.path.abspath(__file__))
SCENES = os.path.join(HERE, 'scenes')
SMOKE = os.path.join(HERE, 'blender_smoke.py')
OUT = os.environ.get('OUT', os.path.join(HERE, 'out'))
PY = shlex.split(os.environ.get('PY', shlex.quote(sys.executable)))
W, H, SPP = int(os.environ.get('W', 320)), int(os.environ.get('H', 240)), os.environ.get('SPP', '2')
# the size Blender renders at before it is shrunk to W x H like the engine's: four times across by
# default, twice the engine's own 640 x 480, where the add-on samples each pixel at one point and
# tones it alone, as the engine does.  Rendered at W x H instead, each pixel's snow and grass are
# averaged before the tone curve, which comes out brighter (t2a's near slope 3 levels, cu4 8).
RW, RH = int(os.environ.get('RW', 4 * W)), int(os.environ.get('RH', 4 * H))


def listed(name):
    with open(os.path.join(SCENES, name)) as f:
        return [v.strip() for v in f if v.strip()]


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    tag, rest = sys.argv[1], sys.argv[2:]
    names = listed(rest[0][2:] + '.txt') if rest in (['--closeups'], ['--effects']) else rest or listed('views.txt')
    scores = {}
    for n in names:
        src, d = os.path.join(SCENES, n), os.path.join(OUT, n)
        os.makedirs(d, exist_ok=True)
        out = os.path.join(d, 'blender_%s.png' % tag)
        cmd = (PY + [SMOKE, '--'] if 'blender' in os.path.basename(PY[0]) else PY + [SMOKE])
        r = subprocess.run(cmd + [os.path.join(src, n + '.tgw'), out, str(RW), str(RH), SPP],
                           capture_output=True, text=True)
        if r.returncode or not os.path.exists(out):
            print(n, 'FAILED', r.stdout[-800:], r.stderr[-1500:])
            continue
        if (RW, RH) != (W, H):
            Image.open(out).convert('RGB').resize((W, H), Image.LANCZOS).save(out)
        eng = Image.open(os.path.join(src, 'engine.png')).convert('RGB').resize((W, H), Image.LANCZOS)
        ref = os.path.join(d, 'engine_%d.png' % W)
        eng.save(ref)
        if os.environ.get('MASK'):
            # the engine draws nothing past the terrain's edge (black): score the rest only
            e = np.asarray(eng).astype(int)
            b = np.asarray(Image.open(out).convert('RGB')).copy()
            m = e.max(-1) < 4
            b[m] = e[m]
            out = os.path.join(d, 'blender_%s_m.png' % tag)
            Image.fromarray(b.astype(np.uint8)).save(out)
        err, mean, _ = flip.evaluate(ref, out, 'LDR')
        scores[n] = mean
        heat = Image.fromarray((np.clip(err, 0, 1) * 255).astype(np.uint8)).convert('RGB')
        p = Image.new('RGB', (W * 3, H + 20), (30, 30, 30))
        for i, (im, lab) in enumerate([(eng, 'engine'), (Image.open(out).convert('RGB'), 'blender ' + tag),
                                       (heat, 'FLIP %.3f' % mean)]):
            p.paste(im, (i * W, 20))
            ImageDraw.Draw(p).text((i * W + 6, 4), '%s: %s' % (n, lab), fill=(255, 255, 255))
        p.save(os.path.join(d, 'panel_%s.png' % tag))
        print(n, 'FLIP %.4f' % mean, flush=True)
    if not scores:
        return
    print('MEAN', tag, '%.4f' % (sum(scores.values()) / len(scores)))
    sp = os.path.join(OUT, 'scores.json')
    hist = json.load(open(sp)) if os.path.exists(sp) else {}
    hist.setdefault(tag, {}).update(scores)
    with open(sp, 'w') as f:
        json.dump(hist, f, indent=1)
    ims = [Image.open(os.path.join(OUT, n, 'panel_%s.png' % tag)) for n in scores]
    s = Image.new('RGB', (ims[0].width, sum(i.height for i in ims)))
    y = 0
    for i in ims:
        s.paste(i, (0, y))
        y += i.height
    s.save(os.path.join(OUT, 'stack_%s.png' % tag))


if __name__ == '__main__':
    main()
