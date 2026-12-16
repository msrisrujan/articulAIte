"""Versioned delivery metric registry (spec section 5.3). Pure functions.

Every metric carries its value (or ``None`` with a reason, never a fake zero), unit,
formula, and timestamp spans where relevant. Values are computed locally from the
original audio timeline and the ASR transcript revision; transcript edits never
change them.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from statistics import median
from typing import Any

import numpy as np

from app.audio.features import FrameFeatures
from app.audio.transcript import Word
from app.audio.vad import Interval

METRICS_VERSION = "1.0.0"
PAUSE_THRESHOLD_MS = 500
MIN_PITCH_FRAMES = 50  # ~0.5 s of voiced speech
UNAMBIGUOUS_FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "hmm", "mm", "ah"}
CANDIDATE_FILLERS = {"like", "so", "basically", "actually", "literally", "right"}
CANDIDATE_PHRASES = (("you", "know"), ("i", "mean"), ("kind", "of"), ("sort", "of"))


@dataclass
class Metric:
    id: str
    label: str
    value: float | int | None
    unit: str
    formula: str
    reason: str | None = None  # why value is None, or a caveat
    spans: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class MetricRunResult:
    version: str
    metrics: dict[str, Metric]
    quality: dict[str, Any]
    low_evidence: list[str]

    def as_json(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "metrics": {k: asdict(v) for k, v in self.metrics.items()},
            "quality": self.quality,
            "low_evidence": self.low_evidence,
        }


def norm_token(text: str) -> str:
    return re.sub(r"[^a-z0-9']", "", text.lower())


def _unavailable(id_: str, label: str, unit: str, formula: str, reason: str) -> Metric:
    return Metric(id_, label, None, unit, formula, reason)


def compute(
    *,
    recording_ms: int,
    speech: list[Interval],
    words: list[Word],
    features: FrameFeatures | None,
) -> MetricRunResult:
    m: dict[str, Metric] = {}
    tokens = [(w, norm_token(w.text)) for w in words]
    tokens = [(w, t) for w, t in tokens if t]
    filler_tokens = [(w, t) for w, t in tokens if t in UNAMBIGUOUS_FILLERS]
    lexical = [(w, t) for w, t in tokens if t not in UNAMBIGUOUS_FILLERS]
    n_lex = len(lexical)
    timed = [w for w in words if w.start_ms is not None and w.end_ms is not None]
    timing_coverage = len(timed) / len(words) if words else None

    m["response_duration"] = Metric(
        "response_duration",
        "Response duration",
        round(recording_ms / 1000, 2),
        "s",
        "recording end - recording start",
    )
    if speech:
        span_ms = speech[-1][1] - speech[0][0]
        active_ms = sum(e - s for s, e in speech)
        m["speech_span"] = Metric(
            "speech_span",
            "Speech span",
            round(span_ms / 1000, 2),
            "s",
            "last VAD speech end - first VAD speech start",
            spans=[{"start_ms": speech[0][0], "end_ms": speech[-1][1]}],
        )
        m["speech_active"] = Metric(
            "speech_active",
            "Speech-active time",
            round(active_ms / 1000, 2),
            "s",
            "union of VAD speech intervals",
        )
        m["leading_silence"] = Metric(
            "leading_silence",
            "Leading silence",
            round(speech[0][0] / 1000, 2),
            "s",
            "first VAD speech start - recording start",
        )
        m["trailing_silence"] = Metric(
            "trailing_silence",
            "Trailing silence",
            round(max(recording_ms - speech[-1][1], 0) / 1000, 2),
            "s",
            "recording end - last VAD speech end",
        )
    else:
        span_ms = active_ms = 0
        for id_, label in (("speech_span", "Speech span"), ("speech_active", "Speech-active time")):
            m[id_] = _unavailable(id_, label, "s", "VAD", "no speech detected")

    # Pace
    if n_lex and span_ms > 0:
        m["gross_wpm"] = Metric(
            "gross_wpm",
            "Pace (gross)",
            round(n_lex / (span_ms / 60000), 1),
            "words/min",
            "lexical words / speech-span minutes (includes internal pauses)",
        )
    else:
        m["gross_wpm"] = _unavailable(
            "gross_wpm",
            "Pace (gross)",
            "words/min",
            "lexical words / speech-span minutes",
            "no words or no speech",
        )
    if n_lex and active_ms > 0:
        m["articulation_rate"] = Metric(
            "articulation_rate",
            "Articulation rate",
            round(n_lex / (active_ms / 60000), 1),
            "words/min",
            "lexical words / VAD speech-active minutes",
        )
    else:
        m["articulation_rate"] = _unavailable(
            "articulation_rate",
            "Articulation rate",
            "words/min",
            "lexical words / speech-active minutes",
            "no words or no speech",
        )

    # Fillers (lower bound: ASR drops many disfluencies)
    total_incl = len(tokens)
    caveat = "Lower bound: speech recognition often drops fillers."
    if total_incl:
        m["filler_rate"] = Metric(
            "filler_rate",
            "Filler rate",
            round(len(filler_tokens) / total_incl * 100, 2),
            "% of words",
            "confirmed filler tokens / recognized words incl. fillers x 100",
            caveat,
            spans=[{"start_ms": w.start_ms, "end_ms": w.end_ms, "text": w.text} for w, _ in filler_tokens],
        )
    else:
        m["filler_rate"] = _unavailable(
            "filler_rate", "Filler rate", "% of words", "fillers / words", "no words"
        )
    m["filler_count"] = Metric(
        "filler_count",
        "Fillers",
        len(filler_tokens) if total_incl else None,
        "count",
        "count of um, uh, erm and similar",
        caveat if total_incl else "no words",
    )
    cands: list[dict[str, Any]] = [
        {"start_ms": w.start_ms, "end_ms": w.end_ms, "text": w.text}
        for w, t in tokens
        if t in CANDIDATE_FILLERS
    ]
    toks = [t for _, t in tokens]
    for i in range(len(toks) - 1):
        if (toks[i], toks[i + 1]) in CANDIDATE_PHRASES:
            w0, w1 = tokens[i][0], tokens[i + 1][0]
            cands.append({"start_ms": w0.start_ms, "end_ms": w1.end_ms, "text": f"{w0.text} {w1.text}"})
    m["filler_candidates"] = Metric(
        "filler_candidates",
        "Possible fillers",
        len(cands) if total_incl else None,
        "count",
        "context-dependent words (like, so, you know); not counted as errors",
        "Candidates only; many uses are legitimate.",
        spans=cands,
    )

    # Repetition: adjacent repeated 1-3 grams
    reps: list[dict[str, Any]] = []
    i = 0
    while i < len(toks):
        hit = 0
        for n in (3, 2, 1):
            if i + 2 * n <= len(toks) and toks[i : i + n] == toks[i + n : i + 2 * n]:
                hit = n
                break
        if hit:
            w0, w1 = tokens[i][0], tokens[i + 2 * hit - 1][0]
            reps.append(
                {
                    "start_ms": w0.start_ms,
                    "end_ms": w1.end_ms,
                    "text": " ".join(w.text for w, _ in tokens[i : i + 2 * hit]),
                }
            )
            i += 2 * hit
        else:
            i += 1
    m["repetitions"] = Metric(
        "repetitions",
        "Repetitions",
        len(reps) if total_incl else None,
        "count",
        "adjacent repeated 1-3 word sequences",
        "May include intentional emphasis.",
        spans=reps,
    )

    # Pauses between speech intervals
    gaps = [(speech[k][1], speech[k + 1][0]) for k in range(len(speech) - 1)]
    pauses = [(s, e) for s, e in gaps if e - s >= PAUSE_THRESHOLD_MS]
    if len(speech) >= 1 and span_ms > 0:
        durs = [e - s for s, e in pauses]
        m["pause_count"] = Metric(
            "pause_count",
            "Pauses",
            len(pauses),
            "count",
            f"VAD gaps >= {PAUSE_THRESHOLD_MS} ms between speech",
            spans=[{"start_ms": s, "end_ms": e} for s, e in pauses],
        )
        m["pause_longest"] = Metric(
            "pause_longest",
            "Longest pause",
            round(max(durs) / 1000, 2) if durs else 0.0,
            "s",
            "max internal pause",
        )
        m["pause_median"] = Metric(
            "pause_median",
            "Median pause",
            round(median(durs) / 1000, 2) if durs else None,
            "s",
            "median internal pause",
            None if durs else "no pauses",
        )
        internal = sum(e - s for s, e in gaps)
        m["pause_ratio"] = Metric(
            "pause_ratio",
            "Pause ratio",
            round(internal / span_ms, 3),
            "ratio",
            "internal silence / speech span",
            "Purposeful pauses are not errors.",
        )
    else:
        for id_, label in (("pause_count", "Pauses"), ("pause_ratio", "Pause ratio")):
            m[id_] = _unavailable(id_, label, "", "VAD gaps", "no speech detected")
        m["pause_longest"] = _unavailable("pause_longest", "Longest pause", "s", "max", "no speech detected")

    # Pitch and energy
    if features is not None and features.f0_hz.size >= MIN_PITCH_FRAMES:
        p10, p90 = np.percentile(features.f0_hz, [10, 90])
        m["pitch_range"] = Metric(
            "pitch_range",
            "Pitch variation",
            round(12 * math.log2(p90 / p10), 2),
            "semitones",
            "12 x log2(P90 / P10) of voiced F0",
            "Compare with your own baseline, not a norm.",
        )
        m["pitch_median"] = Metric(
            "pitch_median",
            "Median pitch",
            round(float(np.median(features.f0_hz)), 1),
            "Hz",
            "median voiced F0",
        )
    else:
        m["pitch_range"] = _unavailable(
            "pitch_range", "Pitch variation", "semitones", "12 x log2(P90 / P10)", "not enough voiced speech"
        )
    if features is not None and features.rms_dbfs.size:
        e10, e50, e90 = np.percentile(features.rms_dbfs, [10, 50, 90])
        m["energy_median"] = Metric(
            "energy_median",
            "Loudness (relative)",
            round(float(e50), 1),
            "dBFS",
            "median RMS over speech frames",
            "Depends on microphone and distance.",
        )
        m["energy_range"] = Metric(
            "energy_range",
            "Loudness variation",
            round(float(e90 - e10), 1),
            "dB",
            "P90 - P10 of speech-frame RMS",
        )
    else:
        m["energy_median"] = _unavailable(
            "energy_median", "Loudness (relative)", "dBFS", "RMS", "no speech frames"
        )
        m["energy_range"] = _unavailable(
            "energy_range", "Loudness variation", "dB", "P90 - P10 of speech-frame RMS", "no speech frames"
        )

    clipping = features.clipping_fraction if features is not None else None
    quality = {
        "timing_coverage": None if timing_coverage is None else round(timing_coverage, 3),
        "clipping_fraction": None if clipping is None else round(clipping, 5),
        "lexical_words": n_lex,
        "speech_active_s": round(active_ms / 1000, 2),
    }
    low: list[str] = []
    if n_lex < 15:
        low.append("fewer than 15 words")
    if active_ms < 5000:
        low.append("less than 5 seconds of speech")
    if timing_coverage is not None and timing_coverage < 0.8:
        low.append("word timings incomplete")
    if timing_coverage is None:
        low.append("no word timings")
    if clipping is not None and clipping > 0.01:
        low.append("audio clipping")
    return MetricRunResult(METRICS_VERSION, m, quality, low)
