"""Real Place: the sun's position against NREL's SPA (pvlib 0.16, method nrel_numpy), time zones
with daylight saving, and the heights' sampling (north up, east right) from made-up tiles.

    python -m unittest tests.test_realplace          (with the bpy module)
"""
import datetime
import zlib
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from io_import_terragen import realplace as R  # noqa: E402

# name, lat, lon, local date and time, zone; azimuth and apparent elevation from pvlib (SPA)
SPA = [
    (47.9697, -123.4983, (2026, 7, 15, 10, 0), 'America/Los_Angeles', 105.64, 42.24),
    (47.9697, -123.4983, (2026, 1, 15, 15, 0), 'America/Los_Angeles', 217.13, 12.72),
    (40.7128, -74.0060, (2026, 3, 8, 8, 0), 'America/New_York', 102.37, 6.99),       # first day of EDT
    (40.7128, -74.0060, (2026, 3, 7, 8, 0), 'America/New_York', 113.17, 17.44),      # last day of EST
    (46.0207, 7.7491, (2026, 10, 25, 16, 0), 'Europe/Zurich', 236.88, 12.76),        # CET again
    (-33.8688, 151.2093, (2026, 12, 21, 18, 30), 'Australia/Sydney', 253.02, 17.41),
    (-0.1807, -78.4678, (2026, 6, 21, 12, 0), 'America/Guayaquil', 8.93, 66.08),
    (69.6492, 18.9553, (2026, 6, 21, 0, 30), 'Europe/Oslo', 356.35, 3.35),           # midnight sun
    (22.5726, 88.3639, (2026, 2, 1, 7, 0), 'Asia/Kolkata', 112.76, 8.85),            # UTC+5:30
]


class TestSun(unittest.TestCase):
    def test_against_spa(self):
        for lat, lon, t, zone, az0, el0 in SPA:
            az, el = R.sun_position(lat, lon, R.local_time(*t, zone=zone))
            self.assertLess(abs((az - az0 + 180) % 360 - 180), 0.03, (lat, lon, t))
            self.assertLess(abs(el - el0), 0.03, (lat, lon, t))

    def test_offset_and_dst_flag(self):
        # with no zone named, an offset and the daylight saving flag give the same moment
        a = R.local_time(2026, 7, 15, 10, 0, zone='America/Los_Angeles')
        b = R.local_time(2026, 7, 15, 10, 0, utc_offset=-8.0, dst=True)
        self.assertEqual(a.astimezone(datetime.timezone.utc), b.astimezone(datetime.timezone.utc))

    def test_naive_is_utc(self):
        w = datetime.datetime(2026, 3, 20, 12, 0)
        self.assertEqual(R.sun_position(10.0, 20.0, w), R.sun_position(10.0, 20.0, w.replace(tzinfo=datetime.timezone.utc)))


class TestHeights(unittest.TestCase):
    def test_north_up_east_right(self):
        # tiles whose height is the global pixel x (east) plus 1000 * the latitude band, made up
        def fake(z, x, y):
            import numpy as np
            cols = (x * 256 + np.arange(256))[None, :].astype(np.float32)
            rows = (y * 256 + np.arange(256))[:, None].astype(np.float32)
            return cols * 1.0 - rows * 10.0       # higher to the east, and to the north (rows run south)
        h, spacing, z, bounds = R.fetch_heights(46.85, -121.76, 4000.0, 65, zoom=12, fetch=fake)
        self.assertEqual(h.shape, (65, 65))
        self.assertAlmostEqual(spacing, 62.5)
        self.assertGreater(h[0, -1], h[0, 0])     # east is higher along a row
        self.assertGreater(h[-1, 0], h[0, 0])     # north (the last row) is higher
        self.assertLess(bounds[0], 46.85)
        self.assertGreater(bounds[1], 46.85)

    def test_zoom_for(self):
        # zoom 12 at 47 degrees is about 26 m a pixel
        self.assertEqual(R.zoom_for(47.0, 30.0), 12)
        self.assertEqual(R.zoom_for(47.0, 1.0), R.MAX_ZOOM)

    def test_credits(self):
        names, lines = R.credits_for(46.8, 46.9, -121.8, -121.7)      # Mount Rainier
        self.assertTrue(any('3DEP' in s for s in lines))
        self.assertFalse(any('Canada' in s for s in lines))
        names, lines = R.credits_for(46.0, 46.1, 7.7, 7.8)            # Zermatt
        self.assertTrue(any('EU-DEM' in s for s in lines))

    def test_curve(self):
        import numpy as np
        h = R.curve(np.zeros((101, 101)), 100.0)
        self.assertAlmostEqual(h[50, 50], 0.0)
        drop = 5000.0 ** 2 / (2 * 6371000.0 / 0.87)
        self.assertAlmostEqual(h[50, 0], -drop, places=3)


if __name__ == '__main__':
    unittest.main()


# ---------------------------------------------------------------- the Moon and Mars
from io_import_terragen import planets as P  # noqa: E402

# body, lat, east lon, UTC, and JPL Horizons' airless apparent azimuth and elevation of the sun
# from that place (queried 2026-12-31; Mars sites as Horizons' geodetic coordinates)
HORIZONS = [
    ('MARS', 0.0, 137.4, (2027, 3, 15, 6, 30), 335.826975, -63.119876),
    ('MARS', 0.0, -40.0, (2026, 8, 1, 12, 0), 256.599674, 16.662904),
    ('MARS', -45.0, -60.0, (2025, 1, 10, 20, 0), 97.166172, -23.641745),
    ('MARS', 18.44, 77.45, (2026, 8, 1, 12, 0), 62.085292, -78.569452),     # Jezero, near the nadir
    ('MOON', -43.31, -11.36, (2026, 8, 1, 12, 0), 323.441105, 39.773270),   # Tycho
    ('MOON', 30.0, 120.0, (2026, 3, 20, 6, 0), 119.788059, 41.512194),
    ('MOON', 0.0, 0.0, (2027, 1, 1, 0, 0), 268.978044, -6.883917),
    ('MOON', -89.5, 0.0, (2026, 12, 31, 12, 0), 269.187780, 1.015239),      # by the south pole
]


class TestPlanetSun(unittest.TestCase):
    def test_against_horizons(self):
        for body, lat, lon, t, az0, el0 in HORIZONS:
            w = datetime.datetime(*t, tzinfo=datetime.timezone.utc)
            az, el = P.sun_position(body, lat, lon, w)
            tol = 0.05 if el0 < -70 else 0.02        # the bearing is touchy near the nadir
            self.assertLess(abs((az - az0 + 180) % 360 - 180), tol, (body, lat, lon, t, az))
            self.assertLess(abs(el - el0), 0.02, (body, lat, lon, t, el))

    def test_solar_time_and_size(self):
        w = datetime.datetime(2026, 8, 1, 12, 0, tzinfo=datetime.timezone.utc)
        # the sun is highest at local noon
        best = max(range(0, 360, 2), key=lambda lo: P.sun_position('MARS', 0.0, lo, w)[1])
        self.assertLess(abs((P.local_solar_time('MARS', best, w) - 12.0 + 12) % 24 - 12), 0.1)
        self.assertTrue(0.30 < P.sun_diameter('MARS', w) < 0.42)
        self.assertTrue(0.52 < P.sun_diameter('MOON', w) < 0.55)


class TestPlanetMaps(unittest.TestCase):
    def test_area_lonlat(self):
        import numpy as np
        R = P.BODIES['MOON']['radius']
        lats, lons = P.area_lonlat(10.0, 20.0, 100000.0, 11, R)
        self.assertAlmostEqual(lats[5, 5], 10.0)
        self.assertAlmostEqual(lons[5, 5], 20.0)
        self.assertGreater(lats[-1, 5], lats[0, 5])             # rows run south to north
        self.assertGreater(lons[5, -1], lons[5, 0])             # columns west to east
        km_per_deg = R * math.pi / 180.0
        self.assertAlmostEqual((lats[-1, 5] - lats[0, 5]) * km_per_deg, 100000.0, delta=1.0)
        # over the south pole: every latitude stays on the globe
        lats, lons = P.area_lonlat(-89.9, 0.0, 40000.0, 21, R)
        self.assertTrue(np.all(lats >= -90.0))
        self.assertLess(lats.min(), -89.95)      # a point within about a kilometre of the pole

    def test_float_predictor(self):
        # a tile stored as TIFF's floating-point predictor does it, read back
        import numpy as np
        vals = (np.arange(64, dtype=np.float32).reshape(8, 8) * 1.5 - 20.0)
        planes = vals.astype('>f4').view(np.uint8).reshape(8, 8, 4).transpose(0, 2, 1).reshape(8, 32)
        diff = np.diff(planes.astype(np.int16), axis=1, prepend=0).astype(np.uint8)
        im = dict(comp=8, tw=8, th=8, tiled=True, pred=3, dtype=np.dtype('<f4'))
        out = P.GeoTIFF._decode(None, im, zlib.compress(diff.tobytes()))
        self.assertTrue(np.array_equal(out, vals.astype(np.float64)))

    def test_sources(self):
        self.assertIn('SLDEM2015', P.source_for('MOON', -10.0, 10.0)['name'])
        self.assertIn('LOLA, 118', P.source_for('MOON', -89.0, -85.0)['name'])
        self.assertIn('MESA', P.source_for('MARS', 18.0, 19.0)['name'])


# ---------------------------------------------------------------- night skies
from io_import_terragen import nightsky as NS  # noqa: E402

# star, J2000 ra and dec (degrees), and astropy 8.0's azimuth and altitude with no refraction,
# from 46.85 N 121.76 W at 2026-08-02 05:30 UTC and from 33.87 S 151.21 E at 2027-03-01 12:00 UTC
ASTROPY_STARS = [
    ('Polaris', 37.95456, 89.26411, 0, 0.646, 46.403), ('Vega', 279.23473, 38.78369, 0, 141.480, 80.104),
    ('Arcturus', 213.9153, 19.1824, 0, 259.405, 35.934), ("Barnard's", 269.45208, 4.69339, 0, 183.342, 48.264),
    ('Sirius', 101.28716, -16.71612, 1, 296.457, 59.107), ('Acrux', 186.6496, -63.0991, 1, 148.063, 44.629),
    ('Betelgeuse', 88.79294, 7.40706, 1, 308.756, 33.260),
]
PLACES = [(46.85, -121.76, (2026, 8, 2, 5, 30)), (-33.87, 151.21, (2027, 3, 1, 12, 0))]


class TestNight(unittest.TestCase):
    def _star(self, ra0, dec0):
        import numpy as np
        ra, dec = NS.catalogue()[:2]
        d = np.sin(dec) * math.sin(math.radians(dec0)) + np.cos(dec) * math.cos(math.radians(dec0)) * np.cos(ra - math.radians(ra0))
        return int(d.argmax())

    def test_stars_against_astropy(self):
        for name, ra0, dec0, k, az0, alt0 in ASTROPY_STARS:
            lat, lon, t = PLACES[k]
            w = datetime.datetime(*t, tzinfo=datetime.timezone.utc)
            v = NS.star_vectors(w)[self._star(ra0, dec0)] @ NS.to_local('EARTH', lat, lon, w).T
            az, alt = math.degrees(math.atan2(v[0], v[1])) % 360, math.degrees(math.asin(v[2]))
            sep = math.degrees(math.acos(min(1.0, math.sin(math.radians(alt)) * math.sin(math.radians(alt0))
                                             + math.cos(math.radians(alt)) * math.cos(math.radians(alt0)) * math.cos(math.radians(az - az0)))))
            self.assertLess(sep, 0.015, name)

    def test_moon_against_astropy(self):
        # astropy 8.0 (its built-in ephemeris): azimuth, altitude, illuminated fraction
        for lat, lon, t, az0, alt0, f0 in [(46.85, -121.76, (2026, 8, 2, 5, 30), 98.185, 4.733, 0.872),
                                          (47.8, -123.7, (2027, 1, 20, 6, 0), 175.032, 69.395, 0.923)]:
            az, alt, f = NS.moon_position(lat, lon, datetime.datetime(*t, tzinfo=datetime.timezone.utc))
            self.assertLess(abs(alt - alt0), 0.3)
            self.assertLess(abs((az - az0 + 180) % 360 - 180) * math.cos(math.radians(alt0)), 0.3)
            self.assertLess(abs(f - f0), 0.01)

    def test_plan(self):
        when = datetime.datetime(2026, 8, 13, 5, 30, tzinfo=datetime.timezone.utc)      # a moonless night
        p = NS.night_plan('EARTH', 46.85, -121.76, when, (320.0, -20.0))
        self.assertEqual(p['light'], 'SUN')
        self.assertGreater(p['limit'], 6.0)
        self.assertGreater(p['milky'], 0.8)
        p = NS.night_plan('EARTH', 46.85, -121.76, datetime.datetime(2026, 8, 2, 6, 30, tzinfo=datetime.timezone.utc), (340.0, -18.0))
        self.assertEqual(p['light'], 'MOON')           # a gibbous moon up
        self.assertLess(p['limit'], NS.LIMIT_DARK - 0.3)      # fewer stars in the moonlit sky
        p = NS.night_plan('EARTH', 46.85, -121.76, when, (280.0, -4.0))                  # dusk
        self.assertLess(p['limit'], 4.0)
        world = {}
        NS.apply_plan(world, None, NS.night_plan('MARS', 0.0, 0.0, when, (90.0, -30.0)))
        self.assertLess(world['ATLI']['SUN ']['STRE'], 0.1)

    def test_catalogue(self):
        ra, dec, pmra, pmdec, mag, ci = NS.catalogue()
        self.assertGreater(len(mag), 25000)
        self.assertLess(mag.min(), -1.0)              # Sirius
        self.assertAlmostEqual(NS.temperature(ci[mag.argmin()]), 9900, delta=600)


class TestPlanets(unittest.TestCase):
    # JPL Horizons (airless apparent azimuth, elevation and APmag) from 46.8523 N 121.7603 W
    HZ = [('VENUS', (2026, 8, 13, 3, 45), 253.308085, 10.315837, -4.409),
          ('VENUS', (2026, 8, 13, 4, 15), 258.948101, 5.328638, -4.409),
          ('JUPITER', (2027, 1, 10, 14, 0), 248.399905, 37.110598, -2.467),
          ('MARS', (2027, 1, 10, 14, 0), 230.737359, 43.668120, -0.342),
          ('SATURN', (2026, 8, 13, 3, 45), 66.380424, -16.304264, 0.570)]

    def test_against_horizons(self):
        for name, t, az0, el0, mag0 in self.HZ:
            az, el, mag = NS.planet_position('EARTH', 46.8523, -121.7603,
                                             datetime.datetime(*t, tzinfo=datetime.timezone.utc), name)
            tol = 0.12 if name == 'SATURN' else 0.04
            self.assertLess(abs((az - az0 + 180) % 360 - 180) * math.cos(math.radians(el0)), tol, name)
            self.assertLess(abs(el - el0), tol, name)
            # Saturn's rings, left out, brighten it by a few tenths
            self.assertLess(abs(mag - mag0), 0.3 if name == 'SATURN' else 0.05, name)

    def test_which(self):
        w = datetime.datetime(2026, 8, 13, 4, 0, tzinfo=datetime.timezone.utc)
        self.assertNotIn('EARTH', [p[0] for p in NS.planet_list('EARTH', w)])
        self.assertIn('EARTH', [p[0] for p in NS.planet_list('MARS', w)])
        self.assertNotIn('MARS', [p[0] for p in NS.planet_list('MARS', w)])


class TestCloudsAtNight(unittest.TestCase):
    def test_sunset_light(self):
        self.assertIsNone(NS.sunset_light(2.0, 5000.0))
        r, g, b = NS.sunset_light(-1.0, 5000.0)
        self.assertGreater(r, g)
        self.assertGreater(g, b)                       # reddened
        self.assertEqual(NS.sunset_light(-4.0, 5000.0), (0.0, 0.0, 0.0))    # in the Earth's shadow
        self.assertGreater(max(NS.sunset_light(-2.5, 10000.0)), 0.0)         # cirrus still lit

    def test_haze_extinction(self):
        import os
        from io_import_terragen import formats
        pre = os.path.join(os.path.dirname(NS.__file__), 'presets')
        clear = NS.haze_extinction(formats.scene_settings(None, {}, None))
        dense = NS.haze_extinction(formats.scene_settings(None, {}, formats.read_chunks(os.path.join(pre, 'Dense_average.atm'))))
        self.assertTrue(0.1 < clear < 0.35, clear)
        self.assertGreater(dense, 2 * clear)
        self.assertLess(NS.haze_extinction(formats.scene_settings(None, {}, None), 3000.0), clear)   # less air above a peak
