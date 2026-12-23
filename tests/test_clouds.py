"""Offline coverage of capture, retention and actual MP4 encoding."""
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import clouds


class CloudTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = clouds.met.load_yaml(Path("config.example.yaml"))
        self.options = self.config["pipelines"]["clouds"]
        self.options["slots"] = 2
        self.work = self.root / self.options["work_dir"]

    def test_archive_is_bounded_and_skips_repeats(self):
        now = datetime(2026, 12, 23, tzinfo=timezone.utc)
        source = self.root / "latest.JPG"
        folder = self.root / "archive"
        source.write_bytes(b"first")
        first = clouds.archive_latest(source, folder, now)
        self.assertEqual(first, clouds.archive_latest(source, folder, now + timedelta(hours=1)))
        source.write_bytes(b"second")
        last = clouds.archive_latest(source, folder, now + timedelta(hours=25))
        self.assertEqual(len(last), 1)
        self.assertFalse(first[0].exists())
        self.assertEqual(last[0].read_bytes(), b"second")

    @patch.object(clouds.dissolve, "WIDTH", 128)
    @patch.object(clouds.met, "fetch_bytes")
    def test_live_then_archive_and_failed_refresh(self, fetch):
        def jpeg(colour):
            return subprocess.check_output([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color={colour}:s=128x96",
                "-frames:v", "1", "-threads", "1", "-f", "mjpeg", "-",
            ])

        first, last = jpeg("red"), jpeg("blue")
        fetch.side_effect = [first, last] * 3
        clouds.capture(self.config, self.root)
        live = self.work / "cloud_live.mp4"
        day = self.work / "cloud_24h.mp4"
        self.assertTrue(live.stat().st_size)
        self.assertFalse(day.exists())
        with patch.object(clouds.dissolve, "render") as render:
            clouds.capture(self.config, self.root)
            render.assert_not_called()
        self.options["newest_first"] = True
        with patch.object(clouds, "datetime") as clock:
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(minutes=30)
            clouds.capture(self.config, self.root)
        self.assertTrue(day.stat().st_size)
        self.assertEqual(sorted((self.work / "archive").glob("*.JPG"))[-1].read_bytes(), first)
        previous = live.read_bytes()
        fetch.side_effect = [last, b"bad"]
        with self.assertRaises(ValueError):
            clouds.capture(self.config, self.root)
        self.assertEqual(live.read_bytes(), previous)
        self.assertFalse((self.root / "work/radar_live").exists())
