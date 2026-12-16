"""Claim checks (spec 7.3). Pure functions, no I/O.

A judge may say a factual claim in the answer is supported or contradicted only on a
basis the application can find: a verbatim quote from a source excerpt it was given,
or an entry of the question's answer key. Anything else is recorded as unverified.
An empty retrieval can therefore never make a claim "wrong".
"""

from __future__ import annotations

from dataclasses import dataclass

from app.agents.schemas.judge import ClaimCheckOut
from app.audio.transcript import Segment
from app.domain.evidence import (
    SourceExcerpt,
    VerifiedBasis,
    VerifiedEvidence,
    verify_quote,
    verify_source_quote,
)
from app.questions import AnswerKey

MAX_CLAIMS = 8
SUPPORTED, CONTRADICTED, UNVERIFIED = "supported", "contradicted", "unverified"
NO_BASIS = "the judge cited nothing the application could find, so the claim stays unverified"


@dataclass(frozen=True)
class VerifiedClaim:
    claim: str
    verdict: str  # what the application accepted
    judge_verdict: str  # what the judge said
    explanation: str
    evidence: VerifiedEvidence  # where the claim is in the transcript
    basis: VerifiedBasis | None
    downgraded_reason: str | None = None


def _key_basis(key: AnswerKey | None, ref: str | None, verdict: str) -> VerifiedBasis | None:
    if key is None or not ref:
        return None
    if verdict == SUPPORTED:
        allowed = {e.id for e in (*key.key_points, *key.acceptable_alternatives)}
    else:
        allowed = key.error_refs()
    return VerifiedBasis(kind="answer_key", ref=ref) if ref in allowed else None


def verify_claim(
    out: ClaimCheckOut,
    segments: list[Segment],
    excerpts: list[SourceExcerpt],
    key: AnswerKey | None,
) -> VerifiedClaim | None:
    """None when the quoted claim is not in the transcript (the check is dropped)."""
    hit = verify_quote(segments, out.segment_id, out.quote)
    if hit is None:
        return None
    if out.verdict == UNVERIFIED:
        return VerifiedClaim(out.claim, UNVERIFIED, UNVERIFIED, out.explanation, hit, None)
    basis = verify_source_quote(excerpts, out.source_ref, out.source_quote) or _key_basis(
        key, out.answer_key_ref, out.verdict
    )
    if basis is None:
        return VerifiedClaim(out.claim, UNVERIFIED, out.verdict, out.explanation, hit, None, NO_BASIS)
    return VerifiedClaim(out.claim, out.verdict, out.verdict, out.explanation, hit, basis)


def verify_claims(
    outs: list[ClaimCheckOut],
    segments: list[Segment],
    excerpts: list[SourceExcerpt],
    key: AnswerKey | None,
) -> tuple[list[VerifiedClaim], int]:
    """Verified claims (at most ``MAX_CLAIMS``, one per quoted span) and how many were dropped."""
    kept: list[VerifiedClaim] = []
    dropped = 0
    seen: set[tuple[str | None, str | None]] = set()
    for out in outs[:MAX_CLAIMS]:
        checked = verify_claim(out, segments, excerpts, key)
        if checked is None:
            dropped += 1
            continue
        where = (checked.evidence.segment_id, checked.evidence.quote)
        if where not in seen:
            seen.add(where)
            kept.append(checked)
    return kept, dropped
