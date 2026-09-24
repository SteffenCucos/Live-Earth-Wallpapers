import datetime as dt
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from PIL import Image

import sentinel


class Sentinel3DateTests(TestCase):
    def test_explicit_bbox_is_used_in_wms_request(self):
        args = SimpleNamespace(
            bbox=(34.30, 31.40, 34.45, 31.50), latitude=31.45, longitude=34.375,
            zoomLevel=3, width=3840, height=2160,
        )
        url = sentinel.combine_url(args, "layer", "2026-03-27T00:00:00Z")
        self.assertIn("BBOX=31.4,34.3,31.5,34.45", url)
        self.assertIn("WIDTH=47", url)
        self.assertIn("HEIGHT=37", url)

    def test_center_uses_300m_per_pixel_for_requested_dimensions(self):
        args = SimpleNamespace(
            bbox=None, latitude=31.45, longitude=34.375,
            zoomLevel=0, width=3840, height=2160,
        )
        url = sentinel.combine_url(args, "layer", "2026-03-27T00:00:00Z")
        self.assertIn("WIDTH=3840&HEIGHT=2160", url)
        # bounding_box() receives half-width/half-height distances.
        self.assertEqual(sentinel.calc_coord_dimension(args), (576.0, 324.0))

    def test_tiling_uses_3000_pixel_tiles_and_stitches_edges(self):
        args = SimpleNamespace(
            bbox=None, latitude=0, longitude=0, zoomLevel=0,
            width=6001, height=3001,
        )
        tiles = list(sentinel.tile_geometry(args))
        self.assertEqual(len(tiles), 6)
        self.assertEqual([tile[2] for tile in tiles], [
            (3000, 3000), (3000, 3000), (1, 3000),
            (3000, 1), (3000, 1), (1, 1),
        ])
        # Image row zero is north; adjacent rows share a latitude boundary.
        self.assertAlmostEqual(tiles[0][0][1], tiles[3][0][3])
        self.assertGreater(tiles[0][0][3], tiles[0][0][1])
        self.assertGreater(tiles[3][0][3], tiles[3][0][1])
        downloaded = []

        def fake_download(url):
            query = parse_qs(urlparse(url).query)
            dimensions = (int(query["WIDTH"][0]), int(query["HEIGHT"][0]))
            downloaded.append(dimensions)
            return Image.new("RGBA", dimensions, (20, 40, 60, 255))

        with patch.object(sentinel, "download", side_effect=fake_download):
            result = sentinel.fetch_tiled(args, "layer", "2026-03-27T00:00:00Z")

        self.assertEqual(result.size, (6001, 3001))
        self.assertEqual(sorted(downloaded), sorted(tile[2] for tile in tiles))

    def test_historical_date_anchors_requests(self):
        args = SimpleNamespace(
            date="2026-03-27", latitude=31.4, longitude=34.4,
            zoomLevel=0, width=None, height=None,
        )
        requested = []

        def make_url(_args, _satellite, timestamp):
            requested.append(timestamp)
            return "https://example.test/" + timestamp

        with patch.object(sentinel, "combine_url", side_effect=make_url), \
             patch.object(sentinel, "download", side_effect=lambda _url: Image.new("RGB", (4, 4), "blue")):
            result = sentinel.fetch_image(args)

        self.assertEqual(result.size, (4, 4))
        self.assertEqual(requested, [
            "2026-03-27T00:00:00Z", "2026-03-26T00:00:00Z",
            "2026-03-25T00:00:00Z", "2026-03-24T00:00:00Z",
        ])

    def test_future_date_is_rejected_before_download(self):
        args = SimpleNamespace(
            date=(dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=1)).isoformat(),
            latitude=31.4, longitude=34.4, zoomLevel=0, width=None, height=None,
        )
        with patch.object(sentinel, "download") as download:
            with self.assertRaisesRegex(ValueError, "future"):
                sentinel.fetch_image(args)
            download.assert_not_called()
