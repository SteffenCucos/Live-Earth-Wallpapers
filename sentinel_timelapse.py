"""Build cumulative Sentinel-2 or Sentinel-3 coverage frames and a GIF or MP4 animation."""

import argparse
import calendar
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
from io import BytesIO
import json
import hashlib
import math
import os
from pathlib import Path
from types import SimpleNamespace
from fractions import Fraction
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw
import requests

from cities import CITY_COORDS
from sentinel impor bounding_box
import sentinel2
from utils import output_label, progress_add_total, progress_advance, progress_plan

ENDPOINT = "https://view.eumetsat.int/geoserver/wms"
LAYER = "copernicus:daily_sentinel3ab_olci_l1_rgb_fulres"


def parse_aspect_ratio(value):
    try:
        ratio = float(Fraction(value.replace(":", "/")))
        if not math.isfinite(ratio) or ratio <= 0:
            raise ValueError
        return ratio
    except (ValueError, ZeroDivisionError, OverflowError):
        raise argparse.ArgumentTypeError("Use a positive ratio such as 16:9 or 16/9") from None


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", "-s", choices=("sentinel", "sentinel-3", "sentinel-2"), default="sentinel-3")
    parser.add_argument("--aspect-ratio", type=parse_aspect_ratio,
                        help="Sentinel-2 with --span-km: width:height (default 16:9)")
    parser.add_argument("--max-cloud-cover", type=float, default=100,
                        help="Sentinel-2 maximum source tile cloud percentage (default 100)")
    region = parser.add_mutually_exclusive_group(required=True)
    region.add_argument("--city", help="City from cities.py (case-insensitive)")
    region.add_argument("--coords", nargs=2, type=float, metavar=("LAT", "LON"))
    region.add_argument("--bbox", nargs=4, type=float, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    parser.add_argument("--span-km", type=float, help="Full region width; Sentinel-2 computes about 10 m/pixel when supplied (Sentinel-3 default: 300 km)")
    parser.add_argument("--start", required=True, type=dt.date.fromisoformat, help="First UTC day, YYYY-MM-DD (inclusive)")
    parser.add_argument("--end", required=True, type=dt.date.fromisoformat, help="Last UTC day, YYYY-MM-DD (inclusive)")
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--increment", choices=("day", "week", "month"), default="day",
                        help="Frame step from --start; each frame adds that whole period's imagery (default: day)")
    parser.add_argument("--fps", type=float, default=2, help="Frames per second (default: 2)")
    parser.add_argument(
        "--workers", type=int,
        help="Concurrent downloads (default: 2 for Sentinel-2; CPU cores minus one for Sentinel-3)",
    )
    parser.add_argument("--tile-workers", type=int,
                        help="Sentinel-2 concurrent tile downloads per frame (default: 4)")
    parser.add_argument("--retries", type=int, choices=range(1, 4), default=3,
                        help="Maximum download attempts per day (1-3, default: 3)")
    parser.add_argument("--format", choices=("gif", "mp4"), default="gif")
    parser.add_argument("--output", type=Path, required=True, help="Output directory (existing daily downloads are reused)")
    args = parser.parse_args(argv)
    if args.source == "sentinel":
        args.source = "sentinel-3"
    if args.workers is None:
        args.workers = 2 if args.source == "sentinel-2" else max(1, (os.cpu_count() or 1) - 1)
    if not math.isfinite(args.max_cloud_cover) or not 0 <= args.max_cloud_cover <= 100:
        parser.error("--max-cloud-cover must be between 0 and 100")
    if args.source != "sentinel-2" and (args.aspect_ratio is not None or args.max_cloud_cover != 100):
        parser.error("--aspect-ratio and --max-cloud-cover require --source sentinel-2")
    if args.span_km is not None and (not math.isfinite(args.span_km) or not 0 < args.span_km <= 10000):
        parser.error("--span-km must be greater than 0 and at most 10000")
    if args.source == "sentinel-2" and args.bbox is not None and (args.span_km is not None or args.aspect_ratio is not None):
        parser.error("With Sentinel-2, --span-km/--aspect-ratio require --city or --coords, not --bbox")
    if args.retries < 1:
        parser.error("--retries must be at least 1")
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    if args.tile_workers is not None and (args.source != "sentinel-2" or args.tile_workers < 1):
        parser.error("--tile-workers must be at least 1 and requires --source sentinel-2")
    if args.start > args.end:
        parser.error("--start must be on or before --end")
    if args.end >= dt.datetime.now(dt.timezone.utc).date():
        parser.error("--end must be before today so every requested UTC day is complete")
    if not math.isfinite(args.fps) or not 0.1 <= args.fps <= 50:
        parser.error("--fps must be between 0.1 and 50")
    if args.city is not None:
        names = {name.casefold(): name for name in CITY_COORDS}
        name = names.get(args.city.strip().casefold())
        if name is None:
            parser.error("Unknown city. Available cities: " + ", ".join(CITY_COORDS))
        args.city = name
        args.coords = CITY_COORDS[name]
    if args.source == "sentinel-2":
        lat, lon = args.coords if args.coords is not None else (0, 0)
        region_args = SimpleNamespace(latitude=lat, longitude=lon, width=args.width,
            height=args.height, span_km=args.span_km, aspect_ratio=args.aspect_ratio, zoomLevel=3)
        try:
            calculated_bbox, (args.width, args.height) = sentinel2.request_region(region_args)
        except ValueError as error:
            parser.error(str(error))
        if args.coords is not None:
            args.bbox = calculated_bbox
    else:
        args.width = args.width if args.width is not None else 960
        args.height = args.height if args.height is not None else 540
        args.span_km = args.span_km if args.span_km is not None else 300
    if args.width < 32 or args.height < 32:
        parser.error("Output dimensions must be at least 32; adjust span or dimensions")
    if args.format == "mp4" and (args.width % 2 or args.height % 2):
        parser.error("MP4 requires even width and height; adjust span/aspect ratio or use --format gif")
    if args.coords is not None and args.source != "sentinel-2":
        lat, lon = args.coords
        if not (-90 < lat < 90 and -180 <= lon <= 180):
            parser.error("Coordinates must be a latitude between -90 and 90 and longitude between -180 and 180")
        # bounding_box takes distances from the centre to each edge.
        south, west, north, east = map(float, bounding_box(
            lat, lon, args.span_km / 2,
            args.span_km * args.height / args.width / 2,
        ).split(","))
        args.bbox = (west, south, east, north)
    west, south, east, north = args.bbox
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        parser.error("Invalid bounding box; regions crossing the antimeridian are not supported")
    if args.source == "sentinel-2" and not (-80 <= south < north <= 84):
        parser.error("Sentinel-2 region must be within 80 degrees S to 84 degrees N")
    return args


def add_months(day, months):
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    return dt.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def increment_periods(start, end, increment):
    """Return inclusive (first, last) UTC days for each frame, stepping from start."""
    periods = []
    first = start
    while first <= end:
        # Step from start each time so month ends do not drift (Jan 31, Feb 28, Mar 31).
        step = len(periods) + 1
        if increment == "month":
            following = add_months(start, step)
        else:
            following = start + dt.timedelta(days=step * (7 if increment == "week" else 1))
        periods.append((first, min(following - dt.timedelta(days=1), end)))
        first = following
    return periods


def period_key(first, last):
    return str(first) if first == last else f"{first}_{last}"


def period_label(first, last):
    return f"{first} UTC" if first == last else f"{first} to {last} UTC"


def request_params(args, day, last=None):
    if args.source == "sentinel-2":
        return {"bbox": list(args.bbox), "size": [args.width, args.height],
                "interval": {"from": f"{day}T00:00:00.000Z", "to": f"{last or day}T23:59:59.999Z"},
                "max_cloud_cover": args.max_cloud_cover}
    # Sentinel-3 requests are always single days: the WMS answers a multi-day
    # TIME range with only its first day's granule.
    west, south, east, north = args.bbox
    return {
        "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap",
        "FORMAT": "image/png", "TRANSPARENT": "true", "LAYERS": LAYER,
        "STYLES": "", "WIDTH": args.width, "HEIGHT": args.height,
        "CRS": "EPSG:4326", "BBOX": f"{south},{west},{north},{east}",
        # A bounded UTC interval includes that day's coverage, not a nearest
        # snapshot at midnight which can select imagery from an adjacent day.
        "TIME": f"{day}T00:00:00.000Z/{day}T23:59:59.999Z",
    }


def request_url(args, day):
    if args.source == "sentinel-2":
        return sentinel2.PROCESS_URL
    return requests.Request("GET", ENDPOINT, params=request_params(args, day)).prepare().url


class DownloadError(RuntimeError):
    """A day is unavailable after bounded download retries."""


def _tile_request_params(params, size, tile_size=3000):
    """Yield WMS parameters for tiles covering a Sentinel-3 request."""
    width, height = size
    if width <= tile_size and height <= tile_size:
        yield dict(params), (0, 0), size
        return

    south, west, north, east = (float(value) for value in params["BBOX"].split(","))
    columns = (width + tile_size - 1) // tile_size
    rows = (height + tile_size - 1) // tile_size
    for row in range(rows):
        y0 = row * tile_size
        y1 = min(height, y0 + tile_size)
        # Raster row zero is the northern edge of the WMS image.
        tile_south = north - (north - south) * y1 / height
        tile_north = north - (north - south) * y0 / height
        for column in range(columns):
            x0 = column * tile_size
            x1 = min(width, x0 + tile_size)
            tile_west = west + (east - west) * x0 / width
            tile_east = west + (east - west) * x1 / width
            tile_params = dict(params)
            tile_params["WIDTH"] = x1 - x0
            tile_params["HEIGHT"] = y1 - y0
            tile_params["BBOX"] = f"{tile_south},{tile_west},{tile_north},{tile_east}"
            yield tile_params, (x0, y0), (x1 - x0, y1 - y0)


def _download_wms_tile(session, params, size, attempts=3):
    day = params["TIME"][:10]
    for attempt in range(1, attempts + 1):
        try:
            response = session.get(ENDPOINT, params=params, timeout=(15, 120))
            response.raise_for_status()
            if "image/png" not in response.headers.get("Content-Type", "").lower():
                raise RuntimeError("WMS did not return PNG: " + response.text[:500])
            # Verify PNG integrity, then reopen to fully decode before caching.
            with Image.open(BytesIO(response.content)) as source:
                if source.format != "PNG":
                    raise RuntimeError("WMS response is not a PNG")
                source.verify()
            with Image.open(BytesIO(response.content)) as source:
                source.load()
                if source.size != size:
                    raise RuntimeError(f"Unexpected image size: {source.size}")
                return source.convert("RGBA"), response.url
        except (requests.RequestException, OSError, RuntimeError, SyntaxError, ValueError) as error:
            if attempt == attempts:
                raise DownloadError(
                    f"Download failed for {day} UTC after {attempts} attempts: {error}. "
                    "Rerun with the same --output directory to reuse completed downloads."
                ) from error
            delay = min(30, 2 ** attempt)
            print(f"Retrying {day} UTC: attempt {attempt}/{attempts} failed "
                  f"({error}); waiting {delay}s", flush=True)
            time.sleep(delay)


def download_day(session, params, size, attempts=3):
    """Download and stitch a Sentinel-3 day, splitting requests above 3000 px."""
    tiles = list(_tile_request_params(params, size))
    progress_add_total(len(tiles))
    if len(tiles) == 1:
        tile_params, _position, tile_size = tiles[0]
        result = _download_wms_tile(session, tile_params, tile_size, attempts)
        progress_advance()
        return result

    stitched = Image.new("RGBA", size, (0, 0, 0, 0))
    first_url = None
    try:
        for tile_params, position, tile_size in tiles:
            print(
                f"Downloading tile {tile_size[0]}x{tile_size[1]} at {position} "
                f"for {tile_params['TIME'][:10]} UTC",
                flush=True,
            )
            image, url = _download_wms_tile(session, tile_params, tile_size, attempts)
            if first_url is None:
                first_url = url
            stitched.paste(image, position, image)
            image.close()
            progress_advance()
    except Exception:
        stitched.close()
        raise
    return stitched, first_url


def download_to_file(args, day, daily_dir, force=False, last=None):
    name = period_key(day, last or day)
    path = daily_dir / f"{name}.png"
    params = request_params(args, day, last)
    if path.is_file() and not force:
        try:
            with Image.open(path) as cached:
                cached.verify()
            with Image.open(path) as cached:
                cached.load()
                if cached.format != "PNG" or cached.size != (args.width, args.height):
                    raise ValueError("Wrong format or dimensions")
                empty = cached.convert("RGBA").getchannel("A").getbbox() is None
            url = request_url(args, day)
            print(f"Skipping {name} UTC: daily PNG already saved", flush=True)
            progress_advance(getattr(args, "_tiles_per_day", 1))
            return path, url, empty
        except (OSError, ValueError, SyntaxError):
            print(f"Retrying {name} UTC: cached PNG is invalid", flush=True)
    if args.source == "sentinel-2":
        try:
            daily = sentinel2.fetch_rgba(
                params["bbox"], tuple(params["size"]), params["interval"],
                params["max_cloud_cover"], attempts=args.retries, provider=args._token_provider,
                workers=args.tile_workers,
            )
        except sentinel2.AuthenticationError:
            raise
        except RuntimeError as error:
            raise DownloadError(f"Sentinel-2 download failed for {name} UTC: {error}") from error
        url = request_url(args, day)
    else:
        # Each task owns its session; requests.Session is not shared between threads.
        with requests.Session() as session:
            daily, url = download_day(
                session, params, (args.width, args.height), attempts=args.retries
            )
    try:
        temporary = path.with_suffix(".png.part")
        daily.save(temporary, format="PNG")
        temporary.replace(path)
        empty = daily.getchannel("A").getbbox() is None
    finally:
        daily.close()
    print(f"Downloaded {name} UTC", flush=True)
    # Keep decoded images out of queued results, especially for long 4K runs.
    return path, url, empty


def animation_frame(path, label):
    with Image.open(path) as source:
        rgba = source.convert("RGBA")
        frame = Image.new("RGB", rgba.size, "black")
        frame.paste(rgba, mask=rgba.getchannel("A"))
    draw = ImageDraw.Draw(frame)
    draw.rectangle((0, 0, min(frame.width, 220), 22), fill="black")
    draw.text((6, 5), label, fill="white")
    return frame


def encode_animation(paths, labels, output, fps, format):
    if format == "gif":
        frames = []
        for path, label in zip(paths, labels):
            frames.append(animation_frame(path, label).quantize(colors=256))
            progress_advance()
        try:
            frames[0].save(output, save_all=True, append_images=frames[1:],
                           duration=round(1000 / fps), loop=0, disposal=2, optimize=False)
        finally:
            for frame in frames:
                frame.close()
    else:
        with Image.open(paths[0]) as first:
            size = first.size
        writer = cv2.VideoWriter(str(output), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
        try:
            if not writer.isOpened():
                raise RuntimeError("MP4 encoder unavailable; PNG frames are saved. Try --format gif.")
            for path, label in zip(paths, labels):
                frame = animation_frame(path, label)
                writer.write(cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR))
                frame.close()
                progress_advance()
        finally:
            writer.release()



def write_manifest(path, manifest):
    temporary = path.with_suffix(".json.part")
    temporary.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    temporary.replace(path)



def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_frame(path, size):
    with Image.open(path) as frame:
        if frame.format != "PNG" or frame.size != size or frame.mode != "RGBA":
            raise ValueError("Invalid frame format or dimensions")
        frame.verify()
    with Image.open(path) as frame:
        return frame.convert("RGBA")


def save_frame(frame, path):
    temporary = path.with_suffix(".png.part")
    for attempt in range(1, 4):
        try:
            frame.save(temporary, format="PNG")
            with Image.open(temporary) as check:
                check.verify()
            temporary.replace(path)
            return
        except (OSError, SyntaxError, ValueError) as error:
            if attempt == 3:
                raise RuntimeError(f"Frame {path} failed after 3 attempts: {error}") from error
            print(f"Retrying frame {path.name}: attempt {attempt}/3 failed ({error})", flush=True)
            time.sleep(2 ** attempt)


def generate(args):
    if args.output.exists() and not args.output.is_dir():
        raise ValueError("--output must be a directory")
    manifest_path = args.output / "manifest.json"
    identity = {"layer": "sentinel-2-l2a" if args.source == "sentinel-2" else LAYER, "bbox_west_south_east_north": list(args.bbox),
                "width": args.width, "height": args.height}
    if args.source == "sentinel-2":
        identity.update({"source": args.source, "endpoint": sentinel2.PROCESS_URL,
                         "max_cloud_cover": args.max_cloud_cover,
                         "evalscript": sentinel2.EVALSCRIPT, "mosaicking_order": "leastCC",
                         "time_mode": "single-UTC-day"})
        args._token_provider = sentinel2.TokenProvider()
    previous = {}
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(previous, dict) or any(previous.get(key) != value for key, value in identity.items()):
            raise ValueError("Output directory belongs to a different region, layer, or resolution; choose another --output path")
    elif (args.output / "daily").is_dir() and any((args.output / "daily").glob("*.png")):
        if args.source == "sentinel-2":
            raise ValueError("Existing daily files have no manifest; use a new --output directory for Sentinel-2")
        print("Existing daily files have no manifest; assuming they belong to the requested region. Dimensions will be checked.", flush=True)
    daily_dir = args.output / "daily"
    frames_dir = args.output / "frames"
    daily_dir.mkdir(parents=True, exist_ok=True)
    frames_dir.mkdir(exist_ok=True)
    periods = increment_periods(args.start, args.end, args.increment)
    if args.source == "sentinel-2":
        # Each frame is one least-cloudy mosaic of its whole period.
        windows = periods
    else:
        # The WMS cannot mosaic a TIME range, so every day is downloaded and
        # composited; a frame is saved on each period's last day.
        windows = [(first + dt.timedelta(days=i),) * 2
                   for first, last in periods for i in range((last - first).days + 1)]
    period_by_last = {last: (first, last) for first, last in periods}
    count = len(windows)
    requested = [True] * count
    saved = [(daily_dir / f"{period_key(first, last)}.png").is_file() for first, last in windows]
    if args.source == "sentinel-2" and not all(saved):
        # Process requests are charged in full even when no scene exists, so
        # ask the catalog first. Windows downloaded by earlier runs are still read.
        scene_dates = sentinel2.acquisition_dates(
            args.bbox, args.start, args.end, args.max_cloud_cover, args._token_provider)
        has_scene = [any(first <= date <= last for date in scene_dates) for first, last in windows]
        requested = [scene or is_saved for scene, is_saved in zip(has_scene, saved)]
        print(f"Catalog: {sum(has_scene)} of {count} time windows have a Sentinel-2 scene with "
              f"cloud cover <= {args.max_cloud_cover:g}%; the rest are skipped unless already downloaded",
              flush=True)
    tile_size = sentinel2.TILE_SIZE if args.source == "sentinel-2" else 3000
    args._tiles_per_day = math.ceil(args.width / tile_size) * math.ceil(args.height / tile_size)
    # Each download is its tiles; each period adds one encoded frame.
    progress_plan(sum(requested) * args._tiles_per_day + len(periods))
    cumulative = Image.new("RGBA", (args.width, args.height), (0, 0, 0, 0))
    paths = []
    labels = []
    previous_days = {period_key(entry["date"], entry.get("end", entry["date"])): entry
                     for entry in previous.get("days", [])}
    rebuild_remaining = previous.get("start") != str(args.start)
    newest_daily_mtime = 0
    frame_key = hashlib.sha256(json.dumps({**identity, "start": str(args.start)}, sort_keys=True).encode()).hexdigest()
    manifest = {**identity, "fps": args.fps, "increment": args.increment, "format": args.format,
                "output": output_label(args.output),
                "start": str(args.start), "end": str(args.end), "days": []}
    workers = max(1, min(args.workers, sum(requested)))
    manifest["workers"] = workers
    # Persist the request identity before any downloads, even if day one fails.
    write_manifest(manifest_path, manifest)
    print(f"Checking/downloading {sum(requested)} time windows for {len(periods)} frames "
          f"with {workers} workers", flush=True)
    executor = ThreadPoolExecutor(max_workers=workers)
    try:
        futures = [executor.submit(download_to_file, args, day, daily_dir, last=last) if wanted else None
                   for (day, last), wanted in zip(windows, requested)]
        # Futures may finish in any order; consume strictly oldest to newest.
        for index, ((day, last), future) in enumerate(zip(windows, futures), 1):
            name = period_key(day, last)
            day_error = None
            decoded = None
            daily_digest = "unavailable"
            if future is None:
                # No catalog scene: nothing was requested, so the frame carries forward.
                url, empty = None, True
            else:
                url = request_url(args, day)
                try:
                    daily_path, url, empty = future.result()
                    for read_attempt in range(2):
                        try:
                            with Image.open(daily_path) as daily:
                                decoded = daily.convert("RGBA")
                            break
                        except (OSError, SyntaxError, ValueError) as error:
                            if read_attempt == 1:
                                raise DownloadError(f"Cannot read daily PNG for {name} UTC at {daily_path}: {error}") from error
                            print(f"Retrying {name} UTC: saved PNG could not be read ({error})", flush=True)
                            daily_path, url, empty = download_to_file(args, day, daily_dir, force=True, last=last)
                    daily_digest = file_digest(daily_path)
                    newest_daily_mtime = max(newest_daily_mtime, daily_path.stat().st_mtime_ns)
                except DownloadError as error:
                    day_error = str(error)
                    empty = None
                    print(f"Skipping unavailable {name} UTC: {error}", flush=True)
                    # Keep a frame for this date, but never cache a fake daily PNG.
                    # Missing downloads can be retried on a later invocation.
            # Only a period's last window saves a frame; earlier days fold into it.
            period = period_by_last.get(last)
            path = frames_dir / f"{period_key(*period)}.png" if period else None
            status = "no-scene" if future is None else "skipped" if day_error else "available"
            frame_key = hashlib.sha256(f"{frame_key}|{name}|{daily_digest}".encode()).hexdigest()
            prior = previous_days.get(name, {})
            reusable = False
            if path is not None and not rebuild_remaining and path.is_file():
                if "frame_key" in prior:
                    reusable = prior["frame_key"] == frame_key
                elif prior:
                    # Compatibility with frames produced before content hashes.
                    old_status = prior.get("status", "available")
                    reusable = old_status == status and newest_daily_mtime <= path.stat().st_mtime_ns
            try:
                if reusable:
                    try:
                        cached_frame = load_frame(path, cumulative.size)
                        cumulative.close()
                        cumulative = cached_frame
                        print(f"[{index}/{count}] Skipping frame {period_label(*period)}: already saved", flush=True)
                    except (OSError, SyntaxError, ValueError) as error:
                        print(f"Rebuilding frame {period_label(*period)}: {error}", flush=True)
                        reusable = False
                if not reusable:
                    print(f"[{index}/{count}] Compositing {name} UTC", flush=True)
                    if decoded is not None:
                        updated = Image.alpha_composite(cumulative, decoded)
                        cumulative.close()
                        cumulative = updated
                    if path is not None:
                        rebuild_remaining = True
                        save_frame(cumulative, path)
            finally:
                if decoded is not None:
                    decoded.close()
            if path is not None:
                paths.append(path)
                labels.append(period_label(*period))
            manifest["days"].append({"date": str(day), "url": url, "empty": empty,
                                     "status": status, "error": day_error, "frame_key": frame_key})
            if last != day:
                manifest["days"][-1]["end"] = str(last)
            if args.source == "sentinel-2" and future is not None:
                manifest["days"][-1]["request"] = request_params(args, day, last)
            write_manifest(manifest_path, manifest)
            if empty:
                print("  No coverage: carrying the previous frame forward", flush=True)
    finally:
        # On failure cancel queued requests; allow active tasks to close safely.
        executor.shutdown(wait=True, cancel_futures=True)
    output = args.output / f"coverage.{args.format}"
    print(f"Encoding {output}", flush=True)
    encode_animation(paths, labels, output, args.fps, args.format)
    skipped = sum(entry["status"] == "skipped" for entry in manifest["days"])
    print(f"Saved {len(paths)} cumulative frames and {output}; "
          f"{sum(requested) - skipped} downloads available, {skipped} skipped, "
          f"{count - sum(requested)} without a catalog scene")
    return output


if __name__ == "__main__":
    try:
        generate(parse_args())
    except (ValueError, RuntimeError, requests.RequestException, OSError) as error:
        raise SystemExit(str(error))
