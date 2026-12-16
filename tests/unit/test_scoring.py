from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.scoring import (
    CriterionJudgment,
    CriterionStatus,
    CriticalError,
    InputMode,
    aggregate,
    band_for,
)
from app.rubrics.registry import load_rubrics

SEED = Path(__file__).resolve().parents[2] / "config" / "rubrics.json"
TECH = next(r for r in load_rubrics(SEED) if r.id == "technical")
S = CriterionStatus.SCORED


def all_scored(score: int = 8, **over: int) -> list[CriterionJudgment]:
    return [CriterionJudgment(c.id, S, over.get(c.id, score)) for c in TECH.criteria]


def test_spec_worked_example_72_capped_to_59() -> None:
    res = aggregate(
        TECH,
        all_scored(8, correctness=4),
        InputMode.VOICE,
        [CriticalError("correctness", "re-running a non-idempotent batch duplicates rows", grounded=True)],
    )
    assert res.raw_score == pytest.approx(72.0)
    assert res.final_score == 59
    assert res.cap_applied and res.readiness == "needs_remediation"
    assert res.coverage == pytest.approx(1.0)


def test_ungrounded_critical_error_never_caps() -> None:
    res = aggregate(
        TECH,
        all_scored(8, correctness=4),
        InputMode.VOICE,
        [CriticalError("correctness", "x", grounded=False)],
    )
    assert res.final_score == pytest.approx(72.0) and not res.cap_applied
    assert len(res.provisional_errors) == 1


def test_text_answer_excludes_delivery_not_zero() -> None:
    judgments = [j for j in all_scored(8) if j.criterion_id != "delivery"]
    res = aggregate(TECH, judgments, InputMode.TEXT)
    delivery = next(c for c in res.criteria if c.criterion_id == "delivery")
    assert not delivery.applicable and delivery.score is None
    assert res.coverage == pytest.approx(1.0) and res.final_score == pytest.approx(80.0)


def test_missing_evidence_stays_in_denominator_and_withholds_overall() -> None:
    judgments = all_scored(8)
    judgments = [
        j
        if j.criterion_id not in ("failure_modes", "tradeoffs")
        else CriterionJudgment(j.criterion_id, CriterionStatus.INSUFFICIENT_EVIDENCE, None, "not discussed")
        for j in judgments
    ]
    res = aggregate(TECH, judgments, InputMode.VOICE)
    assert res.coverage == pytest.approx(0.70)  # 30 of 100 weight unscored
    assert not res.overall_published and res.final_score is None
    assert res.raw_score == pytest.approx(80.0)  # axis info still available
    assert any("coverage" in w for w in res.withheld_reasons)


def test_required_criterion_missing_withholds_overall() -> None:
    judgments = [j for j in all_scored(9) if j.criterion_id != "correctness"]
    res = aggregate(TECH, judgments, InputMode.VOICE)
    assert res.coverage == pytest.approx(0.80)
    assert not res.overall_published
    assert any("correctness" in w for w in res.withheld_reasons)


def test_judge_cannot_hide_weakness_with_inapplicable() -> None:
    judgments = [
        j if j.criterion_id != "tradeoffs" else CriterionJudgment("tradeoffs", CriterionStatus.INAPPLICABLE)
        for j in all_scored(8)
    ]
    res = aggregate(TECH, judgments, InputMode.VOICE)
    trade = next(c for c in res.criteria if c.criterion_id == "tradeoffs")
    assert trade.applicable and trade.score is None
    assert res.coverage == pytest.approx(0.85)


def test_invalid_judgments_rejected() -> None:
    with pytest.raises(ValueError):
        CriterionJudgment("x", S, None)
    with pytest.raises(ValueError):
        CriterionJudgment("x", CriterionStatus.NOT_ASKED, 0)
    with pytest.raises(ValueError):
        aggregate(TECH, [CriterionJudgment("nope", S, 5)], InputMode.VOICE)


@pytest.mark.parametrize(
    ("score", "band"),
    [
        (95, "exceptional"),
        (80, "strong"),
        (70.0, "developing"),
        (60, "needs_refinement"),
        (59.9, "foundational"),
    ],
)
def test_bands(score: float, band: str) -> None:
    assert band_for(score) == band
