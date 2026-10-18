import numpy as np

FEATURES = ("novelty", "category", "audio", "dwell")


def train(rows, labels, epochs: int = 500, lr: float = 0.5, l2: float = 0.1) -> dict:
    x = np.array([[row[feature] for feature in FEATURES] for row in rows], dtype=np.float64)
    y = (np.asarray(labels, dtype=np.float64) > 0).astype(np.float64)
    mean = x.mean(axis=0)
    std = x.std(axis=0)
    std[std < 1e-6] = 1.0
    xs = (x - mean) / std
    coef = np.zeros(xs.shape[1])
    intercept = 0.0
    for _ in range(epochs):
        probs = 1.0 / (1.0 + np.exp(-(xs @ coef + intercept)))
        coef -= lr * (xs.T @ (probs - y) / len(y) + l2 * coef)
        intercept -= lr * float((probs - y).mean())
    probs = 1.0 / (1.0 + np.exp(-(xs @ coef + intercept)))
    accuracy = float(((probs >= 0.5).astype(np.float64) == y).mean())
    return {
        "features": list(FEATURES),
        "mean": mean.tolist(),
        "std": std.tolist(),
        "coef": coef.tolist(),
        "intercept": intercept,
        "n": int(len(y)),
        "accuracy": accuracy,
    }


def learned_scores(payload: dict, rows) -> np.ndarray:
    features = payload["features"]
    if len(rows) == 0:
        return np.zeros(0, dtype=np.float64)
    x = np.array(
        [[row[feature] if feature in row.keys() else 0.0 for feature in features] for row in rows],
        dtype=np.float64,
    )
    xs = (x - np.array(payload["mean"])) / np.array(payload["std"])
    logits = xs @ np.array(payload["coef"]) + payload["intercept"]
    return 1.0 / (1.0 + np.exp(-logits))
