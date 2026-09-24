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
                with patch.object(sentinel2, "fetch_rgba") as fetch, patch.object(timelapse, "save_frame") as save, contextlib.redirect_stdout(io.StringIO()):
                    timelapse.generate(args)
                    fetch.assert_not_called()
                    save.assert_not_called()
                args.max_cloud_cover = 20
                with self.assertRaisesRegex(ValueError, "different region"):
                    timelapse.generate(args)
                args.max_cloud_cover = 100
                args.source = "sentinel-3"
                with self.assertRaisesRegex(ValueError, "different region"):
                    timelapse.generate(args)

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


if __name__ == "__main__":
    unittest.main()
