"""Evidence verification (spec 6.1, 7.3). Pure functions, no I/O.

A judge's evidence is accepted only if the application can find it: a transcript
quote must appear verbatim (ignoring case, punctuation and spacing) inside a single
segment, and a metric reference must name a metric that has a value. A scored
criterion with no verified evidence is downgraded to insufficient evidence; the
model's score is discarded, not trusted.

The same holds for sources: a judge may cite a source only by quoting an excerpt the
application supplied, and the quote must be found in that excerpt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.agents.schemas.judge import CriterionJudgmentOut, CriticalErrorOut, EvidenceRef
from app.audio.transcript import Segment
from app.domain.scoring import CriterionJudgment, CriterionStatus, CriticalError
from app.rubrics.registry import Criterion

MIN_QUOTE_TOKENS = 3
MAX_QUOTE_CHARS = 600
MIN_SOURCE_QUOTE_TOKENS = 4
AUTHORITATIVE = "authoritative"


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


@dataclass(frozen=True)
class VerifiedEvidence:
    kind: str  # transcript | metric
    segment_id: str | None = None
    quote: str | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    edited: bool = False  # quote is from user-edited text; timing is segment-level
    metric_id: str | None = None
    metric_value: float | int | None = None
    relocated: bool = False  # judge cited the wrong segment id; quote found elsewhere


def _find(haystack: list[str], needle: list[str]) -> int | None:
    n = len(needle)
    for i in range(len(haystack) - n + 1):
        if haystack[i : i + n] == needle:
            return i
    return None


def _locate(segment: Segment, needle: list[str]) -> VerifiedEvidence | None:
    seg_tokens = tokens(segment.text)
    at = _find(seg_tokens, needle)
    if at is None:
        return None
    start_ms, end_ms = segment.start_ms, segment.end_ms
    if not segment.edited and segment.words:
        flat: list[tuple[str, int]] = [(t, wi) for wi, w in enumerate(segment.words) for t in tokens(w.text)]
        w_at = _find([t for t, _ in flat], needle)
        if w_at is not None:
            first = segment.words[flat[w_at][1]]
            last = segment.words[flat[w_at + len(needle) - 1][1]]
            if first.start_ms is not None and last.end_ms is not None:
                start_ms, end_ms = first.start_ms, last.end_ms
    return VerifiedEvidence(
        kind="transcript",
        segment_id=segment.id,
        start_ms=start_ms,
        end_ms=end_ms,
        edited=segment.edited,
    )


def verify_quote(
    segments: list[Segment], segment_id: str | None, quote: str | None
) -> VerifiedEvidence | None:
    if not quote or len(quote) > MAX_QUOTE_CHARS:
        return None
    needle = tokens(quote)
    by_id = {s.id: s for s in segments}
    cited = by_id.get(segment_id) if segment_id else None
    # A very short quote is accepted only when it is the entire cited segment.
    if len(needle) < MIN_QUOTE_TOKENS and not (cited and needle and tokens(cited.text) == needle):
        return None
    clean = re.sub(r"\s+", " ", quote).strip()
    if cited is not None:
        hit = _locate(cited, needle)
        if hit is not None:
            return _with_quote(hit, clean)
    for seg in segments:
        if seg is cited:
            continue
        hit = _locate(seg, needle)
        if hit is not None:
            return _with_quote(hit, clean, relocated=True)
    return None


def _with_quote(e: VerifiedEvidence, quote: str, relocated: bool = False) -> VerifiedEvidence:
    return VerifiedEvidence(
        kind=e.kind,
        segment_id=e.segment_id,
        quote=quote,
        start_ms=e.start_ms,
        end_ms=e.end_ms,
        edited=e.edited,
        relocated=relocated,
    )


def verify_metric(metrics: dict[str, Any], metric_id: str | None) -> VerifiedEvidence | None:
    if not metric_id:
        return None
    m = metrics.get(metric_id)
    if not isinstance(m, dict) or m.get("value") is None:
        return None
    return VerifiedEvidence(kind="metric", metric_id=metric_id, metric_value=m["value"])


def verify_ref(
    ref: EvidenceRef, criterion: Criterion, segments: list[Segment], metrics: dict[str, Any]
) -> VerifiedEvidence | None:
    if ref.kind not in criterion.evidence:
        return None  # the rubric does not accept this kind of evidence for the criterion
    if ref.kind == "transcript":
        return verify_quote(segments, ref.segment_id, ref.quote)
    return verify_metric(metrics, ref.metric_id)


@dataclass
class VerifiedJudgment:
    judgment: CriterionJudgment
    rationale: str
    missing: list[str]
    action: str
    evidence: list[VerifiedEvidence] = field(default_factory=list)
    rejected_evidence: int = 0
    downgraded: bool = False  # the model gave a score we refused to accept


def verify_judgment(
    out: CriterionJudgmentOut,
    criterion: Criterion,
    segments: list[Segment],
    metrics: dict[str, Any],
) -> VerifiedJudgment:
    verified: list[VerifiedEvidence] = []
    rejected = 0
    for ref in out.evidence:
        hit = verify_ref(ref, criterion, segments, metrics)
        if hit is None:
            rejected += 1
        elif hit not in verified:
            verified.append(hit)
    downgraded = False
    if out.status == "scored":
        if out.score is None:
            judgment = CriterionJudgment(
                out.criterion_id, CriterionStatus.INSUFFICIENT_EVIDENCE, None, "judge returned no score"
            )
            downgraded = True
        elif not verified:
            judgment = CriterionJudgment(
                out.criterion_id,
                CriterionStatus.INSUFFICIENT_EVIDENCE,
                None,
                "the judge's evidence could not be verified, so its score was not accepted",
            )
            downgraded = True
        else:
            judgment = CriterionJudgment(out.criterion_id, CriterionStatus.SCORED, out.score)
    elif out.status == "inapplicable":
        judgment = CriterionJudgment(out.criterion_id, CriterionStatus.INAPPLICABLE, None, "inapplicable")
    else:
        judgment = CriterionJudgment(
            out.criterion_id, CriterionStatus.INSUFFICIENT_EVIDENCE, None, "not enough evidence in the answer"
        )
    return VerifiedJudgment(
        judgment=judgment,
        rationale=out.rationale,
        missing=list(out.missing),
        action=out.action,
        evidence=verified,
        rejected_evidence=rejected,
        downgraded=downgraded,
    )


@dataclass(frozen=True)
class SourceExcerpt:
    """A bounded piece of an approved source that was supplied to a judge."""

    ref: str  # the short id the judge sees: S1, S2, ...
    chunk_id: str
    source_id: str
    title: str
    category: str  # authoritative | user_notes
    text: str
    locator: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VerifiedBasis:
    """What a verdict rests on, after the application has checked that it exists."""

    kind: str  # source | answer_key
    ref: str  # excerpt ref (S1) or answer-key entry id (kp1)
    quote: str | None = None
    source_id: str | None = None
    chunk_id: str | None = None
    title: str | None = None
    category: str | None = None
    locator: dict[str, Any] | None = None

    @property
    def authoritative(self) -> bool:
        return self.kind == "source" and self.category == AUTHORITATIVE


def verify_source_quote(
    excerpts: list[SourceExcerpt], ref: str | None, quote: str | None
) -> VerifiedBasis | None:
    """The quote must appear verbatim in the excerpt the judge names. No relocation:
    a quote found in a different excerpt is a different source."""
    if not ref or not quote or len(quote) > MAX_QUOTE_CHARS:
        return None
    excerpt = next((e for e in excerpts if e.ref == ref), None)
    needle = tokens(quote)
    if excerpt is None or len(needle) < MIN_SOURCE_QUOTE_TOKENS:
        return None
    if _find(tokens(excerpt.text), needle) is None:
        return None
    return VerifiedBasis(
        kind="source",
        ref=excerpt.ref,
        quote=re.sub(r"\s+", " ", quote).strip(),
        source_id=excerpt.source_id,
        chunk_id=excerpt.chunk_id,
        title=excerpt.title,
        category=excerpt.category,
        locator=dict(excerpt.locator),
    )


@dataclass(frozen=True)
class VerifiedCriticalError:
    error: CriticalError
    claim: str
    explanation: str
    evidence: VerifiedEvidence
    answer_key_ref: str | None
    provisional_reason: str | None
    source: VerifiedBasis | None = None


def verify_critical_error(
    out: CriticalErrorOut,
    criterion: Criterion | None,
    segments: list[Segment],
    *,
    answer_key_ids: set[str],
    key_verified: bool,
    excerpts: list[SourceExcerpt] | None = None,
) -> VerifiedCriticalError | None:
    """None when the quoted claim is not in the transcript (the error is dropped).

    An error is confirmed (and may cap the score) only when it is tied to a reviewed
    answer key or to a verified quote from a source the user marked authoritative.
    Anything else is provisional: shown for review, never a cap.
    """
    if criterion is None:
        return None
    hit = verify_quote(segments, out.segment_id, out.quote)
    if hit is None:
        return None
    ref = out.answer_key_ref if out.answer_key_ref in answer_key_ids else None
    source = verify_source_quote(excerpts or [], out.source_ref, out.source_quote)
    reason: str | None = None
    if not criterion.critical_error_capable:
        reason = "this criterion cannot raise a critical error"
    elif source is not None and source.authoritative:
        reason = None
    elif ref is not None and key_verified:
        reason = None
    elif ref is not None:
        reason = "the answer key for this question has not been reviewed yet"
    elif source is not None:
        reason = "the source it cites is your own notes, not one you marked authoritative"
    else:
        reason = "not tied to the question's answer key or to one of your sources"
    return VerifiedCriticalError(
        error=CriticalError(out.criterion_id, out.claim, grounded=reason is None),
        claim=out.claim,
        explanation=out.explanation,
        evidence=hit,
        answer_key_ref=ref,
        provisional_reason=reason,
        source=source,
    )
