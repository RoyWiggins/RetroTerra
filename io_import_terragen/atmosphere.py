"""Terragen 0.9's atmosphere, ported from the engine (terragen_port/gen/tg_lift.c).

The engine has no separate sky: a sky pixel is the haze along its ray (0x1001d430), from the cloud
layer's sheet up to the top of the air, then from the camera to the sheet.  The haze
(0x1001aad0 -> 0x1001a730 -> 0x1001a350) marches the ray from its far end to the eye in steps of
64 grid units, and in each step, with d = (0.5 ** (h / half_height) - 1/64) * length / L for each of
its three layers (nothing above six half heights, L = 256 (1 / density - 1)):

    reddening:  colour *= RCOL ** d
    blue sky:   colour += BCOL * (S + K) * d
    haze:       colour += (HCOL * (S * phase + K) - colour) * (1 - 0.5 ** d)

S is the sun's light at that height (STRE times sun_colour_at), K the sky's light (BRSC times
DIFC + UPSC + SDSC), and phase the glow round the sun (0x1001b450).  Heights are measured above the
planet's curve.  sun_colour_at (0x1001a100) reads a table (0x10019b50) built by sending sunlight down
through the reddening and haze layers, and dims the light below the cloud layer by 1 - CLDS.

Everything here is in grid units and the engine's own light units.  The atmosphere's own sizes
(its half heights, and the lengths L its densities give) are set for Terragen's usual 30 m grid:
the engine keeps them in metres, so on a terrain with another grid spacing they are 30 / scale of
these values in grid units (a terrain 52 m to a point has its air half as high, in points).  The terrain's shadows on the
air (ATSH) are left out here: the sky is taken as lit throughout.  The haze in front of the land
takes them into account in build.py (shadow_heights, _air_lit).
"""
import math

try:
    import numpy as np
except ImportError:        # Blender always has numpy; the tests may not
    np = None

EARTH_RADIUS = 6370000.0   # metres (0x1003c6c8 / scale)
AIR_UNIT = 30.0            # metres: the grid spacing the atmosphere's sizes are given for
STEP = 64.0                # the march's step, grid units
GREY = 0.5                 # the haze's grey (0x1008b578)


class Atmosphere:
    def __init__(self, s, w, h, scale, clouds_on=None):
        """s: formats.scene_settings(); w, h: the terrain's size in grid points; scale: metres per
        grid unit."""
        self.w, self.h = float(w - 1), float(h - 1)
        self.R = EARTH_RADIUS / scale
        dens = (s['haze_density'], s['sky_density'], s['red_density'])
        self.on = [v > 0 for v in dens]
        k = AIR_UNIT / scale if scale > 0 else 1.0       # the air's sizes, in grid units
        self.H = [max(s['haze_half_height'] * k, 1e-3), max(s['sky_half_height'] * k, 1e-3), max(s['red_half_height'] * k, 1e-3)]
        self.L = [256.0 * (1.0 / v - 1.0) * k if v > 0 else 1e30 for v in dens]
        self.L = [max(v, 1e-6) for v in self.L]
        self.top = 6.0 * max(self.H)
        self.red = tuple(max(c, 1e-6) for c in s['red_colour'])
        self.blue = s['sky_colour']
        self.hcol = s['haze_colour']
        self.stre = s['sun_strength']
        sl = s['sky_light_scale']
        self.K = tuple(sl * (s['sky_light_toward'][c] + s['sky_light_up'][c] + s['sky_light_away'][c]) for c in range(3))
        hd, alt = math.radians(s['sun_heading']), math.radians(s['sun_alt'])
        self.sun = (math.sin(hd) * math.cos(alt), math.cos(hd) * math.cos(alt), math.sin(alt))
        self.sunrad = math.radians(max(s['sun_diameter'], 1e-3)) * 0.5
        self.glow = max(s['glow_amount'], 0.01)
        self.glow_power = s['glow_power']
        cl = s['clouds']
        on = s['clouds_on'] if clouds_on is None else clouds_on
        self.cloud_alt = cl['altitude']
        self.cloud_dim = s['cloud_light'] if on else None
        self.cloud_radius = 32.0 * self.w          # clouds.planet_radius
        self.base = -max(self.w, self.h)
        self._table(s['sun_alt'])

    # -- the sun's colour by height (0x10019b50, 0x1001a100) --
    def _table(self, alt_deg):
        hs = [hh for hh, on in zip(self.H, self.on) if on] or [self.H[2]]
        dh = min(hs) * 0.125
        n = int(math.floor((self.top - self.base) / dh))
        s, R = math.sin(math.radians(alt_deg)), self.R
        path = math.sqrt(max(s * s * R * R - R * R + (dh + R) ** 2, 0.0)) - s * R
        col = [1.0, 1.0, 1.0]
        tab = [None] * (n + 1)
        for i in range(n, -1, -1):
            hgt = i * dh + self.base
            tab[i] = tuple(col)
            if self.on[2]:
                d = 0.5 ** (max(hgt, -64.0 * self.H[2]) / self.H[2]) * path / self.L[2]
                col = [c * r ** d for c, r in zip(col, self.red)]
            if self.on[0]:
                d = 0.5 ** (max(hgt, -64.0 * self.H[0]) / self.H[0]) * path / self.L[0]
                col = [c * GREY ** d for c in col]
        self.tab, self.n, self.dh = tab, n, dh

    def sun_colour(self, hgt):
        """The sun's colour at a height above the curve, 1 where nothing dims it."""
        t = (hgt - self.base) / self.dh
        i = int(math.floor(t))
        f = t - i
        a = self.tab[min(max(i, 0), self.n)]
        b = self.tab[min(max(i + 1, 0), self.n)]
        c = [(1 - f) * x + f * y for x, y in zip(a, b)]
        if self.cloud_dim is not None:
            k = min(max((self.cloud_alt - hgt) / STEP + 0.5, 0.0), 1.0)
            c = [v * (1.0 - (1.0 - self.cloud_dim) * k) for v in c]
        return tuple(c)

    def phase(self, cosang):
        """The glow round the sun, for the cosine of the angle from it (0x1001b450)."""
        a = max(math.acos(max(-1.0, min(1.0, cosang))), self.sunrad)
        M = 256.0 * self.glow
        return M * (1.0 - math.exp(-(self.glow / a) ** self.glow_power / M))

    def _depth(self, k, hgt):
        """d per unit length for layer k at heights hgt (array)."""
        t = np.maximum(hgt / self.H[k], -64.0)
        return np.where(t < 6.0, (0.5 ** np.minimum(t, 6.0) - 1.0 / 64.0) / self.L[k], 0.0)

    # -- the march, for many rays at once: (colour, its part times phase) --
    def _segments(self, P0, P1, A, B, r0):
        """March from P1 back to P0 (arrays (n, 3)), carrying A (the light without the glow) and
        B (the light times the glow); r0 is the terrain's centre, where the planet's curve is
        measured from."""
        D = P1 - P0
        ln = np.linalg.norm(D, axis=1)
        nr = ln / STEP
        ni = np.floor(nr).astype(int)
        sv = D / np.maximum(nr, 1e-9)[:, None]
        rem = (nr - ni) * STEP
        # the far steps wholly above the top change nothing: find where the ray leaves the air
        # (heights only rise past the ray's lowest point) and start there
        lo, hi = np.zeros_like(ni), ni.copy()
        out = self._height(P0 + ni[:, None] * sv, r0) > self.top
        for _ in range(40):
            m = (lo + hi) // 2
            go = out & (hi - lo > 1)
            if not go.any():
                break
            a = self._height(P0 + m[:, None] * sv, r0) > self.top
            hi, lo = np.where(go & a, m, hi), np.where(go & ~a, m, lo)
        last = np.where(out, hi, ni)
        # the partial far step, then the full steps down to the camera
        A, B = self._step(P0 + ni[:, None] * sv, P0 + nr[:, None] * sv, rem, A, B, r0, ln > 1e-4)
        for k in range(int(last.max(initial=0))):
            i = last - 1 - k
            ok = (i >= 0) & (ln > 1e-4)
            if not ok.any():
                break
            ii = np.maximum(i, 0)
            A, B = self._step(P0 + ii[:, None] * sv, P0 + (ii + 1)[:, None] * sv, STEP, A, B, r0, ok)
        return A, B

    def _height(self, P, r0):
        r2 = (P[:, 0] - r0[0]) ** 2 + (P[:, 1] - r0[1]) ** 2
        return P[:, 2] + self.R - np.sqrt(np.maximum(self.R * self.R - r2, 0.0))

    def _sunc(self, hgt):
        t = (hgt - self.base) / self.dh
        i = np.floor(t).astype(int)
        f = (t - i)[:, None]
        tab = np.asarray(self.tab)
        c = (1 - f) * tab[np.clip(i, 0, self.n)] + f * tab[np.clip(i + 1, 0, self.n)]
        if self.cloud_dim is not None:
            k = np.clip((self.cloud_alt - hgt) / STEP + 0.5, 0.0, 1.0)
            c = c * (1.0 - (1.0 - self.cloud_dim) * k)[:, None]
        return c

    def _step(self, Pa, Pb, seg, A, B, r0, ok):
        ha, hb = self._height(Pa, r0), self._height(Pb, r0)
        ok = ok & ~((ha > self.top) & (hb > self.top))
        if not ok.any():
            return A, B
        hm = 0.5 * (ha + hb)
        S = self.stre * self._sunc(hm)
        K = np.array(self.K)
        seg = np.broadcast_to(seg, hm.shape)
        A2, B2 = A.copy(), B.copy()
        if self.on[2]:
            d = (self._depth(2, hm) * seg)[:, None]
            f = np.array(self.red)[None, :] ** d
            A2, B2 = A2 * f, B2 * f
        if self.on[1]:
            d = (self._depth(1, hm) * seg)[:, None]
            A2 = A2 + np.array(self.blue)[None, :] * (S + K) * d
        if self.on[0]:
            d = (self._depth(0, hm) * seg)[:, None]
            a = 1.0 - GREY ** d
            hc = np.array(self.hcol)[None, :]
            A2 = A2 + (hc * K - A2) * a
            B2 = B2 + (hc * S - B2) * a
        m = ok[:, None]
        return np.where(m, A2, A), np.where(m, B2, B)

    def sky_profile(self, cam, elev, lower=True):
        """The sky seen from cam (grid units) at elevations elev (radians, array): (A, B), so that
        the sky's colour toward a direction is A + phase * B.  The haze is the same all round
        but for the glow, so one vertical fan of rays gives the whole sky."""
        elev = np.asarray(elev, float)
        n = len(elev)
        cx, cy = self.w * 0.5, self.h * 0.5
        # rays heading away from the terrain's centre (the planet's curve is measured from there)
        ax, ay = cam[0] - cx, cam[1] - cy
        rl = math.hypot(ax, ay)
        ux, uy = (ax / rl, ay / rl) if rl > 1e-6 else (1.0, 0.0)
        d = np.stack([np.cos(elev) * ux, np.cos(elev) * uy, np.sin(elev)], axis=1)
        P0 = np.tile(np.asarray(cam, float), (n, 1))
        r0 = (cx, cy)
        alt, Rc = self.cloud_alt, self.cloud_radius
        A, B = np.zeros((n, 3)), np.zeros((n, 3))
        if cam[2] < alt:
            # where the ray meets the cloud layer's sheet (it drops Rc - sqrt(Rc^2 - rho^2))
            def above(t):
                p = P0 + t[:, None] * d
                rho2 = (p[:, 0] - cx) ** 2 + (p[:, 1] - cy) ** 2
                zs = np.where(rho2 < Rc * Rc, alt - (Rc - np.sqrt(np.maximum(Rc * Rc - rho2, 0.0))), -1e9)
                return p[:, 2] >= zs
            lo, hi = np.zeros(n), np.full(n, 2.0 * Rc)
            hit = above(hi)
            for _ in range(60):
                m = 0.5 * (lo + hi)
                a = above(m)
                hi, lo = np.where(a, m, hi), np.where(a, lo, m)
            E1 = P0 + hi[:, None] * d
            f = (self.top - alt) / (alt - cam[2])
            E2 = E1 + f * (E1 - P0)
            A, B = self._segments(E1, E2, A, B, r0)
            if lower:
                A, B = self._segments(P0, E1, A, B, r0)
        else:
            hit = elev > -0.02
            far = P0 + d * (4.0 * self.top / np.maximum(np.sin(elev), 0.01))[:, None]
            A, B = self._segments(P0, far, A, B, r0)
        return A, B, hit

    def lower_haze(self, cam, elev):
        """The air between cam and the cloud layer's sheet at elevations elev, as the sky's march
        has it (its lower segment): what it adds (A, B, as sky_profile) and the share of the light
        from beyond that gets through (per channel), so that seen through it, light L from the
        sheet becomes T L + A + phase B."""
        elev = np.asarray(elev, float)
        n = len(elev)
        cx, cy = self.w * 0.5, self.h * 0.5
        ax, ay = cam[0] - cx, cam[1] - cy
        rl = math.hypot(ax, ay)
        ux, uy = (ax / rl, ay / rl) if rl > 1e-6 else (1.0, 0.0)
        d = np.stack([np.cos(elev) * ux, np.cos(elev) * uy, np.sin(elev)], axis=1)
        P0 = np.tile(np.asarray(cam, float), (n, 1))
        r0 = (cx, cy)
        alt, Rc = self.cloud_alt, self.cloud_radius
        z = np.zeros((n, 3))
        if cam[2] >= alt:
            return z, z, np.ones((n, 3))

        def above(t):
            p = P0 + t[:, None] * d
            rho2 = (p[:, 0] - cx) ** 2 + (p[:, 1] - cy) ** 2
            zs = np.where(rho2 < Rc * Rc, alt - (Rc - np.sqrt(np.maximum(Rc * Rc - rho2, 0.0))), -1e9)
            return p[:, 2] >= zs
        lo, hi = np.zeros(n), np.full(n, 2.0 * Rc)
        for _ in range(60):
            m = 0.5 * (lo + hi)
            a = above(m)
            hi, lo = np.where(a, m, hi), np.where(a, lo, m)
        E1 = P0 + hi[:, None] * d
        A, B = self._segments(P0, E1, z.copy(), z.copy(), r0)
        A1, _ = self._segments(P0, E1, np.ones((n, 3)), z.copy(), r0)
        return A, B, A1 - A

    def lower_haze_images(self, cam, width=512, height=256):
        """lower_haze as two equirectangular images (rows bottom to top, RGBA float): the light
        added (engine units) and the share let through."""
        rows = (np.arange(height) + 0.5) / height * math.pi - math.pi / 2
        A, B, T = self.lower_haze(cam, np.maximum(rows, 0.002))
        cols = (np.arange(width) + 0.5) / width
        az = (cols - 0.5) * 2 * math.pi
        el = rows[:, None]
        dx = np.cos(el) * np.cos(az)[None, :]
        dy = -np.cos(el) * np.sin(az)[None, :]
        dz = np.sin(el) * np.ones_like(az)[None, :]
        cosang = dx * self.sun[0] + dy * self.sun[1] + dz * self.sun[2]
        a = np.maximum(np.arccos(np.clip(cosang, -1, 1)), self.sunrad)
        M = 256.0 * self.glow
        ph = M * (1.0 - np.exp(-(self.glow / a) ** self.glow_power / M))
        add = np.ones((height, width, 4), np.float32)
        add[:, :, :3] = A[:, None, :] + ph[:, :, None] * B[:, None, :]
        thr = np.ones((height, width, 4), np.float32)
        thr[:, :, :3] = T[:, None, :]
        return add, thr

    def sky_image(self, cam, width=1024, height=512, lower=True):
        """The sky as an equirectangular image for Blender's Environment Texture (rows bottom to
        top, RGBA float), in the engine's light units."""
        rows = (np.arange(height) + 0.5) / height * math.pi - math.pi / 2
        A, B, hit = self.sky_profile(cam, rows, lower)
        # below the lowest ray that meets the sheet, the horizon's colour
        ok = np.nonzero(hit)[0]
        j0 = ok.min() if len(ok) else height // 2
        A[:j0], B[:j0] = A[j0], B[j0]
        cols = (np.arange(width) + 0.5) / width
        az = (cols - 0.5) * 2 * math.pi          # Blender: u = 0.5 - atan2(y, x) / 2pi
        el = rows[:, None]
        dx = np.cos(el) * np.cos(az)[None, :]
        dy = -np.cos(el) * np.sin(az)[None, :]
        dz = np.sin(el) * np.ones_like(az)[None, :]
        cosang = dx * self.sun[0] + dy * self.sun[1] + dz * self.sun[2]
        a = np.maximum(np.arccos(np.clip(cosang, -1, 1)), self.sunrad)
        M = 256.0 * self.glow
        ph = M * (1.0 - np.exp(-(self.glow / a) ** self.glow_power / M))
        img = A[:, None, :] + ph[:, :, None] * B[:, None, :]
        out = np.ones((height, width, 4), np.float32)
        out[:, :, :3] = img
        return out

    # -- the haze on a surface, for the shaders --
    def haze_terms(self, h0):
        """Per layer (haze, blue, red): half height, 1 / L, and per channel what one unit of its
        optical depth takes away (extinction) and adds (light, without and times the phase), with
        the sun's light taken at height h0."""
        sc = self.sun_colour(h0)
        S = [self.stre * c for c in sc]
        ln2 = math.log(2.0)
        out = []
        for k in range(3):
            if not self.on[k]:
                continue
            iL = 1.0 / self.L[k]
            if k == 0:
                ext = (ln2 * iL,) * 3
                add = tuple(ln2 * iL * self.hcol[c] * self.K[c] for c in range(3))
                addp = tuple(ln2 * iL * self.hcol[c] * S[c] for c in range(3))
            elif k == 1:
                ext = (0.0,) * 3
                add = tuple(iL * self.blue[c] * (S[c] + self.K[c]) for c in range(3))
                addp = (0.0,) * 3
            else:
                ext = tuple(-math.log(self.red[c]) * iL for c in range(3))
                add = addp = (0.0,) * 3
            out.append((self.H[k], ext, add, addp))
        return out
