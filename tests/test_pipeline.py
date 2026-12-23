"""Exercise the pipeline with generated JPEGs, without a network or credentials."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import met_animator as radar


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jpeg = subprocess.check_output([
            'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=96x96',
            '-frames:v', '1', '-threads', '1', '-f', 'mjpeg', '-',
        ])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = radar.load_yaml(Path('config.example.yaml'))
        self.live = self.cfg['pipelines']['radar_live']
        self.state = self.root / self.live['state_file']
        self.video = self.root / self.live['wide']['out_file']
        mock = patch.object(radar, 'fetch_bytes', return_value=self.jpeg)
        self.fetch = mock.start()
        self.addCleanup(mock.stop)

    def run_live(self):
        return radar.radar_live(self.cfg, self.root, False)

    def test_live_rebuilds_missing_output_and_skips_unchanged(self):
        self.assertEqual(self.run_live(), 0)
        self.assertTrue(self.state.is_file())
        with patch.object(radar, 'ffmpeg_build') as build:
            self.assertEqual(self.run_live(), 0)
            build.assert_not_called()
        self.video.unlink()
        self.assertEqual(self.run_live(), 0)
        self.assertTrue(self.video.is_file())

    def test_retry_after_encoder_failure(self):
        self.video.parent.mkdir(parents=True)
        self.video.write_bytes(b'previous video')
        with patch.object(radar, 'run_cmd', return_value=(False, 'failed')):
            self.assertNotEqual(self.run_live(), 0)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.video.read_bytes(), b'previous video')
        self.assertEqual(self.run_live(), 0)
        self.assertTrue(self.state.exists())

    def test_publish_failure_does_not_advance_state(self):
        self.cfg['publish']['enabled'] = True
        self.live['wide']['remote_target'] = 'example.invalid:/video'
        with patch.object(radar, 'scp_upload', return_value=False) as upload:
            self.assertNotEqual(self.run_live(), 0)
            upload.assert_called_once()
        self.assertFalse(self.state.exists())

    def test_corrupt_download_preserves_previous_video(self):
        self.assertEqual(self.run_live(), 0)
        previous = self.video.read_bytes()
        self.fetch.return_value = b'<html>Service unavailable</html>'
        with self.assertRaises(ValueError):
            self.run_live()
        self.assertEqual(self.video.read_bytes(), previous)

    def test_archive_warmup_render_and_hourly_gate(self):
        cfg = self.cfg['pipelines']['radar_archive_24h']
        marker = self.root / cfg['last_built_hour_file']
        with patch.object(radar, 'now_ts', side_effect=[
            f'20261222_12{i:02d}00' for i in range(5) for _ in range(2)
        ]), patch.object(radar.time, 'time', return_value=radar.parse_archive_ts('20261222_121000_x.jpg')):
            for _ in range(3):
                self.assertEqual(radar.radar_archive_24h(self.cfg, self.root, False), 0)
                self.assertFalse(marker.exists())
            self.assertEqual(radar.radar_archive_24h(self.cfg, self.root, False), 0)
            self.assertTrue(marker.exists())
            for view in ('wide', 'zoom'):
                self.assertGreater((self.root / cfg[view]['out_file']).stat().st_size, 0)
            with patch.object(radar, 'encode_video') as encoder:
                self.assertEqual(radar.radar_archive_24h(self.cfg, self.root, False), 0)
                encoder.assert_not_called()

    def test_empty_render_never_replaces_movie(self):
        self.video.parent.mkdir(parents=True)
        self.video.write_bytes(b'original')
        with patch.object(radar, 'run_cmd', side_effect=[(True, ''), (True, '0')]):
            self.assertFalse(radar.encode_video(['ffmpeg'], self.video, self.root / 'test.log'))
        self.assertEqual(self.video.read_bytes(), b'original')

    def test_archive_selects_only_exact_slots_in_time_order(self):
        archive = self.root / 'archive'
        archive.mkdir()
        staging = self.root / 'staging'
        staging.mkdir()
        keep = staging / 'notes.txt'
        keep.write_text('keep')
        for name in ('120200_Radar10', '120100_Radar10', '120300_Radar100',
                     '120100_Radarzoom10', '100000_Radar10', '140000_Radar10'):
            (archive / f'20261222_{name}.JPG').write_text(name)
        now = radar.parse_archive_ts('20261222_121000_x.jpg')
        with patch.object(radar.time, 'time', return_value=now):
            count = radar.prepare_tmp_frames(archive, staging, 'radar10', 3600)
        self.assertEqual(count, 2)
        self.assertEqual((staging / 'frame_00001.jpg').read_text(), '120100_Radar10')
        self.assertTrue(keep.exists())
