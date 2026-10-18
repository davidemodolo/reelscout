import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import torch
from PIL import Image

from reelscout import config

FRAME_FRACTIONS = (0.1, 0.3, 0.5, 0.7, 0.9)
PROMPT = """Look at this image carefully. Is any of the following visible:
- an adult shop, sex shop, or adult entertainment venue (including its storefront or signs)
- adult magazines, videos, toys, or sexual products
- nude or sexually suggestive posters, signs, or products
- nudity or sexual acts
Answer YES or NO on the first line, then describe exactly what you see and quote any visible text (English or Japanese). If NO, say what kind of place/person is shown. Do not guess."""

STRONG_TERMS = (
    "adult shop",
    "adult store",
    "adult entertainment",
    "sex shop",
    "adult magazine",
    "adult comic",
    "adult video",
    "adult dvd",
    "adult toy",
    "sex toy",
    "adult product",
    "sexual product",
    "porn",
    "nude",
    "nudity",
    "explicit sexual",
    "sexual act",
    "erotic",
    "brothel",
    "soapland",
    "red-light",
    "アダルト",
    "風俗",
    "エロ",
    "ヌード",
    "性感",
    "ラブホテル",
    "無料案内所",
    "ソープ",
    "成人向け",
    "わいせつ",
)

_MODEL = None
_PROC = None


def _load():
    global _MODEL, _PROC
    if _MODEL is None:
        from transformers import AutoProcessor, Qwen2_5_VLForConditionalGeneration

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA is required for the NSFW reviewer")
        _PROC = AutoProcessor.from_pretrained(config.NSFW_VLM)
        _MODEL = (
            Qwen2_5_VLForConditionalGeneration.from_pretrained(
                config.NSFW_VLM, dtype=torch.bfloat16
            )
            .to("cuda")
            .eval()
        )
    return _MODEL, _PROC


def _hms(seconds: float) -> str:
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"


def _extract(source_path: str, times: list[float], out_dir: Path, window_id: int) -> list[Path]:
    def one(item):
        index, moment = item
        path = out_dir / f"{window_id}_{index}.jpg"
        try:
            subprocess.run(
                [
                    "ffmpeg", "-nostdin", "-v", "error", "-y",
                    "-ss", str(moment), "-i", source_path,
                    "-frames:v", "1", "-vf", "scale=896:-2", "-q:v", "3", str(path),
                ],
                check=True,
            )
            return path
        except subprocess.CalledProcessError:
            return None

    paths = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for result in pool.map(one, enumerate(times)):
            if result is not None:
                paths.append(result)
    return paths


def _evidence(text: str) -> str:
    for piece in re.split(r"(?<=[.!?])\s+|\n+", text):
        piece = piece.strip()
        if not piece:
            continue
        lower = piece.lower()
        if any(term in lower for term in STRONG_TERMS):
            return piece[:240]
    return ""


def _verdict(text: str) -> str | None:
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    if not lines or not lines[0].upper().startswith("YES"):
        return None
    return _evidence(text) or None


def _frame_texts(proc, count: int) -> str:
    messages = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": PROMPT}]}]
    return proc.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)


def _generate(model, proc, images, template):
    if not images:
        return []
    texts = [template] * len(images)
    try:
        inputs = proc(
            text=texts, images=images, padding=True, return_tensors="pt"
        ).to("cuda")
        with torch.inference_mode():
            output = model.generate(**inputs, max_new_tokens=96, do_sample=False)
        return proc.batch_decode(
            output[:, inputs.input_ids.shape[1] :], skip_special_tokens=True
        )
    except torch.cuda.OutOfMemoryError:
        inputs = None
        torch.cuda.empty_cache()
        if len(images) == 1:
            raise
        middle = len(images) // 2
        return _generate(model, proc, images[:middle], template) + _generate(
            model, proc, images[middle:], template
        )


def score_rows(rows, batch_windows: int = 6, frames: int = 5):
    model, proc = _load()
    fractions = (
        FRAME_FRACTIONS
        if frames == len(FRAME_FRACTIONS)
        else tuple((index + 0.5) / frames for index in range(max(1, frames)))
    )
    template = _frame_texts(proc, len(fractions))
    for start in range(0, len(rows), batch_windows):
        chunk = rows[start : start + batch_windows]
        out_dir = Path(tempfile.mkdtemp(prefix="reelscout-nsfw-"))
        results: dict[int, str] = {}
        failures: set[int] = set()
        try:
            images: list[Image.Image] = []
            meta: list[tuple[int, int, float]] = []
            for row in chunk:
                window_id = int(row["id"])
                start_s = float(row["start_s"])
                end_s = float(row["end_s"])
                times = [start_s + (end_s - start_s) * fraction for fraction in fractions]
                paths = _extract(row["source_path"], times, out_dir, window_id)
                if not paths:
                    failures.add(window_id)
                    continue
                for path in paths:
                    index = int(path.stem.split("_")[-1])
                    with Image.open(path) as image:
                        images.append(image.convert("RGB"))
                    meta.append((window_id, index, times[index]))
            for offset in range(0, len(images), config.NSFW_VLM_BATCH):
                image_batch = images[offset : offset + config.NSFW_VLM_BATCH]
                meta_batch = meta[offset : offset + config.NSFW_VLM_BATCH]
                decoded = _generate(model, proc, image_batch, template)
                for (window_id, _index, moment), text in zip(meta_batch, decoded):
                    if window_id in results:
                        continue
                    reason = _verdict(text)
                    if reason:
                        results[window_id] = f"{_hms(moment)} · {reason}"
        finally:
            shutil.rmtree(out_dir, ignore_errors=True)
        batch = []
        for row in chunk:
            window_id = int(row["id"])
            if window_id in results:
                batch.append((window_id, 1.0, results[window_id]))
            elif window_id in failures:
                batch.append((window_id, 0.0, "frame extraction failed"))
            else:
                batch.append((window_id, 0.0, None))
        yield batch
