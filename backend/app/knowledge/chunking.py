"""Split extracted text into chunks that keep their provenance (spec section 9). Pure.

A chunk never crosses a page or a heading, so its locator is exact: the page (PDF),
the nearest heading (Markdown, Word) and the character offsets of the chunk in the
extracted text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.knowledge.extract import Block

TARGET_CHARS = 900
MAX_CHARS = 1_400


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    text: str
    page: int | None
    heading: str | None
    start: int  # offset of the chunk in the extracted text
    end: int

    def locator(self) -> dict[str, Any]:
        return {"page": self.page, "heading": self.heading, "start": self.start, "end": self.end}


def _pieces(text: str) -> list[str]:
    """A paragraph longer than a chunk is cut at sentence ends, then hard-cut if needed."""
    if len(text) <= MAX_CHARS:
        return [text]
    out: list[str] = []
    current = ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        while len(sentence) > MAX_CHARS:
            if current:
                out.append(current)
                current = ""
            out.append(sentence[:MAX_CHARS])
            sentence = sentence[MAX_CHARS:]
        if current and len(current) + 1 + len(sentence) > TARGET_CHARS:
            out.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        out.append(current)
    return out


def chunk_blocks(blocks: list[Block]) -> list[Chunk]:
    chunks: list[Chunk] = []
    offset = 0
    parts: list[str] = []
    start = 0
    where: tuple[int | None, str | None] = (None, None)

    def flush(end: int) -> None:
        nonlocal parts
        if parts:
            chunks.append(Chunk(len(chunks), "\n\n".join(parts), where[0], where[1], start, end))
        parts = []

    for block in blocks:
        for piece in _pieces(block.text):
            here = (block.page, block.heading)
            size = sum(len(p) for p in parts) + 2 * len(parts)
            if parts and (here != where or size + len(piece) > TARGET_CHARS):
                flush(offset)
            if not parts:
                start, where = offset, here
            parts.append(piece)
            offset += len(piece) + 2
    flush(offset)
    return chunks


def locator_label(locator: dict[str, Any]) -> str:
    """How a person would find the excerpt: "page 3", "under 'Retries'", or its position."""
    bits: list[str] = []
    if locator.get("page"):
        bits.append(f"page {locator['page']}")
    if locator.get("heading"):
        bits.append(f"under “{locator['heading']}”")
    return ", ".join(bits)
