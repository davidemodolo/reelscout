import numpy as np
import torch
import torch.nn.functional as F

from reelscout import config, novelty

CACHE_VERSION = "softmax_logits_v2"

CATEGORIES: dict[str, list[str]] = {
    "landmark": [
        "a famous landmark",
        "a temple or shrine",
        "a castle or historic building",
        "interesting architecture",
        "a scenic view",
        "a garden or park",
        "a beautiful street scene",
    ],
    "interaction": [
        "a person talking to the camera",
        "a person looking at the camera",
        "people interacting",
        "a crowd of people",
        "someone serving food",
    ],
    "food_shop": [
        "food",
        "a restaurant or cafe",
        "a food stall or market",
        "a shop or store",
        "souvenirs",
        "a vending machine",
    ],
}


def _prompt_rows() -> list[tuple[str, str]]:
    return [(category, prompt) for category, prompts in CATEGORIES.items() for prompt in prompts]


def _extract(model, processor) -> tuple[list[tuple[str, str]], np.ndarray, float, float]:
    model_device = novelty.device()
    inputs = processor(text=[prompt for _, prompt in _prompt_rows()], padding="max_length", return_tensors="pt")
    inputs = {key: value.to(model_device) for key, value in inputs.items()}
    with torch.no_grad():
        output = model.get_text_features(**inputs).pooler_output
    embs = F.normalize(output.float(), dim=-1).cpu().numpy()
    scale = float(model.logit_scale.detach().exp().item())
    bias = float(model.logit_bias.detach().item())
    return embs, scale, bias


def text_embeddings() -> tuple[list[tuple[str, str]], np.ndarray, float, float]:
    cache_path = config.CACHE_DIR / "text_embeddings.npz"
    rows = _prompt_rows()
    if cache_path.exists():
        data = np.load(cache_path, allow_pickle=True)
        if (
            str(data["version"]) == CACHE_VERSION
            and str(data["model"]) == config.CLIP_MODEL
            and list(data["prompts"]) == [prompt for _, prompt in rows]
            and list(data["cats"]) == [category for category, _ in rows]
        ):
            return rows, data["embs"], float(data["scale"]), float(data["bias"])
    model, processor = novelty._load()
    embs, scale, bias = _extract(model, processor)
    config.ensure_dirs()
    np.savez(
        cache_path,
        version=np.array(CACHE_VERSION),
        model=np.array(config.CLIP_MODEL),
        prompts=np.array([prompt for _, prompt in rows]),
        cats=np.array([category for category, _ in rows]),
        embs=embs,
        scale=np.array(scale),
        bias=np.array(bias),
    )
    return rows, embs, scale, bias


def score_frames(
    image_embeddings: np.ndarray,
) -> tuple[dict[str, np.ndarray], np.ndarray, list[tuple[str, str]]]:
    rows, text_embs, scale, bias = text_embeddings()
    prompt_logits = (image_embeddings @ text_embs.T) * scale + bias
    group_logits = {}
    for category in CATEGORIES:
        index = [i for i, (cat, _) in enumerate(rows) if cat == category]
        mean = text_embs[index].mean(axis=0)
        mean = mean / max(np.linalg.norm(mean), 1e-6)
        group_logits[category] = (image_embeddings @ mean) * scale + bias
    return group_logits, prompt_logits, rows


NSFW_CACHE_VERSION = "nsfw_v1"
NSFW_PROMPTS = [
    "explicit sexual content",
    "pornography",
    "nudity",
    "an adult video store",
    "a sex shop with adult merchandise",
    "adult toys on display",
    "erotic magazines and DVDs",
]
NSFW_SAFE_PROMPTS = [
    "a family-friendly scene",
    "an ordinary street or shop",
    "a temple or tourist attraction",
    "food and drinks",
    "a normal shop interior",
]
_NSFW = "unset"


def _nsfw_data():
    global _NSFW
    if _NSFW != "unset":
        return _NSFW
    cache_path = config.CACHE_DIR / "nsfw_embeddings.npz"
    if cache_path.exists():
        data = np.load(cache_path, allow_pickle=True)
        if str(data["model"]) == config.CLIP_MODEL and str(data["version"]) == NSFW_CACHE_VERSION:
            _NSFW = (data["pos"], data["neg"], float(data["scale"]), float(data["bias"]))
            return _NSFW
    model, processor = novelty._load()
    inputs = processor(
        text=NSFW_PROMPTS + NSFW_SAFE_PROMPTS, padding="max_length", return_tensors="pt"
    )
    inputs = {key: value.to(novelty.device()) for key, value in inputs.items()}
    with torch.no_grad():
        output = model.get_text_features(**inputs).pooler_output
    embs = F.normalize(output.float(), dim=-1).cpu().numpy()
    count = len(NSFW_PROMPTS)
    pos = embs[:count].mean(axis=0)
    pos = pos / max(np.linalg.norm(pos), 1e-6)
    neg = embs[count:].mean(axis=0)
    neg = neg / max(np.linalg.norm(neg), 1e-6)
    scale = float(model.logit_scale.detach().exp().item())
    bias = float(model.logit_bias.detach().item())
    config.ensure_dirs()
    np.savez(
        cache_path,
        version=np.array(NSFW_CACHE_VERSION),
        model=np.array(config.CLIP_MODEL),
        pos=pos,
        neg=neg,
        scale=np.array(scale),
        bias=np.array(bias),
    )
    _NSFW = (pos, neg, scale, bias)
    return _NSFW


def nsfw_prob(embeddings: np.ndarray) -> np.ndarray:
    pos, neg, scale, bias = _nsfw_data()
    positive = (embeddings @ pos) * scale + bias
    negative = (embeddings @ neg) * scale + bias
    logits = np.stack([positive, negative], axis=1)
    logits = logits - logits.max(axis=1, keepdims=True)
    exp = np.exp(logits)
    return (exp / exp.sum(axis=1, keepdims=True))[:, 0]
