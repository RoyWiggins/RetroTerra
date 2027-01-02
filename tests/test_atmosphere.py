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


@unittest.skipIf(atmosphere.np is None, 'needs numpy')
class TwilightSkyTest(unittest.TestCase):
    """The Twilight sky option: the air lit by where the sun's own rays reach it."""

    def sky(self, alt, twilight, heading=290.0):
        s = settings('Standard_average.atm')
        s['sun_alt'], s['sun_heading'], s['twilight'] = alt, heading, twilight
        A = atmosphere.Atmosphere(s, 257, 257, 30.0)
        return A.sky_image([128.0, 128.0, 20.0], 256, 128)

    def column(self, heading):
        # sky_image's columns: u = 0.5 - atan2(y, x) / 2pi, heading clockwise from +y
        h = math.radians(heading)
        return int(((0.5 - math.atan2(math.cos(h), math.sin(h)) / (2 * math.pi)) % 1.0) * 256)

    def test_off_is_the_engine_sky(self):
        s = settings('Standard_average.atm')
        s['sun_alt'] = -2.0
        plain = atmosphere.Atmosphere(s, 257, 257, 30.0).sky_image([128.0, 128.0, 20.0], 64, 32)
        s['twilight'] = False
        off = atmosphere.Atmosphere(s, 257, 257, 30.0).sky_image([128.0, 128.0, 20.0], 64, 32)
        self.assertTrue((plain == off).all())

    def test_day_sky_unchanged(self):
        # above the horizon (below it the land hides the sky)
        a, b = self.sky(30.0, False)[64:, :, :3], self.sky(30.0, True)[64:, :, :3]
        self.assertLess(abs(a - b).max() / a.max(), 0.03)

    def test_after_sunset_glow_toward_the_sun(self):
        row = int((math.radians(2.0) + math.pi / 2) / math.pi * 128)
        old, new = self.sky(-2.0, False), self.sky(-2.0, True)
        sun, away = self.column(290.0), self.column(110.0)
        # Terragen's own sky is the same all round once the sun has set
        self.assertAlmostEqual(old[row, sun, 0], old[row, away, 0], delta=0.01 * old[row, sun, 0] + 1e-4)
        # the twilight sky glows warm toward where the sun set, and darker away from it
        self.assertGreater(new[row, sun, 0], 3.0 * new[row, away, 0])
        self.assertGreater(new[row, sun, 0], new[row, sun, 2])

    def test_no_jump_at_sunset(self):
        row = int((math.radians(10.0) + math.pi / 2) / math.pi * 128)
        vals = [self.sky(a, True)[row, :, :3].mean() for a in (0.5, 0.0, -0.5)]
        self.assertLess(max(vals) / min(vals), 1.5)
