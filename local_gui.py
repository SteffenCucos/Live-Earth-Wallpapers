"""Run a local browser GUI for generated Earth imagery and the project CLIs.

Start with ``python local_gui.py`` and open http://127.0.0.1:8765/.
The server binds to loopback only, serves files from this repository, and runs
the existing command line programs as subprocesses so their output is streamed
unchanged to the browser.
"""

from __future__ import annotations

import base64
import datetime as dt
from io import BytesIO
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PIL import Image
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlparse

from cities import CITY_COORDS
from full_disks import FULL_DISK_PROFILES
import room_preview
import skyview


ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 8765
GUI_FILE = ROOT / "gui" / "index.html"
IGNORED_DIRS = {".git", ".venv", ".codex", ".agents", "__pycache__"}
ARTIFACT_EXTENSIONS = {
    ".gif", ".jpeg", ".jpg", ".mp4", ".png", ".webp", ".tif", ".tiff",
}
GUI_OUTPUT_ROOTS = (ROOT / "gui_outputs" / "image", ROOT / "gui_outputs" / "timelapse")
THUMBNAIL_SUFFIX = ".thumbnail.jpg"
THUMBNAIL_SIZE = (480, 270)
PROGRESS_PATTERN = re.compile(r"@@PROGRESS (\d+) (\d+)")
WALL_ART_SUFFIX = ".wallart.jpg"
# Long side of the copy the browser draws in the "Preview on wall" popup: more than
# the print ever covers on its 3000-pixel canvas.
WALL_ART_SIZE = 3000
WALL_ART_EXTENSIONS = {".jpeg", ".jpg", ".png", ".webp", ".tif", ".tiff"}
WALL_ART_LOCK = threading.Lock()

TOOLS = {
    "image": {
        "label": "Single image",
        "script": "changeBackground.py",
        "defaults": {
            "source": "sentinel-2", "zoom_level": "3", "downsample": "1", "color_mode": "", "location_mode": "coords", "latitude": "31.422", "longitude": "34.366",
            "span_km": "38.4", "aspect_ratio": "16:9", "width": "3840",
            "height": "2160", "lookback_days": "30", "max_cloud_cover": "20",
            "saturation": "1", "brightness": "1", "directory": "gui_outputs/image",
            "target": skyview.DEFAULT_TARGET, "fov": str(skyview.DEFAULT_FOV),
        },
    },
    "timelapse": {
        "label": "Timelapse",
        "script": "sentinel_timelapse.py",
        "defaults": {
            "source": "sentinel-2", "location_mode": "coords", "latitude": "31.422",
            "longitude": "34.366", "span_km": "38.4", "aspect_ratio": "16:9",
            "start": "2026-01-01", "end": "2026-01-07", "increment": "day", "width": "3840",
            "height": "2160", "fps": "2", "workers": "2", "retries": "3",
            "max_cloud_cover": "100", "interval": "1h", "color_mode": "natural_color", "downsample": "1", "workers": "2", "tile_workers": "8", "format": "mp4", "output": "gui_outputs/timelapse",
        },
    },
}


class Job:
    def __init__(self, job_id: str, tool: str, command: list[str], options: dict):
        self.id = job_id
        self.tool = tool
        self.command = command
        self.options = dict(options)
        self.started = dt.datetime.now(dt.timezone.utc).isoformat()
        self.finished: str | None = None
        self.status = "starting"
        self.returncode: int | None = None
        self.progress: tuple[int, int] | None = None
        self.lines: list[str] = []
        self.condition = threading.Condition()
        self.process: subprocess.Popen[str] | None = None

    def log(self, line: str) -> None:
        with self.condition:
            self.lines.append(line.rstrip("\r\n"))
            self.lines = self.lines[-5000:]
            self.condition.notify_all()

    def as_dict(self) -> dict:
        result = {
            "id": self.id, "tool": self.tool, "command": self.command,
            "started": self.started, "finished": self.finished, "status": self.status,
            "returncode": self.returncode, "lines": self.lines[-500:],
            "progress": {"done": self.progress[0], "total": self.progress[1]} if self.progress else None,
        }
        if self.status == "failed":
            result["settings"] = {"tool": self.tool, "options": self.options}
        return result


JOBS: dict[str, Job] = {}
JOBS_LOCK = threading.Lock()


def safe_path(value: str, default: str) -> Path:
    """Resolve a user output path while keeping it inside the repository."""
    candidate = (value or default).strip()
    path = Path(candidate)
    if path.is_absolute():
        resolved = path.resolve()
    else:
        resolved = (ROOT / path).resolve()
    try:
        resolved.relative_to(ROOT)
    except ValueError:
        raise ValueError("Output paths must stay inside the project folder") from None
    return resolved


def value(options: dict, key: str) -> str:
    return str(options.get(key, "") or "").strip()


def add_arg(args: list[str], flag: str, raw: str) -> None:
    if raw:
        args.extend((flag, raw))


def parse_bbox(options: dict) -> tuple[float, float, float, float] | None:
    raw = [value(options, key) for key in ("west", "south", "east", "north")]
    if not any(raw):
        return None
    if not all(raw):
        raise ValueError("Provide west, south, east, and north for a bounding box")
    try:
        west, south, east, north = map(float, raw)
    except ValueError:
        raise ValueError("Bounding-box coordinates must be numbers") from None
    if not all(math.isfinite(item) for item in (west, south, east, north)):
        raise ValueError("Bounding-box coordinates must be finite")
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("Invalid bounding box; west must be less than east and south less than north")
    return west, south, east, north


def derive_resolution(options: dict, source: str, bbox: tuple[float, float, float, float] | None = None, tool: str = "image") -> tuple[int, int, str]:
    """Derive native dimensions and aspect from span or an exact bbox."""
    if source == "skyview":
        try:
            fov = float(value(options, "fov") or skyview.DEFAULT_FOV)
        except ValueError:
            raise ValueError("Field of view must be a number") from None
        width_px, height_px = skyview.request_size(SimpleNamespace(
            colorMode=value(options, "color_mode") or None, fov=fov, width=None, height=None, aspect_ratio=None))
        return width_px, height_px, "16:9"
    if source not in {"sentinel-2", "sentinel-3"}:
        profile = FULL_DISK_PROFILES.get(source)
        if profile:
            raw_factor = value(options, "downsample") or "1"
            try:
                factor = int(raw_factor)
            except ValueError:
                raise ValueError("Downsample factor must be a whole number") from None
            if factor not in {1, 2, 4, 8, 16, 32}:
                raise ValueError("Downsample factor must be 1, 2, 4, 8, 16, or 32")
            return (
                max(32, round(profile["native_width"] / factor)),
                max(32, round(profile["native_height"] / factor)),
                "",
            )
        try:
            width_px = int(value(options, "width") or 1920)
            height_px = int(value(options, "height") or 1080)
        except ValueError:
            raise ValueError("Width and height must be whole numbers") from None
        return max(1, width_px), max(1, height_px), ""
    pixel_km = 0.01 if source == "sentinel-2" else 0.3
    if bbox is not None:
        west, south, east, north = bbox
        center_lat = (south + north) / 2
        width_km = (east - west) * 111.32 * math.cos(math.radians(center_lat))
        height_km = (north - south) * 111.32
        width_px = max(1, round(width_km / pixel_km))
        height_px = max(1, round(height_km / pixel_km))
        aspect = f"{width_px / height_px:.6f}"
    else:
        default_span = "38.4" if source == "sentinel-2" else "300"
        raw_span = value(options, "span_km") or default_span
        try:
            span_km = float(raw_span)
        except ValueError:
            raise ValueError("Span must be a number") from None
        if not math.isfinite(span_km) or span_km <= 0:
            raise ValueError("Span must be greater than zero")
        width_px = max(1, round(span_km / pixel_km))
        height_px = max(1, round(width_px / (16 / 9)))
        aspect = "16:9"
    if tool == "timelapse":
        width_px = max(32, width_px)
        height_px = max(32, height_px)
        if value(options, "format") == "mp4":
            width_px -= width_px % 2
            height_px -= height_px % 2
    return width_px, height_px, aspect


def build_command(tool: str, options: dict) -> list[str]:
    if tool not in TOOLS:
        raise ValueError("Unknown tool")
    if not isinstance(options, dict):
        raise ValueError("options must be an object")

    if tool == "image":
        source = value(options, "source") or "sentinel-2"
        allowed_sources = {"goes-18", "goes-19", "himawari", "meteosat-9", "meteosat-11", "sentinel-2", "sentinel-3", "sdo", "skyview"}
        if source not in allowed_sources:
            raise ValueError("Unknown image source")
        args = [sys.executable, "-u", TOOLS[tool]["script"], "--source", source]
        bbox = None
        location_mode = value(options, "location_mode")
        if source in {"sentinel-2", "sentinel-3"}:
            if location_mode not in {"", "coords", "city", "bbox"}:
                raise ValueError("Unknown location mode")
            if location_mode in {"", "bbox"}:
                bbox = parse_bbox(options)
                if location_mode == "bbox" and bbox is None:
                    raise ValueError("Provide west, south, east, and north for a bounding box")
            city = value(options, "city")
            lat, lon = value(options, "latitude"), value(options, "longitude")
            if bbox:
                west, south, east, north = bbox
                if source == "sentinel-3":
                    args.extend(["--bbox", f"{west:.8f}", f"{south:.8f}", f"{east:.8f}", f"{north:.8f}"])
                else:
                    lat, lon = (south + north) / 2, (west + east) / 2
                    add_arg(args, "--latitude", f"{lat:.8f}")
                    add_arg(args, "--longitude", f"{lon:.8f}")
            elif (location_mode == "city") or (not location_mode and city):
                if city.casefold() not in {name.casefold() for name in CITY_COORDS}:
                    raise ValueError("Unknown city")
                add_arg(args, "--city", city)
            elif lat and lon:
                add_arg(args, "--latitude", lat)
                add_arg(args, "--longitude", lon)
            else:
                raise ValueError("Provide a city or both latitude and longitude")
        width, height, aspect = derive_resolution(options, source, bbox)
        if source == "skyview":
            add_arg(args, "--target", value(options, "target") or skyview.DEFAULT_TARGET)
            add_arg(args, "--fov", value(options, "fov") or str(skyview.DEFAULT_FOV))
        if source == "sentinel-2":
            add_arg(args, "--span-km", f"{width * 0.01:.6f}")
            add_arg(args, "--aspect-ratio", aspect)
            for key, flag in (("lookback_days", "--lookback-days"),
                              ("max_cloud_cover", "--max-cloud-cover")):
                add_arg(args, flag, value(options, key))
        profile = FULL_DISK_PROFILES.get(source)
        if profile:
            factor = int(value(options, "downsample") or "1")
            zoom = str(max(0, profile["max_zoom"] - int(math.log2(factor))))
        elif source == "skyview":
            zoom = ""
        else:
            zoom = value(options, "zoom_level") or ("0" if source == "sentinel-3" else "")
        add_arg(args, "--zoomLevel", zoom)
        add_arg(args, "--colorMode", value(options, "color_mode"))
        if source in {"sentinel-2", "sentinel-3"}:
            add_arg(args, "--date", value(options, "date"))
        add_arg(args, "--width", str(width))
        add_arg(args, "--height", str(height))
        directory = safe_path(value(options, "directory"), "gui_outputs/image")
        directory.mkdir(parents=True, exist_ok=True)
        add_arg(args, "--directory", str(directory))
        add_arg(args, "--outFile", value(options, "out_file"))
        add_arg(args, "--bgProgram", value(options, "bg_program"))
        return args

    source = value(options, "source") or "sentinel-2"
    full_disk_sources = set(FULL_DISK_PROFILES)
    if source in full_disk_sources:
        args = [sys.executable, "-u", "full_disk_timelapse.py", "--source", source]
        for key, flag in (("start", "--start"), ("end", "--end"),
                          ("interval", "--interval"), ("color_mode", "--color-mode"),
                          ("downsample", "--downsample"), ("fps", "--fps"),
                          ("workers", "--workers"),
                          ("tile_workers", "--tile-workers"),
                          ("format", "--format")):
            add_arg(args, flag, value(options, key))
        output = safe_path(value(options, "output"), "gui_outputs/timelapse")
        output.mkdir(parents=True, exist_ok=True)
        add_arg(args, "--output", str(output))
        return args
    if source not in {"sentinel-2", "sentinel-3", "sentinel"}:
        raise ValueError("Unknown timelapse source")
    if source == "sentinel":
        source = "sentinel-3"
    args = [sys.executable, "-u", TOOLS[tool]["script"], "--source", source]
    mode = value(options, "location_mode") or "coords"
    bbox = None
    if mode == "city":
        city = value(options, "city")
        if city.casefold() not in {name.casefold() for name in CITY_COORDS}:
            raise ValueError("Unknown city")
        add_arg(args, "--city", city)
    elif mode == "bbox":
        bbox = parse_bbox(options)
        if bbox is None:
            raise ValueError("Provide west, south, east, and north for a bounding box")
        args.extend(["--bbox", *(f"{item:.8f}" for item in bbox)])
    else:
        lat, lon = value(options, "latitude"), value(options, "longitude")
        if not lat or not lon:
            raise ValueError("Provide both latitude and longitude")
        args.extend(["--coords", lat, lon])
    width, height, aspect = derive_resolution(options, source, bbox, tool="timelapse")
    if bbox is None:
        add_arg(args, "--span-km", value(options, "span_km") or ("38.4" if source == "sentinel-2" else "300"))
        if source == "sentinel-2":
            add_arg(args, "--aspect-ratio", aspect)
    for key, flag in (("start", "--start"), ("end", "--end"),
                      ("increment", "--increment"),
                      ("fps", "--fps"), ("workers", "--workers"),
                      ("retries", "--retries"), ("format", "--format")):
        add_arg(args, flag, value(options, key))
    add_arg(args, "--width", str(width))
    add_arg(args, "--height", str(height))
    if source == "sentinel-2":
        add_arg(args, "--max-cloud-cover", value(options, "max_cloud_cover"))
    output = safe_path(value(options, "output"), "gui_outputs/timelapse")
    output.mkdir(parents=True, exist_ok=True)
    add_arg(args, "--output", str(output))
    return args

def command_path(command: list[str], flag: str) -> Path | None:
    try:
        return Path(command[command.index(flag) + 1])
    except (ValueError, IndexError):
        return None


def job_output_folder(tool: str, command: list[str]) -> Path | None:
    """Where a job writes: an image job's --directory, a timelapse's --output."""
    folder = command_path(command, "--directory" if tool == "image" else "--output")
    return folder.resolve() if folder else None


def job_output_path(job: Job) -> Path | None:
    if job.tool == "image":
        directory = command_path(job.command, "--directory")
        return directory / "backgroundImage.png" if directory else None
    output = command_path(job.command, "--output")
    format_name = command_path(job.command, "--format")
    stem = "timelapse" if "full_disk_timelapse.py" in job.command else "coverage"
    return output / f"{stem}.{format_name}" if output and format_name else None


def job_metadata_path(job: Job) -> Path | None:
    image = job_output_path(job)
    return image.with_suffix(image.suffix + ".json") if image else None


def write_job_metadata(job: Job) -> Path | None:
    if job.tool != "image":
        return None
    image = job_output_path(job)
    metadata_path = job_metadata_path(job)
    if image is None or metadata_path is None or not image.is_file():
        return None
    metadata = {
        "schema_version": 1,
        "tool": job.tool,
        "options": job.options,
        "command": job.command,
        "image": image.name,
        "created": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    temporary = metadata_path.with_suffix(metadata_path.suffix + ".part")
    try:
        temporary.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        temporary.replace(metadata_path)
    finally:
        temporary.unlink(missing_ok=True)
    return metadata_path


def thumbnail_path(source: Path) -> Path:
    return source.with_name(source.stem + THUMBNAIL_SUFFIX)


def create_thumbnail(source: Path) -> Path:
    """Create a small JPEG thumbnail for a completed image or animation."""
    destination = thumbnail_path(source)
    image = None
    if source.suffix.lower() == ".mp4":
        import cv2

        capture = cv2.VideoCapture(str(source))
        try:
            success, frame = capture.read()
        finally:
            capture.release()
        if not success:
            raise RuntimeError("could not read the first video frame")
        image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    else:
        with Image.open(source) as original:
            original.seek(0)
            image = original.convert("RGB")

    try:
        image.thumbnail(THUMBNAIL_SIZE, Image.Resampling.LANCZOS)
        image.save(destination, format="JPEG", quality=82, optimize=True)
    finally:
        image.close()
    return destination


def wall_art_path(source: Path) -> Path:
    return source.with_name(source.stem + WALL_ART_SUFFIX)


def wall_art(relative: str) -> dict:
    """Return where to load a browser-sized copy of a project image, and the image's full size.

    The copy is saved beside the image, like its thumbnail, so only the first preview
    of a render waits for it to be decoded; it is remade when the image changes.
    """
    try:
        source = (ROOT / relative).resolve()
        source.relative_to(ROOT)
    except (OSError, ValueError):
        raise FileNotFoundError(relative) from None
    if source.suffix.lower() not in WALL_ART_EXTENSIONS or not source.is_file():
        raise FileNotFoundError(relative)
    copy = wall_art_path(source)
    with WALL_ART_LOCK:
        if not copy.is_file() or copy.stat().st_mtime_ns < source.stat().st_mtime_ns:
            art, _ = room_preview.load_art(source, WALL_ART_SIZE)
            temporary = copy.with_name(copy.name + ".part")
            try:
                art.save(temporary, format="JPEG", quality=92)
                temporary.replace(copy)
            finally:
                temporary.unlink(missing_ok=True)
                art.close()
    with Image.open(source) as image:
        width, height = image.size
    # The version changes the address when the copy is remade, so browsers don't reuse a stale one.
    url = "/files/" + copy.relative_to(ROOT).as_posix() + f"?v={copy.stat().st_mtime_ns}"
    return {"url": url, "width": width, "height": height}


def create_job_thumbnail(job: Job) -> None:
    source = job_output_path(job)
    if source is None or not source.is_file():
        raise FileNotFoundError(f"completed output not found: {source}")
    destination = create_thumbnail(source)
    job.log(f"Thumbnail saved to: {destination}")



def preview_dimensions(width: int, height: int) -> tuple[int, int]:
    """Return a 720p-sized pair while preserving the final output ratio."""
    if width <= 0 or height <= 0:
        raise ValueError("Final image dimensions must be positive")
    return max(32, round(720 * width / height)), 720



def render_footprint(options: dict, tool: str) -> SimpleNamespace:
    """Return the west/south/east/north area the final command will render."""
    if not isinstance(options, dict):
        raise ValueError("options must be an object")
    if tool not in {"image", "timelapse"}:
        raise ValueError("Unknown preview tool")
    source = value(options, "source") or "sentinel-2"
    if source not in {"sentinel-2", "sentinel-3"}:
        raise ValueError("Map areas require a regional image source")

    mode = value(options, "location_mode") or "coords"
    bbox = parse_bbox(options) if mode == "bbox" else None
    if mode == "bbox" and bbox is None:
        raise ValueError("Provide west, south, east, and north for a bounding box")
    if mode not in {"coords", "bbox"}:
        raise ValueError("Pick a center point or bounding box on the map first")

    if bbox is not None:
        west, south, east, north = bbox
        latitude, longitude = (south + north) / 2, (west + east) / 2
    else:
        try:
            latitude, longitude = float(value(options, "latitude")), float(value(options, "longitude"))
        except ValueError:
            raise ValueError("Pick a center point on the map first") from None
        if not (math.isfinite(latitude) and math.isfinite(longitude)):
            raise ValueError("Center coordinates must be finite")

    width, height, _ = derive_resolution(options, source, bbox, tool=tool)
    area = SimpleNamespace(
        bbox=bbox, latitude=latitude, longitude=longitude, width=width, height=height,
    )
    # Mirror build_command: only Sentinel-2 images turn a box into a centered span.
    if bbox is not None and not (source == "sentinel-2" and tool == "image"):
        return area
    if tool == "timelapse":
        # Timelapses pass the typed span; images pass one derived from the width.
        span_km = float(value(options, "span_km") or ("38.4" if source == "sentinel-2" else "300"))
    else:
        span_km = width * (0.01 if source == "sentinel-2" else 0.3)
    if source == "sentinel-2":
        import sentinel2
        region, _ = sentinel2.request_region(SimpleNamespace(
            latitude=latitude, longitude=longitude, width=None, height=None,
            span_km=span_km, aspect_ratio=width / height if bbox else 16 / 9,
            zoomLevel=3,
        ))
        area.bbox = tuple(region)
    else:
        import sentinel
        south, west, north, east = map(float, sentinel.bounding_box(
            latitude, longitude, span_km / 2, span_km * height / width / 2,
        ).split(","))
        area.bbox = (west, south, east, north)
    return area


def preview_request(options: dict, tool: str) -> tuple[str, SimpleNamespace]:
    """Build a Sentinel-3 request for the final image's rendered footprint."""
    area = render_footprint(options, tool)
    width, height = preview_dimensions(area.width, area.height)

    date = value(options, "date") or None
    if tool == "timelapse":
        date = value(options, "end") or date
    if not date:
        date = dt.datetime.now(dt.timezone.utc).date().isoformat()
    args = SimpleNamespace(
        bbox=area.bbox, latitude=area.latitude, longitude=area.longitude,
        zoomLevel=0, width=width, height=height, date=date,
        preview_dimensions=(width, height),
    )
    return "sentinel-3", args

def generate_map_preview(options: dict, tool: str) -> dict:
    _source, args = preview_request(options, tool)
    from sentinel import fetch_image
    image = fetch_image(args)
    try:
        output = BytesIO()
        image.convert("RGB").save(output, format="JPEG", quality=82, optimize=True)
        encoded = base64.b64encode(output.getvalue()).decode("ascii")
        return {"image": f"data:image/jpeg;base64,{encoded}", "width": image.width, "height": image.height}
    finally:
        image.close()

def run_job(job: Job) -> None:
    try:
        job.process = subprocess.Popen(
            job.command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            env={**os.environ, "LIVE_EARTH_PROGRESS": "1"},
        )
        job.status = "running"
        job.log("$ " + " ".join(job.command[1:]))
        assert job.process.stdout is not None
        for line in job.process.stdout:
            markers = PROGRESS_PATTERN.findall(line)
            if markers:
                done, total = markers[-1]
                job.progress = (int(done), int(total))
                line = PROGRESS_PATTERN.sub("", line)
                if not line.strip():
                    continue
            job.log(line)
        job.returncode = job.process.wait()
        status = "completed" if job.returncode == 0 else "failed"
        if status == "completed":
            # Report success only once the GUI can restore and preview the output.
            for step, action in (("Settings metadata save", write_job_metadata),
                                 ("Thumbnail generation", create_job_thumbnail)):
                try:
                    action(job)
                except Exception as error:
                    status = "failed"
                    job.log(f"{step} failed: {error}")
                    break
        job.status = status
    except Exception as error:  # process startup and unexpected stream errors
        job.returncode = -1
        job.status = "failed"
        job.log(f"GUI runner error: {error}")
    finally:
        job.finished = dt.datetime.now(dt.timezone.utc).isoformat()
        with job.condition:
            job.condition.notify_all()


def artifact_index() -> dict:
    """Return flat files plus folder groups with a useful latest preview."""
    files = []
    for output_root in GUI_OUTPUT_ROOTS:
        if not output_root.is_dir():
            continue
        for base, directories, filenames in os.walk(output_root):
            directories[:] = [name for name in directories if name not in IGNORED_DIRS]
            for filename in filenames:
                path = Path(base) / filename
                if (path.suffix.lower() not in ARTIFACT_EXTENSIONS
                        or path.name.endswith((THUMBNAIL_SUFFIX, WALL_ART_SUFFIX))):
                    continue
                relative = path.relative_to(ROOT).as_posix()
                stat = path.stat()
                preview = thumbnail_path(path)
                item = {
                    "path": relative, "url": "/files/" + relative,
                    "name": path.name, "kind": "video" if path.suffix.lower() in {".mp4", ".gif"} else "image",
                    "size": stat.st_size, "modified": dt.datetime.fromtimestamp(
                        stat.st_mtime, dt.timezone.utc).isoformat(),
                }
                metadata_path = path.with_suffix(path.suffix + ".json")
                if path.suffix.lower() not in {".mp4", ".gif"} and metadata_path.is_file():
                    try:
                        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                        if (isinstance(metadata, dict)
                            and metadata.get("schema_version") == 1
                                and metadata.get("tool") == "image"
                                and isinstance(metadata.get("options"), dict)):
                            item["settings"] = {
                                "tool": metadata["tool"], "options": metadata["options"],
                            }
                            item["metadata_url"] = "/files/" + metadata_path.relative_to(ROOT).as_posix()
                    except (OSError, ValueError):
                        pass
                if preview.is_file():
                    item["thumbnail_url"] = "/files/" + preview.relative_to(ROOT).as_posix()
                files.append(item)

    folders: dict[str, list[dict]] = {}
    for item in files:
        folder = Path(item["path"]).parent.as_posix()
        if folder == ".":
            folder = ""
        folders.setdefault(folder, []).append(item)

    # Include output folders as soon as a job starts, even before its first file
    # has been published. Descendant groups inherit the running state.
    running_roots: list[Path] = []
    with JOBS_LOCK:
        jobs = list(JOBS.values())
    for job in jobs:
        if job.status not in {"starting", "running"}:
            continue
        for flag in ("--output", "--directory", "--outFile"):
            try:
                index = job.command.index(flag)
                candidate = Path(job.command[index + 1]).resolve()
                candidate.relative_to(ROOT)
            except (ValueError, IndexError, OSError):
                continue
            if not any(candidate == root or root in candidate.parents for root in GUI_OUTPUT_ROOTS):
                continue
            running_roots.append(candidate)
            relative = candidate.relative_to(ROOT).as_posix()
            folders.setdefault(relative, [])

    folder_items = []
    for folder, items in folders.items():
        items.sort(key=lambda item: item["modified"], reverse=True)
        images = [item for item in items if item["kind"] == "image"]
        latest = (images or items)[0] if (images or items) else None
        folder_path = (ROOT / folder).resolve()
        in_progress = any(root == folder_path or root in folder_path.parents for root in running_roots)
        folder_items.append({
            "path": folder, "name": folder or "Project root", "files": items,
            "latest": latest, "in_progress": in_progress,
        })
    folder_items.sort(key=lambda item: item["latest"]["modified"] if item["latest"] else "", reverse=True)
    return {"files": sorted(files, key=lambda item: item["modified"], reverse=True), "folders": folder_items}


class Handler(BaseHTTPRequestHandler):
    server_version = "LiveEarthGUI/1.0"

    def log_message(self, fmt, *args):
        print(f"GUI {self.address_string()} - {fmt % args}", flush=True)

    def send_json(self, payload: object, status=HTTPStatus.OK):
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/" or path == "/index.html":
            return self.serve_path(GUI_FILE)
        if path == "/api/config":
            return self.send_json({"tools": TOOLS, "cities": sorted(CITY_COORDS)})
        if path == "/api/files":
            return self.send_json(artifact_index())
        if path == "/api/sky-position":
            target = parse_qs(parsed.query).get("target", [""])[0].strip()
            if not target:
                return self.send_json({"error": "Enter an object name or RA,Dec"}, HTTPStatus.BAD_REQUEST)
            try:
                ra, dec = skyview.resolve(target)
            except ValueError as error:
                return self.send_json({"error": str(error)}, HTTPStatus.NOT_FOUND)
            except (OSError, RuntimeError) as error:
                return self.send_json({"error": str(error)}, HTTPStatus.BAD_GATEWAY)
            return self.send_json({"ra": ra, "dec": dec})
        if path == "/api/wall-art":
            try:
                art = wall_art(parse_qs(parsed.query).get("path", [""])[0])
            except FileNotFoundError:
                return self.send_json({"error": "Image not found"}, HTTPStatus.NOT_FOUND)
            except OSError as error:
                return self.send_json({"error": f"Could not read image: {error}"}, HTTPStatus.UNPROCESSABLE_ENTITY)
            return self.send_json(art)
        if path == "/api/jobs":
            with JOBS_LOCK:
                return self.send_json({"jobs": [job.as_dict() for job in JOBS.values()]})
        if path.startswith("/api/jobs/"):
            parts = path.split("/")
            job_id = parts[3] if len(parts) > 3 else ""
            with JOBS_LOCK:
                job = JOBS.get(job_id)
            if job is None:
                return self.send_json({"error": "Unknown job"}, HTTPStatus.NOT_FOUND)
            if len(parts) > 4 and parts[4] == "stream":
                return self.stream_job(job)
            return self.send_json(job.as_dict())
        if path.startswith("/files/"):
            relative = unquote(path[len("/files/"):])
            try:
                target = (ROOT / relative).resolve()
                target.relative_to(ROOT)
            except (OSError, ValueError):
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self.serve_path(target)
        return self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, TypeError):
            return self.send_json({"error": "Invalid JSON"}, HTTPStatus.BAD_REQUEST)
        if parsed.path == "/api/jobs":
            try:
                tool = body.get("tool")
                options = body.get("options", {})
                command = build_command(tool, options)
            except (AttributeError, ValueError, OSError) as error:
                return self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
            folder = job_output_folder(tool, command)
            with JOBS_LOCK:
                # Jobs in one folder overwrite each other's image, metadata and thumbnail,
                # so only one may run there at a time.
                busy = next((other for other in JOBS.values() if other.status in {"starting", "running"}
                             and folder is not None and job_output_folder(other.tool, other.command) == folder), None)
                if busy is None:
                    job = Job(uuid.uuid4().hex[:12], tool, command, options)
                    JOBS[job.id] = job
            if busy is not None:
                shown = folder.relative_to(ROOT) if folder.is_relative_to(ROOT) else folder
                return self.send_json({"error": f"Job {busy.id} is still writing to {shown}; wait for it to "
                                                f"finish or choose another save directory"}, HTTPStatus.CONFLICT)
            threading.Thread(target=run_job, args=(job,), daemon=True).start()
            return self.send_json(job.as_dict(), HTTPStatus.ACCEPTED)
        if parsed.path == "/api/preview":
            try:
                preview = generate_map_preview(body.get("options", {}), body.get("tool", "image"))
            except (AttributeError, ValueError) as error:
                return self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
            except (OSError, RuntimeError) as error:
                return self.send_json({"error": str(error)}, HTTPStatus.BAD_GATEWAY)
            return self.send_json(preview)
        if parsed.path == "/api/footprint":
            try:
                area = render_footprint(body.get("options", {}), body.get("tool", "image"))
            except (AttributeError, ValueError) as error:
                return self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"bbox": list(area.bbox)})
        if parsed.path.startswith("/api/jobs/") and parsed.path.endswith("/stop"):
            job_id = parsed.path.split("/")[3]
            with JOBS_LOCK:
                job = JOBS.get(job_id)
            if job is None or job.process is None or job.status != "running":
                return self.send_json({"error": "Job is not running"}, HTTPStatus.CONFLICT)
            job.process.terminate()
            job.log("GUI requested job termination")
            return self.send_json({"status": "stopping"})
        return self.send_error(HTTPStatus.NOT_FOUND)

    def stream_job(self, job: Job):
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        index = 0
        try:
            while True:
                with job.condition:
                    if index >= len(job.lines) and job.finished is None:
                        job.condition.wait(timeout=1)
                    lines = job.lines[index:]
                    index = len(job.lines)
                    done = job.finished is not None and index >= len(job.lines)
                for line in lines:
                    payload = json.dumps({"line": line})
                    self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
                if done:
                    self.wfile.write(("event: done\ndata: " + json.dumps(job.as_dict()) + "\n\n").encode("utf-8"))
                    self.wfile.flush()
                    return
        except (BrokenPipeError, ConnectionResetError):
            return

    def serve_path(self, path: Path):
        try:
            path = path.resolve()
            path.relative_to(ROOT)
            size = path.stat().st_size
        except (OSError, ValueError):
            return self.send_error(HTTPStatus.NOT_FOUND)
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        start, end = 0, size - 1
        range_header = self.headers.get("Range", "")
        if range_header.startswith("bytes="):
            try:
                raw = range_header[6:].split(",", 1)[0]
                left, right = raw.split("-", 1)
                if left:
                    start = int(left)
                if right:
                    end = int(right)
                else:
                    end = size - 1
                if start < 0 or end < start or end >= size:
                    raise ValueError
            except ValueError:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            status = HTTPStatus.PARTIAL_CONTENT
        else:
            status = HTTPStatus.OK
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as source:
            source.seek(start)
            remaining = length
            while remaining:
                chunk = source.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Live Earth GUI running at http://{HOST}:{PORT}/", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping GUI.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
