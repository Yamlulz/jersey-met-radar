"""Exercise the Tchian render path without live feeds or publishing."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import r2h_render_chunked as renderer


class DissolveTests(unittest.TestCase):
    def test_target_speed(self):
        self.assertEqual(renderer.speed_factor(15, 8), 1.875)
        self.assertEqual(renderer.speed_factor(3, 8), 1)
        self.assertEqual(renderer.speed_factor(146.5, 8), 18)
        with self.assertRaises(ValueError):
            renderer.speed_factor(15, 0)

    def test_chunk_boundary_singleton_and_bake(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(renderer, 'WIDTH', 128), \
                patch.object(renderer, 'CHUNK', 2), patch.object(renderer, 'ROOT', Path(tmp)):
            folder = Path(tmp) / 'work/radar_archive_24h/wide_archive'
            folder.mkdir(parents=True)
            for i, colour in enumerate(('red', 'blue', 'yellow')):
                subprocess.run([
                    'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color={colour}:s=128x96',
                    '-frames:v', '1', '-threads', '1', str(folder / f'20260119_120{i}00_Radar10.JPG')
                ], check=True)
            (folder / '20260119_120000_Radar01.JPG').touch()
            (folder / '20260119_120300_Radarzoom10.JPG').touch()
            frames = renderer.picks_for('wide', 25)
            self.assertEqual(len(frames), 3)
            film = renderer.render('wide', frames, Path(tmp))
            self.assertAlmostEqual(renderer._dur(film), 4, delta=0.15)
            video = renderer.bake('wide', film, 2)
            self.assertAlmostEqual(renderer._dur(video), 2, delta=0.15)
            rate = subprocess.check_output([
                'ffprobe', '-v', 'error', '-select_streams', 'v:0',
                '-show_entries', 'stream=r_frame_rate', '-of', 'csv=p=0', video
            ], text=True)
            self.assertEqual(rate.strip(), '48/1')
