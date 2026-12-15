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

- **Sun:** a flat white surface gets about 0.97 × the sun colour × sin(altitude) in the engine; the
  Blender sun is set to match, dimming and yellowing near the horizon as the engine's does, and
  dimming and reddening in denser air (fitted on flat grey ground under three atmospheres).
- **Sky:** zenith and horizon colours are mixes of the atmosphere's sky and haze colours, with the
  horizon fading upwards per channel and a glow round the sun, fitted to the engine's sky under
  `Standard_average.atm` with the sun at 30°. Other atmospheres use the same mix of their colours.
- **Haze:** two parts, as in the engine's atmosphere: haze and blue sky, each with its density,
  colour and half-height (density halves every half-height above sea level). The light they add
  and take away along each ray is fitted to the engine's renders of black and grey ground at 25 to
  350 grid units under `Standard`, `Clear` and `Dense_average.atm` (within about 10%).
- **Exposure:** the engine's tone curve is close to sRGB applied to 1.4 × the light, so the scene's
  exposure is log2(1.4 × Terragen's exposure) with the Standard view transform.
- **Sky light on surfaces:** the engine lights a face with the atmosphere's three sky colours:
  one toward the sun, one from straight up and one away from it. Most of the blue comes from
  above, so a cliff's shade is darker and greyer than flat ground's. Surfaces here see a sky built
  to give each face that mix, scaled so flat ground gets what it did before.
- **Surfaces:** layer coverage follows the engine's rule (a soft step of the layer's noise against
  coverage less its altitude and slope terms, with the layer's variation setting both), with the
  noise spread measured on the engine's snow over flat ground. Each layer is looked up once per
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
- **Clouds:** the engine's cloud layer is a grid of 513 × 513 bytes made by midpoint displacement
  from the atmosphere's seed. `clouds.py` repeats the engine's steps and its C library's random
  numbers, so the pattern is the engine's to the byte. The importer lays it on a sheet at the
  layer's altitude, centred on the terrain and curving down with the engine's planet (32 times
  the terrain's size), and shades it with the engine's formula (the cloud shader at 0x1001d430):
  thickness from the pattern, bias, contrast and depth; light through it 0.99 to the power of the
  thickness; lit by the sun, brightest looking towards it, and by the sky. Like the engine's it
  casts no shadows. *Clouds* in the import options turns it on or off.

Scored with NVIDIA's FLIP (0 is identical) at 320 × 240 against the engine:

| View | Start | Sun, sky, haze | Cliffs | Engine's slope and coverage | Clouds |
|---|---|---|---|---|---|
| Snowy islands, `Standard_average` | 0.511 | 0.374 | 0.365 | 0.372 | 0.358 |
| Cliff face, `Standard_average` | 0.533 | 0.355 | 0.322 | 0.311 | 0.283 |
| Sand and grass by water, `Clear_average` | 0.320 | 0.289 | 0.287 | 0.288 | 0.288 |
| Desert from above, `Dense_average` | 0.547 | 0.331 | 0.326 | 0.327 | 0.323 |
| Close cliff 1, `GrassAndSnow2` |  | 0.328 | 0.289 | 0.283 | 0.238 |
| Close cliff 2, `GrassAndSnow2` |  | 0.277 | 0.256 | 0.249 | 0.238 |
| Close cliff 3, `GrassAndSnow2` |  | 0.289 | 0.251 | 0.245 | 0.244 |
| Close cliff 4, `GrassAndSand2`, `Clear_average` |  | 0.315 | 0.313 | 0.312 | 0.290 |
| Mean of all eight |  | 0.320 | 0.301 | 0.298 | 0.283 |

In the engine's slope and coverage column the snowy islands view got a little worse: its nearest
slope comes out snowier than the engine's, which puts grass there. Most views show some sky, so
the clouds help all eight.

Five more views look up into the sky (from the snowy islands' camera), scored with and without
the cloud layer:

| View | No clouds | Clouds |
|---|---|---|
| Looking up, `Standard_average` | 0.267 | 0.252 |
| Towards a low sun, `Standard_average` | 0.346 | 0.336 |
| Looking up, `Clear_average` | 0.277 | 0.275 |
| Low sun, `Sunset` | 0.565 | 0.531 |
| `Overcast` | 0.665 | 0.779 |

Under `Overcast` the clouds themselves come out close to the engine's grey (0.56 with haze off),
but this importer's haze is much too strong in that air and washes them out; the sunset's sky
and haze are also far from the engine's. Both are the atmosphere, not the clouds.

Not done or not checked:

- Only run headless with Blender 5.3's Python module (`bpy` from PyPI): the zip installs as an
  extension and imports there. It has not been opened in Blender's interface, and not tried on
  Blender 4.2 itself.
- No shadows from the haze, and no planet curvature for the terrain (the `.ter` file's
  curvature flag is read but ignored); the clouds do curve down with the planet, as the engine's
  do. The clouds' small-scale texture is Blender's noise in place of the engine's own, and how
  much a cloud shades itself is fitted (the engine marches the sun's ray through the layer).
- Rays that skim within a grid unit or so of the ground get much less haze in the engine than this
  gives. The sky is fitted to one atmosphere only, and is too blue near the horizon under denser
  ones. The physical sky option's sun rotation and the camera's bank direction have not been
  checked against the engine.
- The engine pushes grass off steep slopes sooner than its rules say (on tilted test planes half
  of it is gone by a slope of 1.7 where they say 1.9); Blender follows the rules, so cliffs show
  more grass than the engine's. Close to the camera the engine adds fractal detail to the terrain
  as it renders; here the near triangles stay flat, so snow can cover a whole one. Water is greyer than the engine's, with smaller waves.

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
