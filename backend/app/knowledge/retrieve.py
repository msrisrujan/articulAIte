"""Deterministic retrieval of source excerpts for one question (spec section 9).

The application, not a model, decides what a judge may read: a bounded number of
bounded excerpts from approved sources, found with full-text search on the question
and on the answer. Authoritative sources are preferred over the user's own notes.
"""

from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Source, SourceChunk
from app.domain.evidence import AUTHORITATIVE, SourceExcerpt
from app.knowledge import index

TOP_K = 6
QUESTION_SHARE = 4  # excerpts found from the question; the rest come from the answer
MAX_EXCERPT_CHARS = 900
MAX_TOTAL_CHARS = 4_500
AUTHORITATIVE_BOOST = 1.25  # bm25 is negative: a larger factor ranks higher


def _ranked(db: Session, search_terms: list[str]) -> list[index.Hit]:
    hits = index.search(db, search_terms, limit=TOP_K * 3)
    if not hits:
        return []
    wanted = {h.source_id for h in hits}
    categories = {s.id: s.category for s in db.scalars(select(Source).where(Source.id.in_(wanted)))}

    def weight(hit: index.Hit) -> tuple[float, str]:
        boost = AUTHORITATIVE_BOOST if categories.get(hit.source_id) == AUTHORITATIVE else 1.0
        return (hit.rank * boost, hit.chunk_id)

    return sorted(hits, key=weight)


def retrieve(
    db: Session,
    *,
    question_terms: str,
    answer_text: str = "",
    top_k: int = TOP_K,
) -> list[SourceExcerpt]:
    """Excerpts for a judge. Empty when there are no approved sources or nothing matches."""
    if index.indexed_count(db) == 0:
        return []
    picked: list[str] = []
    for chunk_id in (h.chunk_id for h in _ranked(db, index.terms(question_terms))):
        if chunk_id not in picked and len(picked) < min(QUESTION_SHARE, top_k):
            picked.append(chunk_id)
    for chunk_id in (h.chunk_id for h in _ranked(db, index.terms(answer_text, limit=20))):
        if chunk_id not in picked and len(picked) < top_k:
            picked.append(chunk_id)
    excerpts: list[SourceExcerpt] = []
    total = 0
    for chunk_id in picked:
        chunk = db.get(SourceChunk, chunk_id)
        source = db.get(Source, chunk.source_id) if chunk else None
        # The index only holds approved sources; check again so a stale row can never leak.
        if chunk is None or source is None or source.approved_at is None:
            continue
        body = chunk.text[:MAX_EXCERPT_CHARS]
        if total + len(body) > MAX_TOTAL_CHARS:
            break
        total += len(body)
        excerpts.append(
            SourceExcerpt(
                ref=f"S{len(excerpts) + 1}",
                chunk_id=chunk.id,
                source_id=source.id,
                title=source.title,
                category=source.category,
                text=body,
                locator={**dict(chunk.locator_json or {}), "ordinal": chunk.ordinal},
            )
        )
    return excerpts


def pack_hash(excerpts: list[SourceExcerpt]) -> str | None:
    """Identifies exactly what a judge was shown, so a run records its source context."""
    if not excerpts:
        return None
    digest = hashlib.sha256()
    for e in excerpts:
        digest.update(f"{e.source_id}:{e.chunk_id}:{hashlib.sha256(e.text.encode()).hexdigest()};".encode())
    return digest.hexdigest()


def excerpt_json(e: SourceExcerpt) -> dict[str, Any]:
    return {
        "ref": e.ref,
        "source_id": e.source_id,
        "chunk_id": e.chunk_id,
        "title": e.title,
        "category": e.category,
        "locator": dict(e.locator),
    }
