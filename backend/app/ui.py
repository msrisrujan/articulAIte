"""Serve the built UI from the backend, so `make start` gives one local address.

Only files inside the build folder are served. Any other page address answers with the
app's entry page (the UI does its own routing); a missing file or an unknown API
address is a plain 404, never the entry page.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

INDEX = "index.html"
# A missing address that names a file of one of these kinds is a 404. Anything else is a
# screen of the UI (screen addresses may hold dots, such as a rubric version "0.1.1").
FILE_SUFFIXES = frozenset(
    ".css .gif .htm .html .ico .jpeg .jpg .js .json .map .mjs .png .svg .ttf .txt .wasm .webmanifest "
    ".webp .woff .woff2 .xml".split()
)
NOT_BUILT = (
    "The UI has not been built yet. Run `make start` (it builds the UI first), or `make build` "
    "and then start again."
)


class UiNotBuilt(RuntimeError):
    pass


class UiFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        posix = PurePosixPath(path.replace("\\", "/"))
        if posix.parts[:1] == ("api",):
            raise HTTPException(status_code=404)
        try:
            response = await super().get_response(path, scope)
        except HTTPException as exc:
            is_file = posix.parts[:1] == ("assets",) or posix.suffix.lower() in FILE_SUFFIXES
            if exc.status_code != 404 or is_file:
                raise
            response = await super().get_response(INDEX, scope)
            posix = PurePosixPath(INDEX)
        # Built assets carry a content hash in their name; everything else is re-checked.
        hashed = posix.parts[:1] == ("assets",)
        response.headers["cache-control"] = "public, max-age=31536000, immutable" if hashed else "no-cache"
        return response


def ui_problem(ui_dir: Path) -> str | None:
    return None if (ui_dir / INDEX).is_file() else NOT_BUILT


def install_ui(app: FastAPI, ui_dir: Path) -> None:
    """Mount the UI last, so every API route is matched first."""
    if ui_problem(ui_dir):
        raise UiNotBuilt(NOT_BUILT)
    app.mount("/", UiFiles(directory=ui_dir.resolve(), html=True), name="ui")


def own_origins(port: int) -> list[str]:
    """The addresses the served UI itself is loaded from."""
    return [f"http://{host}:{port}" for host in ("127.0.0.1", "localhost", "[::1]")]
