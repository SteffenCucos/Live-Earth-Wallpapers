import base64
import unittest
from unittest.mock import patch

from PIL import Image

import local_gui


class LocalGuiPreviewTests(unittest.TestCase):
    def test_preview_dimensions_preserve_ratio_at_720p(self):
        self.assertEqual(local_gui.preview_dimensions(3840, 2160), (1280, 720))
        self.assertEqual(local_gui.preview_dimensions(2160, 3840), (405, 720))

    def test_sentinel3_bbox_preview_keeps_box_and_uses_720p(self):
        options = {
            "source": "sentinel-3", "location_mode": "bbox",
            "west": "34", "south": "31", "east": "34.15", "north": "31.1",
        }
        source, args = local_gui.preview_request(options, "image")
        self.assertEqual(source, "sentinel-3")
        self.assertEqual(args.preview_dimensions, (934, 720))
        self.assertEqual(args.bbox, (34.0, 31.0, 34.15, 31.1))

    def test_sentinel2_timelapse_preview_uses_selected_period(self):
        options = {
            "source": "sentinel-2", "location_mode": "coords",
            "latitude": "43.65", "longitude": "-79.38", "span_km": "38.4",
            "start": "2026-01-01", "end": "2026-01-07",
            "max_cloud_cover": "100",
        }
        source, args = local_gui.preview_request(options, "timelapse")
        self.assertEqual(source, "sentinel-3")
        self.assertEqual(args.date, "2026-01-07")
        self.assertEqual((args.width, args.height), (1280, 720))

    def test_generate_map_preview_returns_jpeg_data_url(self):
        image = Image.new("RGB", (1280, 720), "blue")
        with patch("sentinel.fetch_image", return_value=image):
            result = local_gui.generate_map_preview({
                "source": "sentinel-2", "location_mode": "coords",
                "latitude": "43.65", "longitude": "-79.38", "span_km": "38.4",
            }, "image")
        self.assertEqual((result["width"], result["height"]), (1280, 720))
        self.assertTrue(result["image"].startswith("data:image/jpeg;base64,"))
        self.assertTrue(result["image"].endswith("=") or result["image"].endswith("==") or len(result["image"]) > 30)


if __name__ == "__main__":
    unittest.main()