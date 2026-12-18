"""generate.py against Terragen.dll's own generators (no Blender needed).

The expected hashes are of the engine's heights (float32, row by row) for 257 x 257 points with
Generate Terrain's default settings, taken from the lifted engine (terragen_port/web, tg_generate)
with the terrain's cell counts at 256, as the engine's New Terrain sets them."""
import hashlib
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'io_import_terragen'))
import generate  # noqa: E402

# (seed, method): first 24 hex digits of the sha256 of the engine's heights, and two of them
ENGINE = {
    (7, 0): ('c01a28d7c5d149c2f9c0c073', -13.254998207092285, -11.487364768981934),
    (21, 0): ('fcdc663520c4ca9c856bf54d', -15.897982597351074, -8.203608512878418),
    (5, 1): ('0c148e8267edcd7cd7a31c06', -6.745431900024414, 0.43321263790130615),
    (5, 2): ('0b0f2b0cffd4b8dea809ff94', -6.566118240356445, -0.46905526518821716),
    (5, 3): ('48050b5328b372c673492b22', -4.116182804107666, 3.531599760055542),
    (5, 4): ('b693a854ddbb72e5fbfe9400', -3.898844003677368, 3.451908826828003),
}


class EngineHeights(unittest.TestCase):
    def test_same_as_engine(self):
        for (seed, method), (digest, a, b) in ENGINE.items():
            with self.subTest(seed=seed, method=method):
                z = generate.generate(257, seed, generate.Settings(method=method)).astype(np.float32)
                self.assertEqual(float(z[37, 100]), a)
                self.assertEqual(float(z[250, 3]), b)
                self.assertEqual(hashlib.sha256(z.tobytes()).hexdigest()[:24], digest)


class Behaviour(unittest.TestCase):
    def test_rand_is_msvcrt(self):
        # srand(1): the first values of Microsoft's rand()
        self.assertEqual(list(generate.Rand(1).take(5)), [41, 18467, 6334, 26500, 19169])

    def test_subdivide_and_displace_tiles(self):
        z = generate.generate(129, 3)
        np.testing.assert_array_equal(z[0], z[-1])
        np.testing.assert_array_equal(z[:, 0], z[:, -1])

    def test_seed_and_settings_matter(self):
        a = generate.generate(129, 1)
        np.testing.assert_array_equal(a, generate.generate(129, 1))
        self.assertFalse(np.array_equal(a, generate.generate(129, 2)))
        self.assertFalse(np.array_equal(a, generate.generate(129, 1, generate.Settings(post=False))))

    def test_glaciate_keeps_range(self):
        z = np.random.default_rng(0).normal(size=(33, 33))
        g = generate.glaciate(z.copy(), 2.0)
        self.assertAlmostEqual(g.min(), z.min())
        self.assertAlmostEqual(g.max(), z.max())


# the engine's own perlin3 (0x10020e80) and wave_noise (0x10020c10), from the lifted code run natively
PERLIN3 = [((12.5, -7.25, 0.0), -0.123267986), ((0.3, 0.7, 0.1), -0.0212033338)]
WAVES = [((12.5, -7.25, 0.0, 1.0), -0.101732008),
         ((-401.2383728, -125.6922150, 3.5e-7, 147.04814), -0.116007924),
         ((1427.0267, 2737.6035, 3.5e-7, 129.88516), -0.178452283),
         ((3.3, 4.4, 1.5, 8.0), 0.109077021)]


class Waves(unittest.TestCase):
    def test_perlin3_as_engine(self):
        for q, want in PERLIN3:
            self.assertAlmostEqual(generate.perlin3(*q), want, delta=1e-6)

    def test_wave_noise_as_engine(self):
        for q, want in WAVES:
            self.assertAlmostEqual(generate.wave_noise(*q), want, delta=1e-5)

    def test_gradient_table_is_the_slice(self):
        G = generate.wave_gradients()
        p, _ = generate.perlin_tables()
        for bx, by in ((0, 0), (17, 200), (255, 255)):
            want = generate._G3[p[p[p[bx] + by]]][:2]
            self.assertTrue(np.allclose(G[by, bx], want))


if __name__ == '__main__':
    unittest.main()
