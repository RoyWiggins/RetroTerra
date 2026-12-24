"""Tests for the add-on's file readers (no Blender needed):

    python3 -m unittest discover -s tests -p 'test_*.py'
"""
import glob
import math
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'io_import_terragen'))
import formats  # noqa: E402
import clouds  # noqa: E402

DIST = os.path.join(HERE, '..', 'io_import_terragen', 'presets')   # Terragen's presets, shipped with the add-on


def make_ter(w, h, heights, scale=30.0, hscale=100, base=0):
    """A .ter as Terragen writes it: fixed-size chunks, then ALTW with int16 heights."""
    out = bytearray(b'TERRAGENTERRAIN ')
    out += b'SIZE' + struct.pack('<hh', min(w, h) - 1, 0)
    out += b'XPTS' + struct.pack('<hh', w, 0)
    out += b'YPTS' + struct.pack('<hh', h, 0)
    out += b'SCAL' + struct.pack('<fff', scale, scale, scale)
    out += b'CRAD' + struct.pack('<f', 6370.0)
    out += b'CRVM' + struct.pack('<I', 0)
    out += b'ALTW' + struct.pack('<hh', hscale, base)
    out += struct.pack('<%dh' % (w * h), *heights)
    if len(out) % 4:
        out += b'\0' * (4 - len(out) % 4)
    out += b'EOF '
    return bytes(out)


def chunk(tag, data):
    data = bytes(data)
    return tag.encode('latin1') + struct.pack('<I', len(data)) + data + b'\0' * (-len(data) % 4)


class TerTests(unittest.TestCase):
    def test_heights_and_scale(self):
        w, h = 5, 3
        raw = [(x - 2) * 1000 + y * 10 for y in range(h) for x in range(w)]
        t = formats.read_ter(make_ter(w, h, raw, scale=10.0, hscale=200, base=5))
        self.assertEqual((t.w, t.h), (w, h))
        self.assertAlmostEqual(t.scale, 10.0)
        # metres = (base + v * hscale / 65536) * z scale, rows south to north, x fastest
        for i, v in enumerate(raw):
            self.assertAlmostEqual(float(t.heights[i]), (5 + v * 200 / 65536.0) * 10.0, places=3)

    def test_rejects_other_files(self):
        with self.assertRaises(formats.TerragenFormatError):
            formats.read_ter(b'not a terrain at all, sorry')


class ChunkTests(unittest.TestCase):
    def test_world_file_groups(self):
        sun = chunk('HEAD', struct.pack('<f', 123.0)) + chunk('ALT ', struct.pack('<f', 17.0))
        body = (chunk('CAMX', struct.pack('<f', 11.0)) + chunk('ZOOM', struct.pack('<f', 2.5))
                + chunk('ATLI', chunk('SUN ', sun)) + chunk('WATR', chunk('LEVL', struct.pack('<f', -7.0))))
        d = formats.read_chunks(b'TERRAGENWORLD2  ' + body)
        self.assertEqual(d['kind'], 'world')
        self.assertAlmostEqual(d['CAMX'], 11.0)
        self.assertAlmostEqual(d['ATLI']['SUN ']['HEAD'], 123.0)
        self.assertAlmostEqual(d['WATR']['LEVL'], -7.0)

    def test_world_plugin_effects(self):
        def item(tag, kind, data):
            return tag + kind + struct.pack('>I', len(data)) + data
        settings = (b'BINA' + item(b'BRDE', b'floa', struct.pack('>d', 2.5)) + item(b'PAT ', b'inte', struct.pack('>i', 1))
                    + item(b'MASK', b'bool', b'\0') + item(b'FWAV', b'bool', b'\1')
                    + item(b'SCOL', b'colr', struct.pack('>3H', 256, 128, 0)))
        surf = chunk('EFID', chunk('NAME', b'WW - Sorta Surf\0') + chunk('FILE', b'WaterWorks.tgp\0') + chunk('SETT', settings))
        other = chunk('EFID', chunk('NAME', b'Some Other Effect\0'))
        cut = chunk('EFID', chunk('NAME', b'Cut short\0') + chunk('SETT', settings[:38]))
        water = chunk('LEVL', struct.pack('<f', -7.0)) + chunk('PEFL', surf + other + cut) + chunk('WLEN', struct.pack('<f', 0.5))
        d = formats.read_chunks(b'TERRAGENWORLD2  ' + chunk('WATR', water))['WATR']
        self.assertAlmostEqual(d['WLEN'], 0.5)
        self.assertEqual([e['name'] for e in d['PEFL']], ['WW - Sorta Surf', 'Some Other Effect', 'Cut short'])
        self.assertEqual(d['PEFL'][0]['settings'], {'BRDE': 2.5, 'PAT ': 1, 'MASK': False, 'FWAV': True, 'SCOL': (1.0, 0.5, 0.0)})
        self.assertEqual(d['PEFL'][1]['settings'], {})
        self.assertEqual(d['PEFL'][2]['settings'], {'BRDE': 2.5})

    def test_shipped_atmospheres(self):
        files = sorted(glob.glob(os.path.join(DIST, '*.atm')))
        self.assertTrue(files)
        for f in files:
            d = formats.read_chunks(f)
            # Mars6dawn.atm ships with a world file's header; its lighting reads the same way
            self.assertIn(d['kind'], ('atmosphere', 'world'), f)
            self.assertIn('SUN ', d['ATLI'], f)


    def test_world_atmosphere_wins_over_atm(self):
        # a world file holds the scene's atmosphere as saved: its sun wins over the .atm's
        atm = formats.read_chunks(os.path.join(DIST, 'Standard_average.atm'))
        sun = chunk('HEAD', struct.pack('<f', 77.0)) + chunk('ALT ', struct.pack('<f', 12.0))
        world = formats.read_chunks(b'TERRAGENWORLD2  ' + chunk('ATLI', chunk('SUN ', sun)))
        s = formats.scene_settings(world=world, atmosphere=atm)
        self.assertAlmostEqual(s['sun_heading'], 77.0)
        self.assertAlmostEqual(s['sun_alt'], 12.0)
        # what the world leaves out comes from the .atm
        self.assertAlmostEqual(s['haze_half_height'], 45.2548, places=3)
        self.assertAlmostEqual(s['sky_half_height'], 64.0)
        self.assertAlmostEqual(s['haze_density'], 0.2, places=5)

    def test_sky_light_colours(self):
        # the engine's sky light on surfaces: toward the sun (SUN DIFC), up (BGLI UPSC), away (SDSC)
        s = formats.scene_settings(atmosphere=formats.read_chunks(os.path.join(DIST, 'Clear_average.atm')))
        self.assertEqual(s['sky_light_toward'], (48 / 256, 64 / 256, 96 / 256))
        self.assertEqual(s['sky_light_up'], (16 / 256, 32 / 256, 80 / 256))
        self.assertEqual(s['sky_light_away'], (32 / 256, 32 / 256, 32 / 256))
        self.assertAlmostEqual(s['sky_light_scale'], 0.49, places=5)


class SurfaceTests(unittest.TestCase):
    def test_shipped_surfaces(self):
        files = sorted(glob.glob(os.path.join(DIST, '*.srf')))
        self.assertTrue(files)
        for f in files:
            layers = formats.read_srf(f)
            self.assertTrue(layers, f)
            for i, L in enumerate(layers):
                self.assertTrue(all(0.0 <= c <= 1.0 for c in L.colour), (f, L.name))
                self.assertLess(L.parent, i, (f, L.name))

    def test_grass_and_snow(self):
        layers = formats.read_srf(os.path.join(DIST, 'GrassAndSnow2.srf'))
        self.assertEqual([L.name for L in layers], ['Dark rock', 'Grass', 'Light grass', 'Dark grass', 'Snow'])
        snow = layers[4]
        self.assertEqual(snow.parent, 0)
        self.assertTrue(snow.alt[0])
        self.assertAlmostEqual(snow.alt[2], -30.0)


class SceneTests(unittest.TestCase):
    def setUp(self):
        self.ter = formats.read_ter(make_ter(9, 9, [0] * 81, scale=30.0))

    def test_coverage_noise_origins(self):
        # each layer's coverage noise has its own origin (DENS/VART/SETT), not its bumps' one
        layers = formats.read_srf(os.path.join(DIST, 'DesertAndGrass.srf'))
        self.assertEqual(layers[0].origin[:2], (21003.0, 31621.0))
        self.assertEqual(len({L.origin for L in layers}), len(layers))

    def test_bump_settings(self):
        # each layer's bumps have their own origin and strength variation (TERM/BMTX/SETT)
        layers = formats.read_srf(os.path.join(DIST, 'GrassAndSnow2.srf'))
        self.assertEqual(layers[0].bump_origin, (14364.0, 3331.0))
        self.assertEqual(len({L.bump_origin for L in layers}), len(layers))
        self.assertTrue(all(L.bump_vari == 0.5 and L.bump_isol == 0.0 and not L.bump_nega for L in layers))

    def test_defaults(self):
        s = formats.scene_settings(self.ter, None, None)
        self.assertAlmostEqual(s['zoom'], math.sqrt(2), places=4)
        self.assertAlmostEqual(s['water_level'], -10 * 30.0)
        self.assertEqual(s['image'], (640, 480))

    def test_world_positions_in_metres(self):
        cam = (chunk('CAMX', struct.pack('<f', 4.0)) + chunk('CAMY', struct.pack('<f', 2.0))
               + chunk('CAMZ', struct.pack('<f', 1.0)))
        world = formats.read_chunks(b'TERRAGENWORLD2  ' + chunk('WLDG', cam))
        s = formats.scene_settings(self.ter, world, formats.read_chunks(os.path.join(DIST, 'Standard_average.atm')))
        self.assertEqual(tuple(round(v, 3) for v in s['camera']), (120.0, 60.0, 30.0))
        self.assertAlmostEqual(s['sun_heading'], -60.0)

    def test_camera_basis(self):
        f, r, u = formats.camera_basis((0, 0, 0), (0, 10, 0), 0.0)
        for a, b in ((f, (0, 1, 0)), (u, (0, 0, 1))):
            for x, y in zip(a, b):
                self.assertAlmostEqual(x, y, places=5)
        self.assertAlmostEqual(sum(x * y for x, y in zip(f, r)), 0.0, places=5)

    def test_sun_direction(self):
        x, y, z = formats.sun_direction(90.0, 0.0)     # heading 90: east (+x)
        self.assertAlmostEqual(x, 1.0, places=5)
        self.assertAlmostEqual(z, 0.0, places=5)

    def test_roughness(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest('needs numpy')
        r = formats.roughness_map(self.ter)
        self.assertEqual(len(r), 81)
        self.assertEqual(float(max(r)), 0.0)


class TestClouds(unittest.TestCase):
    def test_settings_from_atmosphere(self):
        a = formats.read_chunks(os.path.join(DIST, 'Clear_average.atm'))
        c = formats.scene_settings(None, None, a)['clouds']
        self.assertEqual((c['seed'], c['feature'], c['bias']), (38383, -3, -27))
        self.assertAlmostEqual(c['contrast'], 3.8, places=5)

    def test_pattern_is_the_engines(self):
        # the engine's own grid for Standard_average.atm (seed 8838), read from its memory
        import hashlib
        D, small = clouds.generate(8838, 0.32, -3)
        self.assertEqual(len(D), 513 * 513)
        self.assertEqual(hashlib.sha1(bytes(v & 255 for v in D)).hexdigest(),
                         'ff4b4e28fee0abac4e104f3d95627e428e360d83')
        self.assertAlmostEqual(small, 4.2999, places=3)    # the engine's layer field +0x14

    def test_planet_radius(self):
        self.assertEqual(clouds.planet_radius(257), 8192.0)

    # the engine's own values, logged in its cloud shader (0x1001d430) rendering Sunset.atm with
    # the sunset1 world (sun at heading -30, 10 degrees up): view direction, the cloud polygon's
    # cell coordinates and size, its density (CloudDensity), slant and light through towards the sun
    SUNSET = [
        (0.769347, 0.633109, 0.085312, 296.5, 283.0, 0.5, 27.6101, 1.00018, 0.007426),
        (0.359808, 0.923228, 0.134866, 264.75, 285.0, 0.25, 7.6282, 1.00018, 0.054741),
        (0.612854, 0.781574, 0.116413, 279.5, 283.0, 0.25, 35.239, 1.00018, 0.086526),
        (0.214821, 0.939519, 0.266752, 253.875, 266.375, 0.125, 20.1261, 1.00017, 0.079474),
        (0.15007, 0.986174, 0.070288, 259.0, 312.5, 0.5, 4.3877, 1.00018, 0.219681),
        (0.234606, 0.948804, 0.211496, 255.75, 272.25, 0.125, 46.4876, 1.00018, 0.082741),
    ]

    def _sunset(self):
        a = formats.read_chunks(os.path.join(DIST, 'Sunset.atm'))
        c = formats.scene_settings(None, None, a)['clouds']
        D, small = clouds.generate(c['seed'], c['persistence'], c['feature'])
        return c, D, small

    def test_density_is_the_engines(self):
        c, D, small = self._sunset()
        for ux, uy, uz, X, Y, size, den, slant, sun_t in self.SUNSET:
            self.assertAlmostEqual(float(clouds.density(D, small, X, Y, 1.0 / size)), den, delta=0.1)

    def test_sun_march_is_the_engines(self):
        import math
        c, D, small = self._sunset()
        sun = formats.sun_direction(-30.0, 10.0)
        for ux, uy, uz, X, Y, size, den, slant, sun_t in self.SUNSET:
            r = float(clouds.sun_march(D, small, c, [X], [Y], ([ux], [uy], [uz]), sun, c['size'] / clouds.CELLS)[0])
            got = 0.99 ** (r * 0.25 * slant / math.hypot(math.hypot(sun[0] - ux, sun[1] - uy), 1.0))
            self.assertAlmostEqual(got, sun_t, delta=0.002)


if __name__ == '__main__':
    unittest.main()
