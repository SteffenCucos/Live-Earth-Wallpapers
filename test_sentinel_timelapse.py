import contextlib
import datetime as dt
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import cv2
import sentinel_timelapse as timelapse


class TimelapseTests(unittest.TestCase):
    def test_cumulative_images_and_encoders(self):
        for format in ('gif', 'mp4'):
            with self.subTest(format=format), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / 'result'
                args = timelapse.parse_args([
                    '--city', 'mAdRiD', '--start', '2026-01-31', '--end', '2026-02-02',
                    '--width', '64', '--height', '64', '--workers', '2', '--format', format, '--output', str(output),
                ])
                first = Image.new('RGBA', (64, 64), (200, 20, 30, 255))
                second = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
                second.paste((10, 180, 40, 255), (0, 32, 32, 64))
                third = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
                calls = []
                sessions = []
                completed = []
                second_ready = threading.Event()
                images = {'2026-01-31': first, '2026-02-01': second, '2026-02-02': third}
                def download(session, params, size, **kwargs):
                    day = params['TIME'][:10]
                    calls.append(params['TIME'])
                    sessions.append(session)
                    if day == '2026-01-31':
                        if not second_ready.wait(timeout=5):
                            raise AssertionError('Downloads did not overlap')
                    completed.append(day)
                    if day == '2026-02-01':
                        second_ready.set()
                    return images[day], 'https://example.test/image'
                with patch.object(timelapse, 'download_day', side_effect=download):
                    animation = timelapse.generate(args)
                self.assertEqual(sorted(calls), [f'{day}T00:00:00.000Z/{day}T23:59:59.999Z'
                                        for day in ('2026-01-31', '2026-02-01', '2026-02-02')])
                self.assertLess(completed.index('2026-02-01'), completed.index('2026-01-31'))
                self.assertEqual(len({id(session) for session in sessions}), 3)
                with Image.open(output / 'frames/2026-01-31.png') as initial:
                    self.assertEqual(initial.getpixel((10, 40)), (200, 20, 30, 255))
                with Image.open(output / 'frames/2026-02-02.png') as final:
                    self.assertEqual(final.getpixel((10, 40)), (10, 180, 40, 255))
                    self.assertEqual(final.getpixel((50, 40)), (200, 20, 30, 255))
                manifest = json.loads((output / 'manifest.json').read_text())
                self.assertTrue(manifest['days'][-1]['empty'])
                self.assertEqual([entry['date'] for entry in manifest['days']],
                                 ['2026-01-31', '2026-02-01', '2026-02-02'])
                self.assertEqual(len(list((output / 'daily').glob('*.png'))), 3)
                if format == 'gif':
                    with Image.open(animation) as gif:
                        self.assertEqual(gif.n_frames, 3)
                        self.assertEqual(gif.size, (64, 64))
                else:
                    video = cv2.VideoCapture(str(animation))
                    try:
                        self.assertTrue(video.isOpened())
                        self.assertEqual(int(video.get(cv2.CAP_PROP_FRAME_COUNT)), 3)
                    finally:
                        video.release()
                with patch.object(timelapse, 'download_day') as network, patch.object(timelapse, 'save_frame') as save:
                    timelapse.generate(args)
                    network.assert_not_called()
                    save.assert_not_called()
                args.width = 128
                with self.assertRaisesRegex(ValueError, 'different region'):
                    timelapse.generate(args)

    def test_partial_run_retries_only_missing_or_invalid_days(self):
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args([
                '--city', 'Madrid', '--start', '2026-01-01', '--end', '2026-01-04',
                '--width', '64', '--height', '64', '--workers', '1', '--output', directory,
            ])
            output = Path(directory)
            daily_dir = output / 'daily'
            daily_dir.mkdir()
            # Legacy interrupted run: files are present but there is no manifest.
            valid = daily_dir / '2026-01-01.png'
            Image.new('RGBA', (64, 64), (100, 50, 10, 255)).save(valid)
            original = valid.read_bytes()
            (daily_dir / '2026-01-02.png').write_bytes(b'truncated PNG')
            Image.new('RGBA', (32, 32)).save(daily_dir / '2026-01-03.png')
            (daily_dir / '2026-01-04.png.part').write_bytes(b'interrupted write')
            calls = []
            def download(session, params, size, **kwargs):
                calls.append(params['TIME'][:10])
                return Image.new('RGBA', size, (0, 0, 0, 0)), 'https://example.test/image'
            with patch.object(timelapse, 'download_day', side_effect=download):
                timelapse.generate(args)
            self.assertEqual(calls, ['2026-01-02', '2026-01-03', '2026-01-04'])
            self.assertEqual(valid.read_bytes(), original)
            self.assertFalse((daily_dir / '2026-01-04.png.part').exists())
            with Image.open(output / 'frames/2026-01-04.png') as frame:
                self.assertEqual(frame.getpixel((40, 40)), (100, 50, 10, 255))
            # Extend the range: only the new day needs a download.
            calls.clear()
            args.end = dt.date(2026, 1, 5)
            with patch.object(timelapse, 'download_day', side_effect=download):
                timelapse.generate(args)
            self.assertEqual(calls, ['2026-01-05'])
            self.assertEqual(len(json.loads((output / 'manifest.json').read_text())['days']), 5)

    def test_failed_first_download_preserves_identity_for_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args([
                '--city', 'Madrid', '--start', '2026-01-01', '--end', '2026-01-01',
                '--width', '64', '--height', '64', '--output', directory,
            ])
            with patch.object(timelapse, 'download_day', side_effect=timelapse.DownloadError('network failure')):
                timelapse.generate(args)
            manifest = json.loads((Path(directory) / 'manifest.json').read_text())
            self.assertEqual(manifest['days'][0]['status'], 'skipped')
            self.assertFalse((Path(directory) / 'daily/2026-01-01.png').exists())
            self.assertTrue((Path(directory) / 'manifest.json').exists())
            with patch.object(timelapse, 'download_day', return_value=(
                Image.new('RGBA', (64, 64)), 'https://example.test/image'
            )) as network:
                timelapse.generate(args)
                self.assertEqual(network.call_count, 1)

    def test_truncated_response_is_retried_and_failure_names_day(self):
        buffer = io.BytesIO()
        Image.new('RGBA', (64, 64), (90, 120, 30, 255)).save(buffer, format='PNG')
        good = buffer.getvalue()
        bad = good[:len(good) // 2]
        def response(data):
            result = Mock()
            result.headers = {'Content-Type': 'image/png'}
            result.content = data
            result.url = 'https://example.test/image'
            return result
        session = Mock()
        session.get.side_effect = [response(bad), response(good)]
        params = {'TIME': '2025-05-24T00:00:00Z/2025-05-24T23:59:59Z'}
        with patch.object(timelapse.time, 'sleep') as sleep:
            image, _ = timelapse.download_day(session, params, (64, 64), attempts=3)
            self.assertEqual(image.getpixel((0, 0)), (90, 120, 30, 255))
            image.close()
            self.assertEqual(session.get.call_count, 2)
            sleep.assert_called_once_with(2)
        session.get.side_effect = None
        session.get.return_value = response(bad)
        with patch.object(timelapse.time, 'sleep'), self.assertRaisesRegex(
            RuntimeError, '2025-05-24 UTC after 2 attempts'
        ):
            timelapse.download_day(session, params, (64, 64), attempts=2)

    def test_file_corrupted_before_compositing_is_downloaded_again(self):
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args([
                '--city', 'Madrid', '--start', '2025-05-23', '--end', '2025-05-23',
                '--width', '64', '--height', '64', '--output', directory,
            ])
            original_download = timelapse.download_to_file
            def corrupt_once(args, day, daily_dir, force=False, **kwargs):
                result = original_download(args, day, daily_dir, force=force, **kwargs)
                if not force:
                    result[0].write_bytes(b'truncated PNG')
                return result
            def download(*args, **kwargs):
                return Image.new('RGBA', (64, 64), (90, 120, 30, 255)), 'https://example.test/image'
            with patch.object(timelapse, 'download_day', side_effect=download) as network, patch.object(
                timelapse, 'download_to_file', side_effect=corrupt_once
            ):
                timelapse.generate(args)
                self.assertEqual(network.call_count, 2)
            with Image.open(Path(directory) / 'frames/2025-05-23.png') as frame:
                self.assertEqual(frame.getpixel((40, 40)), (90, 120, 30, 255))

    def test_unavailable_middle_day_carries_forward_and_later_day_composites(self):
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args([
                '--city', 'Madrid', '--start', '2025-06-05', '--end', '2025-06-07',
                '--width', '64', '--height', '64', '--output', directory,
            ])
            self.assertEqual(args.retries, 3)
            def download(session, params, size, **kwargs):
                day = params['TIME'][:10]
                if day == '2025-06-06':
                    raise timelapse.DownloadError('HTTP 500 after 3 attempts')
                colour = (100, 50, 10, 255) if day == '2025-06-05' else (10, 150, 80, 255)
                return Image.new('RGBA', size, colour), 'https://example.test/image'
            with patch.object(timelapse, 'download_day', side_effect=download):
                timelapse.generate(args)
            output = Path(directory)
            with Image.open(output / 'frames/2025-06-06.png') as frame:
                self.assertEqual(frame.getpixel((40, 40)), (100, 50, 10, 255))
            with Image.open(output / 'frames/2025-06-07.png') as frame:
                self.assertEqual(frame.getpixel((40, 40)), (10, 150, 80, 255))
            self.assertFalse((output / 'daily/2025-06-06.png').exists())
            manifest = json.loads((output / 'manifest.json').read_text())
            self.assertEqual(manifest['days'][1]['status'], 'skipped')
            self.assertIn('500', manifest['days'][1]['error'])
            with patch.object(timelapse, 'download_day', return_value=(
                Image.new('RGBA', (64, 64)), 'https://example.test/image'
            )) as network:
                timelapse.generate(args)
                self.assertEqual(network.call_count, 1)
                self.assertTrue(network.call_args.args[1]['TIME'].startswith('2025-06-06'))

    def test_increment_periods_step_from_start(self):
        d = dt.date
        self.assertEqual(timelapse.increment_periods(d(2026, 1, 1), d(2026, 1, 3), 'day'),
                         [(d(2026, 1, 1), d(2026, 1, 1)), (d(2026, 1, 2), d(2026, 1, 2)),
                          (d(2026, 1, 3), d(2026, 1, 3))])
        self.assertEqual(timelapse.increment_periods(d(2026, 1, 1), d(2026, 1, 10), 'week'),
                         [(d(2026, 1, 1), d(2026, 1, 7)), (d(2026, 1, 8), d(2026, 1, 10))])
        # Month steps clamp to short months without drifting off the start day.
        self.assertEqual(timelapse.increment_periods(d(2026, 1, 31), d(2026, 4, 2), 'month'),
                         [(d(2026, 1, 31), d(2026, 2, 27)), (d(2026, 2, 28), d(2026, 3, 30)),
                          (d(2026, 3, 31), d(2026, 4, 2))])

    def test_weekly_increment_composites_every_day_into_period_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args([
                '--city', 'Madrid', '--start', '2026-01-01', '--end', '2026-01-10',
                '--increment', 'week', '--width', '64', '--height', '64', '--output', directory,
            ])
            def download(session, params, size, **kwargs):
                image = Image.new('RGBA', size)
                day = params['TIME'][:10]
                if day == '2026-01-03':
                    image.paste((200, 20, 30, 255), (0, 0, 32, 64))
                if day == '2026-01-07':
                    image.paste((10, 180, 40, 255), (32, 0, 64, 64))
                return image, 'https://example.test/image'
            with patch.object(timelapse, 'download_day', side_effect=download) as network, \
                    contextlib.redirect_stdout(io.StringIO()):
                animation = timelapse.generate(args)
            self.assertEqual(network.call_count, 10)
            output = Path(directory)
            self.assertEqual(sorted(path.name for path in (output / 'frames').glob('*.png')),
                             ['2026-01-01_2026-01-07.png', '2026-01-08_2026-01-10.png'])
            with Image.open(output / 'frames/2026-01-01_2026-01-07.png') as frame:
                self.assertEqual(frame.getpixel((10, 10)), (200, 20, 30, 255))
                self.assertEqual(frame.getpixel((50, 10)), (10, 180, 40, 255))
            with Image.open(animation) as gif:
                self.assertEqual(gif.n_frames, 2)
            manifest = json.loads((output / 'manifest.json').read_text())
            self.assertEqual(manifest['increment'], 'week')
            self.assertEqual(manifest['format'], 'gif')
            self.assertEqual(manifest['output'], str(output.resolve()))
            self.assertEqual(len(manifest['days']), 10)
            with patch.object(timelapse, 'download_day') as network, patch.object(timelapse, 'save_frame') as save, \
                    contextlib.redirect_stdout(io.StringIO()):
                timelapse.generate(args)
                network.assert_not_called()
                save.assert_not_called()

    def test_http_500_attempt_limit(self):
        session = Mock()
        session.get.side_effect = timelapse.requests.HTTPError('500 Server Error')
        with patch.object(timelapse.time, 'sleep'), self.assertRaises(timelapse.DownloadError):
            timelapse.download_day(session, {'TIME': '2025-06-06'}, (64, 64))
        self.assertEqual(session.get.call_count, 3)

    def test_frame_corruption_and_changed_daily_rebuild_from_that_day(self):
        with tempfile.TemporaryDirectory() as directory:
            args = timelapse.parse_args([
                '--city', 'Madrid', '--start', '2025-06-05', '--end', '2025-06-07',
                '--width', '64', '--height', '64', '--output', directory,
            ])
            def download(*a, **kw):
                return Image.new('RGBA', (64, 64)), 'https://example.test/image'
            with patch.object(timelapse, 'download_day', side_effect=download):
                timelapse.generate(args)
            output = Path(directory)
            (output / 'frames/2025-06-06.png').write_bytes(b'truncated')
            with patch.object(timelapse, 'download_day') as network, patch.object(
                timelapse, 'save_frame', wraps=timelapse.save_frame
            ) as save:
                timelapse.generate(args)
                network.assert_not_called()
                self.assertEqual([call.args[1].name for call in save.call_args_list],
                                 ['2025-06-06.png', '2025-06-07.png'])
            Image.new('RGBA', (64, 64), (10, 80, 150, 255)).save(output / 'daily/2025-06-06.png')
            with patch.object(timelapse, 'save_frame', wraps=timelapse.save_frame) as save:
                timelapse.generate(args)
                self.assertEqual(save.call_count, 2)
            with Image.open(output / 'frames/2025-06-07.png') as final:
                self.assertEqual(final.getpixel((40, 40)), (10, 80, 150, 255))
            args.start = dt.date(2025, 6, 6)
            with patch.object(timelapse, 'save_frame', wraps=timelapse.save_frame) as save:
                timelapse.generate(args)
                self.assertEqual(save.call_count, 2)

    def test_frame_write_retries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '2025-06-06.png'
            frame = Mock()
            def write(*args, **kwargs):
                Image.new('RGBA', (64, 64)).save(*args, **kwargs)
            frame.save.side_effect = [OSError('temporary write failure'), None]
            # The second call writes a real PNG for integrity validation.
            calls = []
            def flaky(*args, **kwargs):
                calls.append(1)
                if len(calls) == 1:
                    raise OSError('temporary write failure')
                write(*args, **kwargs)
            frame.save.side_effect = flaky
            with patch.object(timelapse.time, 'sleep'):
                timelapse.save_frame(frame, path)
            self.assertEqual(len(calls), 2)
            self.assertTrue(path.exists())
            frame.save.side_effect = OSError('disk unavailable')
            with patch.object(timelapse.time, 'sleep'), self.assertRaisesRegex(RuntimeError, 'after 3 attempts'):
                timelapse.save_frame(frame, path)
            self.assertTrue(path.exists())

    def test_worker_defaults_and_override(self):
        base = ['--city', 'Madrid', '--start', '2026-01-01', '--end', '2026-01-02', '--output', 'unused']
        for cores, expected in ((8, 7), (1, 1), (None, 1)):
            with patch.object(timelapse.os, 'cpu_count', return_value=cores):
                self.assertEqual(timelapse.parse_args(base).workers, expected)
        self.assertEqual(timelapse.parse_args(base + ['--workers', '3']).workers, 3)
        for value in ('0', '-1'):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                timelapse.parse_args(base + ['--workers', value])
            self.assertEqual(error.exception.code, 2)

    def test_sentinel3_accepts_dimensions_above_4096(self):
        args = timelapse.parse_args([
            '--source', 'sentinel-3', '--coords', '31.4', '34.4',
            '--start', '2026-01-01', '--end', '2026-01-01',
            '--width', '6001', '--height', '3001', '--format', 'gif', '--output', 'unused',
        ])
        self.assertEqual((args.width, args.height), (6001, 3001))

    def test_bbox_axis_order(self):
        args = timelapse.parse_args(['--bbox', '-5', '39', '-2', '42', '--start', '2026-01-01',
                                    '--end', '2026-01-01', '--output', 'unused'])
        params = timelapse.request_params(args, dt.date(2026, 1, 1))
        self.assertEqual(params['BBOX'], '39.0,-5.0,42.0,-2.0')

    def test_sentinel3_tiling_stitches_edge_tiles(self):
        def response_for(request_params):
            width = int(request_params["WIDTH"])
            height = int(request_params["HEIGHT"])
            image = io.BytesIO()
            Image.new("RGBA", (width, height), (40, 80, 120, 255)).save(image, format="PNG")
            response = Mock()
            response.headers = {"Content-Type": "image/png"}
            response.content = image.getvalue()
            response.url = "https://example.test/tile"
            return response

        session = Mock()
        session.get.side_effect = lambda _endpoint, params, timeout: response_for(params)
        params = {
            "TIME": "2025-06-06T00:00:00Z/2025-06-06T23:59:59Z",
            "WIDTH": 6001,
            "HEIGHT": 3001,
            "BBOX": "0,0,9,9",
        }
        image, _ = timelapse.download_day(session, params, (6001, 3001))
        try:
            self.assertEqual(image.size, (6001, 3001))
            self.assertEqual(session.get.call_count, 6)
            requested_sizes = [
                (int(call.kwargs["params"]["WIDTH"]), int(call.kwargs["params"]["HEIGHT"]))
                for call in session.get.call_args_list
            ]
            self.assertEqual(
                requested_sizes,
                [(3000, 3000), (3000, 3000), (1, 3000),
                 (3000, 1), (3000, 1), (1, 1)],
            )
        finally:
            image.close()


if __name__ == '__main__':
    unittest.main()
