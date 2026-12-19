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


# ---------------------------------------------------------------- the engine's cloud shader
# How the engine shades its flat layer (CloudShade, 0x1001d430, with CloudDensity 0x1001cd40,
# CloudMarch 0x1001d020 and its noise sums 0x10020b00 / 0x10020d30), as numpy, to check the
# Blender nodes against; build.build_clouds draws the same with nodes.

def turbulence(x, y, lim):
    """The engine's turbulence (0x10020b00): (|noise2(f p)| - 0.225) / sqrt(f) for f = 1, 1.7,
    1.7^2 ... while f <= lim (lim may be an array)."""
    import numpy as np
    try:
        from . import generate
    except ImportError:             # loaded on its own, as the tests do
        import generate
    F32 = np.float32
    x, y = np.asarray(x, np.float64), np.asarray(y, np.float64)
    lim = np.broadcast_to(np.asarray(lim, np.float64), x.shape)
    tot = np.zeros(x.shape)
    f = F32(1.0)
    for _ in range(40):
        on = float(f) <= lim
        if not on.any():
            break
        n = generate.noise2((float(f) * x).astype(F32), (float(f) * y).astype(F32))
        tot += on * (np.abs(n) - float(F32(0.225))) / math.sqrt(float(f))
        f = F32(float(f) * float(F32(1.7)))
    return tot


_TURB_MEAN = {}


def turbulence_mean(lim):
    """The mean of turbulence(x, y, lim) over the plane (a fixed grid of points)."""
    import numpy as np
    if lim not in _TURB_MEAN:
        g = (np.arange(256) + 0.37) * (97.0 / 256.0)
        x, y = np.meshgrid(g, g * 1.13 + 5.1)
        _TURB_MEAN[lim] = float(turbulence(x.ravel(), y.ravel(), lim).mean())
    return _TURB_MEAN[lim]


def grid_value(D, x, y, n=CELLS):
    """The pattern at cell coordinates (x, y), linear over each cell's two triangles."""
    import numpy as np
    G = np.asarray(D, np.float64).reshape(n + 1, n + 1)
    x, y = np.asarray(x, np.float64), np.asarray(y, np.float64)
    i = np.clip(np.floor(x).astype(int), 0, n - 1)
    j = np.clip(np.floor(y).astype(int), 0, n - 1)
    fx, fy = x - i, y - j
    d00, d10, d01, d11 = G[j, i], G[j, i + 1], G[j + 1, i], G[j + 1, i + 1]
    lo = d00 + (d10 - d00) * fx + (d01 - d00) * fy
    hi = d11 + (d01 - d11) * (1 - fx) + (d10 - d11) * (1 - fy)
    return np.where(fx + fy > 1, hi, lo)


def density(D, small, x, y, lim):
    """CloudDensity (0x1001cd40): the pattern plus small times turbulence(2 x, 2 y, lim)."""
    return grid_value(D, x, y) + small * turbulence(2 * x, 2 * y, lim)


def sun_march(D, small, c, x, y, view, sun, cell):
    """CloudMarch's flat-layer branch (0x1001d020): the sum, from depth z0 = -view.z / cell
    (within half the layer's depth) up to the top of the layer in steps of sun.z / 8, of
    density(.., 8) + bias at points stepping (sun - view).xy / 8 cells sideways (at most 128,
    stopping at the grid's edge), times contrast / 8, at least 0."""
    import numpy as np
    x, y = np.array(x, np.float64), np.array(y, np.float64)
    vx, vy, vz = (np.asarray(v, np.float64) for v in view)
    half = c['depth'] / 2.0
    z = np.clip(-vz / cell, -half, half)
    x = x + vx / vz * z
    y = y + vy / vz * z
    dx, dy, dz = (sun[0] - vx) / 8.0, (sun[1] - vy) / 8.0, sun[2] / 8.0
    tot = np.zeros(x.shape)
    alive = z < half
    for _ in range(128):
        alive &= (x >= 0) & (y >= 0) & (x < CELLS) & (y < CELLS)
        if not alive.any():
            break
        d = density(D, small, np.clip(x, 0, CELLS - 1e-3), np.clip(y, 0, CELLS - 1e-3), 8.0) + c['bias']
        tot += np.where(alive, d, 0.0)
        x, y, z = x + dx, y + dy, z + dz
        alive &= z < half
    return np.maximum(tot * c['contrast'] / 8.0, 0.0)
