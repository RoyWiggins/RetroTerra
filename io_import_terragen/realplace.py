"""Real places: a landscape from real elevations for an area of the Earth, the Moon or Mars, and
the sun's place in the sky for a date and time there (planets.py has the Moon and Mars).

Heights come from the Terrain Tiles on the Registry of Open Data on AWS
(https://registry.opendata.aws/terrain-tiles/), a global mosaic in Web Mercator tiles, read in
their Terrarium encoding (height = R * 256 + G + B / 256 - 32768 metres).  The tiles are free and
need no key.  They merge many sources, best first where they overlap, so how fine the data
really is depends on where you are (see SOURCES); each zoom level halves the tiles' own spacing,
and past the source's own spacing the finer tiles are only interpolated.  The add-on reads tiles
only when Blender is allowed online access (Preferences > System > Network), and keeps them on disk
so a place is fetched once.

The sun's place is the NOAA solar calculator's (the Astronomical Algorithms of Jean Meeus, as
used in https://gml.noaa.gov/grad/solcalc/), with its refraction near the horizon: good to about
a hundredth of a degree for years 1800 to 2100.  Its azimuth is the compass bearing, clockwise
from north, which is the heading Terragen's sun takes.
"""
import math
import os
import datetime

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

from . import atmosphere, build, cover, foliage, formats, landscape, nightsky, planets, water_effects

URL = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'
TILE = 256
EARTH_C = 40075016.686          # metres round the equator (Web Mercator's sphere)
MAX_ZOOM = 15                   # the finest the tiles go
SEA_FLOOR = -30.0               # metres: the sea floor at least this deep, so it doesn't show through the water
MAX_TILES = 1600                # the most tiles one landscape reads (about 160 MB to fetch)

# The tiles' sources (tilezen/joerd), the regions they cover (lat south, lat north, lon west, lon
# east; rough boxes) and the credit each asks for.  Global sources are always credited.
SOURCES = [
    ('United States (3DEP, about 10 m, 3 m in places)', [(24.0, 50.0, -125.0, -66.0), (51.0, 72.0, -170.0, -129.0),
                                                        (18.5, 22.5, -161.0, -154.0)],
     '3DEP data courtesy of the U.S. Geological Survey'),
    ('Canada (CDEM, about 20 m)', [(49.0, 84.0, -141.0, -52.0), (41.6, 49.0, -95.2, -52.0)],
     'Canada terrain data contains information licensed under the Open Government Licence - Canada'),
    ('Europe (EU-DEM, about 25 m)', [(34.0, 72.0, -25.0, 45.0)],
     'Europe terrain data produced using Copernicus data and information funded by the European Union - EU-DEM layers'),
    ('United Kingdom (LIDAR, 2 m where flown)', [(49.8, 61.0, -8.7, 2.0)],
     'United Kingdom terrain data (c) Environment Agency copyright and/or database right 2015. All rights reserved'),
    ('Norway (Kartverket, 10 m)', [(57.8, 71.5, 4.0, 31.5)], 'Norway terrain data (c) Kartverket'),
    ('Austria (DGM)', [(46.3, 49.1, 9.5, 17.2)],
     'Austria terrain data (c) offene Daten Osterreichs - Digitales Gelandemodell (DGM) Osterreich'),
    ('Mexico (INEGI)', [(14.5, 32.8, -118.5, -86.5)], 'Mexico terrain data source: INEGI, Continental relief, 2016'),
    ('Australia (Geoscience Australia, 5 m where flown)', [(-44.0, -10.0, 112.0, 154.0)],
     'Australia terrain data (c) Commonwealth of Australia (Geoscience Australia) 2017'),
    ('New Zealand (LINZ, 8 m)', [(-47.5, -34.0, 166.0, 179.0)],
     'New Zealand terrain data Copyright 2011 Crown copyright (c) Land Information New Zealand and the '
     'New Zealand Government (All rights reserved)'),
    ('Arctic (ArcticDEM)', [(60.0, 90.0, -180.0, 180.0)],
     'ArcticDEM terrain data DEM(s) were created from DigitalGlobe, Inc., imagery and funded under National '
     'Science Foundation awards 1043681, 1559691, and 1542736'),
]
GLOBAL_CREDIT = ('SRTM and GMTED2010 data courtesy of the U.S. Geological Survey; '
                 'Global ETOPO1 terrain data U.S. National Oceanic and Atmospheric Administration')


def credits_for(lat0, lat1, lon0, lon1):
    """The sources whose rough region (a box or two each) the area may touch, and the credit lines
    to give: near a border it may name a source the tiles don't use there."""
    names, lines = [], []
    for name, boxes, credit in SOURCES:
        if any(not (lat1 < s or lat0 > n or lon1 < w or lon0 > e) for s, n, w, e in boxes):
            names.append(name)
            lines.append(credit)
    lines.append(GLOBAL_CREDIT)
    return names, lines


# ------------------------------------------------------------------ the sun
def sun_position(lat, lon, when):
    """The sun's (azimuth, elevation) in degrees seen from lat, lon (degrees, east positive) at
    when, an aware datetime (or a naive one taken as UTC).  Azimuth is clockwise from north;
    elevation includes the atmosphere's refraction, as NOAA's calculator gives it."""
    if when.tzinfo is not None:
        when = when.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    # Julian day (UTC)
    y, m = when.year, when.month
    d = when.day + (when.hour + (when.minute + (when.second + when.microsecond / 1e6) / 60.0) / 60.0) / 24.0
    if m <= 2:
        y -= 1
        m += 12
    a = y // 100
    b = 2 - a + a // 4
    jd = math.floor(365.25 * (y + 4716)) + math.floor(30.6001 * (m + 1)) + d + b - 1524.5
    t = (jd - 2451545.0) / 36525.0
    # the sun's geometry (Meeus, as NOAA)
    l0 = (280.46646 + t * (36000.76983 + 0.0003032 * t)) % 360.0
    m_ = 357.52911 + t * (35999.05029 - 0.0001537 * t)
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    mr = math.radians(m_)
    c = (math.sin(mr) * (1.914602 - t * (0.004817 + 0.000014 * t)) + math.sin(2 * mr) * (0.019993 - 0.000101 * t)
         + math.sin(3 * mr) * 0.000289)
    true_long = l0 + c
    omega = 125.04 - 1934.136 * t
    app_long = true_long - 0.00569 - 0.00478 * math.sin(math.radians(omega))
    eps0 = 23.0 + (26.0 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60.0) / 60.0
    eps = eps0 + 0.00256 * math.cos(math.radians(omega))
    decl = math.asin(math.sin(math.radians(eps)) * math.sin(math.radians(app_long)))
    yv = math.tan(math.radians(eps) / 2.0) ** 2
    l0r = math.radians(l0)
    eq_time = 4.0 * math.degrees(yv * math.sin(2 * l0r) - 2 * e * math.sin(mr) + 4 * e * yv * math.sin(mr) * math.cos(2 * l0r)
                                 - 0.5 * yv * yv * math.sin(4 * l0r) - 1.25 * e * e * math.sin(2 * mr))   # minutes
    minutes = when.hour * 60.0 + when.minute + (when.second + when.microsecond / 1e6) / 60.0
    tst = (minutes + eq_time + 4.0 * lon) % 1440.0
    ha = tst / 4.0 - 180.0 if tst >= 0 else tst / 4.0 + 180.0
    latr, har = math.radians(lat), math.radians(ha)
    cos_z = math.sin(latr) * math.sin(decl) + math.cos(latr) * math.cos(decl) * math.cos(har)
    zen = math.degrees(math.acos(max(-1.0, min(1.0, cos_z))))
    elev = 90.0 - zen
    # refraction (NOAA's approximation), in degrees
    if elev > 85.0:
        refr = 0.0
    else:
        te = math.tan(math.radians(elev))
        if elev > 5.0:
            refr = 58.1 / te - 0.07 / te ** 3 + 0.000086 / te ** 5
        elif elev > -0.575:
            refr = 1735.0 + elev * (-518.2 + elev * (103.4 + elev * (-12.79 + elev * 0.711)))
        else:
            refr = -20.772 / te
        refr /= 3600.0
    # azimuth, clockwise from north
    sz = math.sin(math.radians(zen))
    if abs(sz) < 1e-9:
        az = 180.0 if lat > math.degrees(decl) else 0.0
    else:
        ca = (math.sin(latr) * cos_z - math.sin(decl)) / (math.cos(latr) * sz)
        az = math.degrees(math.acos(max(-1.0, min(1.0, ca))))
        az = (az + 180.0) % 360.0 if ha > 0 else (540.0 - az) % 360.0
    return az, elev + refr


def local_time(year, month, day, hour, minute, zone='', utc_offset=0.0, dst=False):
    """An aware datetime: in the time zone named zone (an IANA name such as America/Los_Angeles,
    which knows its own daylight saving), or, with no name, at utc_offset hours (plus one for
    daylight saving)."""
    naive = datetime.datetime(int(year), int(month), int(day), int(hour), int(minute))
    if zone:
        from zoneinfo import ZoneInfo
        return naive.replace(tzinfo=ZoneInfo(zone))
    return naive.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=utc_offset + (1.0 if dst else 0.0))))


def zone_works(zone):
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(zone)
        return True
    except Exception:
        return False


# ------------------------------------------------------------------ the heights
def _merc(lat, lon, z):
    n = TILE * 2 ** z
    x = (lon + 180.0) / 360.0 * n
    y = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    return x, y


def _unmerc_lat(py, z):
    n = TILE * 2 ** z
    return math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * py / n))))


def cache_dir():
    try:
        return bpy.utils.extension_path_user(__package__, path='tiles', create=True)
    except Exception:
        d = os.path.join(bpy.utils.user_resource('DATAFILES', path='terragen_tiles', create=True))
        os.makedirs(d, exist_ok=True)
        return d


def zoom_for(lat, spacing):
    """The coarsest tile zoom whose own spacing is no more than spacing metres at lat."""
    for z in range(0, MAX_ZOOM + 1):
        if EARTH_C * math.cos(math.radians(lat)) / (TILE * 2 ** z) <= spacing:
            return z
    return MAX_ZOOM


def fetch_heights(lat, lon, size, points, zoom=None, progress=None, fetch=None):
    """Heights (metres, numpy points x points, rows south to north) on a square size metres
    across centred on lat, lon, sampled every size / (points - 1) metres, bilinearly from the
    tiles at zoom (by default the coarsest at least as fine as that spacing).  Returns
    (heights, spacing, zoom, bounds) with bounds (lat0, lat1, lon0, lon1)."""
    import numpy as np
    spacing = size / (points - 1)
    z = zoom_for(lat, spacing) if zoom is None else int(zoom)
    # the points' places: a square in metres on the ground at lat (east and north of the middle)
    half = size / 2.0
    offs = np.linspace(-half, half, points)
    lats = lat + np.degrees(offs / 6371008.8)
    lons = lon + np.degrees(offs / (6371008.8 * math.cos(math.radians(lat))))
    n = TILE * 2 ** z
    px = (lons + 180.0) / 360.0 * n - 0.5
    py = (1.0 - np.arcsinh(np.tan(np.radians(lats))) / math.pi) / 2.0 * n - 0.5
    tx0, tx1 = int(math.floor(px.min() / TILE)), int(math.floor((px.max() + 1) / TILE))
    ty0, ty1 = int(math.floor(py.min() / TILE)), int(math.floor((py.max() + 1) / TILE))
    count = (tx1 - tx0 + 1) * (ty1 - ty0 + 1)
    if count > MAX_TILES:
        raise ValueError('%d tiles is too many: make the area smaller, or use fewer points' % count)
    big = np.zeros(((ty1 - ty0 + 1) * TILE, (tx1 - tx0 + 1) * TILE), np.float32)
    get = fetch or _tile
    k = 0
    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            big[(ty - ty0) * TILE:(ty - ty0 + 1) * TILE, (tx - tx0) * TILE:(tx - tx0 + 1) * TILE] = get(z, tx % (2 ** z), ty)
            k += 1
            if progress:
                progress(k / count)
    # bilinear samples: rows go north to south in the tiles, south to north in the grid
    gx = np.clip(px - tx0 * TILE, 0, big.shape[1] - 1.001)
    gy = np.clip(py - ty0 * TILE, 0, big.shape[0] - 1.001)
    X, Y = np.meshgrid(gx, gy)
    x0, y0 = np.floor(X).astype(int), np.floor(Y).astype(int)
    fx, fy = X - x0, Y - y0
    h = (big[y0, x0] * (1 - fx) * (1 - fy) + big[y0, x0 + 1] * fx * (1 - fy)
         + big[y0 + 1, x0] * (1 - fx) * fy + big[y0 + 1, x0 + 1] * fx * fy)
    return h.astype(np.float64), spacing, z, (float(lats.min()), float(lats.max()), float(lons.min()), float(lons.max()))


def _tile(z, x, y):
    """One tile's heights (256 x 256 float32, rows north to south), from the cache or the web."""
    import numpy as np
    p = os.path.join(cache_dir(), '%d_%d_%d.png' % (z, x, y))
    if not os.path.exists(p):
        if not getattr(bpy.app, 'online_access', True):
            raise PermissionError('Blender is not allowed online: turn on Allow Online Access in '
                                  'Preferences > System > Network to fetch heights')
        import urllib.request
        data = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(URL.format(z=z, x=x, y=y), headers={'User-Agent': 'RetroTerra Blender add-on'})
                with urllib.request.urlopen(req, timeout=60) as f:
                    data = f.read()
                break
            except Exception as e:
                last = e
        if data is None:
            raise OSError('could not fetch elevation tile %d/%d/%d: %s' % (z, x, y, last))
        tmp = p + '.part'
        with open(tmp, 'wb') as f:
            f.write(data)
        os.replace(tmp, p)
    img = bpy.data.images.load(p, check_existing=False)
    try:
        w, hgt = img.size
        px = np.empty(w * hgt * 4, np.float32)
        img.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(img)
    # Blender's pixels are 0..1, rows bottom to top; the encoding wants the bytes
    px = np.round(px.reshape(hgt, w, 4)[::-1, :, :3] * 255.0)
    return (px[..., 0] * 256.0 + px[..., 1] + px[..., 2] / 256.0 - 32768.0).astype(np.float32)


def curve(h, spacing, radius=6371000.0 / 0.87):
    """Lower the heights by the Earth's curve about the middle (with light's usual bend, k = 0.13),
    as a camera near the middle sees it."""
    import numpy as np
    n = h.shape[0]
    c = (n - 1) / 2.0
    yy, xx = np.mgrid[0:n, 0:h.shape[1]]
    return h - ((xx - c) ** 2 + (yy - c) ** 2) * spacing * spacing / (2.0 * radius)


# ------------------------------------------------------------------ settings shared by the tools
SUN_MODES = [('DATE', 'Date and time', "The sun's real place at this place, date and time"),
             ('MANUAL', 'Heading and altitude', 'Set the sun yourself'),
             ('ATMOSPHERE', 'From atmosphere', "The atmosphere preset's own sun")]


BODIES = [('EARTH', 'Earth', 'Heights from the Terrain Tiles on AWS'),
          ('MOON', 'Moon', "Heights from NASA's LOLA and JAXA's Kaguya, via the USGS"),
          ('MARS', 'Mars', "Heights from MIT's MESA, on AWS")]


def _sun_props():
    return dict(
        body=EnumProperty(name='Body', items=BODIES, default='EARTH',
                          description='The world the place is on: longitudes are east, latitudes planetocentric'),
        sun_mode=EnumProperty(name='Sun', items=SUN_MODES, default='DATE'),
        year=IntProperty(name='Year', default=2026, min=1800, max=2100),
        month=IntProperty(name='Month', default=7, min=1, max=12),
        day=IntProperty(name='Day', default=15, min=1, max=31),
        hour=IntProperty(name='Hour', default=10, min=0, max=23),
        minute=IntProperty(name='Minute', default=0, min=0, max=59),
        zone=StringProperty(name='Time zone', default='',
                            description='An IANA time zone name such as America/Los_Angeles or Europe/Zurich, '
                                        'which knows its own daylight saving. Leave it empty to give the offset from UTC'),
        utc_offset=FloatProperty(name='UTC offset', default=0.0, min=-14.0, max=14.0, step=50,
                                 description='Hours ahead of UTC (negative to the west) when no time zone is named'),
        dst=BoolProperty(name='Daylight saving', default=False,
                         description='An hour ahead of the offset, when no time zone is named'),
        sun_heading=FloatProperty(name='Sun heading', default=135.0, min=-180.0, max=360.0,
                                  description='Compass bearing of the sun, clockwise from north'),
        sun_alt=FloatProperty(name='Sun altitude', default=35.0, min=-10.0, max=90.0),
    )


def when_of(p):
    """The moment the settings name: on the Earth in their time zone, elsewhere in UTC."""
    if p.body == 'EARTH':
        return local_time(p.year, p.month, p.day, p.hour, p.minute, p.zone.strip(), p.utc_offset, p.dst)
    return datetime.datetime(p.year, p.month, p.day, p.hour, p.minute, tzinfo=datetime.timezone.utc)


def sun_at(body, lat, lon, when):
    if body == 'EARTH':
        return sun_position(lat, lon, when)
    return planets.sun_position(body, lat, lon, when)


def sun_of(p, lat, lon):
    """(heading, altitude) from a property holder with the sun settings, or None (atmosphere's)."""
    if p.sun_mode == 'ATMOSPHERE':
        return None
    if p.sun_mode == 'MANUAL':
        return p.sun_heading, p.sun_alt
    return sun_at(p.body, lat, lon, when_of(p))


def _draw_time(layout, p):
    """The date, time and time zone (UTC off the Earth)."""
    row = layout.row(align=True)
    row.prop(p, 'year', text='')
    row.prop(p, 'month', text='')
    row.prop(p, 'day', text='')
    row = layout.row(align=True)
    row.prop(p, 'hour')
    row.prop(p, 'minute')
    if p.body != 'EARTH':
        layout.label(text='Time on the Earth, UTC')
        return True
    layout.prop(p, 'zone')
    if p.zone.strip():
        if not zone_works(p.zone.strip()):
            layout.label(text="Blender doesn't know this time zone", icon='ERROR')
            return False
    else:
        row = layout.row(align=True)
        row.prop(p, 'utc_offset')
        row.prop(p, 'dst')
    return True


def _sun_lines(layout, p, lat, lon):
    """The sun's bearing and height for the settings, and off the Earth the local solar time."""
    try:
        when = when_of(p)
        az, el = sun_at(p.body, lat, lon, when)
        layout.label(text='Sun %.1f° from north, %.1f° up' % (az, el), icon='LIGHT_SUN')
        if p.body != 'EARTH':
            layout.label(text='Local solar time %s' % _hhmm(planets.local_solar_time(p.body, lon, when)))
        if el < (-0.83 if p.body == 'EARTH' else -0.27):
            layout.label(text='The sun is below the horizon', icon='INFO')
    except Exception as e:
        layout.label(text=str(e), icon='ERROR')


def _hhmm(h):
    m = int(round(h * 60.0)) % 1440
    return '%02d:%02d' % (m // 60, m % 60)


def _draw_sun(layout, p):
    layout.prop(p, 'sun_mode')
    if p.sun_mode == 'DATE':
        _draw_time(layout, p)
    elif p.sun_mode == 'MANUAL':
        layout.prop(p, 'sun_heading')
        layout.prop(p, 'sun_alt')


# ------------------------------------------------------------------ Add > Terragen Real Place
def body_surface(body):
    """Ground cover for the Moon and Mars when none is chosen: Mars's own preset, and for the
    Moon that preset's layers in the greys of the lunar soil (an albedo of about 0.12)."""
    layers = formats.read_srf(os.path.join(landscape.PRESETS, 'MartianPlain2.srf'))
    if body == 'MOON':
        for L, c in zip(layers, ((0.085, 0.083, 0.080), (0.115, 0.112, 0.108), (0.15, 0.146, 0.14))):
            L.colour = c
    return layers


def body_atmosphere(body):
    """The air for the Moon and Mars when none is chosen.  Mars: the colours of Terragen's Mars
    preset, with its dust thinned to about 90 km of seeing at the ground and spread to about the
    height of Mars's own air (a scale height of 11 km), since its haze is made for close views.
    The Moon: none at all (a black sky, white sunlight, and only a little light back off the
    ground)."""
    atm = formats.read_chunks(os.path.join(landscape.PRESETS, 'Mars6_average.atm'))
    atm['ATLI']['SUN ']['DIAM'] = 0.53 if body == 'MOON' else 0.35
    if body == 'MARS':
        atm['ATLI']['GHAZ'].update({'HVAL': 0.08, 'HHH ': 256.0, 'BVAL': 0.01, 'BHH ': 256.0,
                                    'RVAL': 0.05, 'RHH ': 256.0})
        atm['ATLI']['BGLI']['BRSC'] = 0.25        # thinner air, less light from the sky
    if body == 'MOON':
        a = atm['ATLI']
        a['SUN '].update({'LIGC': (1.0, 0.98, 0.95), 'DIFC': (0.30, 0.29, 0.28), 'STRE': 2.0})
        a['BGLI'].update({'BRSC': 0.06, 'UPSC': (0.12, 0.117, 0.112), 'SDSC': (0.12, 0.117, 0.112)})
        a['LITA'].update({'CLDS': 0.0, 'GLOA': 0.0})
        a['GHAZ'].update({'HVAL': 0.0, 'BVAL': 0.0, 'RVAL': 0.0})
    return atm


class ADD_OT_terragen_real(bpy.types.Operator):
    """Make a landscape from real elevations for an area of the Earth, the Moon or Mars, read from
    the web, with the sun where it stands there at a date and time"""
    bl_idname = 'object.terragen_real_add'
    bl_label = 'Terragen Real Place'
    bl_options = {'REGISTER', 'UNDO', 'PRESET'}

    latitude: FloatProperty(name='Latitude', default=47.8013, min=-90.0, max=90.0, precision=5,
                            description='Of the middle of the area, degrees north (negative south); '
                                        'on the Earth within 85 degrees')
    longitude: FloatProperty(name='Longitude', default=-123.7108, min=-180.0, max=360.0, precision=5,
                             description='Of the middle of the area, degrees east (negative west, or 180 to 360 '
                                         'as on maps of Mars)')
    area: FloatProperty(name='Across', default=20.0, min=0.2, max=500.0, unit='NONE',
                        description='The width of the square area, kilometres')
    size: EnumProperty(name='Points', default='1025', items=[
        ('257', '257 points', ''), ('513', '513 points', ''), ('1025', '1025 points', ''),
        ('2049', '2049 points', 'Made as a large terrain'), ('4097', '4097 points', 'Made as a large terrain')])
    detail: EnumProperty(name='Tile detail', default='AUTO', items=[
        ('AUTO', 'To the spacing', 'The tiles whose own spacing is no coarser than the points\''),
        ('FINER', 'One finer', 'One zoom level finer than that, for a little more detail between the points')])
    curvature: BoolProperty(name="Planet's curve", default=True,
                            description='Lower the land with distance from the middle as the world curves away')
    surface: EnumProperty(name='Ground cover', items=landscape.SURFACES, default='DEFAULT')
    atmosphere: EnumProperty(name='Atmosphere', items=landscape.ATMOSPHERES, default='DEFAULT')
    sea: BoolProperty(name='Sea at sea level', default=True,
                      description='Water at 0 m, over the sea and any land below sea level')
    horizon_water: BoolProperty(name='Water to the horizon', default=False)
    clouds: BoolProperty(name='Clouds', default=False)
    cloud_height: FloatProperty(name='Cloud height', default=0.0, min=0.0, max=20000.0, unit='LENGTH',
                                description="Of the cloud layer above sea level; 0: the atmosphere's own height "
                                            "(for Terragen's usual 30 m grid) above the area's middle ground, "
                                            "and at least 300 m over its highest point")
    foliage: BoolProperty(name='Foliage', default=False)
    twilight: BoolProperty(name='Twilight sky', default=True, description="Light the air by where the sun's own rays reach it, so the sky keeps a sunset's glow toward the sun, the Earth's shadow and the pink band above it after the sun has gone down (Terragen's own sky goes one plain colour all round once the sun sets). The atmosphere's colours, haze, sunset reddening, glow and sky light all still apply; a little slower to prepare")
    night_sky: BoolProperty(name='Night sky', default=True,
                            description='With the sun set by date and time: the stars, the Milky Way and the Moon '
                                        'where they stand, a sky that darkens through twilight, and moonlight')
    __annotations__.update(_sun_props())

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.prop(self, 'body')
        col = lay.column(align=True)
        col.prop(self, 'latitude')
        col.prop(self, 'longitude')
        col = lay.column(align=True)
        col.prop(self, 'area', text='Across (km)')
        col.prop(self, 'size')
        col.prop(self, 'detail')
        spacing = self.area * 1000.0 / (int(self.size) - 1)
        lay.label(text='A point every %.1f m' % spacing)
        if self.body != 'EARTH':
            src = planets.source_for(self.body, max(self.latitude - 0.5, -90.0), min(self.latitude + 0.5, 90.0))
            lay.label(text=src['name'])
        lay.prop(self, 'curvature')
        lay.prop(self, 'surface')
        lay.prop(self, 'atmosphere')
        if self.body != 'EARTH' and 'DEFAULT' in (self.surface, self.atmosphere):
            lay.label(text="Default: the %s's own" % self.body.title())
        _draw_sun(lay, self)
        if self.sun_mode == 'DATE':
            _sun_lines(lay, self, self.latitude, self.longitude)
            lay.prop(self, 'night_sky')
        if self.body == 'EARTH':
            lay.prop(self, 'sea')
            lay.prop(self, 'horizon_water')
            lay.prop(self, 'clouds')
            if self.clouds:
                lay.prop(self, 'cloud_height')
            lay.prop(self, 'foliage')
            lay.prop(self, 'twilight')

    def execute(self, context):
        import numpy as np
        points = int(self.size)
        size = self.area * 1000.0
        wm = context.window_manager
        earth = self.body == 'EARTH'
        lon = self.longitude if earth or self.longitude <= 180.0 else self.longitude - 360.0
        if earth and lon > 180.0:
            lon -= 360.0
        try:
            if earth and abs(self.latitude) > 85.0:
                raise ValueError("The Earth's tiles stop at 85 degrees north and south")
            wm.progress_begin(0.0, 1.0)
            try:
                if earth:
                    zoom = zoom_for(self.latitude, size / (points - 1))
                    if self.detail == 'FINER':
                        zoom = min(zoom + 1, MAX_ZOOM)
                    h, spacing, zoom, bounds = fetch_heights(self.latitude, lon, size, points, zoom,
                                                             progress=wm.progress_update)
                    read_at = None
                else:
                    h, spacing, src, bounds, read_at = planets.fetch_heights(
                        self.body, self.latitude, lon, size, points, progress=wm.progress_update,
                        finer=self.detail == 'FINER')
            finally:
                wm.progress_end()
            sun = sun_of(self, self.latitude, lon)
            layers = None
            if self.surface == 'CUSTOM':
                layers = cover.layers_from_scene(context.scene) or None
            elif self.surface != 'DEFAULT':
                layers = formats.read_srf(os.path.join(landscape.PRESETS, self.surface))
            elif not earth:
                layers = body_surface(self.body)
            if self.atmosphere != 'DEFAULT':
                atmos = formats.read_chunks(os.path.join(landscape.PRESETS, self.atmosphere))
            else:
                atmos = None if earth else body_atmosphere(self.body)
        except (OSError, ValueError, PermissionError, formats.TerragenFormatError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        sea = self.sea and earth
        base = 0.0
        if not earth:
            # no sea to measure from: the area's middle height is put at 0, so the air (which
            # thins upward from 0) sits on the land whether it lies in Hellas or on Olympus Mons
            base = float(np.median(h))
            h = h - base
        if sea:
            under = h <= 0.0
            h[under] = np.minimum(h[under], SEA_FLOOR)
        # the curve: the Earth's with light's usual bend (seven eighths), elsewhere the body's own
        radius = 6371000.0 / 0.87 if earth else planets.BODIES[self.body]['radius']
        if self.curvature:
            h = curve(h, spacing, radius)
        terrain = formats.Terrain(points, points, spacing, h.ravel())
        world = landscape.landscape_world(sun, 0.0 if sea else None, spacing)
        if not earth and sun is not None and self.sun_mode == 'DATE':
            # the sun's own size from there (Mars: about two thirds of the Earth's)
            world['ATLI']['SUN ']['DIAM'] = planets.sun_diameter(self.body, when_of(self))
        cloud_metres = None
        if self.clouds and earth:
            # the layer's altitude in metres, not in grid points (in grid points it would sit
            # higher the coarser the points are)
            cl = formats.scene_settings(terrain, world, atmos)['clouds']
            if self.cloud_height > 0.0:
                metres = self.cloud_height
            else:
                metres = max(float(np.median(h)) + cl['altitude'] * 30.0, float(h.max()) + 300.0)
            world.setdefault('ATLI', {}).setdefault('CLDL', {})['ALT '] = metres / spacing
            cloud_metres = metres
        plan = None
        if self.night_sky and self.sun_mode == 'DATE' and sun is not None:
            plan = nightsky.night_plan(self.body, self.latitude, lon, when_of(self), sun)
            if earth:
                plan['extinction'] = nightsky.haze_extinction(formats.scene_settings(terrain, world, atmos),
                                                              float(np.median(h)))
            if sun[1] < 0.0:
                nightsky.apply_plan(world, atmos, plan)
            elif self.body != 'MOON':
                plan['limit'] = -30.0          # daylight: no stars, though the Moon may be up
        large = points > 1025
        name = ('Real %.3f %.3f' if earth else self.body.title() + ' %.3f %.3f') % (self.latitude, lon)
        old_r, old_air = build.PLANET_RADIUS, atmosphere.EARTH_RADIUS
        old_tw, old_ss = build.CLOUD_TWILIGHT, build.CLOUD_SUNSET
        if plan is not None and plan['light'] == 'SUN' and sun[1] < 0.0 and cloud_metres is not None:
            # the sun after sunset is dimmed with the sky, but the clouds still catch its light
            # until the Earth's shadow climbs past them, reddened on its long way through the air
            build.CLOUD_TWILIGHT = 1.0 / max(plan['scale'], 1e-6)
            build.CLOUD_SUNSET = nightsky.sunset_light(sun[1], cloud_metres, plan.get('extinction', 0.2))
        if self.curvature:
            build.PLANET_RADIUS = radius
        if not earth:
            atmosphere.EARTH_RADIUS = radius
        try:
            made = build.import_scene(context, terrain, layers, world, atmos, name=name,
                                      water='ON' if sea else 'OFF',
                                      clouds='AUTO' if self.clouds and earth else 'OFF',
                                      large=large, horizon_water=self.horizon_water and sea, effects=[],
                                      foliage=foliage.layers_for_build(context.scene) if self.foliage and earth else None,
                                      twilight=self.twilight and earth)
        finally:
            build.PLANET_RADIUS, atmosphere.EARTH_RADIUS = old_r, old_air
            build.CLOUD_TWILIGHT, build.CLOUD_SUNSET = old_tw, old_ss
        if plan is not None:
            nightsky.add_night(context, made, self.body, self.latitude, lon, when_of(self), sun, plan)
        if earth:
            names, lines = credits_for(*bounds)
        else:
            lines = [src['credit']]
        ter = made.get('terrain')
        if ter is not None:
            ter['terragen_place'] = (self.latitude, lon)
            ter['terragen_body'] = self.body
            ter['terragen_height_offset'] = base
            ter['terragen_bounds'] = bounds
            if earth:
                ter['terragen_tile_zoom'] = zoom
            else:
                ter['terragen_height_source'] = src['name']
                ter['terragen_height_read_at'] = read_at
            ter['terragen_height_credit'] = '; '.join(lines)
        cover.remember(made, 'real', self)
        if self.surface == 'CUSTOM' and layers:
            cover.mark_custom(made)
        # the sun tool's place follows the last place made
        pl = context.scene.terragen_place
        pl.body, pl.latitude, pl.longitude = self.body, self.latitude, lon
        how = ('zoom %d tiles' % zoom) if earth else ('%s read at %.0f m' % (src['name'], read_at))
        print('Terragen Real Place: %s, %.1f m between points, heights %.0f to %.0f m; credit: %s'
              % (how, spacing, float(h.min()) + base, float(h.max()) + base, '; '.join(lines)))
        self.report({'INFO'}, 'Heights: ' + '; '.join(lines))
        return {'FINISHED'}


# ------------------------------------------------------------------ sidebar: Sun from Date
class TerragenPlace(bpy.types.PropertyGroup):
    latitude: FloatProperty(name='Latitude', default=47.8013, min=-90.0, max=90.0, precision=5)
    longitude: FloatProperty(name='Longitude', default=-123.7108, min=-180.0, max=360.0, precision=5)
    __annotations__.update(_sun_props())


def _place_sun(context):
    pl = context.scene.terragen_place
    return sun_at(pl.body, pl.latitude, pl.longitude, when_of(pl))


class TERRAGEN_OT_place_from_landscape(bpy.types.Operator):
    """Take the place from the selected Real Place landscape"""
    bl_idname = 'terragen.place_from_landscape'
    bl_label = 'Use Landscape\'s Place'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        made = cover._made_by(context)
        return made is not None and made[1]['kind'] == 'real'

    def execute(self, context):
        props = cover._made_by(context)[1]['props']
        pl = context.scene.terragen_place
        pl.body = props.get('body', 'EARTH')
        pl.latitude, pl.longitude = props['latitude'], props['longitude']
        return {'FINISHED'}


class TERRAGEN_OT_sun_apply(bpy.types.Operator):
    """Make the selected landscape again with the sun where it stands at this place, date and
    time (the sun is built into the sky, haze and land, so the landscape is rebuilt)"""
    bl_idname = 'terragen.sun_apply'
    bl_label = 'Set Sun on Landscape'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        made = cover._made_by(context)
        return made is not None and made[1]['kind'] in ('real', 'landscape')

    def execute(self, context):
        try:
            az, el = _place_sun(context)
        except Exception as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        coll, how = cover._made_by(context)
        props = dict(how['props'])
        pl = context.scene.terragen_place
        if how['kind'] == 'real':
            same = (pl.body, round(pl.latitude, 4), round(pl.longitude % 360.0, 4)) == \
                (props.get('body', 'EARTH'), round(props['latitude'], 4), round(props['longitude'] % 360.0, 4))
            if same:
                # the date and time go with it, so the sun is sized for there and then
                props.update(sun_mode='DATE', **{k: getattr(pl, k) for k in
                                                 ('year', 'month', 'day', 'hour', 'minute', 'zone', 'utc_offset', 'dst')})
            else:
                props.update(sun_mode='MANUAL', sun_heading=az, sun_alt=el)
        else:
            props.update(atmosphere_sun=False, sun_heading=az, sun_alt=max(el, -10.0))
        coll['terragen_made_by'] = {'kind': how['kind'], 'props': props}
        cover.rebuild(context)
        self.report({'INFO'}, 'Sun %.1f° from north, %.1f° up' % (az, el))
        return {'FINISHED'}


class VIEW3D_PT_terragen_place(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Terragen'
    bl_label = 'Sun from Date'

    def draw(self, context):
        pl = context.scene.terragen_place
        lay = self.layout
        lay.use_property_split = True
        lay.prop(pl, 'body')
        col = lay.column(align=True)
        col.prop(pl, 'latitude')
        col.prop(pl, 'longitude')
        lay.operator('terragen.place_from_landscape', icon='WORLD')
        if not _draw_time(lay, pl):
            return
        _sun_lines(lay, pl, pl.latitude, pl.longitude)
        lay.operator('terragen.sun_apply', icon='LIGHT_SUN')
        lay.separator()
        lay.prop(context.scene, 'terragen_star_exposure')


def menu_func_add(self, context):
    self.layout.operator(ADD_OT_terragen_real.bl_idname, text='Terragen Real Place', icon='WORLD')


CLASSES = (TerragenPlace, ADD_OT_terragen_real, TERRAGEN_OT_place_from_landscape, TERRAGEN_OT_sun_apply,
           VIEW3D_PT_terragen_place)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.terragen_place = bpy.props.PointerProperty(type=TerragenPlace)
    bpy.types.Scene.terragen_star_exposure = FloatProperty(
        name='Star exposure', default=0.0, min=-6.0, max=8.0, step=25, precision=2,
        description='Stops: brightens (or dims) only the stars, planets and Milky Way of a night sky, '
                    'at once and without a rebuild. Color Management\'s Exposure brightens the whole picture',
        update=lambda self, context: nightsky.set_exposure(self.terragen_star_exposure))
    bpy.types.VIEW3D_MT_add.append(menu_func_add)
    nightsky.register()


def unregister():
    nightsky.unregister()
    bpy.types.VIEW3D_MT_add.remove(menu_func_add)
    del bpy.types.Scene.terragen_star_exposure
    del bpy.types.Scene.terragen_place
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
