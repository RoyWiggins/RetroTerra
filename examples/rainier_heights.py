"""Mount Rainier's heights from public data: AWS Terrain Tiles (the open "elevation-tiles-prod"
data set, Terrarium encoding), which carry USGS 3DEP heights here.  Zoom 12 tiles, about 26 m apart
at this latitude, are stitched round the summit, bad points (a few hundred spikes) are filled from
their neighbours, and a 2049 x 2049 square (53.5 km across) centred on the summit is kept.

    python examples/rainier_heights.py                  rainier_2049.npy (metres, rows south to north)
    python examples/rainier_heights.py --ter OUT.ter    also a Terragen terrain: 513 points 52.3 m
                                                        apart, the middle 26.8 km (the test scene)

Terragen 0.9 itself opens terrains up to 513 points across (a 1025 one opens but renders nothing),
so the test scene's terrain keeps every other point of the middle of the grid.  Needs numpy and
pillow; the tiles are cached in rainier_tiles/.
"""
import io
import math
import os
import struct
import sys
import urllib.request

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
LAT, LON = 46.8523, -121.7603          # the summit
Z = 12
URL = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/%d/%d/%d.png'


def tile_xy(lat, lon, z):
    n = 2 ** z
    return ((lon + 180.0) / 360.0 * n,
            (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)


def mosaic(r=6):
    cache = os.path.join(HERE, 'rainier_tiles')
    os.makedirs(cache, exist_ok=True)
    cx, cy = tile_xy(LAT, LON, Z)
    x0, y0, n = int(cx) - r, int(cy) - r, 2 * r + 1
    big = np.zeros((n * 256, n * 256))
    for ty in range(y0, y0 + n):
        for tx in range(x0, x0 + n):
            p = os.path.join(cache, '%d_%d_%d.png' % (Z, tx, ty))
            if not os.path.exists(p):
                with urllib.request.urlopen(URL % (Z, tx, ty), timeout=60) as f:
                    data = f.read()
                with open(p, 'wb') as f:
                    f.write(data)
            a = np.asarray(Image.open(p).convert('RGB')).astype(np.float64)
            big[(ty - y0) * 256:(ty - y0 + 1) * 256, (tx - x0) * 256:(tx - x0 + 1) * 256] = \
                a[..., 0] * 256.0 + a[..., 1] + a[..., 2] / 256.0 - 32768.0
    mpp = 40075016.686 * math.cos(math.radians(LAT)) / (256 * 2 ** Z)
    return big, mpp, (cx - x0) * 256.0, (cy - y0) * 256.0


def fill_bad(b, lo=-50.0, hi=4400.0):
    """points outside [lo, hi] metres replaced by the median of their good 5 x 5 neighbours"""
    bad = (b < lo) | (b > hi)
    for _ in range(10):
        if not bad.any():
            break
        pad = np.pad(np.where(bad, np.nan, b), 2, mode='edge')
        stack = np.stack([pad[2 + dy:pad.shape[0] - 2 + dy, 2 + dx:pad.shape[1] - 2 + dx]
                          for dy in range(-2, 3) for dx in range(-2, 3)])
        with np.errstate(all='ignore'):
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')
                med = np.nanmedian(stack, axis=0)
        fix = bad & ~np.isnan(med)
        b[fix] = med[fix]
        bad &= ~fix
    return b


def write_ter(path, h, scale):
    """heights h (metres, rows south to north) as a Terragen .ter"""
    g = h / scale
    n = h.shape[0]
    base = int(round((g.max() + g.min()) / 2))
    hs = int(math.ceil(max(g.max() - base, base - g.min()) * 65536 / 32000))
    raw = np.round((g - base) * 65536 / hs).astype('<i2')
    out = bytearray(b'TERRAGENTERRAIN ')
    out += b'SIZE' + struct.pack('<hh', n - 1, 0)
    out += b'XPTS' + struct.pack('<hh', n, 0)
    out += b'YPTS' + struct.pack('<hh', n, 0)
    out += b'SCAL' + struct.pack('<fff', scale, scale, scale)
    out += b'CRAD' + struct.pack('<f', 6370.0)
    out += b'CRVM' + struct.pack('<I', 0)
    out += b'ALTW' + struct.pack('<hh', hs, base)
    out += raw.tobytes()
    out += b'\0' * (-len(out) % 4)
    out += b'EOF '
    with open(path, 'wb') as f:
        f.write(out)


def main():
    big, mpp, sx, sy = mosaic()
    big = fill_bad(big)
    N = 2049
    r0, c0 = int(round(sy)) - N // 2, int(round(sx)) - N // 2
    h = big[r0:r0 + N, c0:c0 + N][::-1].copy()          # rows south to north
    out = os.path.join(HERE, 'rainier_%d.npy' % N)
    np.save(out, h)
    print('wrote %s: %d points %.3f m apart, %.0f to %.0f m' % (out, N, mpp, h.min(), h.max()))
    if '--ter' in sys.argv:
        ter = sys.argv[sys.argv.index('--ter') + 1]
        a = (N - 1025) // 2
        write_ter(ter, h[a:a + 1025:2, a:a + 1025:2], mpp * 2)
        print('wrote %s: 513 points %.3f m apart' % (ter, mpp * 2))


if __name__ == '__main__':
    main()
