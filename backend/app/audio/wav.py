"""Read normalized 16 kHz mono PCM WAV into float32 samples in [-1, 1]."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import numpy.typing as npt

from app.audio.media import TARGET_RATE

Samples = npt.NDArray[np.float32]


def read_pcm16(path: Path) -> Samples:
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != TARGET_RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("expected 16 kHz mono 16-bit PCM")
        raw = w.readframes(w.getnframes())
    return (np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0).astype(np.float32)


def write_pcm16(path: Path, samples: Samples, rate: int = TARGET_RATE) -> None:
    clipped = np.clip(samples, -1.0, 1.0)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((clipped * 32767).astype("<i2").tobytes())
