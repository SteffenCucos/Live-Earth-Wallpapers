import argparse
import contextlib
import io
from pathlib import Path
import tempfile
import unittest

from PIL import Image

import room_preview

GREEN = (30, 200, 30)


def green_box(preview):
    """Return the bounding box of the (green) print in a preview."""
    red, green, blue = preview.split()
    mask = Image.merge("RGB", (red.point(lambda v: 255 if v < 100 else 0),
                               green.point(lambda v: 255 if v > 150 else 0),
                               blue.point(lambda v: 255 if v < 100 else 0))).convert("L")
    return mask.point(lambda v: 255 if v == 255 else 0).getbbox()


class RoomPreviewTests(unittest.TestCase):
    def test_lengths_accept_inches_centimetres_and_millimetres(self):
        self.assertEqual(room_preview.length("2.5"), 2.5)
        self.assertEqual(room_preview.length("2in"), 2)
        self.assertAlmostEqual(room_preview.length("6cm"), 6 / 2.54)
        self.assertAlmostEqual(room_preview.length("60 mm"), 6 / 2.54)
        for text in ("wide", "-1cm", "nan"):
            with self.subTest(text=text), self.assertRaises(argparse.ArgumentTypeError):
                room_preview.length(text)

    def test_print_is_drawn_at_its_size_for_the_dpi(self):
        art = Image.new("RGB", (60, 30), GREEN)
        widths = {}
        for dpi in (100, 300, 600):
            # A 6000 x 3000 render prints 60 x 30 in at 100 DPI, 20 x 10 in at 300 and 10 x 5 in at 600.
            preview = room_preview.render_room_preview(art, dpi, mat=0, width=600, pixel_size=(6000, 3000))
            self.assertEqual(preview.size, (600, 400))
            left, top, right, bottom = green_box(preview)
            print_width, print_height = room_preview.print_size((6000, 3000), dpi)
            border = 2 * 1.25
            ppi = room_preview.Room((print_width + border, print_height + border), 600).ppi
            with self.subTest(dpi=dpi):
                self.assertAlmostEqual(right - left, print_width * ppi, delta=2)
                self.assertAlmostEqual(bottom - top, print_height * ppi, delta=2)
            widths[dpi] = right - left
        self.assertAlmostEqual(widths[300] / widths[600], 2, delta=0.1)

    def test_people_stand_at_average_heights_on_the_print_scale(self):
        art = Image.new("RGB", (60, 30), GREEN)
        preview = room_preview.render_room_preview(art, 300, width=600, pixel_size=(6000, 3000)).convert("L")
        # The 20 x 10 in print plus the default 2.5 in mat and 1.25 in frame on each side.
        room = room_preview.Room((27.5, 17.5), 600)
        for name, x, height in (("man", room.man_x, room_preview.MAN_HEIGHT),
                                ("woman", room.woman_x, room_preview.WOMAN_HEIGHT)):
            column, floor = room.project(x, 0)
            top = next(y for y in range(preview.height) if preview.getpixel((round(column), y)) < 150)
            with self.subTest(name=name):
                self.assertAlmostEqual(floor - top, height * room.ppi, delta=2)
        self.assertAlmostEqual(room_preview.MAN_HEIGHT * 2.54, 175)
        self.assertAlmostEqual(room_preview.WOMAN_HEIGHT * 2.54, 162)

    def test_large_prints_widen_the_room_to_fit(self):
        art = Image.new("RGB", (60, 120), GREEN)
        # 200 in tall at 300 DPI: far taller than a wall above a sofa usually is.
        preview = room_preview.render_room_preview(art, 300, width=600, pixel_size=(30000, 60000))
        left, top, right, bottom = green_box(preview)
        self.assertGreater(left, 0)
        self.assertGreater(top, 0)
        self.assertLess(right, preview.width)
        # The print hangs above the sofa, so it ends well clear of the floor.
        self.assertLess(bottom, preview.height * (1 - room_preview.FLOOR_SHARE))
        self.assertAlmostEqual((bottom - top) / (right - left), 2, delta=0.1)

    def test_cli_writes_one_preview_per_dpi_beside_the_image(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "render.png"
            Image.new("RGB", (900, 600), GREEN).save(source)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                written = room_preview.main(["--dpi", "300", "--dpi", "600", "--width", "600", str(source)])
            self.assertEqual(written, [Path(directory) / "render_room_300dpi.jpg",
                                       Path(directory) / "render_room_600dpi.jpg"])
            for path in written:
                with Image.open(path) as preview:
                    self.assertEqual(preview.size, (600, 400))
            self.assertIn("at 300 DPI prints 3.0 x 2.0 in (7.6 x 5.1 cm)", output.getvalue())
            self.assertIn("at 600 DPI prints 1.5 x 1.0 in", output.getvalue())

    def test_invalid_inputs(self):
        for argv in (["--dpi", "99"], ["--dpi", "300", "--dpi", "1201"], ["--width", "100"],
                     ["--frame-width", "0"], ["--output-dir", "out", "a/render.png"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                room_preview.parse_args(argv + ["b/render.png"])
        with self.assertRaisesRegex(ValueError, "between 100 and 1200"):
            room_preview.render_room_preview(Image.new("RGB", (4, 4)), dpi=50)


if __name__ == "__main__":
    unittest.main()
