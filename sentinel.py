import datetime
import math
from pathlib import Path
import tempfile

import cv2
import numpy as np
from PIL import Image

from utils import download, progress_add_total, progress_advance, progress_plan


def bounding_box(latitude_in_deg, longitude_in_deg, width_in_km, height_in_km):
    width_in_m = width_in_km * 1000
    height_in_m = height_in_km * 1000
    south_lat = point_lat_long(latitude_in_deg, longitude_in_deg, height_in_m, 180)[0]
    north_lat = point_lat_long(latitude_in_deg, longitude_in_deg, height_in_m, 0)[0]
    west_lon = point_lat_long(latitude_in_deg, longitude_in_deg, width_in_m, 270)[1]
    east_lon = point_lat_long(latitude_in_deg, longitude_in_deg, width_in_m, 90)[1]
    return f"{south_lat},{west_lon},{north_lat},{east_lon}"


def point_lat_long(Lat, Lng, distance, bearing):
    rad = bearing * math.pi / 180
    lat1 = Lat * math.pi / 180
    lng1 = Lng * math.pi / 180
    lat = math.asin(
        math.sin(lat1) * math.cos(distance / 6378137)
        + math.cos(lat1) * math.sin(distance / 6378137) * math.cos(rad)
    )
    lng = lng1 + math.atan2(
        math.sin(rad) * math.sin(distance / 6378137) * math.cos(lat1),
        math.cos(distance / 6378137) - math.sin(lat1) * math.sin(lat),
    )
    return round(lat * 180 / math.pi, 4), round(lng * 180 / math.pi, 4)


SENTINEL3_METERS_PER_PIXEL = 300
SENTINEL3_TILE_PIXELS = 3000
DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080


def calc_img_dimensions(args):
    """Return the WMS pixel dimensions for a centered request."""
    if args.width is not None and args.height is not None:
        return int(args.width), int(args.height)
    return DEFAULT_WIDTH, DEFAULT_HEIGHT


def calc_coord_dimension(args):
    """Return the centered footprint distances from the centre to each edge."""
    width_px, height_px = calc_img_dimensions(args)
    pixel_km = SENTINEL3_METERS_PER_PIXEL / 1000
    return width_px * pixel_km / 2, height_px * pixel_km / 2


def bbox_dimensions(args, requested_bbox=None):
    """Return native pixel dimensions for an explicit west/south/east/north box."""
    bbox = requested_bbox if requested_bbox is not None else args.bbox
    west, south, east, north = bbox
    center_lat = (south + north) / 2
    width_km = (east - west) * 111.32 * math.cos(math.radians(center_lat))
    height_km = (north - south) * 111.32
    pixel_km = SENTINEL3_METERS_PER_PIXEL / 1000
    return max(1, round(width_km / pixel_km)), max(1, round(height_km / pixel_km))


def request_geometry(args):
    """Return the full request bbox and native pixel dimensions."""
    requested_bbox = getattr(args, "bbox", None)
    if requested_bbox is not None:
        preview_size = getattr(args, "preview_dimensions", None)
        if preview_size is not None:
            return tuple(requested_bbox), tuple(preview_size)
        return tuple(requested_bbox), bbox_dimensions(args, requested_bbox)
    width_in_km, height_in_km = calc_coord_dimension(args)
    if args.latitude is None or args.longitude is None:
        raise ValueError(
            "No coordinates specified! You need to specify coordinates by passing latitude and longitude."
        )
    south, west, north, east = map(float, bounding_box(
        args.latitude, args.longitude, width_in_km, height_in_km
    ).split(","))
    return (west, south, east, north), calc_img_dimensions(args)


def tile_geometry(args, tile_size=SENTINEL3_TILE_PIXELS):
    """Yield tile bboxes and pixel sizes covering the complete request."""
    (west, south, east, north), (width_px, height_px) = request_geometry(args)
    columns = (width_px + tile_size - 1) // tile_size
    rows = (height_px + tile_size - 1) // tile_size
    for row in range(rows):
        y0 = row * tile_size
        y1 = min(height_px, y0 + tile_size)
        # Raster row zero is the northern edge of the WMS image.
        tile_south = north - (north - south) * y1 / height_px
        tile_north = north - (north - south) * y0 / height_px
        for column in range(columns):
            x0 = column * tile_size
            x1 = min(width_px, x0 + tile_size)
            tile_west = west + (east - west) * x0 / width_px
            tile_east = west + (east - west) * x1 / width_px
            yield (tile_west, tile_south, tile_east, tile_north), (x0, y0), (x1 - x0, y1 - y0)


def combine_url(args, satellite, time, requested_bbox=None, dimensions=None):
    if requested_bbox is not None:
        west, south, east, north = requested_bbox
        width_in_px, height_in_px = dimensions or bbox_dimensions(args, requested_bbox)
        # WMS 1.3 with EPSG:4326 uses latitude,longitude axis order.
        bbox = f"{south},{west},{north},{east}"
    else:
        requested_bbox, (width_in_px, height_in_px) = request_geometry(args)
        west, south, east, north = requested_bbox
        bbox = f"{south},{west},{north},{east}"
    return f"https://view.eumetsat.int/geoserver/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&FORMAT=image/png&TRANSPARENT=true&LAYERS={satellite}&STYLES=&tiled=true&TIME={time}&WIDTH={width_in_px}&HEIGHT={height_in_px}&CRS=EPSG:4326&BBOX={bbox}"


def fetch_tiled(args, satellite, time):
    """Download one Sentinel-3 date, staging tiles on disk before stitching."""
    tiles = list(tile_geometry(args))
    progress_add_total(len(tiles))
    if len(tiles) == 1:
        url = combine_url(args, satellite, time)
        print(f"Downloading Image from {time}...\nwith URl:   {url}")
        image = download(url)
        if image is None:
            raise RuntimeError(f"No image returned for {time}")
        progress_advance()
        return image

    from multiprocessing.pool import ThreadPool as Pool

    _full_bbox, full_dimensions = request_geometry(args)
    stitched = Image.new("RGBA", full_dimensions, (0, 0, 0, 0))
    tile_specs = list(enumerate(tiles))

    save_directory = Path(getattr(args, "directory", None) or ".").expanduser()
    save_directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".sentinel3_tiles_", dir=str(save_directory)
    ) as temporary:
        tile_dir = Path(temporary)

        def download_tile(spec):
            index, tile = spec
            tile_bbox, position, dimensions = tile
            url = combine_url(args, satellite, time, tile_bbox, dimensions)
            print(
                f"Downloading tile {dimensions[0]}x{dimensions[1]} at {position} "
                f"from {time}...\nwith URl:   {url}"
            )
            image = download(url)
            if image is None:
                raise RuntimeError(
                    f"No image returned for tile at {position} after retries: {url}"
                )
            image = image.convert("RGBA")
            try:
                if image.size != dimensions:
                    raise RuntimeError(
                        f"Unexpected tile size {image.size}; expected {dimensions}"
                    )
                tile_path = tile_dir / f"tile_{index:05d}.png"
                image.save(tile_path, format="PNG")
            finally:
                image.close()
            progress_advance()
            return position, dimensions, tile_path

        with Pool(min(len(tiles), 4)) as pool:
            staged_tiles = pool.map(download_tile, tile_specs)

        for (x, y), dimensions, tile_path in staged_tiles:
            with Image.open(tile_path) as image:
                image.load()
                if image.size != dimensions:
                    raise RuntimeError(
                        f"Staged tile size {image.size}; expected {dimensions}"
                    )
                stitched.paste(image, (x, y), image)

    return stitched


def white_balance(pilImg):
    img = np.asarray(pilImg)
    result = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    avg_a = np.average(result[:, :, 1])
    avg_b = np.average(result[:, :, 2])
    result[:, :, 1] = result[:, :, 1] - (
        (avg_a - 128) * (result[:, :, 0] / 255.0) * 1.1
    )
    result[:, :, 2] = result[:, :, 2] - (
        (avg_b - 128) * (result[:, :, 0] / 255.0) * 1.1
    )
    result = cv2.cvtColor(result, cv2.COLOR_LAB2BGR)
    return Image.fromarray(result)


def fetch_image(args):
    """Fetch Sentinel-3 imagery, optionally anchored to a requested UTC date.

    Without ``args.date`` the historical four-day offset used by the original
    wallpaper source is preserved. With a date, the requested day is used as
    the anchor and the following three requests fill nearby gaps from earlier
    days, allowing the CLI and GUI to inspect past imagery.
    """
    requested_date = getattr(args, "date", None)
    if requested_date:
        try:
            anchor_date = datetime.date.fromisoformat(requested_date)
        except (TypeError, ValueError):
            raise ValueError("--date must use YYYY-MM-DD") from None
        today = datetime.datetime.now(datetime.timezone.utc).date()
        if anchor_date > today:
            raise ValueError("--date cannot be in the future")
        anchor = datetime.datetime.combine(
            anchor_date, datetime.time.min, tzinfo=datetime.timezone.utc
        )
        offsets = range(0, 4)
    else:
        anchor = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=3)
        offsets = range(155, 159)

    from multiprocessing.pool import ThreadPool as Pool

    def download_func(day):
        time = (anchor - datetime.timedelta(days=day)).strftime(
            "%Y-%m-%dT00:00:00Z"
        )
        return fetch_tiled(args, "copernicus:daily_sentinel3ab_olci_l1_rgb_fulres", time)

    progress_plan(len(offsets) * sum(1 for _ in tile_geometry(args)))
    with Pool(len(offsets)) as pool:
        imgs = pool.map(download_func, offsets)

    # Use the requested day (or the legacy anchor) as the base and overlay the
    # neighboring requests to retain coverage where one day has missing pixels.
    bg = imgs[0].convert("RGBA")
    for img in imgs[1:]:
        overlay = img.convert("RGBA")
        bg.paste(overlay, (0, 0), overlay)

    return bg.convert("RGB")
