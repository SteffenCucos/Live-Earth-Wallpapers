"""Preview images as framed prints on a living-room wall, at their true printed size.

A print's size is its pixel dimensions divided by the print resolution: a
24000 x 13500 render prints 80 x 45 in (203 x 114 cm) at 300 DPI and half that
at 600 DPI. The room is drawn to the same scale, with the frame hung above an
84 in (213 cm) sofa and an average man (175 cm) and woman (162 cm) standing
beside it, so the preview shows how large the print will be.

Example:

    python room_preview.py --dpi 300 --dpi 600 --frame oak \\
        gui_outputs/image/levant/backgroundImage.png

writes backgroundImage_room_300dpi.jpg and backgroundImage_room_600dpi.jpg
beside the image. Lengths accept in, cm or mm, and are inches without a unit.

The local GUI draws the same room in the browser with gui/room_preview.js; keep
the two in step when changing how the room looks.
"""

import argparse
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

# Sources are this project's own renders, often hundreds of megapixels each.
Image.MAX_IMAGE_PIXELS = None

MIN_DPI, MAX_DPI = 100, 1200
CM_PER_INCH = 2.54

# Room measurements are in inches, the unit DPI counts in. x runs right from the
# middle of the wall, y up from the floor, and depth out from the wall toward the
# camera, which looks straight at the wall from eye height.
EYE_HEIGHT = 60
SOFA_WIDTH, SOFA_DEPTH, SOFA_HEIGHT = 84, 36, 33
# The frame's bottom edge hangs this far above the sofa back.
HANG_GAP = 9
MIN_WALL_WIDTH, MIN_WALL_HEIGHT = 170, 96
LAMP_DEPTH = 10
PLANK_WIDTH = 5
ASPECT = 3 / 2
FLOOR_SHARE = 0.2  # of the preview's height
# Drawn at this multiple of the output size, then reduced, to smooth every edge.
SUPERSAMPLE = 2
LIGHT = np.array((-0.45, 0.8, 0.55)) / np.linalg.norm((-0.45, 0.8, 0.55))

# Moulding colour and how strongly its grain shows.
FRAMES = {
    "black": ((36, 35, 34), 0.04),
    "white": ((236, 234, 229), 0.015),
    "oak": ((178, 136, 90), 0.09),
    "walnut": ((94, 62, 42), 0.1),
}
WALL = (225, 220, 210)
BASEBOARD = (238, 236, 230)
FLOOR = (146, 104, 68)
MAT = (246, 244, 239)
SOFA = (86, 96, 103)
SOFA_LEGS = (60, 42, 30)
LAMP_SHADE = (243, 233, 212)
LAMP_METAL = (48, 46, 44)
# Average adult heights.
MAN_HEIGHT, WOMAN_HEIGHT = 175 / CM_PER_INCH, 162 / CM_PER_INCH
# Widest point of a figure, arms included, as a fraction of its height.
PERSON_HALF_WIDTH = 0.15
# The people are seen from behind, looking at the wall, so they read as visitors
# admiring the print. Each figure is a list of (colour, kind, points) parts painted in
# order, in fractions of the person's height: x out from their middle, y up from the
# floor. A "half" is the right half of one shape, mirrored for its left; a "pair" is
# the right one of two mirrored shapes; an "ellipse" is (centre x, centre y, half width,
# half height). The top of the hair is the top of the person's height.
MAN_SKIN, MAN_HAIR = (156, 108, 80), (48, 38, 32)
MAN_SWEATER, MAN_JEANS, MAN_SHOES = (118, 134, 108), (70, 88, 116), (46, 40, 38)
MAN = [
    (MAN_JEANS, "half", [(0.080, 0.570), (0.097, 0.520), (0.100, 0.470), (0.094, 0.400), (0.084, 0.300),
                         (0.080, 0.200), (0.078, 0.045), (0.010, 0.045), (0.012, 0.200), (0.014, 0.300),
                         (0.013, 0.400), (0.006, 0.452), (0.000, 0.460)]),
    (MAN_SHOES, "pair", [(0.080, 0.047), (0.084, 0.022), (0.080, 0.003), (0.072, 0.000), (0.014, 0.000),
                         (0.008, 0.003), (0.006, 0.022), (0.010, 0.047)]),
    (MAN_SKIN, "half", [(0.033, 0.905), (0.038, 0.838), (0.000, 0.832)]),
    (MAN_SKIN, "ellipse", (0, 0.934, 0.046, 0.066)),
    (MAN_SKIN, "pair", [(0.043, 0.946), (0.051, 0.948), (0.055, 0.932), (0.053, 0.910), (0.045, 0.904)]),
    (MAN_HAIR, "half", [(0.000, 1.000), (0.030, 0.995), (0.044, 0.975), (0.049, 0.945), (0.048, 0.915),
                        (0.040, 0.892), (0.022, 0.880), (0.000, 0.876)]),
    (MAN_SWEATER, "half", [(0.000, 0.852), (0.040, 0.848), (0.078, 0.834), (0.110, 0.818), (0.116, 0.785),
                           (0.110, 0.730), (0.102, 0.670), (0.094, 0.610), (0.098, 0.560), (0.100, 0.530),
                           (0.000, 0.526)]),
    (MAN_SWEATER, "pair", [(0.096, 0.828), (0.122, 0.818), (0.138, 0.794), (0.144, 0.740), (0.144, 0.650),
                           (0.142, 0.570), (0.139, 0.508), (0.108, 0.506), (0.104, 0.570), (0.100, 0.650),
                           (0.094, 0.730), (0.092, 0.790)]),
    (MAN_SKIN, "pair", [(0.110, 0.512), (0.138, 0.512), (0.141, 0.470), (0.135, 0.420), (0.125, 0.396),
                        (0.114, 0.404), (0.108, 0.450)]),
]
WOMAN_SKIN, WOMAN_HAIR = (214, 166, 134), (112, 70, 44)
WOMAN_DRESS, WOMAN_SHOES = (80, 124, 128), (70, 48, 40)
WOMAN = [
    (WOMAN_SKIN, "pair", [(0.056, 0.370), (0.064, 0.300), (0.068, 0.220), (0.058, 0.120), (0.046, 0.045),
                          (0.010, 0.045), (0.010, 0.120), (0.010, 0.220), (0.010, 0.300), (0.012, 0.370)]),
    (WOMAN_SHOES, "pair", [(0.048, 0.047), (0.052, 0.022), (0.048, 0.003), (0.042, 0.000), (0.014, 0.000),
                           (0.008, 0.003), (0.006, 0.022), (0.010, 0.047)]),
    (WOMAN_DRESS, "half", [(0.000, 0.846), (0.040, 0.842), (0.074, 0.832), (0.100, 0.818), (0.103, 0.780),
                           (0.097, 0.720), (0.080, 0.632), (0.090, 0.575), (0.105, 0.480), (0.118, 0.400),
                           (0.126, 0.352), (0.090, 0.344), (0.000, 0.340)]),
    (WOMAN_SKIN, "pair", [(0.090, 0.760), (0.132, 0.760), (0.134, 0.700), (0.133, 0.640), (0.130, 0.570),
                          (0.127, 0.505), (0.130, 0.462), (0.122, 0.408), (0.110, 0.402), (0.102, 0.440),
                          (0.102, 0.505), (0.098, 0.570), (0.094, 0.640), (0.088, 0.700)]),
    (WOMAN_DRESS, "pair", [(0.090, 0.826), (0.114, 0.816), (0.130, 0.792), (0.136, 0.745), (0.136, 0.715),
                           (0.090, 0.712), (0.088, 0.770)]),
    (WOMAN_HAIR, "half", [(0.000, 1.000), (0.036, 0.992), (0.054, 0.963), (0.062, 0.920), (0.066, 0.860),
                          (0.070, 0.800), (0.066, 0.762), (0.040, 0.748), (0.000, 0.744)]),
]


def length(text):
    """Parse a length such as 2.5, 2.5in, 6cm or 60mm into inches."""
    units = {"in": 1, "cm": 1 / CM_PER_INCH, "mm": 0.1 / CM_PER_INCH}
    cleaned = text.strip().lower()
    unit = next((unit for unit in units if cleaned.endswith(unit)), None)
    try:
        value = float(cleaned[:-len(unit)] if unit else cleaned) * units.get(unit, 1)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid length {text!r}; use e.g. 2.5in, 6cm or 60mm") from None
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError(f"length must be zero or more, not {text!r}")
    return value


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("images", nargs="+", type=Path, help="Rendered images to preview")
    parser.add_argument("--dpi", type=int, action="append",
                        help=f"Print resolution, {MIN_DPI}-{MAX_DPI}; repeat for one preview per value (default: 300)")
    parser.add_argument("--frame", choices=FRAMES, default="black", help="Frame finish (default: black)")
    parser.add_argument("--frame-width", type=length, default=1.25, help="Moulding width (default: 1.25in)")
    parser.add_argument("--mat", type=length, default=2.5,
                        help="Mat border between frame and print; 0 for none (default: 2.5in)")
    parser.add_argument("--width", type=int, default=3000, help="Preview width in pixels (default: 3000)")
    parser.add_argument("--output-dir", type=Path, help="Folder for the previews (default: beside each image)")
    args = parser.parse_args(argv)
    args.dpi = args.dpi or [300]
    outside = [dpi for dpi in args.dpi if not MIN_DPI <= dpi <= MAX_DPI]
    if outside:
        parser.error(f"--dpi must be between {MIN_DPI} and {MAX_DPI}, not {', '.join(map(str, outside))}")
    if args.frame_width <= 0:
        parser.error("--frame-width must be more than zero")
    if not 300 <= args.width <= 10000:
        parser.error("--width must be between 300 and 10000 pixels")
    outputs = [preview_path(image, dpi, args.output_dir) for image in args.images for dpi in args.dpi]
    if len(set(outputs)) < len(outputs):
        parser.error("Some previews would overwrite each other in --output-dir; "
                     "omit it to write each preview beside its image")
    return args


def preview_path(image, dpi, output_dir=None):
    return (output_dir or image.parent) / f"{image.stem}_room_{dpi}dpi.jpg"


def print_size(pixel_size, dpi):
    """Return a print's (width, height) in inches."""
    return pixel_size[0] / dpi, pixel_size[1] / dpi


def load_art(path, max_side):
    """Return an RGB working copy no larger than max_side, and the image's full pixel size."""
    with Image.open(path) as source:
        pixel_size = source.size
        working = source if source.mode in ("RGB", "RGBA", "L") else source.convert("RGBA")
        # Shrinks in place, decoding JPEGs at reduced size where possible.
        working.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        return working.convert("RGB"), pixel_size


class Room:
    """Size the room around a framed print and map room positions to canvas pixels."""

    def __init__(self, framed_size, width):
        framed_width, framed_height = framed_size
        self.frame_bottom = SOFA_HEIGHT + HANG_GAP
        # Keep the lamp clear of frames wider than the sofa.
        self.lamp_x = max(SOFA_WIDTH / 2 + 16, framed_width / 2 + 14)
        # The people stand left of the sofa's front (which perspective widens a little)
        # or of the frame, whichever reaches further.
        beside = max(SOFA_WIDTH / 2 * 1.15, framed_width / 2) + 6
        self.woman_x = -(beside + PERSON_HALF_WIDTH * WOMAN_HEIGHT)
        self.man_x = self.woman_x - PERSON_HALF_WIDTH * (WOMAN_HEIGHT + MAN_HEIGHT) - 3
        left = self.man_x - PERSON_HALF_WIDTH * MAN_HEIGHT - 12
        right = max(self.lamp_x + 9, framed_width / 2) + 12
        wall_height = max(MIN_WALL_HEIGHT, self.frame_bottom + framed_height + max(15, framed_height * 0.15))
        wall_width = max(MIN_WALL_WIDTH, right - left, wall_height / (1 - FLOOR_SHARE) * ASPECT)
        # Aim between the people and the lamp rather than at the frame, so neither is cut off.
        self.camera_x = (left + right) / 2
        self.size = (width, round(width / ASPECT))
        self.ppi = width / wall_width  # canvas pixels per inch, on the wall
        self.floor_y = self.size[1] * (1 - FLOOR_SHARE)
        self.horizon = self.floor_y - EYE_HEIGHT * self.ppi
        # A long lens, so furniture in front of the wall isn't enlarged much beside the print.
        self.distance = wall_width * 1.8
        self.camera = np.array((self.camera_x, EYE_HEIGHT, self.distance))
        # How far into the room the floor reaches at the canvas's bottom edge.
        self.floor_depth = self.distance * (1 - EYE_HEIGHT * self.ppi / (self.size[1] - self.horizon))

    def project(self, x, y, depth=0.0):
        scale = self.ppi * self.distance / (self.distance - depth)
        return self.size[0] / 2 + (x - self.camera_x) * scale, self.horizon + (EYE_HEIGHT - y) * scale


def tint(colour, amount):
    """Lighten toward white (amount > 0) or darken toward black (amount < 0)."""
    target = 255 if amount > 0 else 0
    return tuple(round(channel + (target - channel) * min(abs(amount), 1)) for channel in colour)


def corners(box):
    left, top, right, bottom = box
    return [(left, top), (right, top), (right, bottom), (left, bottom)]


def inset(box, amount):
    left, top, right, bottom = box
    return left + amount, top + amount, right - amount, bottom - amount


def bevel(draw, outer, inner, colour, shades):
    """Fill the band between two boxes as four mitred sides, shaded top, right, bottom, left."""
    (left, top, right, bottom), (in_left, in_top, in_right, in_bottom) = outer, inner
    sides = (
        ((left, top), (right, top), (in_right, in_top), (in_left, in_top)),
        ((right, top), (right, bottom), (in_right, in_bottom), (in_right, in_top)),
        ((right, bottom), (left, bottom), (in_left, in_bottom), (in_right, in_bottom)),
        ((left, bottom), (left, top), (in_left, in_top), (in_left, in_bottom)),
    )
    for side, shade in zip(sides, shades):
        draw.polygon(side, fill=tint(colour, shade))


def cast_shadow(canvas, polygons, blur, strength, offset=(0, 0), box=None):
    """Darken the canvas under polygons, shifted by offset and softened by blur pixels.

    box limits the shadow to that region; by default it covers the softened polygons.
    """
    dx, dy = offset
    if box is None:
        xs = [x + dx for polygon in polygons for x, _ in polygon]
        ys = [y + dy for polygon in polygons for _, y in polygon]
        pad = 3 * blur
        box = (max(0, math.floor(min(xs) - pad)), max(0, math.floor(min(ys) - pad)),
               min(canvas.width, math.ceil(max(xs) + pad)), min(canvas.height, math.ceil(max(ys) + pad)))
    left, top = box[:2]
    mask = Image.new("L", (box[2] - left, box[3] - top))
    draw = ImageDraw.Draw(mask)
    for polygon in polygons:
        draw.polygon([(x + dx - left, y + dy - top) for x, y in polygon], fill=round(255 * strength))
    if blur > 0:
        mask = mask.filter(ImageFilter.GaussianBlur(blur))
    shade = ImageChops.invert(mask).convert("RGB")
    canvas.paste(ImageChops.multiply(canvas.crop(box), shade), box[:2])


def adjust(canvas, box, change):
    """Replace a region with change(float RGB array) of itself."""
    region = change(np.asarray(canvas.crop(box), np.float32))
    canvas.paste(Image.fromarray(np.clip(region, 0, 255).astype(np.uint8)), box[:2])


def fill_gradient(canvas, polygon, top_colour, bottom_colour, outline=None, outline_width=1):
    """Fill a polygon with a top-to-bottom gradient, optionally edged in outline."""
    xs, ys = zip(*polygon)
    left, top = math.floor(min(xs)), math.floor(min(ys))
    size = (math.ceil(max(xs)) - left + 1, math.ceil(max(ys)) - top + 1)
    shifted = [(x - left, y - top) for x, y in polygon]
    mask = Image.new("L", size)
    ImageDraw.Draw(mask).polygon(shifted, fill=255)
    blend = Image.linear_gradient("L").resize(size)
    fill = Image.composite(Image.new("RGB", size, bottom_colour), Image.new("RGB", size, top_colour), blend)
    if outline:
        ImageDraw.Draw(fill).line(shifted + shifted[:1], fill=outline, width=outline_width)
    canvas.paste(fill, (left, top), mask)


def paint_wall(room, rng):
    width, height = room.size
    # Faint plaster mottling and fine grain, so the paint doesn't look flat.
    mottle = Image.fromarray(rng.standard_normal((height // 160 + 2, width // 160 + 2), dtype=np.float32))
    shade = np.asarray(mottle.resize(room.size, Image.Resampling.BICUBIC)) * 1.2
    shade += rng.standard_normal((height, width), dtype=np.float32) * 1.0
    # Warm light from the lamp, strongest on the wall just behind its shade.
    lamp_x, lamp_y = room.project(room.lamp_x, 63)
    y, x = np.ogrid[:height, :width]
    glow = np.exp(-((x - lamp_x) ** 2 + (y - lamp_y) ** 2) / (30 * room.ppi) ** 2).astype(np.float32)
    wall = np.empty((height, width, 3), np.uint8)
    for channel, (base, warmth) in enumerate(zip(WALL, (26, 16, 2))):
        wall[..., channel] = np.clip(base + shade + glow * warmth, 0, 255)
    canvas = Image.fromarray(wall)
    draw = ImageDraw.Draw(canvas)
    top, cap = room.project(0, 4.5)[1], room.project(0, 4)[1]
    draw.rectangle((0, top, width, room.floor_y), fill=BASEBOARD)
    draw.rectangle((0, top, width, cap), fill=tint(BASEBOARD, 0.5))
    return canvas


def paint_floor(canvas, room, rng):
    """Lay planks running out from the wall, with staggered joints."""
    draw = ImageDraw.Draw(canvas)
    seam = tint(FLOOR, -0.35)
    half = room.size[0] / 2 / room.ppi + PLANK_WIDTH
    near_edge = room.floor_depth + 1
    for left in np.arange(room.camera_x - half, room.camera_x + half, PLANK_WIDTH):
        far = -rng.uniform(0, 72)
        while far < near_edge:
            near = min(far + rng.uniform(36, 72), near_edge)
            tone = tint(FLOOR, rng.normal(0, 0.045))
            # Planks start out of sight behind the wall so their joints stagger.
            if near > 0:
                outline = [room.project(x, 0, depth) for x, depth in (
                    (left, max(far, 0)), (left + PLANK_WIDTH, max(far, 0)),
                    (left + PLANK_WIDTH, near), (left, near))]
                draw.polygon(outline, fill=tone, outline=seam)
            far = near
    # Darker where the floor meets the wall.
    top = math.floor(room.floor_y)
    rows = np.arange(top, room.size[1], dtype=np.float32) - room.floor_y
    falloff = 1 - 0.25 * np.exp(-rows / (4 * room.ppi))
    adjust(canvas, (0, top, room.size[0], room.size[1]), lambda region: region * falloff[:, None, None])


def wood_grain(canvas, outer, opening, strength, rng):
    """Streak the moulding along its length, mitred at the corners."""
    left, top, right, bottom = outer
    width, height = right - left, bottom - top

    def streaks(count):
        fine = np.interp(np.arange(count), np.linspace(0, count, count // 2 + 2), rng.normal(0, 1, count // 2 + 2))
        broad = np.interp(np.arange(count), np.linspace(0, count, count // 12 + 2), rng.normal(0, 1, count // 12 + 2))
        return fine * 0.6 + broad

    y, x = np.ogrid[:height, :width]
    along_rows = np.minimum(y, height - 1 - y) < np.minimum(x, width - 1 - x)
    grain = np.where(along_rows, streaks(height)[:, None], streaks(width)[None, :])
    in_left, in_top, in_right, in_bottom = (edge - origin for edge, origin in zip(opening, outer[:2] * 2))
    grain[in_top:in_bottom, in_left:in_right] = 0
    adjust(canvas, outer, lambda region: region * (1 + strength * grain)[..., None])


def paint_frame(canvas, room, art, print_inches, frame, frame_width, mat, rng):
    colour, grain = FRAMES[frame]
    ppi = room.ppi
    art_size = tuple(max(1, round(side * ppi)) for side in print_inches)
    mat_px = round(mat * ppi)
    frame_px = max(1, round(frame_width * ppi))
    outer_width, outer_height = (side + 2 * (mat_px + frame_px) for side in art_size)
    left = round(room.project(0, 0)[0] - outer_width / 2)
    bottom = round(room.project(0, room.frame_bottom)[1])
    outer = (left, bottom - outer_height, left + outer_width, bottom)
    opening = inset(outer, frame_px)
    window = inset(opening, mat_px)

    # Light from the upper left: a soft shadow down and right, and a tight contact shadow.
    cast_shadow(canvas, [corners(outer)], 0.8 * ppi, 0.35, offset=(0.4 * ppi, 0.8 * ppi))
    cast_shadow(canvas, [corners(outer)], 0.12 * ppi, 0.4, offset=(0.05 * ppi, 0.12 * ppi))

    # Moulding: an outer edge sloping to the wall, a flat face, and an inner lip down to the glass.
    draw = ImageDraw.Draw(canvas)
    face = inset(outer, frame_px * 0.15)
    lip = inset(opening, -frame_px * 0.25)
    bevel(draw, outer, face, colour, (0.25, -0.2, -0.45, 0.12))
    draw.polygon(corners(face), fill=colour)
    bevel(draw, lip, opening, colour, (-0.45, 0.12, 0.25, -0.2))
    wood_grain(canvas, outer, opening, grain, rng)
    draw.polygon(corners(opening), fill=MAT)
    canvas.paste(art.resize(art_size, Image.Resampling.LANCZOS), window[:2])
    if mat_px:
        # The mat's cut edge shows as a thin bevel around the print.
        edge = max(1, round(0.12 * ppi))
        bevel(draw, inset(window, -edge), window, MAT, (-0.08, 0.03, 0.06, -0.04))

    # The lip shades the top and left of everything behind the glass.
    in_left, in_top, in_right, in_bottom = opening
    band = frame_px * 0.3 + 0.1 * ppi
    cast_shadow(canvas, [[(in_left, in_top), (in_right, in_top), (in_right, in_top + band),
                          (in_left + band, in_top + band), (in_left + band, in_bottom), (in_left, in_bottom)]],
                band / 2, 0.35, box=opening)

    # A faint diagonal reflection on the glass.
    height, width = opening[3] - opening[1], opening[2] - opening[0]
    y, x = np.ogrid[0:1:height * 1j, 0:1:width * 1j]
    across = 0.6 * x + 0.4 * y
    sheen = 12 * np.clip(1 - np.abs(across - 0.3) / 0.18, 0, 1) ** 2 + 6 * (1 - across)
    adjust(canvas, opening, lambda region: region + sheen[..., None])


def smooth(points, steps=6):
    """Round a closed outline with a Catmull-Rom curve, which still passes through every point."""
    p1 = np.array(points, dtype=float)
    p0, p2, p3 = np.roll(p1, 1, 0), np.roll(p1, -1, 0), np.roll(p1, -2, 0)
    t = np.linspace(0, 1, steps, endpoint=False)[:, None, None]
    curve = 0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t ** 2
                   + (3 * p1 - p0 - 3 * p2 + p3) * t ** 3)
    return curve.transpose(1, 0, 2).reshape(-1, 2)


def paint_person(canvas, room, parts, height, x):
    """Draw a person height inches tall, seen from behind, standing at the wall at x.

    On the wall itself, they are drawn at exactly the print's scale.
    """
    def mirrored(half):
        # The halves start or end on the middle line; don't repeat those points.
        return half + [(-across, up) for across, up in reversed(half) if across]

    def place(outline, mirror=1):
        return [room.project(x + mirror * across * height, up * height) for across, up in smooth(outline)]

    shapes = []
    for colour, kind, points in parts:
        if kind == "ellipse":
            centre_x, centre_y, half_width, half_height = points
            shapes.append((colour, place([(centre_x + half_width * math.cos(angle), centre_y + half_height * math.sin(angle))
                                          for angle in np.linspace(0, 2 * math.pi, 32, endpoint=False)])))
        elif kind == "half":
            shapes.append((colour, place(mirrored(points))))
        else:
            shapes += [(colour, place(points)), (colour, place(points, -1))]
    outlines = [outline for _, outline in shapes]

    # A soft, offset shadow, as if standing a step in front of the wall, and one at their feet.
    cast_shadow(canvas, outlines, 4 * room.ppi, 0.16, offset=(2.5 * room.ppi, 1.5 * room.ppi))
    feet = [room.project(x + 0.11 * height * math.cos(angle), 0, 5 + 4 * math.sin(angle))
            for angle in np.linspace(0, 2 * math.pi, 32, endpoint=False)]
    cast_shadow(canvas, [feet], 1.5 * room.ppi, 0.45)

    xs = [point[0] for outline in outlines for point in outline]
    ys = [point[1] for outline in outlines for point in outline]
    left, top = math.floor(min(xs)), math.floor(min(ys))
    size = (math.ceil(max(xs)) - left + 1, math.ceil(max(ys)) - top + 1)
    # Lit from the upper left like the rest of the room: lighter on the left side.
    blend = Image.linear_gradient("L").rotate(90).resize(size)
    fills = {}
    for colour, outline in shapes:
        if colour not in fills:
            fills[colour] = Image.composite(Image.new("RGB", size, tint(colour, -0.12)),
                                            Image.new("RGB", size, tint(colour, 0.1)), blend)
        mask = Image.new("L", size)
        ImageDraw.Draw(mask).polygon([(px - left, py - top) for px, py in outline], fill=255)
        canvas.paste(fills[colour], (left, top), mask)


def paint_lamp(canvas, room):
    x = room.lamp_x

    def ring(radius, y, steps=48):
        return [room.project(x + radius * math.cos(angle), y, LAMP_DEPTH + radius * math.sin(angle))
                for angle in np.linspace(0, 2 * math.pi, steps, endpoint=False)]

    cast_shadow(canvas, [ring(8, 0)], 1.5 * room.ppi, 0.45)
    draw = ImageDraw.Draw(canvas)
    draw.polygon(ring(6, 0), fill=LAMP_METAL)
    draw.polygon(ring(6, 1), fill=tint(LAMP_METAL, 0.2))
    draw.polygon([room.project(x + side, y, LAMP_DEPTH) for side, y in ((-0.4, 1), (0.4, 1), (0.4, 58), (-0.4, 58))],
                 fill=tint(LAMP_METAL, 0.1))
    # The shade's top edge reads straight at eye height; its bottom rim curves toward the camera.
    front_rim = [room.project(x + 9 * math.cos(angle), 56, LAMP_DEPTH + 9 * math.sin(angle))
                 for angle in np.linspace(0, math.pi, 24)]
    shade = [room.project(x - 7, 69, LAMP_DEPTH), room.project(x + 7, 69, LAMP_DEPTH)] + front_rim
    # Lit from inside, brightest toward the open bottom.
    fill_gradient(canvas, shade, tint(LAMP_SHADE, -0.06), tint(LAMP_SHADE, 0.4))


def sofa_boxes():
    """Return (x0, x1, y0, y1, far depth, near depth, colour) boxes for a three-seat sofa."""
    half, arm = SOFA_WIDTH / 2, 7
    inner = half - arm
    seat = 2 * inner / 3
    boxes = [
        (-half, half, 4, SOFA_HEIGHT - 3, 0, 9, SOFA),
        (-inner, inner, 4, 12, 9, SOFA_DEPTH - 2, SOFA),
        (-half, -inner, 4, 25, 0, SOFA_DEPTH, SOFA),
        (inner, half, 4, 25, 0, SOFA_DEPTH, SOFA),
    ]
    for index in range(3):
        left = -inner + index * seat
        boxes.append((left + 0.4, left + seat - 0.4, 16, SOFA_HEIGHT, 9, 16, tint(SOFA, 0.04)))
        boxes.append((left + 0.4, left + seat - 0.4, 12, 19, 16, SOFA_DEPTH - 0.5, tint(SOFA, 0.04)))
    for left in (-half + 1, half - 3):
        boxes.append((left, left + 2, 0, 4, SOFA_DEPTH - 3, SOFA_DEPTH - 1, SOFA_LEGS))
    return boxes


def paint_sofa(canvas, room):
    half = SOFA_WIDTH / 2
    # Contact shadow on the wall behind the back, and a soft pool on the floor beneath.
    wall_outline = [room.project(x, y) for x, y in ((-half, 4), (half, 4), (half, SOFA_HEIGHT - 3), (-half, SOFA_HEIGHT - 3))]
    cast_shadow(canvas, [wall_outline], 3 * room.ppi, 0.35, offset=(1.2 * room.ppi, 0.8 * room.ppi))
    floor_outline = [room.project(x, 0, depth) for x, depth in
                     ((-half - 1, 0), (half + 1, 0), (half + 1, SOFA_DEPTH + 1), (-half - 1, SOFA_DEPTH + 1))]
    cast_shadow(canvas, [floor_outline], 2.5 * room.ppi, 0.6)

    faces = []
    for x0, x1, y0, y1, far, near, colour in sofa_boxes():
        # Each face with how much lighter its top and bottom edges look on screen, so
        # fronts round over into shadow below and tops catch light at their front edge.
        for normal, points, (top_shift, bottom_shift) in (
            ((0, 0, 1), ((x0, y0, near), (x1, y0, near), (x1, y1, near), (x0, y1, near)), (0.06, -0.14)),
            ((0, 1, 0), ((x0, y1, far), (x1, y1, far), (x1, y1, near), (x0, y1, near)), (-0.06, 0.05)),
            ((-1, 0, 0), ((x0, y0, far), (x0, y1, far), (x0, y1, near), (x0, y0, near)), (0.02, -0.12)),
            ((1, 0, 0), ((x1, y0, far), (x1, y1, far), (x1, y1, near), (x1, y0, near)), (0.02, -0.12)),
        ):
            points = np.array(points, dtype=float)
            centre = points.mean(axis=0)
            if np.dot(normal, room.camera - centre) <= 0:
                continue
            brightness = (0.5 + 0.6 * max(0.0, float(np.dot(normal, LIGHT)))) / (0.5 + 0.6 * LIGHT[2])
            lit = tint(colour, brightness - 1)
            faces.append((np.linalg.norm(room.camera - centre), points,
                          tint(lit, top_shift), tint(lit, bottom_shift), tint(lit, -0.18)))
    # Paint far faces first so nearer ones cover them.
    for _, points, top_colour, bottom_colour, seam in sorted(faces, key=lambda face: -face[0]):
        fill_gradient(canvas, [room.project(*point) for point in points], top_colour, bottom_colour,
                      seam, max(1, round(0.06 * room.ppi)))


def light(image):
    """Fall off away from a window beyond the top left, and darken toward the corners."""
    width, height = image.size
    y, x = np.ogrid[0:1:height * 1j, 0:1:width * 1j]
    window = np.hypot(x + 0.2, (y + 0.3) * height / width)
    edges = ((x - 0.5) ** 2 + (y - 0.5) ** 2) / 0.5
    factor = (1.04 - 0.16 * window / window.max() - 0.1 * edges).astype(np.float32)
    lit = np.asarray(image, np.float32) * factor[..., None]
    return Image.fromarray(np.clip(lit, 0, 255).astype(np.uint8))


def render_room_preview(art, dpi=300, frame="black", mat=2.5, frame_width=1.25, width=3000, pixel_size=None):
    """Return a width-pixel picture of art framed on a living-room wall at its printed size.

    The print measures pixel_size (default: art's own size) divided by dpi, so pass
    the full resolution when art is a reduced working copy. mat and frame_width are inches.
    """
    if not MIN_DPI <= dpi <= MAX_DPI:
        raise ValueError(f"dpi must be between {MIN_DPI} and {MAX_DPI}")
    print_inches = print_size(pixel_size or art.size, dpi)
    border = 2 * (mat + frame_width)
    room = Room((print_inches[0] + border, print_inches[1] + border), width * SUPERSAMPLE)
    # A fixed seed draws the same room every time, so previews compare side by side.
    rng = np.random.default_rng(0)
    canvas = paint_wall(room, rng)
    paint_floor(canvas, room, rng)
    paint_frame(canvas, room, art, print_inches, frame, frame_width, mat, rng)
    paint_person(canvas, room, MAN, MAN_HEIGHT, room.man_x)
    paint_person(canvas, room, WOMAN, WOMAN_HEIGHT, room.woman_x)
    paint_lamp(canvas, room)
    paint_sofa(canvas, room)
    preview = canvas.resize((width, round(width / ASPECT)), Image.Resampling.LANCZOS)
    canvas.close()
    return light(preview)


def main(argv=None):
    args = parse_args(argv)
    written = []
    for path in args.images:
        try:
            art, pixel_size = load_art(path, args.width * SUPERSAMPLE)
        except OSError as error:
            raise SystemExit(f"Could not read {path}: {error}")
        try:
            for dpi in args.dpi:
                preview = render_room_preview(art, dpi, args.frame, args.mat, args.frame_width,
                                              args.width, pixel_size)
                output = preview_path(path, dpi, args.output_dir)
                output.parent.mkdir(parents=True, exist_ok=True)
                preview.save(output, quality=92)
                preview.close()
                width, height = print_size(pixel_size, dpi)
                print(f"{path} at {dpi} DPI prints {width:.1f} x {height:.1f} in "
                      f"({width * CM_PER_INCH:.1f} x {height * CM_PER_INCH:.1f} cm): {output}", flush=True)
                written.append(output)
        finally:
            art.close()
    return written


if __name__ == "__main__":
    main()
