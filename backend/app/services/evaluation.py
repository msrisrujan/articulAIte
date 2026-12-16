"""Evaluate one answer: two independent judges, evidence verification, deterministic
scoring, then the coach (spec 6.1, 7).

This module does no database work. Models return judgments; everything that decides
a number (verification, coverage, caps, bands) is application code in ``app.domain``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.agents import prompts
from app.agents.gateway import AgentCall, AgentOutcome, AgentResult
from app.agents.runner import USAGE_CAP_ERROR, AgentRunner
from app.agents.schemas.base import to_sdk_schema
from app.agents.schemas.coach import CoachOutput
from app.agents.schemas.judge import JudgeOutput
from app.audio.transcript import Segment
from app.domain.claims import CONTRADICTED, VerifiedClaim, verify_claims
from app.domain.evidence import (
    SourceExcerpt,
    VerifiedCriticalError,
    VerifiedJudgment,
    verify_critical_error,
    verify_judgment,
)
from app.domain.facts import PLACEHOLDER, figures, guard_figures
from app.domain.quick import quick_feedback
from app.domain.scoring import InputMode, ScoreResult, aggregate
from app.questions import AnswerKey
from app.rubrics.registry import Criterion, RubricDefinition
from app.settings import AgentRole

ARTICULATION_KINDS = ("articulation", "acoustic")
MAX_SLIDE_CHARS = 8_000


MAX_DISPUTE_CHARS = 1000


@dataclass(frozen=True)
class DisputeNote:
    """Why the user asked for an answer to be scored again. Typed by the user; untrusted."""

    criterion_id: str | None  # None: the result as a whole
    note: str


@dataclass(frozen=True)
class EvaluationInput:
    session_id: str | None
    question_text: str
    objectives: list[str]
    answer_key: AnswerKey | None
    key_verified: bool
    rubric: RubricDefinition
    segments: list[Segment]
    input_mode: InputMode
    metrics: dict[str, Any] | None = None  # metric id -> metric dict (voice only)
    low_evidence: list[str] = field(default_factory=list)
    expected_answer_seconds: int | None = None  # impromptu answer window, if any
    # Presentation rehearsal: what the user said they were presenting (title, purpose,
    # audience, outline, slide_text, target_seconds). The plan, never evidence.
    presentation: dict[str, Any] | None = None
    # Statements the user has confirmed and agreed to share with the coach: (id, text).
    confirmed_facts: list[tuple[str, str]] = field(default_factory=list)
    # Replace figures in the coach's text that the user never gave (personal-experience modes).
    guard_figures: bool = False
    # Bounded excerpts of approved sources, chosen by the application for this question.
    sources: list[SourceExcerpt] = field(default_factory=list)
    # The speaker's own median per delivery measure over earlier spoken answers:
    # metric id -> {"median", "count"}. A personal baseline, never a population norm.
    usual_delivery: dict[str, dict[str, float | int]] = field(default_factory=dict)
    # The role level whose weights are in ``rubric`` (rubrics.registry.effective_rubric), or
    # None when the rubric's own weights stand. Recorded on the report.
    role_level: str | None = None
    # Set when this evaluation answers a dispute. Goes to the judge that owns the criterion.
    dispute: DisputeNote | None = None


@dataclass
class EvaluationOutcome:
    score: ScoreResult
    judgments: dict[str, VerifiedJudgment]
    critical_errors: list[VerifiedCriticalError]
    coach: CoachOutput | None
    notes: list[str]
    is_fixture: bool
    models: dict[str, str | None]
    prompt_versions: dict[str, str]
    error_code: str | None = None  # set when no judge produced usable output
    claims: list[VerifiedClaim] = field(default_factory=list)
    # Counts the calibration runner reads: judges asked, judges whose reply could be used,
    # and figures in the coach's text that the user never gave (each one was replaced).
    judges_asked: int = 0
    judges_usable: int = 0
    figures_replaced: int = 0
    # Quick feedback (app.domain.quick), built in code from the judges' verified output.
    quick: dict[str, Any] | None = None

    @property
    def failed(self) -> bool:
        return self.error_code is not None


def _segments_payload(segments: list[Segment]) -> list[dict[str, str]]:
    return [{"id": s.id, "text": s.text} for s in segments if s.text.strip()]


def _criteria_payload(criteria: list[Criterion]) -> list[dict[str, Any]]:
    return [
        {
            "id": c.id,
            "name": c.name,
            "description": c.description,
            "anchors": c.anchors,
            "evidence_kinds": [k for k in c.evidence if k in ("transcript", "metric")],
        }
        for c in criteria
    ]


def split_criteria(rubric: RubricDefinition, input_mode: InputMode) -> dict[AgentRole, list[Criterion]]:
    """Which judge owns which criteria for this answer. Judges with no criteria are left out."""
    usable = [c for c in rubric.criteria if not (c.voice_only and input_mode is InputMode.TEXT)]
    owners = {
        AgentRole.ARTICULATION_JUDGE: [c for c in usable if c.judge in ARTICULATION_KINDS],
        AgentRole.DOMAIN_JUDGE: [c for c in usable if c.judge == "domain"],
        AgentRole.PRESENTATION_JUDGE: [c for c in usable if c.judge == "presentation"],
    }
    return {role: criteria for role, criteria in owners.items() if criteria}


def _metrics_payload(inp: EvaluationInput, *, with_usual: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        k: {"label": m.get("label"), "value": m.get("value"), "unit": m.get("unit"), "note": m.get("reason")}
        for k, m in (inp.metrics or {}).items()
    }
    if with_usual:
        for k, u in inp.usual_delivery.items():
            if k in out and out[k]["value"] is not None:
                out[k]["usual"] = {"value": u["median"], "from_answers": u["count"]}
    return out


def _presentation_payload(presentation: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": str(presentation.get("title", ""))[:200],
        "purpose": str(presentation.get("purpose", ""))[:1000],
        "audience": str(presentation.get("audience", ""))[:500],
        "outline": str(presentation.get("outline", ""))[:4000],
        "slide_text": str(presentation.get("slide_text", ""))[:MAX_SLIDE_CHARS],
        "target_seconds": presentation.get("target_seconds"),
    }


def judge_call(role: AgentRole, inp: EvaluationInput, criteria: list[Criterion]) -> AgentCall:
    payload: dict[str, Any] = {
        "question": inp.question_text,
        "objectives": inp.objectives,
        "criteria": _criteria_payload(criteria),
        "transcript_segments": _segments_payload(inp.segments),
    }
    if role is AgentRole.DOMAIN_JUDGE:
        payload["answer_key"] = inp.answer_key.model_dump() if inp.answer_key else None
        # Source text is data inside one JSON field; it never becomes part of the instructions.
        payload["sources"] = [
            {"ref": e.ref, "title": e.title, "category": e.category, "text": e.text} for e in inp.sources
        ]
        system, version = prompts.DOMAIN_JUDGE_PROMPT, prompts.DOMAIN_JUDGE_VERSION
    elif role is AgentRole.PRESENTATION_JUDGE:
        payload["presentation"] = _presentation_payload(inp.presentation or {})
        payload["input_mode"] = inp.input_mode.value
        if inp.metrics is not None:
            payload["metrics"] = _metrics_payload(inp)
            payload["metrics_low_evidence"] = inp.low_evidence
        system, version = prompts.PRESENTATION_JUDGE_PROMPT, prompts.PRESENTATION_JUDGE_VERSION
    else:
        payload["input_mode"] = inp.input_mode.value
        if inp.expected_answer_seconds:
            payload["expected_answer_seconds"] = inp.expected_answer_seconds
        if inp.metrics is not None:
            payload["metrics"] = _metrics_payload(inp, with_usual=True)
            payload["metrics_low_evidence"] = inp.low_evidence
        system, version = prompts.ARTICULATION_JUDGE_PROMPT, prompts.ARTICULATION_JUDGE_VERSION
    d = inp.dispute
    if d is not None and (d.criterion_id is None or any(c.id == d.criterion_id for c in criteria)):
        # The note is one more data field; the extra instructions say it is never evidence.
        payload["dispute"] = {"criterion_id": d.criterion_id, "note": d.note[:MAX_DISPUTE_CHARS]}
        system = f"{system}\n\n{prompts.DISPUTE_ADDENDUM}"
        version = f"{version}+{prompts.DISPUTE_VERSION}"
    return AgentCall(
        role=role,
        system_prompt=system,
        user_payload=json.dumps(payload, ensure_ascii=False),
        schema=to_sdk_schema(JudgeOutput),
        prompt_version=version,
    )


def _failure_note(role: AgentRole, result: AgentResult) -> str:
    label = role.value.replace("_", " ")
    if result.error == USAGE_CAP_ERROR:
        return f"The {label} did not run: the usage cap for this session or day was reached."
    if result.outcome is AgentOutcome.USAGE_LIMITED:
        return f"The {label} did not run: your Claude plan usage limit was reached."
    return f"The {label} did not return a usable result ({result.outcome.value})."


def _error_code(results: list[AgentResult]) -> str:
    if any(r.error == USAGE_CAP_ERROR for r in results):
        return "usage_cap"
    if any(r.outcome is AgentOutcome.USAGE_LIMITED for r in results):
        return "plan_usage_limited"
    return "judges_unavailable"


def _parse_judge(result: AgentResult) -> JudgeOutput | None:
    if not result.ok:
        return None
    try:
        return JudgeOutput.model_validate(result.output)
    except ValidationError:
        return None


OnScored = Callable[[dict[str, Any]], Awaitable[None]]


async def evaluate(
    runner: AgentRunner,
    inp: EvaluationInput,
    *,
    with_coach: bool = True,
    on_scored: OnScored | None = None,
) -> EvaluationOutcome:
    """``with_coach=False`` stops after scoring (the calibration runner measures judges).

    ``on_scored`` receives the quick feedback as soon as the judges are verified and the
    answer is scored, before the coach runs, so the caller can show it right away.
    """
    plan = list(split_criteria(inp.rubric, inp.input_mode).items())
    # The judges run independently and never see each other's output.
    results = await asyncio.gather(
        *(runner.run(judge_call(role, inp, crit), inp.session_id) for role, crit in plan)
    )

    notes: list[str] = []
    judgments: dict[str, VerifiedJudgment] = {}
    critical: list[VerifiedCriticalError] = []
    claims: list[VerifiedClaim] = []
    models: dict[str, str | None] = {}
    versions: dict[str, str] = {}
    metrics = inp.metrics or {}
    by_id = {c.id: c for c in inp.rubric.criteria}
    usable = 0
    for (role, criteria), result in zip(plan, results, strict=True):
        models[role.value] = result.model
        versions[role.value] = result.prompt_version
        parsed = _parse_judge(result)
        if parsed is None:
            notes.append(_failure_note(role, result))
            continue
        usable += 1
        allowed = {c.id for c in criteria}
        for out in parsed.criteria:
            if out.criterion_id not in allowed or out.criterion_id in judgments:
                continue  # a judge may only speak for its own criteria, once each
            judgments[out.criterion_id] = verify_judgment(out, by_id[out.criterion_id], inp.segments, metrics)
        if role is AgentRole.DOMAIN_JUDGE:
            dropped = 0
            for err in parsed.critical_errors:
                checked = verify_critical_error(
                    err,
                    by_id.get(err.criterion_id) if err.criterion_id in allowed else None,
                    inp.segments,
                    answer_key_ids=inp.answer_key.error_refs() if inp.answer_key else set(),
                    key_verified=inp.key_verified,
                    excerpts=inp.sources,
                )
                if checked is None:
                    dropped += 1
                else:
                    critical.append(checked)
            if dropped:
                notes.append(
                    f"{dropped} reported error(s) were dropped: the quoted claim is not in the transcript."
                )
            claims, dropped_claims = verify_claims(
                list(parsed.claim_checks), inp.segments, inp.sources, inp.answer_key
            )
            if dropped_claims:
                notes.append(
                    f"{dropped_claims} claim check(s) were dropped: the quote is not in the transcript."
                )
            downgraded = sum(1 for c in claims if c.downgraded_reason)
            if downgraded:
                notes.append(
                    f"{downgraded} claim(s) the judge called supported or contradicted are shown as "
                    "unverified: what it cited could not be found in your sources or the answer key."
                )
        if result.tool_attempts:
            notes.append(f"The {role.value.replace('_', ' ')} tried to use tools; the attempts were blocked.")

    rejected = sum(j.rejected_evidence for j in judgments.values())
    if rejected:
        notes.append(f"{rejected} evidence item(s) could not be verified and were rejected.")
    score = aggregate(
        inp.rubric,
        [j.judgment for j in judgments.values()],
        inp.input_mode,
        [c.error for c in critical],
    )
    is_fixture = any(r.is_fixture for r in results)
    if usable == 0:
        return EvaluationOutcome(
            score,
            judgments,
            critical,
            None,
            notes,
            is_fixture,
            models,
            versions,
            error_code=_error_code(results),
            claims=claims,
            judges_asked=len(plan),
        )

    quick = quick_feedback(inp.rubric, score, judgments, is_fixture=is_fixture)
    if on_scored is not None:
        await on_scored(quick)

    coach: CoachOutput | None = None
    replaced = 0
    if score.assessed_count and with_coach:
        coach_result = await runner.run(coach_call(inp, score, judgments, critical, claims), inp.session_id)
        models[AgentRole.COACH.value] = coach_result.model
        versions[AgentRole.COACH.value] = coach_result.prompt_version
        is_fixture = is_fixture or coach_result.is_fixture
        coach = _parse_coach(coach_result, set(by_id))
        if coach is None:
            notes.append(_failure_note(AgentRole.COACH, coach_result))
        elif inp.guard_figures:
            coach, replaced = guard_coach(coach, inp)
            if replaced:
                notes.append(
                    f"The coach's text contained {replaced} figure(s) that are not in your answer, the "
                    f"question or your confirmed facts. Each was replaced with {PLACEHOLDER}."
                )
    return EvaluationOutcome(
        score,
        judgments,
        critical,
        coach,
        notes,
        is_fixture,
        models,
        versions,
        claims=claims,
        judges_asked=len(plan),
        judges_usable=usable,
        figures_replaced=replaced,
        quick=quick,
    )


def coach_call(
    inp: EvaluationInput,
    score: ScoreResult,
    judgments: dict[str, VerifiedJudgment],
    critical: list[VerifiedCriticalError],
    claims: list[VerifiedClaim] | None = None,
) -> AgentCall:
    names = {c.id: c.name for c in inp.rubric.criteria}
    payload = {
        "question": inp.question_text,
        "objectives": inp.objectives,
        "transcript_segments": _segments_payload(inp.segments),
        "judgments": [
            {
                "criterion_id": cid,
                "name": names.get(cid, cid),
                "status": j.judgment.status.value,
                "score": j.judgment.score,
                "rationale": j.rationale,
                "missing": j.missing,
                "action": j.action,
            }
            for cid, j in judgments.items()
        ],
        "critical_errors": [
            {"claim": c.claim, "explanation": c.explanation, "confirmed": c.error.grounded} for c in critical
        ],
        # Only claims a source or the answer key contradicts; never unverified ones.
        "contradicted_claims": [
            c.claim for c in (claims or []) if c.verdict == CONTRADICTED and c.basis is not None
        ],
        "overall": {
            "published": score.overall_published,
            "final_score": None if score.final_score is None else round(score.final_score, 1),
            "coverage": None if score.coverage is None else round(score.coverage, 2),
        },
        "confirmed_facts": [text for _, text in inp.confirmed_facts],
    }
    return AgentCall(
        role=AgentRole.COACH,
        system_prompt=prompts.COACH_PROMPT,
        user_payload=json.dumps(payload, ensure_ascii=False),
        schema=to_sdk_schema(CoachOutput),
        prompt_version=prompts.COACH_VERSION,
    )


def _parse_coach(result: AgentResult, criterion_ids: set[str]) -> CoachOutput | None:
    if not result.ok:
        return None
    try:
        raw = CoachOutput.model_validate(result.output)
    except ValidationError:
        return None
    return raw.model_copy(
        update={
            "strengths": [s for s in raw.strengths if s.criterion_id in criterion_ids][:3],
            "priorities": [p for p in raw.priorities if p.criterion_id in criterion_ids][:3],
            "stronger_answer_outline": raw.stronger_answer_outline[:6],
        }
    )


def allowed_figures(inp: EvaluationInput) -> set[str]:
    """Figures the user or the question actually gave."""
    parts = [inp.question_text, *inp.objectives, *(s.text for s in inp.segments)]
    parts += [text for _, text in inp.confirmed_facts]
    if inp.presentation:
        parts += [str(v) for v in _presentation_payload(inp.presentation).values() if v]
    return set().union(*(figures(p) for p in parts))


def guard_coach(coach: CoachOutput, inp: EvaluationInput) -> tuple[CoachOutput, int]:
    """Replace figures the user never gave in every piece of coach text."""
    allowed = allowed_figures(inp)
    total = 0

    def g(text: str) -> str:
        nonlocal total
        out, n = guard_figures(text, allowed)
        total += n
        return out

    guarded = coach.model_copy(
        update={
            "headline": g(coach.headline),
            "strengths": [s.model_copy(update={"text": g(s.text)}) for s in coach.strengths],
            "priorities": [
                p.model_copy(
                    update={
                        "issue": g(p.issue),
                        "why_it_matters": g(p.why_it_matters),
                        "next_step": g(p.next_step),
                    }
                )
                for p in coach.priorities
            ],
            "drill": coach.drill.model_copy(update={"instructions": g(coach.drill.instructions)}),
            "stronger_answer_outline": [g(line) for line in coach.stronger_answer_outline],
        }
    )
    return guarded, total
