#!/usr/bin/env python3
import argparse
import datetime
import math
import os
import random
import sys

from PIL import ImageEnhance

from cities import CITY_COORDS
from full_disks import FULL_DISK_PROFILES, build_url, get_image
from nasa_sdo import get_sdo_image
from sentinel import fetch_image
from sentinel2 import fetch_image as fetch_sentinel2_image
from skyview import COMPOSITES, fetch_image as fetch_skyview_image
from utils import make_border, set_background

sources = [
    "goes-18",
    "goes-19",
    "himawari",
    "meteosat-9",
    "meteosat-11",
    "sentinel",
    "sentinel-2",
    "sentinel-3",
    "sdo",
    "skyview",
]
random_sources = [
    "goes-18",
    "goes-19",
    "himawari",
    "meteosat-9",
    "meteosat-11",
    "sdo",
]

sizes = [678, 1356,2227, 5424, 10848]


def nonnegative_factor(value):
    factor = float(value)
    if not math.isfinite(factor) or factor < 0:
        raise argparse.ArgumentTypeError("must be a finite number greater than or equal to 0")
    return factor


def aspect_ratio(value):
    try:
        parts = value.replace(":", "/").split("/")
        if len(parts) == 2:
            numerator, denominator = map(float, parts)
            if numerator <= 0 or denominator <= 0:
                raise ValueError
            ratio = numerator / denominator
        elif len(parts) == 1:
            ratio = float(value)
        else:
            raise ValueError
        if not math.isfinite(ratio) or ratio <= 0:
            raise ValueError
        return ratio
    except (ValueError, ZeroDivisionError):
        raise argparse.ArgumentTypeError("use a positive aspect ratio such as 16:9, 16/9, or 1.7778") from None


def parseArgs():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "-z",
        "--zoomLevel",
        type=int,
        choices=[0, 1, 2, 3, 4],
        default=None,
        help="Zoom level for sources that use zoom; Sentinel-3 defaults to 0 and derives centered extents from output dimensions at 300 m/pixel, or from --bbox.",
    )
    parser.add_argument(
        "-s",
        "--source",
        type=str,
        choices=sources,
        help="Select satellite; sentinel is Sentinel-3, sentinel-2 is 10 m true-colour imagery, sdo is the Sun, skyview is stars and nebulae.",
    )
    parser.add_argument(
        "-m",
        "--colorMode",
        type=str,
        choices=[
            "geocolor",
            "natural_color",
            "0171",
            "0171pfss",
            "0304",
            "0304pfss",
            "HMIIC",
            *COMPOSITES,
        ],
        help="Select a color composite. geocolor and natural_color for goes, meteosat and himawari; "
             "wise (infrared), galex (ultraviolet) and dss2 (visible light) for skyview. The rest is only for SDO",
    )
    parser.add_argument(
        "-o",
        "--outFile",
        type=str,
        help="Full path to a dir to save all loaded images named by theyr timestamp. If not specified no images will be saved. Useful for Timelapse generation",
    )
    parser.add_argument(
        "-p",
        "--bgProgram",
        type=str,
        choices=[
            "feh",
            "nitrogen",
            "gsettings",
            "osascript",
            "apple_defaults",
            "windows",
        ],
        help="Select Programm to set the Background.",
    )
    parser.add_argument(
        "-a",
        "--latitude",
        type=float,
        default=None,
        help="Set the latitude of the Background image bounding box you want to set. Only for Sentinel as source.",
    )
    parser.add_argument(
        "-b",
        "--longitude",
        type=float,
        default=None,
        help="Set the longitude of the Background image bounding box you want to set. Only for Sentinel as source.",
    )
    parser.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        help="Sentinel-3 geographic bounding box in west south east north order.",
    )
    parser.add_argument(
        "-w", "--width", type=int, help="wanted width of the Wallpaper Image"
    )
    parser.add_argument(
        "-he", "--height", type=int, help="wanted heigth of the Wallpaper Image"
    )
    parser.add_argument(
        "-dir", "--directory", type=str, help="The home direktory to save the backgroundImage.png. There is no need to specify this. Its done automaticly."
    )

    parser.add_argument(
        "--saturation", type=nonnegative_factor, default=1.0,
        help="Colour strength: 0 is grayscale, 1 is unchanged, below 1 reduces saturation.",
    )
    parser.add_argument(
        "--brightness", type=nonnegative_factor, default=1.0,
        help="Brightness multiplier: 1 is unchanged, below 1 darkens the image.",
    )

    parser.add_argument(
        "--city", metavar="NAME",
        help="City from cities.py (case-insensitive). Selects Sentinel by default; cannot be combined with latitude/longitude.",
    )

    parser.add_argument("--span-km", type=float,
                        help="Sentinel-2 full width in km; overrides -z and computes output at about 10 m/pixel.")
    parser.add_argument("--aspect-ratio", type=aspect_ratio,
                        help="Sentinel-2 with --span-km: width:height, e.g. 21:9 (default 16:9). Overrides the ratio from -w/-he.")
    parser.add_argument("--date", help="Historical UTC date, YYYY-MM-DD. Sentinel-2 uses it as the end date; Sentinel-3 anchors its request to it.")
    parser.add_argument("--lookback-days", type=int, default=30,
                        help="Sentinel-2 inclusive search window in days (1-366; default 30).")
    parser.add_argument("--max-cloud-cover", type=float, default=20,
                        help="Sentinel-2 maximum scene cloud percentage (0-100; default 20).")
    parser.add_argument("--tile-workers", type=int,
                        help="Sentinel-2 concurrent tile downloads (default 4).")
    parser.add_argument("--target",
                        help="SkyView centre: an object name such as M42, or RA,Dec in degrees (default M42).")
    parser.add_argument("--fov", type=float,
                        help="SkyView full image width in degrees (default 2); output size follows the survey's resolution.")

    args = parser.parse_args()
    args.zoom_was_explicit = args.zoomLevel is not None
    if args.bbox is not None:
        if args.source is None:
            args.source = "sentinel-3"
        if args.source not in ("sentinel", "sentinel-3"):
            parser.error("--bbox requires --source sentinel or sentinel-3")
        if args.city is not None:
            parser.error("--bbox cannot be combined with --city")
        if args.latitude is not None or args.longitude is not None:
            parser.error("--bbox cannot be combined with --latitude/-a or --longitude/-b")
        west, south, east, north = args.bbox
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            parser.error("invalid bounding box; use west < east and south < north within valid coordinates")
        args.latitude = (south + north) / 2
        args.longitude = (west + east) / 2
    if args.city is not None:
        city_lookup = {name.casefold(): name for name in CITY_COORDS}
        city_name = city_lookup.get(args.city.strip().casefold())
        if city_name is None:
            parser.error(
                f"unknown city {args.city!r}. Available cities: "
                + ", ".join(CITY_COORDS)
            )
        if args.latitude is not None or args.longitude is not None:
            parser.error("--city cannot be combined with --latitude/-a or --longitude/-b")
        if args.source not in (None, "sentinel", "sentinel-3", "sentinel-2"):
            parser.error("--city is only supported with --source sentinel or sentinel-2")
        args.city = city_name
        args.source = args.source or "sentinel"
        args.latitude, args.longitude = CITY_COORDS[city_name]
    else:
        if args.latitude is None:
            args.latitude = 40.474114
        if args.longitude is None:
            args.longitude = 8.876953
    if args.zoomLevel is None:
        args.zoomLevel = 0 if args.source in ("sentinel", "sentinel-3") else 3
    if args.source == "sentinel-2":
        from sentinel2 import date_range, request_region

        try:
            _, dimensions = request_region(args)
            date_range(args)
            if args.span_km is not None:
                # Prevent the final wallpaper resize from discarding native detail.
                args.width, args.height = dimensions
        except ValueError as error:
            parser.error(str(error))
    elif (args.span_km is not None or (args.aspect_ratio is not None and args.source != "skyview")
          or args.lookback_days != 30 or args.max_cloud_cover != 20 or args.tile_workers is not None):
        parser.error("--span-km, --lookback-days, --max-cloud-cover and --tile-workers require --source "
                     "sentinel-2, and --aspect-ratio requires sentinel-2 or skyview")
    if args.source == "skyview":
        from skyview import DEFAULT_FOV, DEFAULT_TARGET, request_size

        if args.colorMode not in (None, *COMPOSITES):
            parser.error(f"--colorMode for skyview must be one of {', '.join(COMPOSITES)}")
        args.target = DEFAULT_TARGET if args.target is None else args.target.strip()
        if not args.target:
            parser.error("--target needs an object name or RA,Dec")
        args.fov = DEFAULT_FOV if args.fov is None else args.fov
        try:
            # The field of view sets the size, so the final wallpaper resize keeps every pixel.
            args.width, args.height = request_size(args)
        except ValueError as error:
            parser.error(str(error))
    elif args.target is not None or args.fov is not None:
        parser.error("--target and --fov require --source skyview")
    elif args.colorMode in COMPOSITES:
        parser.error(f"--colorMode {args.colorMode} requires --source skyview")
    if args.tile_workers is not None and args.tile_workers < 1:
        parser.error("--tile-workers must be at least 1")
    if args.date is not None and args.source != "sentinel-2":
        if args.source not in ("sentinel", "sentinel-3"):
            parser.error("--date requires --source sentinel-2 or sentinel-3")
        try:
            requested = datetime.date.fromisoformat(args.date)
        except ValueError:
            parser.error("--date must use YYYY-MM-DD")
        if requested > datetime.datetime.now(datetime.timezone.utc).date():
            parser.error("--date cannot be in the future")
    return args


if __name__ == "__main__":
    args = parseArgs()

    #this is where the internal image file is store
    if args.directory is None:
        args.directory = os.path.dirname(os.path.realpath(__file__))
    if (
        args.width is not None or args.height is not None
    ) and args.source not in ("sentinel", "sentinel-3", "sentinel-2", "skyview") and not args.zoom_was_explicit:
        smaller = min([args.width if args.width is not None else sys.maxsize, args.height if args.height is not None else sys.maxsize])

        for i in range(0, len(sizes)):
            if smaller < sizes[i]:
                break

        profile = FULL_DISK_PROFILES.get(args.source, {})
        args.zoomLevel = min(i, profile.get("max_zoom", len(sizes) - 1))

    if args.source is None:
        args.source = random.choice(random_sources)

    if args.source == "sdo":
        bg = get_sdo_image(args)

    elif args.source in ("sentinel", "sentinel-3"):
        bg = fetch_image(args)

    elif args.source == "sentinel-2":
        try:
            bg = fetch_sentinel2_image(args)
        except (ValueError, RuntimeError) as error:
            sys.exit(f"Sentinel-2: {error}")

    elif args.source == "skyview":
        try:
            bg = fetch_skyview_image(args)
        except (ValueError, RuntimeError) as error:
            sys.exit(f"SkyView: {error}")

    else:
        base_url = build_url(args)
        bg = get_image(args, base_url)

    if args.bbox is None and args.width is not None and args.height is not None:
        bg = make_border(bg, args.width, args.height)

    elif args.bbox is None and args.width is not None:
        bg = make_border(bg, args.width, bg.size[1])

    elif args.bbox is None and args.height is not None:
        bg = make_border(bg, bg.size[0], args.height)

    if args.saturation != 1.0:
        bg = ImageEnhance.Color(bg).enhance(args.saturation)
    if args.brightness != 1.0:
        bg = ImageEnhance.Brightness(bg).enhance(args.brightness)

    log_date = datetime.datetime.now(datetime.timezone.utc).strftime("%d_%m_%Y_%H_%M")
    filename = f"{args.directory}/backgroundImage.png"
    bg.save(filename)
    print(f"Image saved to: {filename}")

    if args.outFile is not None:
        image_path = f"{args.outFile}/{log_date}.png"
        bg.save(image_path)

    set_background(args.bgProgram, filename)
