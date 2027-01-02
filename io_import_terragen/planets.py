"""Real places on the Moon and Mars: their height maps, read from the web a window at a time, and
the sun's place in their skies.

Heights come from single global maps in equirectangular projection, stored as GeoTIFFs that can
be read in pieces over HTTP (byte ranges): only the tiles under the area asked for are fetched,
from the overview whose pixels are no coarser than the points.  The reader here handles what
these files use: classic or BigTIFF, tiles or strips, no compression or DEFLATE, the horizontal
and floating-point predictors.

The sun: the body's orientation is the IAU working group's (Archinal et al. 2018, the 2015
model for Mars, the 2009 one for the Moon), its place round the Sun JPL's approximate Keplerian
elements (Standish), and for the Moon the Earth's with the Moon's low-precision offset from the
Astronomical Almanac.  There is no refraction (the Moon has no air, and Mars's bends sunlight
by under a hundredth of a degree above the horizon).
"""
import math
import os
import struct
import urllib.error
import urllib.request
import zlib

try:
    import numpy as np
except ImportError:          # Blender always has numpy
    np = None

USER_AGENT = 'RetroTerra Blender add-on'

# ------------------------------------------------------------------ the bodies
# radius: of the sphere the map is drawn on (and the curve); hours: the length of a solar day,
# Earth hours.  sources: height maps, finest first, each with the latitudes it covers.
BODIES = {
    'MOON': dict(
        name='Moon', radius=1737400.0, day_hours=708.734,
        sources=[
            dict(name='LOLA and Kaguya merge (SLDEM2015), 59 m',
                 url='https://planetarymaps.usgs.gov/mosaic/LolaKaguya_Topo/Lunar_LRO_LOLAKaguya_DEMmerge_60N60S_512ppd.tif',
                 lat=(-60.0, 60.0), lon=(-180.0, 180.0),
                 credit="SLDEM2015 heights from NASA's LOLA team and JAXA's SELENE/Kaguya team (Barker et al. 2016), "
                        "via the USGS Astrogeology Science Center"),
            dict(name='LOLA, 118 m',
                 url='https://planetarymaps.usgs.gov/mosaic/Lunar_LRO_LOLA_Global_LDEM_118m_Mar2014.tif',
                 lat=(-90.0, 90.0), lon=(-180.0, 180.0),
                 credit="LOLA heights from NASA's LRO LOLA team, via the USGS Astrogeology Science Center"),
        ]),
    'MARS': dict(
        name='Mars', radius=3396190.0, day_hours=24.6597,
        sources=[
            dict(name='MESA, 18 m',
                 url='https://planetarydems.s3.us-west-2.amazonaws.com/mars/mesa/v1/dem/mesa_mars_dem_18m_v1.tif',
                 lat=(-90.0, 90.0), lon=(-180.0, 180.0),
                 credit='MESA heights: Mitchell, Stucky de Quay, Goudge, Li, Quayum, Freeman and Perron (2026), '
                        'MIT, CC BY 4.0, from MRO CTX images and MGS MOLA altimetry (NASA PDS), '
                        'registry.opendata.aws/mesa-mars-dem'),
        ]),
}


# ------------------------------------------------------------------ reading GeoTIFFs by range
def _get(url, start, length, timeout=60, final=None):
    if not _online():
        raise PermissionError('Blender is not allowed online (Preferences > System > Network > Allow Online Access)')
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT,
                                               'Range': 'bytes=%d-%d' % (start, start + length - 1)})
    import time
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
                if final is not None:
                    final.append(r.geturl())
                if r.status == 200 and len(data) > length:      # a server that ignores ranges
                    data = data[:length]
            break
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == 3:
                raise
        except (urllib.error.URLError, OSError):
            if attempt == 3:
                raise
        time.sleep(1.5 * (attempt + 1))
    if len(data) < length:
        raise OSError('short read from %s' % url)
    return data


def _online():
    try:
        import bpy
        return getattr(bpy.app, 'online_access', True)
    except ImportError:
        return True


_TYPES = {1: ('B', 1), 2: ('c', 1), 3: ('H', 2), 4: ('I', 4), 5: ('II', 8), 6: ('b', 1), 7: ('B', 1),
          8: ('h', 2), 9: ('i', 4), 11: ('f', 4), 12: ('d', 8), 16: ('Q', 8), 17: ('q', 8)}


class GeoTIFF:
    """One remote GeoTIFF: its images (the full one and its overviews) and their tile tables,
    read lazily.  get(n, off) reads n bytes at off; by default over HTTP from url."""

    def __init__(self, url, get=None):
        self.url = url
        if get is None:
            # where the server sends us (the USGS's site hands the files on to its own storage
            # on Amazon), so each later read goes straight there
            final = []
            self._head = _get(url, 0, 1 << 16, final=final)
            where = final[0] if final else url
            self._getter = lambda off, n: _get(where, off, n)
        else:
            self._getter = get
            self._head = get(0, 1 << 16)
        b = self._head
        self.e = '<' if b[:2] == b'II' else '>'
        ver = struct.unpack(self.e + 'H', b[2:4])[0]
        self.big = ver == 43
        off = struct.unpack(self.e + 'Q', b[8:16])[0] if self.big else struct.unpack(self.e + 'I', b[4:8])[0]
        self.images = []
        seen = 0
        while off and seen < 64:
            ifd, off = self._ifd(off)
            seen += 1
            if ifd.get(254, [0])[0] & 4:        # a mask, not an image
                continue
            self.images.append(self._image(ifd))
        if not self.images:
            raise OSError('no image in %s' % url)
        full = self.images[0]
        for im in self.images:
            im['factor'] = full['width'] / float(im['width'])

    def _read(self, off, n):
        if off + n <= len(self._head):
            return self._head[off:off + n]
        return self._getter(off, n)

    def _ifd(self, off):
        e = self.e
        if self.big:
            n = struct.unpack(e + 'Q', self._read(off, 8))[0]
            ent, cnt_fmt, size, inline = 20, 'Q', 8, 8
            raw = self._read(off + 8, n * 20 + 8)
        else:
            n = struct.unpack(e + 'H', self._read(off, 2))[0]
            ent, cnt_fmt, size, inline = 12, 'I', 4, 4
            raw = self._read(off + 2, n * 12 + 4)
        tags = {}
        for i in range(n):
            o = i * ent
            tag, typ = struct.unpack(e + 'HH', raw[o:o + 4])
            count = struct.unpack(e + cnt_fmt, raw[o + 4:o + 4 + size])[0]
            fmt, w = _TYPES.get(typ, ('B', 1))
            nbytes = count * w
            vo = o + 4 + size
            if tag in (324, 279, 273, 325) and nbytes > inline:
                # tile or strip tables: kept as (type, count, offset), read when needed
                tags[tag] = ('lazy', typ, count, struct.unpack(e + cnt_fmt, raw[vo:vo + size])[0])
                continue
            data = raw[vo:vo + nbytes] if nbytes <= inline else self._read(struct.unpack(e + cnt_fmt, raw[vo:vo + size])[0], nbytes)
            if typ == 2:
                tags[tag] = data.rstrip(b'\0').decode('latin-1')
            elif typ in (5, 10):
                v = struct.unpack(e + '%d%s' % (2 * count, 'I' if typ == 5 else 'i'), data)
                tags[tag] = [v[k] / float(v[k + 1] or 1) for k in range(0, len(v), 2)]
            else:
                tags[tag] = list(struct.unpack(e + '%d%s' % (count, fmt), data))
        nxt = struct.unpack(e + cnt_fmt, raw[n * ent:n * ent + size])[0]
        return tags, nxt

    def _image(self, t):
        w, h = t[256][0], t[257][0]
        tiled = 322 in t
        im = dict(width=w, height=h, tiled=tiled,
                  tw=t[322][0] if tiled else w,
                  th=t[323][0] if tiled else t.get(278, [h])[0],
                  comp=t.get(259, [1])[0], pred=t.get(317, [1])[0],
                  bits=t.get(258, [16])[0], fmt=t.get(339, [1])[0],
                  spp=t.get(277, [1])[0], planar=t.get(284, [1])[0],
                  offsets=t[324] if tiled else t[273], counts=t[325] if tiled else t[279])
        if im['spp'] != 1:
            raise OSError('only single-band height maps are read')
        if im['comp'] not in (1, 8, 32946):
            raise OSError('compression %d is not read' % im['comp'])
        kind = {1: 'u', 2: 'i', 3: 'f'}[im['fmt']]
        im['dtype'] = np.dtype(self.e + kind + str(im['bits'] // 8))
        im['across'] = (w + im['tw'] - 1) // im['tw']
        if 33550 in t:
            im['scale'] = t[33550]
        if 33922 in t:
            im['tie'] = t[33922]
        if 42113 in t:
            try:
                im['nodata'] = float(t[42113].strip())
            except ValueError:
                pass
        if 42112 in t:
            import re
            md = t[42112]
            for key in ('scale', 'offset'):
                m = re.search(r'name="%s"[^>]*>\s*([-+0-9.eE]+)\s*<' % key, md, re.I)
                if m:
                    im['value_' + key] = float(m.group(1))
        return im

    def _table(self, im, which, first, n):
        """n entries of the image's tile (strip) offsets or byte counts, from entry first."""
        v = im[which]
        if v[0] != 'lazy':
            return v[first:first + n]
        _, typ, count, off = v
        fmt, w = _TYPES[typ]
        n = min(n, count - first)
        data = self._read(off + first * w, n * w)
        return list(struct.unpack(self.e + '%d%s' % (n, fmt), data))

    def window(self, level, c0, r0, c1, r1):
        """The pixels of image level in columns c0..c1-1 and rows r0..r1-1 (clipped to the image),
        as float64 with nodata as nan."""
        im = self.images[level]
        W, H = im['width'], im['height']
        c0, r0 = max(0, c0), max(0, r0)
        c1, r1 = min(W, c1), min(H, r1)
        out = np.full((max(r1 - r0, 0), max(c1 - c0, 0)), np.nan)
        if out.size == 0:
            return out
        tw, th = im['tw'], im['th']
        t_c0, t_c1 = c0 // tw, (c1 - 1) // tw
        t_r0, t_r1 = r0 // th, (r1 - 1) // th
        bpp = im['dtype'].itemsize
        jobs = []
        for tr in range(t_r0, t_r1 + 1):
            first = tr * im['across'] + t_c0
            n = t_c1 - t_c0 + 1
            offs = self._table(im, 'offsets', first, n)
            cnts = self._table(im, 'counts', first, n)
            for k, (o, c) in enumerate(zip(offs, cnts)):
                jobs.append((tr, t_c0 + k, o, c))
        # uncompressed strips as wide as the image: read only the columns wanted
        if im['comp'] == 1 and not im['tiled']:
            for tr, tc, o, c in jobs:
                for row in range(max(r0, tr * th), min(r1, (tr + 1) * th)):
                    start = o + ((row - tr * th) * W + c0) * bpp
                    raw = self._read(start, (c1 - c0) * bpp)
                    out[row - r0] = np.frombuffer(raw, im['dtype'])
            return self._values(im, out)
        for (tr, tc, o, c), raw in zip(jobs, self._fetch_all([(o, c) for _, _, o, c in jobs])):
            if c == 0:
                continue
            tile = self._decode(im, raw)
            y0, x0 = tr * th, tc * tw
            ys, ye = max(r0, y0), min(r1, y0 + th)
            xs, xe = max(c0, x0), min(c1, x0 + tw)
            out[ys - r0:ye - r0, xs - c0:xe - c0] = tile[ys - y0:ye - y0, xs - x0:xe - x0]
        return self._values(im, out)

    def rows(self, level, rows, c0, c1):
        """Only the given rows (sorted), columns c0..c1-1, of an uncompressed image stored in
        strips: a map with no overviews (such as the USGS's lunar ones) is read this way, the
        rows the points fall between and no others."""
        im = self.images[level]
        W, th, bpp = im['width'], im['th'], im['dtype'].itemsize
        c0, c1 = max(0, c0), min(W, c1)
        strips = sorted({r // th for r in rows})
        where = {}
        for k in range(0, len(strips), 4096):
            chunk = strips[k:k + 4096]
            lo, hi = chunk[0], chunk[-1]
            offs = self._table(im, 'offsets', lo, hi - lo + 1)
            for st in chunk:
                where[st] = offs[st - lo]
        ranges = [(where[r // th] + ((r % th) * W + c0) * bpp, (c1 - c0) * bpp) for r in rows]
        data = self._fetch_all(ranges)
        out = np.vstack([np.frombuffer(d, im['dtype']) for d in data]).astype(np.float64)
        return self._values(im, out)

    def _fetch_all(self, ranges):
        """Read byte ranges, joining neighbours that lie close together, a few at once."""
        order = sorted(range(len(ranges)), key=lambda i: ranges[i][0])
        groups, cur = [], None
        for i in order:
            o, c = ranges[i]
            if c == 0:
                continue
            if cur and o - (cur[0] + cur[1]) < 32768 and o + c - cur[0] < (8 << 20):
                cur[1] = max(cur[1], o + c - cur[0])
                cur[2].append(i)
            else:
                cur = [o, c, [i]]
                groups.append(cur)
        out = [b''] * len(ranges)

        def one(g):
            data = self._read(g[0], g[1])
            for i in g[2]:
                o, c = ranges[i]
                out[i] = data[o - g[0]:o - g[0] + c]
        if len(groups) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(24) as ex:
                list(ex.map(one, groups))
        else:
            for g in groups:
                one(g)
        return out

    def _decode(self, im, raw):
        if im['comp'] in (8, 32946):
            raw = zlib.decompress(raw)
        tw, th = im['tw'], im['th']
        if not im['tiled']:
            th = len(raw) // (tw * im['dtype'].itemsize)
        bpp = im['dtype'].itemsize
        if im['pred'] == 3:
            b = np.frombuffer(raw, np.uint8)[:th * tw * bpp].reshape(th, tw * bpp)
            b = np.cumsum(b, axis=1, dtype=np.uint8)
            b = b.reshape(th, bpp, tw).transpose(0, 2, 1)       # byte planes, most significant first
            a = np.ascontiguousarray(b).view(np.dtype('>' + im['dtype'].kind + str(bpp))).reshape(th, tw)
        else:
            a = np.frombuffer(raw, im['dtype'])[:th * tw].reshape(th, tw)
            if im['pred'] == 2:
                a = np.cumsum(a, axis=1, dtype=a.dtype)
        if not im['tiled'] and a.shape[0] < im['th']:
            a = np.vstack([a, np.full((im['th'] - a.shape[0], tw), np.nan)])
        return a.astype(np.float64)

    def _values(self, im, a):
        nd = im.get('nodata', self.images[0].get('nodata'))
        if nd is not None:
            a[a == nd] = np.nan
        sc = im.get('value_scale', self.images[0].get('value_scale'))
        of = im.get('value_offset', self.images[0].get('value_offset'))
        if sc is not None:
            a *= sc
        if of is not None:
            a += of
        return a

    def lonlat_to_pixel(self, radius):
        """(lon, lat) in degrees -> fractional (column, row) of the full image, as a function,
        for an equirectangular map whose geotransform is in metres on the sphere of radius, or
        in degrees.  Pixel corners are 0; a pixel's middle is at +0.5."""
        im = self.images[0]
        sx, sy = im['scale'][0], im['scale'][1]
        i, j, _, X, Y, _ = im['tie'][:6]
        deg = abs(sx) < 0.5
        k = 1.0 if deg else radius * math.pi / 180.0
        X0, Y0 = X - i * sx, Y + j * sy

        def f(lon, lat):
            return (lon * k - X0) / sx, (Y0 - lat * k) / sy
        return f


# ------------------------------------------------------------------ heights for an area
_open = {}


def _geotiff(url):
    if url not in _open:
        _open[url] = GeoTIFF(url)
    return _open[url]


def source_for(body, lat0, lat1):
    """The finest source covering latitudes lat0..lat1."""
    for s in BODIES[body]['sources']:
        if s['lat'][0] <= lat0 and lat1 <= s['lat'][1]:
            return s
    return BODIES[body]['sources'][-1]


def area_lonlat(lat, lon, size, points, radius):
    """The latitudes and longitudes of a points x points grid size metres across, centred on lat,
    lon on a sphere, rows south to north (north as it is at the middle): an azimuthal equidistant
    projection, true in distance and direction from the middle, which also works over a pole."""
    c = (points - 1) / 2.0
    s = size / (points - 1)
    yy, xx = np.mgrid[0:points, 0:points]
    x, y = (xx - c) * s, (yy - c) * s
    rho = np.hypot(x, y) / radius
    th = np.arctan2(x, y)
    p0 = math.radians(max(min(lat, 89.9999), -89.9999))
    la = np.arcsin(np.clip(math.sin(p0) * np.cos(rho) + math.cos(p0) * np.sin(rho) * np.cos(th), -1.0, 1.0))
    dl = np.arctan2(np.sin(th) * np.sin(rho) * math.cos(p0), np.cos(rho) - math.sin(p0) * np.sin(la))
    return np.degrees(la), lon + np.degrees(dl)


def fetch_heights(body, lat, lon, size, points, progress=None, tif=None, finer=False):
    """Heights (points x points, rows south to north) of a square area size metres across centred
    on lat, lon (planetocentric, longitude east, any range) on body 'MOON' or 'MARS'.
    Returns (h, spacing, source, bounds, metres per pixel read)."""
    B = BODIES[body]
    R = B['radius']
    lon = (lon + 180.0) % 360.0 - 180.0
    lats, lons = area_lonlat(lat, lon, size, points, R)
    polar = size * 0.7072 >= R * math.radians(90.0 - abs(lat))     # a pole inside the area
    if polar:
        lons = (lons + 180.0) % 360.0 - 180.0
    src = source_for(body, lats.min(), lats.max())
    g = tif or _geotiff(src['url'])
    spacing = size / (points - 1)
    full = g.images[0]
    m_per_px = 2.0 * math.pi * R / full['width']          # at the equator
    # the coarsest overview no coarser than the points (east-west pixels shrink with latitude)
    want = spacing / max(math.cos(math.radians(min(abs(lats.min()), abs(lats.max()), 89.0))), 1e-3) \
        if lats.min() * lats.max() > 0 and not polar else spacing
    level = 0
    for i, im in enumerate(g.images):
        if m_per_px * im['factor'] <= want:
            level = i
    if finer and level > 0:
        level -= 1
    im = g.images[level]
    f = g.lonlat_to_pixel(R)
    # longitudes kept continuous across the map's seam
    col, row = f(lons, lats)
    col, row = col / im['factor'] - 0.5, row / im['factor'] - 0.5
    Wl = im['width']
    c0, c1 = int(math.floor(col.min())), int(math.floor(col.max())) + 2
    r0, r1 = int(math.floor(row.min())), int(math.floor(row.max())) + 2
    if progress:
        progress(0.1)
    r0, r1 = max(r0, 0), min(r1, im['height'])
    if not im['tiled'] and im['comp'] == 1:
        # no overviews: read just the rows the points need
        if spacing >= 2.0 * m_per_px * im['factor']:
            row = np.round(row)          # points far apart: the nearest row is enough, half the reads
            need = np.unique(row.astype(int))
        else:
            need = np.unique(np.concatenate([np.floor(row).astype(int), np.floor(row).astype(int) + 1]))
        need = need[(need >= 0) & (need < im['height'])]

        def read(a, b):
            return g.rows(level, list(need), a, b)
        row = np.searchsorted(need, np.clip(np.floor(row), need[0], need[-1])) + (row - np.floor(row))
        r0 = 0
    else:
        def read(a, b):
            return g.window(level, a, r0, b, r1)
    if c0 < 0:          # the area crosses the map's west edge: the end of the map, then its start
        win = np.hstack([read(c0 + Wl, Wl), read(0, c1)])
    elif c1 > Wl:       # its east edge
        win = np.hstack([read(c0, Wl), read(0, c1 - Wl)])
    else:
        win = read(c0, c1)
    r0c = r0
    if progress:
        progress(0.9)
    good = np.isfinite(win)
    if not good.any():
        raise ValueError('The map has no heights here')
    if not good.all():
        win = _fill(win, good)
    x, y = col - c0, row - r0c
    x = np.clip(x, 0, win.shape[1] - 1.001)
    y = np.clip(y, 0, win.shape[0] - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    h = (win[y0, x0] * (1 - fx) * (1 - fy) + win[y0, x0 + 1] * fx * (1 - fy)
         + win[y0 + 1, x0] * (1 - fx) * fy + win[y0 + 1, x0 + 1] * fx * fy)
    bounds = (float(lats.min()), float(lats.max()), float(lons.min()), float(lons.max()))
    return h, spacing, src, bounds, m_per_px * im['factor']


def _fill(a, good):
    """Missing heights from their nearest neighbours along rows and columns."""
    a = a.copy()
    fill = np.nanmean(a)
    for axis in (1, 0):
        b = a if axis == 1 else a.T
        for r in range(b.shape[0]):
            row = b[r]
            ok = np.isfinite(row)
            if ok.any() and not ok.all():
                idx = np.arange(row.size)
                row[~ok] = np.interp(idx[~ok], idx[ok], row[ok])
    a[~np.isfinite(a)] = fill
    return a


# ------------------------------------------------------------------ the sun
OBLIQUITY = math.radians(23.43928)     # J2000
AU = 149597870.7                       # km

# JPL approximate elements, 1800-2050 (Standish): a, e, I, L, long. peri., long. node, and rates per century
_ELEMENTS = {
    'EMB': ((1.00000261, 0.01671123, -0.00001531, 100.46457166, 102.93768193, 0.0),
            (0.00000562, -0.00004392, -0.01294668, 35999.37244981, 0.32327364, 0.0)),
    'MARS': ((1.52371034, 0.09339410, 1.84969142, -4.55343205, -23.94362959, 49.55953891),
             (0.00001847, 0.00007882, -0.00813131, 19140.30268499, 0.44441088, -0.29257343)),
    'MERCURY': ((0.38709927, 0.20563593, 7.00497902, 252.25032350, 77.45779628, 48.33076593),
                (0.00000037, 0.00001906, -0.00594749, 149472.67411175, 0.16047689, -0.12534081)),
    'VENUS': ((0.72333566, 0.00677672, 3.39467605, 181.97909950, 131.60246718, 76.67984255),
              (0.00000390, -0.00004107, -0.00078890, 58517.81538729, 0.00268329, -0.27769418)),
    'JUPITER': ((5.20288700, 0.04838624, 1.30439695, 34.39644051, 14.72847983, 100.47390909),
                (-0.00011607, -0.00013253, -0.00183714, 3034.74612775, 0.21252668, 0.20469106)),
    'SATURN': ((9.53667594, 0.05386179, 2.48599187, 49.95424423, 92.59887831, 113.66242448),
               (-0.00125060, -0.00050991, 0.00193609, 1222.49362201, -0.41897216, -0.28867794)),
}


def _helio(planet, T):
    """Heliocentric ecliptic J2000 position (km) from the approximate elements."""
    el, rate = _ELEMENTS[planet]
    a, e, I, L, wbar, node = [el[i] + rate[i] * T for i in range(6)]
    w = wbar - node
    M = math.radians((L - wbar + 180.0) % 360.0 - 180.0)
    E = M + e * math.sin(M)
    for _ in range(10):
        E -= (E - e * math.sin(E) - M) / (1 - e * math.cos(E))
    xp, yp = a * (math.cos(E) - e), a * math.sqrt(1 - e * e) * math.sin(E)
    w, node, I = math.radians(w), math.radians(node), math.radians(I)
    cw, sw, cn, sn, ci, si = math.cos(w), math.sin(w), math.cos(node), math.sin(node), math.cos(I), math.sin(I)
    x = (cw * cn - sw * sn * ci) * xp + (-sw * cn - cw * sn * ci) * yp
    y = (cw * sn + sw * cn * ci) * xp + (-sw * sn + cw * cn * ci) * yp
    z = (sw * si) * xp + (cw * si) * yp
    return (x * AU, y * AU, z * AU)


def _moon_geo(T):
    """The Moon's geocentric ecliptic position (km), the Astronomical Almanac's low-precision
    formula (a few tenths of a degree, which moves the sun as seen from the Moon by a thousandth)."""
    d = math.radians

    def s(a, b):
        return math.sin(d(a + b * T))

    def c(a, b):
        return math.cos(d(a + b * T))
    lam = (218.32 + 481267.881 * T + 6.29 * s(135.0, 477198.87) - 1.27 * s(259.3, -413335.36)
           + 0.66 * s(235.7, 890534.22) + 0.21 * s(269.9, 954397.74) - 0.19 * s(357.5, 35999.05)
           - 0.11 * s(186.5, 966404.03))
    bet = 5.13 * s(93.3, 483202.02) + 0.28 * s(228.2, 960400.89) - 0.28 * s(318.3, 6003.15) - 0.17 * s(217.6, -407332.21)
    par = (0.9508 + 0.0518 * c(135.0, 477198.87) + 0.0095 * c(259.3, -413335.36)
           + 0.0078 * c(235.7, 890534.22) + 0.0028 * c(269.9, 954397.74))
    r = 6378.14 / math.sin(d(par))
    lam, bet = d(lam), d(bet)
    return (r * math.cos(bet) * math.cos(lam), r * math.cos(bet) * math.sin(lam), r * math.sin(bet))


def _orientation(body, T, dd):
    """IAU pole (right ascension, declination) and prime meridian angle W, degrees."""
    S, C = (lambda x: math.sin(math.radians(x))), (lambda x: math.cos(math.radians(x)))
    if body == 'MARS':      # IAU 2015 (Archinal et al. 2018)
        a = (317.269202 - 0.10927547 * T + 0.000068 * S(198.991226 + 19139.4819985 * T)
             + 0.000238 * S(226.292679 + 38280.8511281 * T) + 0.000052 * S(249.663391 + 57420.7251593 * T)
             + 0.000009 * S(266.183510 + 76560.6367950 * T) + 0.419057 * S(79.398797 + 0.5042615 * T))
        dl = (54.432516 - 0.05827105 * T + 0.000051 * C(122.433576 + 19139.9407476 * T)
              + 0.000141 * C(43.058401 + 38280.8753272 * T) + 0.000031 * C(57.663379 + 57420.7517205 * T)
              + 0.000005 * C(79.476401 + 76560.6495004 * T) + 1.591274 * C(166.325722 + 0.5042615 * T))
        W = (176.049863 + 350.891982443297 * dd + 0.000145 * S(129.071773 + 19140.0328244 * T)
             + 0.000157 * S(36.352167 + 38281.0473591 * T) + 0.000040 * S(56.668646 + 57420.9295360 * T)
             + 0.000001 * S(67.364003 + 76560.2552215 * T) + 0.000001 * S(104.792680 + 95700.4387578 * T)
             + 0.584542 * S(95.391654 + 0.5042615 * T))
        return a, dl, W
    E = [None,
         125.045 - 0.0529921 * dd, 250.089 - 0.1059842 * dd, 260.008 + 13.0120009 * dd,
         176.625 + 13.3407154 * dd, 357.529 + 0.9856003 * dd, 311.589 + 26.4057084 * dd,
         134.963 + 13.0649930 * dd, 276.617 + 0.3287146 * dd, 34.226 + 1.7484877 * dd,
         15.134 - 0.1589763 * dd, 119.743 + 0.0036096 * dd, 239.961 + 0.1643573 * dd,
         25.053 + 12.9590088 * dd]
    a = (269.9949 + 0.0031 * T - 3.8787 * S(E[1]) - 0.1204 * S(E[2]) + 0.0700 * S(E[3]) - 0.0172 * S(E[4])
         + 0.0072 * S(E[6]) - 0.0052 * S(E[10]) + 0.0043 * S(E[13]))
    dl = (66.5392 + 0.0130 * T + 1.5419 * C(E[1]) + 0.0239 * C(E[2]) - 0.0278 * C(E[3]) + 0.0068 * C(E[4])
          - 0.0029 * C(E[6]) + 0.0009 * C(E[7]) + 0.0008 * C(E[10]) - 0.0009 * C(E[13]))
    W = (38.3213 + 13.17635815 * dd - 1.4e-12 * dd * dd + 3.5610 * S(E[1]) + 0.1208 * S(E[2])
         - 0.0642 * S(E[3]) + 0.0158 * S(E[4]) + 0.0252 * S(E[5]) - 0.0066 * S(E[6]) - 0.0047 * S(E[7])
         - 0.0046 * S(E[8]) + 0.0028 * S(E[9]) + 0.0052 * S(E[10]) + 0.0040 * S(E[11]) + 0.0019 * S(E[12])
         - 0.0044 * S(E[13]))
    return a, dl, W


def _days(when):
    """Days and Julian centuries (TT, about) from J2000 for an aware or UTC datetime."""
    import datetime
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    j2000 = datetime.datetime(2000, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)
    dd = (when - j2000).total_seconds() / 86400.0 + 69.184 / 86400.0
    return dd, dd / 36525.0


def sun_in_body(body, when):
    """Unit vector to the sun in the body's own frame (x to longitude 0, z to the north pole),
    and the distance to it (km)."""
    dd, T = _days(when)
    # the sun barely moves about the solar system's middle in a light time, so where it is now
    # is where it was when the light left
    if body == 'MARS':
        p = _helio('MARS', T)
    else:
        emb = _helio('EMB', T)
        m = _moon_geo(T)
        f = 81.3005 / 82.3005
        p = (emb[0] + m[0] * f, emb[1] + m[1] * f, emb[2] + m[2] * f)
    r = math.sqrt(sum(v * v for v in p))
    x, y, z = (-p[0] / r, -p[1] / r, -p[2] / r)            # body to sun, ecliptic J2000
    ce, se = math.cos(OBLIQUITY), math.sin(OBLIQUITY)
    v = (x, y * ce - z * se, y * se + z * ce)              # equatorial (ICRF)
    a, dl, W = _orientation(body, T, dd)
    a, dl, W = math.radians(a), math.radians(dl), math.radians(W % 360.0)
    # ICRF -> body: Rz(W) Rx(90 - dec) Rz(90 + ra)
    def rz(t, u):
        c, s = math.cos(t), math.sin(t)
        return (c * u[0] + s * u[1], -s * u[0] + c * u[1], u[2])

    def rx(t, u):
        c, s = math.cos(t), math.sin(t)
        return (u[0], c * u[1] + s * u[2], -s * u[1] + c * u[2])
    v = rz(W, rx(math.pi / 2 - dl, rz(math.pi / 2 + a, v)))
    return v, r


def sun_position(body, lat, lon, when):
    """(azimuth clockwise from north, elevation), degrees, of the sun's middle seen from lat,
    lon (planetocentric, east longitude) on the Moon or Mars at when (a datetime, UTC if naive).
    No refraction."""
    v, r = sun_in_body(body, when)
    la, lo = math.radians(lat), math.radians(lon)
    up = (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la))
    east = (-math.sin(lo), math.cos(lo), 0.0)
    north = (-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la))
    u = sum(v[i] * up[i] for i in range(3))
    e = sum(v[i] * east[i] for i in range(3))
    n = sum(v[i] * north[i] for i in range(3))
    return math.degrees(math.atan2(e, n)) % 360.0, math.degrees(math.asin(max(-1.0, min(1.0, u))))


def local_solar_time(body, lon, when):
    """The local true solar time at east longitude lon, in the body's own hours (a 24th of its
    solar day): noon when the sun crosses the meridian."""
    v, _ = sun_in_body(body, when)
    sun_lon = math.degrees(math.atan2(v[1], v[0]))
    return (12.0 + (lon - sun_lon) / 15.0) % 24.0


def sun_diameter(body, when):
    """The sun's apparent diameter, degrees."""
    _, r = sun_in_body(body, when)
    return math.degrees(2.0 * math.asin(695700.0 / r))
