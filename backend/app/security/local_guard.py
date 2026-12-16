"""Local-only request guard (spec section 11 and 13).

* Host header must be a loopback name: blocks DNS-rebinding attacks.
* Mutating requests must come from an allowed Origin (or none, for CLI tools) and
  carry the per-install local token in ``X-ArticulAIte-Token``: blocks cross-site requests
  from other pages open in the same browser.
"""

from __future__ import annotations

import hmac
import secrets
from pathlib import Path

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]", "testserver"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
TOKEN_HEADER = "x-articulaite-token"  # noqa: S105 - header name, not a secret


def load_or_create_token(path: Path) -> str:
    if path.exists():
        return path.read_text().strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    path.write_text(token)
    try:
        path.chmod(0o600)
    except OSError:  # pragma: no cover
        pass
    return token


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"code": code, "message": message, "retryable": False, "request_id": None},
        status_code=status,
    )


class LocalGuardMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, *, token: str, allowed_origins: list[str]) -> None:
        super().__init__(app)
        self._token = token
        self._origins = set(allowed_origins)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        host = (request.headers.get("host") or "").rsplit(":", 1)[0]
        if host.startswith("[") and "]" in host:
            host = host[: host.index("]") + 1]
        if host not in LOOPBACK_HOSTS:
            return _error(421, "bad_host", "Requests must be addressed to localhost.")
        if request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin is not None and origin not in self._origins:
                return _error(403, "bad_origin", "Origin not allowed.")
            supplied = request.headers.get(TOKEN_HEADER, "")
            if not hmac.compare_digest(supplied, self._token):
                return _error(403, "bad_token", "Missing or invalid local token.")
        return await call_next(request)
