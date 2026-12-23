import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw

from scripts.events import preserve


class EventTests(unittest.TestCase):
    def test_quiet_moving_repeat_and_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive, clouds = root / "events", root / "clouds"
            clouds.mkdir()
            start = datetime(2026, 12, 22, 17)

            def sequence(hour, moving):
                paths = []
                for i in range(5):
                    stamp = start + timedelta(hours=hour, minutes=i * 5)
                    path = root / stamp.strftime("%Y%m%d_%H%M%S_Radar10.JPG")
                    image = Image.new("RGB", (160, 120), "#287699")
                    x = i * 10 if moving else 0
                    ImageDraw.Draw(image).rectangle((35+x, 25, 55+x, 80), fill="blue")
                    image.save(path)
                    paths.append(path)
                return paths

            self.assertIsNone(preserve(sequence(0, False), archive, clouds))
            cloud = start.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ.JPG")
            (clouds / cloud).write_bytes(b"satellite")
            frames = sequence(1, True)
            stamp = (start + timedelta(hours=1)).astimezone(timezone.utc)
            name = stamp.strftime("%Y%m%dT%H%M%SZ.JPG")
            (clouds / name).write_bytes(b"current")
            first = preserve(frames, archive, clouds)
            self.assertEqual(json.loads((first / "event.json").read_text())["satellite"], [name])
            self.assertTrue((first / "preview.jpg").is_file())
            self.assertIsNone(preserve(sequence(2, True), archive, clouds))
            second = preserve(sequence(4, True), archive, clouds, limit=1)
            self.assertTrue(second.exists())
            self.assertFalse(first.exists())
            self.assertTrue(frames[0].exists())
