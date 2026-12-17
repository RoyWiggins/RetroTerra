"""build._stepped_depth (the haze summed in the engine's 64-unit steps, in closed form) against a
plain march.  build.py needs bpy, so the function is taken from its source and run with numpy."""
import ast
import math
import os
import unittest

import numpy as np

SRC = os.path.join(os.path.dirname(__file__), '..', 'io_import_terragen', 'build.py')


def _load():
    tree = ast.parse(open(SRC).read())
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_stepped_depth'][0]
    ns = {'math': math, 'STEP_LEN': 64.0}
    exec(compile(ast.Module([fn], []), SRC, 'exec'), ns)
    return ns['_stepped_depth']


UNARY = {'FLOOR': np.floor, 'CEIL': np.ceil, 'ABSOLUTE': np.abs}


def m(op, a, b=None):
    """ShaderNodeMath's operations, as Blender does them (x / 0 = 0)."""
    a = np.asarray(a, float)
    if op in UNARY:
        return UNARY[op](a)
    b = np.asarray(b, float)
    if op == 'DIVIDE':
        return np.divide(a, b, out=np.zeros(np.broadcast(a, b).shape), where=b != 0)
    return {'SUBTRACT': a - b, 'ADD': a + b, 'MULTIPLY': a * b, 'GREATER_THAN': (a > b) * 1.0,
            'LESS_THAN': (a < b) * 1.0, 'MINIMUM': np.minimum(a, b), 'MAXIMUM': np.maximum(a, b),
            'POWER': np.power(a, b)}[op]


def march(d, hc, s, hh):
    n = int(d // 64)
    rem = d - 64 * n
    total = 0.0
    for k in range(n + 1):
        t, ln = (64 * k + 32, 64) if k < n else (64 * n + rem / 2, rem)
        h = hc - s * t
        if h / hh < 6:
            total += max(0.5 ** (h / hh) - 1 / 64, 0) * ln
    return total


class SteppedDepth(unittest.TestCase):
    def test_against_march(self):
        f = _load()
        rng = np.random.default_rng(1)
        for _ in range(2000):
            hh = float(rng.choice([2.83, 10, 22.6, 45, 64, 200]))
            d = float(rng.uniform(1, 3000) * rng.choice([1, 0.05]))
            hc = float(rng.uniform(-5, 60))
            s = (hc - float(rng.uniform(-5, 40))) / d if rng.random() < 0.9 else 0.0
            got, want = float(f(m, d, hc, s, hh)), march(d, hc, s, hh)
            self.assertLess(abs(got - want), 1e-3 * max(1.0, want), (d, hc, s, hh))

    def test_thin_mist_near_and_far(self):
        # LowMist (half height 2.83) from 27 grid units up: a short steep ray to the water barely
        # reaches it, a long shallow one crosses it
        f = _load()
        near = float(f(m, 35.0, 27.4, 29.4 / 35.0, 2.83))
        far = float(f(m, 300.0, 27.4, 29.4 / 300.0, 2.83))
        self.assertAlmostEqual(near, march(35.0, 27.4, 29.4 / 35.0, 2.83), places=6)
        self.assertLess(near, 1.5)
        self.assertGreater(far, 40 * near)


if __name__ == '__main__':
    unittest.main()
