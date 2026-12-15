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
| `.atm` atmosphere | the sun's colour and strength, the sky colours, the glow round the sun and the distance haze |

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
- **Surfaces:** layer coverage follows the engine's rule (a soft step of the layer's noise against
  coverage less its altitude and slope terms, with the layer's variation setting both), with the
  noise spread measured on the engine's snow over flat ground. Each layer is looked up once per
  small cube about a pixel across, as the engine shades, with part of its noise changing cube to
  cube, so edges break up into specks. Slopes include the fine detail the engine adds as it
  renders (more on rough ground, none on a smooth plane) and the parent layer's bumps.

Scored with NVIDIA's FLIP (0 is identical) on four test views at 320 × 240 against the engine:

| View | Before | Now |
|---|---|---|
| Snowy islands, `Standard_average` | 0.511 | 0.374 |
| Cliff face, `Standard_average` | 0.533 | 0.355 |
| Sand and grass by water, `Clear_average` | 0.320 | 0.289 |
| Desert from above, `Dense_average` | 0.547 | 0.331 |
| Mean | 0.478 | 0.337 |

Not done or not checked:

- Only run headless with Blender 5.3's Python module (`bpy` from PyPI): the zip installs as an
  extension and imports there. It has not been opened in Blender's interface, and not tried on
  Blender 4.2 itself.
- No clouds, no shadows from the haze, no planet curvature (the `.ter` file's curvature flag is
  read but ignored).
- Rays that skim within a grid unit or so of the ground get much less haze in the engine than this
  gives. The sky is fitted to one atmosphere only, and is too blue near the horizon under denser
  ones. The physical sky option's sun rotation and the camera's bank direction have not been
  checked against the engine.
- The engine pushes grass off steep slopes sooner than its rules say (on tilted test planes half
  of it is gone by a slope of 1.7 where they say 1.9); Blender follows the rules, so cliffs show
  more grass than the engine's. Water is greyer than the engine's, with smaller waves.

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
