# RetroTerra: Terragen scenes in Blender

`io_import_terragen` is a Blender add-on that imports a Terragen Classic (0.9) scene so it can be
rendered with Cycles or Eevee. It can also make new landscapes with Terragen's own terrain
generator, surface maps and atmospheres, without Terragen. It's mostly ported from Terragen's own code (lifted from the original engine and
checked against it), so a scene comes out close to how Terragen itself drew it.

![The engine's render and Blender's, side by side](comparison.jpg)

*Left: the Terragen engine. Right: the same files imported
into Blender 5.3 and rendered with Cycles.*

## Example renders

Four scenes made with the add-on's landscapes, each with a few objects of Blender's own added. The
scripts that build and render them are in [`examples/`](examples/).

![Sky lanterns over a lake at sunset](examples/renders/lanterns.jpg)

**Lanterns** (`scene_lanterns.py`): paper sky lanterns rising over a lake at sunset (the Sunset
atmosphere), lighting one another and shining back from the water, a few afloat.

![A lighthouse in a misty lake](examples/renders/lighthouse.jpg)

**Lighthouse** (`scene_lighthouse.py`): a lighthouse on an island in a misty lake at dusk, its lamp sweeping two beams through a layer of volume mist.

![Metal shapes over a mountain lake](examples/renders/shapes.jpg)

**Shapes** (`scene_shapes.py`): mirrored spheres, tori and a torus knot floating over a mountain
lake under a clear sky, reflecting the snowy hills and each other.

![A spacecraft over a Martian plain](examples/renders/spacecraft.jpg)

**Spacecraft** (`scene_spacecraft.py`): a craft hovering over a Martian plain at dawn, its lights on the dust below and a landing beam
through a thin dust cloud.

To render them (1920 × 1080) with Blender's Python module (`pip install bpy`):

```
sh examples/render_all.sh
```

or one at a time: `python examples/scene_shapes.py shapes.png 1920 1080 64`.

### Mount Rainier from public height data

![Mount Rainier from the northwest](examples/renders/rainier.jpg)

**Mount Rainier** (`scene_rainier.py`): USGS heights from the open AWS Terrain Tiles, 26 m apart
over 53.5 km, seen from the northwest at 2,700 m. `rainier_heights.py` fetches and stitches the heights first:

```
python examples/rainier_heights.py
python examples/scene_rainier.py rainier.png 1920 1080 64
```

[![Three lights over Rainier at night](examples/renders/rainier_lights.jpg)](examples/renders/rainier_lights.mp4)

[`rainier_lights.mp4`](examples/renders/rainier_lights.mp4): three bright lights in a level
triangle, spinning as they orbit the summit 300 m up, 6 degrees after sunset under the Sunset
atmosphere with its sky light turned down, lighting the snow and throwing the ridges' shadows
round with them (`scene_rainier_lights.py`; 96 frames that loop, 854 x 480).

### A landscape built up layer by layer

[![A frame of the animation: the ground cover coming in](examples/renders/layers.jpg)](examples/renders/layers.mp4)

[`layers.mp4`](examples/renders/layers.mp4) (51 s) builds a landscape (seed 9, GrassAndSnow2, the
Clear atmosphere) one piece at a time, seen from above a corner of the map: the heights level by
level as subdivide and displace makes them, the canyons and glaciers pass, then each ground colour
with its coverage noise one octave at a time,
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
| `.tgw` world | the camera (position, target, bank, zoom), the water plane and any WaterWorks effects on it, the sun's direction, image size and exposure |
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
settings give exactly the same heights as the engine's, The
sun can come from the atmosphere preset (the sunsets have a low sun) or be set by heading and
altitude. The presets ship with the add-on in `presets/`.

### Real places, and the sun by date and time

![Mount Rainier at 8:00 and 18:00 on 1 August, from Terragen Real Place with the sun set by date](examples/renders/real_place_rainier.jpg)

**Add > Terragen Real Place** builds a landscape from real elevations (on the Earth, the Moon or Mars, below): give the latitude and
longitude of the middle, how many kilometres across, and how many points (2049 and 4097 are made
as large terrains). The heights come from the [Terrain Tiles on
AWS](https://registry.opendata.aws/terrain-tiles/), free and with no key, read at the tile zoom
whose own spacing matches the points' (or one finer). The land curves away with the Earth from the
middle (with light's usual bend), the sea sits at 0 m with its floor at least 30 m down, and the
ground cover, atmosphere, clouds and foliage choices are those of Terragen Landscape. Blender
must be allowed online (Preferences > System > Network > Allow Online Access); tiles are kept on
disk, so a place is fetched once. A landscape takes at most 1600 tiles.

The tiles merge many sources, the finest first, so the detail depends on the place: about 10 m in
the United States (3DEP, finer where it has lidar), 2 m where the United Kingdom has lidar, 5 m
in much of Australia, 8 m in New Zealand, 10 m in Norway, about 20 m in Canada (CDEM), 25 m in
Europe (EU-DEM), ArcticDEM in the far north, and 30 m elsewhere on land (SRTM), with coarser data
(GMTED2010, ETOPO1) at sea and at low zooms. These spacings are the sources' own, roughly; the
tiles don't say which source a given place uses. Each source asks for its credit: the landscape keeps the lines for
the sources its area may touch in its terrain's `terragen_height_credit` property, and the
operator reports them. In the US that is "3DEP data courtesy of the U.S. Geological Survey", and
everywhere "SRTM and GMTED2010 data courtesy of the U.S. Geological Survey; Global ETOPO1 terrain
data U.S. National Oceanic and Atmospheric Administration". The full list is in
[tilezen/joerd's attribution](https://github.com/tilezen/joerd/blob/master/docs/attribution.md).

The sun can be set by **Date and time**: a year, month, day, hour and minute, and a time zone,
either an IANA name such as `America/Los_Angeles` or `Europe/Zurich` (which knows its own daylight
saving) or an offset from UTC with a daylight saving tick. Its place is NOAA's solar calculator's,
refraction included, and agrees with NREL's SPA (pvlib) to within 0.01° (tests/test_realplace.py);
its compass bearing is the scene's heading, north up the terrain's +Y. The sidebar's **Sun from
Date** panel (N, Terragen tab) does the same for a landscape already made: set the place (or take
it from the selected Real Place) and the time, read off the sun's bearing and height, and **Set Sun
on Landscape** builds the selected Real Place or Terragen Landscape again with that sun.

#### The Moon and Mars

![Mount Sharp in Gale crater on Mars, and Copernicus crater on the Moon, from Terragen Real Place](examples/renders/real_place_mars_moon.jpg)

Terragen Real Place's **Body** can be the Moon or Mars. Latitudes are planetocentric and
longitudes east (Mars's 0 to 360 works too). Their heights come from single global maps that are
read over the web a piece at a time, only the part under the area:

- **Mars:** [MESA](https://registry.opendata.aws/mesa-mars-dem/) (Mitchell et al. 2026, MIT), an
  18 m grid of the whole planet made from Mars Reconnaissance Orbiter CTX images and MOLA laser
  altimetry, with a typical error of about 8 m (a few polar spots have no data and are filled from
  their edges; 2% of the planet is filled in by the makers and smoother). It is on AWS, free, under
  CC BY 4.0, which asks for credit: "MESA heights: Mitchell, Stucky de Quay, Goudge, Li, Quayum,
  Freeman and Perron (2026), MIT, CC BY 4.0". Its overviews mean a wide area reads quickly.
- **Moon:** from the [USGS Astrogeology Science Center](https://astrogeology.usgs.gov/search/map/moon_lro_lola_selene_kaguya_tc_dem_merge_60n60s_59m),
  in the public domain: SLDEM2015, the merge of NASA's LOLA laser altimetry and JAXA's Kaguya
  stereo images, 59 m between 60° south and 60° north (credit "NASA's LOLA team and JAXA's
  SELENE/Kaguya team", Barker et al. 2016), and nearer the poles LOLA alone at 118 m. These maps
  have no overviews, so only the rows under the points are read: about half a minute for 513 points.

An area may take in a pole. The middle of the area's heights is put at 0 m (the terrain's
`terragen_height_offset` says by how much), since there is no sea to measure from and the air
thins upward from 0. With Ground cover and Atmosphere left at their defaults, Mars gets Terragen's
Mars surface and a thinned version of its Mars air, and the Moon grey soil and a black sky with no
air at all. There is no water, cloud or foliage. The sun is sized for the distance (a third smaller
from Mars). Its date and time are on the Earth, in UTC, and the panel also gives the local solar
time there (a 24th of the local day; a Mars day is 24 h 40 min, a lunar one 29.5 Earth days). The
sidebar's Sun from Date panel has the same Body choice. The
sun's place uses the IAU's models of the two bodies' spin and JPL's approximate orbits, and agrees
with [JPL Horizons](https://ssd.jpl.nasa.gov/horizons/) to within 0.01° at the eight places and
dates in tests/test_realplace.py, one of them by the Moon's south pole. As checks on the heights,
Olympus Mons' summit reads 21,290 m (MOLA: 21,287 m), and Tycho, Copernicus and Shackleton
craters 4.9, 4.0 and 4.1 km deep from rim to floor (published: about 4.7, 3.8 and 4.2 km).

#### Night skies

![Mount Rainier on a moonless night, with NASA's Milky Way](examples/renders/night_sky_milky_way.jpg)

![Mount Rainier on a moonless night with the Milky Way, and by a rising gibbous moon](examples/renders/night_sky_rainier.jpg)

With the sun set by date and time, Terragen Real Place's **Night sky** (on by default) puts in
the stars where they stand for the place, date and time, on the Earth, the Moon or Mars, with the
Milky Way, and from the Earth the Moon with its phase. The sky darkens after sunset (tenfold for
every ten degrees the sun is below the horizon, to the night's floor at about 20 degrees), the
stars come out as it does, and a Moon that outshines the twilight takes the sun's place as the
light: the sky, haze and ground are lit by it, a twelfth as bright as a full sun at the same
height would, less for a thinner moon. As in a long exposure, the night is shown lighter than
the eye sees it, so moonlit ground reads and the stars show. **Set Sun on Landscape** in the
Sun from Date panel rebuilds a landscape with the night for a new time.

- **Stars:** the [HYG database](https://github.com/astronexus/HYG-Database) v4.1 (David Nash;
  Hipparcos, the Yale Bright Star Catalog and Gliese), CC BY-SA 4.0, which asks for credit. The
  add-on keeps its stars to magnitude 7.5 (25,791 of them) in `stars_hyg41.csv.gz`, a subset under
  the same licence. Each is placed from its J2000 position and proper motion, precessed to the
  date and turned by the sidereal time, with refraction near the horizon; on the Moon and Mars
  turned by the same models of their spin as their sun. Against astropy, seven bright stars from
  two places come within 0.008° (what's left is nutation and aberration, which are left out).
- **How they look:** each star is a soft point of light a fixed one and a half pixels across (up to
  about four for the brightest, which also get a soft glow some twenty pixels across for Venus, as
  a lens shows them), whatever the lens and the image size, coloured by its B-V index and
  as bright as its magnitude, dimmed through more air near the horizon (none on the Moon, more on
  dusty Mars). They fade in through twilight: the faintest shown is magnitude 7.3 on a dark
  night (a long exposure's, more than the eye's 6.5), about 4 at the end of civil twilight, and
  fewer under a bright Moon. The stars and the
  Moon are kept centred on the camera by a handler, so moving the camera or changing the lens
  needs no rebuild.
- **The Milky Way** is NASA's: the Milky Way layer of the
  [Deep Star Maps 2020](https://svs.gsfc.nasa.gov/4851) from NASA Goddard's Scientific
  Visualization Studio, an all-sky map made from about 1.7 billion stars of Hipparcos-2, Tycho-2
  and Gaia DR2 with the bright Hipparcos and Tycho stars left out, so none shows twice. NASA asks
  for credit to "NASA/Goddard Space Flight Center Scientific Visualization Studio", with Gaia DR2
  to ESA/Gaia/DPAC. The add-on downloads its 4k map (35 MB) once, when a night first needs it,
  and keeps it with the height tiles; offline, or where Blender isn't allowed online, it draws a
  rough Milky Way instead. The map is in J2000 right ascension and declination and is turned
  with the stars, dimmed toward the horizon as they are; it shows only on dark nights.
- **Planets:** Mercury, Venus, Mars, Jupiter and Saturn (and from Mars the Earth), as points among
  the stars, placed by JPL's approximate orbits with the light's travel time and as bright as
  their phase and distance make them (Mallama and Hilton 2018). Against JPL Horizons from Mount
  Rainier, Venus comes within 0.01° and 0.01 magnitudes, Mars and Jupiter within 0.03° and 0.03,
  and Saturn within 0.1°, about 0.2 magnitudes dim as its rings are left out.

![Venus over Mount Rainier in the evening twilight](examples/renders/night_sky_venus.jpg)

- **Star exposure** (the Sun from Date panel) brightens or dims, in stops, only the stars, planets
  and Milky Way of every night sky in the file, at once and without a rebuild. Color
  Management's Exposure still brightens the whole picture, land and sky included.

![Star exposure at -1.5, 0 and +1.5 stops](examples/renders/night_sky_star_exposure.jpg)
- **The Moon** (from the Earth) is a disc of its true size, lit on the sun's side, placed by the
  Astronomical Almanac's low-precision formula with the parallax: within about 0.2° of astropy,
  under half its width.

With **Clouds** on, the cloud layer stands in metres, not in grid points as in Terragen (where a
landscape's coarser points lift it): the atmosphere's own height at Terragen's usual 30 m grid
above the area's middle ground, and at least 300 m over its highest point, unless you set
**Cloud height** (above sea level). Imported Terragen scenes keep the engine's own. At night,
thick cloud hides the stars, planets, Milky Way and Moon behind it; moonlit clouds brighten
toward the Moon. After sunset the clouds catch the sun's light until the Earth's shadow climbs
past them, reddened on its long way through the air (a low layer for a degree or two, high
cloud at 10 km for about three), brighter than its own share, as a photograph exposed for the
afterglow shows it. Stars and the Milky Way dim toward the horizon by the atmosphere's own haze,
from about 0.15 to 0.25 magnitudes an air mass in clear air to half a magnitude and more in
dense haze.

![Before and after: cloud height, clouds after sunset, and stars dimmed by haze](examples/renders/cloud_fixes_before_after.jpg)

**Twilight sky** (on for real places; off by default, and in the options, for imported scenes and
Terragen Landscape) lights the air by where the sun's own rays reach it. Terragen's sky lights
every point of the air as if the sun's ray to it crossed the low air at the camera, so once the
sun has set no air is lit and the sky goes one plain colour all round. With Twilight sky, the air
above the Earth's shadow stays lit by reddened sunlight, so the sky keeps a warm band toward
where the sun set until it is some 6 to 9 degrees down, and the horizon opposite darkens under
the Earth's shadow. The sky's own light fades as the shadow rises over the air around, and the
sky is drawn a little brighter than that, as a photograph exposed for the twilight would be;
the clouds go with it. The engine's air is about three times lower than the Earth's, so the
shadow is worked out on a planet smaller by as much, and the light's reddening past the horizon
strengthened to match. Everything in the atmosphere file still applies: its sky, haze and
sunset colours, haze densities and heights, glow, sky light and cloud shading. It changes
nothing with the sun above 20 degrees, and little down to a few degrees. It takes a few seconds
longer to prepare the sky.

![Twilight sky beside Blender's physical sky, from 5 degrees up to 12 down](examples/renders/twilight_sky_check.jpg)

Left out for now: Uranus and Neptune, the Earth as a disc in the lunar sky and Mars's moons,
Saturn's rings in its brightness, the Moon's real face (its seas are noise), the stars between
magnitudes 7.5 and 11.5 (in neither the catalogue nor NASA's map), airglow and light pollution,
and twinkling. Night sky needs the sun
set by date and time, as a time is needed to place the stars.

### Large terrains and water to the horizon

![A 4097-point landscape, 123 km across](examples/renders/large_4097.jpg)

**Large terrain** (in Add > Terragen Landscape and the importer) builds the land as a coarse flat
mesh, 128 quads across, that Cycles subdivides to about a pixel as it renders and the material
lifts to the engine's own triangle heights, read from the height image. Memory then follows the
picture rather than the terrain: a 4097-point landscape (123 km across at 30 m, above, seed 9 with
the size of features at -6) builds in about 2.5 minutes and renders at 960 × 540 in 10 GB, where a
mesh at every point needs 9.4 GB already at 2049 points. On the test scenes it scores within
0.0006 of the full mesh (islands 0.1422, t2a 0.2159, Rainier 0.1048). It renders in Cycles only.
Add > Terragen Landscape now offers 2049 and 4097 points; at those sizes, lower the size of
features (to -5 or -6) for mountains of the usual size rather than a few huge ones.

![An island seen from offshore, the water reaching the horizon](examples/renders/horizon_water.jpg)

**Water to the horizon** replaces the water sheet over the terrain with a disc 400 km across round
it, curving down with the planet, so the haze takes it into the sky at the horizon instead of the
sea stopping at the terrain's edge (the engine's own water ends there).

![A 257-point landscape repeated to 7 by 7 tiles, land out to the water's horizon](examples/renders/tiled.jpg)

**Repeat terrain** (same places) repeats the terrain that many times further out on every side, so
land reaches the horizon. The generator's subdivide and displace terrains wrap at their edges, so
the copies join without a seam; the heights, slopes, roughness and both shadow maps (the land's
and the air's, worked out on the terrain padded with itself so shadows cross the joins) wrap
round, while the ground cover's noise does not, so each copy is coloured differently. It builds
the land as a Large terrain. Above: seed 9 at 257 points, 3 copies out (7 × 7 tiles, 54 km),
with water to the horizon past them.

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

### Moving water

The sidebar's **Moving Water** panel (N, Terragen tab) sets the waves moving: tick **Animate water**,
and the frames of an animation show them running before the wind. Terragen 0.9's water is still
(its waves are a fixed sum of noise, with no time in them), so this is new rather than ported:
each of the waves' octaves drifts at the speed of real deep-water waves of its length (long swells
faster than short ripples) times **Speed** (1 by default), each in its own direction within 45
degrees of the **Wind heading** (the way the waves run, in degrees from east: 225 by default,
toward the south-west). As the octaves move
apart the surface changes shape as it goes instead of sliding as one pattern. Unticked, the water
renders exactly as before. The animation does not loop.

### Panoramas

The sidebar's **View** panel (N, Terragen tab) turns the scene's camera into a panorama:
**Projection** Cylindrical (straight verticals, the horizon across the middle) or Spherical
(equirectangular: 360 by 180 degrees takes in every direction, for a VR or environment image),
with the angles it takes in **Across** and **Up and down**. The camera keeps its place and heading
but is levelled so the horizon runs straight, and the image's height follows the angles so the
pixels stay square; the ground cover, water and clouds set their detail by the panorama's pixel.
Back to **Normal**, the camera's own angle, tilt and image height return. These are Blender's own
panoramic cameras, so they render in Cycles only. Terragen 0.9 itself renders only the flat view.

In the normal view, the ground cover, bumps, water and clouds take their detail from the camera's
lens and the image's size as they stand when it renders, as Terragen does for its own image: a
bigger image, a crop or a longer lens gets finer detail rather than square patches. **Ground
detail** in the same panel can set it back to **Terragen**, the detail of Terragen's render at the
world's own image width. The test scores use that, since they render twice Terragen's size and
shrink the result to compare.

### Foliage

![Snowy spruce over a lake: seed 7, GrassAndSnow2, the default foliage](examples/renders/foliage_lake.jpg)

Tick **Foliage** in Add > Terragen Landscape or File > Import > Terragen to scatter alpine trees,
dwarf pine and grass over the land. Terragen 0.9 has no foliage, so this is new rather than
ported, but it is placed by the ground cover's own rule: each foliage layer has a coverage, a
variation, a noise origin and height and slope limits with fuzz, worked out with Terragen's noise
at every point of the terrain, and it grows only where the ground layers it is set to grow on show
(by default the grass layers, so not on bare snow, rock or sand). Blender's geometry nodes then
scatter that many plants per 100 m² over the terrain.

![Terrain 2 imported without foliage and with it](examples/renders/foliage_t2a.jpg)

Snow lies on the trees by the snow on the ground around them: the ground layers named snow, ice
or glacier give each tree its share, and the snow settles on the upper sides of its boughs,
further down them the more snow there is. The trees carry a little less than the land, so they
stand out dark against it: none until a twelfth of the ground around them is snow, full snow
from about a third, and each layer's **Snow** (0.85 by default) scales it. On bare ground the trees
carry none. The trees are made in code:
spruce and fir are a thin trunk with 40 or so whorls of ragged, drooping boughs over a dark core,
shaded darker towards the trunk; dwarf pine is a low tangle of crooked stems. There are 12 shapes
of each, so trees standing alone do not share an outline: whorls of uneven size, gaps where boughs
died back, one side shorter, some bare trunk, a build (a cone, a narrow spire, a low skirt of
boughs under a thin crown, or tattered) and a top (a spike, broken, forked or bent).
They are built to read at the distances these scenes are seen from; close up they are still
faceted. They are lit by the scene's sun lamp (so they cast shadows, and the land takes the
lamp's light too while there is foliage) and the engine's sky light, through the engine's haze.

The defaults, all in the sidebar's **Foliage** panel (N, Terragen tab; Default Foliage fills it):

| Layer | Per 100 m² | Height | Coverage | Steepest slope | Out to |
|---|---|---|---|---|---|
| Spruce | 3 | 20 m | 0.6 | 1.3 | everywhere |
| Fir | 1.5 | 15 m | 0.5 | 1.1 | everywhere |
| Dwarf pine | 5 | 1.5 m | 0.6 | 1.6 | 1200 m |
| Grass tufts | 250 | 0.4 m | 0.75 | none | 70 m |

Each layer also has a plant (spruce, fir, dwarf pine, broadleaf tree, bush, grass tuft or the
plainer stacked-cone conifer), a colour, snow, a height variation and a **Grows on** list (words in
the ground layers' names, comma separated, empty for anywhere). Density, height, distance, colour,
snow and the rule's settings change at once; a new layer or a new plant takes **Rebuild
Landscape**. On a large terrain, whose shape exists only as it renders, the plants stand on a
hidden copy of the ground within 4 km of the camera (`FOLIAGE_LARGE_RADIUS` in build.py), thinning
out over its last 1.2 km so the forest has no edge; past that the ground cover's own colours carry
the forest. Move the camera far and the plants stay where they were built: rebuild for a new
viewpoint. Repeating terrains get no foliage yet. Nothing grows under the water, or within
30 cm of it, and moving the water object up or down moves that line with it.

![Snowy woods along a far shore](examples/renders/foliage_shore.jpg)

The plants are instances, so they are cheap: on terrain 2 at 640 × 480 and 32 samples, render
memory goes from 70 MB to 527 MB and the render takes about as long (42 s against 41 s); the
landscape above renders in 38 s and 528 MB. Working out and scattering the foliage adds about
10 s to an import. Scenes without foliage render exactly as before.

### Water effects

![Surf in waves, ice and lava in the same cove, the engine with WaterWorks above and Blender below](examples/renders/water_effects.jpg)

*Above: the Terragen engine with the WaterWorks plugin. Below: the same world files in Blender.*

**Surf**, **surf in waves**, **whitecaps**, **ice shelf**, **lava** and **ripples**, like those of WaterWorks, Jo
Meder's plugin for Terragen. A world file saved with them brings them along with its settings. For
your own, turn them on in the sidebar's **Water Effects** panel (N, Terragen tab), then pick **Your
own** as the Water effects in Add > Terragen Landscape or the importer, or press the panel's
**Rebuild Landscape**. Without any, the water is as it was.

They are this add-on's own shaders, not the plugin's code: the amount and look of the foam match the
plugin's, but each patch lies somewhere else. [NOTES.md](NOTES.md#water-effects) has the comparison.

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
