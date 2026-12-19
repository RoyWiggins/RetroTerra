# RetroTerra: Terragen scenes in Blender

`io_import_terragen` is a Blender add-on that imports a Terragen Classic (0.9) scene so it can be
rendered with Cycles or Eevee: the terrain, its surface layers, the sun, the sky and haze, the
clouds, the water and the camera. It can also make new landscapes with Terragen's own terrain
generator, surface maps and atmospheres, without Terragen. Its terrain generator, noise, water,
clouds, haze and light are ported from Terragen's own code (lifted from the original engine and
checked against it), so a scene comes out close to how Terragen itself drew it.

![The engine's render and Blender's, side by side](comparison.jpg)

*Left: the Terragen engine (a WebAssembly port of the original). Right: the same files imported
into Blender 5.3 and rendered with Cycles.*

## Example renders

Four scenes made with the add-on's landscapes, each with a few objects of Blender's own added. The
scripts that build and render them are in [`examples/`](examples/).

![A spacecraft over a Martian plain](examples/renders/spacecraft.jpg)

**Spacecraft** (`scene_spacecraft.py`): a craft hovering over a Martian plain at dawn (the
MartianPlain2 surface and Mars6dawn air), its lights on the dust below and a landing beam
through a thin dust cloud.

![A lighthouse in a misty lake](examples/renders/lighthouse.jpg)

**Lighthouse** (`scene_lighthouse.py`): a lighthouse on an island in a misty lake at dusk (the
LowMist atmosphere), its lamp sweeping two beams through a layer of volume mist.

![Metal shapes over a mountain lake](examples/renders/shapes.jpg)

**Shapes** (`scene_shapes.py`): mirrored spheres, tori and a torus knot floating over a mountain
lake under a clear sky (GrassAndSnow2 and Clear), reflecting the snowy hills and each other.

![Sky lanterns over a lake at sunset](examples/renders/lanterns.jpg)

**Lanterns** (`scene_lanterns.py`): paper sky lanterns rising over a lake at sunset (the Sunset
atmosphere), lighting one another and shining back from the water, a few afloat.

To render them (1920 × 1080) with Blender's Python module (`pip install bpy`):

```
sh examples/render_all.sh
```

or one at a time: `python examples/scene_shapes.py shapes.png 1920 1080 64`.

## Install

Blender 4.2 or later. Zip the folder's contents, then in Blender use
Edit > Preferences > Get Extensions > Install from Disk (the arrow menu at the top right):

```
cd io_import_terragen && zip -r ../io_import_terragen.zip . -x '__pycache__/*'
```

## Use

File > Import > Terragen (.ter, .tgw). Pick a terrain (`.ter`) or a world (`.tgw`). With *Find
files* on, the importer looks in the same folder for the other files: one with the same name, or
the only one of its kind (`.ter`, `.srf`, `.tgw`, `.atm`). Each can also be named by hand.

| Terragen file | What you get in Blender |
|---|---|
| `.ter` terrain | a mesh in metres (grid spacing and height scale from the file), with a `tg_roughness` attribute |
| `.srf` surface | a node material: each layer's colour where its altitude and slope limits and coverage noise put it, children inside parents, bumps scaled by the terrain's roughness |
| `.tgw` world | the camera (position, target, bank, zoom), the water plane, the sun's direction, image size and exposure |
| `.atm` atmosphere | the sun's colour and strength, the sky colours, the glow round the sun, the distance haze and the cloud layer |

Options: a coarser mesh (*Step*), smooth shading, layer edge softness, bump strength, water on,
off or automatic, the sky as Terragen's colours, Blender's physical Sky Texture, or none, and
distance haze.

## Make a landscape

Add > Terragen Landscape (in the 3D view) makes a new scene without Terragen: a terrain from
Terragen's own Generate Terrain, ground cover from its surface map presets, the sky and haze
from its atmosphere presets, a sun, water and clouds, built as an imported scene is.

The generators are ported from the engine (`generate.py`): subdivide and displace (Terragen's
default), Perlin, multi-Perlin and their ridged forms, with realism, smoothing, size of features,
glaciation, canyonism and the Perlin origin. Seeds are the engine's: Terragen's random numbers
come from Microsoft's C library, so the port uses the same generator, and the same seed and
settings give exactly the same heights as the engine's, point by point, to the last bit of each
32-bit height (checked against the WebAssembly engine for all five methods, several seeds, sizes
from 129 to 513 points and changed settings; `tests/test_generate.py` keeps six of them). The
sun can come from the atmosphere preset (the sunsets have a low sun) or be set by heading and
altitude. The presets ship with the add-on in `presets/`.

## How close it is

Everything was checked against the engine's own renders (run headless through a WebAssembly
port of it, and a native build). Hex addresses such as 0x1001d430 name functions in Terragen 0.9's
`Terragen.dll`, which is not part of this repository:

- **Sky and haze:** ported from the engine's own code (`atmosphere.py`). The engine has no separate
  sky: a sky pixel is the haze along its ray, marched in 64 grid unit steps from the top of the air
  down to the camera through three layers (haze, blue sky and reddening), each with its density,
  colour and half-height, lit by the sun (brighter looking towards it) and the sky light. The
  importer runs the same march from the camera and bakes the sky into an image for the world; it
  matches the engine's skies to one or two levels out of 255 under `Standard`, `Clear`, `Overcast`
  and `Sunset`. Haze on the ground, water and clouds uses the same three layers, integrated along
  each ray in the shader, with the reddening per channel.
- **Sun:** the engine's sun at each height comes from a table it builds by sending sunlight down
  through the reddening and haze, and below the cloud layer it is dimmed by the atmosphere's
  cloud shadow setting: `Overcast` and `Sunset` let none through, so their ground is lit by the
  sky alone. The land takes the sun as the engine does (light_setup 0x1001b550 and
  apply_light_terms 0x1001b710, logged in the engine): the sun's strength times that table's
  colour at the point's own height, times the lambert term and the land's shadow, in the
  engine's light units (`LIGHT_ENGINE`; before, a sun fitted under `Standard_average`).
- **Brightness:** the engine's tone curve (0x10028aa0) is not sRGB but a soft roll-off,
  255 × (1 − exp(−1.38 x²))^¼ with x the exposure times the light. The importer builds it as a
  compositor node group, so the Standard view shows the engine's curve; bright skies and snow
  no longer go white. (Before Blender 5, with no compositor groups, it falls back to sRGB on
  1.4 × the light.)
- **Sky light on surfaces:** the engine lights a face with the atmosphere's three sky colours:
  one toward the sun, one from straight up and one away from it, BRSC × (DIFC (1 + d) / 2 +
  UPSC (1 + n.z) / 2 + SDSC (1 − d) / 2), d the face's normal dotted with the sun. Most of the
  blue comes from above, so a cliff's shade is darker and greyer than flat ground's. The
  importer works that out in the shader, in the engine's units, as logged from the engine
  (before, a bluer and brighter sky fitted under `Standard_average`, which left the near snow at
  sunset darker and greyer than the engine's).
- **Surfaces:** layer coverage follows the engine's rule (a soft step of the layer's noise against
  coverage less its altitude and slope terms, with the layer's variation setting both), and the
  noise is the engine's own: a 128 × 128 table of its C library's random numbers after `srand(1)`,
  blended smoothly between entries and summed over the engine's own count of octaves,
  floor(log2(4 × terrain width / pixel footprint) + 0.01) + 1 of equal weight, so the last two are
  finer than the pixel (value_fbm, 0x10020290), at each layer's own origin from the `.srf` file
  (`ORIG` under its density settings). Blender reads the table as an image, one lookup per
  octave, so each layer's patches land where the engine puts them. As in the engine's code, a
  layer with slope limits is tested twice: first with the parent's bumps down to its smallest
  features, then, where it only partly covers, again with bumps down to the pixel. The bumps count
  at full strength in those slope tests, as in the engine. The engine shades one point per pixel,
  so those sub-pixel octaves come out as crisp single-pixel specks; Cycles averages each pixel and
  blends it with its neighbours, which softens them. So the importer sets Cycles' pixel filter
  width to 0.01 (`PIXEL_FILTER`), one point per pixel like the engine: the specks then look like
  the engine's, though FLIP scores the 29 views a little worse (0.146 to 0.149), since specks
  that do not land on the same pixels count twice. That holds at the world's own image size.
  A render smaller than that (the 320-wide comparisons against the engine's 640-wide images)
  averages each pixel's square with a box filter instead (`PIXEL_BOX`, a driver on the filter's
  width that follows the render size), since the engine's image shrunk to that size averages its
  pixels too; one point per pixel there made the water look grainy next to the engine's.
- **Slope:** the engine measures slope as the height difference across one grid unit, on
  triangles split from each cell's (x+1, y) corner to its (x, y+1) corner. The importer splits its
  mesh the same way and reads that slope from a copy of the heights stored as a float image, so
  it bends smoothly across triangle edges instead of jumping.
- **Rock grain:** ported from the engine's bumps (layer_bumps, 0x10025D70). They are octaves
  of the slope of the engine's own noise table, from 4 grid units across down to the pixel, each
  twice as fine (level l at 2^(l−4) cycles per grid unit), starting from the base layer's bump
  origin; the coarsest two come in at 0.2 and 0.6 of their strength, as the engine blends them.
  The slope is read exactly from a second table of the noise's differences, two lookups a level.
  Each layer's bump strength also varies over the ground, as the engine's does, with its noise
  sum at the layer's bump origin (the surface's variation setting). The bumps are read at each
  cube's position on the ground, so cubes above one another on a cliff share them and the grain
  runs down the face in thin light and dark streaks, strongest with the sun across the face. They
  tilt the shading normal at 0.7 of their slope test strength, which scored best. A point by point
  check against the engine matched the pattern only in part (the engine's shading reads a much
  weaker slope than a straight port gives), so the strengths stay as fitted to its renders. Much
  of this follows the web preview's shader and the engine's own code (shade_point, surface_shade,
  layer_bumps and layer_coverage).
- **Building speed:** Blender's time to add a node grows with the size of its tree, so the noise
  and bump octaves are built in node groups of their own; an import that took two and a half
  minutes now takes half a minute.
- **Water:** the engine's water code (0x10035020), ported. The waves are the engine's own folded
  noise, octave for octave (`generate.wave_noise`, checked against the engine to 2e-6), using its
  gradient table. Like the engine, the water is shaded one facet at a time: each facet averages
  as many samples as the world's water quality (3 by default), each with one normal from three
  wave heights size / √samples apart, at a random point in the facet (read from the engine's own
  log); in Blender each ray takes one of them at random, so a pixel's rays average them. Facet sizes are the one part that is measured rather than ported:
  the engine splits its water to avoid cracks in a way no simple rule repeats, and two thirds of
  its facets are 2^floor(log2(2 × pixel size)), so the importer uses that. How much it reflects
  goes as (1 − cos)² of the angle to the eye, with the normal pulled towards the eye, and the
  sun's glint (about 0.1 radians across) is added on top of the reflection, past the clouds and
  the land, as the engine does. The engine has calm and rough patches in its code but they are
  switched off, so there are none here either.
- **Light paths and noise:** the engine has no bounce light, so the importer turns Cycles'
  diffuse bounces and caustics off and works the sky light on surfaces out exactly in the
  shader, instead of sampling the sky. Bounce light off the mirror water was carrying the sun's
  glint onto snow in shade as bright specks; those are gone, and the renders are much less
  grainy at the same samples.
- **Clouds:** the engine's cloud layer is a grid of 513 × 513 bytes made by midpoint displacement
  from the atmosphere's seed. `clouds.py` repeats the engine's steps and its C library's random
  numbers, so the pattern is the engine's to the byte. The importer lays it on a sheet at the
  layer's altitude, centred on the terrain and curving down with the engine's planet (32 times
  the terrain's size), and shades it as the engine's cloud shader does (0x1001d430, read from the
  code and checked against the engine's own log under `Sunset`): thickness from the pattern plus
  the engine's turbulence (its own 2D noise and gradient table, down to the size of the engine's
  cloud polygons there), bias, contrast and depth; light through it 0.99 to the power of the
  thickness; the sun's light through the cloud from the engine's march up through the layer
  towards the sun (0x1001d020: up to 128 steps, sampled here at 16 points, with the
  turbulence's mean in place of its own along the way, within a percent of the engine's); lit by
  the sun, in the atmosphere's own sun colour at the layer's height (so reddened at sunset),
  brightest looking towards it, and by the sky, all times the haze colour, as the engine does.
  The air in front of a cloud is the sky's own march up to the layer, looked up by direction
  (the shader's haze takes the sun at one height, and under `Sunset` that left out the sunlit
  air just under the clouds, so their shaded parts came out too dark). Like the engine's it
  casts no shadows. *Clouds* in the import options turns it on or off.

Scored with NVIDIA's FLIP (0 is identical) at 320 × 240 against the engine:

| View | Start | Sun, sky, haze | Cliffs | Engine's slope and coverage | Clouds | Engine's atmosphere | Water, light paths | Cover noise | Engine's noise | Engine's bumps | Mist in steps, more sky light | Water reflections | Engine's cloud shading | Air in shadow | Sun on bumps | Bumps in the slope tests |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Snowy islands, `Standard_average` | 0.511 | 0.374 | 0.365 | 0.372 | 0.358 | 0.263 | 0.238 | 0.222 | 0.194 | 0.185 | 0.187 | 0.182 | 0.177 | 0.177 | 0.179 | 0.147 |
| Cliff face, `Standard_average` | 0.533 | 0.355 | 0.322 | 0.311 | 0.283 | 0.244 | 0.246 | 0.227 | 0.236 | 0.196 | 0.192 | 0.192 | 0.193 | 0.193 | 0.198 | 0.168 |
| Sand and grass by water, `Clear_average` | 0.320 | 0.289 | 0.287 | 0.288 | 0.288 | 0.148 | 0.125 | 0.138 | 0.135 | 0.131 | 0.135 | 0.102 | 0.102 | 0.102 | 0.105 | 0.097 |
| Desert from above, `Dense_average` | 0.547 | 0.331 | 0.326 | 0.327 | 0.323 | 0.268 | 0.266 | 0.183 | 0.147 | 0.139 | 0.167 | 0.164 | 0.164 | 0.164 | 0.170 | 0.143 |
| Close cliff 1, `GrassAndSnow2` |  | 0.328 | 0.289 | 0.283 | 0.238 | 0.199 | 0.204 | 0.191 | 0.181 | 0.179 | 0.232 | 0.224 | 0.213 | 0.147 | 0.140 | 0.133 |
| Close cliff 2, `GrassAndSnow2` |  | 0.277 | 0.256 | 0.249 | 0.238 | 0.186 | 0.186 | 0.179 | 0.181 | 0.150 | 0.146 | 0.140 | 0.139 | 0.139 | 0.136 | 0.126 |
| Close cliff 3, `GrassAndSnow2` |  | 0.289 | 0.251 | 0.245 | 0.244 | 0.203 | 0.202 | 0.194 | 0.196 | 0.170 | 0.150 | 0.150 | 0.150 | 0.150 | 0.140 | 0.133 |
| Close cliff 4, `GrassAndSand2`, `Clear_average` |  | 0.315 | 0.313 | 0.312 | 0.290 | 0.245 | 0.216 | 0.209 | 0.207 | 0.153 | 0.149 | 0.139 | 0.139 | 0.139 | 0.146 | 0.136 |
| Mean of all eight |  | 0.320 | 0.301 | 0.298 | 0.283 | 0.220 | 0.210 | 0.193 | 0.185 | 0.163 | 0.170 | 0.162 | 0.160 | 0.151 | 0.152 | 0.136 |

In the engine's slope and coverage column the snowy islands view got a little worse: its nearest
slope comes out snowier than the engine's, which puts grass there. Most views show some sky, so
the clouds help all eight. The engine's atmosphere column is the ported sky, haze, sun and tone
curve; the overall strength of the fitted lights (0.85) and how blue the sky light is (half the
fitted tint) were then set by FLIP over all thirteen views.

Five more views look up into the sky (from the snowy islands' camera):

| View | No clouds | Clouds | Engine's atmosphere | Water, light paths | Cover noise | Engine's noise | Engine's bumps | Mist in steps, more sky light | Water reflections | Engine's cloud shading | Air in shadow | Sun on bumps | Bumps in the slope tests |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Looking up, `Standard_average` | 0.267 | 0.252 | 0.128 | 0.118 | 0.118 | 0.102 | 0.098 | 0.097 | 0.087 | 0.082 | 0.082 | 0.084 | 0.077 |
| Towards a low sun, `Standard_average` | 0.346 | 0.336 | 0.193 | 0.174 | 0.176 | 0.167 | 0.160 | 0.146 | 0.139 | 0.133 | 0.134 | 0.127 | 0.126 |
| Looking up, `Clear_average` | 0.277 | 0.275 | 0.119 | 0.105 | 0.102 | 0.090 | 0.088 | 0.088 | 0.085 | 0.085 | 0.085 | 0.088 | 0.083 |
| Low sun, `Sunset` | 0.565 | 0.531 | 0.301 | 0.291 | 0.295 | 0.290 | 0.288 | 0.264 | 0.255 | 0.243 | 0.243 | 0.243 | 0.238 |
| `Overcast` | 0.665 | 0.779 | 0.268 | 0.254 | 0.258 | 0.251 | 0.250 | 0.218 | 0.221 | 0.171 | 0.171 | 0.171 | 0.164 |

What is left under `Overcast` is mostly the clouds, brighter and more contrasting than the engine's
flat grey; under `Sunset`, the clouds' colours and the water. Over all thirteen views the mean
went from 0.213 to 0.202 with the water and light paths, and to 0.192 with the coverage noise
refitted against the engine's own shading (the desert view most: 0.266 to 0.183). The sand and
grass view got a little worse, 0.125 to 0.138.

Sixteen more views on two other terrains the engine made (`sample_s21` and `sample_s99`), with five
surfaces and twelve atmospheres, scored the same way:

| View | Before the engine's noise | Engine's noise | Engine's bumps | Mist in steps, more sky light | Water reflections | Engine's cloud shading | Air in shadow | Sun on bumps | Bumps in the slope tests |
|---|---|---|---|---|---|---|---|---|---|
| Terrain 2, `GrassAndSnow2`, `Standard_average` | 0.337 | 0.325 | 0.302 | 0.277 | 0.276 | 0.276 | 0.276 | 0.272 | 0.231 |
| Terrain 2, `RedDesert2`, `Dense_average` | 0.134 | 0.112 | 0.109 | 0.106 | 0.105 | 0.103 | 0.103 | 0.108 | 0.100 |
| Terrain 2, `GrassAndSand2`, `Blue_average` | 0.148 | 0.150 | 0.138 | 0.127 | 0.122 | 0.119 | 0.108 | 0.105 | 0.101 |
| Terrain 2, `MartianPlain2`, `Mars6_average` | 0.143 | 0.115 | 0.110 | 0.105 | 0.103 | 0.103 | 0.107 | 0.108 | 0.104 |
| Terrain 2, `DesertAndGrass`, `Clear_distant` | 0.214 | 0.217 | 0.189 | 0.187 | 0.192 | 0.192 | 0.192 | 0.204 | 0.174 |
| Terrain 2, `GrassAndSnow2`, `Sunset2` | 0.220 | 0.221 | 0.221 | 0.215 | 0.172 | 0.171 | 0.171 | 0.171 | 0.169 |
| Terrain 2, `GrassAndSand2`, `Standard_close` | 0.207 | 0.203 | 0.142 | 0.126 | 0.124 | 0.122 | 0.123 | 0.121 | 0.116 |
| Terrain 2, `GrassAndSnow2`, `LowMist` | 0.339 | 0.329 | 0.320 | 0.279 | 0.258 | 0.263 | 0.264 | 0.261 | 0.241 |
| Terrain 3, `RedDesert2`, `Standard_distant` | 0.200 | 0.169 | 0.139 | 0.135 | 0.128 | 0.129 | 0.129 | 0.131 | 0.121 |
| Terrain 3, `GrassAndSnow2`, `Clear_average` | 0.188 | 0.209 | 0.202 | 0.155 | 0.155 | 0.155 | 0.162 | 0.152 | 0.129 |
| Terrain 3, `DesertAndGrass`, `Dense_close` | 0.218 | 0.215 | 0.214 | 0.212 | 0.200 | 0.137 | 0.137 | 0.136 | 0.136 |
| Terrain 3, `MartianPlain2`, `Mars6_close` | 0.250 | 0.240 | 0.234 | 0.173 | 0.174 | 0.162 | 0.166 | 0.168 | 0.169 |
| Terrain 3, `GrassAndSand2`, `Clear_close` | 0.282 | 0.263 | 0.232 | 0.233 | 0.221 | 0.217 | 0.218 | 0.225 | 0.202 |
| Terrain 3, `DesertAndGrass`, `Blue_close` | 0.306 | 0.255 | 0.185 | 0.178 | 0.178 | 0.176 | 0.176 | 0.175 | 0.160 |
| Terrain 3, `GrassAndSnow2`, `Overcast` | 0.280 | 0.271 | 0.271 | 0.204 | 0.206 | 0.188 | 0.188 | 0.188 | 0.180 |
| Terrain 3, `GrassAndSnow2`, `Blue_distant` | 0.186 | 0.180 | 0.178 | 0.186 | 0.170 | 0.172 | 0.173 | 0.172 | 0.166 |
| Mean of all 29 views | 0.212 | 0.202 | 0.185 | 0.175 | 0.168 | 0.161 | 0.159 | 0.159 |

The engine's noise and the smaller bump share in the slope tests took the mean of all 29 views from
0.212 to 0.202, 22 of them better. The desert and grass on terrain 3 under `Blue_close` gained
most (0.306 to 0.255), then the desert from above (0.189 to 0.147) and the snowy islands. The
worst loss is terrain 3 with snow under `Clear_average` (0.188 to 0.209); the other six that got
worse moved by 0.003 or less. (The "before" scores here mask the black the engine draws past the
terrain's edge, so they differ a little from the column above.)

The engine's bumps then took the mean of all 29 views from 0.202 to 0.185, 28 of them better and
one level. Close views of rock gained most: terrain 3 with desert and grass under `Blue_close`
(0.255 to 0.185), terrain 2 with sand under `Standard_close` (0.203 to 0.142), close cliff 4
(0.207 to 0.153) and the cliff face (0.236 to 0.196). Views that are mostly sky moved by less than 0.01.

Two changes to the light then took the mean of all 29 views from 0.185 to 0.175, 19 of them
better and 4 worse. The haze is now summed as the engine marches it, in 64-unit steps from the
camera, each counted at its middle's height. A thin low mist (`LowMist`, half height 85 m) then
barely touches a short steep ray, so water near the camera stays dark and the mist builds up
with distance, as in the engine (terrain 2 under `LowMist`, 0.320 to 0.279). With the sun turned
off, the engine's sky light on the ground came out 1.3 to 1.9 times Blender's in most views, so
the ground now gets 1.5 times the sky light it had; the water's reflections and the visible sky
keep theirs. Terrain 3 under `Clear_average` gained most (0.202 to 0.155), then `Overcast` (0.271
to 0.204) and `Mars6_close` (0.234 to 0.173). Close cliff 1, a cliff in the shade of its own
mountain, got worse (0.179 to 0.232), and so did the desert from above (0.139 to 0.167): there
the engine's shade is darker than Blender's, so one scale for the sky light does not fit every
view yet.

Two fixes to the water's reflections then took the mean of all 29 views from 0.175 to 0.168, 21 of
them better and 4 a little worse (0.005 at most). Land seen in the water is now hazed over the
way from the water to the land, as the engine does, not over the way from the camera, which had
counted the camera's haze twice and greyed it. And the reflected ray is bent up as the engine
bends it: the engine reflects about the wave's normal pulled towards the eye, so far water shows
what lies higher up than a plain mirror would, and its waves smear the reflection up and down
less. Terrain 2 under `Sunset2` gained most (0.215 to 0.172), then the sand and grass by water
(0.135 to 0.102) and terrain 2 under `LowMist` (0.279 to 0.258).

The clouds are now shaded as the engine shades them: the sun's light through each cloud is
marched up through the layer towards the sun, counting only where the cloud is thick enough at
that height, where before the whole column's thickness dimmed it. That took the mean of all 29
views to 0.161: `Overcast` 0.221 to 0.171, terrain 3 under `Dense_close` 0.200 to 0.137 and
`Sunset` 0.255 to 0.243. Then the haze in front of the land leaves out the sun's light where the
air is in the terrain's shadow, as the engine does when the atmosphere's "terrain shadows the
air" switch is on (it is on in every view here). The importer builds the engine's map of how high
the shadow reaches over each grid point and looks it up at eight points along each ray. Close
cliff 1, which looks towards the sun past a cliff, went from 0.213 to 0.147, as Blender's bright
mist in front of the shaded cliff is gone, and the mean to 0.159; terrain 3 under
`GrassAndSnow2` and `Clear_average` is a little worse (0.155 to 0.162).

The sun on the land can be worked out in the shader, as the engine's light_terms does, with the
lamp no longer lighting the terrain (`ANALYTIC_SUN`, on). Over the 29 views it changes
little (0.1492 to 0.1494: 12 better, 13 worse); the snowy slope of terrain 2 under
`Standard_average` gets a little closer (0.238 to 0.232), and close-up 2, a cliff with the sun
behind its ridge, comes out lighter and more speckled than the engine's (0.144 to 0.196). Cycles gives no sun where the sun is behind the triangle
itself, however far the bumps tilt the shading normal towards it, so grass on slopes turned from
the sun came out far darker than the engine's (terrain 2 under `Standard_average`). The land's
shadow is the engine's walk (shadow_toward_sun): from 0.125 grid units over the point towards
the sun's lower edge, with the shadow height worked out over each grid point beforehand. The
bump strengths were checked point by point against the engine and match, once the engine's
roughness map is built (it is made when a render starts). The mean of all 29 views stayed at
0.159, 11 better and 13 worse: the near grass of terrain 2 under `Standard_average` is brighter,
as the engine's (0.276 to 0.272), but cliffs facing away from the sun now catch more sun on their
bumps than the engine's do (terrain 2 with desert and grass under `Clear_distant`, 0.192 to 0.204).
Eight close views of `GrassAndSnow2` on terrains 2 and 3 (made for this, with the sun in front,
behind and to the side, the camera 10 grid units from the ground) went from 0.182 to 0.186; on the one that looks up a slope
towards the sun the bumps now sparkle where the engine's slope stays smooth (0.147 to 0.175).

The layers' slope tests (is it too steep for grass, for snow) now take in the parent layer's
bumps at their full strength, as the engine does. The earlier quarter strength had been fitted
point by point against the engine's shading run without its roughness map, which left its bumps
weak. On terrain 2 under `Standard_average` the nearest snowy slope, seen from straight above in
false colour, had 57% snow in Blender and 45% in the engine and no bare rock; now each layer's
share is the engine's to the point (dark grass 30%, grass 19%, snow 45%, rock 6%), with the
rock in the same places, and grass shows through the snow there as in the engine's render
(0.276 to 0.231). The mean of all 29 views went from 0.159 to 0.147, 28 of them better and one
a little worse; the eight close views from 0.182 to 0.162, though one of them got worse (
0.205 to 0.222).

Where the rest of the difference lies, by part of the picture: the near ground is the largest
share in every view that shows it (0.11 to 0.23 of the score), then the water (0.03 to 0.08),
then the clouds under `Overcast` and `Sunset` (about 0.12 each); the far ground and the sky add
little. Some 0.05 to 0.13 is the floor between two renders of the same scene at 16 samples.

Not done or not checked:

- Only run headless with Blender 5.3's Python module (`bpy` from PyPI): the zip installs as an
  extension and imports there. It has not been opened in Blender's interface, and not tried on
  Blender 4.2 itself.
- No planet curvature for the terrain (the `.ter` file's
  curvature flag is read but ignored); the clouds do curve down with the planet, as the engine's
  do. The clouds are drawn per pixel where the engine flat-shades small polygons; how big those
  polygons are (which sets how fine the turbulence goes) is measured, not ported.
- The engine's air is shadowed by the terrain (its atmospheric shadows); here the air is lit
  throughout. The haze on surfaces takes the sun's colour at one height for the whole scene, and
  the sky is baked from the camera's position, so it does not change if the camera moves. The
  sun and sky light on the terrain are still the ones fitted under `Standard_average`, rescaled by
  the engine's table, not the engine's own light terms. The physical sky option's sun rotation
  and the camera's bank direction have not been checked against the engine.
- The engine pushes grass off steep slopes sooner than its rules say (on tilted test planes half
  of it is gone by a slope of 1.7 where they say 1.9); Blender follows the rules, so cliffs show
  more grass than the engine's. (Close to the camera the engine adds no height detail: it shades
  the same flat triangles, subdivided only to draw them.)
- Far water is a little brighter and greyer than the engine's, whose reflection is bluer.
- The engine's bumps only partly match point by point (see Rock grain).

## Tests

```
python3 -m unittest discover -s tests -p 'test_*.py'
```

reads a made-up terrain and world, and every `.srf` and `.atm` preset in `io_import_terragen/presets/`. With Blender's Python
(the `bpy` module, or `blender --background --python`):

```
python tests/blender_smoke.py scene.tgw out.png 320 240 16
```

imports a scene, prints what it made and renders it with Cycles.
