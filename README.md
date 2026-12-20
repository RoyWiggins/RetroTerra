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

![Sky lanterns over a lake at sunset](examples/renders/lanterns.jpg)

**Lanterns** (`scene_lanterns.py`): paper sky lanterns rising over a lake at sunset (the Sunset
atmosphere), lighting one another and shining back from the water, a few afloat.

![A lighthouse in a misty lake](examples/renders/lighthouse.jpg)

**Lighthouse** (`scene_lighthouse.py`): a lighthouse on an island in a misty lake at dusk (the
LowMist atmosphere), its lamp sweeping two beams through a layer of volume mist.

![Metal shapes over a mountain lake](examples/renders/shapes.jpg)

**Shapes** (`scene_shapes.py`): mirrored spheres, tori and a torus knot floating over a mountain
lake under a clear sky (GrassAndSnow2 and Clear), reflecting the snowy hills and each other.

![A spacecraft over a Martian plain](examples/renders/spacecraft.jpg)

**Spacecraft** (`scene_spacecraft.py`): a craft hovering over a Martian plain at dawn (the
MartianPlain2 surface and Mars6dawn air), its lights on the dust below and a landing beam
through a thin dust cloud.

To render them (1920 × 1080) with Blender's Python module (`pip install bpy`):

```
sh examples/render_all.sh
```

or one at a time: `python examples/scene_shapes.py shapes.png 1920 1080 64`.

### Mount Rainier from public height data

![Mount Rainier from the northwest](examples/renders/rainier.jpg)

**Mount Rainier** (`scene_rainier.py`): USGS heights from the open AWS Terrain Tiles, 26 m apart
over 53.5 km, seen from the northwest at 2,700 m, with forest below about 1,450 m, meadows to
1,900 m and snow above about 1,950 m (GrassAndSnow2's layers with new heights) under the Standard
atmosphere. `rainier_heights.py` fetches and stitches the heights first:

```
python examples/rainier_heights.py
python examples/scene_rainier.py rainier.png 1920 1080 64
```

### A landscape built up layer by layer

[![A frame of the animation: the ground cover coming in](examples/renders/layers.jpg)](examples/renders/layers.mp4)

[`layers.mp4`](examples/renders/layers.mp4) (51 s) builds a landscape (seed 9, GrassAndSnow2, the
Clear atmosphere) one piece at a time, seen from above a corner of the map: the heights level by
level as subdivide and displace makes them, the canyons and glaciers pass, then each ground colour
with its coverage noise one octave at a time (the octaves still to come held at their average),
the bumps octave by octave, then the haze and sky light, the water and the clouds.
`build_animation.py` renders the stills and `make_video.py` joins them with fades and captions:

```
python examples/build_animation.py stills 960 540 32
python examples/make_video.py stills layers.mp4
```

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

### Your own ground cover

The 3D view's sidebar (N, Terragen tab) has a **Ground Cover** panel: a list of surface layers
with the same settings Terragen's surface maps have. Start from a preset (Load Preset, or the
folder button for any `.srf`), or from nothing with +, then pick **Your own** as the Ground cover
in Add > Terragen Landscape, or tick **Your own ground cover** in File > Import > Terragen.

Each layer has:

- **Inside layer:** the layer it sits inside (its number in the list). The first layer covers
  everywhere; each later one paints over the layers before it, only where its parent is.
- **Colour, coverage** (how much of its parent it covers), **variation** (how sharp-edged its
  patches are) and **smallest features** (the size of its smallest patches, in grid points).
- **Height limits:** a minimum and a maximum, each with its fuzz (how far past it the layer fades
  out), in grid points (metres over the grid spacing).
- **Slope limits:** the same, as rise over run (1 is 45 degrees).
- **Noise origin**, which moves the layer's patches, and its **bumps**: amount, how much they follow
  the terrain's roughness, variation, isolation, inverted, and their origin.

Colours, coverage, variation and the height and slope limits change the landscape's material at
once, in the viewport and in renders. The rest (adding, removing or moving a layer, turning a limit
on or off, its parent, sizes, bumps and origins) takes effect with **Rebuild Landscape**, which
makes the selected landscape again with the same settings and the list's ground cover. A copy of
a preset in the list renders exactly as the preset does.

[![A frame of the ground cover sweep](examples/renders/cover_sweep.jpg)](examples/renders/cover_sweep.mp4)

[`cover_sweep.mp4`](examples/renders/cover_sweep.mp4) (24 s) sweeps those settings one at a time on
one landscape (GrassAndSnow2 as the starting point): the snow's lowest height and its fuzz, how
steep snow and grass may lie, the dark grass's coverage and the light grass's variation (the grass
sweeps with the snow on high ground only). `sweep_cover.py` renders it, changing only the panel's
live settings between frames:

```
python examples/sweep_cover.py frames 720 405 24 32
python examples/make_video.py frames cover_sweep.mp4 --plain 10
```

## How close it is

Most of the importer is ported from Terragen's own code and checked against the engine's renders
(a WebAssembly port and a native build of it): the terrain generator, the surface layers' slope,
altitude and coverage rules and their noise, the bumps, the sky and haze, the sun and sky light,
the clouds, the water and the tone curve. Scored with NVIDIA's FLIP (0 is identical) at 320 × 240
against the engine, the mean over 29 test views went from 0.212 at the start to 0.120 now. Most
of what is left is in the near ground (how the surface layers cover it), and a few parts are
measured rather than ported: how big the engine's water facets and cloud polygons are.

The details, part by part, the scores along the way and what is not done yet are in
[NOTES.md](NOTES.md).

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

### The test scenes

`tests/scenes/` holds the scenes the importer is checked against: the 29 views that NOTES.md
scores (`views.txt`: islands, cliffs, sand, desert, steep slopes, skies, clouds, a sunset, water and
every surface map and atmosphere preset), 8 close-ups of grass and snow (`closeups.txt`) and Mount
Rainier (`rainier`: the middle 26.8 km of the example's heights, 513 points 52 m apart, the most
Terragen 0.9 renders, with its own `Rainier.srf`; FLIP 0.104). Each
has its terrain (`.ter`), world file (`.tgw`), surface map and atmosphere, and `engine.png`, the
Terragen engine's own 640 × 480 render of it. `tests/compare.py` renders them in Blender and scores
each against the engine's render with NVIDIA's [FLIP](https://github.com/NVlabs/flip) (lower is
closer; `pip install flip-evaluator`):

```
MASK=1 python tests/compare.py mytag              # the 29 views, 320 x 240 at 16 samples
MASK=1 python tests/compare.py mytag --closeups   # the close-ups
MASK=1 python tests/compare.py mytag t2a rainier  # some of them
```

It prints each view's score and the mean, and writes side-by-side panels (engine, Blender, FLIP's
error map) and `scores.json` to `tests/out/`. `MASK=1` leaves out the black the engine draws past
the terrain's edge, as the scores in NOTES.md do; `W`, `H` and `SPP` change the size and samples.
The engine renders came from the original engine, lifted from `Terragen.dll` and run as a
WebAssembly port; that port and the scripts that made the views are not in this repository.
