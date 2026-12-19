"""Join build_animation.py's stills into a video (ffmpeg): each held, then faded into the next, with
its caption.  Stills that look the same as the one before are left out.

    python examples/make_video.py STILLS_DIR OUT.mp4
"""
import glob
import json
import os
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

SRC, OUT = sys.argv[1], sys.argv[2]
FPS = 30
TMP = OUT + '.frames'
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP)

stills = []
for p in sorted(glob.glob(os.path.join(SRC, 'step_*.png'))):
    lab = json.load(open(p[:-4] + '.json'))['label']
    im = np.asarray(Image.open(p).convert('RGB')).astype(np.float32)
    if stills and np.abs(im - stills[-1][1]).mean() < 0.25:
        print('same as the one before, left out:', lab)
        continue
    stills.append((lab, im))
print(len(stills), 'stills')
H, W = stills[0][1].shape[:2]
def _font(names, size):
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


font = _font(['Inter-Medium.otf', '/usr/share/fonts/opentype/inter/Inter-Medium.otf', 'DejaVuSans.ttf'], max(14, H // 28))
small = _font(['Inter-Regular.otf', '/usr/share/fonts/opentype/inter/Inter-Regular.otf', 'DejaVuSans.ttf'], max(11, H // 40))


def timing(lab):
    """(seconds held, seconds of the fade into the next)"""
    if lab.startswith('Heights') or lab.startswith('Flat'):
        return 0.9, 0.7
    if 'all octaves' in lab:
        return 1.0, 0.5
    if lab.startswith('Ground cover'):
        return 0.35, 0.35
    if lab.startswith('Bumps'):
        return 0.45, 0.4
    return 1.6, 0.8


def caption(arr, lab):
    im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im, 'RGBA')
    pad = H // 40
    tw = d.textlength(lab, font=font)
    th = font.size
    d.rectangle([0, H - th - 2 * pad, tw + 2 * pad, H], fill=(0, 0, 0, 120))
    d.text((pad, H - th - pad - th * 0.15), lab, font=font, fill=(255, 255, 255, 255))
    t = 'RetroTerra: building a Terragen landscape'
    d.text((W - d.textlength(t, font=small) - pad, pad * 0.6), t, font=small, fill=(40, 40, 60, 200))
    return im


k = 0


def emit(img):
    global k
    img.save(os.path.join(TMP, '%05d.png' % k), compress_level=1)
    k += 1


for i, (lab, im) in enumerate(stills):
    hold, fade = timing(lab)
    last = i == len(stills) - 1
    for _ in range(int(round((3.0 if last else hold) * FPS))):
        emit(caption(im, lab))
    if last:
        break
    nlab, nim = stills[i + 1]
    nf = int(round(fade * FPS))
    for f in range(1, nf + 1):
        t = f / (nf + 1)
        t = t * t * (3 - 2 * t)
        emit(caption(im * (1 - t) + nim * t, nlab))
print(k, 'frames, %.1f s' % (k / FPS))
subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-framerate', str(FPS), '-i', os.path.join(TMP, '%05d.png'),
                '-c:v', 'libx264', '-preset', 'slow', '-crf', '18', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', OUT],
               check=True)
shutil.rmtree(TMP)
print('wrote', OUT)
