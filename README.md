# Live Earth Wallpapers

Set your desktop background to near-real-time imagery of Earth and the Sun.

This project supports geostationary satellite imagery, Sentinel imagery, and NASA Solar Dynamics Observatory images. It can periodically fetch imagery and update the desktop wallpaper using platform-specific background tools.

## Supported sources

- GOES-16 / GOES-17 / GOES-18
- Himawari
- Meteosat-9 / Meteosat-11
- Sentinel
- NASA Solar Dynamics Observatory (SDO)

## Installation

Download or clone this repository, then install dependencies:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

To use the installer script on Unix-like systems:

```bash
chmod +x install.sh
./install.sh -s meteosat-11 -z 3
```

Test the background updater from the project directory:

```bash
python3 changeBackground.py -dir ./ -s meteosat-11 -z 3
```

## Basic usage

```bash
python3 changeBackground.py -s goes-16 -m geocolor -p feh
```

For Sentinel imagery:

```bash
python3 changeBackground.py -s sentinel -z 3 -a 43.65 -b -79.38 -w 1920 -he 1080
```

## Common options

| Option | Meaning |
| --- | --- |
| `-s`, `--source` | Image source, such as `goes-16`, `sentinel`, or `sdo`. |
| `-m`, `--colorMode` | Color/composite mode. |
| `-z`, `--zoomLevel` | Sentinel zoom level. |
| `-p`, `--bgProgram` | Wallpaper setter, such as `feh`, `nitrogen`, `gsettings`, or macOS options. |
| `-a`, `--latitude` | Sentinel latitude. |
| `-b`, `--longitude` | Sentinel longitude. |
| `-w`, `--width` | Output image width. |
| `-he`, `--height` | Output image height. |
| `-o`, `--outFile` | Directory for saving loaded images. |

## Cron example

Run the updater every 30 minutes on Linux:

```cron
*/30 * * * * DISPLAY=:0 python3 /path/to/Live-Earth-Wallpapers/changeBackground.py -z 3 -s meteosat-11 -p feh
```

Depending on your desktop environment, you may need `feh`, `nitrogen`, or `gsettings` installed.

## Building from source

```bash
pyinstaller --onefile --nowindow changeBackground.py
```

Call the generated executable with `-dir ./` when testing from the project directory.

## Notes

- Some wallpaper setters are platform-specific.
- Windows support may require additional manual setup.
- Source availability and image freshness depend on the upstream imagery providers.

## License

Check the repository license before redistributing.
