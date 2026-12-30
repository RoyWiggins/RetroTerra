"""The water effects' settings and shaders (needs Blender's Python module: pip install bpy; skipped without it)."""
import os
import sys
import unittest

try:
    import bpy
except ImportError:
    bpy = None

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))


def effect(name, **settings):
    return {'name': name, 'settings': settings}


@unittest.skipUnless(bpy, 'needs bpy')
class WaterEffectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import io_import_terragen
        cls.addon, cls.W = io_import_terragen, io_import_terragen.water_effects
        bpy.ops.wm.read_factory_settings(use_empty=True)
        io_import_terragen.register()

    @classmethod
    def tearDownClass(cls):
        cls.addon.unregister()

    def test_from_world(self):
        W = self.W
        self.assertEqual(W.from_world(None), ([], []))
        self.assertEqual(W.from_world({'WATR': {'LEVL': -1.0}}), ([], []))
        world = {'WATR': {'PEFL': [effect('WW - Sorta Surf Multi', NUMW=5.0, FWAV=True, SCOL=(0.5, 0.5, 1.0), SUDE=900.0),
                                   effect('Another plugin'), effect('WW - Whitecaps', SCOL=3.0)]}}
        found, unknown = W.from_world(world)
        self.assertEqual(unknown, ['Another plugin'])
        self.assertEqual([e for e, _ in found], ['surf_multi', 'whitecaps'])
        v = found[0][1]
        self.assertEqual((v['waves'], v['smooth_shore'], v['colour'], v['density'], v['depth']), (5, True, (0.5, 0.5, 1.0), 100.0, 1.5))
        self.assertIsInstance(v['waves'], int)
        self.assertEqual(found[1][1], W.defaults('whitecaps'))     # a colour of the wrong kind is left out

    def test_sidebar_keeps_settings(self):
        W, sc = self.W, bpy.context.scene
        want = [('surf', {**W.defaults('surf'), 'pattern': 1, 'depth': 4.0, 'colour': (0.25, 0.5, 1.0)}), ('lava', W.defaults('lava'))]
        W.fill_scene(sc, want)
        self.assertEqual(W.from_scene(sc), want)
        W.fill_scene(sc, [])
        self.assertEqual(W.from_scene(sc), [])

    def test_panel_draws(self):
        sc, seen = bpy.context.scene, []

        class Layout:                                   # stands in for Blender's, which needs a window
            def prop(self, data, name, **kw):
                getattr(data, name)
                seen.append(name)
            def operator(self, name, **kw):
                self_op = getattr(bpy.ops, name.split('.')[0])
                getattr(self_op, name.split('.')[1]).idname()
            def separator(self): pass
            def row(self): return self
            box = column = row
        for eid, _, _, _ in self.W.EFFECTS:
            getattr(sc.terragen_water, eid).open = True
        panel = type('P', (), {'layout': Layout()})()
        self.W.VIEW3D_PT_terragen_water.draw(panel, bpy.context)
        self.assertEqual(len(seen), sum(2 + len(st) for _, _, _, st in self.W.EFFECTS))

    def test_landscape_with_and_without(self):
        W, sc = self.W, bpy.context.scene

        def water():
            m = [ob for ob in bpy.data.objects if ob.name.endswith(' water')][-1].data.materials[0]
            return m, [n for n in m.node_tree.nodes if n.type == 'GROUP' and ' water effects' in n.node_tree.name]

        W.fill_scene(sc, [(eid, W.defaults(eid)) for eid, _, _, _ in W.EFFECTS])
        bpy.ops.object.terragen_landscape_add(size='129', clouds=False)
        self.assertEqual(water()[1], [])                          # off unless asked for
        bpy.context.view_layer.objects.active = next(ob for ob in bpy.data.objects if ob.name.endswith(' terrain'))
        bpy.ops.terragen.water_rebuild()
        m, fx = water()
        self.assertEqual(len(fx), 1)
        self.assertEqual({o.name for o in fx[0].outputs}, {'density', 'colour', 'reflect', 'height 0', 'height 1', 'height 2'})
        self.assertFalse([l for t in (m.node_tree, fx[0].node_tree) for l in t.links if not l.is_valid])

    def test_each_effect_alone(self):
        W, build = self.W, self.addon.build
        gives = {'surf': 'dch', 'surf_multi': 'dc', 'whitecaps': 'dc', 'ice': 'dcr', 'lava': 'dcrh', 'ripples': 'h'}
        for eid, _, _, _ in W.EFFECTS:
            T = build._Tree(bpy.data.materials.new(eid).node_tree or bpy.data.node_groups.new(eid, 'ShaderNodeTree'))
            pts = [(T.val(float(i)), T.val(1.0)) for i in range(3)]
            fx = W.shader(T, eid, [(eid, W.defaults(eid))], pts, T.val(0.5), lambda G, x, y: G.math('ADD', x, y))
            got = ''.join(k for k, name in zip('dcrh', ('density', 'colour', 'reflect', 'heights')) if fx[name] is not None)
            self.assertEqual(got, gives[eid], eid)
            self.assertEqual(fx['calm'], eid == 'ripples')


if __name__ == '__main__':
    unittest.main()
