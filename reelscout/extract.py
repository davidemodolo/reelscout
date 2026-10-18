import subprocess
from pathlib import Path

import numpy as np

from reelscout import config


def extract_audio(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-i",
            str(src),
            "-map",
            "0:a:0?",
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(config.AUDIO_SR),
            "-c:a",
            "pcm_s16le",
            str(dst),
        ],
        check=True,
    )


def _normalize_rotation(rotation: float) -> int:
    return int(round(rotation)) % 360


def target_size(width: int, height: int, rotation: float = 0) -> tuple[int, int]:
    if _normalize_rotation(rotation) in (90, 270):
        width, height = height, width
    out_width = config.FRAME_WIDTH
    out_height = max(2, int(round(height * out_width / width)))
    return out_width, out_height - (out_height % 2)


def _command(src: Path, out_width: int, out_height: int, fps: float, hwaccel: bool) -> list[str]:
    cmd = ["ffmpeg", "-nostdin", "-v", "error"]
    if hwaccel:
        cmd += ["-hwaccel", "cuda"]
    cmd += [
        "-i",
        str(src),
        "-map",
        "0:v:0",
        "-vf",
        f"fps={fps},scale={out_width}:{out_height}:flags=bilinear",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    return cmd


def _iter_once(src: Path, out_width: int, out_height: int, fps: float, hwaccel: bool):
    proc = subprocess.Popen(
        _command(src, out_width, out_height, fps, hwaccel),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    frame_bytes = out_width * out_height * 3
    try:
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            yield np.frombuffer(buf, dtype=np.uint8).reshape(out_height, out_width, 3)
    finally:
        proc.stdout.close()
        proc.terminate()
        stderr = proc.stderr.read()
        proc.wait()
        if proc.returncode not in (0, -15) and b"error" in stderr.lower():
            raise RuntimeError(stderr.decode(errors="replace")[:2000])


def iter_frames(
    src: Path,
    src_width: int,
    src_height: int,
    fps: float,
    rotation: float = 0,
    hwaccel: bool = True,
):
    out_width, out_height = target_size(src_width, src_height, rotation)
    if hwaccel:
        produced = 0
        try:
            for frame in _iter_once(src, out_width, out_height, fps, True):
                produced += 1
                yield frame
            return
        except RuntimeError:
            if produced:
                raise
    for frame in _iter_once(src, out_width, out_height, fps, False):
        yield frame


def video_frame_count(duration_s: float, fps: float) -> int:
    return int(round(duration_s * fps))
