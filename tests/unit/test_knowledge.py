"""Document extraction, chunking, search terms and claim verification (milestone 2b)."""

import pytest
from knowledge_support import docx_bytes, pdf_bytes, zip_bytes

from app.agents.schemas.judge import ClaimCheckOut, CriticalErrorOut
from app.audio.transcript import Segment
from app.domain.claims import NO_BASIS, verify_claim, verify_claims
from app.domain.evidence import SourceExcerpt, verify_critical_error, verify_source_quote
from app.knowledge import index
from app.knowledge.chunking import MAX_CHARS, chunk_blocks, locator_label
from app.knowledge.extract import (
    MAX_PDF_PAGES,
    MAX_UPLOAD_BYTES,
    Block,
    ExtractError,
    extract,
)
from app.questions import AnswerKey, KeyEntry
from app.rubrics.registry import Criterion

MD = b"""# Retries

At-least-once delivery means a message can arrive more than once.

## Idempotency

Consumers must be idempotent: use a key and a unique constraint.
"""


def fail(data: bytes, name: str) -> ExtractError:
    with pytest.raises(ExtractError) as err:
        extract(data, name)
    return err.value


# --- Extraction -------------------------------------------------------------------------------


def test_markdown_keeps_the_heading_each_paragraph_sits_under():
    out = extract(MD, "notes.md")
    assert out.kind == "md"
    assert [(b.heading, b.text[:12]) for b in out.blocks] == [
        ("Retries", "At-least-onc"),
        ("Idempotency", "Consumers mu"),
    ]
    plain = extract(MD, "notes.txt")
    assert plain.kind == "txt" and plain.blocks[0].heading is None and plain.blocks[0].text == "# Retries"


def test_text_must_be_text():
    assert fail(b"\x00\x01\x02binary", "notes.txt").code == "invalid_document"
    assert fail(b"latin-1 caf\xe9 and \xc3\x28 are not utf8", "notes.txt").code == "invalid_document"
    assert fail(b"\xff\xfe\x00", "notes.txt").code == "invalid_document"  # truncated UTF-16
    assert fail(b"", "notes.txt").code == "empty_file"
    assert extract("café – résumé".encode("utf-16"), "a.txt").blocks[0].text.startswith("café")
    assert "\x07" not in extract(b"bell\x07 removed", "a.txt").blocks[0].text


def test_type_comes_from_the_content_not_the_name():
    assert fail(b"just text", "paper.pdf").code == "invalid_document"
    assert fail(b"just text", "paper.docx").code == "invalid_document"
    assert fail(pdf_bytes(["hello world from a pdf file"]), "notes.txt").code == "invalid_document"
    assert fail(b"MZ\x90\x00", "tool.exe").status == 415
    assert fail(b"anything", "slides.pptx").code == "unsupported_type"
    assert fail(zip_bytes({"a.txt": b"x"}), "archive.zip").code == "unsupported_type"
    big = fail(b"a" * (MAX_UPLOAD_BYTES + 1), "big.txt")
    assert big.code == "too_large" and big.status == 413


def test_docx_text_headings_and_refusals():
    doc = docx_bytes(
        [
            ("Delivery guarantees", "Heading1"),
            ("A queue that is at-least-once can deliver a message twice.", None),
            ("Exactly once", "Heading2"),
            ("Exactly-once processing needs idempotent consumers.", None),
        ]
    )
    out = extract(doc, "Guide.DOCX")
    assert out.kind == "docx"
    assert [(b.heading, b.text[:10]) for b in out.blocks] == [
        ("Delivery guarantees", "A queue th"),
        ("Exactly once", "Exactly-on"),
    ]
    macro = docx_bytes([("text here for the document", None)], extra={"word/vbaProject.bin": b"x"})
    assert fail(macro, "m.docx").code == "macros_not_allowed"
    assert fail(zip_bytes({"other.xml": b"<a/>"}), "x.docx").code == "invalid_document"
    assert fail(b"PK\x03\x04 not really a zip", "x.docx").code == "invalid_document"


def test_docx_with_entities_or_an_archive_bomb_is_refused():
    entity = (
        b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
        b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b"<w:body><w:p><w:r><w:t>&b;</w:t></w:r></w:p></w:body></w:document>"
    )
    assert fail(zip_bytes({"word/document.xml": entity}), "e.docx").code == "invalid_document"
    external = entity.replace(b'<!ENTITY a "aaaaaaaaaa">', b'<!ENTITY a SYSTEM "file:///etc/passwd">')
    assert fail(zip_bytes({"word/document.xml": external}), "e.docx").code == "invalid_document"
    bomb = zip_bytes({"word/document.xml": b"<a/>", "word/media/big.bin": b"0" * (61 * 1024 * 1024)})
    assert len(bomb) < MAX_UPLOAD_BYTES  # it compresses to almost nothing
    refused = fail(bomb, "bomb.docx")
    assert refused.code == "too_large" and refused.status == 413
    many = zip_bytes({f"f{i}.xml": b"" for i in range(2001)} | {"word/document.xml": b"<a/>"})
    assert fail(many, "many.docx").code == "too_large"


def test_pdf_text_by_page_and_scanned_or_broken_files():
    out = extract(pdf_bytes(["Delta tables keep a transaction log.", "Vacuum removes old files."]), "d.pdf")
    assert out.kind == "pdf"
    assert [(b.page, b.text) for b in out.blocks] == [
        (1, "Delta tables keep a transaction log."),
        (2, "Vacuum removes old files."),
    ]
    scanned = extract(pdf_bytes(["", ""]), "scan.pdf")
    assert scanned.blocks == [] and "OCR" in scanned.notes[0]
    assert fail(b"%PDF-1.4\nthis is not a real pdf", "broken.pdf").code == "invalid_document"
    long = extract(pdf_bytes(["page text number one"] * (MAX_PDF_PAGES + 2)), "long.pdf")
    assert max(b.page for b in long.blocks) == MAX_PDF_PAGES and "first" in long.notes[0]


# --- Chunking and search terms ------------------------------------------------------------------


def test_chunks_never_cross_a_page_or_heading_and_keep_offsets():
    blocks = [
        Block("alpha " * 100, page=1),
        Block("beta " * 100, page=1),
        Block("gamma " * 50, page=2),
        Block("delta. " * 400, page=3, heading=None),
    ]
    chunks = chunk_blocks(blocks)
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    assert all(len(c.text) <= MAX_CHARS for c in chunks)
    assert {c.page for c in chunks} == {1, 2, 3}
    assert all("gamma" not in c.text for c in chunks if c.page != 2)
    assert all(a.end <= b.start for a, b in zip(chunks, chunks[1:]))
    by_heading = chunk_blocks([Block("one two three", heading="A"), Block("four five six", heading="B")])
    assert [(c.heading, c.text) for c in by_heading] == [("A", "one two three"), ("B", "four five six")]
    assert locator_label({"page": 3, "heading": "Retries"}) == "page 3, under “Retries”"
    assert locator_label({"page": None, "heading": None}) == ""
    assert chunk_blocks([]) == []


def test_search_terms_are_sanitized_and_never_query_syntax():
    assert index.terms('How do you make "retries" safe? NEAR(drop table) retries*') == [
        "retries",
        "safe",
        "near",
        "drop",
        "table",
    ]
    assert index.match_query(["retries", "safe"]) == '"retries" OR "safe"'
    assert index.match_query(["retries", "safe"], every=True) == '"retries" AND "safe"'
    assert index.match_query(['x" OR 1', "ok"]) == '"ok"'
    assert index.match_query([]) is None and index.terms("the and of 12 a") == []


# --- Claim verification ---------------------------------------------------------------------------

SEGMENTS = [
    Segment(id="seg-0", start_ms=None, end_ms=None, text="The queue guarantees exactly once delivery."),
    Segment(id="seg-1", start_ms=None, end_ms=None, text="We store the key under a unique constraint."),
]
DOCS = SourceExcerpt(
    ref="S1",
    chunk_id="c1",
    source_id="src-docs",
    title="Queue documentation",
    category="authoritative",
    text="Standard queues provide at-least-once delivery, so a message can be delivered more than once.",
    locator={"page": 4},
)
NOTES = SourceExcerpt(
    ref="S2",
    chunk_id="c2",
    source_id="src-notes",
    title="My notes",
    category="user_notes",
    text="I think the queue is at-least-once delivery, need to double check this.",
)
KEY = AnswerKey(
    key_points=[KeyEntry(id="kp1", text="Use an idempotency key")],
    acceptable_alternatives=[KeyEntry(id="aa1", text="Transactional outbox")],
    common_errors=[KeyEntry(id="ce1", text="Claiming the queue is exactly-once")],
)


def claim(verdict, **kw):
    base = {
        "claim": "The queue is exactly-once",
        "segment_id": "seg-0",
        "quote": "guarantees exactly once delivery",
    }
    return ClaimCheckOut(verdict=verdict, **{**base, **kw})


def test_a_verdict_needs_a_basis_the_application_can_find():
    ok = verify_claim(
        claim("contradicted", source_ref="S1", source_quote="provide at-least-once delivery"),
        SEGMENTS,
        [DOCS, NOTES],
        KEY,
    )
    assert (
        ok.verdict == "contradicted" and ok.basis.source_id == "src-docs" and ok.basis.locator == {"page": 4}
    )
    assert ok.basis.authoritative and ok.downgraded_reason is None

    # The quote exists, but in a different excerpt than the one named: not accepted.
    wrong_ref = verify_claim(
        claim("contradicted", source_ref="S2", source_quote="so a message can be delivered more than once"),
        SEGMENTS,
        [DOCS, NOTES],
        KEY,
    )
    assert wrong_ref.verdict == "unverified" and wrong_ref.judge_verdict == "contradicted"
    assert wrong_ref.basis is None and wrong_ref.downgraded_reason == NO_BASIS

    for bad in (
        claim("contradicted"),  # general knowledge only
        claim("contradicted", source_ref="S9", source_quote="provide at-least-once delivery"),
        claim("contradicted", source_ref="S1", source_quote="queues are always exactly once delivery"),
        claim("contradicted", source_ref="S1", source_quote="at-least-once"),  # too short to be a quote
        claim("supported", answer_key_ref="ce1"),  # a known error cannot support a claim
        claim("contradicted", answer_key_ref="aa1"),  # an acceptable alternative cannot contradict
        claim("supported", answer_key_ref="zz9"),
    ):
        checked = verify_claim(bad, SEGMENTS, [DOCS, NOTES], KEY)
        assert checked.verdict == "unverified" and checked.basis is None, bad

    by_key = verify_claim(claim("contradicted", answer_key_ref="ce1"), SEGMENTS, [], KEY)
    assert by_key.verdict == "contradicted" and by_key.basis.kind == "answer_key"
    assert verify_claim(claim("supported", answer_key_ref="aa1"), SEGMENTS, [], KEY).verdict == "supported"


def test_unverified_stays_unverified_and_unspoken_claims_are_dropped():
    # Even with a perfectly good source quote attached, the judge's "unverified" is kept.
    kept = verify_claim(
        claim("unverified", source_ref="S1", source_quote="provide at-least-once delivery"),
        SEGMENTS,
        [DOCS],
        KEY,
    )
    assert kept.verdict == "unverified" and kept.basis is None and kept.downgraded_reason is None
    assert verify_claim(claim("supported", quote="we never said this at all"), SEGMENTS, [DOCS], KEY) is None
    many = [claim("unverified")] * 3 + [claim("unverified", quote="not in the transcript ever")]
    claims, dropped = verify_claims(many, SEGMENTS, [], None)
    assert len(claims) == 1 and dropped == 1  # duplicates of one span collapse
    assert (
        verify_source_quote([DOCS], "S1", None) is None and verify_source_quote([], "S1", "a b c d") is None
    )


CORRECTNESS = Criterion(
    id="correctness",
    name="Correctness",
    description="",
    weight=20,
    judge="domain",
    critical_error_capable=True,
    evidence=["transcript"],
    anchors={},
)


def error(**kw):
    return CriticalErrorOut(
        criterion_id="correctness",
        claim="Queue is exactly-once",
        explanation="It is at-least-once.",
        segment_id="seg-0",
        quote="guarantees exactly once delivery",
        **kw,
    )


def check(out, *, verified=False, excerpts=(DOCS, NOTES)):
    return verify_critical_error(
        out,
        CORRECTNESS,
        SEGMENTS,
        answer_key_ids=KEY.error_refs(),
        key_verified=verified,
        excerpts=list(excerpts),
    )


def test_only_a_reviewed_key_or_an_authoritative_source_confirms_an_error():
    docs = check(error(source_ref="S1", source_quote="provide at-least-once delivery"))
    assert docs.error.grounded and docs.provisional_reason is None and docs.source.source_id == "src-docs"
    notes = check(error(source_ref="S2", source_quote="the queue is at-least-once delivery"))
    assert not notes.error.grounded and "your own notes" in notes.provisional_reason
    opinion = check(error())
    assert not opinion.error.grounded and "not tied" in opinion.provisional_reason
    made_up = check(error(source_ref="S1", source_quote="queues never deliver a message twice"))
    assert not made_up.error.grounded and made_up.source is None
    draft_key = check(error(answer_key_ref="ce1"))
    assert not draft_key.error.grounded and "not been reviewed" in draft_key.provisional_reason
    assert check(error(answer_key_ref="ce1"), verified=True).error.grounded
    # A draft key plus an authoritative source: the source is enough.
    assert check(
        error(answer_key_ref="ce1", source_ref="S1", source_quote="provide at-least-once delivery")
    ).error.grounded
