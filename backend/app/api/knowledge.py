"""Knowledge base API: import, inspect, approve, search and delete sources (spec 9, 11).

Imported text is untrusted data. It is shown as plain text, searched with sanitized
terms, and reaches a model only as bounded excerpts of sources the user approved.
"""

from __future__ import annotations

import asyncio
import hashlib
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import deps
from app.api.errors import ApiError
from app.db.models import Source
from app.knowledge import index
from app.knowledge.extract import MAX_UPLOAD_BYTES, Extracted, ExtractError, extract, from_text
from app.services import knowledge
from app.services.context import AppContext
from app.services.knowledge import KnowledgeError

router = APIRouter(prefix="/api/v1")
ContextDep = Annotated[AppContext, Depends(deps.context)]
Category = Literal["user_notes", "authoritative"]
EXTRACT_TIMEOUT_S = 45.0
MAX_PASTED_CHARS = 400_000


class SourceView(BaseModel):
    id: str
    title: str
    source_type: str  # txt | md | pdf | docx | pasted
    category: str  # user_notes | authoritative
    url: str | None  # typed by the user; the app never opens it
    author: str
    published: str
    original_name: str
    sha256: str
    parse_status: str  # parsed | empty
    approved: bool
    approved_at: str | None
    imported_at: str
    char_count: int
    chunk_count: int
    notes: list[str]
    preview: str
    cited_by_reports: int  # feedback reports with a verdict that cites this source


class ChunkView(BaseModel):
    id: str
    ordinal: int
    text: str
    page: int | None
    heading: str | None
    where: str


class SourceDetail(SourceView):
    chunks: list[ChunkView]
    chunk_offset: int


class SearchHit(ChunkView):
    source_id: str
    source_title: str
    category: str


class SearchResults(BaseModel):
    query: str
    hits: list[SearchHit]
    approved_sources: int


class SourceDeleted(BaseModel):
    deleted: bool
    reports_marked: int  # feedback that cited it; left out of progress until scored again


class Reindexed(BaseModel):
    indexed_chunks: int


class PastedSource(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1, max_length=MAX_PASTED_CHARS)
    category: Category = "user_notes"
    url: str | None = Field(default=None, max_length=2000)
    author: str = Field(default="", max_length=200)
    published: str = Field(default="", max_length=10)
    markdown: bool = False


class SourceUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    category: Category | None = None
    url: str | None = Field(default=None, max_length=2000)
    author: str | None = Field(default=None, max_length=200)
    published: str | None = Field(default=None, max_length=10)


def _api(exc: KnowledgeError | ExtractError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


def _source(db: Session, source_id: str) -> Source:
    row = db.get(Source, source_id)
    if row is None:
        raise ApiError(404, "not_found", "Source not found.")
    return row


def _view(db: Session, source: Source) -> SourceView:
    return SourceView.model_validate(knowledge.source_dict(db, source))


@router.get("/sources")
async def list_sources(ctx: ContextDep) -> list[SourceView]:
    with ctx.factory() as db:
        rows = db.scalars(select(Source).order_by(Source.created_at.desc(), Source.id))
        return [_view(db, s) for s in rows]


@router.post("/sources/text", status_code=201)
async def paste_source(body: PastedSource, ctx: ContextDep) -> SourceView:
    """Import pasted text. It is not approved yet: review it, then approve it."""
    extracted = from_text(body.text, markdown=body.markdown)
    with ctx.factory() as db, db.begin():
        try:
            source = knowledge.create_source(
                db,
                extracted=extracted,
                sha256=knowledge.text_sha256(body.text),
                title=body.title,
                category=body.category,
                url=body.url,
                author=body.author,
                published=body.published,
                source_type="pasted",
            )
        except KnowledgeError as exc:
            raise _api(exc) from exc
        return _view(db, source)


async def _read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "too_large", "Documents are limited to 10 MB.")
    data = bytearray()
    async for part in request.stream():
        data.extend(part)
        if len(data) > MAX_UPLOAD_BYTES:
            raise ApiError(413, "too_large", "Documents are limited to 10 MB.")
    return bytes(data)


@router.post("/sources/upload", status_code=201)
async def upload_source(
    request: Request,
    ctx: ContextDep,
    filename: Annotated[str, Query(min_length=1, max_length=200)],
    title: Annotated[str, Query(max_length=300)] = "",
    category: Category = "user_notes",
    url: Annotated[str | None, Query(max_length=2000)] = None,
    author: Annotated[str, Query(max_length=200)] = "",
    published: Annotated[str, Query(max_length=10)] = "",
) -> SourceView:
    """Import a .txt, .md, .pdf or .docx file sent as the request body. Only its text
    is kept; the file itself is not stored. The name is a label, never a path."""
    data = await _read_body(request)
    name = filename.replace("\\", "/").rsplit("/", 1)[-1].strip() or "document"
    try:
        extracted: Extracted = await asyncio.wait_for(
            asyncio.to_thread(extract, data, name), timeout=EXTRACT_TIMEOUT_S
        )
    except ExtractError as exc:
        raise _api(exc) from exc
    except TimeoutError as exc:
        raise ApiError(422, "invalid_document", "This document took too long to read.") from exc
    with ctx.factory() as db, db.begin():
        try:
            source = knowledge.create_source(
                db,
                extracted=extracted,
                sha256=hashlib.sha256(data).hexdigest(),
                title=title or name.rsplit(".", 1)[0],
                category=category,
                original_name=name,
                url=url,
                author=author,
                published=published,
            )
        except KnowledgeError as exc:
            raise _api(exc) from exc
        return _view(db, source)


@router.get("/sources/search")
async def search_sources(
    ctx: ContextDep,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=20)] = 8,
) -> SearchResults:
    """Search the approved sources. Returns excerpts with where each one is from."""
    with ctx.factory() as db:
        hits = knowledge.search(db, q, limit=limit)
        approved = len(db.scalars(select(Source.id).where(Source.approved_at.is_not(None))).all())
    return SearchResults(query=q, hits=[SearchHit.model_validate(h) for h in hits], approved_sources=approved)


@router.post("/sources/reindex")
async def reindex_sources(ctx: ContextDep) -> Reindexed:
    """Rebuild the search index from the approved sources."""
    with ctx.factory() as db, db.begin():
        return Reindexed(indexed_chunks=index.rebuild(db))


@router.get("/sources/{source_id}")
async def get_source(
    source_id: str,
    ctx: ContextDep,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> SourceDetail:
    with ctx.factory() as db:
        source = _source(db, source_id)
        chunks = knowledge.list_chunks(db, source_id, offset=offset, limit=limit)
        return SourceDetail(
            **knowledge.source_dict(db, source),
            chunks=[ChunkView.model_validate(knowledge.chunk_dict(c)) for c in chunks],
            chunk_offset=offset,
        )


@router.put("/sources/{source_id}")
async def update_source(source_id: str, body: SourceUpdate, ctx: ContextDep) -> SourceView:
    """Edit the label, kind, link, author or date. The imported text never changes."""
    with ctx.factory() as db, db.begin():
        source = _source(db, source_id)
        try:
            if body.title is not None:
                source.title = body.title.strip()[:300] or source.title
            if body.category is not None:
                source.category = body.category
            if body.url is not None:
                source.url = knowledge.clean_url(body.url)
            if body.author is not None:
                source.author = body.author.strip()
            if body.published is not None:
                source.published = knowledge.clean_date(body.published)
        except KnowledgeError as exc:
            raise _api(exc) from exc
        return _view(db, source)


@router.post("/sources/{source_id}/approve")
async def approve_source(source_id: str, ctx: ContextDep) -> SourceView:
    """Approve the extracted text: it becomes searchable, and short excerpts of it may be
    sent to the model that judges your answers."""
    with ctx.factory() as db, db.begin():
        source = _source(db, source_id)
        try:
            knowledge.approve(db, source)
        except KnowledgeError as exc:
            raise _api(exc) from exc
        return _view(db, source)


@router.post("/sources/{source_id}/revoke")
async def revoke_source(source_id: str, ctx: ContextDep) -> SourceView:
    """Withdraw approval: the source leaves the search index and is no longer sent to a model."""
    with ctx.factory() as db, db.begin():
        source = _source(db, source_id)
        knowledge.revoke(db, source)
        return _view(db, source)


@router.delete("/sources/{source_id}")
async def delete_source(
    source_id: str, ctx: ContextDep, confirm: bool = False, keep_feedback: bool = False
) -> SourceDeleted:
    """Delete a source with its text and index entries. Feedback that cited it is marked
    and left out of progress until the answer is scored again, unless ``keep_feedback``."""
    if not confirm:
        raise ApiError(400, "confirmation_required", "Confirm the deletion to continue.")
    with ctx.factory() as db, db.begin():
        marked = knowledge.delete_source(db, _source(db, source_id), keep_feedback=keep_feedback)
    return SourceDeleted(deleted=True, reports_marked=marked)
