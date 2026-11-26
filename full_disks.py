import datetime
import json
import sys
import urllib.request
from multiprocessing.pool import ThreadPool as Pool

from PIL import Image

from utils import download, progress_add_total, progress_advance

satellite_data = {
    # (minute,second,MaxZoomLevel)
    "goes-18": (10, 20, 4),
    "goes-19": (10, 20, 4),
    "himawari": (10, 0, 4),
    "meteosat-9": (15, 0, 3),
    "meteosat-11": (15, 0, 3),
}

FULL_DISK_PROFILES = {
    "goes-18": {"native_width": 10848, "native_height": 10848, "resolution_km": 1.0, "max_zoom": 4},
    "goes-19": {"native_width": 10848, "native_height": 10848, "resolution_km": 1.0, "max_zoom": 4},
    "himawari": {"native_width": 11008, "native_height": 11008, "resolution_km": 1.0, "max_zoom": 4},
    "meteosat-9": {"native_width": 3712, "native_height": 3712, "resolution_km": 3.0, "max_zoom": 3},
    "meteosat-11": {"native_width": 3712, "native_height": 3712, "resolution_km": 3.0, "max_zoom": 3},
}




def get_time_code(sat):
    url = f"https://rammb-slider.cira.colostate.edu/data/json/{sat}/full_disk/natural_color/latest_times.json"
    f = urllib.request.urlopen(url)
    data = json.load(f)
    latest = data["timestamps_int"][0]
    date = datetime.datetime.strptime(str(latest), "%Y%m%d%H%M%S").strftime("%Y/%m/%d")

    return latest, date


def calc_tile_coordinates(zoomLevel):
    # zoomlevel 0-3 or 0-4 (depending on the satellite)
    t_n = 2**zoomLevel
    row = range(0, t_n)
    col = range(0, t_n)
    return list(row), list(col)


def build_url(args, time_code=None):
    profile = FULL_DISK_PROFILES.get(args.source)
    if profile and args.zoomLevel > profile["max_zoom"]:
        sys.exit(f"{args.source} does not support zoom levels greater than {profile['max_zoom']}.")

    if time_code is None:
        time_code, date = get_time_code(args.source)
    else:
        time_code = int(time_code)
        date = datetime.datetime.strptime(str(time_code), "%Y%m%d%H%M%S").strftime("%Y/%m/%d")

    name = args.colorMode
    if name == None:
        name = "natural_color"  # default color mode

    supported_args = ["geocolor", "natural_color"]
    if name not in supported_args:
        raise ValueError(
            "Wrong parameter for colorMode: Meteorsat and Goes only support 'natural_color' or 'geocolor' as colorMode!"
        )

    base_url = f"https://rammb-slider.cira.colostate.edu/data/imagery/{date}/{args.source}---full_disk/{name}/{time_code}/0{args.zoomLevel}"
    return base_url


def get_image(args, base_url):
    row, col = calc_tile_coordinates(args.zoomLevel)

    row_col_pairs = []

    for r in row:
        for c in col:
            row_col_pairs.append([r, c])

    img_map = {}
    progress_add_total(len(row_col_pairs))

    def download_func(row_col):
        r = row_col[0]
        c = row_col[1]
        url = base_url + f"/{str(r).zfill(3)}_{str(c).zfill(3)}.png"
        print(f"Downloading Image ({r},{c}).{url}")
        img = download(url)
        # store the images in a dict so we don't have to care about the order they're downloaded in
        img_map[str(r) + ":" + str(c)] = img
        progress_advance()
        return img

    import time

    start = time.time()

    worker_count = min(getattr(args, "tile_workers", len(row_col_pairs)), len(row_col_pairs))
    with Pool(worker_count) as pool:
        pool.map(download_func, row_col_pairs)
        print("Stiching images...")

    # Allocate the final mosaic once. Rebuilding and copying the full canvas for
    # every tile makes stitching prohibitively expensive at the highest zoom.
    first_tile = img_map["0:0"]
    tile_width, tile_height = first_tile.size
    bg = Image.new("RGB", (tile_width * len(col), tile_height * len(row)))
    for r in row:
        for c in col:
            img = img_map[str(r) + ":" + str(c)]
            bg.paste(img, (c * tile_width, r * tile_height))
    img_map.clear()

    end = time.time()
    print("Downloads took: ", end - start)
    # zoom out a bit
    wallpaper = Image.new("RGB", (int(bg.width * 1.2), int(bg.height * 1.2)))
    wallpaper.paste(bg, (int(0 + (bg.width * 0.1)), int(0 + (bg.height * 0.1))))

    return wallpaper
