# Jersey Met Radar and Satellite Animator

Watch rain move across the Channel Islands and cloud systems develop over the Atlantic. Collect wide and zoomed Jersey Met images, then choose between the original FFmpeg loops and a 48 fps dissolve renderer with a configurable playback duration.

[Wide archive sample](https://github.com/Yamlulz/jersey-met-radar/blob/main/media/radar_24h_wide.mp4) · [Zoom archive sample](https://github.com/Yamlulz/jersey-met-radar/blob/main/media/radar_24h_zoom.mp4) · [Jersey Met radar](https://www.gov.je/weather/radar/)

The linked samples show the original January renderer. This independent visualisation uses interpolated pictures between observations. It cannot establish what happened between scans. Use Jersey Met for official weather information.

## Try it locally

Use Linux or WSL, Python 3.10+, Bash and FFmpeg with ffprobe, libx264 and minterpolate. Run these commands from the project root in a fresh checkout.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
cp -n config.example.yaml config.yaml
mkdir -p logs
bash bin/run.sh radar-live
bash bin/run.sh radar-archive-24h
```

Tests use synthetic JPEGs and local encoders. The last two commands contact Jersey Met. The example configuration keeps publishing off. Resolve all relative output paths from the directory containing the YAML file.

| Job | Default schedule | What to look for |
| --- | --- | --- |
| radar-live | Every two minutes | radar_wide.mp4 and radar_zoom.mp4 under work/radar_live |
| radar-archive-24h | Capture every five minutes, render at most once per hour after a successful pair | radar_24h_wide.mp4 and radar_24h_zoom.mp4 under work/radar_archive_24h |

The archive needs at least four captures before its first render. It grows towards 24 hours as the job runs. A manual rebuild with `bash bin/run.sh radar-archive-24h --force` bypasses the hourly gate but still needs enough frames.

## Watch the clouds

[Jersey Met satellite pictures](https://www.gov.je/weather/satellite/) cover a much wider area than the rain radar. The two maps have different scales and update schedules. Keeping separate views preserves the original geography, clock and image credits. A cloud over Jersey need not produce rain.

```bash
bash bin/run.sh clouds
.venv/bin/python -m scripts.events
```

For an existing checkout, install the updated requirements and copy the clouds block from config.example.yaml into pipelines in your local configuration. The jobs are opt-in. See the commented entries in system/cron.example.

The cloud job fetches Satellite01.JPG through Satellite10.JPG in order. It checks JPEG markers and decodes the complete set before archiving the latest slot. Change newest_first only for a feed that runs backwards. Under work/clouds you get two independent 48 fps dissolves.

- **cloud_live.mp4** shows the numbered sequence. Identical inputs skip the encode.
- **cloud_24h.mp4** uses distinct successive captures retained over the last day. It needs two captures and may cover less than a day. Each input gets the same playback time even across a gap.

The JSON files list inputs and render times. Archive names are UTC receipt times. Read the clock on the image for the observation time. If a feed fails, an older movie may remain on disk. Check its age before showing it. These jobs only write locally.

## Save a moving rain band

Run the event selector every 15 minutes alongside the default radar archive. It checks up to 25 wide captures from the last two hours. At least four are needed. It measures how many pixels change between successive rain masks on a reduced map, weighting the islands four times as heavily. An average of 100 weighted pixels triggers a save. This is a visual heuristic. It can miss stationary rain or react to a map redesign.

Each selected event under work/events includes original wide JPEGs, any satellite snapshots received during that period, a three-frame preview and a JSON manifest. The selector uses the same local timezone as the radar capture job. Use UTC for both to avoid daylight saving ambiguity. A two-hour cooldown limits repeats. By default it rotates the oldest saved event directories after 30 events. Move favourites elsewhere before rotation. Use --limit and --threshold to tune the defaults.

## Render the dissolve version

Run the archive job at least twice in separate seconds with the default directory layout. Each run contributes one timestamped group per view. Run the following from the repository root with FFmpeg and ffprobe on PATH.

```bash
R2H_GROUPS=25 python3 scripts/r2h_render_chunked.py
R2H_GROUPS=288 python3 scripts/r2h_render_chunked.py
```

The first command produces wide.2h.dissolve.f18.mp4 and zoom.2h.dissolve.f18.mp4 under uat/. The second uses 24h in place of 2h. These names describe intended windows at five-minute intervals. The renderer uses up to the requested count, so check the printed number of groups for gaps or short archives.

| Setting | Default | Purpose |
| --- | --- | --- |
| R2H_ROOT | Checkout root | Parent of work/radar_archive_24h |
| R2H_OUT | uat under that root | Local movies only |
| R2H_GROUPS | 25 | Maximum snapshots per view |
| R2H_CHUNK | 32 | Maximum inputs per first-pass encode |
| R2H_TARGET | 8 | Desired movie length in seconds |

### Why target duration matters

A fixed 18× speed produces an uncomfortably short loop from two hours of observations. The renderer takes the highest numbered image in each capture group and sorts the groups by time. Each still lasts three seconds, overlapping the next by 2.5 seconds. With 25 groups that makes 15 seconds before retiming. An 18× speed would reduce this to about 0.83 seconds. Choosing 1.875× gives eight seconds.

The speed factor stays between 1× and 18×. With 288 groups the uncompressed timeline lasts 146.5 seconds and the cap yields approximately 8.14 seconds. A viewer at 0.75× then takes about 10.85 seconds to play it. Viewer speed is independent of the encoded frame rate.

Frames are scaled to 1280 pixels wide with Lanczos filtering. FFmpeg crossfades at 24 fps and encodes H.264 at 48 fps with CRF 18 and faststart. Extra frames smooth the transition without adding observations. Crossfades may briefly show both positions of a moving rain band.

### Scope of the portable version

This adapts the Tchian renderer for local use. It separates output names by window, isolates temporary files per run and handles a single image in the final batch. The original host deployment scripts and dashboard are excluded. The SCP settings below only apply to the original jobs. Do not replace an existing scheduled deployment without updating its file mappings.

## How the original pipeline works

1. Fetch ten numbered JPEGs for each view. Check HTTP status and JPEG boundary markers before writing each frame. These checks catch common error pages and truncated responses, but cannot detect every malformed picture.
2. For live playback, compare the ordered frame hashes against the last successful run. For historical playback, store snapshots and select the latest slot in each set by capture time.
3. Interpolate live wide frames using motion compensation at 6 fps and zoom frames using blending at 8 fps. The archive blends both views at 10 fps.
4. Encode each movie in a temporary directory beside its destination. Verify a nonempty video stream with ffprobe before replacing the previous local file.
5. If configured, transfer the outputs by SCP. Record completion after both views and their configured transfers succeed. A failure returns a nonzero status so a later scheduled run can retry.

## Operations and limits

Edit the checkout path in [the cron example](system/cron.example) and use one scheduler per output destination. The example uses flock to prevent overlapping runs of each job. Check logs/ for failures. Use --force after changing encoder settings because the live digest covers the input frames only.

For optional publishing, configure the SSH identity and known hosts locally, set a remote target on each desired view and explicitly enable publishing. Confirm the destination host key first. Keep config.yaml and credentials outside Git. Each local replacement is atomic per file. SCP transfers and the four outputs do not form a single transaction.

Capture times come from the host clock. A missed capture shortens playback and repeated observations can appear more than once. Motion estimation may distort labels or boundaries. Review original observations before interpreting movement.

## Development

The CLI and jobs live in [scripts/met_animator.py](scripts/met_animator.py). [Tests](tests/test_pipeline.py) cover encoder and transfer failures, recovery, archive selection, warm-up, hourly gating and unchanged inputs. GitHub Actions runs the suite with Python 3.10 and 3.13. Use [the example configuration](config.example.yaml) for reproducible defaults.

## Licence

MIT for the project code. Radar and satellite imagery comes from Jersey Met and is separate from the software licence.
