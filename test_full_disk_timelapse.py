import datetime as dt
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image

import full_disk_timelapse as timelapse


class FullDiskTimelapseTests(unittest.TestCase):
    def test_frame_downloads_overlap_and_encode_in_timestamp_order(self):
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args([
                "--source", "goes-18", "--start", "2026-01-01", "--end", "2026-01-01",
                "--interval", "24h", "--downsample", "32", "--workers", "2",
                "--output", directory,
            ])
            args.width = args.height = 32
            timestamps = [
                dt.datetime(2026, 1, 1, hour, tzinfo=dt.timezone.utc)
                for hour in (0, 1, 2)
            ]
            first_workers = threading.Barrier(2)
            call_lock = threading.Lock()
            call_count = 0
            encoded_names = []

            def download(_args, _timestamp):
                nonlocal call_count
                with call_lock:
                    call_count += 1
                    current_call = call_count
                if current_call <= 2:
                    first_workers.wait(timeout=5)
                return Image.new("RGB", (32, 32), "blue")

            def encode(paths, _labels, _output, _fps, _format):
                encoded_names.extend(path.name for path in paths)

            with patch.object(timelapse, "select_timestamps", return_value=timestamps), \
                    patch.object(timelapse, "download_frame", side_effect=download), \
                    patch.object(timelapse, "encode_animation", side_effect=encode):
                timelapse.generate(args)

            expected_names = [
                stamp.strftime("%Y%m%dT%H%M%SZ") + ".png" for stamp in timestamps
            ]
            self.assertEqual(encoded_names, expected_names)
            self.assertTrue(all((Path(directory) / "frames" / name).is_file()
                                for name in expected_names))
            # The GUI rebuilds settings from a pasted manifest, so it records the run's options.
            manifest = json.loads((Path(directory) / "manifest.json").read_text())
            self.assertEqual({key: manifest[key] for key in ("fps", "format", "workers", "tile_workers", "output")},
                             {"fps": 2, "format": "gif", "workers": 2, "tile_workers": 8,
                              "output": str(Path(directory).resolve())})

    def test_worker_limits_must_be_positive(self):
        base = [
            "--source", "goes-18", "--start", "2026-01-01", "--end", "2026-01-01",
            "--output", "unused",
        ]
        for option in ("--workers", "--tile-workers"):
            with self.subTest(option=option), self.assertRaises(SystemExit):
                timelapse.parse_args(base + [option, "0"])


if __name__ == "__main__":
    unittest.main()