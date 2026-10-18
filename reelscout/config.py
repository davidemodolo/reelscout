import os
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_ENV_FILE = Path(os.environ.get("REELSCOUT_ENV_FILE", _PROJECT_ROOT / ".env"))


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        key = key.strip()
        value = value.strip().strip("'\"")
        if key:
            os.environ.setdefault(key, value)


_load_env_file(_ENV_FILE)

_HOME = Path.home()
_CACHE_HOME = Path(os.environ.get("XDG_CACHE_HOME", str(_HOME / ".cache")))
FOOTAGE_DIR = Path(os.environ.get("REELSCOUT_FOOTAGE_DIR", str(_HOME / "footage"))).expanduser()
CACHE_DIR = Path(os.environ.get("REELSCOUT_CACHE_DIR", str(_CACHE_HOME / "reelscout"))).expanduser()
DB_PATH = CACHE_DIR / "index.db"
AUDIO_DIR = CACHE_DIR / "audio"
PARQUET_DIR = CACHE_DIR / "parquet"
EMBED_DIR = CACHE_DIR / "embeddings"
PLOTS_DIR = CACHE_DIR / "plots"
THUMB_DIR = CACHE_DIR / "thumbs"
CLIP_DIR = CACHE_DIR / "proxies"

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".mts", ".m2ts", ".3gp", ".webm"}

FRAME_FPS = 2.0
FRAME_WIDTH = 448
AUDIO_SR = 16000
HIGHPASS_HZ = 200.0

CLIP_MODEL = os.environ.get("REELSCOUT_CLIP_MODEL", "google/siglip2-base-patch16-224")
EMBED_FPS = 1.0
NOVELTY_WINDOW_SEC = 60.0
NSFW_THRESHOLD = float(os.environ.get("REELSCOUT_NSFW_THRESHOLD", "0.5"))
NSFW_VLM = os.environ.get("REELSCOUT_NSFW_VLM", "Qwen/Qwen2.5-VL-3B-Instruct")
NSFW_VLM_BATCH = int(os.environ.get("REELSCOUT_NSFW_VLM_BATCH", "24"))
PROXY_VERSION = "2"


def ensure_dirs() -> None:
    for path in (CACHE_DIR, AUDIO_DIR, PARQUET_DIR, EMBED_DIR, PLOTS_DIR, THUMB_DIR, CLIP_DIR):
        path.mkdir(parents=True, exist_ok=True)
