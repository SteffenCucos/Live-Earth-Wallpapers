"""Sentinel-2 true colour through the Copernicus Data Space Process API."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import math
import os
import random
import time
import threading
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image, UnidentifiedImageError
from dotenv import dotenv_values

from utils import progress_add_total, progress_advance

TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/"
    "protocol/openid-connect/token"
)
PROCESS_URL = "https://sh.dataspace.copernicus.eu/process/v1"
CATALOG_URL = "https://sh.dataspace.copernicus.eu/catalog/v1/search"
TILE_SIZE = 2500
# Concurrent tile requests per image. CDSE also limits processing units per minute
# (300 on the free tier, about 12 full tiles), so extra workers mostly wait out 429s.
TILE_WORKERS = 8
# 429 responses are expected when tiles run in parallel; wait them out this many times.
RATE_LIMIT_WAITS = 30
# Chrome and VS Code (Chromium) can't decode an image whose 4-byte-per-pixel buffer
# exceeds 2 GiB, so span-sized output is capped here by using coarser pixels.
MAX_PIXELS = 2 ** 29
ENV_FILE = Path(__file__).resolve().with_name(".env")
EVALSCRIPT = """//VERSION=3
function setup() {
  return {input: ["B04", "B03", "B02", "dataMask"],
          output: {bands: 4, sampleType: "AUTO"}};
}
function evaluatePixel(s) {
  return [2.5 * s.B04, 2.5 * s.B03, 2.5 * s.B02, s.dataMask];
}
"""


def read_credentials():
    # Resolve beside this module so scheduled jobs can use any working directory.
    # Disable interpolation to preserve literal dollar signs in credentials.
    values = dotenv_values(ENV_FILE, encoding="utf-8-sig", interpolate=False)
    return tuple(os.environ.get(key, values.get(key)) for key in
                 ("CDSE_CLIENT_ID", "CDSE_CLIENT_SECRET"))


def request_region(args):
    """Return lon/lat bounds and output dimensions; span is the FULL width."""
    ratio = getattr(args, "aspect_ratio", None)
    if args.span_km is not None:
        if not math.isfinite(args.span_km) or args.span_km <= 0:
            raise ValueError("--span-km must be a positive finite number")
        if (args.width is None) != (args.height is None):
            raise ValueError("With --span-km, supply both --width and --height as an aspect ratio, or use --aspect-ratio")
        if args.width is not None:
            if min(args.width, args.height) <= 0:
                raise ValueError("--width and --height must be positive")
            if ratio is None:
                ratio = args.width / args.height
        if ratio is None:
            ratio = 16 / 9
        if not math.isfinite(ratio) or ratio <= 0:
            raise ValueError("--aspect-ratio must be a positive finite ratio")
        # One pixel per 10 m, Sentinel-2's native true-colour resolution: finer pixels
        # would only repeat each measurement. Only round to whole pixels.
        width = max(1, round(args.span_km * 100))
        height = max(1, round(width / ratio))
        if width * height > MAX_PIXELS:
            # Same area and shape with coarser pixels, so the result stays viewable.
            width = math.floor(math.sqrt(MAX_PIXELS * ratio))
            height = max(1, math.floor(width / ratio))
    else:
        if ratio is not None:
            raise ValueError("--aspect-ratio requires --span-km")
        width = args.width if args.width is not None else 1920
        height = args.height if args.height is not None else round(width * 9 / 16)
        if args.width is None and args.height is not None:
            width = round(height * 16 / 9)
    lat, lon = args.latitude, args.longitude
    if not (math.isfinite(lat) and -80 <= lat <= 84):
        raise ValueError("Sentinel-2 latitude must be between -80 and 84")
    if not (math.isfinite(lon) and -180 <= lon <= 180):
        raise ValueError("Longitude must be between -180 and 180")
    span = args.span_km
    if span is None:
        span = (160, 80, 40, 20, 10)[args.zoomLevel]
    if not math.isfinite(span) or span <= 0:
        raise ValueError("--span-km must be a positive finite number")
    half_lat = math.degrees(span * 1000 * height / width / 2 / 6378137)
    half_lon = math.degrees(span * 1000 / 2 / 6378137 / math.cos(math.radians(lat)))
    bbox = [lon - half_lon, lat - half_lat, lon + half_lon, lat + half_lat]
    if bbox[0] < -180 or bbox[2] > 180 or bbox[1] < -80 or bbox[3] > 84:
        raise ValueError("Region crosses the antimeridian or Sentinel-2 latitude limits; reduce --span-km")
    return bbox, (width, height)


def date_range(args):
    today = dt.datetime.now(dt.timezone.utc).date()
    end = dt.date.fromisoformat(args.date) if args.date else today
    if end > today:
        raise ValueError("--date cannot be in the future")
    if not 1 <= args.lookback_days <= 366:
        raise ValueError("--lookback-days must be between 1 and 366")
    if not math.isfinite(args.max_cloud_cover) or not 0 <= args.max_cloud_cover <= 100:
        raise ValueError("--max-cloud-cover must be between 0 and 100")
    start = end - dt.timedelta(days=args.lookback_days - 1)
    return {"from": f"{start}T00:00:00Z", "to": f"{end}T23:59:59.999Z"}


class AuthenticationError(RuntimeError):
    """Credentials or access were rejected; do not silently skip every day."""


def post(session, url, attempts=3, **kwargs):
    """Retry transient failures without exposing credentials in error output.

    Rate-limit (429) responses wait for the server's Retry-After instead of using
    up attempts, so parallel requests slow down rather than fail.
    """
    attempt = waits = 0
    while True:
        try:
            response = session.post(url, timeout=(15, 120), **kwargs)
        except requests.RequestException:
            status = None
        else:
            if response.ok:
                return response
            status = response.status_code
            retry_after = response.headers.get("Retry-After")
            response.close()
            if status == 429 and waits < RATE_LIMIT_WAITS:
                waits += 1
                time.sleep(rate_limit_delay(retry_after, waits))
                continue
        attempt += 1
        if status is None:
            if attempt == attempts:
                raise RuntimeError(f"Could not connect to Copernicus Data Space after {attempts} attempts")
        elif status not in (429, 500, 502, 503, 504) or attempt == attempts:
            hint = "Check your CDSE OAuth credentials." if status in (401, 403) else "Check your request and CDSE account quota."
            error_type = AuthenticationError if status in (401, 403) else RuntimeError
            raise error_type(f"Copernicus Data Space returned HTTP {status}. {hint}")
        time.sleep(2 ** (attempt - 1))


def rate_limit_delay(retry_after, waits):
    """Seconds to wait after a 429; Sentinel Hub's Retry-After is in milliseconds."""
    try:
        delay = max(0.0, float(retry_after) / 1000)
    except (TypeError, ValueError):
        delay = min(60, 2 ** waits)
    # Jitter keeps parallel workers from retrying in lockstep.
    return delay + random.uniform(0, 1)


class TokenProvider:
    def __init__(self):
        self.lock = threading.Lock()
        self.token = None
        self.expires = 0

    def get(self, session):
        with self.lock:
            if self.token and time.monotonic() < self.expires:
                return self.token
            client_id, client_secret = read_credentials()
            if not client_id or not client_secret:
                raise AuthenticationError(
                    "Sentinel-2 requires CDSE_CLIENT_ID and CDSE_CLIENT_SECRET "
                    "in the project .env file; see README.md."
                )
            with post(session, TOKEN_URL, data={
                "grant_type": "client_credentials", "client_id": client_id,
                "client_secret": client_secret,
            }) as response:
                data = response.json()
            self.token = data.get("access_token")
            if not self.token:
                raise AuthenticationError("Copernicus authentication returned no access token")
            self.expires = time.monotonic() + max(1, float(data.get("expires_in", 300)) - 30)
            return self.token


def acquisition_dates(bbox, start, end, max_cloud_cover=100, provider=None):
    """Return UTC dates with a Sentinel-2 L2A scene over bbox that passes the cloud filter.

    Process API requests are charged in full even when no scene exists and the
    image comes back empty, so callers can skip those dates. The catalog uses the
    same tile-level cloud metadata as the Process API's maxCloudCoverage.
    """
    provider = provider or TokenProvider()
    body = {
        "bbox": list(bbox), "collections": ["sentinel-2-l2a"],
        "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
        "fields": {"include": ["properties.datetime"],
                   "exclude": ["assets", "links", "geometry", "bbox"]},
        "limit": 100,
    }
    if max_cloud_cover < 100:
        body.update({"filter": f"eo:cloud_cover <= {max_cloud_cover}", "filter-lang": "cql2-text"})
    dates = set()
    with requests.Session() as session:
        while True:
            session.headers.update({"Authorization": f"Bearer {provider.get(session)}"})
            with post(session, CATALOG_URL, json=body) as response:
                page = response.json()
            dates.update(dt.date.fromisoformat(item["properties"]["datetime"][:10])
                         for item in page["features"])
            next_token = page.get("context", {}).get("next")
            if next_token is None:
                return dates
            body["next"] = next_token


def fetch_tile(payload, size, attempts, provider):
    """Download and decode one Process API tile, retrying failed or invalid responses."""
    # Each tile has its own session: requests.Session is not shared between threads.
    with requests.Session() as session:
        for attempt in range(attempts):
            try:
                session.headers.update({"Authorization": f"Bearer {provider.get(session)}"})
                with post(session, PROCESS_URL, attempts=1, json=payload) as response:
                    with Image.open(BytesIO(response.content)) as tile:
                        tile.verify()
                    tile = Image.open(BytesIO(response.content))
                    tile.load()
                    if tile.format != "PNG" or tile.size != size or tile.mode != "RGBA":
                        tile.close()
                        raise RuntimeError("Copernicus returned an unexpected image format or size")
                    return tile
            except AuthenticationError:
                raise
            except (RuntimeError, OSError, SyntaxError, ValueError) as error:
                if attempt == attempts - 1:
                    raise RuntimeError(f"Sentinel-2 tile failed after {attempts} attempts: {error}") from None
                time.sleep(2 ** attempt)


def fetch_rgba(bbox, size, interval, max_cloud_cover=100, attempts=3, provider=None, workers=None):
    """Download tiled observations concurrently, retaining transparent gaps and empty days."""
    provider = provider or TokenProvider()
    workers = workers or TILE_WORKERS
    width, height = size
    west, south, east, north = bbox
    tiles = []
    for y in range(0, height, TILE_SIZE):
        for x in range(0, width, TILE_SIZE):
            tw, th = min(TILE_SIZE, width - x), min(TILE_SIZE, height - y)
            tile_bbox = [
                west + (east - west) * x / width,
                north - (north - south) * (y + th) / height,
                west + (east - west) * (x + tw) / width,
                north - (north - south) * y / height,
            ]
            payload = {
                "input": {
                    "bounds": {"bbox": tile_bbox, "properties": {
                        "crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"}},
                    "data": [{"type": "sentinel-2-l2a", "dataFilter": {
                        "timeRange": interval, "maxCloudCoverage": max_cloud_cover,
                        "mosaickingOrder": "leastCC"}}],
                },
                "output": {"width": tw, "height": th, "responses": [{
                    "identifier": "default", "format": {"type": "image/png"}}]},
                "evalscript": EVALSCRIPT,
            }
            tiles.append(((x, y), (tw, th), payload))
    progress_add_total(len(tiles))
    image = Image.new("RGBA", size)
    executor = ThreadPoolExecutor(max_workers=min(workers, len(tiles)))
    try:
        futures = {executor.submit(fetch_tile, payload, tile_size, attempts, provider): origin
                   for origin, tile_size, payload in tiles}
        # Paste in completion order; each tile owns a fixed rectangle.
        for future in as_completed(futures):
            tile = future.result()
            image.paste(tile, futures[future])
            tile.close()
            progress_advance()
    finally:
        # On failure drop queued tiles; requests already running finish first.
        executor.shutdown(wait=True, cancel_futures=True)
    return image


def fetch_image(args):
    bbox, size = request_region(args)
    interval = date_range(args)
    if args.span_km is not None:
        print(f"Sentinel-2 output: {size[0]} x {size[1]} pixels ({args.span_km * 1000 / size[0]:.1f} m/pixel)")
    else:
        print(f"Sentinel-2 output: {size[0]} x {size[1]} pixels")
    print(f"Fetching Sentinel-2 imagery: {interval['from']} to {interval['to']}")
    image = fetch_rgba(bbox, size, interval, args.max_cloud_cover,
                       workers=getattr(args, "tile_workers", None))
    alpha = image.getchannel("A")
    if not alpha.getbbox():
        raise RuntimeError("No Sentinel-2 imagery matched. Increase --lookback-days or --max-cloud-cover, or choose another location/date.")
    if alpha.getextrema()[0] < 255:
        print("Some areas have no matching observations and will appear black.")
    background = Image.new("RGB", image.size)
    background.paste(image, mask=alpha)
    return background
