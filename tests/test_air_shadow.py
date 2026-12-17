"""build.shadow_heights (the engine's map of the terrain's shadow in the air) against a plain
march toward the sun.  build.py needs bpy, so the function is taken from its source."""
import ast
import math
import os
import unittest

import numpy as np

SRC = os.path.join(os.path.dirname(__file__), '..', 'io_import_terragen', 'build.py')


def _load():
    tree = ast.parse(open(SRC).read())
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'shadow_heights'][0]
    ns = {'math': math}
    exec(compile(ast.Module([fn], []), SRC, 'exec'), ns)
    return ns['shadow_heights']


def _march(H, heading, alt, step=0.25):
    """For each point, the highest of the ground and every point toward the sun, less the sun's
    rise over the distance, by bilinear lookups along the line."""
    h, w = H.shape
    hd = math.radians(heading)
    ux, uy, rise = math.sin(hd), math.cos(hd), math.tan(math.radians(alt))
    yy, xx = np.mgrid[0:h, 0:w].astype(float)
    best = H.copy()
    k = step
    while k < math.hypot(h, w):
        X, Y = xx + ux * k, yy + uy * k
        ok = (X >= 0) & (X <= w - 1) & (Y >= 0) & (Y <= h - 1)
        if not ok.any():
            break
        Xc, Yc = np.clip(X, 0, w - 1), np.clip(Y, 0, h - 1)
        x0 = np.minimum(np.floor(Xc).astype(int), w - 2)
        y0 = np.minimum(np.floor(Yc).astype(int), h - 2)
        fx, fy = Xc - x0, Yc - y0
        v = (H[y0, x0] * (1 - fx) * (1 - fy) + H[y0, x0 + 1] * fx * (1 - fy)
             + H[y0 + 1, x0] * (1 - fx) * fy + H[y0 + 1, x0 + 1] * fx * fy) - rise * k
        best = np.where(ok, np.maximum(best, v), best)
        k += step
    return best


class TestAirShadow(unittest.TestCase):
    def test_against_march(self):
        f = _load()
        rng = np.random.default_rng(3)
        H = rng.normal(size=(65, 65)).cumsum(0).cumsum(1) * 0.05
        for heading, alt in ((-60, 25), (120, 30), (10, 15), (200, 40)):
            a, b = f(H, heading, alt), _march(H, heading, alt)
            self.assertTrue(np.all(a >= H - 1e-9))
            self.assertLess(np.abs(a - b).mean(), 0.1, (heading, alt))

    def test_ridge(self):
        """A wall across the terrain shades the air behind it to its height less the sun's rise."""
        f = _load()
        H = np.zeros((40, 40))
        H[:, 30] = 10.0                       # a wall along y at x = 30; sun to the east (+x)
        s = f(H, 90.0, 45.0)
        self.assertAlmostEqual(s[20, 25], 5.0, places=6)
        self.assertAlmostEqual(s[20, 35], 0.0, places=6)


if __name__ == '__main__':
    unittest.main()
