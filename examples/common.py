"""Shared set-up for the showcase scenes: a landscape from the importer's Add > Terragen
Landscape pieces (Terragen's generator, surface and atmosphere presets), a camera given in the
world file's own terms, helpers to make materials that sit in the importer's haze, and render
settings for a finished picture.

Run a scene with the bpy module (pip install bpy) or Blender:
    python scene_X.py OUT.png [W H SAMPLES]
from this folder; the importer is found one folder up (or set TG_ADDON to its folder).
"""
import math
import os
import sys

ADDON = os.environ.get('TG_ADDON', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, ADDON)

import bpy  # noqa: E402
from mathutils import Vector, Matrix  # noqa: E402


def args(default_w=1600, default_h=900, default_samples=128):
    a = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
    out = a[0] if a else 'out.png'
    w, h, n = (int(v) for v in (a[1:4] if len(a) >= 4 else (default_w, default_h, default_samples)))
    return out, w, h, n


def heights(seed, size=257, gen=None, scale=30.0):
    """The generator's heights in metres (rows south to north), before the scene is built, and
    a function giving the land's height at (x, y) metres on the engine's triangles."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('tg_generate', os.path.join(ADDON, 'io_import_terragen', 'generate.py'))
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    z = g.generate(size, seed, g.Settings(**(gen or {}))).astype('float64') * scale

    def ground(x, y):
        gx = min(max(x / scale, 0.0), size - 1.001)
        gy = min(max(y / scale, 0.0), size - 1.001)
        i, j = int(gx), int(gy)
        fx, fy = gx - i, gy - j
        if fx + fy <= 1.0:
            return z[j, i] + (z[j, i + 1] - z[j, i]) * fx + (z[j + 1, i] - z[j, i]) * fy
        return z[j + 1, i + 1] + (z[j + 1, i] - z[j + 1, i + 1]) * (1.0 - fx) + (z[j, i + 1] - z[j + 1, i + 1]) * (1.0 - fy)
    return z, ground


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    import addon_utils
    addon_utils.enable('cycles', default_set=True)
    import io_import_terragen
    io_import_terragen.register()
    return io_import_terragen


class Scene:
    """A landscape and the things the showcase adds to it.  Positions are in metres in the
    terrain's own frame (x east, y north, z up), as the importer builds it."""

    def __init__(self, seed=1, size=257, surface=None, atmosphere=None, sun=None, water_level=None,
                 camera=None, target=None, zoom=1.4, image=(1600, 900), exposure=None, scale=30.0,
                 gen=None, analytic_sun=False, clouds=True, name=None, build_overrides=None):
        tg = reset()
        from io_import_terragen import build, formats, generate, landscape
        self.build, self.formats = build, formats
        # A finished picture rather than a comparison with the engine: Cycles' usual pixel filter,
        # and the sun as a lamp so the added objects cast shadows on the land (the importer's
        # shader sun shades the land from its heights only)
        build.PIXEL_FILTER = None
        build.PIXEL_BOX = False
        build.ANALYTIC_SUN = analytic_sun
        for k, v in (build_overrides or {}).items():
            setattr(build, k, v)
        settings = generate.Settings(**(gen or {}))
        self.terrain = landscape.landscape_terrain(size, seed, settings, scale)
        P = landscape.PRESETS
        layers = formats.read_srf(os.path.join(P, surface)) if surface else None
        atmos = formats.read_chunks(os.path.join(P, atmosphere)) if atmosphere else None
        world = landscape.landscape_world(sun, water_level, scale)
        wl = world.setdefault('WLDG', {})
        if camera is not None:
            for k, v in zip(('CAMX', 'CAMY', 'CAMZ'), camera):
                wl[k] = v / scale
            for k, v in zip(('TARX', 'TARY', 'TARZ'), target):
                wl[k] = v / scale
        wl['ZOOM'] = zoom
        wl['IMWI'], wl['IMHI'] = image
        if exposure is not None:
            wl['EXPO'] = exposure
        self.scale = scale
        self.s = formats.scene_settings(self.terrain, world, atmos)
        self.hz = build.engine_haze(self.s, self.terrain) if build.ENGINE_ATMOSPHERE else build.haze_settings(self.s, scale)
        self.made = build.import_scene(bpy.context, self.terrain, layers, world, atmos, name=name or 'Terragen %d' % seed,
                                       water='ON' if water_level is not None else 'OFF',
                                       clouds='AUTO' if clouds else 'OFF')
        self.coll = bpy.data.collections.new('Showcase')
        bpy.context.scene.collection.children.link(self.coll)
        self.sun_dir = Vector(formats.sun_direction(self.s['sun_heading'], self.s['sun_alt']))

    # --------------------------------------------------------------------------- the land
    def ground(self, x, y):
        """Height of the land in metres at (x, y) metres, on the engine's triangles."""
        t = self.terrain
        gx = min(max(x / t.scale, 0.0), t.w - 1.001)
        gy = min(max(y / t.scale, 0.0), t.h - 1.001)
        i, j = int(gx), int(gy)
        fx, fy = gx - i, gy - j
        z00, z10, z01, z11 = t.height(i, j), t.height(i + 1, j), t.height(i, j + 1), t.height(i + 1, j + 1)
        if fx + fy <= 1.0:
            return z00 + (z10 - z00) * fx + (z01 - z00) * fy
        return z11 + (z01 - z11) * (1.0 - fx) + (z10 - z11) * (1.0 - fy)

    # --------------------------------------------------------------------------- materials
    def material(self, name, make, haze=True):
        """A node material whose surface is make(T) (a shader socket), with the importer's haze
        between the camera and it, as the land, water and clouds have."""
        build = self.build
        m = bpy.data.materials.new(name)
        try:
            m.use_nodes = True
        except Exception:
            pass
        m.node_tree.nodes.clear()
        T = build._Tree(m.node_tree)
        out = T.node('ShaderNodeOutputMaterial', (1200, 0))
        sh = make(T)
        if haze and self.hz:
            sh = build._hazed(T, sh, self.hz)
        T.link(sh, out.inputs['Surface'])
        return m

    def metal(self, name, colour, rough=0.08, aniso=0.0, haze=True):
        def make(T):
            b = T.node('ShaderNodeBsdfPrincipled')
            b.inputs['Base Color'].default_value = tuple(colour) + (1.0,)
            b.inputs['Metallic'].default_value = 1.0
            b.inputs['Roughness'].default_value = rough
            if aniso and 'Anisotropic' in b.inputs:
                b.inputs['Anisotropic'].default_value = aniso
            return b.outputs[0]
        return self.material(name, make, haze)

    def plastic(self, name, colour, rough=0.4, metallic=0.0, haze=True):
        def make(T):
            b = T.node('ShaderNodeBsdfPrincipled')
            b.inputs['Base Color'].default_value = tuple(colour) + (1.0,)
            b.inputs['Metallic'].default_value = metallic
            b.inputs['Roughness'].default_value = rough
            return b.outputs[0]
        return self.material(name, make, haze)

    def glow(self, name, colour, strength, haze=True):
        def make(T):
            e = T.node('ShaderNodeEmission')
            e.inputs['Color'].default_value = tuple(colour) + (1.0,)
            e.inputs['Strength'].default_value = strength
            return e.outputs[0]
        return self.material(name, make, haze)

    def glass(self, name, colour=(1, 1, 1), rough=0.0, ior=1.45, haze=True):
        def make(T):
            b = T.node('ShaderNodeBsdfPrincipled')
            b.inputs['Base Color'].default_value = tuple(colour) + (1.0,)
            b.inputs['Roughness'].default_value = rough
            b.inputs['IOR'].default_value = ior
            k = 'Transmission Weight' if 'Transmission Weight' in b.inputs else 'Transmission'
            b.inputs[k].default_value = 1.0
            return b.outputs[0]
        return self.material(name, make, haze)

    # --------------------------------------------------------------------------- objects
    def add(self, ob, mat=None):
        self.coll.objects.link(ob)
        if mat is not None and ob.type in ('MESH', 'CURVE'):
            ob.data.materials.append(mat)
        return ob

    def mesh_from_bmesh(self, name, bm, mat=None, smooth=True, loc=(0, 0, 0), rot=None, scale=None):
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me)
        bm.free()
        if smooth:
            me.shade_smooth()
        ob = bpy.data.objects.new(name, me)
        ob.location = loc
        if rot is not None:
            ob.rotation_euler = rot
        if scale is not None:
            ob.scale = scale
        return self.add(ob, mat)

    def light(self, name, kind, loc, energy, colour=(1, 1, 1), radius=0.1, rot=None, **props):
        L = bpy.data.lights.new(name, kind)
        L.energy = energy
        L.color = colour
        if hasattr(L, 'shadow_soft_size'):
            L.shadow_soft_size = radius
        for k, v in props.items():
            setattr(L, k, v)
        ob = bpy.data.objects.new(name, L)
        ob.location = loc
        if rot is not None:
            ob.rotation_euler = rot
        return self.add(ob)

    def aim(self, ob, target):
        d = Vector(target) - ob.location
        ob.rotation_mode = 'QUATERNION'
        ob.rotation_quaternion = d.to_track_quat('-Z', 'Y')

    def mist_box(self, name, centre, size, density, colour=(1, 1, 1), anisotropy=0.3, height_falloff=None):
        """A box of volume scattering (for light beams through mist): density per metre, thinning
        with height by 2^(-dz / height_falloff) from the box's bottom when that is given."""
        import bmesh
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        build = self.build
        m = bpy.data.materials.new(name)
        try:
            m.use_nodes = True
        except Exception:
            pass
        m.node_tree.nodes.clear()
        T = build._Tree(m.node_tree)
        out = T.node('ShaderNodeOutputMaterial', (900, 0))
        vol = T.node('ShaderNodeVolumePrincipled', (600, 0))
        vol.inputs['Color'].default_value = tuple(colour) + (1.0,)
        vol.inputs['Anisotropy'].default_value = anisotropy
        if height_falloff:
            geo = T.node('ShaderNodeNewGeometry')
            sep = T.node('ShaderNodeSeparateXYZ')
            T.link(geo.outputs['Position'], sep.inputs[0])
            dz = T.math('SUBTRACT', sep.outputs[2], centre[2] - size[2] / 2.0)
            T.link(T.math('MULTIPLY', T.math('POWER', 2.0, T.math('DIVIDE', dz, -height_falloff)), density),
                   vol.inputs['Density'])
        else:
            vol.inputs['Density'].default_value = density
        T.link(vol.outputs[0], out.inputs['Volume'])
        ob = self.mesh_from_bmesh(name, bm, m, smooth=False, loc=centre, scale=size)
        ob.visible_shadow = True
        return ob

    # --------------------------------------------------------------------------- render
    def render(self, out, w, h, samples, glossy=6, transmission=8, volume=0, diffuse=None, denoise=True):
        sc = bpy.context.scene
        sc.render.engine = 'CYCLES'
        cy = sc.cycles
        cy.device = 'CPU'
        cy.samples = samples
        cy.use_adaptive_sampling = True
        cy.use_denoising = denoise
        cy.glossy_bounces = glossy
        cy.transmission_bounces = transmission
        cy.volume_bounces = volume
        if diffuse is not None:
            cy.diffuse_bounces = diffuse
        cy.max_bounces = max(cy.max_bounces, glossy + transmission + 2)
        try:
            cy.pixel_filter_type = 'BLACKMAN_HARRIS'
            cy.driver_remove('filter_width')
            cy.filter_width = 1.5
        except Exception:
            pass
        sc.render.resolution_x, sc.render.resolution_y = w, h
        sc.render.resolution_percentage = 100
        sc.render.image_settings.file_format = 'PNG'
        sc.render.filepath = os.path.abspath(out)
        sc.render.threads_mode = 'AUTO'
        if hasattr(sc.render, 'compositor_device'):
            sc.render.compositor_device = 'CPU'     # no GPU here
        bpy.context.preferences.filepaths.save_version = 0
        blend = os.path.splitext(os.path.abspath(out))[0] + '.blend'
        bpy.ops.wm.save_as_mainfile(filepath=blend, compress=True)
        bpy.ops.render.render(write_still=True)
        print('wrote', out, 'and', blend)
