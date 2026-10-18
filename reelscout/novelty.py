from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image

from reelscout import config, extract

_MODEL = None
_PROCESSOR = None


def device() -> str:
    return "cuda" if torch.cuda.is_available() else "cpu"


def _load():
    global _MODEL, _PROCESSOR
    if _MODEL is None:
        from transformers import AutoModel, AutoProcessor

        _PROCESSOR = AutoProcessor.from_pretrained(config.CLIP_MODEL)
        _MODEL = (
            AutoModel.from_pretrained(config.CLIP_MODEL, dtype=torch.float16)
            .to(device())
            .eval()
        )
    return _MODEL, _PROCESSOR


def embed_source(source) -> tuple[np.ndarray, np.ndarray]:
    model, processor = _load()
    embeddings: list[torch.Tensor] = []
    times: list[float] = []
    images: list[Image.Image] = []
    batch_times: list[float] = []

    def flush() -> None:
        nonlocal images, batch_times
        if not images:
            return
        inputs = processor(images=images, return_tensors="pt")
        pixel_values = inputs["pixel_values"].to(device(), dtype=torch.float16)
        with torch.no_grad():
            features = model.get_image_features(pixel_values=pixel_values).pooler_output
        embeddings.append(F.normalize(features.float(), dim=-1).cpu())
        times.extend(batch_times)
        images = []
        batch_times = []

    for index, frame in enumerate(
        extract.iter_frames(
            Path(source.path),
            source.width,
            source.height,
            config.EMBED_FPS,
            rotation=getattr(source, "rotation", 0) or 0,
            hwaccel=(device() == "cuda"),
        )
    ):
        images.append(Image.fromarray(frame))
        batch_times.append(index / config.EMBED_FPS)
        if len(images) >= 64:
            flush()
    flush()
    if not embeddings:
        return np.zeros((0, 768), dtype=np.float32), np.zeros(0, dtype=np.float32)
    return torch.cat(embeddings).numpy(), np.asarray(times, dtype=np.float32)


def rolling_novelty(embeddings: np.ndarray, times: np.ndarray, window_sec: float) -> np.ndarray:
    embs = torch.from_numpy(embeddings).to(device())
    step = float(times[1] - times[0]) if len(times) > 1 else 1.0
    half = max(1, int(round(window_sec / step / 2)))
    novelty = np.zeros(len(embs), dtype=np.float32)
    for i in range(len(embs)):
        low = max(0, i - half)
        high = min(len(embs), i + half + 1)
        median = embs[low:high].median(dim=0).values
        novelty[i] = 1.0 - float(F.cosine_similarity(embs[i], median, dim=0))
    return novelty
