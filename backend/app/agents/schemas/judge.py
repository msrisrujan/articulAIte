"""Judge contract (spec 6.1, 7.3). Judges return criterion judgments and evidence
references only. They never compute coverage, totals, caps or bands."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.agents.schemas.base import StrictModel


class EvidenceRef(StrictModel):
    """Either a verbatim transcript quote with its segment id, or a metric id."""

    kind: Literal["transcript", "metric"]
    segment_id: str | None = None
    quote: str | None = None
    metric_id: str | None = None


class CriterionJudgmentOut(StrictModel):
    criterion_id: str
    status: Literal["scored", "insufficient_evidence", "inapplicable"]
    score: int | None = Field(default=None, ge=0, le=10)
    rationale: str
    evidence: list[EvidenceRef] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    action: str = ""


class CriticalErrorOut(StrictModel):
    """A material false technical claim in the answer."""

    criterion_id: str
    claim: str
    explanation: str
    segment_id: str
    quote: str
    # Id of the answer-key entry this contradicts; null when it is the judge's own view.
    answer_key_ref: str | None = None
    # Or the supplied source excerpt that contradicts it, with a verbatim quote from it.
    source_ref: str | None = None
    source_quote: str | None = None


class ClaimCheckOut(StrictModel):
    """One factual claim from the answer, checked against what the judge was given.

    ``supported`` and ``contradicted`` need a basis the application can find: a verbatim
    quote from a supplied source excerpt, or an answer-key entry. Without one the
    application records the claim as ``unverified``.
    """

    claim: str
    segment_id: str
    quote: str
    verdict: Literal["supported", "contradicted", "unverified"]
    source_ref: str | None = None
    source_quote: str | None = None
    answer_key_ref: str | None = None
    explanation: str = ""


class JudgeOutput(StrictModel):
    criteria: list[CriterionJudgmentOut]
    critical_errors: list[CriticalErrorOut] = Field(default_factory=list)
    claim_checks: list[ClaimCheckOut] = Field(default_factory=list)
