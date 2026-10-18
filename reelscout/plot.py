from pathlib import Path

import matplotlib
import numpy as np
import pyarrow.parquet as pq

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def plot_source(parquet_path: Path, out_path: Path, title: str) -> None:
    table = pq.read_table(parquet_path)
    t = table.column("t").to_numpy()
    has_novelty = "novelty" in table.column_names
    panels = 4 + int(has_novelty)
    fig, axes = plt.subplots(panels, 1, sharex=True, figsize=(18, 2.6 * panels))
    axes[0].plot(t, table.column("rms_db").to_numpy(), lw=0.7, color="tab:blue")
    axes[0].set_ylabel("audio RMS\ndB (highpass)")
    axes[1].plot(t, table.column("flux").to_numpy(), lw=0.6, color="tab:orange")
    axes[1].fill_between(
        t, 0, table.column("speech").to_numpy(), color="tab:green", alpha=0.3
    )
    axes[1].set_ylabel("spectral flux\n+ speech")
    axes[2].plot(t, table.column("motion").to_numpy(), lw=0.6, color="tab:red")
    axes[2].set_ylabel("frame motion")
    axes[3].plot(t, table.column("blur").to_numpy(), lw=0.6, color="tab:purple")
    axes[3].set_ylabel("blur\n(laplacian var)")
    if has_novelty:
        values = table.column("novelty").to_numpy()
        axes[4].plot(t, values, lw=0.8, color="black")
        axes[4].set_ylabel("novelty\n(vs 60s local)")
        threshold = float(np.nanmean(values) + 2.0 * np.nanstd(values))
        axes[4].axhline(threshold, color="tab:red", ls="--", lw=0.6)
        for index in _top_peaks(values, threshold, 6):
            axes[4].annotate(
                _fmt_time(float(t[index])),
                (t[index], values[index]),
                fontsize=7,
                rotation=30,
            )
    axes[-1].set_xlabel("time (s)")
    for axis in axes:
        axis.grid(alpha=0.3)
    fig.suptitle(title)
    fig.tight_layout()
    fig.savefig(out_path, dpi=110)
    plt.close(fig)


def _top_peaks(values: np.ndarray, threshold: float, n: int) -> list[int]:
    candidates = np.where(np.asarray(values) >= threshold)[0]
    if len(candidates) == 0:
        return []
    order = candidates[np.argsort(values[candidates])][::-1]
    picked: list[int] = []
    for index in order:
        if all(abs(int(index) - int(p)) > 30 for p in picked):
            picked.append(int(index))
        if len(picked) == n:
            break
    return sorted(picked)


def _fmt_time(seconds: float) -> str:
    minutes, sec = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{sec:02d}"
