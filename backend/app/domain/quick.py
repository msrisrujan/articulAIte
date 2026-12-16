"""Quick feedback: the few things worth acting on in the next attempt, picked by code.

Built from the judges' verified judgments and the deterministic score the moment the
judges finish, before the coach writes the full report. Nothing here asks a model: the
choice of what to show is a ranking over the rubric weights, and every line of text is a
judge's own ``action`` / ``missing`` item or a quote the app already verified in the answer.
Pure functions, no I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domain.evidence import VerifiedJudgment
from app.domain.scoring import CriterionStatus, ScoreResult
from app.rubrics.registry import RubricDefinition

QUICK_SCHEMA = "quick.v1"
MAX_FIXES = 2
STRENGTH_MIN = 7  # a criterion scored at least this well can be named as a strength
FIX_BELOW = 8  # a criterion scored at least this well is not a fix
MAX_QUOTE_CHARS = 160


@dataclass(frozen=True)
class _Fix:
    impact: float
    order: int
    item: dict[str, Any]


def _clip(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_QUOTE_CHARS else text[: MAX_QUOTE_CHARS - 1].rstrip() + "…"


def quick_feedback(
    rubric: RubricDefinition,
    score: ScoreResult,
    judgments: dict[str, VerifiedJudgment],
    *,
    is_fixture: bool,
) -> dict[str, Any]:
    """Score line, up to two highest-impact fixes and one strength to keep.

    A fix's impact is the rubric weight times the points left on the table
    (``weight * (10 - score)``). A required criterion the judges found no evidence for
    counts as a full gap (``weight * 10``): it also holds back the overall score.
    """
    defs = {c.id: c for c in rubric.criteria}
    fixes: list[_Fix] = []
    strengths: list[tuple[int, float, int, dict[str, Any]]] = []
    for order, oc in enumerate(score.criteria):
        c = defs.get(oc.criterion_id)
        if c is None or not oc.applicable:
            continue
        vj = judgments.get(oc.criterion_id)
        action = (vj.action if vj else "").strip()
        missing = [m.strip() for m in (vj.missing if vj else []) if m.strip()]
        if oc.score is not None:
            if oc.score < FIX_BELOW and (action or missing):
                fixes.append(
                    _Fix(
                        c.weight * (10 - oc.score),
                        order,
                        {
                            "criterion_id": c.id,
                            "name": c.name,
                            "score": oc.score,
                            "status": "scored",
                            "next_step": action or missing[0],
                            "gap": missing[0] if action and missing else None,
                        },
                    )
                )
            if oc.score >= STRENGTH_MIN:
                quote = next(
                    (e.quote for e in (vj.evidence if vj else []) if e.kind == "transcript" and e.quote),
                    None,
                )
                strengths.append(
                    (
                        oc.score,
                        c.weight,
                        -order,
                        {
                            "criterion_id": c.id,
                            "name": c.name,
                            "score": oc.score,
                            "quote": _clip(quote) if quote else None,
                        },
                    )
                )
        elif (
            c.required and oc.status in (CriterionStatus.INSUFFICIENT_EVIDENCE, None) and (action or missing)
        ):
            fixes.append(
                _Fix(
                    c.weight * 10,
                    order,
                    {
                        "criterion_id": c.id,
                        "name": c.name,
                        "score": None,
                        "status": "insufficient_evidence",
                        "next_step": action or missing[0],
                        "gap": missing[0] if action and missing else None,
                    },
                )
            )
    fixes.sort(key=lambda f: (-f.impact, f.order))
    strengths.sort(key=lambda s: (s[0], s[1], s[2]), reverse=True)
    return {
        "schema": QUICK_SCHEMA,
        "is_fixture": is_fixture,
        "score": {
            "published": score.overall_published,
            "final": score.final_score,
            "band": score.band,
            "readiness": score.readiness,
            "cap_applied": score.cap_applied,
            "assessed_count": score.assessed_count,
            "applicable_count": sum(1 for c in score.criteria if c.applicable),
        },
        "fixes": [f.item for f in fixes[:MAX_FIXES]],
        "keep": strengths[0][3] if strengths else None,
    }
