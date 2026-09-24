"""Build a 4K quarterly Sentinel-2 sequence for New Cairo's new capital site."""

import calendar
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import sentinel2


CENTER = (29.985980784752247, 31.562225412207795)
SPAN_KM = 38.4
SIZE = (3840, 2160)
FPS = 24
SECONDS_PER_CHECKPOINT = 1
MAX_CLOUD_COVER = 100
OUTPUT = Path("timelapse_new_capital_quarterly_2014-2026_4k")


def checkpoints():
    result = []
    for year in range(2016, 2026):
        for month in (1, 4, 7, 10):
            result.append(dt.date(year, month, 1))
    for month in (1, 4, 7, 9):
        result.append(dt.date(2026, month, 1))
    return result


def get_font(size):
    try:
        return ImageFont.truetype("C:/Windows/Fonts/arial.ttf", size)
    except OSError:
        return ImageFont.load_default()


def render_frame(image, checkpoint, index, total):
    canvas = Image.new("RGB", SIZE, "black")
    canvas.paste(image, mask=image.getchannel("A"))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, SIZE[0], 150), fill="#111820")
    draw.text((64, 36), "NEW ADMINISTRATIVE CAPITAL | Quarterly checkpoint",
              font=get_font(62), fill="white")
    draw.text((SIZE[0] - 64, 40), checkpoint.strftime("%d %b %Y"),
              font=get_font(58), fill="white", anchor="ra")
    draw.rectangle((0, SIZE[1] - 130, SIZE[0], SIZE[1]), fill="#111820")
    draw.text((64, SIZE[1] - 112),
              "Sentinel-2 | first-available-in-month composite | approximately 10 m/pixel | North up",
              font=get_font(36), fill="#d5dfe6")
    left, right, y = 64, SIZE[0] - 64, SIZE[1] - 32
    draw.rectangle((left, y, right, y + 14), fill="#394650")
    draw.rectangle((left, y, left + (right - left) * (index + 1) / total, y + 14), fill="#65d8d0")
    return canvas


def main():
    dates = checkpoints()
    annual_dir = OUTPUT / "quarterly"
    annual_dir.mkdir(parents=True, exist_ok=True)
    bbox, size = sentinel2.request_region(SimpleNamespace(
        latitude=CENTER[0], longitude=CENTER[1], span_km=SPAN_KM,
        aspect_ratio=16 / 9, width=None, height=None))
    if size != SIZE:
        raise RuntimeError(f"Unexpected output dimensions: {size}")

    manifest = {
        "location": "New Administrative Capital, Cairo, Egypt",
        "centre_lat_lon": list(CENTER),
        "bbox_west_south_east_north": bbox,
        "size": list(SIZE),
        "span_km": SPAN_KM,
        "source": "sentinel-2-l2a",
        "endpoint": sentinel2.PROCESS_URL,
        "evalscript": sentinel2.EVALSCRIPT,
        "max_cloud_cover": MAX_CLOUD_COVER,
        "mosaicking_order": "leastCC",
        "checkpoint_rule": "first available observation in the first month of each quarter; 2026 ends with an extra September 1 checkpoint",
        "unavailable_periods": {
            "2014": "Sentinel-2A had not launched",
            "2015-Q1": "Sentinel-2A launched June 23, 2015; no January or April imagery",
        },
        "fps": FPS,
        "seconds_per_checkpoint": SECONDS_PER_CHECKPOINT,
        "checkpoints": [],
    }
    provider = sentinel2.TokenProvider()
    for index, checkpoint in enumerate(dates):
        key = checkpoint.strftime("%Y-%m")
        last_day = calendar.monthrange(checkpoint.year, checkpoint.month)[1]
        interval = {
            "from": f"{key}-01T00:00:00Z",
            "to": f"{key}-{last_day:02d}T23:59:59.999Z",
        }
        path = annual_dir / f"{key}.jpg"
        image = None
        if path.is_file():
            try:
                with Image.open(path) as cached:
                    cached.load()
                    if cached.size == SIZE and cached.mode == "RGB":
                        image = Image.new("RGBA", SIZE)
                        image.paste(cached.convert("RGB"))
                        image.putalpha(255)
            except (OSError, ValueError, SyntaxError):
                image = None
        if image is None:
            print(f"Downloading {key} ({index + 1}/{len(dates)})", flush=True)
            image = sentinel2.fetch_rgba(
                bbox, SIZE, interval, MAX_CLOUD_COVER,
                attempts=3, provider=provider,
            )
            if not image.getchannel("A").getbbox():
                image.close()
                raise RuntimeError(f"No Sentinel-2 observation in {key}")
            rgb = Image.new("RGB", SIZE, "black")
            rgb.paste(image, mask=image.getchannel("A"))
            temporary = path.with_suffix(".jpg.part")
            rgb.save(temporary, format="JPEG", quality=88, optimize=True)
            temporary.replace(path)
            rgb.close()
        coverage = 1 - image.getchannel("A").histogram()[0] / (SIZE[0] * SIZE[1])
        manifest["checkpoints"].append({
            "target_date": checkpoint.isoformat(),
            "time_range": interval,
            "coverage_fraction": coverage,
            "file": str(path.relative_to(OUTPUT)),
        })
        (OUTPUT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        image.close()

    output = OUTPUT / "new_capital_cairo_2016-2026_quarterly_4k.mp4"
    writer = cv2.VideoWriter(str(output), cv2.VideoWriter_fourcc(*"mp4v"), FPS, SIZE)
    if not writer.isOpened():
        raise RuntimeError("MP4 encoder unavailable")
    try:
        for index, checkpoint in enumerate(dates):
            key = checkpoint.strftime("%Y-%m")
            with Image.open(annual_dir / f"{key}.jpg") as cached:
                rgba = Image.new("RGBA", SIZE)
                rgba.paste(cached.convert("RGB"))
                rgba.putalpha(255)
                frame = render_frame(rgba, checkpoint, index, len(dates))
                pixels = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR)
                for _ in range(FPS * SECONDS_PER_CHECKPOINT):
                    writer.write(pixels)
                frame.close()
                rgba.close()
    finally:
        writer.release()

    expected_frames = len(dates) * FPS * SECONDS_PER_CHECKPOINT
    video = cv2.VideoCapture(str(output))
    try:
        if not video.isOpened():
            raise RuntimeError("Generated MP4 could not be opened")
        actual_size = (int(video.get(cv2.CAP_PROP_FRAME_WIDTH)), int(video.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        actual_frames = int(video.get(cv2.CAP_PROP_FRAME_COUNT))
        if actual_size != SIZE or actual_frames != expected_frames:
            raise RuntimeError(f"MP4 verification failed: size={actual_size}, frames={actual_frames}")
    finally:
        video.release()
    manifest["output"] = str(output)
    manifest["frame_count"] = expected_frames
    (OUTPUT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Verified {actual_size[0]} x {actual_size[1]}, {actual_frames} frames, "
          f"{actual_frames / FPS:.0f} seconds: {output}", flush=True)


if __name__ == "__main__":
    main()
