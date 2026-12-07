# ReelScout

**Find the moments worth keeping.**

ReelScout turns hours of travel or chest-cam footage into a short list of moments worth watching. It scores every file for motion, sound, speech and visual novelty, cuts 30 second candidate windows, sorts them into categories, flags NSFW scenes, and gives you a fast browser UI to approve or reject them. Approved clips become a rough cut you can open in [Kdenlive](https://kdenlive.org).

Everything runs on your machine: no uploads, no accounts, no cloud APIs.

![Library view](docs/screenshots/library.png)

<sub>Screenshots use the synthetic demo footage from `scripts/demo-footage.sh`.</sub>

## Features

- **Candidate moments**: motion, loudness, speech (Silero VAD) and SigLIP2 novelty find the peaks; overlapping windows are merged across the whole library.
- **Categories**: landmark, interaction, food and shop, from SigLIP2 prompts or an optional trained head.
- **Learns your taste**: approve and reject clips, then retrain a small ranker on your own feedback.
- **Highlights**: 10, 12 and 15 second cuts of the strongest part of each window, side by side.
- **NSFW review**: a local vision-language model (Qwen2.5-VL-3B) flags adult content and shows its evidence; your manual decision always wins.
- **Rough cuts**: keep, trim, rotate, zoom and crop clips, then export a `.kdenlive` project that points at your original files.
- **Keyboard first**: review a whole library with `j`/`k`/`a`/`r` and `space`.

| Highlights | Rough cut |
| --- | --- |
| ![Highlights](docs/screenshots/highlights.png) | ![Rough cut](docs/screenshots/rough-cut.png) |

## Quick start with Docker

You need Docker with Compose and the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html). Without an NVIDIA GPU, delete the `deploy` block in `compose.yaml`: everything except the NSFW step then runs on CPU, slowly.

1. Point ReelScout at your footage and pick a cache folder. Use absolute paths (Compose does not expand `~`):

   ```bash
   cat > .env <<EOF
   REELSCOUT_FOOTAGE_DIR=$HOME/footage
   REELSCOUT_CACHE_DIR=$HOME/.cache/reelscout
   EOF
   ```

   Create the folders before the first run, otherwise Docker creates them owned by root:

   ```bash
   mkdir -p ~/footage ~/.cache/reelscout ~/.cache/huggingface
   ```

   Both folders are mounted at the same paths inside the container, because the database stores absolute file paths and Kdenlive exports point at them. Footage is mounted read-only.

2. Build the image and run the pipeline:

   ```bash
   docker compose build
   docker compose run --rm reelscout index
   docker compose run --rm reelscout process --novelty --workers 4
   docker compose run --rm reelscout windows
   docker compose run --rm reelscout subwindows
   docker compose run --rm reelscout thumbs
   docker compose run --rm reelscout nsfw        # optional, needs a GPU
   ```

3. Start the UI and open http://127.0.0.1:8000:

   ```bash
   docker compose up -d
   ```

Models are downloaded on first use into `~/.cache/huggingface` on the host, so they survive rebuilds (set `HF_CACHE_DIR` to use another folder). Set `REELSCOUT_PORT` to serve on another port.

### No footage yet?

After `docker compose build`, generate a small synthetic library (6 clips, about 17 minutes of video; rendering takes around 10 minutes) in your footage folder and run the pipeline on it:

```bash
mkdir -p ~/footage
docker run --rm --user "$(id -u):$(id -g)" --entrypoint bash \
  -v "$PWD/scripts:/scripts:ro" -v ~/footage:/out \
  reelscout:local /scripts/demo-footage.sh /out
```

The demo clips are similar to each other, so the library-wide duplicate filter keeps only a couple of windows. Run `windows --nms-threshold 1.01` to keep them all.

Outside Docker, `scripts/demo-footage.sh ~/footage` needs only ffmpeg.

## Install without Docker

Requirements: Linux, ffmpeg and ffprobe, Python 3.14, [uv](https://docs.astral.sh/uv/), and an NVIDIA GPU with CUDA for the NSFW reviewer.

```bash
uv venv
uv pip install --python .venv/bin/python -r requirements.txt
cp .env.example .env        # then set REELSCOUT_FOOTAGE_DIR
```

Run the same pipeline with `python -m reelscout.cli`:

```bash
python -m reelscout.cli index
python -m reelscout.cli process --novelty --workers 4
python -m reelscout.cli windows
python -m reelscout.cli subwindows
python -m reelscout.cli thumbs
python -m reelscout.cli nsfw
python -m reelscout.cli serve
```

## How it works

| Step | What it does | Code |
| --- | --- | --- |
| `index` | Reads metadata with ffprobe, including rotation and the recording date from DJI and Pixel filenames. | `probe.py` |
| `process` | Extracts motion, audio loudness and flux, speech, and SigLIP2 frame embeddings (`--novelty`). | `extract.py`, `signals.py`, `novelty.py` |
| `windows` | Builds 30 second candidate windows from signal peaks, classifies them, and removes duplicates across the library. | `windows.py` |
| `subwindows` | Finds 10 to 15 second cuts inside each window from the stored signals. | `subwindows.py` |
| `thumbs` | Extracts one thumbnail per window. Video previews are encoded later, on demand. | `cli.py`, `media.py` |
| `nsfw` | Reviews several frames per window with Qwen2.5-VL-3B and stores the evidence. | `nsfw.py` |
| `serve` | FastAPI backend and vanilla JS UI. | `web/` |

Metadata lives in SQLite (`index.db`); feedback trains a logistic ranker (`ranking.py`); rough cuts export through `kdenlive.py`.

After rebuilding `windows`, rerun `subwindows`, `thumbs` and `nsfw`: window IDs change, while media files are keyed by content and NSFW scores are stored per window.

## Using the UI

- **Library**: searchable shortlist with review tabs. Each row shows the frame, moment, time, category and score. In the Unreviewed, Approved and Rejected tabs a reviewed clip leaves the list and the next one is selected; in All it stays selected. Filters, tab, search and selection live in the URL, so a refresh or a bookmark restores the view.
- **Inspector**: video preview, score and signal breakdown, review buttons, and NSFW evidence with **NSFW**, **Safe** and **Clear NSFW** overrides.
- **Highlights**: a 30 second timeline with the 10, 12 and 15 second cuts of the strongest moments, plus the full window.
- **Rough cuts**: candidates come from the current library filters (approved clips only by default). For each clip, discard it, keep the full window, or keep one or more cuts; kept pieces can be rotated, zoomed and cropped. Projects can be reopened, renamed, deleted, and exported to `.kdenlive`.
- **Exports**: approved clips as CSV and every rough cut as `.kdenlive`.
- **Filters**: sort, category, review state, NSFW (hide, show, only NSFW), date range, group by file, minimum score. Retraining the ranker offers to switch to the learned sort.

Keyboard shortcuts (press `?` in the app for the full list):

| Where | Keys |
| --- | --- |
| Library | `j`/`k` move, `a` approve, `r` reject, `c` clear, `space` play/pause, `h` highlights, `f` filters |
| Highlights | `j`/`k` next/previous window, `a`/`r`/`c` review, `space` play/pause |
| Rough cut | `d` or `←` discard, `f` or `→` keep complete, `s` keep selected cuts, `j`/`k` or `↓`/`↑` move, `space` play/pause |

## Configuration

Settings come from environment variables or a `.env` file in the repository root (real environment variables win). `.env` is ignored by git.

| Variable | Default | Meaning |
| --- | --- | --- |
| `REELSCOUT_FOOTAGE_DIR` | `~/footage` | Footage root, scanned recursively |
| `REELSCOUT_CACHE_DIR` | `~/.cache/reelscout` | Database, signals, thumbnails and previews |
| `REELSCOUT_CLIP_MODEL` | `google/siglip2-base-patch16-224` | Embedding model |
| `REELSCOUT_NSFW_VLM` | `Qwen/Qwen2.5-VL-3B-Instruct` | NSFW reviewer |
| `REELSCOUT_NSFW_THRESHOLD` | `0.5` | Flag threshold (scores are binary) |
| `REELSCOUT_NSFW_VLM_BATCH` | `24` | Images per reviewer call; use `4` on 12 GB GPUs |
| `REELSCOUT_ENV_FILE` | `<repo>/.env` | Alternative env file |

Docker only: `HF_CACHE_DIR` (model cache on the host, default `~/.cache/huggingface`) and `REELSCOUT_PORT` (default `8000`).

Cache layout: `index.db`, `parquet/`, `embeddings/`, `audio/`, `thumbs/`, `proxies/`, and the optional `category_head.npz`.

## Hardware

| | Minimum | Recommended |
| --- | --- | --- |
| GPU | NVIDIA, 12 GB VRAM (NSFW step only) | 16 to 24 GB |
| CPU | 8 cores | 16 cores |
| RAM | 16 GB | 32 GB |
| Disk | ~10 GB for models, ~5 GB of cache per 40 h of footage | ~25 GB free for a 40 h library |

Only the NSFW reviewer requires CUDA; everything else also runs on CPU, slowly. On 12 GB GPUs use `REELSCOUT_NSFW_VLM_BATCH=4` and `nsfw --batch-windows 2`; batches are split automatically on out-of-memory errors. On an RTX 3090 the NSFW scan takes 20 to 30 minutes for about 800 windows.

Tested on an RTX 3090 24 GB, 16 cores, 30 GB RAM, Python 3.14.7, torch 2.14.0+cu130, ffmpeg 8.

## Notes

- Highlights cuts are review aids: feedback and NSFW decisions always apply to the whole 30 second window, and ranking never uses the shorter cuts.
- NSFW decisions are suggestions. The evidence is shown on each clip, and manual overrides persist.
- Without `category_head.npz`, categories fall back to prompt scoring.
- Previews are 8-bit H.264 (`yuv420p`) for browser compatibility and are generated on demand.

## Development

The test suite uses a temporary SQLite database and needs no footage, ffmpeg, GPU or models.

```bash
uv pip install --python .venv/bin/python -r requirements-test.txt
.venv/bin/python -m pytest -q
```

## License

[MIT](LICENSE)
