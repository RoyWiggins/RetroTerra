"""Terragen 0.9's terrain generators, ported from Terragen.dll so that the same seed and settings
give the same heights as the engine.

The engine draws its random numbers from the C library's rand() (Microsoft's: a linear
congruential generator), so a seed here is the value given to srand() before generating.  It
works in double precision and stores each height as a 32-bit float, as below.  Heights are in
grid units (multiply by the terrain's scale for metres).

  noise_generate     Terrain_NoiseGenerate (0x10031610): "subdivide and displace", Terragen's
                     default method, with its canyon and glacier passes part way down
  canyonise          Terrain_Canyonise (0x100315d0, 0x10031420)
  glaciate           Terrain_Glaciate (0x10031590, 0x100312f0)
  perlin_generate    Terrain_PerlinGenerate (0x10031af0) and Terrain_MultiPerlinGenerate
                     (0x10031c60): sums of Ken Perlin's noise, plain or ridged, from the engine's
                     own gradient tables (0x10021160, built after srand(0), so no seed changes them)

The terrain's size is in cells (the .ter file's SIZE, one less than its points across).  Subdivide
and displace wraps at that size, so its terrain tiles; the Perlin methods don't.
"""
import math

import numpy as np

F32 = np.float32
THIRD_TWELFTH = float(F32(1.0 / 12.0))      # 0x1003c824, as a float
RAND_SCALE = float(F32(1.0 / 32767.0))      # 0x1003c644


class Rand:
    """The C library's rand() as Terragen.dll's (msvcrt) has it."""

    def __init__(self, seed=1):
        self.state = seed & 0xffffffff

    def take(self, n):
        out = np.empty(n, dtype=np.int64)
        s = self.state
        for k in range(n):
            s = (s * 214013 + 2531011) & 0xffffffff
            out[k] = (s >> 16) & 0x7fff
        self.state = s
        return out


class Settings:
    """The Generate Terrain window's settings, with Terragen's defaults."""

    def __init__(self, realism=0.7, smoothing=0.5, glaciation=1.82, canyonism=1.49, size=-2,
                 origin=(0.0, 0.0), method=0, post=True):
        self.realism = realism
        self.smoothing = smoothing
        self.glaciation = glaciation
        self.canyonism = canyonism
        self.size = size                # size of features: -2 by default
        self.origin = origin            # the Perlin methods' origin
        self.method = method            # 0 subdivide and displace, 1/3 Perlin, 2/4 multi-Perlin
        self.post = post                # the canyon and glacier passes


def _ftol(x):
    return int(x)                       # truncation, as the C runtime's _ftol


def _minmax(H, step):
    g = H[::step, ::step]
    return F32(g.min()), F32(g.max())


def glaciate(H, power, step=1):
    """Raise each height's share of the range to a power (0x100312f0)."""
    power = float(F32(power))
    if power == 1.0:
        return H
    lo, hi = _minmax(H, step)
    rng = F32(float(hi) - float(lo))
    if not float(rng) > 0.0:
        return H
    g = H[::step, ::step].astype(np.float64)
    t = (g - float(lo)) / float(rng)
    H[::step, ::step] = (np.power(t, power) * float(rng) + float(lo)).astype(F32)
    return H


def canyonise(H, power, step=1):
    """The same over each half of the range, mirrored about the middle (0x10031420)."""
    power = float(F32(power))
    if power == 1.0:
        return H
    lo, hi = _minmax(H, step)
    half = F32((float(hi) - float(lo)) * 0.5)
    if not float(half) > 0.0:
        return H
    g = H[::step, ::step].astype(np.float64)
    td = (g - float(lo)) / float(half)
    t = td.astype(F32).astype(np.float64)
    low = td < 1.0
    r = np.where(low, np.power(np.where(low, t, 1.0), power),
                 2.0 - np.power(np.where(low, 1.0, 2.0 - t), power))
    H[::step, ::step] = (r * float(half) + float(lo)).astype(F32)
    return H


def noise_generate(n, seed, s=None, heights=None):
    """Terrain_NoiseGenerate on an n x n terrain (n points across, n - 1 a power of two)."""
    s = s or Settings()
    W = n
    dim = n - 1
    H = np.zeros((n, n), dtype=F32) if heights is None else heights.astype(F32).copy()
    R = Rand(seed)
    sm = float(F32(float(F32(s.smoothing)) * THIRD_TWELFTH))
    flag = 1 if s.post else 0
    top = _ftol(math.log(dim + 0.1) / math.log(2.0) + 0.01) + s.size
    lim = max(top - 2, 1)
    for L in range(top, 0, -1):
        st = _ftol(math.pow(2.0, L))
        hf = st // 2
        f38 = float(F32(math.pow(2.0, L + 0.5)))
        f30 = float(F32(math.pow(2.0, L - 1)))
        rf = 0.0 if (L == top and flag) else float(F32(math.sqrt(float(F32(s.realism)))))
        f48 = float(F32(1.0 - rf))
        js = np.arange(0, dim, st)
        is_ = np.arange(0, dim, st)
        nj, ni = len(js), len(is_)
        if nj and ni:
            J, I = np.meshgrid(js, is_, indexing='ij')
            jm = np.where(J == 0, dim - st, J - st)
            jp = np.where(J == dim - st, st, J + 2 * st)
            im = np.where(I == 0, dim - st, I - st)
            ip = np.where(I == dim - st, st, I + 2 * st)
            g = lambda y, x: H[y, x].astype(np.float64)
            a, b, c, d = g(J, I), g(J, I + st), g(J + st, I), g(J + st, I + st)
            e1 = ((a - g(J, im)) * sm + (b + a) * 0.5 + (b - g(J, ip)) * sm).astype(F32)
            e2 = ((a - g(jm, I)) * sm + (c + a) * 0.5 + (c - g(jp, I)) * sm).astype(F32)
            r = R.take(4 * nj * ni).reshape(nj, ni, 4)
            diag = (r[..., 0] % 2) != 0
            Dd = (d - a).astype(F32)
            Da = (c - b).astype(F32)
            e3d = (a - g(jm, im)) * sm + (d + a) * 0.5 + (d - g(jp, ip)) * sm
            e3a = (b - g(jm, ip)) * sm + (c + b) * 0.5 + (c - g(jp, im)) * sm
            e3 = np.where(diag, e3d, e3a).astype(F32)
            D = np.where(diag, Dd, Da).astype(np.float64)

            def disp(k, span, base):
                u = r[..., k].astype(np.float64) * RAND_SCALE - 0.5
                t = np.abs(span) / f38 * rf + f48
                return (u * t * f30 + base.astype(np.float64)).astype(F32)

            H[J, I + hf] = disp(1, b - a, e1)
            H[J + hf, I] = disp(2, c - a, e2)
            H[J + hf, I + hf] = disp(3, D, e3)
            # the far column and row repeat the first, so the terrain tiles
            H[js + hf, dim] = H[js + hf, 0]
            if js[-1] + st == dim:
                H[dim, is_ + hf] = H[0, is_ + hf]
        if L == lim and flag:
            canyonise(H, s.canyonism, hf)
            glaciate(H, s.glaciation, hf)
    return H


_TABLES = None


def perlin_tables():
    """The engine's noise tables (0x10021160): its permutation and 2D gradients, as built the
    first time it needs noise, after srand(0).  Its 3D gradients (the water's) are kept in
    _G3."""
    global _TABLES, _G3
    if _TABLES is not None:
        return _TABLES
    R = Rand(0)
    B = 256
    p = np.zeros(B + B + 2, dtype=np.int64)
    g2 = np.zeros((B + B + 2, 2), dtype=F32)
    g3 = np.zeros((B + B + 2, 3), dtype=F32)
    nxt = lambda: (int(R.take(1)[0]) % 512 - 256) * 0.00390625
    for i in range(B):
        p[i] = i
        nxt()                                       # g1
        x, y = F32(nxt()), F32(nxt())
        inv = 1.0 / math.sqrt(float(x) * float(x) + float(y) * float(y))
        g2[i] = (F32(inv * float(x)), F32(inv * float(y)))
        v = [F32(nxt()) for _ in range(3)]
        inv = 1.0 / math.sqrt(sum(float(a) * float(a) for a in v))
        g3[i] = [F32(inv * float(a)) for a in v]
        for _ in range(4):                          # g4, not used
            nxt()
    for i in range(B - 1, 0, -1):
        j = int(R.take(1)[0]) % 256
        p[i], p[j] = p[j], p[i]
    p[B:] = p[:B + 2]
    g2[B:] = g2[:B + 2]
    g3[B:] = g3[:B + 2]
    _TABLES = (p, g2.astype(np.float64))
    _G3 = g3.astype(np.float64)
    return _TABLES


_G3 = None


def perlin3(x, y, z):
    """Perlin's 3D noise as the engine has it (0x10020e80); its gradient takes one more turn
    through the permutation than Perlin's: g3[p[p[p[bx] + by] + bz]]."""
    p, _ = perlin_tables()
    g = _G3

    def setup(v):
        t = float(F32(v)) + 4096.0                  # the FPU's precision, not float32
        it = int(t)
        r0 = float(F32(t - it))
        return it & 255, (it + 1) & 255, r0, float(F32(r0 - 1.0))

    bx0, bx1, rx0, rx1 = setup(x)
    by0, by1, ry0, ry1 = setup(y)
    bz0, bz1, rz0, rz1 = setup(z)
    i, j = p[bx0], p[bx1]
    b00, b10, b01, b11 = p[i + by0], p[j + by0], p[i + by1], p[j + by1]
    s = lambda t: t * t * (3.0 - 2.0 * t)
    sx, sy, sz = s(rx0), s(ry0), s(rz0)

    def at(b, bz, a, b_, c):
        q = g[p[b + bz]]
        return a * q[0] + b_ * q[1] + c * q[2]

    lerp = lambda t, a, b: a + t * (b - a)
    c = lerp(sy, lerp(sx, at(b00, bz0, rx0, ry0, rz0), at(b10, bz0, rx1, ry0, rz0)),
             lerp(sx, at(b01, bz0, rx0, ry1, rz0), at(b11, bz0, rx1, ry1, rz0)))
    d = lerp(sy, lerp(sx, at(b00, bz1, rx0, ry0, rz1), at(b10, bz1, rx1, ry0, rz1)),
             lerp(sx, at(b01, bz1, rx0, ry1, rz1), at(b11, bz1, rx1, ry1, rz1)))
    return lerp(sz, c, d)


def wave_noise(x, y, z, lim):
    """The water's waves (0x10020c10): octaves 1.7 apart of (|perlin3| - 0.225) / f while
    f <= lim."""
    f, total = F32(1.0), 0.0
    while f <= lim:
        total += (abs(perlin3(x * f, y * f, z * f)) - 0.225) / float(f)
        f = F32(f * F32(1.7))
    return total


def wave_gradients():
    """The water's gradient table on the plane z = 0 (the engine's slice, to within 1e-6 of a
    wave): G[by, bx] = g3[p[p[p[bx] + by]]][:2], 256 x 256."""
    p, _ = perlin_tables()
    bx = np.arange(256)
    idx = p[p[p[bx][None, :] + bx[:, None]]]
    return _G3[idx][..., :2]


def noise2(x, y):
    """Perlin's 2D noise as the engine has it (0x10020d30), at float32 points."""
    p, g = perlin_tables()
    tx = x.astype(np.float64) + 4096.0
    ix = tx.astype(np.int64)
    bx0, bx1 = ix & 255, (ix + 1) & 255
    rx0 = tx - ix
    rx1 = (rx0 - 1.0).astype(F32).astype(np.float64)
    ty = y.astype(np.float64) + 4096.0
    iy = ty.astype(np.int64)
    by0, by1 = iy & 255, (iy + 1) & 255
    ry0 = (ty - iy).astype(F32).astype(np.float64)
    ry1 = (ry0 - 1.0).astype(F32).astype(np.float64)
    i, j = p[bx0], p[bx1]
    b00, b10, b01, b11 = p[i + by0], p[j + by0], p[i + by1], p[j + by1]
    sx = ((3.0 - (rx0 + rx0)) * rx0 * rx0).astype(F32).astype(np.float64)
    u = ry0 * g[b00, 1] + rx0 * g[b00, 0]
    v = ry0 * g[b10, 1] + rx1 * g[b10, 0]
    a = ((v - u) * sx + u).astype(F32).astype(np.float64)
    u = ry1 * g[b01, 1] + rx0 * g[b01, 0]
    v = ry1 * g[b11, 1] + rx1 * g[b11, 0]
    b = (v - u) * sx + u
    sy = (3.0 - (ry0 + ry0)) * ry0 * ry0
    return (b - a) * sy + a


def fbm(x, y, top, ridged=False):
    """The engine's noise sums (0x10020b90; ridged 0x10020a80): octaves 1.7 apart from 1 up to
    the frequency top, each over its frequency."""
    total = np.zeros(x.shape, dtype=F32)
    f = F32(1.0)
    top = float(F32(top))
    if not 1.0 <= top:
        return total.astype(np.float64)
    while True:
        n = noise2((float(f) * x.astype(np.float64)).astype(F32), (float(f) * y.astype(np.float64)).astype(F32))
        if ridged:
            n = np.abs(n) - float(F32(0.225))
        total = (n / float(f) + total.astype(np.float64)).astype(F32)
        f = F32(float(f) * float(F32(1.7)))
        if not float(f) <= top:
            break
    return total.astype(np.float64)


def _wrap(o):
    o = float(F32(o))
    k = _ftol(math.floor(o * 0.00390625)) << 8
    return float(F32(o - k))


def perlin_generate(n, s=None, heights=None, multi=False):
    """Terrain_PerlinGenerate (multi False) or Terrain_MultiPerlinGenerate on an n x n terrain;
    methods 3 and 4 take the ridged sums and subtract them."""
    s = s or Settings()
    ridged = s.method in (3, 4)
    H = np.zeros((n, n), dtype=F32) if heights is None else heights.astype(F32).copy()
    ox, oy = _wrap(s.origin[0]), _wrap(s.origin[1])
    sc = math.pow(0.5, s.size) / float(n - 1)
    f4 = float(F32(1.0 / sc))
    f8 = float(F32(0.25 / sc))
    idx = np.arange(n, dtype=np.float64)
    pxd = idx[None, :] * sc + ox
    pyd = idx[:, None] * sc + oy
    px = np.broadcast_to(pxd, (n, n)).astype(F32)
    py = np.broadcast_to(pyd, (n, n)).astype(F32)
    if not multi:
        v = fbm(px, py, f4, ridged) * f8
    else:
        qx = np.broadcast_to(pxd + 41.0, (n, n)).astype(F32)
        qy = np.broadcast_to(pyd + 37.0, (n, n)).astype(F32)
        w = (fbm(qx, qy, 16.0, ridged) * 2.0 + 1.0).astype(F32).astype(np.float64)
        t = ((1.0 - w) * fbm(px, py, 4.0, ridged)).astype(F32).astype(np.float64)
        v = (fbm(px, py, f4, ridged) * w + t) * f8
    H = (H.astype(np.float64) - v if ridged else H.astype(np.float64) + v).astype(F32)
    if s.post:
        canyonise(H, s.canyonism)
        glaciate(H, s.glaciation)
    return H


def generate(n, seed, s=None):
    """Generate an n x n terrain as Terragen's Generate Terrain does, with the C library's random
    numbers seeded with seed (the Perlin methods use none)."""
    s = s or Settings()
    if s.method == 0:
        return noise_generate(n, seed, s)
    if s.method in (1, 2, 3, 4):
        return perlin_generate(n, s, multi=s.method in (2, 4))
    raise ValueError('method %d' % s.method)
