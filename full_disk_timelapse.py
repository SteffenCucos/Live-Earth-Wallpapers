"""Download archived full-disk satellite frames and encode a timelapse."""

import argparse
import datetime as dt
import json
import math
from pathlib import Path
from types import SimpleNamespace

import requests
from PIL import Image

from full_disks import FULL_DISK_PROFILES, build_url, get_image
from sentinel_timelapse import encode_animation


ARCHIVE_URL = (
    "https://rammb-slider.cira.colostate.edu/data/json/"
    "{source}/full_disk/{color}/{date}_by_hour.json"
)
INTERVALS = {
    "15m": dt.timedelta(minutes=15),
    "1h": dt.timedelta(hours=1),
    "3h": dt.timedelta(hours=3),
    "6h": dt.timedelta(hours=6),
    "12h": dt.timedelta(hours=12),
    "24h": dt.timedelta(days=1),
}
SATELLITES = tuple(FULL_DISK_PROFILES)
COLORS = ("geocolor", "natural_color")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=SATELLITES, required=True)
    parser.add_argument("--start", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--end", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--interval", choices=tuple(INTERVALS), default="1h")
    parser.add_argument("--color-mode", choices=COLORS, default="natural_color")
    parser.add_argument("--downsample", type=int, choices=(1, 2, 4, 8, 16, 32), default=1)
    parser.add_argument("--fps", type=float, default=2)
    parser.add_argument("--format", choices=("gif", "mp4"), default="gif")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.start > args.end:
        parser.error("--start must be on or before --end")
    if not math.isfinite(args.fps) or not 0.1 <= args.fps <= 50:
        parser.error("--fps must be between 0.1 and 50")
    profile = FULL_DISK_PROFILES[args.source]
    args.width = max(32, round(profile["native_width"] / args.downsample))
    args.height = max(32, round(profile["native_height"] / args.downsample))
    if args.format == "mp4" and (args.width % 2 or args.height % 2):
        parser.error("MP4 requires even output dimensions; choose another downsample factor")
    args.zoom_level = max(0, profile["max_zoom"] - int(math.log2(args.downsample)))
    return args


def timestamp_datetime(value):
    return dt.datetime.strptime(str(value), "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc)


def archive_timestamps(source, color, day):
    url = ARCHIVE_URL.format(source=source, color=color, date=day.strftime("%Y%m%d"))
    response = requests.get(url, timeout=(15, 60))
    if response.status_code == 404:
        return []
    response.raise_for_status()
    payload = response.json()
    raw = payload.get("timestamps_int", {})
    values = raw.values() if isinstance(raw, dict) else (raw,)
    return sorted(timestamp_datetime(value) for group in values for value in group)


def select_timestamps(args):
    selected = []
    interval = INTERVALS[args.interval]
    day = args.start
    while day <= args.end:
        available = archive_timestamps(args.source, args.color_mode, day)
        if available:
            day_start = dt.datetime.combine(day, dt.time.min, tzinfo=dt.timezone.utc)
            target = day_start
            day_end = day_start + dt.timedelta(days=1)
            while target < day_end:
                nearest = min(available, key=lambda stamp: abs(stamp - target))
                if abs(nearest - target) <= max(dt.timedelta(minutes=20), interval / 2):
                    if not selected or nearest != selected[-1]:
                        selected.append(nearest)
                target += interval
        day += dt.timedelta(days=1)
    if not selected:
        raise RuntimeError("No archived satellite frames matched the requested dates and interval")
    return selected


def frame_args(args, timestamp):
    return SimpleNamespace(
        source=args.source,
        zoomLevel=args.zoom_level,
        colorMode=args.color_mode,
        timestamp=timestamp,
    )


def download_frame(args, timestamp):
    satellite_args = frame_args(args, timestamp)
    time_code = int(timestamp.strftime("%Y%m%d%H%M%S"))
    image = get_image(satellite_args, build_url(satellite_args, time_code))
    if image.size != (args.width, args.height):
        resized = image.resize((args.width, args.height), Image.Resampling.LANCZOS)
        image.close()
        image = resized
    return image


def save_frame(image, path):
    temporary = path.with_suffix(".png.part")
    try:
        image.save(temporary, format="PNG")
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def generate(args):
    args.output.mkdir(parents=True, exist_ok=True)
    frame_dir = args.output / "frames"
    frame_dir.mkdir(exist_ok=True)
    timestamps = select_timestamps(args)
    paths = []
    labels = []
    manifest = {
        "source": args.source,
        "color_mode": args.color_mode,
        "start": str(args.start),
        "end": str(args.end),
        "interval": args.interval,
        "downsample": args.downsample,
        "width": args.width,
        "height": args.height,
        "timestamps": [],
    }
    for index, timestamp in enumerate(timestamps, 1):
        stamp = timestamp.strftime("%Y%m%dT%H%M%SZ")
        path = frame_dir / f"{stamp}.png"
        if path.is_file():
            try:
                with Image.open(path) as cached:
                    cached.verify()
                with Image.open(path) as cached:
                    if cached.size != (args.width, args.height):
                        raise ValueError("wrong dimensions")
                print(f"[{index}/{len(timestamps)}] Reusing {stamp}", flush=True)
            except (OSError, SyntaxError, ValueError):
                path.unlink(missing_ok=True)
        if not path.is_file():
            print(f"[{index}/{len(timestamps)}] Downloading {stamp}", flush=True)
            image = download_frame(args, timestamp)
            try:
                save_frame(image, path)
            finally:
                image.close()
        paths.append(path)
        labels.append(timestamp.strftime("%Y-%m-%d %H:%M"))
        manifest["timestamps"].append(timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"))
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    output = args.output / f"timelapse.{args.format}"
    print(f"Encoding {output}", flush=True)
    encode_animation(paths, labels, output, args.fps, args.format)
    print(f"Saved {len(paths)} frames and {output}", flush=True)
    return output


if __name__ == "__main__":
    try:
        generate(parse_args())
    except (requests.RequestException, RuntimeError, OSError, ValueError) as error:
        raise SystemExit(str(error))
