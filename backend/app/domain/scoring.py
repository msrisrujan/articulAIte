"""Deterministic score aggregation (spec section 7.2). Pure functions, no I/O.

Definitions, for scored criteria i with weight w_i and score s_i in [0, 10]:

    coverage = sum(w_i for scored) / sum(w_j for applicable)
    raw      = sum(w_i * s_i / 10) / sum(w_i for scored) * 100

* Applicable = every criterion except (a) voice-only criteria on a text answer, and
  (b) criteria the judge marked inapplicable *and* the rubric allows to be
  inapplicable. Anything else without a score (not asked, unobservable, insufficient
  evidence, or a disallowed "inapplicable") stays in the denominator.
* An overall score is published only when coverage >= the rubric's minimum and every
  required applicable criterion is scored.
* A confirmed critical error that is grounded in a question key or verified source
  caps the final score at the rubric's cap. Ungrounded ones are provisional: they
  never cap, they are flagged for review.
* Raw scores are stored unrounded; display rounds to one decimal.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from app.rubrics.registry import RubricDefinition


class CriterionStatus(StrEnum):
    SCORED = "scored"
    NOT_ASKED = "not_asked"
    INAPPLICABLE = "inapplicable"
    UNOBSERVABLE = "unobservable"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class InputMode(StrEnum):
    VOICE = "voice"
    TEXT = "text"


@dataclass(frozen=True)
class CriterionJudgment:
    criterion_id: str
    status: CriterionStatus
    score: int | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.status is CriterionStatus.SCORED:
            if self.score is None or not 0 <= self.score <= 10:
                raise ValueError(f"{self.criterion_id}: scored criterion needs a score in 0..10")
        elif self.score is not None:
            raise ValueError(f"{self.criterion_id}: unscored criterion must have score None")


@dataclass(frozen=True)
class CriticalError:
    criterion_id: str
    reason: str
    grounded: bool  # tied to a question key or verified cited source


@dataclass(frozen=True)
class CriterionOutcome:
    criterion_id: str
    weight: float
    applicable: bool
    status: CriterionStatus | None  # None when the judge returned nothing for it
    score: int | None
    note: str | None


@dataclass
class ScoreResult:
    rubric_id: str
    rubric_version: str
    coverage: float | None
    raw_score: float | None  # unrounded, over scored criteria only
    overall_published: bool
    final_score: float | None  # None unless published
    cap_applied: bool
    cap_reason: str | None
    readiness: str | None  # "needs_remediation" when capped; band label otherwise
    band: str | None
    criteria: list[CriterionOutcome] = field(default_factory=list)
    withheld_reasons: list[str] = field(default_factory=list)
    provisional_errors: list[CriticalError] = field(default_factory=list)

    @property
    def assessed_count(self) -> int:
        return sum(1 for c in self.criteria if c.score is not None)


BANDS: tuple[tuple[float, str], ...] = (
    (90, "exceptional"),
    (80, "strong"),
    (70, "developing"),
    (60, "needs_refinement"),
    (0, "foundational"),
)


def band_for(score: float) -> str:
    for floor, label in BANDS:
        if score >= floor:
            return label
    return "foundational"


def aggregate(
    rubric: RubricDefinition,
    judgments: list[CriterionJudgment],
    input_mode: InputMode,
    critical_errors: list[CriticalError] | None = None,
) -> ScoreResult:
    by_id = {j.criterion_id: j for j in judgments}
    unknown = set(by_id) - {c.id for c in rubric.criteria}
    if unknown:
        raise ValueError(f"judgments for unknown criteria: {sorted(unknown)}")

    outcomes: list[CriterionOutcome] = []
    applicable_w = scored_w = weighted = 0.0
    missing_required: list[str] = []
    for c in rubric.criteria:
        j = by_id.get(c.id)
        note: str | None = None
        applicable = True
        if c.voice_only and input_mode is InputMode.TEXT:
            applicable, note = False, "not assessed for text answers"
        elif j is not None and j.status is CriterionStatus.INAPPLICABLE:
            if c.may_be_inapplicable:
                applicable, note = False, j.reason or "inapplicable"
            else:
                note = "judge marked inapplicable, but the rubric does not allow it; counted as missing"
        score = j.score if (j is not None and applicable) else None
        if applicable:
            applicable_w += c.weight
            if score is not None:
                scored_w += c.weight
                weighted += c.weight * score / 10
            else:
                note = note or (j.reason if j else "no judgment returned")
                if c.required:
                    missing_required.append(c.id)
        outcomes.append(CriterionOutcome(c.id, c.weight, applicable, j.status if j else None, score, note))

    coverage = scored_w / applicable_w if applicable_w else None
    raw = weighted / scored_w * 100 if scored_w else None

    withheld: list[str] = []
    if coverage is None or coverage < rubric.publish_min_coverage:
        pct = "none" if coverage is None else f"{coverage:.0%}"
        withheld.append(f"coverage {pct} is below {rubric.publish_min_coverage:.0%}")
    if missing_required:
        withheld.append("required criteria not scored: " + ", ".join(missing_required))
    published = not withheld and raw is not None

    errors = critical_errors or []
    grounded = [e for e in errors if e.grounded]
    provisional = [e for e in errors if not e.grounded]
    cap_applied = False
    cap_reason: str | None = None
    final: float | None = raw if published else None
    readiness: str | None = None
    if grounded and rubric.critical_error_cap is not None:
        cap_reason = "; ".join(f"{e.criterion_id}: {e.reason}" for e in grounded)
        readiness = "needs_remediation"
        if final is not None and final > rubric.critical_error_cap:
            final = float(rubric.critical_error_cap)
            cap_applied = True
    band = band_for(final) if final is not None else None
    if readiness is None and band is not None:
        readiness = band

    return ScoreResult(
        rubric_id=rubric.id,
        rubric_version=rubric.version,
        coverage=coverage,
        raw_score=raw,
        overall_published=published,
        final_score=final,
        cap_applied=cap_applied,
        cap_reason=cap_reason,
        readiness=readiness,
        band=band,
        criteria=outcomes,
        withheld_reasons=withheld,
        provisional_errors=provisional,
    )
