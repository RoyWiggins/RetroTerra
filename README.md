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

- **Sun:** a flat white surface gets 0.9 × the sun colour × sin(altitude) in the engine; the Blender
  sun is set to match, dimming and yellowing near the horizon as the engine's does.
- **Sky:** zenith and horizon colours are mixes of the atmosphere's sky and haze colours, with the
  horizon fading upwards per channel and a glow round the sun, fitted to the engine's sky under
  `Standard_average.atm` with the sun at 30°. Other atmospheres use the same mix of their colours.
- **Exposure:** the engine's tone curve is close to sRGB applied to 1.4 × the light, so the scene's
  exposure is log2(1.4 × Terragen's exposure) with the Standard view transform.
- **Surfaces:** layer coverage follows the engine's rules (altitude in grid units, slope as a
  tangent, a fade of exp(-distance / fuzz) at each limit) with the noise spread measured on the
  engine's snow over flat ground. Slopes include the fine detail the engine adds as it renders,
  and the parent layer's bumps, so grass and snow break up on steep or rough ground.

Not done or not checked:

- Only run headless with Blender 5.3's Python module (`bpy` from PyPI): the zip installs as an
  extension and imports there. It has not been opened in Blender's interface, and not tried on
  Blender 4.2 itself.
- No clouds, no shadows from the haze, no planet curvature (the `.ter` file's curvature flag is
  read but ignored).
- The haze distance was set by eye against one render. The physical sky option's sun rotation and
  the camera's bank direction have not been checked against the engine.
- Altitude and slope limits are compared against the mesh, not the engine's detail-added surface,
  so layer edges are smoother than the engine's.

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
