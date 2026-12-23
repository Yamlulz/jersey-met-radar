#!/usr/bin/env python3
"""Render chronological snapshot groups in bounded batches, then retime the film."""
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(os.environ.get("R2H_ROOT", Path(__file__).resolve().parents[1]))
OUT = Path(os.environ.get("R2H_OUT", ROOT / "uat"))
HOLD = 3.0
XFADE = 2.5
STEP = HOLD - XFADE
FPS_IN = 24                      # was 48; halves per-input buffering, fps=24 filter unchanged
FR = 48
CHUNK = int(os.environ.get("R2H_CHUNK", "32"))

WIDTH = 1280


def picks_for(side, count):
    """Select the highest available slot per capture timestamp in this view."""
    folder = ROOT / "work" / "radar_archive_24h" / f"{side}_archive"
    prefix = "Radarzoom" if side == "zoom" else "Radar"
    pattern = re.compile(r"(\d{8}_\d{6})_" + prefix + r"(\d+)\.JPG")
    groups = {}
    for path in folder.glob("*.JPG"):
        match = pattern.fullmatch(path.name)
        if match:
            stamp, slot = match.groups()
            if stamp not in groups or int(slot) > groups[stamp][0]:
                groups[stamp] = (int(slot), path)
    return [groups[key][1] for key in sorted(groups)[-count:]]


def _run(cmd, tag):
    t0 = time.time()
    subprocess.run(cmd, check=True)
    dt = time.time() - t0
    print(f"  [{tag}] {dt:.1f}s", flush=True)
    return dt


def render_chunk(side, frames, part_idx, part_path):
    n = len(frames)
    iv = []
    for f in frames:
        iv += ["-loop", "1", "-t", str(HOLD), "-framerate", str(FPS_IN), "-i", f]
    cf = [f"[{i}:v]scale={WIDTH}:-2:flags=lanczos,setsar=1,fps={FPS_IN}[p{i}]" for i in range(n)]
    if n == 1:
        cf.append("[p0]null[vn]")
    parts, prev = [], "p0"
    for k in range(1, n):
        off = (k - 1) * STEP + HOLD - XFADE
        outt = "vn" if k == n - 1 else f"t{k}"
        parts.append(f"[{prev}][p{k}]xfade=transition=fade:duration={XFADE}:offset={off:.3f}[{outt}]")
        prev = outt
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *iv,
           "-filter_complex_threads", "2", "-filter_complex", ";".join(cf + parts), "-map", "[vn]",
           "-r", str(FR), "-c:v", "libx264", "-preset", "medium", "-crf", "18",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", part_path]
    return _run(cmd, f"{side}.chunk{part_idx}({n}g)")


def stitch_many(part_paths, out_path):
    """Single-pass overlap-fade stitch of N parts: one re-encode generation.
    Full parts span 0.5m + 2.5 seconds; fade starts at k*(part_dur-XFADE)."""
    n = len(part_paths)
    dur0 = _dur(part_paths[0])
    iv = []
    for p in part_paths:
        iv += ["-i", p]
    parts, prev = [], "0:v"
    for k in range(1, n):
        off = k * (dur0 - XFADE)
        outt = "outv" if k == n - 1 else f"s{k}"
        parts.append(f"[{prev}][{k}:v]xfade=transition=fade:duration={XFADE}:offset={off:.3f}[{outt}]")
        prev = outt
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *iv,
           "-filter_complex_threads", "2", "-filter_complex", ";".join(parts), "-map", "[outv]", "-r", str(FR),
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-an", out_path]
    return _run(cmd, f"stitch-many ({n} parts)")


def render(side, frames, folder):
    chunks = [frames[i:i + CHUNK] for i in range(0, len(frames), CHUNK)]
    print(f"[{side}] {len(frames)} frames -> {len(chunks)} chunks of <= {CHUNK}", flush=True)
    part_paths = []
    for i, ch in enumerate(chunks):
        pp = folder / f"{side}.chunk{i:03d}.mp4"
        render_chunk(side, ch, i, pp)
        part_paths.append(pp)

    final = folder / f"{side}.mp4"
    if len(part_paths) == 1:
        shutil.copyfile(part_paths[0], final)
    else:
        # single-pass overlap-fade stitch (one re-encode generation, one decoder per part:
        # only len(chunks) decoded video streams, not hundreds of image inputs)
        stitch_many(part_paths, final)
        for pp in part_paths:
            os.remove(pp)

    # Expected duration: hold*n - overlap*(n-1) = 0.5n + 2.5
    expect = HOLD * len(frames) - XFADE * (len(frames) - 1)
    got = _dur(final)
    print(f"  {side}: duration {got:.3f}s (original recipe expects {expect:.1f}s)", flush=True)
    if abs(got - expect) > 0.15:
        raise SystemExit(f"DURATION MISMATCH {side}: {got} vs {expect}")
    return final


def _dur(p):
    o = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", p], capture_output=True, text=True).stdout.strip()
    return float(o)


def speed_factor(duration, target):
    """Preserve short films and cap acceleration on long ones."""
    if not 0 < target < float("inf"):
        raise ValueError("Target duration must be finite and positive")
    return max(1.0, min(18.0, duration / target))


def bake(side, src, target=8.0):
    dst = src.with_suffix(".f18.mp4")
    dur = _dur(src)
    factor = speed_factor(dur, target)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", src,
           "-filter:v", f"setpts=PTS/{factor:.4f}", "-r", str(FR), "-c:v", "libx264",
           "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-an", dst]
    _run(cmd, f"{side}.bake")
    print(f"  {side}.baked {dur:.1f}s -> {dur / factor:.1f}s (x{factor:.2f}) target {target}s", flush=True)
    return dst


def main():
    count = int(os.environ.get("R2H_GROUPS", "25"))
    target = float(os.environ.get("R2H_TARGET", "8"))
    if count < 2 or CHUNK < 2:
        raise SystemExit("Group and chunk counts must be at least two")
    speed_factor(1, target)
    window = {25: "2h", 288: "24h"}.get(count, f"{count}g")
    OUT.mkdir(parents=True, exist_ok=True)
    inputs = {side: picks_for(side, count) for side in ("wide", "zoom")}
    if any(len(frames) < 2 for frames in inputs.values()):
        raise SystemExit("Need two or more archive captures for each view")
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        outputs = {}
        for side, frames in inputs.items():
            print(f"{side}: using {len(frames)} of {count} requested groups")
            film = render(side, frames, Path(tmp))
            video = bake(side, film, target)
            if _dur(video) <= 0:
                raise SystemExit(f"Empty output for {side}")
            outputs[video] = OUT / f"{side}.{window}.dissolve.f18.mp4"
        for video, destination in outputs.items():
            video.replace(destination)
            print(destination)


if __name__ == "__main__":
    main()
