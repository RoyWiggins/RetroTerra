"""Night skies for real places: the stars where they stand for the place, date and time, the Milky
Way, the Moon with its phase (seen from the Earth), moonlight, and a sky that darkens through
twilight.

Stars: the HYG database v4.1 (Hipparcos, Yale Bright Star Catalog and Gliese, compiled by David
Nash, CC BY-SA 4.0), to magnitude 7.5, in stars_hyg41.csv.gz.  Positions are J2000 moved by
their proper motion, then on the Earth precessed to the date (IAU 1976) and turned by the
sidereal time, with refraction near the horizon; on the Moon and Mars turned by the IAU models of
their spin (planets.py), as the sun is.  Nutation and aberration (under 40") are left out.

The stars are a point cloud on a sphere round the camera (a handler keeps it there), each point a
fixed number of pixels across whatever the lens and image size, its brightness from its
magnitude, dimmed by the air toward the horizon and faded out as the sky brightens.  The Milky
Way is drawn in the sky by a shader in galactic coordinates (a smooth band with a brighter middle
toward Sagittarius, the Great Rift and noise), not from a survey image.

Brightness here is a photograph's, not the eye's: the night is shown lighter than it is, as a
long exposure would, so that moonlit ground reads and the stars show.
"""
import datetime
import gzip
import math
import os

try:
    import numpy as np
except ImportError:
    np = None

from . import planets

STARS = os.path.join(os.path.dirname(__file__), 'stars_hyg41.csv.gz')
CREDIT = ('Stars: HYG database v4.1 (David Nash, astronexus.com), from Hipparcos, the Yale Bright Star '
          'Catalog and Gliese, CC BY-SA 4.0')

# the sky's brightness by the sun's height below the horizon: it falls tenfold for every 10
# degrees on the Earth (civil dusk a quarter, astronomical night a fiftieth of sunset's), a
# little slower on dusty Mars, to the night's own floor
DARKEN = {'EARTH': 0.1, 'MARS': 0.07}
NIGHT_FLOOR = 0.01
NIGHT_GROUND = 0.02       # the light left on a moonless night (starlight, airglow), a little lifted for the photo
MOONLIGHT = 0.08          # a full moon's light on the ground, against the sun's at the same height
LIMIT_DARK = 6.5          # the faintest stars in a dark sky
EXTINCTION = {'EARTH': 0.22, 'MARS': 0.5, 'MOON': 0.0}     # magnitudes per air mass at the zenith
STAR_PIXELS = 0.75        # a faint star's radius, pixels
STAR_GAIN = 1.2           # the brightness of a magnitude 1 star's middle
STAR_SLOPE = 0.32         # brightness falls by 10 ** -slope per magnitude (the eye's and a photo's, not 0.4)


# ------------------------------------------------------------------ time and frames
def _days(when):
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    j2000 = datetime.datetime(2000, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)
    ut = (when - j2000).total_seconds() / 86400.0
    return ut, (ut + 69.184 / 86400.0) / 36525.0


def _r1(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, s], [0, -s, c]])


def _r2(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])


def _r3(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])


def precession(T):
    """J2000 mean equator to the mean equator of date (IAU 1976, Lieske)."""
    a = math.radians(1.0 / 3600.0)
    zeta = (2306.2181 * T + 0.30188 * T * T + 0.017998 * T ** 3) * a
    z = (2306.2181 * T + 1.09468 * T * T + 0.018203 * T ** 3) * a
    theta = (2004.3109 * T - 0.42665 * T * T - 0.041833 * T ** 3) * a
    return _r3(-z) @ _r2(theta) @ _r3(-zeta)


def gmst(ut):
    """Greenwich mean sidereal time, degrees, for ut days from J2000 (UT)."""
    T = ut / 36525.0
    return (280.46061837 + 360.98564736629 * ut + 0.000387933 * T * T - T ** 3 / 38710000.0) % 360.0


def to_local(body, lat, lon, when):
    """The matrix taking ICRF (J2000 equatorial) unit vectors to the place's east, north, up."""
    la = math.radians(lat)
    if body == 'EARTH':
        ut, T = _days(when)
        lst = math.radians(gmst(ut) + lon)
        eq = _r3(lst) @ precession(T)          # x toward the meridian's point on the equator
        enu = np.array([[0.0, 1.0, 0.0],
                        [-math.sin(la), 0.0, math.cos(la)],
                        [math.cos(la), 0.0, math.sin(la)]])
        return enu @ eq
    dd, T = planets._days(when)
    a, dl, W = planets._orientation(body, T, dd)
    a, dl, W = math.radians(a), math.radians(dl), math.radians(W % 360.0)
    bodyfix = _r3(W) @ _r1(math.pi / 2 - dl) @ _r3(math.pi / 2 + a)
    lo = math.radians(lon)
    enu = np.array([[-math.sin(lo), math.cos(lo), 0.0],
                    [-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la)],
                    [math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)]])
    return enu @ bodyfix


def refraction(alt_deg):
    """Earth's refraction, degrees, to add to a true altitude (Saemundsson, 10 C, 1010 hPa)."""
    h = np.maximum(alt_deg, -1.0)
    return 1.02 / np.tan(np.radians(h + 10.3 / (h + 5.11))) / 60.0


def airmass(alt_deg):
    """Kasten and Young's air mass, for the dimming of stars near the horizon."""
    h = np.maximum(alt_deg, 0.0)
    return 1.0 / (np.sin(np.radians(h)) + 0.50572 * (h + 6.07995) ** -1.6364)


# ------------------------------------------------------------------ the stars
_cat = None


def catalogue():
    """(ra, dec in radians at J2000, pmra*, pmdec in radians a year, V, B-V) arrays."""
    global _cat
    if _cat is None:
        rows = []
        with gzip.open(STARS, 'rt') as f:
            for line in f:
                if line.startswith('#'):
                    continue
                p = line.rstrip('\n').split(',')
                rows.append((float(p[0]), float(p[1]), float(p[2] or 0), float(p[3] or 0), float(p[4]),
                             float(p[5]) if p[5] else 0.6))
        a = np.array(rows)
        mas = math.radians(1.0 / 3600000.0)
        _cat = (np.radians(a[:, 0]), np.radians(a[:, 1]), a[:, 2] * mas, a[:, 3] * mas, a[:, 4], a[:, 5])
    return _cat


def star_vectors(when):
    """Unit vectors (ICRF) of the catalogue's stars at when, moved by their proper motion."""
    ra, dec, pmra, pmdec, mag, ci = catalogue()
    ut, T = _days(when)
    yr = T * 100.0
    d = dec + pmdec * yr
    r = ra + pmra * yr / np.maximum(np.cos(dec), 1e-6)
    return np.stack([np.cos(d) * np.cos(r), np.cos(d) * np.sin(r), np.sin(d)], axis=1)


def temperature(bv):
    """A star's colour temperature from its B-V (Ballesteros 2012)."""
    bv = np.clip(bv, -0.4, 2.0)
    return 4600.0 * (1.0 / (0.92 * bv + 1.7) + 1.0 / (0.92 * bv + 0.62))


def local_stars(body, lat, lon, when, limit):
    """The stars above the horizon for the place and time: (unit vectors east, north, up;
    apparent magnitude after the air's dimming; colour temperature), down to magnitude limit."""
    v = star_vectors(when) @ to_local(body, lat, lon, when).T
    mag, ci = catalogue()[4], catalogue()[5]
    alt = np.degrees(np.arcsin(np.clip(v[:, 2], -1, 1)))
    if body == 'EARTH':
        new = alt + refraction(alt)
        keep = new > -1.0
        # lift the vector to the refracted altitude, keeping its bearing
        hz = np.hypot(v[:, 0], v[:, 1])
        k = np.cos(np.radians(new)) / np.maximum(hz, 1e-9)
        v = np.stack([v[:, 0] * k, v[:, 1] * k, np.sin(np.radians(new))], axis=1)
        alt = new
    else:
        keep = alt > -1.0
    m = mag + EXTINCTION[body] * (airmass(alt) - 1.0)
    keep &= m <= limit
    return v[keep], m[keep], temperature(ci[keep])


# ------------------------------------------------------------------ the Moon, seen from the Earth
def moon_local(lat, lon, when):
    """The Moon's topocentric (east, north, up) unit vector, and its illuminated fraction, from a
    place on the Earth (the Astronomical Almanac's low-precision Moon, with the parallax)."""
    ut, T = _days(when)
    g = np.array(planets._moon_geo(T))          # ecliptic of date, km
    eps = math.radians(23.439291 - 0.0130042 * T)
    eq = np.array([g[0], g[1] * math.cos(eps) - g[2] * math.sin(eps), g[1] * math.sin(eps) + g[2] * math.cos(eps)])
    # the observer on the Earth's surface, in the same frame (equator of date)
    lst = math.radians(gmst(ut) + lon)
    la = math.radians(lat)
    obs = 6378.14 * np.array([math.cos(la) * math.cos(lst), math.cos(la) * math.sin(lst), math.sin(la)])
    topo = eq - obs
    enu = np.array([[0.0, 1.0, 0.0], [-math.sin(la), 0.0, math.cos(la)], [math.cos(la), 0.0, math.sin(la)]])
    v = enu @ (_r3(lst) @ topo)
    v /= np.linalg.norm(v)
    # phase: the angle sun - earth - moon
    emb = planets._helio('EMB', T)
    sun_geo = -np.array(emb)
    cos_el = np.dot(sun_geo, g) / (np.linalg.norm(sun_geo) * np.linalg.norm(g))
    fraction = (1.0 - cos_el) / 2.0
    return v, fraction


def moon_position(lat, lon, when):
    """(azimuth, altitude, illuminated fraction) of the Moon from a place on the Earth."""
    v, f = moon_local(lat, lon, when)
    return math.degrees(math.atan2(v[0], v[1])) % 360.0, math.degrees(math.asin(v[2])), f


# ------------------------------------------------------------------ what lights the night
def night_plan(body, lat, lon, when, sun):
    """How the night is lit: a dict with 'light' ('SUN', 'MOON' or None), its heading and
    altitude, 'scale' (the sky's and the light's brightness against day, for the atmosphere),
    'limit' (the faintest stars shown), 'milky' (the Milky Way's strength, 0 to 1), and the Moon's
    own place and phase where it is drawn."""
    az, alt = sun
    plan = dict(light='SUN', heading=az, alt=alt, scale=1.0, moon=None, body=body)
    if body == 'MOON':
        # no air: the sky is black by day too, but a sunlit ground leaves only the brightest
        # stars in a photograph exposed for it
        plan['limit'] = LIMIT_DARK if alt < -0.5 else 1.5
        plan['milky'] = 1.0 if alt < -0.5 else 0.0
        return plan
    sky = 1.0 if alt >= 0.0 else max(10.0 ** (DARKEN[body] * alt), NIGHT_FLOOR)
    if body == 'EARTH':
        maz, malt, frac = moon_position(lat, lon, when)
        plan['moon'] = (maz, malt, frac)
        # the Moon lights the night once it outshines the twilight
        moon = MOONLIGHT * frac ** 1.5 if malt > 0.0 else 0.0
        if malt > 0.0 and moon > sky and alt < -6.0:
            plan.update(light='MOON', heading=maz, alt=malt, scale=max(moon, NIGHT_FLOOR))
            sky = max(moon * max(math.sin(math.radians(malt)), 0.2), NIGHT_FLOOR)
        else:
            plan['scale'] = max(sky, NIGHT_GROUND)
    else:
        plan['scale'] = max(sky, NIGHT_GROUND)
    plan['sky'] = sky
    plan['limit'] = LIMIT_DARK - 2.5 * math.log10(max(sky, NIGHT_FLOOR) / NIGHT_FLOOR)
    plan['milky'] = max(0.0, min(1.0, (plan['limit'] - 4.8) / 1.5))
    return plan


def apply_plan(world, atmos, plan):
    """Set the world's sun (the light of the night: the sun, or the Moon in its place) and dim
    the atmosphere's sun and sky light by the plan's scale.  world: the landscape's world dict."""
    if plan['light'] is None or plan['body'] == 'MOON':
        return
    s = world.setdefault('ATLI', {}).setdefault('SUN ', {})
    s['HEAD'], s['ALT '] = float(plan['heading']), float(plan['alt'])
    base = (atmos or {}).get('ATLI', {})
    stre = base.get('SUN ', {}).get('STRE', 1.5)
    brsc = base.get('BGLI', {}).get('BRSC', 0.49)
    s['STRE'] = float(stre) * plan['scale']
    world['ATLI'].setdefault('BGLI', {})['BRSC'] = float(brsc) * plan['scale']
    if plan['light'] == 'MOON':
        s['DIAM'] = 0.52
        s['LIGC'] = (0.80, 0.86, 1.0)       # moonlit scenes read bluish to the eye


# ------------------------------------------------------------------ Blender objects
def _bpy():
    import bpy
    return bpy


def _star_group():
    bpy = _bpy()
    name = 'Terragen stars'
    g = bpy.data.node_groups.get(name)
    if g is not None:
        return g
    g = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    g.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    g.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N = g.nodes
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    pix = N.new('ShaderNodeValue')          # a pixel's angle, set by follow()
    pix.name = pix.label = 'Pixel'
    pix.outputs[0].default_value = 0.001
    size = N.new('GeometryNodeInputNamedAttribute')
    size.data_type = 'FLOAT'
    size.inputs['Name'].default_value = 'size'
    mul = N.new('ShaderNodeMath')
    mul.operation = 'MULTIPLY'
    m2p = N.new('GeometryNodeMeshToPoints')
    L = g.links
    L.new(size.outputs['Attribute'], mul.inputs[0])
    L.new(pix.outputs[0], mul.inputs[1])
    L.new(gi.outputs['Geometry'], m2p.inputs['Mesh'])
    L.new(mul.outputs[0], m2p.inputs['Radius'])
    setm = N.new('GeometryNodeSetMaterial')
    setm.inputs['Material'].default_value = _star_material()
    L.new(m2p.outputs['Points'], setm.inputs['Geometry'])
    L.new(setm.outputs['Geometry'], go.inputs['Geometry'])
    return g


def _star_material():
    bpy = _bpy()
    m = bpy.data.materials.get('Terragen stars')
    if m is not None:
        return m
    m = bpy.data.materials.new('Terragen stars')
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    N.clear()
    out = N.new('ShaderNodeOutputMaterial')
    em = N.new('ShaderNodeEmission')
    bb = N.new('ShaderNodeBlackbody')
    temp = N.new('ShaderNodeAttribute')
    temp.attribute_name = 'temperature'
    bright = N.new('ShaderNodeAttribute')
    bright.attribute_name = 'brightness'
    # stars look whiter than their blackbody: half way to white
    mix = N.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    mix.inputs['Factor'].default_value = 0.45
    mix.inputs['A'].default_value = (1.0, 1.0, 1.0, 1.0)
    L.new(temp.outputs['Fac'], bb.inputs['Temperature'])
    L.new(bb.outputs['Color'], mix.inputs['B'])
    L.new(mix.outputs['Result'], em.inputs['Color'])
    L.new(bright.outputs['Fac'], em.inputs['Strength'])
    # light added to the sky behind, never hiding it (a star fainter than a moonlit sky adds little)
    add = N.new('ShaderNodeAddShader')
    L.new(N.new('ShaderNodeBsdfTransparent').outputs[0], add.inputs[0])
    L.new(em.outputs[0], add.inputs[1])
    L.new(add.outputs[0], out.inputs['Surface'])
    cm = getattr(m, 'cycles', None)
    if cm is not None and hasattr(cm, 'emission_sampling'):
        cm.emission_sampling = 'NONE'        # they light nothing: only seen
    return m


def star_object(name, collection, vecs, mags, temps, limit):
    """The stars as a point cloud round the camera: vertices on a unit sphere (scaled by the
    handler to just inside the camera's far clip), each with its size in pixels and brightness."""
    bpy = _bpy()
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(vecs))
    me.vertices.foreach_set('co', vecs.astype(np.float32).ravel())
    # faint stars a fixed size, bright ones a little bigger, as in a photograph; the
    # brightness fades to nothing at the limit so no star pops in
    bright = STAR_GAIN * 10.0 ** (-STAR_SLOPE * (mags - 1.0))
    fade = np.clip((limit - mags) / 0.8, 0.0, 1.0)
    size = STAR_PIXELS * (1.0 + 0.45 * np.clip(2.5 - mags, 0.0, 4.0))
    bright = bright * fade / (size / STAR_PIXELS) ** 1.2
    for nm, vals in (('size', size), ('brightness', bright), ('temperature', temps)):
        a = me.attributes.new(nm, 'FLOAT', 'POINT')
        a.data.foreach_set('value', vals.astype(np.float32))
    ob = bpy.data.objects.new(name, me)
    collection.objects.link(ob)
    mod = ob.modifiers.new('Stars', 'NODES')
    mod.node_group = _star_group()
    ob['terragen_stars'] = True
    for attr in ('visible_diffuse', 'visible_shadow', 'visible_transmission', 'visible_volume_scatter'):
        if hasattr(ob, attr):
            setattr(ob, attr, False)
    return ob


def moon_object(name, collection, plan):
    """The Moon's disc, lit on the sun's side, as a sphere just inside the far clip."""
    bpy = _bpy()
    maz, malt, frac = plan['moon']
    me = bpy.data.meshes.new(name)
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24, radius=1.0)
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    collection.objects.link(ob)
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    N.clear()
    out = N.new('ShaderNodeOutputMaterial')
    em = N.new('ShaderNodeEmission')
    geo = N.new('ShaderNodeNewGeometry')
    dot = N.new('ShaderNodeVectorMath')
    dot.operation = 'DOT_PRODUCT'
    from . import formats
    dot.inputs[1].default_value = tuple(formats.sun_direction(plan['sun_heading'], plan['sun_alt']))
    L.new(geo.outputs['Normal'], dot.inputs[0])
    ramp = N.new('ShaderNodeMapRange')
    ramp.inputs['From Min'].default_value = -0.03
    ramp.inputs['From Max'].default_value = 0.35
    ramp.inputs['To Min'].default_value = 0.0
    ramp.inputs['To Max'].default_value = 1.0
    L.new(dot.outputs['Value'], ramp.inputs['Value'])
    tex = N.new('ShaderNodeTexNoise')
    tex.inputs['Scale'].default_value = 2.2
    tex.inputs['Detail'].default_value = 4.0
    L.new(geo.outputs['Position'], tex.inputs['Vector'])
    mare = N.new('ShaderNodeMapRange')          # darker seas, roughly
    mare.inputs['From Min'].default_value = 0.42
    mare.inputs['From Max'].default_value = 0.58
    mare.inputs['To Min'].default_value = 0.62
    mare.inputs['To Max'].default_value = 1.0
    L.new(tex.outputs['Fac'], mare.inputs['Value'])
    mul = N.new('ShaderNodeMath')
    mul.operation = 'MULTIPLY'
    mul.inputs[1].default_value = 1.6
    L.new(mare.outputs['Result'], mul.inputs[0])
    em.inputs['Color'].default_value = (1.0, 0.97, 0.92, 1.0)
    L.new(mul.outputs[0], em.inputs['Strength'])
    # the dark part lets the sky show through it: the air's glow lies in front of the Moon
    clear = N.new('ShaderNodeBsdfTransparent')
    mix = N.new('ShaderNodeMixShader')
    L.new(ramp.outputs['Result'], mix.inputs['Fac'])
    L.new(clear.outputs[0], mix.inputs[1])
    L.new(em.outputs[0], mix.inputs[2])
    L.new(mix.outputs[0], out.inputs['Surface'])
    cm = getattr(m, 'cycles', None)
    if cm is not None and hasattr(cm, 'emission_sampling'):
        cm.emission_sampling = 'NONE'
    me.materials.append(m)
    d = (math.sin(math.radians(maz)) * math.cos(math.radians(malt)),
         math.cos(math.radians(maz)) * math.cos(math.radians(malt)), math.sin(math.radians(malt)))
    ob['terragen_moon'] = d
    for attr in ('visible_diffuse', 'visible_shadow', 'visible_transmission', 'visible_volume_scatter'):
        if hasattr(ob, attr):
            setattr(ob, attr, False)
    return ob


def milky_way(world, M, strength, body):
    """Add the Milky Way to what the camera sees of the world's sky.  M: ICRF to local matrix."""
    if strength <= 0.0 or world is None or not world.use_nodes:
        return
    nt = world.node_tree
    bg = next((n for n in nt.nodes if n.type == 'BACKGROUND'), None)
    if bg is None or not bg.inputs['Color'].is_linked:
        return
    # the galactic pole and centre (J2000), as the place sees them
    gp = M @ _unit(192.85948, 27.12825)
    gc = M @ _unit(266.40510, -28.93617)
    gy = np.cross(gp, gc)
    N, L = nt.nodes, nt.links
    src = bg.inputs['Color'].links[0].from_socket
    tc = N.new('ShaderNodeTexCoord')
    nrm = N.new('ShaderNodeVectorMath')
    nrm.operation = 'NORMALIZE'
    L.new(tc.outputs['Generated'], nrm.inputs[0])

    def dot(v):
        d = N.new('ShaderNodeVectorMath')
        d.operation = 'DOT_PRODUCT'
        d.inputs[1].default_value = tuple(float(x) for x in v)
        L.new(nrm.outputs[0], d.inputs[0])
        return d.outputs['Value']

    def math_node(op, a, b=None):
        n = N.new('ShaderNodeMath')
        n.operation = op
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                L.new(v, n.inputs[i])
        return n.outputs[0]
    b = math_node('ARCSINE', dot(gp))                         # galactic latitude, radians
    l = math_node('ARCTAN2', dot(gy), dot(gc))                # longitude from the centre
    r = math.radians

    def gauss(x, w):
        return math_node('EXPONENT', math_node('MULTIPLY', math_node('POWER', math_node('DIVIDE', x, w), 2.0), -1.0))
    width = math_node('ADD', r(5.0), math_node('MULTIPLY', r(5.0), math_node('SUBTRACT', 1.0, gauss(l, r(70.0)))))
    band = math_node('MULTIPLY', gauss(math_node('DIVIDE', b, width), 1.0),
                     math_node('ADD', 0.35, math_node('MULTIPLY', 0.65, gauss(l, r(60.0)))))
    bulge = math_node('MULTIPLY', gauss(l, r(14.0)), gauss(b, r(9.0)))
    glow = math_node('ADD', band, math_node('MULTIPLY', bulge, 0.9))
    # the Great Rift, dark lanes along the plane from Cygnus to Sagittarius
    rift = math_node('MULTIPLY', gauss(math_node('SUBTRACT', b, r(1.5)), r(2.2)),
                     gauss(math_node('SUBTRACT', l, r(30.0)), r(45.0)))
    glow = math_node('MULTIPLY', glow, math_node('SUBTRACT', 1.0, math_node('MULTIPLY', rift, 0.65)))
    noise = N.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 7.0
    noise.inputs['Detail'].default_value = 10.0
    if 'Roughness' in noise.inputs:
        noise.inputs['Roughness'].default_value = 0.62
    L.new(nrm.outputs[0], noise.inputs['Vector'])
    clump = math_node('MULTIPLY', math_node('POWER', math_node('MULTIPLY', noise.outputs['Fac'], 1.8), 2.2), 0.8)
    glow = math_node('MULTIPLY', glow, clump)
    # dimmed toward the horizon by the air, and nothing below it
    sep = N.new('ShaderNodeSeparateXYZ')
    L.new(nrm.outputs[0], sep.inputs[0])
    k = EXTINCTION[body]
    up = math_node('MAXIMUM', sep.outputs['Z'], 0.0)
    horizon = math_node('EXPONENT', math_node('DIVIDE', -k * 1.2, math_node('ADD', up, 0.05))) if k > 0 else \
        math_node('GREATER_THAN', up, 0.0)
    glow = math_node('MULTIPLY', glow, horizon)
    glow = math_node('MULTIPLY', glow, 0.045 * strength)
    lp = N.new('ShaderNodeLightPath')
    glow = math_node('MULTIPLY', glow, lp.outputs['Is Camera Ray'])
    col = N.new('ShaderNodeMix')
    col.data_type = 'RGBA'
    col.blend_type = 'ADD'
    col.inputs['Factor'].default_value = 1.0
    tint = N.new('ShaderNodeCombineColor')
    for i, c in enumerate((1.0, 0.93, 0.84)):
        L.new(math_node('MULTIPLY', glow, c), tint.inputs[i])
    L.new(src, col.inputs['A'])
    L.new(tint.outputs[0], col.inputs['B'])
    L.new(col.outputs['Result'], bg.inputs['Color'])


def _unit(ra_deg, dec_deg):
    r, d = math.radians(ra_deg), math.radians(dec_deg)
    return np.array([math.cos(d) * math.cos(r), math.cos(d) * math.sin(r), math.sin(d)])


def add_night(context, made, body, lat, lon, when, sun, plan):
    """Put the stars, the Milky Way and (from the Earth) the Moon into a landscape just built."""
    bpy = _bpy()
    ter = made.get('terrain')
    if ter is None or not ter.users_collection:
        return
    coll = ter.users_collection[0]
    name = ter.name[:-len(' terrain')] if ter.name.endswith(' terrain') else ter.name
    if plan['limit'] > 0.0:
        vecs, mags, temps = local_stars(body, lat, lon, when, plan['limit'])
        made['stars'] = star_object(name + ' stars', coll, vecs, mags, temps, plan['limit'])
        made['stars']['terragen_star_count'] = len(vecs)
        made['stars']['terragen_star_credit'] = CREDIT
    if plan.get('moon') and plan['moon'][1] > -1.0:
        plan = dict(plan, sun_heading=sun[0], sun_alt=sun[1])
        made['moon'] = moon_object(name + ' moon', coll, plan)
    M = to_local(body, lat, lon, when)
    milky_way(context.scene.world, M, plan.get('milky', 0.0), body)
    follow(context.scene)


# ------------------------------------------------------------------ keeping them round the camera
def follow(scene):
    """Keep the stars and the Moon centred on the camera, just inside its far clip, and the stars
    a fixed number of pixels across for the lens and image size as they stand now."""
    cam = scene.camera
    if cam is None or cam.type != 'CAMERA':
        return
    from . import panorama
    pa = panorama.flat_pixel_angle(scene)
    if pa is None:
        r = scene.render
        pa = 2.0 * math.pi / max(r.resolution_x * r.resolution_percentage / 100.0, 1.0)
    far = cam.data.clip_end * 0.9
    loc = cam.matrix_world.to_translation()
    for ob in scene.objects:
        if ob.get('terragen_stars'):
            s = far
            if tuple(ob.location) != tuple(loc) or abs(ob.scale[0] - s) > 1e-6 * s:
                ob.location = loc
                ob.scale = (s, s, s)
            mod = ob.modifiers.get('Stars')
            node = mod.node_group.nodes.get('Pixel') if mod is not None and mod.node_group is not None else None
            # the radius is in the mesh's own units: a pixel at distance 1
            if node is not None and abs(node.outputs[0].default_value - pa) > 1e-4 * pa:
                node.outputs[0].default_value = pa
                ob.update_tag()
        elif ob.get('terragen_moon') is not None:
            d = ob['terragen_moon']
            dist = far * 0.98
            r = dist * math.tan(math.radians(0.259))
            want = (loc[0] + d[0] * dist, loc[1] + d[1] * dist, loc[2] + d[2] * dist)
            if tuple(ob.location) != want:
                ob.location = want
                ob.scale = (r, r, r)


def _handler(scene, *args):
    try:
        follow(scene)
    except (ReferenceError, AttributeError):
        pass


HANDLERS = ('render_pre', 'depsgraph_update_post', 'frame_change_pre')


def register():
    bpy = _bpy()
    from bpy.app.handlers import persistent
    global _handler
    _handler = persistent(_handler)
    for h in HANDLERS:
        lst = getattr(bpy.app.handlers, h)
        if _handler not in lst:
            lst.append(_handler)


def unregister():
    bpy = _bpy()
    for h in HANDLERS:
        lst = getattr(bpy.app.handlers, h)
        while _handler in lst:
            lst.remove(_handler)
