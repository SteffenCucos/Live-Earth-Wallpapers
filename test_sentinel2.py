import contextlib
import io
import math
import runpy
import tempfile
import threading
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

import changeBackground
import sentinel2


def args(**overrides):
    values = dict(width=1920, height=1080, latitude=43.65, longitude=-79.38,
                  span_km=19.2, zoomLevel=3, date="2026-04-24",
                  lookback_days=14, max_cloud_cover=20)
    values.update(overrides)
    return SimpleNamespace(**values)


def response(image=None, status=200):
    result = Mock(ok=status < 400, status_code=status)
    result.__enter__ = Mock(return_value=result)
    result.__exit__ = Mock(return_value=False)
    if image is not None:
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        result.content = buffer.getvalue()
    return result


class Sentinel2Tests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.env_file = Path(directory.name) / ".env"
        env_patch = patch.object(sentinel2, "ENV_FILE", self.env_file)
        env_patch.start()
        self.addCleanup(env_patch.stop)

    def test_dotenv_credentials_and_environment_precedence(self):
        self.env_file.write_text(
            '# credentials\nCDSE_CLIENT_ID="file-id"\n'
            "CDSE_CLIENT_SECRET='literal-${VALUE}-secret'\n",
            encoding="utf-8-sig",
        )
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(sentinel2.read_credentials(),
                             ("file-id", "literal-${VALUE}-secret"))
            with patch.dict("os.environ", {"CDSE_CLIENT_ID": "env-id"}):
                self.assertEqual(sentinel2.read_credentials(),
                                 ("env-id", "literal-${VALUE}-secret"))

    def test_full_span_and_coordinates(self):
        bbox, size = sentinel2.request_region(args())
        self.assertEqual(size, (1920, 1080))
        width_m = math.radians(bbox[2] - bbox[0]) * 6378137 * math.cos(math.radians(43.65))
        self.assertAlmostEqual(width_m / size[0], 10)
        self.assertAlmostEqual((bbox[0] + bbox[2]) / 2, -79.38)
        self.assertEqual(sentinel2.date_range(args()), {
            "from": "2026-04-11T00:00:00Z", "to": "2026-04-24T23:59:59.999Z"})

    def test_span_computes_native_size_and_aspect_ratio(self):
        self.assertEqual(sentinel2.request_region(args(span_km=38.4))[1], (3840, 2160))
        self.assertEqual(sentinel2.request_region(args(span_km=100, width=None, height=None))[1], (10000, 5625))
        self.assertEqual(sentinel2.request_region(args(span_km=30, aspect_ratio=3/2))[1], (3000, 2000))
        self.assertEqual(sentinel2.request_region(args(span_km=30, width=4, height=3))[1], (3000, 2250))
        self.assertEqual(sentinel2.request_region(args(span_km=None, width=800, height=600))[1], (800, 600))

    def test_cli_preserves_computed_output_size(self):
        for ratio in ("4:3", "4/3"):
            with patch("sys.argv", ["changeBackground.py", "-s", "sentinel-2",
                                    "--span-km", "38.4", "--aspect-ratio", ratio,
                                    "-w", "1920", "-he", "1080"]):
                parsed = changeBackground.parseArgs()
            self.assertEqual((parsed.width, parsed.height), (3840, 2880))
            self.assertEqual(sentinel2.request_region(parsed)[1], (3840, 2880))
        for options in (["--span-km", "200"], ["--span-km", "20", "-w", "100"],
                        ["--span-km", "20", "--aspect-ratio", "0:9"],
                        ["--aspect-ratio", "16:9"]):
            with patch("sys.argv", ["changeBackground.py", "-s", "sentinel-2"] + options), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                changeBackground.parseArgs()

    def test_saved_wallpaper_keeps_native_dimensions(self):
        output = self.env_file.parent
        def fetch(parsed):
            return Image.new("RGB", sentinel2.request_region(parsed)[1], "blue")
        with patch("sys.argv", ["changeBackground.py", "-s", "sentinel-2",
                                "--span-km", "0.384", "-w", "16", "-he", "9",
                                "-dir", str(output)]), \
                patch.object(sentinel2, "fetch_image", side_effect=fetch), \
                patch("utils.set_background"), contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(Path(changeBackground.__file__)), run_name="__main__")
        with Image.open(output / "backgroundImage.png") as image:
            self.assertEqual(image.size, (38, 21))

    def test_city_source_selection(self):
        for source in ("sentinel", "sentinel-2"):
            with patch("sys.argv", ["changeBackground.py", "--city", "tOrOnTo", "-s", source]):
                parsed = changeBackground.parseArgs()
            self.assertEqual(parsed.source, source)
            self.assertEqual(parsed.city, "Toronto")
        with patch("sys.argv", ["changeBackground.py", "--city", "Toronto"]):
            self.assertEqual(changeBackground.parseArgs().source, "sentinel")

    def test_invalid_inputs(self):
        for changes in ({"span_km": float("nan")}, {"span_km": -1},
                        {"width": 0}, {"height": 16385}, {"latitude": 90},
                        {"longitude": 180}, {"longitude": float("nan")}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                sentinel2.request_region(args(**changes))
        for changes in ({"date": "not-a-date"}, {"date": "9999-01-01"},
                        {"lookback_days": 0}, {"max_cloud_cover": 101}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                sentinel2.date_range(args(**changes))

    def test_missing_credentials(self):
        with patch.dict("os.environ", {}, clear=True), self.assertRaisesRegex(sentinel2.AuthenticationError, "CDSE_CLIENT_ID"):
            sentinel2.fetch_image(args())

    def test_requests_and_tiled_assembly(self):
        auth = response()
        auth.json.return_value = {"access_token": "test-token"}
        # Force a 2 by 2 tile grid and check geographic and image orientation.
        colours = [(200, 0, 0, 255), (0, 200, 0, 255),
                   (0, 0, 200, 255), (200, 200, 0, 255)]
        replies = [auth] + [response(Image.new("RGBA", size, colour))
                              for size, colour in zip([(3, 3), (2, 3), (3, 1), (2, 1)], colours)]
        session = Mock()
        session.__enter__ = Mock(return_value=session)
        session.__exit__ = Mock(return_value=False)
        session.post.side_effect = replies
        with patch.dict("os.environ", {"CDSE_CLIENT_ID": "test-id", "CDSE_CLIENT_SECRET": "test-secret"}), \
                patch.object(sentinel2.requests, "Session", return_value=session), \
                patch.object(sentinel2, "TILE_SIZE", 3), patch.object(sentinel2, "TILE_WORKERS", 1):
            image = sentinel2.fetch_image(args(width=5, height=4, span_km=0.05))
        self.assertEqual(image.size, (5, 4))
        for xy, colour in zip([(0, 0), (4, 0), (0, 3), (4, 3)], colours):
            self.assertEqual(image.getpixel(xy), colour[:3])
        calls = session.post.call_args_list
        self.assertEqual(calls[0].args[0], sentinel2.TOKEN_URL)
        payloads = [call.kwargs["json"] for call in calls[1:]]
        first = payloads[0]["input"]
        self.assertEqual(first["data"][0]["type"], "sentinel-2-l2a")
        self.assertEqual(first["data"][0]["dataFilter"]["maxCloudCoverage"], 20)
        self.assertEqual(first["data"][0]["dataFilter"]["mosaickingOrder"], "leastCC")
        bboxes = [payload["input"]["bounds"]["bbox"] for payload in payloads]
        self.assertEqual(bboxes[0][2], bboxes[1][0])
        self.assertEqual(bboxes[0][1], bboxes[2][3])
        self.assertEqual(bboxes[3][2], sentinel2.request_region(args(width=5, height=4, span_km=0.05))[0][2])

    def test_empty_and_invalid_images(self):
        for image, message in ((Image.new("RGBA", (2, 2)), "No Sentinel-2"),
                               (Image.new("RGBA", (1, 1)), "unexpected image")):
            auth = response()
            auth.json.return_value = {"access_token": "token"}
            with patch.dict("os.environ", {"CDSE_CLIENT_ID": "id", "CDSE_CLIENT_SECRET": "secret"}), \
                    patch.object(sentinel2, "post", side_effect=[auth] + [response(image) for _ in range(3)]), \
                    patch.object(sentinel2.time, "sleep"), \
                    self.assertRaisesRegex(RuntimeError, message):
                sentinel2.fetch_image(args(width=2, height=2, span_km=0.02))

    def test_tiles_download_concurrently_and_land_in_place(self):
        colours = {(3, 3): (200, 0, 0, 255), (2, 3): (0, 200, 0, 255),
                   (3, 1): (0, 0, 200, 255), (2, 1): (200, 200, 0, 255)}
        all_running = threading.Barrier(4)

        def fetch_tile(payload, size, attempts, provider):
            all_running.wait(timeout=5)  # Breaks unless all four tiles are in flight at once.
            return Image.new("RGBA", size, colours[size])

        with patch.object(sentinel2, "TILE_SIZE", 3), patch.object(sentinel2, "fetch_tile", side_effect=fetch_tile):
            image = sentinel2.fetch_rgba([0, 0, 1, 1], (5, 4), {}, provider=Mock(), workers=4)
        for xy, size in zip([(0, 0), (4, 0), (0, 3), (4, 3)], [(3, 3), (2, 3), (3, 1), (2, 1)]):
            self.assertEqual(image.getpixel(xy), colours[size])
        with patch.object(sentinel2, "TILE_SIZE", 3), \
                patch.object(sentinel2, "fetch_tile", side_effect=RuntimeError("tile failed")), \
                self.assertRaisesRegex(RuntimeError, "tile failed"):
            sentinel2.fetch_rgba([0, 0, 1, 1], (5, 4), {}, provider=Mock(), workers=2)

    def test_rate_limits_wait_for_retry_after_without_using_attempts(self):
        limited = response(status=429)
        limited.headers = {"Retry-After": "1500"}  # Sentinel Hub sends milliseconds.
        unlabelled = response(status=429)
        unlabelled.headers = {}
        success = response()
        session = Mock()
        session.post.side_effect = [limited, unlabelled, success]
        with patch.object(sentinel2.time, "sleep") as sleep, patch.object(sentinel2.random, "uniform", return_value=0):
            self.assertIs(sentinel2.post(session, sentinel2.PROCESS_URL, attempts=1), success)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1.5, 4])
        session.post.side_effect = [limited, limited, limited]
        with patch.object(sentinel2.time, "sleep"), patch.object(sentinel2, "RATE_LIMIT_WAITS", 2), \
                self.assertRaisesRegex(RuntimeError, "HTTP 429"):
            sentinel2.post(session, sentinel2.PROCESS_URL, attempts=1)
        self.assertEqual(session.post.call_count, 6)

    def test_span_output_is_capped_to_what_browsers_can_decode(self):
        # 40000 x 22500 at native resolution, well past the cap.
        request = args(width=None, height=None, span_km=400, aspect_ratio=16 / 9)
        (west, south, east, north), (width, height) = sentinel2.request_region(request)
        self.assertLessEqual(width * height, sentinel2.MAX_PIXELS)
        self.assertAlmostEqual(width / height, 16 / 9, places=3)
        with patch.object(sentinel2, "MAX_PIXELS", 10 ** 12):
            uncapped_bbox, uncapped_size = sentinel2.request_region(request)
        self.assertGreater(uncapped_size[0] * uncapped_size[1], sentinel2.MAX_PIXELS)
        # Only the pixel density changes; the ground area stays the same.
        for actual, expected in zip((west, south, east, north), uncapped_bbox):
            self.assertAlmostEqual(actual, expected, places=4)
        small = args(width=None, height=None, span_km=10, aspect_ratio=16 / 9)
        with patch.object(sentinel2, "MAX_PIXELS", 10 ** 12):
            self.assertEqual(sentinel2.request_region(small), sentinel2.request_region(args(
                width=None, height=None, span_km=10, aspect_ratio=16 / 9)))

    def test_retry_and_auth_error(self):
        session = Mock()
        success = response()
        session.post.side_effect = [response(status=503), success]
        with patch.object(sentinel2.time, "sleep"):
            self.assertIs(sentinel2.post(session, sentinel2.PROCESS_URL), success)
        self.assertEqual(session.post.call_count, 2)
        session.post.side_effect = [response(status=401)]
        with self.assertRaisesRegex(RuntimeError, "OAuth credentials"):
            sentinel2.post(session, sentinel2.TOKEN_URL)

    def test_cli_rejects_invalid_options(self):
        for options in (["-s", "sentinel-2", "--span-km", "0"], ["-s", "sentinel-2", "--tile-workers", "0"],
                        ["-s", "goes-18", "--tile-workers", "2"]):
            with self.subTest(options=options), patch("sys.argv", ["changeBackground.py"] + options), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                changeBackground.parseArgs()


if __name__ == "__main__":
    unittest.main()
