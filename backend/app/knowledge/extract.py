"""Text extraction for imported documents (spec section 9). Pure: bytes in, text out.

Everything here treats the file as hostile. Nothing is written to disk, nothing is
executed, no link or external reference is followed, and every size is bounded:
upload bytes, archive entries, uncompressed size, pages and extracted characters.
Only text is extracted; a scanned document yields no text and says so (no OCR).
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 1_500_000
MAX_PDF_PAGES = 400
MAX_ZIP_ENTRIES = 2_000
MAX_ZIP_UNCOMPRESSED = 60 * 1024 * 1024
MAX_DOCX_XML_BYTES = 25 * 1024 * 1024
MIN_USEFUL_CHARS = 20
TEXT_TYPES = {"txt": "txt", "text": "txt", "md": "md", "markdown": "md"}
SUPPORTED = ("txt", "md", "pdf", "docx")
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class ExtractError(Exception):
    """An expected problem with the file. ``message`` is safe to show; it never quotes the file."""

    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class Block:
    """One paragraph of extracted text with where it came from."""

    text: str
    page: int | None = None  # 1-based, PDF only
    heading: str | None = None  # nearest heading above it, when the format has headings


@dataclass
class Extracted:
    kind: str  # txt | md | pdf | docx
    blocks: list[Block] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def char_count(self) -> int:
        return sum(len(b.text) for b in self.blocks)


def detect_kind(data: bytes, filename: str) -> str:
    """Decide the type from the content first, then the extension. Never from a header."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if data[:5] == b"%PDF-":
        kind = "pdf"
    elif data[:4] == b"PK\x03\x04":
        kind = "docx"
    elif ext in TEXT_TYPES:
        kind = TEXT_TYPES[ext]
    elif ext in ("pdf", "docx"):
        raise ExtractError("invalid_document", f"This file is not a valid .{ext} document.")
    else:
        raise ExtractError(
            "unsupported_type", "Only .txt, .md, .pdf and .docx files can be imported.", status=415
        )
    if ext in ("pdf", "docx") and ext != kind:
        raise ExtractError("invalid_document", f"This file is not a valid .{ext} document.")
    if kind in ("pdf", "docx") and ext in TEXT_TYPES:
        raise ExtractError("invalid_document", "This file is not plain text.")
    if kind == "docx" and ext not in ("docx", ""):
        raise ExtractError(
            "unsupported_type", "Only .txt, .md, .pdf and .docx files can be imported.", status=415
        )
    return kind


def extract(data: bytes, filename: str) -> Extracted:
    if not data:
        raise ExtractError("empty_file", "The file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ExtractError("too_large", "Documents are limited to 10 MB.", status=413)
    kind = detect_kind(data, filename)
    if kind == "pdf":
        out = _pdf(data)
    elif kind == "docx":
        out = _docx(data)
    else:
        out = from_text(_decode(data), markdown=kind == "md")
        out.kind = kind
    return _bounded(out)


def from_text(text: str, *, markdown: bool = False) -> Extracted:
    """Paragraphs separated by blank lines; in Markdown, ``#`` lines become headings."""
    blocks: list[Block] = []
    heading: str | None = None
    for para in re.split(r"\n\s*\n", _clean(text)):
        lines = [ln.rstrip() for ln in para.split("\n") if ln.strip()]
        if not lines:
            continue
        if markdown:
            match = re.match(r"^#{1,6}\s+(.*)$", lines[0])
            if match:
                heading = match.group(1).strip(" #")[:200] or heading
                lines = lines[1:]
                if not lines:
                    continue
        blocks.append(Block(text="\n".join(lines), heading=heading))
    return Extracted(kind="md" if markdown else "txt", blocks=blocks)


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Control characters other than newline and tab are never content.
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)


def _decode(data: bytes) -> str:
    # UTF-16 only when the file says so with a byte-order mark; otherwise it must be UTF-8.
    utf16 = data.startswith((b"\xff\xfe", b"\xfe\xff"))
    if b"\x00" in data[:4096] and not utf16:
        raise ExtractError("invalid_document", "This file is not plain text.")
    try:
        return data.decode("utf-16" if utf16 else "utf-8-sig")
    except UnicodeError as exc:
        raise ExtractError(
            "invalid_document", "This text file is not UTF-8. Save it as UTF-8 and try again."
        ) from exc


def _bounded(out: Extracted) -> Extracted:
    kept: list[Block] = []
    total = 0
    for block in out.blocks:
        text = _clean(block.text).strip()
        if not text:
            continue
        room = MAX_TEXT_CHARS - total
        if room <= 0:
            out.notes.append(
                f"Only the first {MAX_TEXT_CHARS:,} characters were imported; the rest was left out."
            )
            break
        text = text[:room]
        kept.append(Block(text=text, page=block.page, heading=block.heading))
        total += len(text)
    out.blocks = kept
    return out


def _pdf(data: bytes) -> Extracted:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    out = Extracted(kind="pdf")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ExtractError(
                "encrypted", "This PDF is password protected. Remove the password and try again."
            )
        pages = len(reader.pages)
        total = 0
        for number in range(min(pages, MAX_PDF_PAGES)):
            text = reader.pages[number].extract_text() or ""
            for para in re.split(r"\n\s*\n", _clean(text)):
                if para.strip():
                    out.blocks.append(Block(text=_unwrap(para), page=number + 1))
                    total += len(para)
            if total > MAX_TEXT_CHARS:
                break
    except ExtractError:
        raise
    except (PyPdfError, ValueError, KeyError, IndexError, TypeError, RecursionError, OSError) as exc:
        raise ExtractError("invalid_document", "This PDF could not be read.") from exc
    if pages > MAX_PDF_PAGES:
        out.notes.append(f"Only the first {MAX_PDF_PAGES} of {pages} pages were imported.")
    if out.char_count < MIN_USEFUL_CHARS:
        out.blocks = []
        out.notes.append(
            "No text could be extracted. This looks like a scanned document; "
            "text recognition (OCR) is not available."
        )
    return out


def _unwrap(para: str) -> str:
    """PDF lines are layout, not meaning: join them, keeping hyphenated breaks sensible."""
    joined = re.sub(r"(\w)-\n(\w)", r"\1\2", para.strip())
    return re.sub(r"\s*\n\s*", " ", joined)


def _docx(data: bytes) -> Extracted:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ExtractError("invalid_document", "This file is not a valid .docx document.") from exc
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ZIP_ENTRIES or sum(i.file_size for i in infos) > MAX_ZIP_UNCOMPRESSED:
            raise ExtractError("too_large", "This document is too large to import.", status=413)
        names = {i.filename for i in infos}
        if any(n.lower().endswith("vbaproject.bin") for n in names):
            raise ExtractError("macros_not_allowed", "Documents with macros cannot be imported.")
        if "word/document.xml" not in names:
            raise ExtractError("invalid_document", "This file is not a valid .docx document.")
        info = archive.getinfo("word/document.xml")
        if info.file_size > MAX_DOCX_XML_BYTES:
            raise ExtractError("too_large", "This document is too large to import.", status=413)
        try:
            with archive.open(info) as handle:
                # Read one byte past the limit so a lying size header cannot expand unbounded.
                xml = handle.read(MAX_DOCX_XML_BYTES + 1)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
            raise ExtractError("invalid_document", "This file is not a valid .docx document.") from exc
    if len(xml) > MAX_DOCX_XML_BYTES:
        raise ExtractError("too_large", "This document is too large to import.", status=413)
    try:
        # defusedxml refuses entity declarations and external references.
        root = SafeET.fromstring(xml, forbid_dtd=True)
    except (DefusedXmlException, SafeET.ParseError, ValueError) as exc:
        raise ExtractError("invalid_document", "This file is not a valid .docx document.") from exc
    out = Extracted(kind="docx")
    heading: str | None = None
    for para in root.iter(f"{_W}p"):
        parts: list[str] = []
        for node in para.iter():
            if node.tag == f"{_W}t":
                parts.append(node.text or "")
            elif node.tag == f"{_W}tab":
                parts.append("\t")
            elif node.tag in (f"{_W}br", f"{_W}cr"):
                parts.append("\n")
        text = "".join(parts).strip()
        if not text:
            continue
        style = para.find(f"{_W}pPr/{_W}pStyle")
        name = (style.get(f"{_W}val") or "") if style is not None else ""
        if name.lower().startswith(("heading", "title")):
            heading = text[:200]
            continue
        out.blocks.append(Block(text=text, heading=heading))
    return out
