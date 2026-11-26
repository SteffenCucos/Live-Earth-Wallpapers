import contextlib
import io
import json
import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import changeBackground
import skyview


def fits(rows, bitpix=-32, scale=None, extra=()):
    """FITS bytes for rows given top row first, as SkyView would send them; extra adds (key, value) cards."""
    rows = np.asarray(rows)
    cards = [f"SIMPLE  = {'T':>20}", f"BITPIX  = {bitpix:>20}", f"NAXIS   = {2:>20}",
             f"NAXIS1  = {rows.shape[1]:>20}", f"NAXIS2  = {rows.shape[0]:>20}"]
    if scale:
        cards += [f"BSCALE  = {scale[0]:>20}", f"BZERO   = {scale[1]:>20}"]
    cards += [f"{key:<8}= {value:>20}" for key, value in extra]
    header = "".join(card.ljust(80) for card in cards + ["END"]).encode("ascii")
    dtype = {-32: ">f4", 16: ">i2"}[bitpix]
    # FITS stores the bottom row first.
    data = rows[::-1].astype(dtype).tobytes()
    # Both parts fill whole 2880-byte blocks: the header with spaces, the data with zeros.
    return header + b" " * (-len(header) % 2880) + data + b"\0" * (-len(data) % 2880)


PLACEHOLDER = (("SIMPLE  =                    T".ljust(80) + "BITPIX  =                   16".ljust(80)
                + "NAXIS   =                    1".ljust(80) + "NAXIS1  =                    1".ljust(80)
                + "COMMENT     No data found for SkyView request".ljust(80) + "END".ljust(80)).ljust(2880)).encode("ascii")


class Response:
    def __init__(self, content, content_type="image/fits"):
        self.content, self.headers = content, {"Content-Type": content_type}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def json(self):
        return json.loads(self.content)


def sky_args(**changes):
    values = dict(colorMode=None, fov=2.0, target="M42", width=None, height=None, aspect_ratio=None)
    values.update(changes)
    return SimpleNamespace(**values)


class SkyViewTests(unittest.TestCase):
    def test_reads_fits_top_row_first_with_scaling(self):
        band = skyview.read_fits(fits([[1, 2, 3], [4, 5, 6]]))
        np.testing.assert_array_equal(band, [[1, 2, 3], [4, 5, 6]])
        self.assertEqual(band.dtype, np.float32)
        scaled = skyview.read_fits(fits([[10, 20]], bitpix=16, scale=(0.5, 100)))
        np.testing.assert_array_equal(scaled, [[105, 110]])
        self.assertIsNone(skyview.read_fits(PLACEHOLDER))
        with self.assertRaisesRegex(ValueError, "FITS"):
            skyview.read_fits(b"<html>error</html>")

    def test_size_follows_field_of_view_and_resolution(self):
        # One image pixel per survey pixel: 1.375 arcsec for WISE, 1.5 for GALEX, 1 for DSS2.
        self.assertEqual(skyview.request_size(sky_args()), (5236, 2945))
        self.assertEqual(skyview.request_size(sky_args(colorMode="galex", fov=1)), (2400, 1350))
        # 3 degrees of DSS2 is exactly the tested limit; 4 degrees covers the same pixels more coarsely.
        self.assertEqual(skyview.request_size(sky_args(colorMode="dss2", fov=3)), (10800, 6075))
        self.assertEqual(skyview.request_size(sky_args(colorMode="dss2", fov=4)), (10800, 6075))
        self.assertEqual(skyview.request_size(sky_args(width=4, height=3)), (5236, 3927))
        self.assertEqual(skyview.request_size(sky_args(aspect_ratio=1)), (5236, 5236))
        for changes in ({"fov": 0}, {"fov": 61}, {"fov": math.nan}, {"width": 100}, {"colorMode": "geocolor"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                skyview.request_size(sky_args(**changes))

    def test_band_download_retries_busy_answers_but_not_unknown_targets(self):
        band = fits(np.ones((2, 3)))
        busy_page = Response(b"<html>Reason: [Survey server timed out]</html>", "text/html")
        with patch.object(skyview.requests, "get", side_effect=[Response(PLACEHOLDER), busy_page, Response(band)]) as get, \
                patch.object(skyview.time, "sleep") as sleep, contextlib.redirect_stdout(io.StringIO()) as log:
            result = skyview.fetch_band("WISE 3.4", "M42", (3, 2), (1, 0.7))
        self.assertEqual(result.shape, (2, 3))
        self.assertEqual(get.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [5, 10])
        self.assertIn("retrying in 5 s (attempt 2 of 6)", log.getvalue())
        # Spaces go as %20: SkyView reads "+" literally in names.
        self.assertIn("Survey=WISE%203.4", get.call_args.kwargs["params"])
        self.assertIn("Pixels=3%2C2", get.call_args.kwargs["params"])

        with patch.object(skyview.requests, "get", return_value=Response(PLACEHOLDER)), \
                patch.object(skyview.time, "sleep"), contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaisesRegex(RuntimeError, "no WISE 3.4 data around M42 after 6 attempts"):
            skyview.fetch_band("WISE 3.4", "M42", (3, 2), (1, 0.7))

        unknown = Response(b"<p>Reason: [Unable to recognize target/position: Nowhere]</p>", "text/html")
        with patch.object(skyview.requests, "get", return_value=unknown) as get, \
                self.assertRaisesRegex(ValueError, "Unable to recognize target/position: Nowhere"):
            skyview.fetch_band("DSS2 Red", "Nowhere", (3, 2), (1, 0.7))
        self.assertEqual(get.call_count, 1)

    def test_targets_resolve_from_coordinates_ned_or_skyview(self):
        self.assertEqual(skyview.resolve("83.82,-5.39"), (83.82, -5.39))
        self.assertEqual(skyview.resolve(" 10.68  41.27 "), (10.68, 41.27))
        with self.assertRaisesRegex(ValueError, "RA must be"):
            skyview.resolve("400,0")
        found = Response(json.dumps({"Preferred": {"Position": {"RA": 10.68, "Dec": 41.27}}}).encode(), "application/json")
        with patch.object(skyview.requests, "post", return_value=found), patch.object(skyview.requests, "get") as get:
            self.assertEqual(skyview.resolve("M31"), (10.68, 41.27))
        get.assert_not_called()
        # Names NED doesn't know go to SkyView, which reports the position in a one-pixel image.
        unknown_to_ned = Response(json.dumps({"ResultCode": 0, "Preferred": {}}).encode(), "application/json")
        pixel = fits([[0]], extra=[("CRVAL1", 88.7929), ("CRVAL2", 7.4071)])
        with patch.object(skyview.requests, "post", return_value=unknown_to_ned), \
                patch.object(skyview.requests, "get", return_value=Response(pixel)) as get:
            self.assertEqual(skyview.resolve("Betelgeuse"), (88.7929, 7.4071))
        self.assertIn("Position=Betelgeuse", get.call_args.kwargs["params"])
        with patch.object(skyview.requests, "post", return_value=unknown_to_ned), \
                patch.object(skyview.requests, "get", return_value=Response(b"<html>Reason: [Unable to recognize target/position: Nowhere]</html>", "text/html")), \
                self.assertRaisesRegex(ValueError, "Couldn't find Nowhere"):
            skyview.resolve("Nowhere")
        with patch.object(skyview.requests, "post", return_value=unknown_to_ned), \
                patch.object(skyview.requests, "get", return_value=Response(PLACEHOLDER)), \
                self.assertRaisesRegex(RuntimeError, "busy"):
            skyview.resolve("Vega")

    def test_missing_patches_take_the_average_of_their_edges(self):
        band = np.zeros((7, 9), np.float32)
        band[1:6, 1:5] = 10
        band[2:5, 2:4] = np.nan
        band[3, 7] = np.nan
        filled = skyview.fill_missing(band)
        np.testing.assert_allclose(filled[2:5, 2:4], 10)
        self.assertEqual(filled[3, 7], 0)

    def test_composite_maps_surveys_to_channels_and_whitens_saturated_cores(self):
        size = (60, 80)
        def star(y, x):
            band = np.random.default_rng(y).normal(100, 1, size).astype(np.float32)
            band[y - 2:y + 3, x - 2:x + 3] = 5000
            return band
        # A star seen only in one band takes that band's colour.
        bands = {"WISE 12": star(10, 10), "WISE 4.6": star(30, 40), "WISE 3.4": star(50, 70)}
        image = np.asarray(skyview.compose(bands, skyview.COMPOSITES["wise"][0]))
        self.assertGreater(image[10, 10, 0], 200)
        self.assertLess(image[10, 10, 1:].max(), 100)
        self.assertGreater(image[30, 40, 1], 200)
        self.assertGreater(image[50, 70, 2], 200)
        # Two-band surveys average them for green.
        image = np.asarray(skyview.compose({"DSS2 Red": star(10, 10), "DSS2 Blue": star(50, 70)},
                                           skyview.COMPOSITES["dss2"][0]))
        self.assertAlmostEqual(int(image[10, 10, 1]), (int(image[10, 10, 0]) + int(image[10, 10, 2])) // 2, delta=2)
        # A saturated core, missing from one band, shows as white.
        bands["WISE 12"][23:38, 33:48] = np.nan
        image = np.asarray(skyview.compose(bands, skyview.COMPOSITES["wise"][0]))
        np.testing.assert_array_equal(image[30, 40], [255, 255, 255])

    def test_command_line(self):
        def parse(*argv):
            with patch("sys.argv", ["changeBackground.py", *argv]):
                return changeBackground.parseArgs()
        args = parse("-s", "skyview")
        self.assertEqual((args.target, args.fov, args.colorMode, args.width, args.height), ("M42", 2.0, None, 5236, 2945))
        args = parse("-s", "skyview", "-m", "dss2", "--target", " 83.82,-5.39 ", "--fov", "0.5", "--aspect-ratio", "1")
        self.assertEqual((args.target, args.width, args.height), ("83.82,-5.39", 1800, 1800))
        for argv in (["-s", "goes-18", "--target", "M31"], ["-s", "goes-18", "-m", "wise"],
                     ["-s", "skyview", "-m", "geocolor"], ["-s", "skyview", "--fov", "0"],
                     ["-s", "skyview", "--target", " "], ["-s", "skyview", "--span-km", "10"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse(*argv)


if __name__ == "__main__":
    unittest.main()
