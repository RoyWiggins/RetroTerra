# Terragen scenes in Blender

`io_import_terragen` is a Blender add-on that imports a Terragen Classic (0.9) scene so it can be
rendered with Cycles or Eevee: the terrain, its surface layers, the sun, the sky and haze, the
water and the camera.

![The engine's render and Blender's, side by side](comparison.jpg)

*Left: the Terragen engine (this repo's WebAssembly port). Right: the same files imported into
Blender 5.3 and rendered with Cycles. The surface is an approximation (see below).*

## Install

Blender 4.2 or later. Zip the folder's contents, then in Blender use
Edit > Preferences > Get Extensions > Install from Disk (the arrow menu at the top right):

```
cd terragen_port/blender/io_import_terragen && zip -r ../io_import_terragen.zip . -x '__pycache__/*'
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

## How close it is

The light was fitted to the engine's own renders (run headless through the WebAssembly port):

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
  sky alone. The importer takes that table's colour at the terrain's middle height, relative to
  `Standard_average`'s, on top of the sun fitted there (about 0.97 × the sun colour × sin(altitude)
  on flat white ground, dimming and yellowing near the horizon).
- **Brightness:** the engine's tone curve (0x10028aa0) is not sRGB but a soft roll-off,
  255 × (1 − exp(−1.38 x²))^¼ with x the exposure times the light. The importer builds it as a
  compositor node group, so the Standard view shows the engine's curve; bright skies and snow
  no longer go white. (Before Blender 5, with no compositor groups, it falls back to sRGB on
  1.4 × the light.)
- **Sky light on surfaces:** the engine lights a face with the atmosphere's three sky colours:
  one toward the sun, one from straight up and one away from it. Most of the blue comes from
  above, so a cliff's shade is darker and greyer than flat ground's. Surfaces here see a sky built
  to give each face that mix, scaled as fitted under `Standard_average`, times the atmosphere's
  sky light strength (the engine's sky light does not depend on the air).
- **Surfaces:** layer coverage follows the engine's rule (a soft step of the layer's noise against
  coverage less its altitude and slope terms, with the layer's variation setting both), with the
  noise's mean and spread measured point by point against the engine's own shading code at the
  same spots on the ground. Each layer is looked up once per
  small cube about a pixel across, as the engine shades, with most of its noise changing cube to
  cube, so snow and grass come in specks. As in the engine's code, a layer with slope limits is
  tested twice: first with the parent's bumps down to its smallest features, then, where it only
  partly covers, again with bumps down to the pixel, which breaks the edges of snow and grass into
  specks instead of smooth blobs.
- **Slope:** the engine measures slope as the height difference across one grid unit, on
  triangles split from each cell's (x+1, y) corner to its (x, y+1) corner. The importer splits its
  mesh the same way and reads that slope from a copy of the heights stored as a float image, so
  it bends smoothly across triangle edges instead of jumping.
- **Rock grain:** the engine's bumps are octaves from 4 grid units down to the pixel, each the
  slope of one noise, read at each cube's position on the ground. Cubes above one another on a
  cliff share them, so the grain runs down the face in thin light and dark streaks, strongest
  with the sun across the face. They tilt the shading normal at 0.7 of their slope test strength,
  which scored best. Much of this follows the web preview's shader and the engine's own code
  (shade_point, surface_shade, layer_bumps and layer_coverage), checked against its renders.
- **Water:** ported from the engine's water code (0x10035020). Its waves are octaves of folded
  noise, each 1.7 times finer and weaker, down to about the pixel. How much it reflects goes as
  (1 − cos)² of the angle to the eye, with the wave normals pulled towards the eye as the engine
  does, so far water is a mirror of the haze and sky and near water shows its own dark colour.
  The sun's glint on it is the engine's wide one, about 0.1 radians across. How finely the waves
  are drawn and how much of the water's lit colour shows were set by FLIP.
- **Light paths and noise:** the engine has no bounce light, so the importer turns Cycles'
  diffuse bounces and caustics off and works the sky light on surfaces out exactly in the
  shader, instead of sampling the sky. Bounce light off the mirror water was carrying the sun's
  glint onto snow in shade as bright specks; those are gone, and the renders are much less
  grainy at the same samples.
- **Clouds:** the engine's cloud layer is a grid of 513 × 513 bytes made by midpoint displacement
  from the atmosphere's seed. `clouds.py` repeats the engine's steps and its C library's random
  numbers, so the pattern is the engine's to the byte. The importer lays it on a sheet at the
  layer's altitude, centred on the terrain and curving down with the engine's planet (32 times
  the terrain's size), and shades it with the engine's formula (the cloud shader at 0x1001d430):
  thickness from the pattern, bias, contrast and depth; light through it 0.99 to the power of the
  thickness; lit by the sun, brightest looking towards it, and by the sky. Like the engine's it
  casts no shadows. *Clouds* in the import options turns it on or off.

Scored with NVIDIA's FLIP (0 is identical) at 320 × 240 against the engine:

| View | Start | Sun, sky, haze | Cliffs | Engine's slope and coverage | Clouds | Engine's atmosphere | Water, light paths | Cover noise |
|---|---|---|---|---|---|---|---|---|---|
| Snowy islands, `Standard_average` | 0.511 | 0.374 | 0.365 | 0.372 | 0.358 | 0.263 | 0.238 | 0.222 |
| Cliff face, `Standard_average` | 0.533 | 0.355 | 0.322 | 0.311 | 0.283 | 0.244 | 0.246 | 0.227 |
| Sand and grass by water, `Clear_average` | 0.320 | 0.289 | 0.287 | 0.288 | 0.288 | 0.148 | 0.125 | 0.138 |
| Desert from above, `Dense_average` | 0.547 | 0.331 | 0.326 | 0.327 | 0.323 | 0.268 | 0.266 | 0.183 |
| Close cliff 1, `GrassAndSnow2` |  | 0.328 | 0.289 | 0.283 | 0.238 | 0.199 | 0.204 | 0.191 |
| Close cliff 2, `GrassAndSnow2` |  | 0.277 | 0.256 | 0.249 | 0.238 | 0.186 | 0.186 | 0.179 |
| Close cliff 3, `GrassAndSnow2` |  | 0.289 | 0.251 | 0.245 | 0.244 | 0.203 | 0.202 | 0.194 |
| Close cliff 4, `GrassAndSand2`, `Clear_average` |  | 0.315 | 0.313 | 0.312 | 0.290 | 0.245 | 0.216 | 0.209 |
| Mean of all eight |  | 0.320 | 0.301 | 0.298 | 0.283 | 0.220 | 0.210 | 0.193 |

In the engine's slope and coverage column the snowy islands view got a little worse: its nearest
slope comes out snowier than the engine's, which puts grass there. Most views show some sky, so
the clouds help all eight. The engine's atmosphere column is the ported sky, haze, sun and tone
curve; the overall strength of the fitted lights (0.85) and how blue the sky light is (half the
fitted tint) were then set by FLIP over all thirteen views.

Five more views look up into the sky (from the snowy islands' camera):

| View | No clouds | Clouds | Engine's atmosphere | Water, light paths | Cover noise |
|---|---|---|---|---|
| Looking up, `Standard_average` | 0.267 | 0.252 | 0.128 | 0.118 | 0.118 |
| Towards a low sun, `Standard_average` | 0.346 | 0.336 | 0.193 | 0.174 | 0.176 |
| Looking up, `Clear_average` | 0.277 | 0.275 | 0.119 | 0.105 | 0.102 |
| Low sun, `Sunset` | 0.565 | 0.531 | 0.301 | 0.291 | 0.295 |
| `Overcast` | 0.665 | 0.779 | 0.268 | 0.254 | 0.258 |

What is left under `Overcast` is mostly the clouds, brighter and more contrasting than the engine's
flat grey; under `Sunset`, the clouds' colours and the water. Over all thirteen views the mean
went from 0.213 to 0.202 with the water and light paths, and to 0.192 with the coverage noise
refitted against the engine's own shading (the desert view most: 0.266 to 0.183). The sand and
grass view got a little worse, 0.125 to 0.138.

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
  do. The clouds' small-scale texture is Blender's noise in place of the engine's own, and how
  much a cloud shades itself is fitted (the engine marches the sun's ray through the layer).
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
- Far water is a little brighter and greyer than the engine's, whose reflection is bluer. Blender's
  snow and grass patches near the camera are finer and more speckled than the engine's.

## Tests

```
python3 -m unittest discover -s terragen_port/blender/tests -p 'test_*.py'
```

reads a made-up terrain and world, and every `.srf` and `.atm` in `dist/`. With Blender's Python
(the `bpy` module, or `blender --background --python`):

```
python tests/blender_smoke.py scene.tgw out.png 320 240 16
```

imports a scene, prints what it made and renders it with Cycles.
