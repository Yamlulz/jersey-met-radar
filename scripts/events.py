"""Keep visually active sequences from a rolling radar archive for later review."""
import argparse
import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageChops, ImageOps

from .r2h_render_chunked import ROOT, picks_for


def capture_time(name):
    return datetime.strptime(name[:15], "%Y%m%d_%H%M%S").timestamp()


def rain_mask(path):
    """Suppress static map colours, the clock and the logo on Jersey Met wide frames."""
    with Image.open(path) as image:
        small = image.convert("RGB").resize((160, 120))
    red, green, blue = small.crop((10, 12, 145, 104)).split()
    # Sea is teal. Pick deep blue echoes and vivid green, yellow or magenta cores.
    cool = ImageChops.subtract(blue, green).point(lambda v: 255 if v > 45 else 0)
    warm = ImageChops.lighter(red, green).point(lambda v: 255 if v > 185 else 0)
    return ImageChops.lighter(cool, warm)


def activity(frames):
    """Measure mean changed area, giving extra weight to the central islands."""
    previous = rain_mask(frames[0])
    changes = []
    for path in frames[1:]:
        current = rain_mask(path)
        delta = ImageChops.difference(previous, current)
        centre = delta.crop((53, 36, 85, 60))
        changes.append(delta.histogram()[255] + 3 * centre.histogram()[255])
        previous = current
    return sum(changes) / len(changes)


def preserve(frames, archive, clouds, limit=30, threshold=100):
    """Use a two-hour cooldown. Never prune the input archive or unrelated folders."""
    if limit < 1 or len(frames) < 4:
        return None
    end = capture_time(frames[-1].name)
    frames = [p for p in frames if end - capture_time(p.name) <= 7200]
    if len(frames) < 4:
        return None
    archive.mkdir(parents=True, exist_ok=True)
    saved = sorted(p for p in archive.glob("event-????????_??????")
                   if not p.is_symlink() and (p / "event.json").is_file())
    if saved and end - capture_time(saved[-1].name[6:]) < 7200:
        return None
    score = activity(frames)
    if score < threshold:
        return None
    start = capture_time(frames[0].name)
    satellites = []
    for path in sorted(clouds.glob("????????T??????Z.JPG")):
        utc = datetime.strptime(path.stem, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        if start <= utc.timestamp() <= end:
            satellites.append(path)
    destination = archive / ("event-" + frames[-1].name[:15])
    with tempfile.TemporaryDirectory(dir=archive) as tmp:
        folder = Path(tmp) / "event"
        folder.mkdir()
        for path in frames + satellites:
            shutil.copy2(path, folder / path.name)
        preview = Image.new("RGB", (960, 246))
        for i in range(3):
            with Image.open(frames[i * (len(frames) - 1) // 2]) as im:
                preview.paste(ImageOps.contain(im, (320, 246)), (320 * i, 0))
        preview.save(folder / "preview.jpg", quality=90)
        (folder / "event.json").write_text(json.dumps({
            "activity": round(score, 2), "radar": [p.name for p in frames],
            "satellite": [p.name for p in satellites],
        }, indent=2))
        folder.rename(destination)
    for old in saved[:max(0, len(saved) + 1 - limit)]:
        shutil.rmtree(old)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--threshold", type=float, default=100)
    args = parser.parse_args()
    work = ROOT / "work"
    saved = preserve(picks_for("wide", 25), work / "events", work / "clouds/archive",
                     args.limit, args.threshold)
    print(saved or "No new event")


if __name__ == "__main__":
    main()
