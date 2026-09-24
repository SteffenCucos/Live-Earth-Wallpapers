![GitHub license](https://img.shields.io/github/license/Naereen/StrapDown.js.svg)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
![Linux](https://svgshare.com/i/Zhy.svg)
![macOS](https://svgshare.com/i/ZjP.svg)
[![made-with-python](https://img.shields.io/badge/Made%20with-Python-1f425f.svg)](https://www.python.org/)
<!---![Windows](https://svgshare.com/i/ZhY.svg)-->
<!---Source of the Badges: https://github.com/Naereen/badges -->
# Live-Earth-Wallpapers
Set your Desktop background to near realtime picures of the earth. \
Supports all known **geostationary** satellites, high resolution **sentinel** images and Nasa **Solar Dynamics Observatory** Images!

### Installation
1. Download latest release and unzip it.
2. `chmod +x install.sh`
3. Place the folder somewhere appropriate. For example in `/usr/bin/`
4. Execute `install.sh` and pass all the parameter you want for your Desktop image. E.g. `install.sh -s meteosat-11 -z 3`
5. That's it! You can test your installation by calling the binary with `-dir` set to `./`.\
E.g. for Linux `./changeBackground -dir ./`

<details>
<summary><h3>Manual setup and installation for UNIX</h3></summary>


1. `git clone https://github.com/L-Roth/Live-Earth-Wallpapers.git`
2. `cd Live-Earth-Wallpapers`
3. `chmod +x install.sh`
4. `./install.sh ["your choosen flags"]` Replace the brackets with all flags and arguments you want for your Script. For Options see [Script options](#scriptOptions)\
**Do not include the brackets!**
5. Check if crontab is installed: `crontab -l`\
*For mac: Depending on your Security Settings you might need to add the newly created venv to the $PATH. See this [post on StackOverflow](https://stackoverflow.com/a/65831474)*
</details>

<!---
<details>
<summary><h3>Manual setup and Installation for Windows</h3></summary>

*(Disclamer: Windows setup by `install.sh` and the `-p windows` flag is not tested yet, as I have no access to a Windows mashine.)*
1. `git clone https://github.com/L-Roth/Live-Earth-Wallpapers.git`
2. setup a Windows-Task-Scheduler to run `changeBackground.py`. every 30 min.\
E.g.: `path_to_project/Live-Earth-Wallpapers/venv/Scripts/python.exe path_to_project/Live-Earth-Wallpapers/changeBackground.py  -z 3 -s goes-19 -p windows`
Manual setup is recommended however you can use `./install.sh` to setup a Task Scheduler. Make sure to execute this with **System Adminstrator Rights**!
3. Use -p flag with "windows" or use programms like [backgroundswitcher](https://johnsad.ventures/software/backgroundswitcher/windows/) or [bionix](https://bionixwallpaper.com/desktop-wallpaper-app-download/) to periodicly change your background to the image `backgroundImage.png` in the project folder.
Make sure to update image 2-3 min. later than the TaskScheduler runs.
</details>
-->
<details>
<summary><h3>Even more manual installation</h3></summary>

1. `git clone https://github.com/L-Roth/Live-Earth-Wallpapers.git`
2. `python3 -m venv venv`
3. `source venv/bin/activate`
4. `pip install -r requirements.txt`
5. Test installation with: `python3 /path/to/projectDir/changeBackground.py -z 0 -s meteosat-11`.
The Image `backgroundImage.png`should have updated. 
</details>
<details>
<summary><h3>Manually setting Cronjobs</h3></summary>

Set a cronjob to execute the `changeBackground.py` script routinely:
1. execute `env | grep -i display` to find your exact DISPLAY name. (probably :0 or :0.0)
2. `*/30 * * * * DISPLAY=:{your display name from 1.} python3 /path/to/ProjectDir/changeBackground.py -z 3 -s meteosat-11 -p feh`

Example: `*/30 * * * * DISPLAY=:0 python3 /path/to/ProjectDir/changeBackground.py -z 3 -s meteosat-11 -p feh` \
To update the Background you need either `feh`, `nitrogen` or `gsettings` to be installed.
</details>

<h3 id="scriptOptions">Script Parameter Options:</h3>
<pre>usage: changeBackground.py [-h] [-z {0,1,2,3,4}] [-s {goes-18,goes-19,himawari,meteosat-9,meteosat-11,sentinel,sdo}] [-m {geocolor,natural_color,0171,0171pfss,0304,0304pfss,HMIIC}]
                           [-o OUTFILE] [-p {feh,nitrogen,gsettings,osascript,apple_defaults,windows}] [-a LATITUDE] [-b LONGITUDE] [-w WIDTH] [-he HEIGHT]

options:
  -h, --help            show this help message and exit
  -z {0,1,2,3,4}, --zoomLevel {0,1,2,3,4}
                        Only for sentinel. Used to specify the scale of the image in km. -z 0 is 1000km in width and -z 4 is 150km in width
  -s {goes-18,goes-19,himawari,meteosat-9,meteosat-11,sentinel,sdo}, --source {goes-18,goes-19,himawari,meteosat-9,meteosat-11,sentinel,sdo}
                        Select Satellite as a source. goes-18, goes-19, himawari, meteosat-9, meteosat-11, sentinel, sdo (NASA Solar Dynamics Observatory)
  -m {geocolor,natural_color,0171,0171pfss,0304,0304pfss,HMIIC}, --colorMode {geocolor,natural_color,0171,0171pfss,0304,0304pfss,HMIIC}
                        Select a color composite. geocolor and natural_color for goes, meteosat and himawari. The rest is only for SDO
  -o OUTFILE, --outFile OUTFILE
                        Full path to a dir to save all loaded images. If not specified no images will be saved. Useful for Timelapse generation
  -p {feh,nitrogen,gsettings,osascript,apple_defaults,windows}, --bgProgram {feh,nitrogen,gsettings,osascript,apple_defaults,windows}
                        Select Programm to set the Background.
  -a LATITUDE, --latitude LATITUDE
                        Set the latitude of the Background image bounding box you want to set. Only for Sentinel as source.
  -b LONGITUDE, --longitude LONGITUDE
                        Set the longitude of the Background image bounding box you want to set. Only for Sentinel as source.
  -w WIDTH, --width WIDTH
                        wanted width of the Wallpaper Image
  -he HEIGHT, --height HEIGHT
                        wanted heigth of the Wallpaper Image
</pre>

### Sentinel-2: 10 m imagery (free account)

Use `-s sentinel-2` for Sentinel-2 Level-2A true-colour imagery. The existing
`-s sentinel` source continues to use Sentinel-3 at approximately 300 m/pixel.
Sentinel-2 uses the [Copernicus Data Space Sentinel Hub API](https://dataspace.copernicus.eu/ecosystem/services/sentinel-hub),
which is free within the [General User quotas](https://documentation.dataspace.copernicus.eu/Quotas.html).
An account and OAuth client credentials are required. Install dependencies with
`python -m pip install -r requirements.txt` (includes `python-dotenv`).

1. Register at [Copernicus Data Space](https://dataspace.copernicus.eu/).
2. Follow the [OAuth client setup](https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Overview/Authentication.html)
   to create a client in the Sentinel Hub dashboard.
3. Fill in the project `.env` file (or copy `.env.example` to `.env` if missing):

```dotenv
CDSE_CLIENT_ID=your-client-id
CDSE_CLIENT_SECRET=your-client-secret
```

The `.env` file is ignored by Git and is loaded beside `sentinel2.py`, even when
running from another directory or a scheduled job. Existing environment variables
take precedence. Quoted values are supported; dollar signs remain literal.

```powershell
.\.venv\Scripts\python.exe .\changeBackground.py -s sentinel-2 --city Toronto --span-km 19.2 -w 1920 -he 1080
```

On Linux/macOS, run `python3 changeBackground.py` with the same arguments.

The command saves `backgroundImage.png`; add your usual `-p` option to set the
wallpaper. `--city` or `-a`/`-b` selects the centre. `--span-km` is the **full**
image width. When set, output dimensions are calculated automatically at
approximately **10 m/pixel**: `--span-km 19.2` produces 1920 x 1080,
`--span-km 38.4` produces 3840 x 2160, and `--span-km 100` produces
10000 x 5625 pixels. The default aspect ratio is 16:9; use `--aspect-ratio 21:9`
(or `21/9`) for a different shape. With `--span-km`, a supplied `-w`/`-he` pair
sets only the aspect ratio, not the final pixel dimensions; `--aspect-ratio`
takes precedence over that pair. Supplying just one dimension is rejected.
Pixel dimensions are rounded to whole pixels; ground spacing is approximate
at the image centre because the image uses a latitude/longitude projection.

Without `--span-km`, zoom levels 0-4 select 160, 80, 40, 20, and 10 km; the
default is 20 km. In this mode output defaults to 1920 x 1080 and `-w`/`-he`
continue to set pixel dimensions (a single dimension preserves 16:9).
`--aspect-ratio` requires `--span-km`.

Larger outputs are fetched in tiles to respect the API's 2500-pixel request
limit. The maximum supported output dimension is 16384 pixels; spans or aspect
ratios exceeding that limit report an error rather than reducing detail.
Larger areas require more API processing and memory. A wallpaper viewer may
scale the saved image down to fit your screen.
Regions crossing the antimeridian or extending outside 80 degrees S to 84 degrees N are rejected.

By default, the API selects the least cloudy scenes from the past 30 UTC days,
with a maximum scene cloud cover of 20%. Use `--date 2026-04-24 --lookback-days 14 --max-cloud-cover 50`
to change this. Cloud cover is measured over entire source scenes, so clouds
can still cover your chosen location. Mosaics may combine observations from
different dates, including across output tiles; they are not live images or
guaranteed cloud-free composites. Missing areas appear black; completely empty
results report an error without overwriting your wallpaper. RGB reflectance is
multiplied by 2.5 for display; the existing brightness and saturation controls
still apply. The timelapse tool also supports `--source sentinel-2` as described below.

### Animate cumulative Sentinel coverage

Choose `--source sentinel-2` for Sentinel-2 Level-2A true-colour timelapses.
It loads the same `.env` credentials as the wallpaper command. For example,
to animate a 19.2 km region around Colombo:

```powershell
.\.venv\Scripts\python.exe .\sentinel_timelapse.py --source sentinel-2 --coords 6.9271 79.8612 --span-km 19.2 --start 2026-04-01 --end 2026-04-14 --format mp4 --output timelapse_colombo_s2
```

For Sentinel-2, an explicit `--span-km` computes approximately 10 m/pixel:
19.2 km gives 1920 x 1080. `--aspect-ratio 4:3` gives 1920 x 1440 instead.
A `--width`/`--height` pair supplies the aspect ratio when span is set, with
`--aspect-ratio` taking precedence. Without span, city/coordinate requests cover
20 km at 1920 x 1080 by default; width and height can then set output pixels.
`--bbox` accepts west, south, east, north with explicit output dimensions, and
cannot be combined with Sentinel-2 span/aspect options. Output dimensions must
be 32-16384 pixels; MP4 requires even dimensions. Requests larger than 2500
pixels are split into tiles. Larger spans increase API usage and memory;
MP4 streams frames, while GIF keeps all animation frames in memory.

Each frame requests only that UTC day's observations, with no rolling lookback
or substitution from future dates. Days with no observation are transparent and
carry the preceding cumulative frame forward. The initial frame can be empty.
The default `--max-cloud-cover 100` includes cloudy observations; use e.g. `20`
to exclude source tiles above 20% cloud cover. This is a tile-level filter,
not a pixel cloud mask. Clouds in an accepted observation replace older pixels.
Sentinel-2 uses the wallpaper RGB display gain of 2.5.

Sentinel-2 defaults to two download workers, sharing a cached OAuth token that
refreshes as needed. `--workers` overrides concurrency. `--retries` limits
attempts per image tile (including invalid PNG responses). Failed days can be
retried on a later run; authentication errors stop the run. The manifest records
the source, region, size, cloud filter, rendering and daily request parameters,
without credentials. Reusing an output folder with incompatible settings is
rejected. Sentinel-2 cannot adopt daily files without a manifest. Cached runs
can be re-encoded without authentication when no downloads are needed.

Omitting `--source` continues to select Sentinel-3 (`--source sentinel-3` or
`--source sentinel` also works). The following defaults refer to Sentinel-3.


`sentinel_timelapse.py` downloads daily Sentinel-3 coverage in chronological order
for an inclusive UTC date range. Each day is composited over the accumulated
image; transparent gaps keep older pixels, while new observations (including
clouds) replace them. No colour grading or wallpaper changes are applied.

```powershell
.\.venv\Scripts\python.exe .\sentinel_timelapse.py --city Madrid --start 2026-04-14 --end 2026-04-24 --span-km 1000 --output timelapse_madrid
```

Downloads run concurrently using `max(1, CPU cores - 1)` workers, limited to the
number of requested days. Override this with `--workers 4`, or use `--workers 1`
for serial downloads. Daily images are saved to disk as they finish; cumulative
frames are always built in chronological order.

Use `--format mp4` for video instead of GIF, and `--fps 4` to display four days per
second. The default is GIF at two days per second and 960 x 540 pixels.
`--width` and `--height` set output resolution. MP4 dimensions must be even.
For long ranges, MP4 encoding processes one saved frame at a time; GIF encoding
holds palette-converted frames in memory.

Regions can be selected with `--city "San Francisco"`, `--coords 37.7749 -122.4194`,
or `--bbox -124 36 -120 39` (west, south, east, north). For a city or coordinates,
`--span-km` is the full region width, defaulting to 300 km. Height follows the
image aspect ratio. Regions crossing the antimeridian are not supported.

Rerun the same command with the same `--output` directory to resume. Valid
`daily/YYYY-MM-DD.png` files are reused; missing, corrupt, or wrong-sized files
are downloaded again. Downloads are written atomically, so interrupted writes
are not mistaken for complete images. Each network download gets up to three
attempts with backoff; `--retries` can be set from 1 to 3. Truncated or invalid PNG
responses are retried before caching, with the date and attempt number logged.
If a daily file becomes unreadable before compositing, it is downloaded again.
After exhausted retries, the day is marked `skipped` with its error in the manifest
and the previous cumulative image is carried forward. No placeholder daily PNG
is cached, so a subsequent run retries unavailable days. HTTP 500 indicates a
server error, not proof that imagery does not exist.

Valid cumulative frames are also reused. Missing or corrupt frames, changed
daily content, or a recovered skipped day trigger rebuilding from that day onward.
Changing the start date rebuilds all cumulative frames. Frame writes get three
attempts and are published atomically. The animation is regenerated from the
selected frames. You can extend the date range or change FPS/output
format without downloading saved days again. A saved manifest prevents mixing
regions or resolutions. For older interrupted runs without a manifest, existing
daily files are assumed to match the requested region and checked for valid PNG
content and dimensions. Use the original region when resuming those runs.

The output directory contains:

- `daily/YYYY-MM-DD.png`: each day's downloaded coverage, with transparency.
- `frames/YYYY-MM-DD.png`: every cumulative result, with transparency.
- `coverage.gif` or `coverage.mp4`: dated animation with black behind unobserved areas.
- `manifest.json`: region, dates, exact request URLs, and empty-day status.

Dates must end before today. Requests cover the full UTC day using a bounded
[GeoServer WMS time interval](https://docs.geoserver.org/stable/en/user/services/wms/time/).
The server supplies a rendered daily mosaic, not raw orbital measurements or a
cloud-free composite. An empty daily image carries the previous frame forward.
Unavailable days are skipped after retries; local filesystem errors still stop the run.
PNG files retain the downloaded colours; GIF is limited to 256 colours per frame
and MP4 uses lossy compression. The script does not reverse EUMETView's rendering.

### Choose a city

Use `--city` to select one of the 50 cities in `cities.py`. Names are
case-insensitive; quote names containing spaces. This automatically selects
Sentinel-3 unless `-s sentinel-2` is specified.

```powershell
.\.venv\Scripts\python.exe .\changeBackground.py --city "San Francisco" -z 4 --saturation 0.6 --brightness 0.8
```

This saves `backgroundImage.png` without changing your wallpaper. `--city`
cannot be combined with `-a`/`-b` or a non-Sentinel satellite source. Run
`python cities.py` to list all available cities and coordinates.

### Explanation
**-z** The zoom Factor for Sentinel. This is related to the distance in Km, the image covers. (0=1000km 4=150km). This is auto calculated for every other satellite.
**-w -he** This specefies the image size in pixels. It will scale the image to fit inside the given pixels and fill the rest with black color. When used togehter with `-z` it will scale the image. No matter how large the image was before. In other words: If you want a high resolution image. set -z to a large number and pass a corresponding image size with it.\
**-p** This lets you choose between one of the programms to set the Image as your background.\
&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;For **Linux** use feh, nitrogen or gsettings as -p flag.\
&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;For **MacOs** use feh, osascript or apple_defaults as -p flag.\
&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;For **Windows** use windows as -p flag.\
Experience shows that not every programm will work. But most of the time at least one will.;)\
**-a -b** This specefies the location for the sentinel image. It has no effekt, when used in combination with every other satellite.

### Supported Satellites:

Sentinel
| **Satellite** | **Example image**                     |
|---------------|---------------------------------------|
| Sentinel      | <p float="left">![alt text](examples/caribic.png)![alt text](examples/arctic.png)![alt text](examples/desert.png)</p>|

| **Satellite** | **example Image**                                                                                   |
|---------------|-----------------------------------------------------------------------------------------------------|


| Goes-18       | <p float="left">![alt text](examples/goes-18_natural_color.png)![alt text](examples/goes-18_geocolor.png)</p>         |
| Goes-19       | Current imagery source; add example assets when available.                                                        |
| Himamwari-8   | <p float="left">![alt text](examples/himawari-8_natural_color.png)![alt text](examples/himawari-8_geocolor.png)</p>   |
| Meteosat-9    | <p float="left">![alt text](examples/meteosat-9_natural_color.png)![alt text](examples/meteosat-9_geocolor.png)</p>   |
| Meteosat-11   | <p float="left">![alt text](examples/meteosat-11_natural_color.png)![alt text](examples/meteosat-11_geocolor.png)</p> |

SDO
| mode         | normal                               | pfss (magentometer)                     |
|--------------|--------------------------------------|-----------------------------------------|
| 0171/0171pfss| ![alt text](examples/1024_0171.jpg)  | ![alt text](examples/1024_0171pfss.jpg) |
| 0304/pfss    | ![alt text](examples/1024_0304.jpg)  | ![alt text](examples/1024_0304pfss.jpg) |
| HMIIC        | ![alt text](examples/1024_HMIIC.jpg) |                                         |

### For Contributers
1. Read the [Contributing](CONTRIBUTING.md) Readme.
2. Filter issues by "For Contributers" Label to find topics to work on.
3. Feel free to add your own ideas/ features or open a Discussion in the Discussions tab.

### building from source
1. `pyinstaller  --onefile --nowindow changeBackground.py `
2. call executable with `-dir ./` flag


### Sentinel-3 historical images

`changeBackground.py --source sentinel-3` accepts an optional `--date YYYY-MM-DD`
for historical daily imagery. Without `--date`, the existing current-image behavior
is preserved. For example:

```powershell
.\.venv\Scripts\python.exe .\changeBackground.py --source sentinel-3 --city Toronto --date 2026-03-27 --zoomLevel 0 --width 1920 --height 1080
```

The date must not be in the future. Sentinel-3 requests the selected day and
nearby preceding days to fill gaps; `--date`, `--lookback-days`, and
`--max-cloud-cover` are separate options, and the latter two remain Sentinel-2-only.

For a centered Sentinel-3 image, `--width` and `--height` determine the
16:9 (or supplied) footprint at approximately 300 m/pixel; without them the
request defaults to 1920 x 1080 at 300 m/pixel. A bounding-box request instead
uses the box dimensions to choose its native pixel dimensions at that spacing;
`--width` and `--height` do not rescale a bbox request. Sentinel-3 single images
can use an exact geographic extent with
`--bbox WEST SOUTH EAST NORTH`; the order is the same as the timelapse CLI:

```powershell
.\.venv\Scripts\python.exe .\changeBackground.py --source sentinel-3 --bbox 34.30 31.40 34.45 31.50 --date 2026-03-27 --width 3840 --height 2160
```

### Full-disk satellite resolution

The local GUI uses the highest available full-disk product grid by default:

| Source | Native product grid | Default image size |
|---|---:|---:|
| GOES-18 / GOES-19 | 1 km/pixel | 10848 x 10848 |
| Himawari | 1 km/pixel | 11008 x 11008 |
| Meteosat-9 / Meteosat-11 | 3 km/pixel | 3712 x 3712 |

For full-disk sources, **Output scale** can reduce the saved image to 2x, 4x,
8x, 16x, or 32x smaller dimensions. The source is still fetched at its maximum
available zoom and resized once before saving. Sentinel sources keep their
existing regional resolution controls.
### Full-disk satellite timelapses

The local GUI and `full_disk_timelapse.py` support GOES-18, GOES-19, Himawari, and Meteosat-9 archived full-disk frames. Choose an inclusive UTC start/end date and a frame interval of `15m`, `1h`, `3h`, `6h`, `12h`, or `24h`. The downloader selects the nearest available archived frame for each requested slot and caches frames under the output directory.

For example:

```powershell
.\.venv\Scripts\python.exe .\full_disk_timelapse.py --source goes-18 --start 2026-09-01 --end 2026-09-02 --interval 1h --color-mode geocolor --downsample 2 --format mp4 --output timelapse_goes18
```

`--downsample` accepts `1`, `2`, `4`, `8`, `16`, or `32`. Meteosat-11 is listed in the image controls, but its current archive endpoint may not have historical full-disk frames available.

### Local GUI

Run the local browser dashboard from the project directory:

```powershell
.\.venv\Scripts\python.exe .\local_gui.py
```

Then open <http://127.0.0.1:8765/>. The dashboard indexes image and animation
artifacts in the project, previews them in the browser, and exposes the image
and timelapse commands with their CLI parameters. The forms change with the
selected source and omit incompatible options (for example, Sentinel-2 cloud
controls are not sent to Sentinel-3). Jobs run as the existing Python scripts,
so the GUI receives the same stdout/stderr messages, retries,
and errors through a live event stream. Output paths are restricted to the
project folder; Sentinel credentials continue to come from `.env`.
