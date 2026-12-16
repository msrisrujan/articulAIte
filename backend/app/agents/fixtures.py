"""Deterministic sample responses for mock mode (no model calls).

They let the whole practice loop run on a fresh checkout with no sign-in. Results
are labelled ``is_fixture=True`` by the mock gateway and the report says so; they
are sample data, not an assessment of the answer.
"""

from __future__ import annotations

import json
from typing import Any

from app.agents.gateway.base import AgentCall
from app.agents.gateway.mock import Fixture
from app.settings import AgentRole

SAMPLE = "Sample data (mock mode): "
_DELIVERY_METRICS = ("gross_wpm", "pause_ratio", "filler_rate", "pitch_range")


def _payload(call: AgentCall) -> dict[str, Any]:
    try:
        data = json.loads(call.user_payload)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _quotes(segments: list[dict[str, Any]]) -> list[tuple[str, str]]:
    out = []
    for seg in segments:
        words = str(seg.get("text", "")).split()
        if len(words) >= 3:
            out.append((str(seg.get("id")), " ".join(words[:8])))
    return out


def judge_fixture(call: AgentCall) -> dict[str, Any]:
    data = _payload(call)
    quotes = _quotes(data.get("transcript_segments", []))
    metrics = data.get("metrics") or {}
    criteria = []
    for i, c in enumerate(data.get("criteria", [])):
        kinds = c.get("evidence_kinds", [])
        evidence: list[dict[str, Any]] = []
        if "metric" in kinds and "transcript" not in kinds:
            evidence = [
                {"kind": "metric", "metric_id": m}
                for m in _DELIVERY_METRICS
                if isinstance(metrics.get(m), dict) and metrics[m].get("value") is not None
            ][:2]
        elif quotes:
            seg_id, quote = quotes[i % len(quotes)]
            evidence = [{"kind": "transcript", "segment_id": seg_id, "quote": quote}]
        if evidence:
            criteria.append(
                {
                    "criterion_id": c["id"],
                    "status": "scored",
                    "score": 6,
                    "rationale": SAMPLE + "this is a placeholder judgment, not a real assessment.",
                    "evidence": evidence,
                    "missing": [],
                    "action": SAMPLE + "sign in and switch to SDK mode for real feedback.",
                }
            )
        else:
            criteria.append(
                {
                    "criterion_id": c["id"],
                    "status": "insufficient_evidence",
                    "score": None,
                    "rationale": SAMPLE + "nothing to quote for this criterion.",
                    "evidence": [],
                    "missing": [],
                    "action": "",
                }
            )
    return {"criteria": criteria, "critical_errors": [], "claim_checks": _claim_fixture(data, quotes)}


def _claim_fixture(data: dict[str, Any], quotes: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """Sample claim checks for the domain judge: one that cites the first supplied source
    excerpt (when there is one) and one left unverified. Other judges return none."""
    if "sources" not in data or not quotes:
        return []
    checks: list[dict[str, Any]] = []
    sources = [s for s in data.get("sources") or [] if len(str(s.get("text", "")).split()) >= 4]
    if sources:
        seg_id, quote = quotes[0]
        checks.append(
            {
                "claim": SAMPLE + "placeholder claim, matched to your source to show the link.",
                "segment_id": seg_id,
                "quote": quote,
                "verdict": "supported",
                "source_ref": sources[0]["ref"],
                "source_quote": " ".join(str(sources[0]["text"]).split()[:8]),
                "answer_key_ref": None,
                "explanation": SAMPLE + "no model compared the claim with the source.",
            }
        )
    seg_id, quote = quotes[-1]
    if not checks or (seg_id, quote) != quotes[0]:
        checks.append(
            {
                "claim": SAMPLE + "placeholder claim that nothing settles.",
                "segment_id": seg_id,
                "quote": quote,
                "verdict": "unverified",
                "source_ref": None,
                "source_quote": None,
                "answer_key_ref": None,
                "explanation": SAMPLE + "no source or answer-key entry covers it.",
            }
        )
    return checks


def coach_fixture(call: AgentCall) -> dict[str, Any]:
    data = _payload(call)
    scored = [j["criterion_id"] for j in data.get("judgments", []) if j.get("score") is not None]
    first = scored[0] if scored else "structure"
    return {
        "headline": SAMPLE + "the practice loop ran end to end without calling a model.",
        "strengths": [{"criterion_id": first, "text": SAMPLE + "placeholder strength."}] if scored else [],
        "priorities": (
            [
                {
                    "criterion_id": first,
                    "issue": SAMPLE + "placeholder priority.",
                    "why_it_matters": "Real coaching needs a real judgment.",
                    "next_step": "Run `make signin`, set ARTICULAITE_GATEWAY_MODE=sdk and try again.",
                }
            ]
            if scored
            else []
        ),
        "drill": {
            "title": "Sample drill",
            "instructions": SAMPLE + "answer the same question again in 90 seconds.",
            "minutes": 2,
        },
        "stronger_answer_outline": [SAMPLE + "outline appears here with a real model."],
    }


def interviewer_fixture(call: AgentCall) -> dict[str, Any]:
    data = _payload(call)
    competency = data.get("competency")
    if isinstance(competency, dict):  # an opening question for an interview-plan slot
        name = str(competency.get("name", "this area")).lower()
        return {
            "question": SAMPLE
            + f"tell me about a decision you made involving {name}, and how it turned out.",
            "objectives": [
                "Describe the situation and the decision",
                "Say what happened and what you learned",
            ],
        }
    return {
        "question": SAMPLE + "what would you check first if that approach failed in production, and why?",
        "objectives": ["Name the first signal you would look at", "Explain the reasoning"],
    }


def planner_fixture(call: AgentCall) -> dict[str, Any]:
    """Mock mode maps nothing: the application falls back to its own keyword mapping."""
    return {"items": []}


def default_fixtures() -> dict[AgentRole, Fixture]:
    return {
        AgentRole.ARTICULATION_JUDGE: judge_fixture,
        AgentRole.DOMAIN_JUDGE: judge_fixture,
        AgentRole.PRESENTATION_JUDGE: judge_fixture,
        AgentRole.COACH: coach_fixture,
        AgentRole.INTERVIEWER: interviewer_fixture,
        AgentRole.SESSION_PLANNER: planner_fixture,
    }
