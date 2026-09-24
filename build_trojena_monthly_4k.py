"""Build a 4K monthly Sentinel-2 checkpoint animation for Trojena."""

import calendar
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import sentinel2


CENTER = (28.71, 35.34)
SPAN_KM = 38.4
SIZE = (3840, 2160)
FPS = 24
SECONDS_PER_MONTH = 1
MAX_CLOUD_COVER = 100
OUTPUT = Path("timelapse_trojena_2021-11_to_2026-09_4k")


def months_between(start, end):
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield dt.date(year, month, 1)
        month += 1
        if month == 13:
            year, month = year + 1, 1


def get_font(size):
    try:
        return ImageFont.truetype("C:/Windows/Fonts/arial.ttf", size)
    except OSError:
        return ImageFont.load_default()


def render_frame(image, index, total, label):
    canvas = Image.new("RGB", SIZE, "black")
    canvas.paste(image, mask=image.getchannel("A"))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, SIZE[0], 150), fill="#111820")
    draw.text((64, 36), "TROJENA | Monthly construction checkpoint",
              font=get_font(62), fill="white")
    draw.text((SIZE[0] - 64, 40), label, font=get_font(58), fill="white", anchor="ra")
    draw.rectangle((0, SIZE[1] - 130, SIZE[0], SIZE[1]), fill="#111820")
    draw.text((64, SIZE[1] - 112),
              "Sentinel-2 | first-week composite | approximately 10 m/pixel | North up",
              font=get_font(36), fill="#d5dfe6")
    left, right, y = 64, SIZE[0] - 64, SIZE[1] - 32
    draw.rectangle((left, y, right, y + 14), fill="#394650")
    progress = left + (right - left) * (index + 1) / total
    draw.rectangle((left, y, progress, y + 14), fill="#65d8d0")
    return canvas


def main():
    start, end = dt.date(2021, 11, 1), dt.date(2026, 9, 1)
    checkpoints = list(months_between(start, end))
    monthly_dir = OUTPUT / "monthly"
    monthly_dir.mkdir(parents=True, exist_ok=True)
    bbox, size = sentinel2.request_region(SimpleNamespace(
        latitude=CENTER[0], longitude=CENTER[1], span_km=SPAN_KM,
        aspect_ratio=16 / 9, width=None, height=None))
    if size != SIZE:
        raise RuntimeError(f"Unexpected output dimensions: {size}")

    manifest_path = OUTPUT / "manifest.json"
    manifest = {
        "location": "Trojena, NEOM, Saudi Arabia",
        "centre_lat_lon": list(CENTER),
        "bbox_west_south_east_north": bbox,
        "size": list(SIZE),
        "span_km": SPAN_KM,
        "source": "sentinel-2-l2a",
        "endpoint": sentinel2.PROCESS_URL,
        "evalscript": sentinel2.EVALSCRIPT,
        "max_cloud_cover": MAX_CLOUD_COVER,
        "mosaicking_order": "leastCC",
        "checkpoint_rule": "first day through seventh day of each month, inclusive",
        "fps": FPS,
        "seconds_per_month": SECONDS_PER_MONTH,
        "months": [],
    }
    provider = sentinel2.TokenProvider()
    for index, checkpoint in enumerate(checkpoints):
        key = checkpoint.strftime("%Y-%m")
        last_day = min(7, calendar.monthrange(checkpoint.year, checkpoint.month)[1])
        interval = {
            "from": f"{key}-01T00:00:00Z",
            "to": f"{key}-{last_day:02d}T23:59:59.999Z",
        }
        path = monthly_dir / f"{key}.jpg"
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
            print(f"Downloading {key} ({index + 1}/{len(checkpoints)})", flush=True)
            image = sentinel2.fetch_rgba(
                bbox, SIZE, interval, MAX_CLOUD_COVER,
                attempts=3, provider=provider,
            )
            if not image.getchannel("A").getbbox():
                image.close()
                raise RuntimeError(f"No Sentinel-2 observation in {key} first-week window")
            rgb = Image.new("RGB", SIZE, "black")
            rgb.paste(image, mask=image.getchannel("A"))
            temporary = path.with_suffix(".jpg.part")
            rgb.save(temporary, format="JPEG", quality=88, optimize=True)
            temporary.replace(path)
            rgb.close()
        coverage = 1 - image.getchannel("A").histogram()[0] / (SIZE[0] * SIZE[1])
        if coverage <= 0:
            image.close()
            raise RuntimeError(f"No valid pixels in {key}")
        manifest["months"].append({
            "target_date": key + "-01",
            "time_range": interval,
            "coverage_fraction": coverage,
            "file": str(path.relative_to(OUTPUT)),
        })
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        image.close()

    output = OUTPUT / "trojena_2021-11_to_2026-09_first-of-month_4k.mp4"
    writer = cv2.VideoWriter(str(output), cv2.VideoWriter_fourcc(*"mp4v"), FPS, SIZE)
    if not writer.isOpened():
        raise RuntimeError("MP4 encoder unavailable")
    try:
        for index, checkpoint in enumerate(checkpoints):
            key = checkpoint.strftime("%Y-%m")
            with Image.open(monthly_dir / f"{key}.jpg") as cached:
                rgba = Image.new("RGBA", SIZE)
                rgba.paste(cached.convert("RGB"))
                rgba.putalpha(255)
                frame = render_frame(rgba, index, len(checkpoints), checkpoint.strftime("%B %Y"))
                pixels = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR)
                for _ in range(FPS * SECONDS_PER_MONTH):
                    writer.write(pixels)
                frame.close()
                rgba.close()
    finally:
        writer.release()

    expected_frames = len(checkpoints) * FPS * SECONDS_PER_MONTH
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
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Verified {actual_size[0]} x {actual_size[1]}, {actual_frames} frames, "
          f"{actual_frames / FPS:.0f} seconds: {output}", flush=True)


if __name__ == "__main__":
    main()
