# ReelScout

**Find the moments worth keeping.**

ReelScout is a local-first review tool for long travel/chest-cam footage. It finds candidate moments, ranks and categorizes them, flags NSFW content, and serves a browser UI for reviewing clips.

## Pieces

- `index` / `probe.py` — ffprobe metadata, rotation, dates from DJI/PXL filenames.
- `process` / `extract.py`, `signals.py`, `novelty.py` — motion, audio, speech, and SigLIP2 frame embeddings.
- `windows` / `windows.py` — candidate windows, category head, global NMS.
- `subwindows` / `subwindows.py` — 10–15s cuts inside each 30s window, from the existing signals/embeddings.
- `ranking.py` — logistic ranker trained from UI feedback.
- `nsfw.py` — Qwen2.5-VL-3B multi-frame reviewer; flags adult shops/magazines/videos/toys and stores the evidence.
- `web/` — FastAPI + vanilla JS UI.
- `kdenlive.py` builds a Kdenlive project from a rough cut.
- `db.py` — SQLite metadata (`index.db`).
- `cli.py` — command entry point.

Data flow: `index` → `process` → `windows` → `subwindows` → `thumbs` / `nsfw` → `serve`.

## Install

Requirements: Linux, ffmpeg/ffprobe, Python 3.14.7, and an NVIDIA GPU with CUDA for the NSFW reviewer.

```bash
uv venv
uv pip install --python .venv/bin/python -r requirements.txt
cp .env.example .env
```

Models download automatically on first use:

- `google/siglip2-base-patch16-224` (~1.5 GB)
- `Qwen/Qwen2.5-VL-3B-Instruct` (~7 GB)

## Run

```bash
python -m reelscout.cli index
python -m reelscout.cli process --novelty --workers 4
python -m reelscout.cli windows
python -m reelscout.cli subwindows
python -m reelscout.cli thumbs
python -m reelscout.cli nsfw
python -m reelscout.cli serve
```

Open http://127.0.0.1:8000.

After a `windows` rebuild, rerun `subwindows`, `thumbs`, and `nsfw` (window IDs change; media is content-keyed, NSFW scores are per window). Subclip boundaries are precomputed; subclip proxies/thumbnails are encoded on demand.

## Tests

The CI suite uses a temporary SQLite database and does not need footage, ffmpeg, a GPU, or downloaded models.

```bash
uv pip install --python .venv/bin/python -r requirements-test.txt
.venv/bin/python -m pytest -q
```

## UI

- Sidebar: library stats, sections (Library, Highlights, Rough cuts, Exports), retrain and CSV export actions.
- Main list: searchable shortlist with review tabs; each row shows the frame, moment, clock, category and score. Reviewing a clip updates the list in place and moves to the next row.
- Filters, review tab, search and the selected clip are kept in the URL, so a refresh or a bookmark restores the view.
- Inspector: video preview, score/signal breakdown, approve/reject/clear, and NSFW evidence plus **NSFW**, **Safe**, **Clear NSFW** controls.
- **Highlights** opens a modal with a 30s timeline and 10s/12s/15s cuts of the strongest moments, plus the full window. Each cut shows its absolute times and signal type; proxies are generated lazily. The modal has approve/reject/clear and previous/next window controls.
- **Rough cuts**: turn the shortlist into a first cut. Candidates come from the library filters (approved clips only by default). For each clip you discard it, keep the full window, or keep one or more algorithm cuts; kept pieces can be rotated, zoomed and cropped. Keeping a clip also approves it in the library if it had no review. Projects can be reopened, renamed and deleted, and export to a `.kdenlive` project that points at the original media.
- **Exports**: approved clips as CSV and every rough cut as `.kdenlive`.
- Bottom dock: quick category filters, active filter count, and Open highlights.
- Filters drawer: sort, category, review state, NSFW (hide / show / only NSFW), date range, group by file, minimum score, retrain, export. Retraining offers to switch to the learned rank sort instead of switching on its own.
- Keys (press `?` for the full list):
  - Library: `j`/`k` move, `a` approve, `r` reject, `c` clear, `space` play/pause, `h` highlights, `f` filters.
  - Highlights: `j`/`k` next/previous window, `a`/`r`/`c` review, `space` play/pause.
  - Rough cut: `d` or `←` discard, `f` or `→` keep complete, `s` keep selected cuts, `j`/`k` or `↓`/`↑` move, `space` play/pause.

## Minimum hardware

- GPU: NVIDIA with 12 GB VRAM minimum for the NSFW reviewer; 16–24 GB recommended. On 12 GB use `REELSCOUT_NSFW_VLM_BATCH=4` and `nsfw --batch-windows 2`. Batches are split automatically on CUDA OOM. The reviewer requires CUDA; the rest can run on CPU (slow).
- CPU: 8 cores minimum, 16 recommended.
- RAM: 16 GB minimum, 32 recommended.
- Disk: ~10 GB for models, ~5 GB of cache per 40 h of footage (audio dominates), plus the footage itself. Allow ~25 GB free for a 40 h library.
- Tested on: RTX 3090 24 GB, 16 cores, 30 GB RAM, Python 3.14.7, torch 2.14.0+cu130, ffmpeg 8.

The NSFW scan takes roughly 20–30 minutes for ~800 windows on an RTX 3090 with the default 12-window / 24-image batches; the first run also downloads the model.

## Configuration

Copy `.env.example` to `.env` and set at least the footage root. `.env` is ignored by git; real environment variables take precedence over it.

- `REELSCOUT_FOOTAGE_DIR` — footage root (default `~/footage`)
- `REELSCOUT_CACHE_DIR` — cache/database root (default `~/.cache/reelscout`, or `$XDG_CACHE_HOME/reelscout`)
- `REELSCOUT_CLIP_MODEL` — SigLIP2 model
- `REELSCOUT_NSFW_VLM` — NSFW reviewer model
- `REELSCOUT_NSFW_THRESHOLD` — flag threshold (default `0.5`; scores are binary)
- `REELSCOUT_NSFW_VLM_BATCH` — images per VLM call (default `24`; use `4` on 12 GB GPUs)
- `REELSCOUT_ENV_FILE` — alternate env file path (default: `<repo>/.env`)

Cache layout: `index.db`, `parquet/`, `embeddings/`, `audio/`, `thumbs/`, `proxies/`, `category_head.npz`.

## Notes

- Subclips are review aids inside the 30s detection unit: parent feedback and NSFW decisions still apply to the whole window. A shorter cut is never used for ranking or NSFW scoring.
- NSFW decisions are suggestions: the evidence is shown on each card, and manual overrides persist.
- The category head (`category_head.npz`) is optional; without it, category labels fall back to prompt scoring.
- Clips are encoded as 8-bit H.264 (`yuv420p`) for browser compatibility and generated on demand.
