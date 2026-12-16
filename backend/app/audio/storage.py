"""Opaque-ID media storage (spec section 5.1, 10).

Files live under ``data/media`` named by generated keys; the API only ever exposes
IDs, never paths. Uploads are streamed to disk with a hard size cap and hashed.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from app.audio.media import MAX_UPLOAD_BYTES, MediaError

KEY_RE = re.compile(r"^[0-9a-f]{32}\.(orig|wav)$")


@dataclass(frozen=True)
class StoredFile:
    key: str
    path: Path
    sha256: str
    bytes: int


class MediaStore:
    def __init__(self, root: Path, max_bytes: int = MAX_UPLOAD_BYTES) -> None:
        self.root = root
        self.max_bytes = max_bytes
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, key: str) -> Path:
        if not KEY_RE.fullmatch(key):
            raise ValueError("invalid storage key")
        return self.root / key

    def new_key(self, kind: str) -> str:
        if kind not in ("orig", "wav"):
            raise ValueError(kind)
        return f"{uuid.uuid4().hex}.{kind}"

    async def save_stream(self, chunks: AsyncIterator[bytes]) -> StoredFile:
        key = self.new_key("orig")
        path = self.path_for(key)
        digest = hashlib.sha256()
        size = 0
        try:
            with path.open("wb") as fh:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise MediaError("too_large", "Recording is larger than 100 MB.")
                    digest.update(chunk)
                    fh.write(chunk)
            path.chmod(0o600)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        if size == 0:
            path.unlink(missing_ok=True)
            raise MediaError("empty", "The upload was empty.")
        return StoredFile(key, path, digest.hexdigest(), size)

    def delete(self, key: str) -> None:
        self.path_for(key).unlink(missing_ok=True)
