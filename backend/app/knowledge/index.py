"""Full-text index over approved sources (SQLite FTS5, spec sections 9 and 10).

Only chunks of approved sources are ever in the index, so nothing unapproved can be
searched or retrieved for a model. Queries are built from sanitized terms; user text
never reaches the FTS query syntax.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

MAX_TERMS = 40
STOPWORDS = frozenset(
    "a about above after again all also am an and any are as at be because been before being below "
    "between both but by can could did do does doing down during each few for from further had has "
    "have having he her here hers him his how i if in into is it its just me more most my no nor not "
    "now of off on once only or other our out over own same she should so some such than that the "
    "their them then there these they this those through to too under until up us very was we were "
    "what when where which while who whom why will with would you your yours tell explain describe "
    "give example walk using used use like want need know think make made thing things one two".split()
)


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    source_id: str
    rank: float  # bm25: lower is better


def terms(value: str, *, limit: int = MAX_TERMS) -> list[str]:
    """Distinct lowercase search terms from free text, most frequent first, order kept on ties."""
    counts: dict[str, int] = {}
    for token in re.findall(r"[a-z0-9]+", value.lower()):
        if len(token) >= 3 and token not in STOPWORDS and not token.isdigit():
            counts[token] = counts.get(token, 0) + 1
    ordered = sorted(counts, key=lambda t: -counts[t])  # stable: first seen wins ties
    return ordered[:limit]


def match_query(search_terms: list[str], *, every: bool = False) -> str | None:
    clean = [t for t in search_terms if re.fullmatch(r"[a-z0-9]+", t)][:MAX_TERMS]
    if not clean:
        return None
    return (" AND " if every else " OR ").join(f'"{t}"' for t in clean)


def index_source(db: Session, source_id: str) -> int:
    unindex_source(db, source_id)
    result = db.execute(
        text(
            "INSERT INTO source_chunk_fts(text, chunk_id, source_id) "
            "SELECT text, id, source_id FROM source_chunk WHERE source_id = :sid ORDER BY ordinal"
        ),
        {"sid": source_id},
    )
    return int(getattr(result, "rowcount", 0) or 0)


def unindex_source(db: Session, source_id: str) -> None:
    db.execute(text("DELETE FROM source_chunk_fts WHERE source_id = :sid"), {"sid": source_id})


def rebuild(db: Session) -> int:
    """Drop the whole index and rebuild it from the chunks of approved sources."""
    db.execute(text("DELETE FROM source_chunk_fts"))
    result = db.execute(
        text(
            "INSERT INTO source_chunk_fts(text, chunk_id, source_id) "
            "SELECT c.text, c.id, c.source_id FROM source_chunk c "
            "JOIN source s ON s.id = c.source_id WHERE s.approved_at IS NOT NULL "
            "ORDER BY c.source_id, c.ordinal"
        )
    )
    return int(getattr(result, "rowcount", 0) or 0)


def indexed_count(db: Session) -> int:
    return int(db.execute(text("SELECT count(*) FROM source_chunk_fts")).scalar() or 0)


def search(db: Session, search_terms: list[str], *, limit: int, every: bool = False) -> list[Hit]:
    query = match_query(search_terms, every=every)
    if query is None:
        return []
    rows = db.execute(
        text(
            "SELECT chunk_id, source_id, bm25(source_chunk_fts) AS rank FROM source_chunk_fts "
            "WHERE source_chunk_fts MATCH :q ORDER BY rank, chunk_id LIMIT :k"
        ),
        {"q": query, "k": max(1, min(limit, 50))},
    ).all()
    return [Hit(str(r[0]), str(r[1]), float(r[2])) for r in rows]
