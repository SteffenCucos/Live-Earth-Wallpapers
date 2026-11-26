"""Build one image from same-area images by cutting a different region from each.

The output is the sources' size, and every region keeps its position from its source.

Layouts:
  grid            Split the frame into a grid; cell N (row by row) comes from image N.
                  Twelve monthly renders with --columns 4 give a 4x3 patchwork of months.
  quadrant-rings  Split the frame into quadrants, clockwise from the top left, and
                  into concentric rings around the image's centre, so each ring runs
                  on across the quadrants. Within a quadrant its images fill the rings
                  from the centre out, the last reaching the image's edges. Images are
                  given quadrant by quadrant, so twelve monthly renders ordered winter,
                  spring, summer, fall give one season per quadrant with its three
                  months as rings.
  clock           Wedges around the image's centre, one per image, clockwise from
                  12 o'clock and blending where they meet. Four renders ordered winter,
                  spring, summer, fall make a seasonal clock.
  bands           Parallel bands of equal area, one per image from the top left,
                  blending at their seams. --angle sets the seams' direction in degrees
                  anticlockwise from horizontal: 90, the default, gives vertical seams
                  and bands from left to right; match it to a road grid to have the
                  seams follow the roads.
  patchwork       Irregular cells (--cells of them, 48 by default), each from one
                  image, shared out evenly.

Examples:

    python build_mosaic.py --layout quadrant-rings --output seasons.png \\
        dec.png jan.png feb.png mar.png apr.png may.png ...
    python build_mosaic.py --layout clock --output year.png winter.png spring.png summer.png fall.png
"""

import argparse
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

# Sources are this project's own renders, often hundreds of megapixels each.
Image.MAX_IMAGE_PIXELS = None

# Radius of the outermost ring's circle, as a fraction of the distance from the
# centre to the image's nearer edges. Below 1 the last image forms a continuous
# band around it; above 1 the rings run off those edges and the last image fills
# only the remaining sides and corners.
RING_EXTENT = 1.5
# How much of a clock wedge, either side of each seam, blends into its neighbour.
CLOCK_BLEND = 0.2
# Width of the blend either side of a band seam, as a fraction of the frame across the bands.
BAND_BLEND = 0.02
# Fixed so a patchwork comes out the same each time.
PATCHWORK_SEED = 7
LAYOUTS = ("grid", "quadrant-rings", "clock", "bands", "patchwork")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("images", nargs="+", type=Path, help="Same-size source images, in layout order")
    parser.add_argument("--layout", choices=LAYOUTS, default="grid")
    parser.add_argument("--columns", type=int, default=4, help="Grid cells per row (grid layout; default: 4)")
    parser.add_argument("--angle", type=float, default=90,
                        help="Band seams' direction in degrees anticlockwise from horizontal (bands layout; default: 90)")
    parser.add_argument("--cells", type=int, default=48, help="Patchwork cells (patchwork layout; default: 48)")
    parser.add_argument("--output", type=Path, required=True, help="Output image; the extension picks the format")
    args = parser.parse_args(argv)
    if args.columns < 1:
        parser.error("--columns must be at least 1")
    if args.layout == "patchwork" and args.cells < len(args.images):
        parser.error(f"--cells must be at least the number of images ({len(args.images)}) so each gets a cell")
    if not math.isfinite(args.angle):
        parser.error("--angle must be a number of degrees")
    groups = group_size(args.layout, args.columns)
    if len(args.images) % groups:
        parser.error(f"{len(args.images)} images can't be split evenly into {groups} "
                     f"{'columns' if args.layout == 'grid' else 'quadrants'}")
    if args.output.suffix.lower() not in Image.registered_extensions():
        parser.error(f"Unsupported output format: {args.output.suffix or '(no extension)'}")
    return args


def group_size(layout, columns):
    """The number the images must divide by: grid columns, quadrants, or 1 for any count."""
    return {"grid": columns, "quadrant-rings": 4}.get(layout, 1)


def grid_regions(size, count, columns):
    """Yield (box, mask) per image; grid cells need no mask."""
    width, height = size
    rows = count // columns
    xs = [round(column * width / columns) for column in range(columns + 1)]
    ys = [round(row * height / rows) for row in range(rows + 1)]
    for index in range(count):
        column, row = index % columns, index // columns
        yield (xs[column], ys[row], xs[column + 1], ys[row + 1]), None


def quadrant_ring_regions(size, count):
    """Yield (quadrant box, ring mask) per image, quadrants clockwise from the top left."""
    width, height = size
    rings = count // 4
    # The disc and inner rings cover equal areas; the last ring takes everything outside.
    largest = RING_EXTENT * min(size) / 2
    radii = [largest * math.sqrt(ring / (rings - 1)) for ring in range(1, rings)] if rings > 1 else []
    xs, ys = (0, round(width / 2), width), (0, round(height / 2), height)
    for column, row in ((0, 0), (1, 0), (1, 1), (0, 1)):
        box = (xs[column], ys[row], xs[column + 1], ys[row + 1])
        quadrant = (box[2] - box[0], box[3] - box[1])
        # Every ring is centred on the image, in this quadrant's own coordinates.
        centre_x, centre_y = width / 2 - box[0], height / 2 - box[1]
        for inner, outer in zip([0] + radii, radii + [None]):
            mask = Image.new("L", quadrant, 255 if outer is None else 0)
            draw = ImageDraw.Draw(mask)
            if outer is not None:
                draw.ellipse((centre_x - outer, centre_y - outer, centre_x + outer, centre_y + outer), fill=255)
            if inner:
                draw.ellipse((centre_x - inner, centre_y - inner, centre_x + inner, centre_y + inner), fill=0)
            yield box, mask


def smoothstep(low, high, values):
    """0 below low, 1 above high, easing smoothly between."""
    t = np.clip((values - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def pixel_grid(size):
    """Pixel-centre x (a row) and y (a column) coordinates, to broadcast over the frame."""
    width, height = size
    return np.arange(width, dtype=np.float32)[None, :] + 0.5, np.arange(height, dtype=np.float32)[:, None] + 0.5


def clock_weights(size, count):
    """Yield each image's weight for wedges clockwise from 12 o'clock, blending at their seams."""
    width, height = size
    x, y = pixel_grid(size)
    # Fraction of a turn clockwise from straight up; y runs down the image.
    turn = (np.arctan2(x - width / 2, height / 2 - y) / (2 * np.pi)) % 1
    half = 0.5 / count
    for index in range(count):
        distance = np.abs((turn - index / count + 0.5) % 1 - 0.5)
        yield 1 - smoothstep(half * (1 - CLOCK_BLEND), half * (1 + CLOCK_BLEND), distance)


def band_weights(size, count, angle):
    """Yield each image's weight for equal-area bands with seams at angle degrees, blending at the seams."""
    x, y = pixel_grid(size)
    radians = math.radians(angle)
    # Distance along the seams' normal; the first band is where it is smallest.
    across = (x * math.sin(radians) + y * math.cos(radians)).astype(np.float32)
    sample = across[::max(1, size[1] // 400), ::max(1, size[0] // 400)]
    seams = [-math.inf, *np.quantile(sample, [index / count for index in range(1, count)]), math.inf]
    feather = BAND_BLEND * float(sample.max() - sample.min())
    for low, high in zip(seams, seams[1:]):
        weight = np.ones(across.shape, np.float32)
        if math.isfinite(low):
            weight *= smoothstep(low - feather, low + feather, across)
        if math.isfinite(high):
            weight *= 1 - smoothstep(high - feather, high + feather, across)
        yield weight


def patchwork_weights(size, count, cells):
    """Yield each image's hard-edged share of irregular (Voronoi) cells, dealt out evenly."""
    width, height = size
    rng = np.random.default_rng(PATCHWORK_SEED)
    seeds = rng.uniform((0, 0), (width, height), (cells, 2))
    owners = rng.permutation(np.arange(cells) % count)
    x, y = pixel_grid(size)
    nearest = np.zeros((height, width), np.int32)
    best = np.full((height, width), np.inf, np.float32)
    for index, (seed_x, seed_y) in enumerate(seeds):
        distance = (x - seed_x) ** 2 + (y - seed_y) ** 2
        closer = distance < best
        best[closer], nearest[closer] = distance[closer], index
    image_of = owners[nearest]
    for index in range(count):
        yield (image_of == index).astype(np.float32)


def blended_regions(size, weights):
    """Yield (whole-frame box, mask) per image from its weights.

    Pasting each image with its weight over the total of the weights so far leaves every
    pixel the weighted average of the images, however the weights add up.
    """
    total = None
    for weight in weights:
        total = weight.copy() if total is None else total + weight
        share = np.divide(weight, total, out=np.zeros_like(weight), where=total > 0)
        yield (0, 0, *size), Image.fromarray(np.round(share * 255).astype(np.uint8))


def build_mosaic(paths, layout="grid", columns=4, angle=90, cells=48):
    groups = group_size(layout, columns)
    if len(paths) % groups:
        raise ValueError(f"{len(paths)} images can't be split evenly into {groups} groups")
    with Image.open(paths[0]) as first:
        size = first.size
    # Check every header first so a mismatch fails before any slow full decode.
    for path in paths[1:]:
        with Image.open(path) as source:
            if source.size != size:
                raise ValueError(f"{path} is {source.width}x{source.height}; every image must be "
                                 f"{size[0]}x{size[1]} so the regions line up")
    if layout == "grid":
        regions = grid_regions(size, len(paths), columns)
    elif layout == "quadrant-rings":
        regions = quadrant_ring_regions(size, len(paths))
    elif layout == "clock":
        regions = blended_regions(size, clock_weights(size, len(paths)))
    elif layout == "bands":
        regions = blended_regions(size, band_weights(size, len(paths), angle))
    else:
        regions = blended_regions(size, patchwork_weights(size, len(paths), cells))
    mosaic = Image.new("RGB", size, "black")
    for index, (path, (box, mask)) in enumerate(zip(paths, regions)):
        print(f"[{index + 1}/{len(paths)}] {path}", flush=True)
        with Image.open(path) as source:
            cell = source.crop(box)
        try:
            if cell.mode != "RGB":
                converted = cell.convert("RGB")
                cell.close()
                cell = converted
            mosaic.paste(cell, box[:2], mask)
        finally:
            cell.close()
            if mask is not None:
                mask.close()
    return mosaic


def main(argv=None):
    args = parse_args(argv)
    try:
        mosaic = build_mosaic(args.images, args.layout, args.columns, args.angle, args.cells)
    except ValueError as error:
        raise SystemExit(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(args.output.name + ".part")
    try:
        print(f"Saving {mosaic.width}x{mosaic.height} mosaic to {args.output}", flush=True)
        mosaic.save(temporary, format=Image.registered_extensions()[args.output.suffix.lower()])
        temporary.replace(args.output)
    finally:
        temporary.unlink(missing_ok=True)
        mosaic.close()
    return args.output


if __name__ == "__main__":
    main()
