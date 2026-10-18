from pathlib import Path

from reelscout import config


def media_key(source_id: int, start_s: float, end_s: float) -> str:
    return f"{int(source_id)}-{int(round(float(start_s) * 1000))}-{int(round(float(end_s) * 1000))}"


def key_for_row(row) -> str:
    return media_key(row["source_id"], row["start_s"], row["end_s"])


def thumb_path(key: str) -> Path:
    return config.THUMB_DIR / f"{key}.jpg"


def clip_path(key: str) -> Path:
    return config.CLIP_DIR / f"{key}.mp4"
