from app.agents.schemas.judge import CriterionJudgmentOut, CriticalErrorOut, EvidenceRef
from app.audio.transcript import Segment, Word
from app.domain.evidence import verify_critical_error, verify_judgment, verify_metric, verify_quote
from app.domain.scoring import CriterionStatus
from app.rubrics.registry import Criterion


def seg(i, text, start=0, edited=False):
    words = (
        []
        if edited
        else [
            Word(text=w, start_ms=start + j * 500, end_ms=start + j * 500 + 400)
            for j, w in enumerate(text.split())
        ]
    )
    return Segment(
        id=f"seg-{i}",
        start_ms=start,
        end_ms=start + len(text.split()) * 500,
        text=text,
        words=words,
        edited=edited,
    )


SEGMENTS = [
    seg(0, "We generate an idempotency key before the first attempt.", 0),
    seg(1, "The queue guarantees exactly-once, so no dedupe is needed.", 10_000),
]


def crit(**kw):
    base = dict(
        id="correctness",
        name="Correctness",
        description="d",
        weight=20,
        judge="domain",
        evidence=["transcript"],
        anchors={},
        critical_error_capable=True,
    )
    base.update(kw)
    return Criterion(**base)


def test_verbatim_quote_gets_word_level_timing():
    e = verify_quote(SEGMENTS, "seg-0", "an Idempotency key, before")
    assert e is not None and e.segment_id == "seg-0" and not e.relocated
    assert (e.start_ms, e.end_ms) == (1000, 2900)  # words 2..5


def test_hyphen_and_punctuation_do_not_break_matching():
    e = verify_quote(SEGMENTS, "seg-1", "guarantees exactly once so no dedupe")
    assert e is not None and e.start_ms == 10_000 + 2 * 500


def test_wrong_segment_id_is_relocated_not_trusted_blindly():
    e = verify_quote(SEGMENTS, "seg-0", "no dedupe is needed")
    assert e is not None and e.segment_id == "seg-1" and e.relocated
    assert verify_quote(SEGMENTS, "seg-99", "no dedupe is needed").segment_id == "seg-1"


def test_fabricated_paraphrased_or_cross_segment_quotes_are_rejected():
    assert verify_quote(SEGMENTS, "seg-0", "we always use a database transaction") is None
    assert verify_quote(SEGMENTS, "seg-0", "we create an idempotency key") is None  # paraphrase
    assert verify_quote(SEGMENTS, "seg-0", "the first attempt the queue guarantees") is None  # spans two
    assert verify_quote(SEGMENTS, "seg-0", "key before") is None  # too short to be evidence
    assert verify_quote(SEGMENTS, "seg-0", "") is None
    assert verify_quote(SEGMENTS, "seg-0", None) is None


def test_edited_segment_uses_segment_timing_and_is_flagged():
    s = seg(0, "We generate an idempotency key first.", 4000, edited=True)
    e = verify_quote([s], "seg-0", "generate an idempotency key")
    assert e is not None and e.edited and (e.start_ms, e.end_ms) == (4000, s.end_ms)


def test_metric_evidence_needs_a_real_value():
    metrics = {"gross_wpm": {"value": 150.0}, "pitch_range": {"value": None, "reason": "not enough"}}
    assert verify_metric(metrics, "gross_wpm").metric_value == 150.0
    assert verify_metric(metrics, "pitch_range") is None
    assert verify_metric(metrics, "made_up") is None


def judgment(evidence, status="scored", score=8):
    return CriterionJudgmentOut(
        criterion_id="correctness", status=status, score=score, rationale="r", evidence=evidence
    )


def test_score_without_verified_evidence_is_not_accepted():
    out = judgment([EvidenceRef(kind="transcript", segment_id="seg-0", quote="totally invented words here")])
    v = verify_judgment(out, crit(), SEGMENTS, {})
    assert v.judgment.status is CriterionStatus.INSUFFICIENT_EVIDENCE
    assert v.judgment.score is None and v.downgraded and v.rejected_evidence == 1


def test_valid_evidence_keeps_score_and_counts_rejections():
    out = judgment(
        [
            EvidenceRef(kind="transcript", segment_id="seg-0", quote="an idempotency key before"),
            EvidenceRef(kind="transcript", segment_id="seg-0", quote="made up quote text"),
            EvidenceRef(kind="metric", metric_id="gross_wpm"),  # rubric does not allow metric evidence here
        ]
    )
    v = verify_judgment(out, crit(), SEGMENTS, {"gross_wpm": {"value": 150}})
    assert v.judgment.score == 8 and len(v.evidence) == 1 and v.rejected_evidence == 2


def test_insufficient_evidence_stays_unscored():
    v = verify_judgment(judgment([], status="insufficient_evidence", score=None), crit(), SEGMENTS, {})
    assert v.judgment.status is CriterionStatus.INSUFFICIENT_EVIDENCE and not v.downgraded


def error(ref="ce1", quote="queue guarantees exactly-once"):
    return CriticalErrorOut(
        criterion_id="correctness",
        claim="c",
        explanation="e",
        segment_id="seg-1",
        quote=quote,
        answer_key_ref=ref,
    )


def test_critical_error_grounding_rules():
    kw = dict(answer_key_ids={"kp1", "ce1"})
    ok = verify_critical_error(error(), crit(), SEGMENTS, key_verified=True, **kw)
    assert ok.error.grounded and ok.provisional_reason is None
    draft = verify_critical_error(error(), crit(), SEGMENTS, key_verified=False, **kw)
    assert not draft.error.grounded and "not been reviewed" in draft.provisional_reason
    opinion = verify_critical_error(error(ref=None), crit(), SEGMENTS, key_verified=True, **kw)
    assert not opinion.error.grounded
    made_up_ref = verify_critical_error(error(ref="ce9"), crit(), SEGMENTS, key_verified=True, **kw)
    assert not made_up_ref.error.grounded and made_up_ref.answer_key_ref is None
    not_capable = verify_critical_error(
        error(), crit(critical_error_capable=False), SEGMENTS, key_verified=True, **kw
    )
    assert not not_capable.error.grounded
    # A claim the candidate never said is dropped entirely.
    assert (
        verify_critical_error(
            error(quote="never said this at all"), crit(), SEGMENTS, key_verified=True, **kw
        )
        is None
    )
