"""Frame-level acoustic features: pitch (Praat via Parselmouth) and RMS energy."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from app.audio.media import TARGET_RATE
from app.audio.vad import Interval
from app.audio.wav import Samples

FRAME_MS = 25
HOP_MS = 10


@dataclass(frozen=True)
class FrameFeatures:
    f0_hz: npt.NDArray[np.float64]  # voiced frames inside speech only
    rms_dbfs: npt.NDArray[np.float64]  # speech frames only, relative to full scale
    clipping_fraction: float


def _in_speech(times_ms: npt.NDArray[np.float64], speech: list[Interval]) -> npt.NDArray[np.bool_]:
    mask = np.zeros(times_ms.shape, dtype=bool)
    for start, end in speech:
        mask |= (times_ms >= start) & (times_ms < end)
    return mask


def pitch_track(samples: Samples, speech: list[Interval]) -> npt.NDArray[np.float64]:
    import parselmouth

    if samples.size < TARGET_RATE // 10:
        return np.array([], dtype=np.float64)
    snd = parselmouth.Sound(samples.astype(np.float64), sampling_frequency=TARGET_RATE)
    pitch = snd.to_pitch(time_step=HOP_MS / 1000, pitch_floor=65.0, pitch_ceiling=500.0)
    f0 = np.asarray(pitch.selected_array["frequency"], dtype=np.float64)
    times = np.asarray(pitch.xs(), dtype=np.float64) * 1000
    keep = (f0 > 0) & _in_speech(times, speech)
    return f0[keep]


def rms_frames(samples: Samples, speech: list[Interval]) -> npt.NDArray[np.float64]:
    frame = int(TARGET_RATE * FRAME_MS / 1000)
    hop = int(TARGET_RATE * HOP_MS / 1000)
    if samples.size < frame:
        return np.array([], dtype=np.float64)
    n = 1 + (samples.size - frame) // hop
    idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
    frames = samples[idx].astype(np.float64)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    db = 20 * np.log10(np.maximum(rms, 1e-10))
    centers = (np.arange(n) * HOP_MS + FRAME_MS / 2).astype(np.float64)
    return np.asarray(db[_in_speech(centers, speech)], dtype=np.float64)


def extract(samples: Samples, speech: list[Interval]) -> FrameFeatures:
    clipping = float(np.mean(np.abs(samples) >= 0.999)) if samples.size else 0.0
    return FrameFeatures(pitch_track(samples, speech), rms_frames(samples, speech), clipping)
