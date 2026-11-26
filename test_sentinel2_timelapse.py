import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
from PIL import Image

import sentinel2
import sentinel_timelapse as timelapse


class Sentinel2TimelapseTests(unittest.TestCase):
    def setUp(self):
        # Unless a test says otherwise, the catalog lists a scene on every day.
        def every_day(bbox, start, end, *args):
            return {start + dt.timedelta(days=i) for i in range((end - start).days + 1)}
        patcher = patch.object(sentinel2, "acquisition_dates", side_effect=every_day)
        self.catalog = patcher.start()
        self.addCleanup(patcher.stop)

    def options(self, directory):
        return ["--source", "sentinel-2", "--coords", "6.9271", "79.8612",
                "--start", "2026-04-01", "--end", "2026-04-03", "--output", str(directory)]

    def test_sizing_filters_and_daily_bounds(self):
        args = timelapse.parse_args(self.options("unused") + ["--span-km", "38.4"])
        self.assertEqual((args.width, args.height), (3840, 2160))
        self.assertEqual(args.workers, 2)
        self.assertEqual(args.max_cloud_cover, 100)
        params = timelapse.request_params(args, dt.date(2026, 4, 2))
        self.assertEqual(params["interval"], {"from": "2026-04-02T00:00:00.000Z",
                                             "to": "2026-04-02T23:59:59.999Z"})
        args = timelapse.parse_args(self.options("unused") + ["--span-km", "19.2", "--aspect-ratio", "4:3"])
        self.assertEqual((args.width, args.height), (1920, 1440))
        for extra in (["--max-cloud-cover", "101"], ["--span-km", "200"],
                      ["--span-km", "19.21", "--format", "mp4"], ["--aspect-ratio", "16:9"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                timelapse.parse_args(self.options("unused") + extra)

    def test_cumulative_empty_days_resume_and_both_encoders(self):
        for format in ("gif", "mp4"):
            with self.subTest(format=format), tempfile.TemporaryDirectory() as directory:
                args = timelapse.parse_args(self.options(directory) + ["--width", "64", "--height", "64", "--format", format])
                calls = []

                def fetch(bbox, size, interval, clouds, **kwargs):
                    calls.append((interval, clouds, kwargs["provider"]))
                    day = interval["from"][:10]
                    image = Image.new("RGBA", size)
                    if day.endswith("01"):
                        image.paste((100, 20, 30, 255), (0, 0, 64, 64))
                    if day.endswith("03"):
                        image.paste((20, 100, 30, 255), (0, 32, 32, 64))
                    return image

                with patch.object(sentinel2, "fetch_rgba", side_effect=fetch), contextlib.redirect_stdout(io.StringIO()):
                    output = timelapse.generate(args)
                self.assertEqual(len(calls), 3)
                self.assertEqual(len({id(call[2]) for call in calls}), 1)
                with Image.open(Path(directory) / "frames/2026-04-03.png") as frame:
                    self.assertEqual(frame.getpixel((10, 40)), (20, 100, 30, 255))
                    self.assertEqual(frame.getpixel((50, 40)), (100, 20, 30, 255))
                with Image.open(Path(directory) / "daily/2026-04-02.png") as empty:
                    self.assertIsNone(empty.getchannel("A").getbbox())
                manifest = json.loads((Path(directory) / "manifest.json").read_text())
                self.assertEqual(manifest["source"], "sentinel-2")
                self.assertTrue(manifest["days"][1]["empty"])
                self.assertIn("request", manifest["days"][1])
                self.assertNotIn("access_token", json.dumps(manifest))
                if format == "gif":
                    with Image.open(output) as animation:
                        self.assertEqual(animation.n_frames, 3)
                else:
                    video = cv2.VideoCapture(str(output))
                    self.assertTrue(video.isOpened())
                    self.assertEqual(int(video.get(cv2.CAP_PROP_FRAME_COUNT)), 3)
                    video.release()
                self.catalog.reset_mock()
                with patch.object(sentinel2, "fetch_rgba") as fetch, patch.object(timelapse, "save_frame") as save, contextlib.redirect_stdout(io.StringIO()):
                    timelapse.generate(args)
                    fetch.assert_not_called()
                    save.assert_not_called()
                # Every day is saved, so re-encoding needs no catalog lookup or credentials.
                self.catalog.assert_not_called()
                args.max_cloud_cover = 20
                with self.assertRaisesRegex(ValueError, "different region"):
                    timelapse.generate(args)
                args.max_cloud_cover = 100
                args.source = "sentinel-3"
                with self.assertRaisesRegex(ValueError, "different region"):
                    timelapse.generate(args)

    def test_monthly_increment_requests_one_mosaic_per_period(self):
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args([
                "--source", "sentinel-2", "--coords", "6.9271", "79.8612",
                "--start", "2026-01-31", "--end", "2026-03-15", "--increment", "month",
                "--width", "64", "--height", "64", "--output", directory,
            ])
            intervals = []

            def fetch(bbox, size, interval, clouds, **kwargs):
                intervals.append(interval)
                return Image.new("RGBA", size, (100, 20, 30, 255))

            with patch.object(sentinel2, "fetch_rgba", side_effect=fetch), contextlib.redirect_stdout(io.StringIO()):
                output = timelapse.generate(args)
            # Periods download concurrently, so compare them in date order.
            self.assertEqual(sorted(intervals, key=lambda interval: interval["from"]), [
                {"from": "2026-01-31T00:00:00.000Z", "to": "2026-02-27T23:59:59.999Z"},
                {"from": "2026-02-28T00:00:00.000Z", "to": "2026-03-15T23:59:59.999Z"},
            ])
            self.assertTrue((Path(directory) / "daily/2026-01-31_2026-02-27.png").is_file())
            self.assertTrue((Path(directory) / "frames/2026-02-28_2026-03-15.png").is_file())
            manifest = json.loads((Path(directory) / "manifest.json").read_text())
            self.assertEqual([(entry["date"], entry["end"]) for entry in manifest["days"]],
                             [("2026-01-31", "2026-02-27"), ("2026-02-28", "2026-03-15")])
            with Image.open(output) as animation:
                self.assertEqual(animation.n_frames, 2)

    def test_days_without_catalog_scene_are_not_requested(self):
        self.catalog.side_effect = lambda *args: {dt.date(2026, 4, 2)}
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args(self.options(directory) + ["--width", "64", "--height", "64"])
            requested = []

            def fetch(bbox, size, interval, clouds, **kwargs):
                requested.append(interval["from"][:10])
                return Image.new("RGBA", size, (100, 20, 30, 255))

            with patch.object(sentinel2, "fetch_rgba", side_effect=fetch), contextlib.redirect_stdout(io.StringIO()):
                output = timelapse.generate(args)
            self.assertEqual(requested, ["2026-04-02"])
            self.assertEqual(sorted(path.name for path in (Path(directory) / "daily").glob("*.png")),
                             ["2026-04-02.png"])
            manifest = json.loads((Path(directory) / "manifest.json").read_text())
            self.assertEqual([entry["status"] for entry in manifest["days"]],
                             ["no-scene", "available", "no-scene"])
            self.assertNotIn("request", manifest["days"][0])
            with Image.open(output) as animation:
                self.assertEqual(animation.n_frames, 3)
            # A later catalog miss still reads the saved download, so frames stay reusable.
            self.catalog.side_effect = lambda *args: set()
            with patch.object(sentinel2, "fetch_rgba") as fetch, patch.object(timelapse, "save_frame") as save, \
                    contextlib.redirect_stdout(io.StringIO()):
                timelapse.generate(args)
                fetch.assert_not_called()
                save.assert_not_called()

    def test_tile_workers_reach_each_download(self):
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args(self.options(directory) + ["--width", "64", "--height", "64",
                                                                   "--tile-workers", "6"])
            workers = []

            def fetch(bbox, size, interval, clouds, **kwargs):
                workers.append(kwargs["workers"])
                return Image.new("RGBA", size, (100, 20, 30, 255))

            with patch.object(sentinel2, "fetch_rgba", side_effect=fetch), contextlib.redirect_stdout(io.StringIO()):
                timelapse.generate(args)
            self.assertEqual(workers, [6, 6, 6])
        for extra in (["--tile-workers", "0"], ["--source", "sentinel-3", "--tile-workers", "2"]):
            with self.subTest(extra=extra), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                timelapse.parse_args(self.options("unused") + extra)

    def test_missing_manifest_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            daily = Path(directory) / "daily"
            daily.mkdir()
            Image.new("RGBA", (64, 64)).save(daily / "2026-04-01.png")
            args = timelapse.parse_args(self.options(directory) + ["--width", "64", "--height", "64"])
            with self.assertRaisesRegex(ValueError, "no manifest"):
                timelapse.generate(args)

    def test_failed_day_retried_and_auth_errors_stop(self):
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args(self.options(directory) + ["--width", "64", "--height", "64", "--workers", "1"])
            def fetch(bbox, size, interval, *a, **kw):
                if interval["from"].startswith("2026-04-02"):
                    raise RuntimeError("HTTP 500")
                return Image.new("RGBA", size, (100, 20, 30, 255))
            with patch.object(sentinel2, "fetch_rgba", side_effect=fetch), contextlib.redirect_stdout(io.StringIO()):
                timelapse.generate(args)
            self.assertFalse((Path(directory) / "daily/2026-04-02.png").exists())
            with patch.object(sentinel2, "fetch_rgba", side_effect=sentinel2.AuthenticationError("invalid credentials")), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(sentinel2.AuthenticationError):
                timelapse.generate(args)
            with patch.object(sentinel2, "fetch_rgba", return_value=Image.new("RGBA", (64, 64))) as fetch, contextlib.redirect_stdout(io.StringIO()):
                timelapse.generate(args)
                self.assertEqual(fetch.call_count, 1)

    def test_token_reuse_and_refresh(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.json.return_value = {"access_token": "test-token", "expires_in": 300}
        provider = sentinel2.TokenProvider()
        with patch.object(sentinel2, "read_credentials", return_value=("id", "secret")), patch.object(sentinel2, "post", return_value=response) as post:
            self.assertEqual(provider.get(Mock()), "test-token")
            self.assertEqual(provider.get(Mock()), "test-token")
            self.assertEqual(post.call_count, 1)
            provider.expires = 0
            provider.get(Mock())
            self.assertEqual(post.call_count, 2)

    def test_invalid_png_retries_without_caching_partial_image(self):
        from test_sentinel2 import response
        good = response(Image.new("RGBA", (32, 32), (100, 20, 30, 255)))
        bad = response()
        bad.content = good.content[:20]
        provider = Mock()
        provider.get.return_value = "token"
        with patch.object(sentinel2, "post", side_effect=[bad, good]) as post, patch.object(sentinel2.time, "sleep"):
            image = sentinel2.fetch_rgba([79, 6, 80, 7], (32, 32), {}, provider=provider)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(image.getpixel((0, 0)), (100, 20, 30, 255))


class CatalogTests(unittest.TestCase):
    def test_acquisition_dates_follow_pages_and_cloud_filter(self):
        pages = [
            {"features": [{"properties": {"datetime": "2026-04-01T08:15:00Z"}},
                          {"properties": {"datetime": "2026-04-01T08:15:09Z"}}],
             "context": {"next": 100}},
            {"features": [{"properties": {"datetime": "2026-04-06T08:15:00Z"}}], "context": {}},
        ]
        bodies = []

        def post(session, url, **kwargs):
            bodies.append(dict(kwargs["json"]))
            response = Mock()
            response.__enter__ = Mock(return_value=Mock(json=Mock(return_value=pages[len(bodies) - 1])))
            response.__exit__ = Mock(return_value=False)
            return response

        provider = Mock(get=Mock(return_value="token"))
        with patch.object(sentinel2, "post", side_effect=post):
            dates = sentinel2.acquisition_dates([1, 2, 3, 4], dt.date(2026, 4, 1), dt.date(2026, 4, 30), 25, provider)
        self.assertEqual(dates, {dt.date(2026, 4, 1), dt.date(2026, 4, 6)})
        self.assertEqual(bodies[0]["filter"], "eo:cloud_cover <= 25")
        self.assertEqual(bodies[0]["datetime"], "2026-04-01T00:00:00Z/2026-04-30T23:59:59Z")
        self.assertNotIn("next", bodies[0])
        self.assertEqual(bodies[1]["next"], 100)
        bodies.clear()
        pages[:] = [{"features": [], "context": {}}]
        with patch.object(sentinel2, "post", side_effect=post):
            sentinel2.acquisition_dates([1, 2, 3, 4], dt.date(2026, 4, 1), dt.date(2026, 4, 1), 100, provider)
        self.assertNotIn("filter", bodies[0])


if __name__ == "__main__":
    unittest.main()
