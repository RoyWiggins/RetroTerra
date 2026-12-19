"""Tests for the port of the engine's atmosphere (no Blender needed)."""
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'io_import_terragen'))
import formats  # noqa: E402
import atmosphere  # noqa: E402

DIST = os.path.join(HERE, '..', 'io_import_terragen', 'presets')   # Terragen's presets, shipped with the add-on


def settings(atm):
    return formats.scene_settings(None, None, formats.read_chunks(os.path.join(DIST, atm)))


@unittest.skipIf(atmosphere.np is None, 'needs numpy')
class AtmosphereTest(unittest.TestCase):
    def test_sun_colour(self):
        A = atmosphere.Atmosphere(settings('Standard_average.atm'), 257, 257, 30.0)
        hi, lo = A.sun_colour(300.0), A.sun_colour(0.0)
        self.assertAlmostEqual(hi[0], 1.0, places=2)          # above the cloud layer and the air
        self.assertLess(lo[2], lo[0])                          # reddened near the ground
        self.assertLess(lo[0], 0.8 + 1e-6)                     # dimmed by the cloud layer (CLDS 0.2)

    def test_overcast_has_no_sun_under_the_clouds(self):
        A = atmosphere.Atmosphere(settings('Overcast.atm'), 257, 257, 30.0)
        self.assertEqual(max(A.sun_colour(10.0)), 0.0)

    def test_sky_blue_above_paler_at_horizon(self):
        A = atmosphere.Atmosphere(settings('Standard_average.atm'), 257, 257, 30.0)
        a, b, hit = A.sky_profile((128.0, 0.0, 10.0), [math.radians(2.0), math.radians(60.0)])
        self.assertTrue(hit.all())
        horizon, high = a[0], a[1]
        self.assertGreater(high[2], high[0] * 2)               # blue overhead
        self.assertGreater(horizon[0] / horizon[2], high[0] / high[2])   # greyer at the horizon

    def test_sky_image(self):
        A = atmosphere.Atmosphere(settings('Sunset.atm'), 257, 257, 30.0)
        img = A.sky_image((128.0, 0.0, 10.0), 64, 32)
        self.assertEqual(img.shape, (32, 64, 4))
        self.assertTrue((img[:, :, :3] >= 0).all())


if __name__ == '__main__':
    unittest.main()
