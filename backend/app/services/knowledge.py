"""The knowledge base: imported sources, approval, search and deletion (spec section 9).

A source is searchable, and its excerpts may be sent to a judge, only after the user
approves its extracted text. Deleting a source removes its text and index entries and
marks the feedback that relied on it.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import ClaimCheck, EvaluationRun, Source, SourceChunk
from app.knowledge import index
from app.knowledge.chunking import chunk_blocks, locator_label
from app.knowledge.extract import MIN_USEFUL_CHARS, Extracted
from app.services.library import aware

CATEGORIES = ("user_notes", "authoritative")
PREVIEW_CHARS = 1_200
INVALIDATED_SOURCE = "source_deleted"


class KnowledgeError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def clean_url(url: str | None) -> str | None:
    """A reference link the user typed. It is stored and shown, never fetched."""
    value = (url or "").strip()
    if not value:
        return None
    if not re.fullmatch(r"https?://[^\s<>\"']{3,2000}", value):
        raise KnowledgeError(422, "invalid_url", "The link must start with http:// or https://.")
    return value


def clean_date(value: str | None) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    try:
        return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
    except ValueError as exc:
        raise KnowledgeError(422, "invalid_date", "Use a date like 2026-03-31.") from exc


def create_source(
    db: Session,
    *,
    extracted: Extracted,
    sha256: str,
    title: str,
    category: str,
    original_name: str = "",
    url: str | None = None,
    author: str = "",
    published: str = "",
    source_type: str | None = None,
) -> Source:
    if category not in CATEGORIES:
        raise KnowledgeError(422, "invalid_category", "Choose what kind of source this is.")
    duplicate = db.scalar(select(Source).where(Source.sha256 == sha256))
    if duplicate is not None:
        raise KnowledgeError(409, "already_imported", "This document has already been imported.")
    chunks = chunk_blocks(extracted.blocks)
    usable = extracted.char_count >= MIN_USEFUL_CHARS and bool(chunks)
    source = Source(
        title=title.strip()[:300] or original_name[:300] or "Untitled source",
        source_type=source_type or extracted.kind,
        url=clean_url(url),
        sha256=sha256,
        parse_status="parsed" if usable else "empty",
        category=category,
        author=author.strip()[:200],
        published=clean_date(published),
        original_name=original_name[:200],
        char_count=extracted.char_count if usable else 0,
        notes_json=list(extracted.notes),
    )
    db.add(source)
    db.flush()
    if usable:
        for c in chunks:
            db.add(SourceChunk(source_id=source.id, ordinal=c.ordinal, text=c.text, locator_json=c.locator()))
        db.flush()
    return source


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def approve(db: Session, source: Source) -> None:
    if source.parse_status != "parsed":
        raise KnowledgeError(409, "nothing_to_approve", "This source has no text to approve.")
    if source.approved_at is None:
        source.approved_at = datetime.now(UTC)
    index.index_source(db, source.id)


def revoke(db: Session, source: Source) -> None:
    source.approved_at = None
    index.unindex_source(db, source.id)


def runs_relying_on(db: Session, source_id: str) -> list[EvaluationRun]:
    """Completed runs with a verdict that cites this source."""
    run_ids = {c.run_id for c in db.scalars(select(ClaimCheck)) if source_id in (c.source_ids_json or [])}
    if not run_ids:
        return []
    return list(db.scalars(select(EvaluationRun).where(EvaluationRun.id.in_(run_ids))))


def delete_source(db: Session, source: Source, *, keep_feedback: bool = False) -> int:
    """Delete a source, its text and its index entries. Returns how many feedback
    reports were marked as relying on a deleted source (0 when ``keep_feedback``)."""
    marked = 0
    if not keep_feedback:
        for run in runs_relying_on(db, source.id):
            if run.invalidated_reason is None:
                run.invalidated_reason = INVALIDATED_SOURCE
                marked += 1
    index.unindex_source(db, source.id)
    db.execute(delete(SourceChunk).where(SourceChunk.source_id == source.id))
    db.delete(source)
    db.flush()
    return marked


def purge(db: Session) -> int:
    sources = list(db.scalars(select(Source)))
    for source in sources:
        index.unindex_source(db, source.id)
        db.delete(source)
    db.flush()
    return len(sources)


def chunk_count(db: Session, source_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(SourceChunk).where(SourceChunk.source_id == source_id))
        or 0
    )


def source_dict(db: Session, source: Source) -> dict[str, Any]:
    first = db.scalar(
        select(SourceChunk).where(SourceChunk.source_id == source.id).order_by(SourceChunk.ordinal).limit(1)
    )
    return {
        "id": source.id,
        "title": source.title,
        "source_type": source.source_type,
        "category": source.category,
        "url": source.url,
        "author": source.author,
        "published": source.published,
        "original_name": source.original_name,
        "sha256": source.sha256,
        "parse_status": source.parse_status,
        "approved": source.approved_at is not None,
        "approved_at": aware(source.approved_at).isoformat() if source.approved_at else None,
        "imported_at": aware(source.created_at).isoformat(),
        "char_count": source.char_count,
        "chunk_count": chunk_count(db, source.id),
        "notes": list(source.notes_json or []),
        "preview": first.text[:PREVIEW_CHARS] if first else "",
        "cited_by_reports": len(runs_relying_on(db, source.id)),
    }


def chunk_dict(chunk: SourceChunk) -> dict[str, Any]:
    locator = dict(chunk.locator_json or {})
    return {
        "id": chunk.id,
        "ordinal": chunk.ordinal,
        "text": chunk.text,
        "page": locator.get("page"),
        "heading": locator.get("heading"),
        "where": locator_label(locator),
    }


def list_chunks(db: Session, source_id: str, *, offset: int, limit: int) -> list[SourceChunk]:
    return list(
        db.scalars(
            select(SourceChunk)
            .where(SourceChunk.source_id == source_id)
            .order_by(SourceChunk.ordinal)
            .offset(offset)
            .limit(limit)
        )
    )


def search(db: Session, query: str, *, limit: int) -> list[dict[str, Any]]:
    """Search approved sources. All words first; any word when that finds nothing."""
    search_terms = index.terms(query, limit=12)
    hits = index.search(db, search_terms, limit=limit, every=True) or index.search(
        db, search_terms, limit=limit
    )
    out: list[dict[str, Any]] = []
    for hit in hits:
        chunk = db.get(SourceChunk, hit.chunk_id)
        source = db.get(Source, hit.source_id)
        if chunk is None or source is None or source.approved_at is None:
            continue
        out.append(
            {
                **chunk_dict(chunk),
                "source_id": source.id,
                "source_title": source.title,
                "category": source.category,
            }
        )
    return out
