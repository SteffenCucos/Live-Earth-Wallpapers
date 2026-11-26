import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import local_gui


class LocalGuiPreviewTests(unittest.TestCase):
    def test_progress_markers_update_job_and_are_hidden_from_logs(self):
        script = (
            "import utils; utils.progress_plan(4); utils.progress_advance(3); print('working')"
        )
        job = local_gui.Job("job123", "timelapse", [sys.executable, "-c", script], {})
        with patch.object(local_gui, "create_job_thumbnail"):
            local_gui.run_job(job)

        self.assertEqual(job.status, "completed")
        self.assertEqual(job.as_dict()["progress"], {"done": 3, "total": 4})
        self.assertIn("working", job.lines)
        self.assertFalse(any("@@PROGRESS" in line for line in job.lines))

    def test_thumbnail_failure_fails_the_job(self):
        job = local_gui.Job("job123", "image", [sys.executable, "-c", "pass"], {})
        with patch.object(local_gui, "write_job_metadata"), patch.object(
            local_gui, "create_job_thumbnail", side_effect=OSError("disk full")
        ):
            local_gui.run_job(job)

        self.assertEqual(job.returncode, 0)
        self.assertEqual(job.status, "failed")
        self.assertIn("Thumbnail generation failed: disk full", job.lines)

    def test_pillow_bomb_limit_is_disabled_for_project_images(self):
        self.assertIsNone(Image.MAX_IMAGE_PIXELS)

    def test_failed_job_includes_settings_for_form_restore(self):
        options = {"source": "sentinel-3", "location_mode": "coords", "latitude": "31.4"}
        job = local_gui.Job("job123", "image", ["python", "changeBackground.py"], options)
        job.status = "failed"

        self.assertEqual(job.as_dict()["settings"], {"tool": "image", "options": options})

    def test_image_job_metadata_is_saved_and_included_in_artifact_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output_dir = root / "gui_outputs" / "image"
            output_dir.mkdir(parents=True)
            image_path = output_dir / "backgroundImage.png"
            Image.new("RGB", (32, 32), "blue").save(image_path)
            options = {"source": "goes-18", "zoom_level": "4", "directory": str(output_dir)}
            command = ["python", "changeBackground.py", "--directory", str(output_dir)]
            job = local_gui.Job("job123", "image", command, options)

            metadata_path = local_gui.write_job_metadata(job)
            self.assertEqual(metadata_path, image_path.with_suffix(".png.json"))
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            self.assertEqual(metadata["options"], options)
            self.assertEqual(metadata["command"], command)

            with patch.object(local_gui, "ROOT", root), patch.object(
                local_gui, "GUI_OUTPUT_ROOTS", (output_dir,)
            ):
                indexed = local_gui.artifact_index()["files"]
            item = next(file for file in indexed if file["name"] == image_path.name)
            self.assertEqual(item["settings"], {"tool": "image", "options": options})
            self.assertTrue(item["metadata_url"].endswith("backgroundImage.png.json"))

    def test_full_disk_timelapse_output_path_uses_timelapse_name(self):
        command = ["python", "-u", "full_disk_timelapse.py", "--format", "gif", "--output", "/tmp/world"]
        job = local_gui.Job("job123", "timelapse", command, {})
        self.assertEqual(local_gui.job_output_path(job), Path("/tmp/world/timelapse.gif"))

    def test_full_disk_timelapse_command_passes_both_worker_limits(self):
        with tempfile.TemporaryDirectory(dir=local_gui.ROOT) as directory:
            command = local_gui.build_command("timelapse", {
                "source": "goes-18", "start": "2026-01-01", "end": "2026-01-02",
                "workers": "4", "tile_workers": "3", "output": directory + "/output",
            })
        self.assertEqual(command[command.index("--workers") + 1], "4")
        self.assertEqual(command[command.index("--tile-workers") + 1], "3")

    def test_sentinel_timelapse_command_passes_increment(self):
        command = local_gui.build_command("timelapse", {
            "source": "sentinel-3", "location_mode": "coords",
            "latitude": "43.65", "longitude": "-79.38", "span_km": "300",
            "start": "2026-01-01", "end": "2026-03-31", "increment": "month",
        })
        self.assertEqual(command[command.index("--increment") + 1], "month")

    def test_skyview_command_passes_target_field_and_composite(self):
        command = local_gui.build_command("image", {"source": "skyview", "target": "M31", "fov": "3",
                                                    "color_mode": "dss2", "zoom_level": "3"})
        self.assertEqual(command[3:15], ["--source", "skyview", "--target", "M31", "--fov", "3",
                                         "--colorMode", "dss2", "--width", "10800", "--height", "6075"])
        self.assertNotIn("--zoomLevel", command)
        with self.assertRaisesRegex(ValueError, "--fov"):
            local_gui.build_command("image", {"source": "skyview", "fov": "90"})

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

    def test_center_footprint_matches_timelapse_command_region(self):
        import sentinel_timelapse
        for source, span in (("sentinel-2", "38.4"), ("sentinel-3", "300")):
            options = {
                "source": source, "location_mode": "coords",
                "latitude": "43.65", "longitude": "-79.38", "span_km": span,
                "start": "2026-01-01", "end": "2026-01-07", "format": "mp4",
            }
            with self.subTest(source=source):
                command = local_gui.build_command("timelapse", options)
                expected = sentinel_timelapse.parse_args(command[3:]).bbox
                footprint = local_gui.render_footprint(options, "timelapse").bbox
                for actual, wanted in zip(footprint, expected):
                    self.assertAlmostEqual(actual, wanted, places=4)

    def test_center_footprint_matches_image_command_region(self):
        import changeBackground
        import sentinel
        import sentinel2
        for source, span in (("sentinel-2", "38.4"), ("sentinel-3", "300")):
            options = {
                "source": source, "location_mode": "coords",
                "latitude": "43.65", "longitude": "-79.38", "span_km": span,
            }
            with self.subTest(source=source):
                command = local_gui.build_command("image", options)
                with patch.object(sys, "argv", command[2:]):
                    args = changeBackground.parseArgs()
                region = sentinel2.request_region if source == "sentinel-2" else sentinel.request_geometry
                expected, _ = region(args)
                footprint = local_gui.render_footprint(options, "image").bbox
                for actual, wanted in zip(footprint, expected):
                    self.assertAlmostEqual(actual, wanted, places=4)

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



class JobFolderTests(unittest.TestCase):
    def test_a_folder_takes_one_running_job_at_a_time(self):
        server = local_gui.ThreadingHTTPServer(("127.0.0.1", 0), local_gui.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        folder = local_gui.ROOT / "gui_outputs" / "image" / "bolivia"
        running = local_gui.Job("running1", "image", ["python", "changeBackground.py", "--directory", str(folder)], {})
        running.status = "running"
        with patch.dict(local_gui.JOBS, {running.id: running}, clear=True), \
                patch.object(local_gui, "run_job") as run_job, contextlib.redirect_stdout(io.StringIO()):
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}/api/jobs", method="POST",
                data=json.dumps({"tool": "image", "options": {"source": "skyview", "directory": "gui_outputs/image/bolivia"}}).encode())
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request)
            self.assertEqual(caught.exception.code, 409)
            self.assertIn("running1 is still writing to gui_outputs/image/bolivia", json.load(caught.exception)["error"])
            caught.exception.close()
            self.assertEqual(list(local_gui.JOBS), ["running1"])
            # Once that job ends, the folder is free again.
            running.status = "completed"
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status, 202)
            self.assertEqual(len(local_gui.JOBS), 2)
            run_job.assert_called_once()


class WallArtTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        # ROOT is resolved in local_gui; macOS temp folders sit behind a symlink.
        self.root = Path(directory.name).resolve()
        self.outputs = self.root / "gui_outputs"
        self.outputs.mkdir()
        self.source = self.outputs / "render.png"
        Image.new("RGB", (900, 600), "green").save(self.source)
        for patcher in (patch.object(local_gui, "ROOT", self.root),
                        patch.object(local_gui, "GUI_OUTPUT_ROOTS", (self.outputs,)),
                        patch.object(local_gui, "WALL_ART_SIZE", 300)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_copy_is_made_once_and_remade_when_the_image_changes(self):
        with patch.object(local_gui.room_preview, "load_art", wraps=local_gui.room_preview.load_art) as load:
            for _ in range(2):
                art = local_gui.wall_art("gui_outputs/render.png")
            self.assertEqual(load.call_count, 1)
            self.assertEqual((art["width"], art["height"]), (900, 600))
            copy = self.outputs / "render.wallart.jpg"
            self.assertTrue(art["url"].startswith("/files/gui_outputs/render.wallart.jpg?v="))
            with Image.open(copy) as image:
                self.assertEqual((image.format, image.size), ("JPEG", (300, 200)))
            # A newer render replaces the copy, under a new address.
            later = copy.stat().st_mtime_ns + 10 ** 9
            os.utime(self.source, ns=(later, later))
            self.assertNotEqual(local_gui.wall_art("gui_outputs/render.png")["url"], art["url"])
            self.assertEqual(load.call_count, 2)

    def test_copies_stay_out_of_the_gallery(self):
        local_gui.wall_art("gui_outputs/render.png")
        names = [item["name"] for item in local_gui.artifact_index()["files"]]
        self.assertEqual(names, ["render.png"])

    def test_only_existing_images_inside_the_project_are_copied(self):
        (self.outputs / "notes.json").write_text("{}")
        for relative in ("../render.png", "gui_outputs/missing.png", "gui_outputs/notes.json", ""):
            with self.subTest(relative=relative), self.assertRaises(FileNotFoundError):
                local_gui.wall_art(relative)

    def test_endpoint_returns_the_copy_and_full_size(self):
        server = local_gui.ThreadingHTTPServer(("127.0.0.1", 0), local_gui.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        with contextlib.redirect_stdout(io.StringIO()):
            with urllib.request.urlopen(base + "/api/wall-art?path=gui_outputs/render.png") as response:
                art = json.load(response)
            self.assertEqual((art["width"], art["height"]), (900, 600))
            with urllib.request.urlopen(base + art["url"]) as response:
                self.assertEqual(response.headers["Content-Type"], "image/jpeg")
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(base + "/api/wall-art?path=../render.png")
            self.assertEqual(caught.exception.code, 404)
            caught.exception.close()



class SkyPositionEndpointTests(unittest.TestCase):
    def test_endpoint_resolves_targets_for_the_sky_map(self):
        server = local_gui.ThreadingHTTPServer(("127.0.0.1", 0), local_gui.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/api/sky-position?target="
        with contextlib.redirect_stdout(io.StringIO()):
            with patch.object(local_gui.skyview, "resolve", return_value=(83.82, -5.39)) as resolve, \
                    urllib.request.urlopen(url + "Orion%20Nebula") as response:
                self.assertEqual(json.load(response), {"ra": 83.82, "dec": -5.39})
            resolve.assert_called_once_with("Orion Nebula")
            for target, failure, status in (("", None, 400), ("Nowhere", ValueError("Couldn't find Nowhere"), 404),
                                            ("Vega", RuntimeError("SkyView is busy"), 502)):
                with self.subTest(target=target), patch.object(local_gui.skyview, "resolve", side_effect=failure), \
                        self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(url + target)
                self.assertEqual(caught.exception.code, status)
                caught.exception.close()

if __name__ == "__main__":
    unittest.main()