"""Build the stored report for one evaluation run (spec 8). Pure.

The report is assembled by application code from verified judgments and the
deterministic score. Coach text is included as written but cannot alter any number.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from app.domain.evidence import VerifiedBasis, VerifiedEvidence
from app.knowledge.chunking import locator_label
from app.knowledge.retrieve import excerpt_json
from app.services.evaluation import EvaluationInput, EvaluationOutcome

# 2: claim_checks, sources, the source behind a critical error. 3: rubric.role_level. 4: quick
REPORT_SCHEMA = 4


def evidence_json(e: VerifiedEvidence, evidence_id: str | None = None) -> dict[str, Any]:
    data = asdict(e)
    data["id"] = evidence_id
    return data


def basis_json(b: VerifiedBasis | None) -> dict[str, Any] | None:
    """What a verdict rests on. A source basis links to the excerpt in the knowledge base."""
    if b is None:
        return None
    return {
        "kind": b.kind,
        "ref": b.ref,
        "quote": b.quote,
        "source_id": b.source_id,
        "chunk_id": b.chunk_id,
        "title": b.title,
        "category": b.category,
        "where": locator_label(b.locator or {}),
        "ordinal": (b.locator or {}).get("ordinal"),
    }


def build_report(
    inp: EvaluationInput,
    out: EvaluationOutcome,
    *,
    question_status: str | None,
    evidence_ids: dict[tuple[str, int], str],
) -> dict[str, Any]:
    s = out.score
    criteria: list[dict[str, Any]] = []
    defs = {c.id: c for c in inp.rubric.criteria}
    for oc in s.criteria:
        c = defs[oc.criterion_id]
        vj = out.judgments.get(oc.criterion_id)
        criteria.append(
            {
                "id": c.id,
                "name": c.name,
                "weight": c.weight,
                "judge": c.judge,
                "required": c.required,
                "applicable": oc.applicable,
                "status": oc.status.value if oc.status else "not_judged",
                "score": oc.score,
                "note": oc.note,
                "rationale": vj.rationale if vj else "",
                "missing": vj.missing if vj else [],
                "action": vj.action if vj else "",
                "evidence": [evidence_json(e, evidence_ids.get((c.id, i))) for i, e in enumerate(vj.evidence)]
                if vj
                else [],
                "rejected_evidence": vj.rejected_evidence if vj else 0,
                "score_rejected": bool(vj and vj.downgraded),
            }
        )
    return {
        "schema": REPORT_SCHEMA,
        "is_fixture": out.is_fixture,
        "input_mode": inp.input_mode.value,
        "rubric": {
            "id": inp.rubric.id,
            "version": inp.rubric.version,
            "status": inp.rubric.status,
            # The role level whose weights were used, or None for the rubric's own weights.
            "role_level": inp.role_level,
        },
        # The quick view of the same judgments, labelled like the rest of the report.
        "quick": {**out.quick, "is_fixture": out.is_fixture} if out.quick else None,
        "question": {
            "text": inp.question_text,
            "objectives": inp.objectives,
            "answer_key_status": question_status,
        },
        "score": {
            "published": s.overall_published,
            "final": s.final_score,
            "raw": s.raw_score,
            "coverage": s.coverage,
            "cap_applied": s.cap_applied,
            "cap_reason": s.cap_reason,
            "band": s.band,
            "readiness": s.readiness,
            "withheld_reasons": s.withheld_reasons,
            "assessed_count": s.assessed_count,
            "applicable_count": sum(1 for c in s.criteria if c.applicable),
        },
        "criteria": criteria,
        "critical_errors": [
            {
                "criterion_id": ce.error.criterion_id,
                "claim": ce.claim,
                "explanation": ce.explanation,
                "confirmed": ce.error.grounded,
                "provisional_reason": ce.provisional_reason,
                "answer_key_ref": ce.answer_key_ref,
                "evidence": evidence_json(ce.evidence),
                "source": basis_json(ce.source),
            }
            for ce in out.critical_errors
        ],
        "claim_checks": [
            {
                "claim": c.claim,
                "verdict": c.verdict,
                "judge_verdict": c.judge_verdict,
                "explanation": c.explanation,
                "downgraded_reason": c.downgraded_reason,
                "evidence": evidence_json(c.evidence),
                "basis": basis_json(c.basis),
            }
            for c in out.claims
        ],
        # The excerpts the domain judge was given (not their text: open the source to read it).
        "sources": [excerpt_json(e) for e in inp.sources],
        "coach": out.coach.model_dump() if out.coach else None,
        "notes": out.notes,
        "models": out.models,
        "prompt_versions": out.prompt_versions,
    }
