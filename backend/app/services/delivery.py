"""The speaker's own earlier delivery measurements, for the personal baseline.

Reads stored metric runs; every number is computed by ``app.domain.delivery``. Nothing
here calls a model, and no metric run is changed.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audio.stt import FIXTURE_PROVIDER
from app.db.models import Attempt, AudioAsset, MetricRun, PracticeSession, Turn
from app.domain import delivery
from app.services.practice import feedback_deferred

SCAN = 100  # earlier answers looked at to find MAX_HISTORY usable ones


def is_sample(mrun: MetricRun) -> bool:
    """True when the words came from the fixed sample speech, not from the recording."""
    return (mrun.quality_json.get("stt") or {}).get("provider") == FIXTURE_PROVIDER


def usual_for(db: Session, attempt: Attempt, mrun: MetricRun) -> dict[str, dict[str, float | int]]:
    """ "Your usual" for one spoken answer: medians over the most recent earlier spoken
    answers that were measured the same way.

    Left out: answers in a session that is still holding its feedback (their measurements
    are part of that feedback), measurements flagged as low evidence, measurements from
    another version of the metric algorithm, and answers of the other kind (fixed sample
    speech is never mixed with real speech).
    """
    sample = is_sample(mrun)
    rows = db.execute(
        select(MetricRun, Turn.session_id)
        .join(AudioAsset, AudioAsset.id == MetricRun.audio_id)
        .join(Attempt, Attempt.id == AudioAsset.attempt_id)
        .join(Turn, Turn.id == Attempt.turn_id)
        .where(
            Attempt.id != attempt.id,
            Attempt.created_at < attempt.created_at,
            MetricRun.algorithm_version == mrun.algorithm_version,
        )
        .order_by(Attempt.created_at.desc(), Attempt.id)
        .limit(SCAN)
    ).all()
    held: dict[str, bool] = {}
    history = []
    for earlier, session_id in rows:
        if session_id not in held:
            session = db.get(PracticeSession, session_id)
            held[session_id] = session is None or feedback_deferred(session)
        if held[session_id] or is_sample(earlier) != sample:
            continue
        if earlier.quality_json.get("low_evidence"):
            continue
        history.append(dict(earlier.values_json))
        if len(history) == delivery.MAX_HISTORY:
            break
    return delivery.usual(history)
