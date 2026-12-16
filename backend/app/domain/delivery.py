"""A personal baseline for delivery measurements (spec 5.3). Pure functions, no I/O.

The spec asks for pitch variation to be read against the speaker's own baseline rather
than gender norms. The same holds for pace, pauses and fillers: there is no population
table anywhere in this app. "Your usual" for a measure is the median of that measure
over the speaker's own earlier spoken answers, and it only exists once there are
``MIN_USUAL`` of them. Until then there is no baseline, and none is made up.
"""

from __future__ import annotations

from statistics import median
from typing import Any

# Measures a personal baseline is kept for. Loudness is left out on purpose: it depends
# on the microphone and the room more than on the speaker.
USUAL_METRICS = ("gross_wpm", "articulation_rate", "pause_ratio", "filler_rate", "pitch_range")
MIN_USUAL = 3  # earlier answers needed before a usual value is shown
MAX_HISTORY = 20  # only the most recent earlier answers count, so the usual follows the speaker


def metric_value(metrics: dict[str, Any], metric_id: str) -> float | None:
    """The number stored for one measure, or None when it was not available."""
    value = (metrics.get(metric_id) or {}).get("value")
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def usual(history: list[dict[str, Any]]) -> dict[str, dict[str, float | int]]:
    """Median and count per measure over earlier answers' stored measurements.

    ``history`` holds one stored metrics dict per earlier answer, newest first. A measure
    that was unavailable in an answer is skipped for that answer, never counted as zero.
    """
    out: dict[str, dict[str, float | int]] = {}
    for metric_id in USUAL_METRICS:
        values = [v for v in (metric_value(m, metric_id) for m in history[:MAX_HISTORY]) if v is not None]
        if len(values) >= MIN_USUAL:
            out[metric_id] = {"median": round(median(values), 2), "count": len(values)}
    return out
