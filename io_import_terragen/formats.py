"""Readers for Terragen Classic (0.9.x) files.  Plain Python, no Blender: the tests run it as is.

  read_ter(path)       .ter heightfield -> Terrain (heights in metres, grid scale, size)
  read_chunks(path)    .tgw world / .atm atmosphere -> nested dict of tagged values
  read_srf(path)       .srf surface map -> list of Layer, parents before children
  scene_settings(...)  the values the importer uses from a world and an atmosphere

File layouts (checked against the recompiled Terragen.dll in terragen_port/, see README.md):

  .ter  "TERRAGENTERRAIN " then 4-byte tags with fixed-size data (no lengths):
        SIZE int16+pad, XPTS int16+pad, YPTS int16+pad, SCAL 3 x float32 (metres per grid point),
        CRAD float32 (planet radius, km), CRVM uint32 (curvature on), ALTW int16 height scale,
        int16 base height, then XPTS x YPTS int16 (rows from south to north, x fastest; padded to
        4 bytes), EOF.  Height in grid units = base + value * scale / 65536; metres = that x SCAL z.
  .tgw  "TERRAGENWORLD2  ", .atm "TERRAGENATMOSPH2", .srf "TERRAGENSURFMAP2", then chunks of
        tag, uint32 length, data padded to 4 bytes.  Groups (WLDG, ATLI, SUN , SRFL, ...) hold
        more chunks.  Single values are float32; colours are 3 x uint16 / 256.
"""
import math
import struct

try:
    from . import clouds
except ImportError:          # loaded on its own, as the tests do
    import clouds

__all__ = ['Terrain', 'Layer', 'read_ter', 'read_chunks', 'read_srf', 'scene_settings', 'TerragenFormatError']


class TerragenFormatError(ValueError):
    pass


# ---------------------------------------------------------------------------------------- .ter
class Terrain:
    """Heights in metres, row-major from the south edge (y = 0) north, x fastest.

    Point (i, j) is at x = i * scale, y = j * scale (x east, y north, metres)."""

    def __init__(self, w, h, scale, heights, z_scale=None, planet_radius=None, curved=False):
        self.w, self.h, self.scale = w, h, scale
        self.z_scale = scale if z_scale is None else z_scale
        self.heights = heights            # list or array of w * h floats, metres
        self.planet_radius = planet_radius  # km, or None
        self.curved = curved

    def height(self, i, j):
        return self.heights[j * self.w + i]


def read_ter(path_or_bytes):
    b = _bytes(path_or_bytes)
    if b[:16] != b'TERRAGENTERRAIN ':
        raise TerragenFormatError('not a Terragen terrain file')
    o, size, w, h = 16, None, None, None
    sx = sy = sz = 30.0
    crad, crvm = None, 0
    heights = None
    while o + 4 <= len(b):
        tag = b[o:o + 4]; o += 4
        if tag == b'EOF ':
            break
        if tag == b'SIZE':
            size = struct.unpack_from('<h', b, o)[0] + 1; o += 4
        elif tag == b'XPTS':
            w = struct.unpack_from('<h', b, o)[0]; o += 4
        elif tag == b'YPTS':
            h = struct.unpack_from('<h', b, o)[0]; o += 4
        elif tag == b'SCAL':
            sx, sy, sz = struct.unpack_from('<3f', b, o); o += 12
        elif tag == b'CRAD':
            crad = struct.unpack_from('<f', b, o)[0]; o += 4
        elif tag == b'CRVM':
            crvm = struct.unpack_from('<I', b, o)[0]; o += 4
        elif tag == b'ALTW':
            if w is None:
                w = size
            if h is None:
                h = size
            if not w or not h:
                raise TerragenFormatError('terrain has no size before its heights')
            hs, base = struct.unpack_from('<hh', b, o); o += 4
            n = w * h
            if o + 2 * n > len(b):
                raise TerragenFormatError('terrain file is cut short')
            raw = _int16s(b, o, n)
            o += 2 * n + (2 if n & 1 else 0)
            k = hs / 65536.0
            heights = _scale_heights(raw, base, k, sz)
        else:
            raise TerragenFormatError('unknown chunk %r at byte %d' % (tag, o - 4))
    if heights is None:
        raise TerragenFormatError('terrain file has no heights (ALTW)')
    if abs(sx - sy) > 1e-6:
        # Terragen warns about this too ("x,y,z scale values are not equal"); it uses x.
        pass
    return Terrain(w, h, sx, heights, z_scale=sz, planet_radius=crad, curved=bool(crvm))


def _int16s(b, o, n):
    try:
        import numpy as np
        return np.frombuffer(b, dtype='<i2', count=n, offset=o)
    except ImportError:
        return struct.unpack_from('<%dh' % n, b, o)


def _scale_heights(raw, base, k, sz):
    try:
        import numpy as np
        if isinstance(raw, np.ndarray):
            return ((base + raw.astype(np.float64) * k) * sz).astype(np.float32)
    except ImportError:
        pass
    return [(base + v * k) * sz for v in raw]


# ----------------------------------------------------------------------- chunked files (tgw, atm)
GROUPS = {'WLDG', 'ANIM', 'TERR', 'WATR', 'ATLI', 'LIGT', 'SUN ', 'BGLI', 'LITA', 'GHAZ', 'CLDL', 'ATEF',
          'LTEF', 'SRFL', 'TERM', 'DENS', 'VART', 'BMTX', 'SETT'}
HEADERS = {b'TERRAGENWORLD2  ': 'world', b'TERRAGENATMOSPH2': 'atmosphere', b'TERRAGENSURFMAP2': 'surface'}


def _chunks(b, o, end):
    """Yield (tag, data offset, length) for the chunks in b[o:end]."""
    while o + 8 <= end:
        tag = b[o:o + 4].decode('latin-1')
        if tag == 'EOF ':
            return
        n = struct.unpack_from('<I', b, o + 4)[0]
        d = o + 8
        if d + n > end:
            return
        yield tag, d, n
        o = d + ((n + 3) & ~3)


INT_TAGS = {'GFSZ', 'GSED'}     # the cloud layer's feature size and seed are int32s


def _value(b, d, n, tag=None):
    """A leaf chunk's value: float, int, colour (3 x uint16 / 256), several floats, or a string."""
    data = b[d:d + n]
    if n == 4 and tag in INT_TAGS:
        return struct.unpack('<i', data)[0]
    if n == 2:
        return struct.unpack('<h', data)[0]
    if n == 4:
        return struct.unpack('<f', data)[0]
    if n == 6:
        return tuple(v / 256.0 for v in struct.unpack('<3H', data))
    if n % 4 == 0 and n <= 64:
        return struct.unpack('<%df' % (n // 4), data)
    return data.split(b'\0', 1)[0].decode('latin-1')


def _plugin_effects(b, o, end):
    """The plugin effects in a water chunk's PEFL: [{'name', 'settings': {tag: value}}] in order.
    Settings are the plugin library's own block: BINA, then tag, type, length and data for each,
    big-endian (unlike the rest of the file), colours as three uint16s with 256 as 1."""
    out = []
    for tag, d, n in _chunks(b, o, end):
        if tag != 'EFID':
            continue
        e = {'name': '', 'settings': {}}
        for t, p, m in _chunks(b, d, d + n):
            if t == 'NAME':
                e['name'] = b[p:p + m].split(b'\0', 1)[0].decode('latin-1')
            elif t == 'SETT' and b[p:p + 4] == b'BINA':
                k, stop = p + 4, p + m
                while k + 12 <= stop:
                    key, kind, size = b[k:k + 4].decode('latin-1'), b[k + 4:k + 8], struct.unpack_from('>I', b, k + 8)[0]
                    data = b[k + 12:k + 12 + size]
                    if k + 12 + size > stop:
                        break
                    if (kind, size) == (b'floa', 8):
                        e['settings'][key] = struct.unpack('>d', data)[0]
                    elif (kind, size) == (b'inte', 4):
                        e['settings'][key] = struct.unpack('>i', data)[0]
                    elif (kind, size) == (b'bool', 1):
                        e['settings'][key] = data != b'\0'
                    elif (kind, size) == (b'colr', 6):
                        e['settings'][key] = tuple(v / 256.0 for v in struct.unpack('>3H', data))
                    k += 12 + size
        if e['name']:
            out.append(e)
    return out


def read_chunks(path_or_bytes):
    """A .tgw or .atm file as {'kind': 'world' | 'atmosphere', 'WLDG': {'CAMX': 128.0, ...}, ...}.

    Group chunks become dicts; a tag seen twice in one group keeps its first value.  PEFL, the
    effects plugins add, is a list (_plugin_effects)."""
    b = _bytes(path_or_bytes)
    kind = HEADERS.get(b[:16])
    if kind is None or kind == 'surface':
        raise TerragenFormatError('not a Terragen world or atmosphere file')

    def walk(o, end):
        out = {}
        for tag, d, n in _chunks(b, o, end):
            if tag == 'PEFL':
                v = _plugin_effects(b, d, d + n)
            elif tag in GROUPS:
                v = walk(d, d + n)
            else:
                v = _value(b, d, n, tag)
            out.setdefault(tag, v)
        return out
    out = walk(16, len(b))
    out['kind'] = kind
    return out


# ------------------------------------------------------------------------------------- .srf
class Layer:
    """One surface layer.  Altitudes are in grid units, slopes as tangents (rise over run)."""

    def __init__(self, parent):
        self.name = ''
        self.parent = parent              # index of the parent layer, -1 for the base
        self.colour = (0.5, 0.5, 0.5)     # DIFC / 256, linear
        self.coverage = 1.0               # COVR
        self.alt = None                   # (min on, max on, min, max, fuzz below min, fuzz above max)
        self.slope = None
        self.smallest = 0.1               # SMSZ: smallest features, grid units
        self.bump = 1.0                   # BMAM
        self.mter = 0.8 if parent < 0 else 0.3   # how much the bump follows the terrain's roughness
        self.variation = 1.0              # DENS/VARI: strength of the coverage noise
        self.origin = (0.0, 0.0, 0.0)     # DENS noise origin (offsets this layer's noise)
        self.bump_origin = (0.0, 0.0)     # TERM/BMTX/SETT origin of the bump noise
        self.bump_vari = 0.0              # TERM/BMTX/SETT VARI: how much the bumps' strength varies
        self.bump_isol = 0.0              # TERM/BMTX/SETT ISOL: a second such variation
        self.bump_nega = False            # TERM/BMTX/SETT NEGA: bumps turned inside out

    def __repr__(self):
        return 'Layer(%r, parent=%d, colour=%s, cov=%.3g)' % (self.name, self.parent,
                                                                tuple(round(c, 3) for c in self.colour), self.coverage)


_SUB = {'TERM', 'DENS', 'VART', 'BMTX', 'SETT'}


def read_srf(path_or_bytes, max_layers=None):
    """The layers of a surface map, parents before children (the order Terragen paints them:
    each later layer over the earlier ones, a child only inside its parent)."""
    b = _bytes(path_or_bytes)
    if b[:16] != b'TERRAGENSURFMAP2':
        raise TerragenFormatError('not a Terragen surface map')
    out = []

    def layer(o, end, parent):
        L = Layer(parent)
        idx = len(out); out.append(L)
        kids, f = [], {}

        def scan(o, end, in_sub, path):
            for tag, d, n in _chunks(b, o, end):
                if tag == 'SRFL' and not in_sub:
                    kids.append((d, d + n))
                elif tag in _SUB:
                    scan(d, d + n, True, path + tag + '/')
                elif not (tag in f and len(f[tag][2]) <= len(path)):
                    f[tag] = (d, n, path)       # the shallowest copy of a tag wins
                if tag == 'ORIG' and path.startswith('DENS') and 'DENS_ORIG' not in f:
                    f['DENS_ORIG'] = (d, n, path)   # the coverage noise's own origin, not the bumps'
                if path == 'TERM/BMTX/SETT/' and tag in ('ORIG', 'VARI', 'ISOL', 'NEGA') and 'BM_' + tag not in f:
                    f['BM_' + tag] = (d, n, path)   # the bump noise's own settings
        scan(o, end, False, '')

        def fl(tag, i=0):
            if tag not in f or f[tag][1] < 4 * (i + 1):
                return 0.0
            return struct.unpack_from('<f', b, f[tag][0] + 4 * i)[0]
        if 'NAME' in f and not f['NAME'][2]:
            d, n, _ = f['NAME']
            L.name = b[d:d + n].split(b'\0', 1)[0].decode('latin-1')
        if 'DIFC' in f:
            L.colour = tuple(v / 256.0 for v in struct.unpack_from('<3H', b, f['DIFC'][0]))
        if 'COVR' in f:
            L.coverage = fl('COVR')
        if 'SMSZ' in f:
            L.smallest = fl('SMSZ')
        if 'BMAM' in f:
            L.bump = fl('BMAM')
        if 'MTER' in f:
            L.mter = fl('MTER')
        if 'VARI' in f and f['VARI'][2] == 'DENS/':
            L.variation = fl('VARI')
        if 'DENS_ORIG' in f:
            L.origin = (fl('DENS_ORIG'), fl('DENS_ORIG', 1), fl('DENS_ORIG', 2))
        if 'BM_ORIG' in f:
            L.bump_origin = (fl('BM_ORIG'), fl('BM_ORIG', 1))
        L.bump_vari = fl('BM_VARI')
        L.bump_isol = fl('BM_ISOL')
        L.bump_nega = fl('BM_NEGA') != 0.0

        def lim(e, l, fz):
            if e not in f:
                return None
            return (bool(fl(e)), bool(fl(e, 1)), fl(l), fl(l, 1), fl(fz), fl(fz, 1))
        L.alt = lim('ALTE', 'ALTL', 'ALTF')
        L.slope = lim('SLPE', 'SLPL', 'SLPF')
        for a, z in kids:
            layer(a, z, idx)
        return idx

    if b[16:20] != b'SRFL':
        raise TerragenFormatError('surface map has no layers')
    n = struct.unpack_from('<I', b, 20)[0]
    layer(24, 24 + n, -1)
    return out[:max_layers] if max_layers else out


# ------------------------------------------------------------------------- scene settings
def _get(d, *path, default=None):
    for p in path:
        if not isinstance(d, dict) or p not in d:
            return default
        d = d[p]
    return d


def _f(v, default):
    if isinstance(v, (int, float)) and math.isfinite(v):
        return float(v)
    return default


def _merge(base, over):
    """Group dicts merged key by key, over's values winning."""
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def scene_settings(terrain=None, world=None, atmosphere=None):
    """What the importer needs from a world (.tgw) and an atmosphere (.atm), with Terragen's own
    defaults (terragen_port/host/driver.c, Standard_average.atm) for anything missing.

    Positions come back in metres (Terragen keeps them in grid units), angles in degrees."""
    w, h = (terrain.w, terrain.h) if terrain else (257, 257)
    scale = terrain.scale if terrain else 30.0
    W = world or {}
    # the atmosphere's groups: an .atm file has them under ATLI, and so does a world file, which
    # holds the scene as it was saved; its values win, the .atm fills in what it leaves out
    A = _merge(_get(atmosphere or {}, 'ATLI') or {}, _get(W, 'ATLI') or {})
    wl = W.get('WLDG', {})
    cam = [_f(wl.get('CAMX'), w / 2.0), _f(wl.get('CAMY'), 0.0), _f(wl.get('CAMZ'), 1.0)]
    tgt = [_f(wl.get('TARX'), w / 2.0), _f(wl.get('TARY'), h / 2.0), _f(wl.get('TARZ'), 0.0)]
    sun = A.get('SUN ', {})
    ghaz = A.get('GHAZ', {})
    bgli = A.get('BGLI', {})
    lita = A.get('LITA', {})
    wat = W.get('WATR', {})
    s = {
        'has_camera': 'CAMX' in wl,
        'camera': [v * scale for v in cam],
        'target': [v * scale for v in tgt],
        'bank': _f(wl.get('CAMB'), 0.0),
        'zoom': _f(wl.get('ZOOM'), math.sqrt(2.0)),
        'image': (int(_f(wl.get('IMWI'), 640)), int(_f(wl.get('IMHI'), 480))),
        'pixel_aspect': _f(wl.get('PXAS'), 1.0),
        # samples a water micropolygon averages (water_leaf), the world's water quality
        'water_samples': max(1, int(_f(wl.get('WAQU'), 3))),
        'exposure': _f(wl.get('EXPO'), math.sqrt(2.0)),
        'sun_heading': _f(sun.get('HEAD'), -60.0),
        'sun_alt': _f(sun.get('ALT '), 25.0),
        'sun_diameter': _f(sun.get('DIAM'), 1.0),
        'sun_strength': _f(sun.get('STRE'), 1.5),
        'sun_colour': _colour(sun.get('LIGC'), (253 / 256, 246 / 256, 215 / 256)),
        # the engine's sky light on a face (light_setup, 0x1002af00): BRSC times, per channel,
        # toward (1 + d) / 2 + up (1 + n.z) / 2 + away (1 - d) / 2, d = n . sun
        'sky_light_toward': _colour(sun.get('DIFC'), (88 / 256, 96 / 256, 104 / 256)),
        'sky_light_up': _colour(bgli.get('UPSC'), (32 / 256, 48 / 256, 112 / 256)),
        'sky_light_away': _colour(bgli.get('SDSC'), (32 / 256, 32 / 256, 32 / 256)),
        'sky_light_scale': _f(bgli.get('BRSC'), 0.49),
        'haze_colour': _colour(ghaz.get('HCOL'), (0.5, 0.5, 0.5)),
        'sky_colour': _colour(ghaz.get('BCOL'), (32 / 256, 80 / 256, 1.0)),
        'haze_density': _f(ghaz.get('HVAL'), 0.2),
        'sky_density': _f(ghaz.get('BVAL'), 0.2),
        # heights (grid units) over which the haze and the blue sky thin to half
        'haze_half_height': _f(ghaz.get('HHH '), 45.25),
        'sky_half_height': _f(ghaz.get('BHH '), 64.0),
        # the reddening of light through thick air (dense near the ground, as the haze)
        'red_colour': _colour(ghaz.get('RCOL'), (218 / 256, 171 / 256, 71 / 256)),
        'red_density': _f(ghaz.get('RVAL'), 0.2),
        'red_half_height': _f(ghaz.get('RHH '), 64.0),
        # LITA: the light under the cloud layer (1 - CLDS of the sun), the glow round the sun
        'cloud_light': 1.0 - _f(lita.get('CLDS'), 0.2),
        'glow_amount': _f(lita.get('GLOA'), 1.0),
        'glow_power': _f(lita.get('GLOP'), 1.0),
        # whether the terrain's shadows darken the air (the sun's light in the haze)
        'air_shadows': _f(lita.get('ATSH'), 1.0) != 0,
        'has_water': 'LEVL' in wat,
        # Terragen's default water level is -10 grid units; LEVL is in grid units too
        'water_level': _f(wat.get('LEVL'), -10.0) * scale,
        'wave_size': _f(wat.get('WLEN'), 0.4) * scale,
        'wave_amp': _f(wat.get('WAMP'), 0.04),
        'water_colour': _colour(wat.get('DIFC'), (16 / 256, 16 / 256, 16 / 256)),
        'water_reflect_grazing': _f(wat.get('MAXR'), 1.0),
        'water_reflect_normal': _f(wat.get('MINR'), 0.0),
        # the cloud layer (clouds.settings), and whether the world shows it (CLAC, on by default)
        'clouds': clouds.settings(A.get('CLDL')),
        'clouds_on': _f(wl.get('CLAC'), 1) != 0,
    }
    return s


def _colour(v, default):
    if isinstance(v, tuple) and len(v) == 3:
        return v
    return default


def camera_basis(cam, tgt, bank=0.0):
    """Forward, right and up unit vectors of Terragen's camera (as the page's basis()): heading
    0 looks north (+y), 90 east (+x); bank turns the camera about its forward axis."""
    dx, dy, dz = (t - c for t, c in zip(tgt, cam))
    head = math.atan2(dx, dy)
    pitch = math.atan2(dz, math.hypot(dx, dy))
    f = (math.sin(head) * math.cos(pitch), math.cos(head) * math.cos(pitch), math.sin(pitch))
    r = (math.cos(head), -math.sin(head), 0.0)
    u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
    if bank:
        a = math.radians(bank)
        ca, sa = math.cos(a), math.sin(a)
        r, u = (tuple(ca * ri + sa * ui for ri, ui in zip(r, u)),
                tuple(-sa * ri + ca * ui for ri, ui in zip(r, u)))
    return f, r, u


def sun_direction(heading, alt):
    """Unit vector towards the sun: heading 0 = north (+y), 90 = east (+x)."""
    h, a = math.radians(heading), math.radians(alt)
    return (math.sin(h) * math.cos(a), math.cos(h) * math.cos(a), math.sin(a))


def roughness_map(terrain):
    """The engine's roughness of the terrain, per grid point, in grid units: about twice the
    3 x 3 blur of |height - mean of the 8 neighbours| (fitted to the engine's own map, corr .96).
    It scales the surface layers' bumps.  Needs numpy."""
    import numpy as np
    z = np.asarray(terrain.heights, dtype=np.float64).reshape(terrain.h, terrain.w) / terrain.z_scale
    p = np.pad(z, 1, mode='edge')
    nb = sum(p[1 + dy:p.shape[0] - 1 + dy, 1 + dx:p.shape[1] - 1 + dx]
             for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dx or dy) / 8.0
    d = np.abs(z - nb)
    q = np.pad(d, 1, mode='edge')
    blur = sum(q[1 + dy:q.shape[0] - 1 + dy, 1 + dx:q.shape[1] - 1 + dx]
               for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9.0
    return (2.0 * blur).astype(np.float32).ravel()


def _bytes(p):
    if isinstance(p, (bytes, bytearray, memoryview)):
        return bytes(p)
    with open(p, 'rb') as fh:
        return fh.read()
