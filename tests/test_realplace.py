"""Real Place: the sun's position against NREL's SPA (pvlib 0.16, method nrel_numpy), time zones
with daylight saving, and the heights' sampling (north up, east right) from made-up tiles.

    python -m unittest tests.test_realplace          (with the bpy module)
"""
import datetime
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
