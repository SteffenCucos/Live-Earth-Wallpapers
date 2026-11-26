"""Stars and nebulae from NASA SkyView (https://skyview.gsfc.nasa.gov).

SkyView resamples whole-sky surveys to any position and field of view. A colour
composite fetches one survey band per colour channel as raw FITS data and stretches
each the way astronomical images usually are: the sky background goes to black and
an inverse hyperbolic sine compresses bright stars, so faint nebulae stay visible.

  wise   Infrared from NASA's WISE satellite; covers the whole sky.
  galex  Ultraviolet from NASA's GALEX satellite; most of the sky away from the
         Milky Way's plane.
  dss2   Visible light from the ground-based Digitized Sky Survey's photographic
         plates; covers the whole sky.
"""

import json
import math
import re
import time
from urllib.parse import quote, urlencode

import numpy as np
import requests
from PIL import Image

from utils import progress_add_total, progress_advance

QUERY_URL = "https://skyview.gsfc.nasa.gov/current/cgi/runquery.pl"
NED_URL = "https://ned.ipac.caltech.edu/srs/ObjectLookup"
# "RA,Dec" or "RA Dec" in degrees.
COORDINATES = re.compile(r"\s*([-+]?\d+(?:\.\d*)?)\s*[,\s]\s*([-+]?\d+(?:\.\d*)?)\s*")
# The SkyView survey for each colour channel (red, green, blue), and the survey's own
# pixel size in arcseconds, so each image pixel is one survey pixel. A None channel
# averages the other two, for surveys with only two bands.
COMPOSITES = {
    "wise": (("WISE 12", "WISE 4.6", "WISE 3.4"), 1.375),
    "galex": (("GALEX Near UV", None, "GALEX Far UV"), 1.5),
    "dss2": (("DSS2 Red", None, "DSS2 Blue"), 1.0),
}
DEFAULT_COMPOSITE, DEFAULT_TARGET, DEFAULT_FOV = "wise", "M42", 2.0
MAX_FOV = 60
# The largest image tried against SkyView: 10800 x 6075, a 3-degree DSS2 field, at
# 262 MB and about three minutes per band. Larger fields use coarser pixels instead.
MAX_PIXELS = 10800 * 6075
# How strongly bright stars are compressed; higher shows fainter nebulosity.
STRETCH = 12
# SkyView often answers a valid request with its "no data" placeholder when its
# servers are busy, so bands are fetched one at a time and retried after growing pauses.
ATTEMPTS = 6
RETRY_PAUSES = (5, 10, 20, 30, 30)  # seconds


def request_size(args):
    """Return output (width, height) for args.fov, the FULL width in degrees."""
    composite = args.colorMode or DEFAULT_COMPOSITE
    if composite not in COMPOSITES:
        raise ValueError(f"SkyView composites are {', '.join(COMPOSITES)}")
    if not math.isfinite(args.fov) or not 0 < args.fov <= MAX_FOV:
        raise ValueError(f"--fov must be more than 0 and at most {MAX_FOV} degrees")
    ratio = getattr(args, "aspect_ratio", None)
    if (args.width is None) != (args.height is None):
        raise ValueError("For SkyView, supply both --width and --height as an aspect ratio, or use --aspect-ratio")
    if ratio is None and args.width is not None:
        if min(args.width, args.height) <= 0:
            raise ValueError("--width and --height must be positive")
        ratio = args.width / args.height
    ratio = ratio or 16 / 9

    def pixels(value):
        # Halves round up, as in the GUI's JavaScript, so both show the same size.
        return max(1, math.floor(value + 0.5))

    width = pixels(args.fov * 3600 / COMPOSITES[composite][1])
    height = pixels(width / ratio)
    if width * height > MAX_PIXELS:
        # Same field with coarser pixels, rounded down to stay within the limit.
        shrink = math.sqrt(MAX_PIXELS / (width * height))
        width, height = max(1, math.floor(width * shrink)), max(1, math.floor(height * shrink))
    return width, height


def read_header(data):
    """Return a FITS file's header values by keyword, and where its data starts."""
    if not data.startswith(b"SIMPLE"):
        raise ValueError("SkyView did not return a FITS image")
    header, offset = {}, 0
    while "END" not in header:
        block = data[offset:offset + 2880]
        if len(block) < 2880:
            raise ValueError("SkyView returned an incomplete FITS header")
        offset += 2880
        for start in range(0, 2880, 80):
            card = block[start:start + 80].decode("ascii", "replace")
            key = card[:8].strip()
            if key == "END":
                header["END"] = True
                break
            if card[8:10] == "= ":
                header[key] = card[10:].split("/")[0].strip()
    return header, offset


def read_fits(data):
    """Return a FITS file's image as float32 rows, top row first; None for SkyView's no-data placeholder."""
    header, offset = read_header(data)
    if int(header.get("NAXIS", 0)) != 2:
        return None
    width, height = int(header["NAXIS1"]), int(header["NAXIS2"])
    dtype = {8: ">u1", 16: ">i2", 32: ">i4", -32: ">f4", -64: ">f8"}[int(header["BITPIX"])]
    pixels = np.frombuffer(data, dtype=dtype, count=width * height, offset=offset).astype(np.float32)
    pixels = pixels * float(header.get("BSCALE", 1)) + float(header.get("BZERO", 0))
    # FITS stores the bottom row first.
    return pixels.reshape(height, width)[::-1]


def skyview_get(params, timeout):
    """GET SkyView's query page; spaces must be sent as %20, as it reads "+" literally in names."""
    return requests.get(QUERY_URL, params=urlencode(params, quote_via=quote), timeout=timeout)


def resolve(target):
    """Return (RA, Dec) in degrees for an object name, or for RA,Dec in degrees.

    NED answers quickly for galaxies and Messier and NGC objects. Names it doesn't
    know, such as many stars and nebula nicknames, go to SkyView, which reports the
    position it resolved in a one-pixel image's header.
    """
    match = COORDINATES.fullmatch(target)
    if match:
        ra, dec = map(float, match.groups())
        if not (0 <= ra < 360 and -90 <= dec <= 90):
            raise ValueError("RA must be from 0 to 360 degrees and Dec from -90 to 90")
        return ra, dec
    try:
        with requests.post(NED_URL, data={"json": json.dumps({"name": {"v": target}})}, timeout=(10, 30)) as response:
            response.raise_for_status()
            position = (response.json().get("Preferred") or {}).get("Position") or {}
        if all(isinstance(position.get(key), (int, float)) for key in ("RA", "Dec")):
            return float(position["RA"]), float(position["Dec"])
    except (requests.RequestException, ValueError):
        pass
    params = {"Position": target, "Survey": "DSS2 Red", "Pixels": "1", "Size": "0.01", "Return": "FITS"}
    with skyview_get(params, (15, 60)) as response:
        response.raise_for_status()
        body = response.content
    if not body.startswith(b"SIMPLE"):
        raise ValueError(f"Couldn't find {target}")
    header, _ = read_header(body)
    if "CRVAL1" not in header:
        raise RuntimeError("SkyView is busy; try again shortly")
    return float(header["CRVAL1"]), float(header["CRVAL2"])


def fetch_band(survey, target, size, field):
    """Download one survey band covering field (degrees wide, high) at size pixels."""
    params = {"Position": target, "Survey": survey, "Pixels": f"{size[0]},{size[1]}",
              "Size": f"{field[0]:.6f},{field[1]:.6f}", "Coordinates": "J2000",
              "Projection": "Tan", "Return": "FITS"}
    problem = None
    for attempt in range(ATTEMPTS):
        try:
            with skyview_get(params, (15, 600)) as response:
                response.raise_for_status()
                content_type, body = response.headers.get("Content-Type", ""), response.content
        except requests.RequestException as error:
            problem = f"could not download {survey} from SkyView ({error})"
        else:
            if "html" in content_type:
                # SkyView reports errors as a web page. An unknown target won't change on a
                # retry; anything else is usually a busy server.
                reason = re.search(r"Reason:\s*\[(.+?)\]", body.decode("latin-1"))
                if reason and "recognize target" in reason.group(1):
                    raise ValueError(reason.group(1))
                problem = f"SkyView could not make the {survey} image ({reason.group(1) if reason else 'server error'})"
            else:
                try:
                    band = read_fits(body)
                except (ValueError, KeyError) as error:
                    problem = f"SkyView sent an unreadable {survey} image ({error})"
                else:
                    if band is not None and band.shape == (size[1], size[0]):
                        progress_advance()
                        return band
                    problem = f"SkyView has no {survey} data around {target}"
        if attempt < ATTEMPTS - 1:
            pause = RETRY_PAUSES[attempt]
            print(f"{problem}; retrying in {pause} s (attempt {attempt + 2} of {ATTEMPTS})", flush=True)
            time.sleep(pause)
    raise RuntimeError(f"{problem} after {ATTEMPTS} attempts; SkyView may be busy, so try again later")


def fill_missing(band):
    """Fill each patch of missing pixels with the average of the pixels around it.

    WISE leaves saturated pixels, such as bright nebula cores, empty; they are
    surrounded by bright sky, so they fill bright instead of showing as holes.
    """
    missing = ~np.isfinite(band)
    if not missing.any():
        return band
    import cv2

    count, labels = cv2.connectedComponents(missing.astype(np.uint8), connectivity=8)
    # Each pixel bordering a patch takes that patch's label.
    grown = cv2.dilate(labels.astype(np.float32), np.ones((3, 3), np.uint8)).astype(np.int64)
    edge = ~missing & (grown > 0)
    totals = np.bincount(grown[edge], weights=band[edge], minlength=count)
    sizes = np.bincount(grown[edge], minlength=count)
    averages = np.divide(totals, sizes, out=np.zeros(count), where=sizes > 0)
    filled = band.copy()
    filled[missing] = averages[labels[missing]]
    return filled


def stretch(band):
    """Map a band to 0-1: the sky background to black, the brightest stars to white, asinh between."""
    sample = band[::4, ::4]
    sample = sample[np.isfinite(sample)]
    if not sample.size:
        return np.zeros(band.shape, np.float32)
    low, high = np.percentile(sample, (10, 99.9))
    if high <= low:
        return np.zeros(band.shape, np.float32)
    scaled = np.clip((np.nan_to_num(band, nan=low) - low) / (high - low), 0, 1)
    return (np.arcsinh(STRETCH * scaled) / np.arcsinh(STRETCH)).astype(np.float32)


def compose(bands, surveys):
    """Return an RGB image from raw survey bands (by survey name), one survey per colour channel.

    Where any band is missing pixels, as WISE is in saturated cores, the bands disagree
    and show stripes, so those pixels fade to white like an overexposed photograph.
    """
    missing = np.zeros(next(iter(bands.values())).shape, bool)
    stretched = {}
    for survey, band in bands.items():
        missing |= ~np.isfinite(band)
        stretched[survey] = stretch(fill_missing(band))
    channels = [stretched[survey] if survey else None for survey in surveys]
    present = [channel for channel in channels if channel is not None]
    rgb = np.stack([channel if channel is not None else sum(present) / len(present) for channel in channels], axis=-1)
    if missing.any():
        import cv2

        # Widen and soften the patches, in proportion to the image, so their colour fringes go too.
        radius = max(2, round(missing.shape[1] / 400))
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
        blend = cv2.GaussianBlur(cv2.dilate(missing.astype(np.uint8), kernel).astype(np.float32), (0, 0), radius)[..., None]
        rgb = rgb * (1 - blend) + blend
    return Image.fromarray(np.round(np.clip(rgb, 0, 1) * 255).astype(np.uint8), "RGB")


def fetch_image(args):
    composite = args.colorMode or DEFAULT_COMPOSITE
    surveys, _ = COMPOSITES[composite]
    width, height = request_size(args)
    field = (args.fov, args.fov * height / width)
    native = COMPOSITES[composite][1]
    scale = args.fov * 3600 / width
    print(f"SkyView {composite}: {width} x {height} pixels ({scale:.4g} arcsec/pixel), "
          f"{field[0]:g} x {field[1]:.3g} degrees around {args.target}; {width * height * 4 / 1e6:.0f} MB per band")
    if scale > native * 1.001:
        print(f"Wider than SkyView's tested limit at full detail ({native:g} arcsec/pixel), so pixels are coarser", flush=True)
    wanted = [survey for survey in surveys if survey]
    progress_add_total(len(wanted))
    return compose({survey: fetch_band(survey, args.target, (width, height), field) for survey in wanted}, surveys)
