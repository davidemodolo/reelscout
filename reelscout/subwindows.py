import numpy as np

BEST_SECONDS = 12
SHORT_SECONDS = 10
WIDE_SECONDS = 15
ALT_SECONDS = 12
MIN_SECONDS = 8
MIN_VALID = 0.55


def _robust_z(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.float64)
    if len(values) == 0:
        return np.zeros(0, dtype=np.float32)
    median = float(np.median(values))
    mad = float(np.median(np.abs(values - median)))
    scale = 1.4826 * mad
    if scale < 1e-6:
        scale = float(values.std())
    if scale < 1e-6:
        return np.zeros_like(values, dtype=np.float32)
    return ((values - median) / scale).astype(np.float32)


def _rolling_mean(values: np.ndarray, window: int) -> np.ndarray:
    window = max(1, int(window))
    kernel = np.ones(window, dtype=np.float64) / window
    return np.convolve(values, kernel, mode="same")


def _percentile_rank(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.float64)
    if len(values) == 0:
        return np.zeros(0, dtype=np.float32)
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values), dtype=np.float64)
    ranks[order] = np.arange(len(values), dtype=np.float64)
    return ((ranks + 0.5) / len(values)).astype(np.float32)


def _percentile_of(values: np.ndarray, value: float) -> float:
    if len(values) == 0:
        return 0.0
    return float(np.mean(values <= value))


def _peaks(values: np.ndarray, threshold: float, gap: int) -> list[int]:
    candidates: list[int] = []
    for index in range(1, len(values) - 1):
        if values[index] < threshold:
            continue
        if values[index] >= values[index - 1] and values[index] > values[index + 1]:
            candidates.append(index)
    if not candidates and len(values):
        candidates = [int(np.argmax(values))]
    kept: list[int] = []
    for index in sorted(candidates, key=lambda item: -values[item]):
        if all(abs(index - other) >= gap for other in kept):
            kept.append(index)
    return kept


def _kind(novelty: float, audio: float, speech: float, scenery: float) -> str:
    parts = {
        "visual": novelty,
        "audio": audio,
        "speech": speech,
        "scenery": scenery,
    }
    top = sorted(parts.items(), key=lambda item: -item[1])[:2]
    return "+".join(name for name, value in top if value > 0.15) or "highlight"


def _window_arrays(table, window, embeddings: np.ndarray):
    t = table.column("t").to_numpy()
    start = float(window["start_s"])
    end = float(window["end_s"])
    i0 = max(0, int(np.searchsorted(t, start - 1e-6, side="left")))
    i1 = min(len(t), int(np.searchsorted(t, end - 1e-6, side="right")))
    if i1 - i0 < MIN_SECONDS:
        return None
    n = i1 - i0
    arrays = {
        name: table.column(name).to_numpy()[i0:i1].astype(np.float32)
        for name in ("motion", "blur", "luma", "flux", "speech", "novelty")
    }
    times = t[i0:i1].astype(np.float32)

    blur_med = float(np.median(arrays["blur"])) if n else 0.0
    valid = (arrays["luma"] > 0.03) & (
        arrays["blur"] >= max(0.15 * blur_med, 0.0005)
    )
    if valid.mean() < 0.5:
        valid = np.ones(n, dtype=bool)
    if not valid.any():
        return None

    novelty = np.maximum(_robust_z(arrays["novelty"]), 0.0)
    audio = np.maximum(_robust_z(arrays["flux"]), 0.0)
    sharpness = np.maximum(_robust_z(arrays["blur"]), 0.0)
    speech = _rolling_mean(arrays["speech"], 3)

    e0 = max(0, min(i0, len(embeddings)))
    e1 = max(e0, min(i1, len(embeddings)))
    cohesion = np.zeros(n, dtype=np.float32)
    if e1 - e0 == n and n:
        parent = window["embedding"]
        if parent:
            parent = np.frombuffer(parent, dtype=np.float16).astype(np.float32)
            if parent.size == embeddings.shape[1]:
                sim = embeddings[e0:e1] @ parent
                cohesion = np.maximum(_robust_z(sim), 0.0)

    interest = (
        0.40 * novelty
        + 0.25 * audio
        + 0.20 * speech
        + 0.10 * sharpness
        + 0.05 * cohesion
    )
    interest = _rolling_mean(interest, 3)
    interest[~valid] = 0.0
    interest_pct = _percentile_rank(interest)
    interest_pct[~valid] = 0.0

    return {
        "t": times,
        "n": n,
        "valid": valid,
        "novelty": novelty,
        "audio": audio,
        "speech": speech,
        "sharpness": sharpness,
        "cohesion": cohesion,
        "interest_pct": interest_pct,
    }


def _candidate(data, peak: int, length: int):
    n = data["n"]
    length = max(MIN_SECONDS, min(int(length), n))
    lead = int(round(length * 0.35))
    lo = max(0, peak - lead)
    hi = min(n, lo + length)
    lo = max(0, hi - length)
    if hi - lo < MIN_SECONDS:
        return None
    segment = slice(lo, hi)
    if float(data["valid"][segment].mean()) < MIN_VALID:
        return None

    novelty = _percentile_of(data["novelty"][segment], float(data["novelty"][segment].mean()))
    audio = _percentile_of(data["audio"][segment], float(data["audio"][segment].mean()))
    sharpness = _percentile_of(
        data["sharpness"][segment], float(data["sharpness"][segment].mean())
    )
    cohesion = _percentile_of(
        data["cohesion"][segment], float(data["cohesion"][segment].mean())
    )
    speech = float(np.clip(data["speech"][segment].mean(), 0.0, 1.0))
    mean_interest = float(data["interest_pct"][segment].mean())
    score = float(
        0.60 * mean_interest
        + 0.40
        * (
            0.40 * novelty
            + 0.25 * audio
            + 0.20 * speech
            + 0.10 * sharpness
            + 0.05 * cohesion
        )
    )
    kind = _kind(novelty, audio, speech, (sharpness + cohesion) / 2.0)
    return {
        "lo": lo,
        "hi": hi,
        "peak": int(peak),
        "score": round(score, 4),
        "kind": kind,
        "t": data["t"],
        "start_s": float(data["t"][lo]),
        "end_s": float(data["t"][hi - 1]) + 1.0,
        "peak_s": float(data["t"][peak]),
    }


def _overlaps(first: dict, second: dict) -> float:
    overlap = min(first["end_s"], second["end_s"]) - max(first["start_s"], second["start_s"])
    if overlap <= 0:
        return 0.0
    shortest = min(
        first["end_s"] - first["start_s"], second["end_s"] - second["start_s"]
    )
    return overlap / max(shortest, 1e-6)


def build_subwindows(window, table, embeddings: np.ndarray) -> list[dict]:
    data = _window_arrays(table, window, embeddings)
    if data is None:
        return []
    parent_start = float(window["start_s"])
    parent_end = float(window["end_s"])
    parent_length = parent_end - parent_start
    if parent_length < MIN_SECONDS:
        return []

    peaks = _peaks(data["interest_pct"], 0.60, 5)
    if not peaks:
        return []
    peaks = sorted(peaks, key=lambda index: -data["interest_pct"][index])

    best = None
    for peak in peaks:
        best = _candidate(data, peak, min(BEST_SECONDS, int(parent_length)))
        if best is not None:
            break
    if best is None:
        return []
    best["start_s"] = max(parent_start, best["start_s"])
    best["end_s"] = min(parent_end, best["end_s"])
    if best["end_s"] - best["start_s"] < MIN_SECONDS:
        return []

    rows = [
        {
            "start_s": round(best["start_s"], 3),
            "end_s": round(best["end_s"], 3),
            "peak_s": round(float(np.clip(best["peak_s"], parent_start, parent_end)), 3),
            "score": best["score"],
            "kind": best["kind"],
            "variant": "best",
            "rank": 0,
        }
    ]

    for variant, length, rank in (
        ("short", SHORT_SECONDS, 1),
        ("wide", WIDE_SECONDS, 2),
    ):
        candidate = _candidate(data, best["peak"], min(length, int(parent_length)))
        if candidate is None:
            continue
        candidate["start_s"] = max(parent_start, candidate["start_s"])
        candidate["end_s"] = min(parent_end, candidate["end_s"])
        if candidate["end_s"] - candidate["start_s"] < MIN_SECONDS:
            continue
        if abs(candidate["start_s"] - rows[0]["start_s"]) < 0.75 and abs(
            candidate["end_s"] - rows[0]["end_s"]
        ) < 0.75:
            continue
        rows.append(
            {
                "start_s": round(candidate["start_s"], 3),
                "end_s": round(candidate["end_s"], 3),
                "peak_s": round(
                    float(np.clip(candidate["peak_s"], parent_start, parent_end)), 3
                ),
                "score": best["score"],
                "kind": best["kind"],
                "variant": variant,
                "rank": rank,
            }
        )

    primary_peak = best["peak"]
    for peak in peaks[1:]:
        if abs(int(peak) - int(primary_peak)) < 7:
            continue
        candidate = _candidate(data, peak, min(ALT_SECONDS, int(parent_length)))
        if candidate is None:
            continue
        candidate["start_s"] = max(parent_start, candidate["start_s"])
        candidate["end_s"] = min(parent_end, candidate["end_s"])
        if candidate["end_s"] - candidate["start_s"] < MIN_SECONDS:
            continue
        if candidate["score"] < max(0.35, best["score"] * 0.75):
            continue
        if _overlaps(candidate, best) > 0.55:
            continue
        rows.append(
            {
                "start_s": round(candidate["start_s"], 3),
                "end_s": round(candidate["end_s"], 3),
                "peak_s": round(
                    float(np.clip(candidate["peak_s"], parent_start, parent_end)), 3
                ),
                "score": candidate["score"],
                "kind": candidate["kind"],
                "variant": "alt",
                "rank": 3,
            }
        )
        break

    return rows
