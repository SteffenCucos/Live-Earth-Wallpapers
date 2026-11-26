import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import build_mosaic


class BuildMosaicTests(unittest.TestCase):
    def sources(self, directory, colours, size=(80, 45)):
        paths = []
        for index, colour in enumerate(colours):
            path = Path(directory) / f"{index}.png"
            Image.new("RGB", size, colour).save(path)
            paths.append(path)
        return paths

    def test_grid_cells_come_from_their_own_image_at_source_size(self):
        with tempfile.TemporaryDirectory() as directory:
            colours = [(index * 20, 0, 0) for index in range(12)]
            paths = self.sources(directory, colours)
            output = Path(directory) / "mosaic.png"
            with contextlib.redirect_stdout(io.StringIO()):
                build_mosaic.main(["--columns", "4", "--output", str(output), *map(str, paths)])
            with Image.open(output) as mosaic:
                self.assertEqual(mosaic.size, (80, 45))
                # 20x15 cells: cell 6 (row 1, column 2) is cut from the seventh image.
                self.assertEqual(mosaic.getpixel((2 * 20 + 10, 15 + 7)), colours[6])
                self.assertEqual(mosaic.getpixel((79, 44)), colours[11])
            self.assertFalse(output.with_name("mosaic.png.part").exists())

    def test_regions_keep_their_position_in_the_source(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.sources(directory, ["black", "black"], size=(40, 10))
            with Image.open(paths[1]) as second:
                marked = second.copy()
            marked.putpixel((30, 5), (0, 255, 0))
            marked.save(paths[1])
            with contextlib.redirect_stdout(io.StringIO()):
                mosaic = build_mosaic.build_mosaic(paths, columns=2)
            self.assertEqual(mosaic.getpixel((30, 5)), (0, 255, 0))

    def test_quadrant_rings_share_the_image_centre_and_fill_to_the_edges(self):
        with tempfile.TemporaryDirectory() as directory:
            colours = [(index * 20, 100, 0) for index in range(12)]
            paths = self.sources(directory, colours, size=(160, 80))
            # Pin the tunable ring size so the expected geometry below stays fixed.
            with contextlib.redirect_stdout(io.StringIO()), patch.object(build_mosaic, "RING_EXTENT", 0.9):
                mosaic = build_mosaic.build_mosaic(paths, layout="quadrant-rings")
            self.assertEqual(mosaic.size, (160, 80))
            # Rings around (80, 40) at radius 36 * sqrt(1/2) ~ 25.5 and 36; quadrants clockwise.
            expected = {
                (72, 32): 0, (50, 38): 1, (1, 1): 2, (79, 1): 2,     # top left
                (88, 32): 3, (110, 38): 4, (158, 1): 5,              # top right
                (88, 48): 6, (110, 42): 7, (158, 78): 8,             # bottom right
                (72, 48): 9, (50, 42): 10, (1, 78): 11,              # bottom left
                # The middle ring continues across the vertical split above the centre.
                (78, 10): 1, (81, 10): 4,
            }
            for point, index in expected.items():
                with self.subTest(point=point):
                    self.assertEqual(mosaic.getpixel(point), colours[index])

    def test_clock_runs_clockwise_from_twelve_and_blends_at_seams(self):
        colours = [(200, 0, 0), (0, 200, 0), (0, 0, 200), (200, 200, 0)]
        with tempfile.TemporaryDirectory() as directory:
            paths = self.sources(directory, colours, size=(160, 90))
            with contextlib.redirect_stdout(io.StringIO()):
                mosaic = build_mosaic.build_mosaic(paths, layout="clock")
        for point, index in {(80, 3): 0, (157, 45): 1, (80, 87): 2, (2, 45): 3}.items():
            with self.subTest(point=point):
                self.assertEqual(mosaic.getpixel(point), colours[index])
        # Halfway between 12 and 3 o'clock the first two images mix about evenly.
        red, green, blue = mosaic.getpixel((109, 15))  # exactly 45 degrees from the centre
        self.assertAlmostEqual(red, 100, delta=3)
        self.assertAlmostEqual(green, 100, delta=3)
        self.assertEqual(blue, 0)

    def test_bands_share_the_frame_equally_at_any_angle(self):
        colours = [(200, 0, 0), (0, 200, 0), (0, 0, 200), (200, 200, 0)]
        with tempfile.TemporaryDirectory() as directory:
            paths = self.sources(directory, colours, size=(160, 90))
            with contextlib.redirect_stdout(io.StringIO()):
                vertical = build_mosaic.build_mosaic(paths, layout="bands")
                horizontal = build_mosaic.build_mosaic(paths, layout="bands", angle=0)
                diagonal = np.asarray(build_mosaic.build_mosaic(paths, layout="bands", angle=40))
        for (x, y), index in {(20, 45): 0, (60, 45): 1, (100, 45): 2, (140, 45): 3}.items():
            with self.subTest(x=x):
                self.assertEqual(vertical.getpixel((x, y)), colours[index])
        self.assertEqual(horizontal.getpixel((80, 8)), colours[0])
        self.assertEqual(horizontal.getpixel((80, 82)), colours[3])
        # Diagonal corner bands are as large as the middle ones, not thin triangles.
        nearest = np.argmin([np.abs(diagonal.astype(int) - colour).sum(-1) for colour in colours], axis=0)
        for index in range(4):
            with self.subTest(band=index):
                self.assertAlmostEqual((nearest == index).mean(), 0.25, delta=0.03)
        self.assertEqual(tuple(diagonal[2, 2]), colours[0])

    def test_patchwork_deals_every_image_hard_edged_cells(self):
        colours = [(200, 0, 0), (0, 200, 0), (0, 0, 200)]
        with tempfile.TemporaryDirectory() as directory:
            paths = self.sources(directory, colours, size=(160, 90))
            with contextlib.redirect_stdout(io.StringIO()):
                pixels = np.asarray(build_mosaic.build_mosaic(paths, layout="patchwork", cells=12)).reshape(-1, 3)
        shares = [(pixels == colour).all(-1).mean() for colour in colours]
        self.assertAlmostEqual(sum(shares), 1)
        self.assertGreater(min(shares), 0.1)

    def test_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.sources(directory, ["blue"] * 6, size=(40, 20))
            for argv in (["--columns", "4"], ["--layout", "quadrant-rings"], ["--layout", "patchwork", "--cells", "5"],
                         ["--layout", "bands", "--angle", "nan"]):
                with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit):
                    build_mosaic.parse_args(argv + ["--output", "x.png", *map(str, paths)])
            Image.new("RGB", (10, 10), "red").save(paths[1])
            with self.assertRaisesRegex(ValueError, "regions line up"):
                build_mosaic.build_mosaic(paths, columns=2)


if __name__ == "__main__":
    unittest.main()
