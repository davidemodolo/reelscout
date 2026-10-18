import json
import re
import subprocess
from datetime import datetime
from fractions import Fraction
from pathlib import Path

from reelscout import config

DJI_TIME_RE = re.compile(r"DJI_(\d{14})")
PXL_DATE_RE = re.compile(r"PXL_(\d{8})")


def ffprobe_json(path: Path) -> dict:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def parse_fps(rate: str) -> float:
    if not rate or rate == "0/0":
        return 0.0
    return float(Fraction(rate))


def recorded_at(path: Path) -> str | None:
    match = DJI_TIME_RE.search(path.name)
    if match:
        return datetime.strptime(match.group(1), "%Y%m%d%H%M%S").isoformat(sep=" ")
    match = PXL_DATE_RE.search(path.name)
    if match:
        return datetime.strptime(match.group(1), "%Y%m%d").isoformat(sep=" ")
    return None


def stream_rotation(video: dict) -> float:
    for side in video.get("side_data_list") or []:
        if "rotation" in side:
            try:
                return float(side["rotation"])
            except (TypeError, ValueError):
                pass
    tags = video.get("tags") or {}
    if "rotate" in tags:
        try:
            return float(tags["rotate"])
        except (TypeError, ValueError):
            pass
    return 0.0


def probe(path: Path, root: Path) -> dict:
    info = ffprobe_json(path)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    audio = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    fmt = info["format"]
    duration = float(fmt.get("duration") or 0.0)
    if duration <= 0:
        duration = float(video.get("duration") or 0.0)
    if duration <= 0:
        raise ValueError(f"ffprobe reported no duration for {path}")
    return {
        "path": str(path),
        "relpath": str(path.relative_to(root)),
        "size_bytes": int(fmt.get("size", 0)),
        "duration_s": duration,
        "width": int(video["width"]),
        "height": int(video["height"]),
        "fps": parse_fps(video.get("avg_frame_rate") or video.get("r_frame_rate", "")),
        "vcodec": video["codec_name"],
        "acodec": audio["codec_name"] if audio else None,
        "rotation": stream_rotation(video),
        "recorded_at": recorded_at(path),
    }


def iter_videos(root: Path):
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix.lower() in config.VIDEO_EXTENSIONS:
            yield path
