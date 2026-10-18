import wave
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from reelscout import config, extract

_VAD_MODEL = None


def read_wav_mono(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as handle:
        data = handle.readframes(handle.getnframes())
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def highpass(x: np.ndarray, sr: int, cutoff_hz: float) -> np.ndarray:
    n = max(2, int(round(0.44 * sr / cutoff_hz)))
    padded = np.concatenate([np.zeros(n - 1, dtype=np.float64), x.astype(np.float64)])
    csum = np.cumsum(padded)
    movavg = (csum[n - 1 :] - np.concatenate([[0.0], csum[:-n]])) / n
    return (x - movavg).astype(np.float32)


def rms_db_per_second(x: np.ndarray, sr: int) -> np.ndarray:
    n = len(x) // sr
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    frames = x[: n * sr].reshape(n, sr).astype(np.float64)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    return (20.0 * np.log10(np.maximum(rms, 1e-7))).astype(np.float32)


def spectral_flux_per_second(
    x: np.ndarray,
    sr: int,
    device: str,
    n_fft: int = 1024,
    hop: int = 256,
    min_hz: float = 150.0,
    chunk_sec: float = 600.0,
) -> np.ndarray:
    seconds = len(x) // sr
    if seconds == 0:
        return np.zeros(0, dtype=np.float32)
    flux_sum = np.zeros(seconds, dtype=np.float64)
    flux_count = np.zeros(seconds, dtype=np.int64)
    window = torch.hann_window(n_fft, device=device)
    freqs = torch.linspace(0.0, sr / 2.0, n_fft // 2 + 1, device=device)
    mask = freqs >= min_hz
    chunk = int(chunk_sec * sr)
    pos = 0
    while pos < len(x):
        segment = torch.from_numpy(x[pos : pos + chunk + n_fft]).to(device)
        if len(segment) >= n_fft:
            spec = torch.stft(
                segment, n_fft, hop, window=window, center=False, return_complex=True
            ).abs()
            diff = torch.clamp(spec[:, 1:] - spec[:, :-1], min=0.0)
            flux = diff[mask].sum(dim=0)
            centers = pos + n_fft // 2 + hop + torch.arange(len(flux), device=device) * hop
            idx = (centers // sr).clamp(max=seconds - 1).cpu().numpy()
            flux_sum += np.bincount(idx, weights=flux.cpu().numpy(), minlength=seconds)
            flux_count += np.bincount(idx, minlength=seconds)
        pos += chunk
    return (flux_sum / np.maximum(flux_count, 1)).astype(np.float32)


def _vad_model():
    global _VAD_MODEL
    if _VAD_MODEL is None:
        from silero_vad import load_silero_vad

        _VAD_MODEL = load_silero_vad(onnx=True)
    return _VAD_MODEL


def speech_frac_per_second(x: np.ndarray, sr: int) -> np.ndarray:
    from silero_vad import get_speech_timestamps

    seconds = len(x) // sr
    frac = np.zeros(seconds, dtype=np.float32)
    if seconds == 0:
        return frac
    timestamps = get_speech_timestamps(torch.from_numpy(x), _vad_model(), sampling_rate=sr)
    for segment in timestamps:
        start = segment["start"] / sr
        end = segment["end"] / sr
        first = int(start)
        last = min(seconds - 1, int(np.ceil(end)) - 1)
        for i in range(first, last + 1):
            frac[i] += max(0.0, min(end, i + 1) - max(start, i))
    return np.clip(frac, 0.0, 1.0)


def video_signals(source, device: str) -> dict[str, np.ndarray]:
    seconds = max(1, int(np.ceil(source.duration_s)))
    lap_kernel = torch.tensor(
        [[0.0, 1.0, 0.0], [1.0, -4.0, 1.0], [0.0, 1.0, 0.0]], device=device
    ).view(1, 1, 3, 3)
    sums = {
        "motion": np.zeros(seconds, dtype=np.float64),
        "blur": np.zeros(seconds, dtype=np.float64),
        "luma": np.zeros(seconds, dtype=np.float64),
    }
    counts = {key: np.zeros(seconds, dtype=np.int64) for key in sums}
    previous = None
    for index, frame in enumerate(
        extract.iter_frames(
            Path(source.path),
            source.width,
            source.height,
            config.FRAME_FPS,
            rotation=getattr(source, "rotation", 0) or 0,
            hwaccel=(device == "cuda"),
        )
    ):
        second = min(seconds - 1, int(index / config.FRAME_FPS))
        tensor = torch.from_numpy(frame).to(device)
        gray = (tensor[..., 0] * 0.299 + tensor[..., 1] * 0.587 + tensor[..., 2] * 0.114) / 255.0
        if previous is not None:
            sums["motion"][second] += float((gray - previous).abs().mean())
            counts["motion"][second] += 1
        lap = F.conv2d(gray.view(1, 1, *gray.shape), lap_kernel)
        sums["blur"][second] += float(lap.var())
        counts["blur"][second] += 1
        sums["luma"][second] += float(gray.mean())
        counts["luma"][second] += 1
        previous = gray
    return {
        key: (sums[key] / np.maximum(counts[key], 1)).astype(np.float32) for key in sums
    }


def process_audio(audio_path: Path, device: str) -> dict[str, np.ndarray]:
    raw = read_wav_mono(audio_path)
    filtered = highpass(raw, config.AUDIO_SR, config.HIGHPASS_HZ)
    return {
        "rms_db": rms_db_per_second(filtered, config.AUDIO_SR),
        "flux": spectral_flux_per_second(filtered, config.AUDIO_SR, device),
        "speech": speech_frac_per_second(filtered, config.AUDIO_SR),
    }
