import os
from pathlib import Path
import sys
import threading
import time
from io import BytesIO

import requests
from PIL import Image


# Every image is one this project downloaded or rendered itself, so Pillow's
# decompression-bomb guard only rejects legitimately large outputs.
Image.MAX_IMAGE_PIXELS = None

_progress_lock = threading.Lock()
_progress = {"done": 0, "total": 0, "planned": False}


def _emit_progress():
    if os.environ.get("LIVE_EARTH_PROGRESS") == "1":
        # One write call so concurrent prints can't split the marker.
        sys.stdout.write(f"@@PROGRESS {_progress['done']} {_progress['total']}\n")
        sys.stdout.flush()


def progress_plan(total):
    """Declare the whole job's unit count up front; later add_total calls are ignored."""
    with _progress_lock:
        _progress.update(total=total, planned=True)
        _emit_progress()


def progress_add_total(count):
    with _progress_lock:
        if not _progress["planned"]:
            _progress["total"] += count
            _emit_progress()


def progress_advance(count=1):
    with _progress_lock:
        _progress["done"] += count
        _emit_progress()


def output_label(path):
    """Return an output folder for manifests, relative to the working directory when inside it."""
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return str(resolved)


# downloads a image from aurl and return a pil Image
def download(url):
    """Download and fully decode an image before releasing the HTTP response."""
    for i in range(3):
        try:
            with requests.get(url, timeout=(15, 120)) as response:
                response.raise_for_status()
                # Image.open is lazy; load while the response bytes are still available
                # so truncated PNGs are retried here instead of failing during compositing.
                with Image.open(BytesIO(response.content)) as source:
                    source.load()
                    return source.copy()
        except Exception as error:
            print(f"{i + 1}/3 Could not download Image '{url}': {error}")
            if i < 2:
                time.sleep(2 ** i)


def set_background(p, filename):
    if p == "feh":
        os.system(f"feh --bg-max {filename}")

    elif p == "nitrogen":
        os.system(f"nitrogen {filename}")

    elif p == "gsettings":
        os.system(
            f"gsettings set org.gnome.desktop.background picture-uri file:{filename}"
        )
        os.system("gsettings set org.gnome.desktop.background picture-options 'scaled'")

    elif p == "windows":
        os.system(
            'reg add "HKEY_CURRENT_USER\Control Panel\Desktop" /v Wallpaper /t REG_SZ /d  wallpaper_path /f'
        )
        os.system("RUNDLL32.EXE user32.dll,UpdatePerUserSystemParameter")

    elif p == "osascript":
        os.system(f"/bin/bash apple_set_bg.sh")

    elif p == "apple_defaults":
        os.system(
            '''defaults write com.apple.desktop Background '{defaults = {ImageFilePath = "'''
            + str(filename)
            + """"; };}';"""
        )

    # set the Ubuntu lock screen
    # os.system(f"sudo ./ubuntu-gdm-set-background --image {filename}")


# function to add black rim around image
def make_border(image, width, height):
    width_diff = width / image.width
    height_diff = height / image.height
    scale_factor = min(width_diff, height_diff)

    old_im = image.resize(
        (int(image.width * scale_factor), int(image.height * scale_factor))
    )
    new_size = (width, height)

    new_im = Image.new("RGB", new_size)  ## luckily, this is already black!
    box = tuple(int((n / 2) - (o / 2)) for n, o in zip(new_im.size, old_im.size))
    new_im.paste(old_im, box)

    return new_im
