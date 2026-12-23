"""Capture Jersey Met satellite imagery separately from the radar feed."""
import argparse
import hashlib
import json
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import met_animator as met
from . import r2h_render_chunked as dissolve


def archive_latest(source, archive, now):
    """Keep one copy per change. Filenames record receipt, not observation time."""
    archive.mkdir(parents=True, exist_ok=True)
    frames = sorted(archive.glob("????????T??????Z.JPG"))
    cutoff = (now - timedelta(hours=24)).strftime("%Y%m%dT%H%M%SZ")
    current = [p for p in frames if p.stem >= cutoff]
    data = source.read_bytes()
    if not current or current[-1].read_bytes() != data:
        path = archive / now.strftime("%Y%m%dT%H%M%SZ.JPG")
        with tempfile.TemporaryDirectory(dir=archive) as tmp:
            staged = Path(tmp) / path.name
            staged.write_bytes(data)
            staged.replace(path)
        if not current or current[-1] != path:
            current.append(path)
    for path in frames:
        if path.stem < cutoff:
            path.unlink()
    return current


def movie(frames, output, target, force=False):
    """Build a standalone film and publish its input fingerprint last."""
    if len(frames) < 2:
        print(f"{output.name}: waiting for a second distinct capture")
        return
    state = output.with_suffix(".json")
    digest = hashlib.sha256()
    digest.update(str(target).encode())
    for path in frames:
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    key = digest.hexdigest()
    if not force and output.exists() and output.stat().st_size and state.exists():
        if json.loads(state.read_text())["digest"] == key:
            return
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp)
        original = dissolve.render("cloud", frames, folder)
        video = dissolve.bake("cloud", original, target)
        if dissolve._dur(video) <= 0:
            raise RuntimeError("Empty satellite animation")
        metadata = folder / "inputs.json"
        metadata.write_text(json.dumps({
            "digest": key, "inputs": [p.name for p in frames],
            "rendered_utc": datetime.now(timezone.utc).isoformat(),
        }, indent=2))
        video.replace(output)
        metadata.replace(state)


def capture(config, root, force=False):
    settings = config["pipelines"]["clouds"]
    work = met.resolve_path(root, settings["work_dir"])
    slots = int(settings["slots"])
    target = float(settings["target_seconds"])
    if not 2 <= slots <= 99 or dissolve.CHUNK < 2:
        raise ValueError("Expected 2–99 slots and a chunk size of at least two")
    dissolve.speed_factor(1, target)
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        folder = Path(tmp)
        met.download_sequence(config["data"]["base_url"], folder, settings["prefix"],
                              settings["extension"], slots, work / "capture.log")
        frames = sorted(folder.glob("*"))
        if settings["newest_first"]:
            frames.reverse()
        # Verify the whole sequence before modifying retained captures.
        for frame in frames:
            subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", frame,
                            "-frames:v", "1", "-f", "null", "-"], check=True)
        history = archive_latest(frames[-1], work / "archive", datetime.now(timezone.utc))
        movie(frames, work / "cloud_live.mp4", target, force)
        movie(history, work / "cloud_24h.mp4", target, force)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    capture(met.load_yaml(args.config), args.config.resolve().parent, args.force)


if __name__ == "__main__":
    main()
