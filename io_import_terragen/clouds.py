"""Terragen 0.9's cloud layer, as the engine makes it (no Blender needed here).

The engine's clouds are one thin layer: a grid of signed bytes, made by midpoint displacement
from the atmosphere's seed (GenerateCloudLayer and GenerateCloudStrip, 0x1001cc30 and
0x1001ca60 in Terragen.dll), laid over the ground centred on the terrain and curved down with
the planet.  `generate` repeats the engine's steps and its C library's rand() exactly, so the
pattern is the engine's to the byte.  How the layer is drawn is in build.build_clouds."""

import math

CELLS = 512          # the driver's ConsCloudLayer(0, 512, ...): the grid is 513 x 513 bytes
NOISE_K = 0.3546099364757538   # small-scale noise amplitude per unit of the last displacement


def _wrap(v):
    """A C signed char: what the engine stores."""
    return ((v + 128) & 255) - 128


def generate(seed, persistence, feature, n=CELLS):
    """The cloud grid, row-major from the south ((n + 1)^2 ints, -128..127), and the amplitude
    of the small-scale noise the engine adds on top (the layer's field at +0x14)."""
    st = seed & 0xffffffff
    W = n + 1
    D = [0] * (W * W)
    amp = 128.0
    last = amp
    inv = 1.0 / 32767.0
    # the engine scales rand() by a float 1/32767 and works in floats; doubles agree here
    K = int(math.log(n) / math.log(2) + 0.1) + feature
    while K >= 1:
        step = int(2 ** K + 0.1)
        h = step // 2
        for y in range(0, n, step):
            r0, r1, r2 = y * W, (y + h) * W, (y + step) * W
            for x in range(0, n - step + 1, step):
                a, b, c, d = D[r0 + x], D[r0 + x + step], D[r2 + x], D[r2 + x + step]
                vals = (a + b, a + c, a + b + c + d, b + d)
                out = []
                for i, s in enumerate(vals):
                    st = (st * 214013 + 2531011) & 0xffffffff
                    rnd = (st >> 16) & 0x7fff
                    noise = int((rnd * inv - 0.5) * amp)
                    avg = int(s / 4) if i == 2 else int(s / 2)       # C truncates toward zero
                    out.append(_wrap(noise + avg))
                D[r0 + x + h], D[r1 + x], D[r1 + x + h], D[r1 + x + step] = out
        last = amp
        amp /= 2 ** (1.0 - persistence)
        K -= 1
    return D, last * NOISE_K


def settings(cldl):
    """The CLDL group of an atmosphere as the engine reads it, with Standard_average's values
    for anything missing.  Lengths are in grid units."""
    c = cldl or {}

    def f(tag, default):
        v = c.get(tag)
        return float(v) if isinstance(v, (int, float)) and v == v else default

    def i(tag, default):
        v = c.get(tag)
        return int(v) if isinstance(v, int) else default
    return {
        'size': f('CSIZ', 4096.0),          # the layer's width
        'altitude': f('ALT ', 64.0),
        'depth': f('DEPT', 4.0),
        'contrast': f('CONT', 6.0),
        'bias': int(round(f('BIAS', -10.0))),   # the engine keeps it as an int
        'persistence': f('GPRS', 0.32),
        'feature': i('GFSZ', -3),
        'seed': i('GSED', 8838),
    }


def planet_radius(terrain_w):
    """The radius the clouds curve down with: 32 times the terrain's size (0x1002b8e2)."""
    return 32.0 * (terrain_w - 1)
