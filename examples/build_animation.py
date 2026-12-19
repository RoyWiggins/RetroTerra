"""Renders the stills for an animation of a RetroTerra landscape being built up layer by layer:
the heights level by level, the ground cover one colour at a time with its noise octave by octave,
the bumps octave by octave, then the haze, the water and the clouds.

    python examples/build_animation.py OUTDIR W H SAMPLES [FIRST LAST]

with Blender's Python (pip install bpy).  Each still is OUTDIR/step_NNN.png, its caption in
step_NNN.json; make_video.py joins them.  The video in the README: 960 540 32.  FIRST and LAST
render only those steps (ANIM_LIST=1 lists them).
"""
import inspect
import json
import math
import os
import sys

ADDON = os.environ.get('TG_ADDON', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, ADDON)
import bpy  # noqa: E402
import numpy as np  # noqa: E402

OUT = sys.argv[1]
W, H, N = int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
FIRST = int(sys.argv[5]) if len(sys.argv) > 5 else 0
LAST = int(sys.argv[6]) if len(sys.argv) > 6 else 10 ** 6
os.makedirs(OUT, exist_ok=True)

SEED, SIZE, SCALE = 9, 257, 30.0
SURFACE, ATMOS = 'GrassAndSnow2.srf', 'Clear_average.atm'
SUN = (235.0, 28.0)
WATER = -300.0
CAM = (-3000.0, -2600.0, 6500.0)       # metres, terrain frame
TAR = (2900.0, 2600.0, 0.0)
ZOOM = 1.4


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    import addon_utils
    addon_utils.enable('cycles', default_set=True)
    import io_import_terragen
    try:
        io_import_terragen.register()
    except ValueError:
        pass


reset()
from io_import_terragen import build, formats, generate, landscape  # noqa: E402

build.PIXEL_FILTER = None
build.PIXEL_BOX = False


# ------------------------------------------------------------------ the heights, level by level
def height_levels():
    """(label, n x n heights in grid units) after each level of subdivide and displace, the coarse
    points filled in between with periodic cubic interpolation."""
    src = inspect.getsource(generate.noise_generate)
    src = src.replace("        if L == lim and flag:\n",
                      "        SNAP.append(('level', L, hf, H.copy()))\n        if L == lim and flag:\n")
    src = src.replace("            glaciate(H, s.glaciation, hf)\n",
                      "            glaciate(H, s.glaciation, hf)\n            SNAP.append(('post', L, hf, H.copy()))\n")
    ns = dict(vars(generate))
    snaps = []
    ns['SNAP'] = snaps
    exec(compile(src, 'noise_generate', 'exec'), ns)
    s = generate.Settings()
    final = ns['noise_generate'](SIZE, SEED, s)
    assert np.array_equal(final, generate.generate(SIZE, SEED, s))
    top = snaps[0][1]
    out = [('Flat ground', np.zeros((SIZE, SIZE)))]
    for kind, L, hf, Hs in snaps:
        g = Hs[:-1:hf, :-1:hf].astype(np.float64)            # the points made so far (periodic)
        full = upsample(g, hf)
        n = top - L + 1
        if kind == 'level':
            lab = 'Heights: level %d of %d (points %d cells apart)' % (n, top, hf)
        else:
            lab = 'Heights: canyons and glaciers pass'
        out.append((lab, full))
    return out


def cubic_axis(g, f, axis):
    """upsample a periodic array by f along axis with Catmull-Rom"""
    g = np.moveaxis(g, axis, 0)
    n = g.shape[0]
    t = (np.arange(n * f) / f)
    i = np.floor(t).astype(int)
    u = (t - i)[:, None]
    p0, p1, p2, p3 = g[(i - 1) % n], g[i % n], g[(i + 1) % n], g[(i + 2) % n]
    r = 0.5 * ((2 * p1) + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u ** 2 + (-p0 + 3 * p1 - 3 * p2 + p3) * u ** 3)
    return np.moveaxis(r, 0, axis)


def upsample(g, f):
    if f == 1:
        r = g
    else:
        r = cubic_axis(cubic_axis(g, f, 0), f, 1)
    r = np.concatenate([r, r[:1]], axis=0)
    return np.concatenate([r, r[:, :1]], axis=1)


# ------------------------------------------------------------------ building a state
def make_scene(hgt, haze=False, water=False, clouds=False):
    reset()
    terrain = formats.Terrain(SIZE, SIZE, SCALE, (hgt * SCALE).ravel())
    layers = formats.read_srf(os.path.join(landscape.PRESETS, SURFACE))
    atmos = formats.read_chunks(os.path.join(landscape.PRESETS, ATMOS))
    world = landscape.landscape_world(SUN, WATER, SCALE)
    wl = world.setdefault('WLDG', {})
    for k, v in zip(('CAMX', 'CAMY', 'CAMZ'), CAM):
        wl[k] = v / SCALE
    for k, v in zip(('TARX', 'TARY', 'TARZ'), TAR):
        wl[k] = v / SCALE
    wl['ZOOM'] = ZOOM
    wl['IMWI'], wl['IMHI'] = W, H
    build.import_scene(bpy.context, terrain, layers, world, atmos, name='Build',
                       water='ON' if water else 'OFF', clouds='AUTO' if clouds else 'OFF', haze=haze)
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = N
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.use_denoising = True
    sc.render.resolution_x, sc.render.resolution_y = W, H
    sc.render.resolution_percentage = 100
    if hasattr(sc.render, 'compositor_device'):
        sc.render.compositor_device = 'CPU'
    sc.render.image_settings.file_format = 'PNG'
    return Controls(layers)


def _math(tree, op, a=None, b=None, c=None):
    n = tree.nodes.new('ShaderNodeMath')
    n.operation = op
    for i, v in enumerate((a, b, c)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = float(v)
        else:
            tree.links.new(v, n.inputs[i])
    return n


class Controls:
    """Handles on the land's shader: a gate on each surface layer, a weight on each octave of
    each layer's coverage noise (0: that octave held at its average) and each bump octave."""

    def __init__(self, layers):
        mat = bpy.data.materials['Build surface']
        T = mat.node_tree
        self.layers = layers
        img = build._noise_table_image()
        px = np.array(img.pixels[:]).reshape(-1, 4)[:, 0]
        mean = float(px.mean())
        self.gates = {}
        for i, L in enumerate(layers):
            if i == 0:
                continue
            want = tuple(round(c, 4) for c in L.colour)
            def bcol(n):
                return [s for s in n.inputs if s.identifier == 'B_Color'][0]
            mix = [n for n in T.nodes if n.bl_idname == 'ShaderNodeMix' and n.data_type == 'RGBA'
                   and not bcol(n).is_linked
                   and tuple(round(c, 4) for c in bcol(n).default_value[:3]) == want]
            assert len(mix) == 1, (L.name, len(mix))
            fac = [s for s in mix[0].inputs if s.identifier == 'Factor_Float'][0]
            src = fac.links[0].from_socket
            g = _math(T, 'MULTIPLY', None, 1.0)
            T.links.new(src, g.inputs[0])
            for lk in list(src.links):
                if lk.to_node != g:
                    T.links.new(g.outputs[0], lk.to_socket)
            self.gates[i] = g
        # coverage noise groups, one per child layer, in layer order
        groups = sorted([ng for ng in bpy.data.node_groups if ng.name.startswith('Build surface cover noise')],
                        key=lambda ng: ng.name)
        assert len(groups) == len(layers) - 1, [g.name for g in groups]
        self.octaves = {}
        for i, G in enumerate(groups, start=1):
            ctl = {}
            for n in list(G.nodes):
                if n.bl_idname == 'ShaderNodeMath' and n.operation == 'GREATER_THAN' and not n.inputs[1].is_linked:
                    k = int(round(n.inputs[1].default_value))
                    M = n.outputs[0].links[0].to_node
                    vin = [s for s in M.inputs if s.is_linked and s.links[0].from_node != n][0]
                    v = vin.links[0].from_socket
                    d = _math(G, 'SUBTRACT', v, mean)
                    e = _math(G, 'MULTIPLY_ADD', d.outputs[0], 1.0, mean)
                    G.links.new(e.outputs[0], vin)
                    ctl[k] = e
            self.octaves[i] = ctl
        bg = [ng for ng in bpy.data.node_groups if ng.name.startswith('Build surface bumps')]
        assert len(bg) == 1
        self.bumps = {}
        for n in bg[0].nodes:
            if n.bl_idname == 'ShaderNodeMath' and n.operation == 'GREATER_THAN' and not n.inputs[1].is_linked:
                self.bumps[int(round(n.inputs[1].default_value))] = n

    def set(self, shown_layers, octaves_shown, bumps_to):
        """shown_layers: layer indices shown; octaves_shown: {layer: number of octaves drawn
        (others at their average)}; bumps_to: the last bump octave drawn (1: none)"""
        for i, g in self.gates.items():
            g.inputs[1].default_value = 1.0 if i in shown_layers else 0.0
        for i, ctl in self.octaves.items():
            k_on = octaves_shown.get(i, 99)
            for k, e in ctl.items():
                e.inputs[1].default_value = 1.0 if k < k_on else 0.0
        for l, n in self.bumps.items():
            n.inputs[1].default_value = float(l) if l <= bumps_to else 999.0


def render(idx, label):
    path = os.path.join(OUT, 'step_%03d.png' % idx)
    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    with open(os.path.join(OUT, 'step_%03d.json' % idx), 'w') as f:
        json.dump({'label': label}, f)
    print('RENDERED', idx, label, flush=True)


# ------------------------------------------------------------------ the steps
def steps():
    """(label, scene key, control settings) in order"""
    lv = height_levels()
    final = lv[-1][1]
    out = []
    for lab, h in lv:
        out.append((lab, ('h', lab), dict(shown_layers=(), octaves_shown={}, bumps_to=1)))
    layers = formats.read_srf(os.path.join(landscape.PRESETS, SURFACE))
    shown = []
    OCT = int(os.environ.get('ANIM_OCTAVES', '12'))
    for i in range(1, len(layers)):
        shown.append(i)
        for k in range(1, OCT + 1):
            octs = {i: k}
            last = 99 if k == OCT else k
            octs = {i: last}
            lab = 'Ground cover: %s (colour %d of %d), noise octave %d' % (layers[i].name, i + 1, len(layers), k) \
                if k < OCT else 'Ground cover: %s (colour %d of %d), all octaves' % (layers[i].name, i + 1, len(layers))
            out.append((lab, ('full',), dict(shown_layers=tuple(shown), octaves_shown=octs, bumps_to=1)))
    for b in range(2, 15):
        out.append(('Bumps: octave %d' % (b - 1), ('full',), dict(shown_layers=tuple(shown), octaves_shown={}, bumps_to=b)))
    allon = dict(shown_layers=tuple(shown), octaves_shown={}, bumps_to=99)
    out.append(('Haze and sky light', ('haze',), allon))
    out.append(('Water', ('water',), allon))
    out.append(('Clouds', ('clouds',), allon))
    return out, dict(lv), final


def main():
    st, hmap, final = steps()
    print('STEPS', len(st), flush=True)
    for i, (lab, key, _) in enumerate(st):
        print('  %3d %s' % (i, lab))
    if os.environ.get('ANIM_LIST'):
        return
    cur, ctl = None, None
    for i, (lab, key, cs) in enumerate(st):
        if i < FIRST or i > LAST:
            continue
        if key != cur:
            if key[0] == 'h':
                ctl = make_scene(hmap[key[1]])
            elif key[0] == 'full':
                ctl = make_scene(final)
            elif key[0] == 'haze':
                ctl = make_scene(final, haze=True)
            elif key[0] == 'water':
                ctl = make_scene(final, haze=True, water=True)
            else:
                ctl = make_scene(final, haze=True, water=True, clouds=True)
            cur = key
        ctl.set(**cs)
        render(i, lab)


main()
