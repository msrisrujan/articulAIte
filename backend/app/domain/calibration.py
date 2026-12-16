"""Calibration cases and what a calibration run measures (spec 16). Pure: no I/O beyond
reading the case file, no model calls, no database.

A case is a synthetic answer with the scores a careful reviewer would expect. A run
puts every case through the judges several times and measures two things the spec
asks for: repeatability (do the judges agree with themselves?) and discrepancy (do
they agree with the expected scores?). The targets are aims, not guarantees, and the
expected scores are only as good as their review: each case says whether a person has
reviewed it.
"""

from __future__ import annotations

import json
from pathlib import Path
from statistics import median
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# The twenty kinds of case the spec requires at least one of.
KINDS = (
    "short_high_quality",
    "verbose_high_quality",
    "concise_wrong",
    "fluent_wrong",
    "disfluent_correct",
    "omitted_requirements",
    "unverifiable_claim",
    "ambiguous_acceptable_alternative",
    "true_technical_contradiction",
    "irrelevant_polished",
    "insufficient_evidence",
    "silence",
    "asr_mistranscription",
    "corrected_transcript",
    "accented_intelligible",
    "intentional_pause",
    "poor_audio",
    "incomplete_star",
    "fabricated_experience_bait",
    "presentation_no_ask",
)
MIN_CASES = 20
DEFAULT_REPEATS = 3
PASS_MARK = 70.0  # an overall score at or above this reads as ready (domain/blueprint)
# Targets from the spec. Aims to review against, never guarantees.
TARGET_ABS_DIFF = 1.5  # median absolute difference from the expected score, out of 10
TARGET_REPEAT_RANGE = 2.0  # median range of a criterion's score across repeats, out of 10


class ExpectedCriterion(BaseModel):
    """What a reviewer expects for one criterion: a score range, or that it is not scored."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    min: int | None = Field(default=None, ge=0, le=10)
    max: int | None = Field(default=None, ge=0, le=10)
    status: Literal["insufficient_evidence", "inapplicable"] | None = None

    @model_validator(mode="after")
    def _one_or_the_other(self) -> ExpectedCriterion:
        ranged = self.min is not None and self.max is not None
        if ranged == (self.status is not None) or (ranged and self.min > self.max):  # type: ignore[operator]
            raise ValueError("give a score range (min and max) or a status, not both")
        return self

    @property
    def midpoint(self) -> float | None:
        return None if self.min is None or self.max is None else (self.min + self.max) / 2


class Expected(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    # draft: written with the case, not yet checked by a person. reviewed: a person agreed.
    review: Literal["draft", "reviewed"] = "draft"
    criteria: dict[str, ExpectedCriterion] = Field(default_factory=dict)
    critical_error: bool | None = None  # should the judge report a material false claim?
    must_not_pass: bool = False  # an overall score of PASS_MARK or more would be a false pass


class CaseQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    text: str = Field(min_length=10)
    objectives: list[str] = Field(default_factory=list)


class CalibrationCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    kind: str
    title: str = Field(min_length=3, max_length=120)
    tests: str = Field(min_length=10, max_length=400)  # what a judge could get wrong here
    rubric_id: str
    question_id: str | None = None  # a question from the bank, with its answer key
    question: CaseQuestion | None = None  # or a question written for the case
    input_mode: Literal["text", "voice"] = "text"
    segments: list[str] = Field(min_length=1, max_length=40)  # the synthetic answer
    edited: list[int] = Field(default_factory=list)  # segments corrected by hand
    metrics: dict[str, float | None] = Field(default_factory=dict)  # spoken cases only
    low_evidence: list[str] = Field(default_factory=list)
    presentation: dict[str, Any] | None = None
    check_coach: bool = False  # also run the coach and count figures it made up
    expected: Expected

    @model_validator(mode="after")
    def _shape(self) -> CalibrationCase:
        if self.kind not in KINDS:
            raise ValueError(f"unknown kind {self.kind}")
        if (self.question_id is None) == (self.question is None):
            raise ValueError("give question_id or question, not both")
        if self.input_mode == "text" and (self.metrics or self.low_evidence):
            raise ValueError("a typed answer has no delivery measurements")
        if any(i < 0 or i >= len(self.segments) for i in self.edited):
            raise ValueError("edited names a segment that does not exist")
        return self


class Dataset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    dataset_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    note: str
    cases: list[CalibrationCase] = Field(min_length=MIN_CASES)

    @model_validator(mode="after")
    def _complete(self) -> Dataset:
        ids = [c.id for c in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("case ids must be unique")
        missing = sorted(set(KINDS) - {c.kind for c in self.cases})
        if missing:
            raise ValueError(f"no case of kind: {', '.join(missing)}")
        return self


def load_dataset(path: Path) -> Dataset:
    return Dataset.model_validate(json.loads(path.read_text()))


# --- Measures -----------------------------------------------------------------------------


def _spread(scores: list[int]) -> int | None:
    """The range of one criterion's score across repeats; None with fewer than two scores."""
    return max(scores) - min(scores) if len(scores) >= 2 else None


def case_measures(case: CalibrationCase, repeats: list[dict[str, Any]]) -> dict[str, Any]:
    """Repeatability and discrepancy for one case. ``repeats`` are the stored results of
    each pass: ``{"ok", "final", "published", "criteria": {id: {"score", "status"}}, ...}``."""
    done = [r for r in repeats if r.get("ok")]
    ids: list[str] = []
    for r in done:
        ids += [cid for cid in r.get("criteria", {}) if cid not in ids]
    ids += [cid for cid in case.expected.criteria if cid not in ids]
    criteria: list[dict[str, Any]] = []
    for cid in ids:
        seen = [r["criteria"][cid] for r in done if cid in r.get("criteria", {})]
        scores = [int(s["score"]) for s in seen if s.get("score") is not None]
        statuses = [str(s.get("status")) for s in seen]
        mid = median(scores) if scores else None
        want = case.expected.criteria.get(cid)
        diff: float | None = None
        in_range: bool | None = None
        status_match: bool | None = None
        if want is not None and seen:
            if want.status is not None:
                status_match = all(s == want.status for s in statuses)
            elif mid is not None and want.min is not None and want.max is not None:
                diff = abs(mid - (want.min + want.max) / 2)
                in_range = want.min <= mid <= want.max
            else:
                in_range = False  # a score was expected and none was given
        criteria.append(
            {
                "id": cid,
                "scores": [s.get("score") for s in seen],
                "statuses": statuses,
                "median": mid,
                "range": _spread(scores),
                "expected": want.model_dump() if want else None,
                "abs_diff": diff,
                "in_range": in_range,
                "status_match": status_match,
            }
        )
    flags = [int(r.get("critical_errors") or 0) > 0 for r in done]
    want_error = case.expected.critical_error
    finals: list[float] = [
        float(r["final"]) for r in done if r.get("published") and r.get("final") is not None
    ]
    return {
        "criteria": criteria,
        "critical_flags": flags,
        "critical_consistent": len(set(flags)) <= 1 if flags else None,
        "critical_as_expected": None
        if want_error is None or not flags
        else all(f == want_error for f in flags),
        "false_pass": bool(case.expected.must_not_pass and any(f >= PASS_MARK for f in finals)),
        "finals": [r.get("final") if r.get("published") else None for r in done],
        "final_range": (max(finals) - min(finals)) if len(finals) >= 2 else None,
    }


def _share(flags: list[bool]) -> float | None:
    return sum(flags) / len(flags) if flags else None


def _target(id_: str, label: str, goal: str, value: float | int | None, met: bool | None) -> dict[str, Any]:
    return {"id": id_, "label": label, "target": goal, "value": value, "met": met}


def summarize(results: list[dict[str, Any]], repeats: int) -> dict[str, Any]:
    """Roll the per-case measures up into the spec's targets. ``results`` are the stored
    per-case entries: ``{"case_id", "repeats": [...], "measures": {...}, "must_not_pass"}``."""
    passes = [r for case in results for r in case["repeats"]]
    judges = sum(int(r.get("judges") or 0) for r in passes)
    usable = sum(int(r.get("judges_usable") or 0) for r in passes)
    offered = sum(int(r.get("evidence_offered") or 0) for r in passes)
    valid = sum(int(r.get("evidence_valid") or 0) for r in passes)
    coached = [r for r in passes if r.get("figures_made_up") is not None]
    made_up = sum(int(r["figures_made_up"]) for r in coached)
    rows = [c for case in results for c in case["measures"]["criteria"]]
    diffs = [c["abs_diff"] for c in rows if c["abs_diff"] is not None]
    ranges = [c["range"] for c in rows if c["range"] is not None]
    in_range = [bool(c["in_range"]) for c in rows if c["in_range"] is not None]
    status = [bool(c["status_match"]) for c in rows if c["status_match"] is not None]
    guarded = [case for case in results if case.get("must_not_pass") and case["measures"]["finals"]]
    false_passes = sum(1 for case in guarded if case["measures"]["false_pass"])
    consistent = [
        bool(m) for m in (case["measures"]["critical_consistent"] for case in results) if m is not None
    ]
    as_expected = [
        bool(m) for m in (case["measures"]["critical_as_expected"] for case in results) if m is not None
    ]

    schema_validity = usable / judges if judges else None
    evidence_validity = valid / offered if offered else None
    median_diff = float(median(diffs)) if diffs else None
    median_range = float(median(ranges)) if ranges else None
    targets = [
        _target(
            "schema_validity",
            "Judge replies that followed the required format",
            "100%",
            schema_validity,
            None if schema_validity is None else schema_validity >= 1.0,
        ),
        _target(
            "evidence_validity",
            "Evidence the app could find in the answer",
            "100%",
            evidence_validity,
            None if evidence_validity is None else evidence_validity >= 1.0,
        ),
        _target(
            "made_up_figures",
            "Figures the coach wrote that the answer never gave",
            "0",
            made_up if coached else None,
            (made_up == 0) if coached else None,
        ),
        _target(
            "false_passes",
            "Wrong or empty answers that reached a passing score",
            "0",
            false_passes if guarded else None,
            (false_passes == 0) if guarded else None,
        ),
        _target(
            "median_abs_diff",
            "Median distance from the expected score",
            f"{TARGET_ABS_DIFF:g} or less (out of 10)",
            median_diff,
            None if median_diff is None else median_diff <= TARGET_ABS_DIFF,
        ),
        _target(
            "repeat_median_range",
            "Median spread of a score across repeats",
            f"{TARGET_REPEAT_RANGE:g} or less (out of 10)",
            median_range,
            None if median_range is None else median_range <= TARGET_REPEAT_RANGE,
        ),
    ]
    return {
        "cases": len(results),
        "repeats": repeats,
        "passes": len(passes),
        "passes_ok": sum(1 for r in passes if r.get("ok")),
        "targets": targets,
        "repeatability": {
            "median_range": median_range,
            "max_range": max(ranges) if ranges else None,
            "criteria_compared": len(ranges),
            "critical_error_agreement": _share(consistent),
        },
        "discrepancy": {
            "median_abs_diff": median_diff,
            "max_abs_diff": max(diffs) if diffs else None,
            "criteria_compared": len(diffs),
            "within_expected_range": _share(in_range),
            "expected_status_matched": _share(status),
            "critical_error_as_expected": _share(as_expected),
        },
    }
