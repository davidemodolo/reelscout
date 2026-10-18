import time

import numpy as np

from reelscout import config

_HEAD = "unset"


def _category_head():
    global _HEAD
    if _HEAD == "unset":
        path = config.CACHE_DIR / "category_head.npz"
        _HEAD = None
        if path.exists():
            valid = False
            try:
                data = np.load(path, allow_pickle=True)
                classes = [str(c) for c in data["classes"]]
                coef = data["coef"].astype(np.float64)
                intercept = data["intercept"].astype(np.float64)
                mean = data["mean"].astype(np.float64)
                std = data["std"].astype(np.float64)
                valid = (
                    "model" in data
                    and str(data["model"]) == config.CLIP_MODEL
                    and set(classes) == {"landmark", "interaction", "food_shop"}
                    and coef.ndim == 2
                    and coef.shape[0] == len(classes)
                    and intercept.shape == (len(classes),)
                    and mean.shape == (coef.shape[1],)
                    and std.shape == (coef.shape[1],)
                    and bool(np.isfinite(coef).all())
                    and bool(np.isfinite(intercept).all())
                    and bool(np.isfinite(mean).all())
                    and bool(np.isfinite(std).all())
                    and float(std.min()) >= 1e-6
                )
            except Exception:
                valid = False
            if valid:
                _HEAD = {
                    "coef": coef,
                    "intercept": intercept,
                    "mean": mean,
                    "std": std,
                    "classes": classes,
                }
    return _HEAD


def _classify(embeddings: np.ndarray, start: int, end: int):
    head = _category_head()
    if head is None:
        return None
    center = start + (end - start) // 2
    segment = embeddings[max(start, center - 2) : center + 3]
    if len(segment) == 0:
        segment = embeddings[start : end + 1]
    if len(segment) == 0:
        return None
    vector = segment.mean(axis=0)
    norm = float(np.linalg.norm(vector))
    if norm < 1e-6:
        return None
    vector = vector / norm
    if vector.shape != head["mean"].shape:
        return None
    standardized = (vector - head["mean"]) / np.maximum(head["std"], 1e-6)
    logits = standardized @ head["coef"].T + head["intercept"]
    if not np.isfinite(logits).all():
        return None
    logits = logits - logits.max()
    probs = np.exp(logits)
    probs = probs / probs.sum()
    if not np.isfinite(probs).all():
        return None
    return head["classes"], probs



def _robust_z(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.float64)
    median = np.median(values)
    mad = np.median(np.abs(values - median))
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


def _runs(mask: np.ndarray, min_len: int) -> list[tuple[int, int]]:
    runs = []
    start = None
    for i, flag in enumerate(mask):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            if i - start >= min_len:
                runs.append((start, i - 1))
            start = None
    if start is not None and len(mask) - start >= min_len:
        runs.append((start, len(mask) - 1))
    return runs


def _peaks(values: np.ndarray, threshold: float, gap: int) -> list[int]:
    n = len(values)
    candidates = []
    i = 0
    while i < n:
        if values[i] < threshold:
            i += 1
            continue
        j = i
        while j + 1 < n and values[j + 1] == values[i]:
            j += 1
        left = values[i - 1] if i > 0 else -np.inf
        right = values[j + 1] if j + 1 < n else -np.inf
        if values[i] >= left and values[i] > right:
            candidates.append((i + j) // 2)
        i = j + 1
    kept: list[int] = []
    for index in sorted(candidates, key=lambda k: -values[k]):
        if all(abs(index - other) > gap for other in kept):
            kept.append(index)
    return sorted(kept)


def _rank(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.float64)
    n = len(values)
    if n == 0:
        return np.zeros(0, dtype=np.float64)
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(n, dtype=np.float64)
    ranks[order] = np.arange(n, dtype=np.float64)
    return (ranks + 0.5) / n


def build_windows(source, table, embeddings: np.ndarray, cats: dict, probs: np.ndarray, rows) -> list[dict]:
    t = table.column("t").to_numpy()
    motion = table.column("motion").to_numpy()
    blur = table.column("blur").to_numpy()
    luma = table.column("luma").to_numpy()
    flux = table.column("flux").to_numpy()
    speech = table.column("speech").to_numpy()
    novelty_values = table.column("novelty").to_numpy()
    n = len(t)
    if n < 20 or len(embeddings) == 0:
        return []

    valid = np.ones(n, dtype=bool)
    margin = min(10, max(2, n // 20))
    valid[:margin] = False
    valid[-margin:] = False
    blur_med = float(np.median(blur[valid])) if valid.any() else 1.0
    valid &= blur >= max(0.15 * blur_med, 0.0005)
    valid &= luma > 0.03

    novelty_z = np.where(valid, _robust_z(novelty_values), 0.0)
    novelty_z = np.maximum(novelty_z, 0.0)
    group_names = list(cats)
    baseline = {}
    for name in group_names:
        values = cats[name]
        frame_count = min(n, len(values))
        frame_valid = valid[:frame_count]
        baseline[name] = float(np.median(values[:frame_count][frame_valid])) if frame_valid.any() else 0.0
    motion_smooth = _rolling_mean(motion, 5)
    motion_low = float(np.percentile(motion[valid], 15)) if valid.any() else 0.0
    stopped = (motion_smooth <= motion_low * 1.15) & valid

    seeds: list[tuple[int, str, float]] = []
    for i in _peaks(novelty_z, 3.0, 5):
        seeds.append((int(i), "novelty", float(novelty_z[i])))
    for start, end in _runs(stopped, 8):
        window = slice(start, end + 1)
        if valid[window].mean() > 0.8:
            seeds.append(((start + end) // 2, "dwell", (end - start) / 10.0))
    flux_z = _robust_z(flux)
    for i in _peaks(flux_z, 4.0, 4):
        if valid[i]:
            seeds.append((int(i), "audio", float(max(flux_z[i], 0.0))))
    speech_smooth = _rolling_mean(speech, 3)
    for start, end in _runs(speech_smooth > 0.5, 4):
        window = slice(start, end + 1)
        if valid[window].mean() > 0.6:
            seeds.append(((start + end) // 2, "speech", (end - start) / 8.0))
    if not seeds:
        return []

    low_motion = motion_smooth <= motion_low * 1.15
    window_len = 30
    lead = 10
    covered = np.zeros(n, dtype=bool)
    windows = []
    for center, _kind, _strength in sorted(seeds, key=lambda seed: -seed[2]):
        if covered[center]:
            continue
        start = max(margin, center - lead)
        end = min(n - 1, start + window_len)
        if end - start < 8:
            start = max(margin, end - 8)
        segment = slice(start, end + 1)
        if not valid[segment].any() or valid[segment].mean() < 0.6:
            continue
        covered[segment] = True
        low = min(len(embeddings) - 1, start)
        high = min(len(embeddings) - 1, end)
        if high < low:
            continue
        frame_embs = embeddings[low : high + 1]
        mean_emb = frame_embs.mean(axis=0)
        norm = float(np.linalg.norm(mean_emb))
        if norm < 1e-6:
            continue
        mean_emb = mean_emb / norm
        label_probs = probs[low : high + 1]
        head = _classify(embeddings, low, high)
        if head is not None:
            classes, class_probs = head
            prob_by_class = dict(zip(classes, class_probs.tolist()))
            top_category = classes[int(class_probs.argmax())]
            cat_landmark = float(prob_by_class.get("landmark", 0.0))
            cat_interaction = float(prob_by_class.get("interaction", 0.0))
            cat_food_shop = float(prob_by_class.get("food_shop", 0.0))
            category_raw = float(class_probs.max())
        else:
            relative = {
                name: float(cats[name][low : high + 1].max()) - baseline[name] for name in group_names
            }
            cat_landmark = relative["landmark"]
            cat_interaction = relative["interaction"]
            cat_food_shop = relative["food_shop"]
            top_category = max(relative, key=relative.get)
            category_raw = float(max(relative.values()))
        audio_raw = max(float(np.clip(flux_z[segment].max() / 6.0, 0.0, 1.0)), float(speech_smooth[segment].max()))
        group_rows = [i for i, (category, _) in enumerate(rows) if category == top_category]
        best_prompt = ""
        if group_rows:
            best_offset = int(cats[top_category][low : high + 1].argmax())
            prompt_scores = label_probs[best_offset][group_rows]
            best_prompt = rows[group_rows[int(prompt_scores.argmax())]][1]
        kinds = "+".join(sorted({kind for (seed_center, kind, _s) in seeds if start <= seed_center <= end}))
        end_s = min(float(source.duration_s), float(t[end]) + 1.0)
        windows.append(
            {
                "source_id": source.id,
                "start_s": float(t[start]),
                "end_s": end_s,
                "novelty_raw": float(novelty_z[segment].max()),
                "category_raw": category_raw,
                "cat_landmark": cat_landmark,
                "cat_interaction": cat_interaction,
                "cat_food_shop": cat_food_shop,
                "top_category": top_category,
                "best_prompt": best_prompt,
                "audio_raw": audio_raw,
                "dwell": float(low_motion[segment].mean()),
                "blur_ratio": float(np.mean(blur[segment]) / max(blur_med, 1e-6)),
                "kinds": kinds,
                "embedding": mean_emb.astype(np.float16).tobytes(),
            }
        )

    if windows:
        novelty_rank = _rank(np.array([w["novelty_raw"] for w in windows]))
        audio_rank = _rank(np.array([w["audio_raw"] for w in windows]))
        category_rank = _rank(np.array([w["category_raw"] for w in windows]))
        for i, window in enumerate(windows):
            window["novelty"] = float(novelty_rank[i])
            window["audio"] = float(audio_rank[i])
            window["category"] = float(category_rank[i])
            window["score"] = float(
                0.35 * novelty_rank[i]
                + 0.30 * category_rank[i]
                + 0.20 * audio_rank[i]
                + 0.15 * window["dwell"]
            )
    return windows


def _window_key(start_s, end_s) -> tuple[int, int]:
    return (int(round(float(start_s) * 1000)), int(round(float(end_s) * 1000)))


def replace_windows(conn, source_id: int, windows: list[dict]) -> None:
    old_rows = conn.execute(
        "SELECT id, start_s, end_s FROM windows WHERE source_id = ?", (source_id,)
    ).fetchall()
    previous: dict[tuple[int, int], tuple[int | None, int | None]] = {}
    if old_rows:
        ids = [int(row["id"]) for row in old_rows]
        placeholders = ", ".join("?" for _ in ids)
        feedback = {
            int(row["window_id"]): int(row["label"])
            for row in conn.execute(
                f"SELECT window_id, label FROM feedback WHERE window_id IN ({placeholders})", ids
            )
        }
        nsfw = {
            int(row["window_id"]): int(row["label"])
            for row in conn.execute(
                f"SELECT window_id, label FROM nsfw WHERE window_id IN ({placeholders})", ids
            )
        }
        for row in old_rows:
            previous[_window_key(row["start_s"], row["end_s"])] = (
                feedback.get(int(row["id"])),
                nsfw.get(int(row["id"])),
            )
        conn.execute(f"DELETE FROM feedback WHERE window_id IN ({placeholders})", ids)
        conn.execute(f"DELETE FROM nsfw WHERE window_id IN ({placeholders})", ids)
        conn.execute(f"DELETE FROM subwindows WHERE window_id IN ({placeholders})", ids)
    conn.execute("DELETE FROM windows WHERE source_id = ?", (source_id,))
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    for window in windows:
        columns = {**window, "suppressed": 0, "created_at": now}
        placeholders = ", ".join(f":{key}" for key in columns)
        columns_sql = ", ".join(columns)
        conn.execute(f"INSERT INTO windows ({columns_sql}) VALUES ({placeholders})", columns)
    if previous:
        new_rows = conn.execute(
            "SELECT id, start_s, end_s FROM windows WHERE source_id = ?", (source_id,)
        ).fetchall()
        for row in new_rows:
            saved = previous.pop(_window_key(row["start_s"], row["end_s"]), None)
            if saved is None:
                continue
            feedback_label, nsfw_label = saved
            if feedback_label is not None:
                conn.execute(
                    "INSERT INTO feedback (window_id, label, updated_at) VALUES (?, ?, ?)",
                    (int(row["id"]), feedback_label, now),
                )
            if nsfw_label is not None:
                conn.execute(
                    "INSERT INTO nsfw (window_id, label, updated_at) VALUES (?, ?, ?)",
                    (int(row["id"]), nsfw_label, now),
                )
    conn.commit()


def global_nms(
    conn, threshold: float = 0.95, max_per_source: int = 8
) -> tuple[int, int]:
    rows = conn.execute(
        "SELECT id, source_id, embedding FROM windows WHERE suppressed = 0 ORDER BY score DESC"
    ).fetchall()
    kept: list[np.ndarray] = []
    kept_per_source: dict[int, int] = {}
    suppressed_ids = []
    for row in rows:
        source_id = int(row["source_id"])
        if kept_per_source.get(source_id, 0) >= max_per_source:
            suppressed_ids.append(int(row["id"]))
            continue
        embedding = np.frombuffer(row["embedding"], dtype=np.float16).astype(np.float32)
        if any(float(embedding @ kept_embedding) > threshold for kept_embedding in kept):
            suppressed_ids.append(int(row["id"]))
        else:
            kept.append(embedding)
            kept_per_source[source_id] = kept_per_source.get(source_id, 0) + 1
    if suppressed_ids:
        conn.executemany(
            "UPDATE windows SET suppressed = 1 WHERE id = ?",
            [(window_id,) for window_id in suppressed_ids],
        )
        conn.commit()
    return len(kept), len(suppressed_ids)
