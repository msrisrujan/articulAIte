"""Voice activity detection on the original normalized timeline (spec 5.2).

Uses the Silero VAD model bundled with faster-whisper (ONNX, no torch). Speech
padding is kept small so pauses are not hidden; nothing is trimmed.
"""

from __future__ import annotations

from app.audio.media import TARGET_RATE
from app.audio.wav import Samples

VAD_VERSION = "silero-fw-1"
Interval = tuple[int, int]  # milliseconds, start inclusive, end exclusive


def merge_intervals(intervals: list[Interval], gap_ms: int = 0) -> list[Interval]:
    """Union of intervals; touching or overlapping ones (within gap_ms) merge."""
    merged: list[Interval] = []
    for start, end in sorted(i for i in intervals if i[1] > i[0]):
        if merged and start <= merged[-1][1] + gap_ms:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def detect_speech(samples: Samples) -> list[Interval]:
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    opts = VadOptions(
        threshold=0.5, min_speech_duration_ms=120, min_silence_duration_ms=200, speech_pad_ms=30
    )
    stamps = get_speech_timestamps(samples, vad_options=opts, sampling_rate=TARGET_RATE)
    per_ms = TARGET_RATE / 1000
    return merge_intervals([(int(s["start"] / per_ms), int(s["end"] / per_ms)) for s in stamps])
