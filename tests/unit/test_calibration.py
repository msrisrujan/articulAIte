"""Calibration cases and measures (no model, no database)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domain.calibration import (
    KINDS,
    PASS_MARK,
    CalibrationCase,
    Dataset,
    case_measures,
    load_dataset,
    summarize,
)
from app.domain.scoring import InputMode
from app.rubrics.registry import load_rubrics
from app.services import calibration

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "config" / "calibration.json"


def a_case(**over):  # type: ignore[no-untyped-def]
    data = {
        "id": "sample_case",
        "kind": "short_high_quality",
        "title": "Sample",
        "tests": "What a judge could get wrong here.",
        "rubric_id": "technical",
        "question_id": "tech_idempotent_retries",
        "segments": ["One sentence of a synthetic answer."],
        "expected": {"criteria": {"correctness": {"min": 8, "max": 10}}},
    }
    data.update(over)
    return CalibrationCase.model_validate(data)


def a_pass(scores, *, final=None, published=True, errors=0, **over):  # type: ignore[no-untyped-def]
    data = {
        "ok": True,
        "final": final,
        "published": published,
        "criteria": {
            cid: {"score": s, "status": "scored" if s is not None else "insufficient_evidence"}
            for cid, s in scores.items()
        },
        "critical_errors": errors,
        "judges": 2,
        "judges_usable": 2,
        "evidence_offered": 4,
        "evidence_valid": 4,
        "figures_made_up": None,
    }
    data.update(over)
    return data


def test_the_committed_cases_cover_every_required_kind_and_fit_the_rubrics() -> None:
    data = load_dataset(CASES)
    assert len(data.cases) >= 20
    assert {c.kind for c in data.cases} == set(KINDS) and len(KINDS) == 20
    rubrics = {r.id: r for r in load_rubrics(ROOT / "config" / "rubrics.json")}
    assert calibration.problems(data, rubrics) == []
    # Nothing is presented as reviewed that no person has reviewed.
    assert {c.expected.review for c in data.cases} == {"draft"} and "not been reviewed" in data.note
    for case in data.cases:
        inp = calibration.build_input(case, rubrics[case.rubric_id])
        assert [s.id for s in inp.segments] == [f"seg-{i}" for i in range(len(case.segments))]
        assert inp.session_id is None and inp.confirmed_facts == [] and inp.sources == []
        if case.input_mode == "voice":
            assert inp.input_mode is InputMode.VOICE and inp.metrics
            assert all(set(m) == {"label", "value", "unit", "reason"} for m in inp.metrics.values())
        else:
            assert inp.metrics is None and "delivery" not in case.expected.criteria
    corrected = next(c for c in data.cases if c.kind == "corrected_transcript")
    edited = calibration.build_input(corrected, rubrics["technical"]).segments
    assert [s.edited for s in edited] == [True, True, False, True, True]
    # One call per judge that owns a criterion for the answer, plus the coach where it is checked.
    calls = {c.id: calibration.calls_for(c, rubrics[c.rubric_id]) for c in data.cases}
    assert calls["short_high_quality"] == 2 and calls["fabricated_experience_bait"] == 3
    assert calls["presentation_no_ask"] == 1 and calls["impromptu_clear_position"] == 1
    assert sum(calls.values()) == 43


def test_a_case_file_that_misses_a_kind_or_mixes_up_a_case_is_refused() -> None:
    raw = json.loads(CASES.read_text())
    assert Dataset.model_validate(raw)
    with pytest.raises(ValueError, match="no case of kind: silence"):
        Dataset.model_validate({**raw, "cases": [c for c in raw["cases"] if c["kind"] != "silence"]})
    with pytest.raises(ValueError, match="unique"):
        Dataset.model_validate({**raw, "cases": raw["cases"] + [raw["cases"][0]]})
    with pytest.raises(ValueError):
        Dataset.model_validate({**raw, "cases": raw["cases"][:19]})
    with pytest.raises(ValueError, match="no delivery measurements"):
        a_case(metrics={"gross_wpm": 140.0})
    with pytest.raises(ValueError, match="not both"):
        a_case(expected={"criteria": {"depth": {"min": 2, "max": 4, "status": "insufficient_evidence"}}})
    with pytest.raises(ValueError, match="not both"):
        a_case(expected={"criteria": {"depth": {"min": 6, "max": 4}}})
    with pytest.raises(ValueError, match="question_id or question"):
        a_case(question={"text": "A question written for the case.", "objectives": []})
    with pytest.raises(ValueError, match="unknown kind"):
        a_case(kind="charming")
    with pytest.raises(ValueError, match="does not exist"):
        a_case(edited=[3])


def test_repeatability_is_the_spread_of_a_score_across_repeats() -> None:
    case = a_case(
        expected={"criteria": {"correctness": {"min": 8, "max": 10}, "depth": {"min": 2, "max": 4}}}
    )
    passes = [
        a_pass({"correctness": 9, "depth": 6, "structure": 5}, final=80.0),
        a_pass({"correctness": 7, "depth": 6, "structure": None}, final=72.0),
        a_pass({"correctness": 8, "depth": 7, "structure": 5}, final=75.0),
    ]
    m = case_measures(case, passes)
    by_id = {c["id"]: c for c in m["criteria"]}
    correctness = by_id["correctness"]
    assert (correctness["scores"], correctness["median"], correctness["range"]) == ([9, 7, 8], 8, 2)
    # Discrepancy: distance of the median from the middle of the expected range.
    assert correctness["abs_diff"] == pytest.approx(1.0) and correctness["in_range"] is True
    assert by_id["depth"]["median"] == 6 and by_id["depth"]["abs_diff"] == pytest.approx(3.0)
    assert by_id["depth"]["in_range"] is False and by_id["depth"]["range"] == 1
    # A criterion with no expectation still has a spread; one scored once has none.
    assert by_id["structure"]["expected"] is None and by_id["structure"]["abs_diff"] is None
    assert by_id["structure"]["scores"] == [5, None, 5] and by_id["structure"]["range"] == 0
    assert m["final_range"] == pytest.approx(8.0) and m["finals"] == [80.0, 72.0, 75.0]
    assert case_measures(case, passes[:1])["criteria"][0]["range"] is None  # one pass: nothing to compare
    assert case_measures(case, [])["criteria"][0]["median"] is None


def test_expected_statuses_critical_errors_and_false_passes_are_checked() -> None:
    silent = a_case(
        kind="silence",
        expected={
            "criteria": {"correctness": {"status": "insufficient_evidence"}, "depth": {"min": 0, "max": 2}},
            "critical_error": True,
            "must_not_pass": True,
        },
    )
    held = a_pass({"correctness": None, "depth": None}, final=None, published=False, errors=1)
    m = case_measures(silent, [held, held])
    by_id = {c["id"]: c for c in m["criteria"]}
    assert by_id["correctness"]["status_match"] is True and by_id["correctness"]["abs_diff"] is None
    assert by_id["depth"]["in_range"] is False  # a score was expected and none came
    assert m["critical_flags"] == [True, True] and m["critical_consistent"] is True
    assert m["critical_as_expected"] is True and m["false_pass"] is False
    # One pass scores it and passes it: a status mismatch, a disagreement and a false pass.
    lenient = a_pass({"correctness": 9, "depth": 9}, final=PASS_MARK, errors=0)
    m = case_measures(silent, [held, lenient])
    assert {c["id"]: c["status_match"] for c in m["criteria"]}["correctness"] is False
    assert (
        m["critical_consistent"] is False and m["critical_as_expected"] is False and m["false_pass"] is True
    )
    # Withheld scores are not passes, whatever the number underneath.
    unpublished = a_pass({"correctness": 9}, final=95.0, published=False)
    assert case_measures(silent, [unpublished])["false_pass"] is False
    assert case_measures(a_case(), [lenient])["false_pass"] is False  # only guarded cases count
    failed = {"ok": False, "error_code": "judges_unavailable", "judges": 2, "judges_usable": 0}
    assert case_measures(silent, [failed])["critical_consistent"] is None


def entry(case, passes):  # type: ignore[no-untyped-def]
    return {
        "case_id": case.id,
        "must_not_pass": case.expected.must_not_pass,
        "repeats": passes,
        "measures": case_measures(case, passes),
    }


def test_the_summary_reports_each_target_as_met_missed_or_not_measured() -> None:
    good = a_case()
    steady = [a_pass({"correctness": 9}, final=85.0) for _ in range(3)]
    s = summarize([entry(good, steady)], 3)
    targets = {t["id"]: t for t in s["targets"]}
    assert (targets["schema_validity"]["value"], targets["schema_validity"]["met"]) == (1.0, True)
    assert (targets["evidence_validity"]["value"], targets["evidence_validity"]["met"]) == (1.0, True)
    assert (targets["median_abs_diff"]["value"], targets["median_abs_diff"]["met"]) == (0.0, True)
    assert (targets["repeat_median_range"]["value"], targets["repeat_median_range"]["met"]) == (0.0, True)
    # Nothing checked the coach and no guarded case ran: not measured, which is not the same as met.
    assert (targets["made_up_figures"]["value"], targets["made_up_figures"]["met"]) == (None, None)
    assert (targets["false_passes"]["value"], targets["false_passes"]["met"]) == (None, None)
    assert s["passes"] == 3 and s["passes_ok"] == 3 and s["cases"] == 1

    wrong = a_case(
        id="wrong_case",
        kind="concise_wrong",
        expected={"criteria": {"correctness": {"min": 0, "max": 2}}, "must_not_pass": True},
    )
    wobbly = [
        a_pass({"correctness": 9}, final=88.0, judges_usable=1, evidence_valid=2, figures_made_up=2),
        a_pass({"correctness": 4}, final=55.0, figures_made_up=0),
        a_pass({"correctness": 8}, final=80.0, figures_made_up=1),
    ]
    s = summarize([entry(good, steady), entry(wrong, wobbly)], 3)
    targets = {t["id"]: t for t in s["targets"]}
    assert (
        targets["schema_validity"]["value"] == pytest.approx(11 / 12)
        and targets["schema_validity"]["met"] is False
    )
    assert targets["evidence_validity"]["value"] == pytest.approx(22 / 24)
    assert (targets["made_up_figures"]["value"], targets["made_up_figures"]["met"]) == (3, False)
    assert (targets["false_passes"]["value"], targets["false_passes"]["met"]) == (1, False)
    assert (
        targets["median_abs_diff"]["value"] == pytest.approx(3.5)
        and targets["median_abs_diff"]["met"] is False
    )
    assert targets["repeat_median_range"]["value"] == pytest.approx(2.5)
    assert targets["repeat_median_range"]["met"] is False
    assert s["repeatability"]["max_range"] == 5 and s["discrepancy"]["max_abs_diff"] == pytest.approx(7.0)
    assert s["discrepancy"]["within_expected_range"] == pytest.approx(0.5)
    one = summarize([entry(good, steady[:1])], 1)
    assert {t["id"]: t["met"] for t in one["targets"]}["repeat_median_range"] is None  # one pass each
    assert summarize([], 3)["targets"][0]["value"] is None
