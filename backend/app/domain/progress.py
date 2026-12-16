"""Progress over time (spec section 8). Pure functions, no I/O.

The rule that shapes everything here: only comparable answers are compared. A trend
line joins answers to the same kind of question, written for the same role level,
judged with the same rubric version and given the same way (spoken or typed). Nothing
is interpreted as a trend until there are at least ``MIN_TREND`` such answers. Where
the judge itself changed inside a line (another model, or new judge instructions), the
point says so: the line is kept, and the reader is told. Sample (mock mode) results are
never mixed with real ones: the caller passes one kind or the other.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.domain.blueprint import READY_SCORE

MIN_TREND = 3
LOW_SCORE = 4  # a criterion score at or below this is a gap
REPEATED = 2  # a gap seen this many times is a recurring one

# question mode, rubric id, rubric version, input mode, role level
ComparableKey = tuple[str, str, str, str, str]
CriterionKey = tuple[str, str, str, str]  # rubric id, rubric version, input mode, role level


NOT_JUDGES = frozenset({"coach"})  # explains the scores; never produces one


def judge_signature(models: dict[str, Any] | None, prompt_versions: dict[str, Any] | None) -> str:
    """Which judges stood behind a report: each judging role with its model and the version
    of its instructions. The coach is left out, because it only explains scores it is given."""
    models, versions = models or {}, prompt_versions or {}
    roles = sorted((set(models) | set(versions)) - NOT_JUDGES)
    return ";".join(f"{role}={models.get(role) or ''}/{versions.get(role) or ''}" for role in roles)


def normal_level(value: str | None) -> str:
    """One spelling for a role level, so "Senior " and "senior" are the same line."""
    return " ".join((value or "").lower().split())[:50]


@dataclass(frozen=True)
class AnswerFact:
    """One judged answer, reduced to what progress needs."""

    attempt_id: str
    turn_id: str
    session_id: str
    at: datetime
    question_mode: str  # the kind of question, whatever session it was asked in
    question_id: str | None
    rubric_id: str
    rubric_version: str
    input_mode: str  # voice | text
    is_fixture: bool
    final: float | None  # None when the overall score was withheld
    coverage: float | None
    cap_applied: bool
    criteria: dict[str, int | None]  # applicable criteria only
    criterion_names: dict[str, str]
    topic_id: str | None  # the question's main topic in the catalog
    baseline: bool = False
    confirmed_errors: int = 0
    role_level: str = ""  # the level the question was written for; "" when it has none
    judge: str = ""  # the judge models and instruction versions behind the feedback

    @property
    def key(self) -> ComparableKey:
        return (self.question_mode, self.rubric_id, self.rubric_version, self.input_mode, self.role_level)

    @property
    def criterion_key(self) -> CriterionKey:
        return (self.rubric_id, self.rubric_version, self.input_mode, self.role_level)


def _ordered(facts: list[AnswerFact]) -> list[AnswerFact]:
    return sorted(facts, key=lambda f: (f.at, f.attempt_id))


def series(facts: list[AnswerFact]) -> list[dict[str, Any]]:
    """One line per group of comparable answers, oldest answer first.

    Answers whose overall score was withheld are counted but are not points.
    ``change`` is latest minus first and is None until the line has ``MIN_TREND`` points.
    A point is marked ``judge_changed`` when the judge behind it (model or instruction
    version) is not the one behind the point before it.
    """
    groups: dict[ComparableKey, list[AnswerFact]] = defaultdict(list)
    for f in _ordered(facts):
        groups[f.key].append(f)
    out: list[dict[str, Any]] = []
    for (mode, rubric_id, version, input_mode, level), rows in groups.items():
        scored = [r for r in rows if r.final is not None]
        finals = [r.final for r in rows if r.final is not None]
        ready = len(finals) >= MIN_TREND
        coverages = [r.coverage for r in rows if r.coverage is not None]
        changed = [i > 0 and r.judge != scored[i - 1].judge for i, r in enumerate(scored)]
        out.append(
            {
                "question_mode": mode,
                "rubric_id": rubric_id,
                "rubric_version": version,
                "input_mode": input_mode,
                "role_level": level,
                "answers": len(rows),
                "withheld": len(rows) - len(scored),
                "points": [
                    {
                        "at": r.at.isoformat(),
                        "final": r.final,
                        "coverage": r.coverage,
                        "capped": r.cap_applied,
                        "baseline": r.baseline,
                        "judge_changed": changed[i],
                        "attempt_id": r.attempt_id,
                        "session_id": r.session_id,
                    }
                    for i, r in enumerate(scored)
                ],
                "judge_changes": sum(changed),
                "mean_coverage": sum(coverages) / len(coverages) if coverages else None,
                "trend_ready": ready,
                "needed_for_trend": max(MIN_TREND - len(scored), 0),
                "first": finals[0] if finals else None,
                "latest": finals[-1] if finals else None,
                "change": finals[-1] - finals[0] if ready else None,
            }
        )
    return sorted(out, key=lambda s: (-len(s["points"]), s["question_mode"], s["rubric_id"]))


def criterion_means(facts: list[AnswerFact]) -> list[dict[str, Any]]:
    """Mean and count per criterion, over answers judged with the same rubric version, given
    the same way, to questions written for the same role level. Weakest criterion first
    within each group."""
    groups: dict[CriterionKey, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    judges: dict[CriterionKey, set[str]] = defaultdict(set)
    names: dict[tuple[str, str], str] = {}
    for f in facts:
        for cid, score in f.criteria.items():
            names[(f.rubric_id, cid)] = f.criterion_names.get(cid, cid)
            if score is not None:
                groups[f.criterion_key][cid].append(score)
                judges[f.criterion_key].add(f.judge)
    out: list[dict[str, Any]] = []
    for (rubric_id, version, input_mode, level), by_criterion in sorted(groups.items()):
        rows = [
            {
                "id": cid,
                "name": names.get((rubric_id, cid), cid),
                "mean": sum(vals) / len(vals),
                "count": len(vals),
                "low_count": sum(1 for v in vals if v <= LOW_SCORE),
                "enough": len(vals) >= MIN_TREND,
            }
            for cid, vals in by_criterion.items()
        ]
        out.append(
            {
                "rubric_id": rubric_id,
                "rubric_version": version,
                "input_mode": input_mode,
                "role_level": level,
                # More than one: these averages mix answers judged by different judges.
                "judge_versions": len(judges[(rubric_id, version, input_mode, level)]),
                "criteria": sorted(rows, key=lambda r: (r["mean"], r["id"])),
            }
        )
    return out


def recurring_gaps(facts: list[AnswerFact]) -> list[dict[str, Any]]:
    """Criteria scored ``LOW_SCORE`` or less at least ``REPEATED`` times in comparable answers."""
    out: list[dict[str, Any]] = []
    for group in criterion_means(facts):
        for c in group["criteria"]:
            if c["low_count"] >= REPEATED:
                out.append(
                    {
                        "rubric_id": group["rubric_id"],
                        "rubric_version": group["rubric_version"],
                        "input_mode": group["input_mode"],
                        "role_level": group["role_level"],
                        "criterion_id": c["id"],
                        "criterion_name": c["name"],
                        "low_count": c["low_count"],
                        "count": c["count"],
                    }
                )
    return sorted(out, key=lambda g: (-g["low_count"], g["criterion_id"]))


def topic_stats(facts: list[AnswerFact]) -> dict[str, dict[str, Any]]:
    """Per catalog topic: how often it was practiced and how the latest answer scored.

    Scores for one topic can come from different rubrics, so no average is taken:
    the latest and the best assessed answers are reported with their own rubric.
    """
    stats: dict[str, dict[str, Any]] = {}
    for f in _ordered(facts):
        if not f.topic_id:
            continue
        row = stats.setdefault(
            f.topic_id,
            {"answers": 0, "assessed": 0, "latest": None, "best": None, "last_at": None, "below_ready": 0},
        )
        row["answers"] += 1
        row["last_at"] = f.at.isoformat()
        if f.final is not None:
            row["assessed"] += 1
            row["latest"] = {"final": f.final, "rubric_id": f.rubric_id, "at": f.at.isoformat()}
            if row["best"] is None or f.final > row["best"]:
                row["best"] = f.final
            if f.final < READY_SCORE:
                row["below_ready"] += 1
    return stats


def totals(facts: list[AnswerFact]) -> dict[str, Any]:
    coverages = [f.coverage for f in facts if f.coverage is not None]
    return {
        "answers": len(facts),
        "assessed": sum(1 for f in facts if f.final is not None),
        "unique_questions": len({f.question_id for f in facts if f.question_id}),
        "sessions": len({f.session_id for f in facts}),
        "confirmed_errors": sum(f.confirmed_errors for f in facts),
        "mean_coverage": sum(coverages) / len(coverages) if coverages else None,
    }


def baseline_comparison(facts: list[AnswerFact]) -> list[dict[str, Any]]:
    """For each baseline answer, the latest later answer it can be compared with."""
    out: list[dict[str, Any]] = []
    ordered = _ordered(facts)
    for base in (f for f in ordered if f.baseline):
        later = [f for f in ordered if not f.baseline and f.key == base.key and f.at > base.at]
        scored = [f for f in later if f.final is not None]
        latest = scored[-1] if scored else None
        out.append(
            {
                "question_mode": base.question_mode,
                "rubric_id": base.rubric_id,
                "rubric_version": base.rubric_version,
                "input_mode": base.input_mode,
                "role_level": base.role_level,
                "baseline": base.final,
                "baseline_coverage": base.coverage,
                "latest": latest.final if latest else None,
                "comparable_since": len(scored),
                "change": latest.final - base.final
                if latest is not None and latest.final is not None and base.final is not None
                else None,
                "judge_changed": latest is not None and latest.judge != base.judge,
            }
        )
    return out


def goal_progress(topic_ids: list[str], stats: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """How far a goal has got, from ``topic_stats`` of real answers.

    A topic is reached when its latest scored answer is at ``READY_SCORE`` or more (the
    same line interview readiness uses). A goal is reached when every one of its topics
    is. One good answer long ago does not keep a goal reached: the latest answer decides.
    """
    practiced = [t for t in topic_ids if stats.get(t, {}).get("answers")]
    latest: dict[str, float | None] = {
        t: (stats.get(t, {}).get("latest") or {}).get("final") for t in topic_ids
    }
    reached = [t for t, final in latest.items() if final is not None and final >= READY_SCORE]
    if topic_ids and len(reached) == len(topic_ids):
        status = "reached"
    elif practiced:
        status = "in_progress"
    else:
        status = "not_started"
    return {
        "status": status,
        "topics": len(topic_ids),
        "practiced_topics": len(practiced),
        "reached_topics": len(reached),
        "latest_score": latest[topic_ids[0]] if len(topic_ids) == 1 else None,
        "target_score": READY_SCORE,
    }
