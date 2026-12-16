from __future__ import annotations

import sys
from pathlib import Path as _Path

# Make `app` and `tests_support` importable however pytest is invoked.
for _p in (_Path(__file__).resolve().parents[1] / "backend", _Path(__file__).resolve().parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests_support import migrate_to

from app.agents.fixtures import default_fixtures
from app.agents.gateway import MockGateway
from app.db.session import make_engine, make_session_factory
from app.main import create_app
from app.settings import Settings


class FakeStt:
    """Stands in for faster-whisper: fixed words with timings, no model needed."""

    name = "fake-stt"
    ready = True
    SEGMENTS = (
        ("We use an idempotency key generated before the first attempt.", 1000),
        ("The queue alone guarantees exactly once so no dedupe is needed.", 6000),
        ("Um, then we record the outcome under a unique constraint.", 11000),
    )

    def is_ready(self) -> bool:
        return self.ready

    async def transcribe(self, wav_path, vocabulary=None):  # type: ignore[no-untyped-def]
        from app.audio.transcript import Segment, TranscriptData, Word

        segments = []
        for i, (text, start) in enumerate(self.SEGMENTS):
            words = [
                Word(text=w, start_ms=start + j * 400, end_ms=start + j * 400 + 300)
                for j, w in enumerate(text.split())
            ]
            segments.append(
                Segment(id=f"seg-{i}", start_ms=start, end_ms=words[-1].end_ms, text=text, words=words)
            )
        return TranscriptData(
            text=" ".join(t for t, _ in self.SEGMENTS), segments=segments, provider=self.name, model="fake"
        )


class FakeSdkSessions:
    """Stands in for the SDK's own transcript store, so tests never look in a real Claude
    folder. ``sessions`` holds objects with ``session_id`` and ``cwd``, as the SDK returns."""

    def __init__(self) -> None:
        self.sessions: list[object] = []
        self.deleted: list[str] = []

    def list(self, directory: str, include_worktrees: bool = True):  # type: ignore[no-untyped-def]
        return list(self.sessions)

    def delete(self, session_id: str, directory: str) -> None:
        self.deleted.append(session_id)
        self.sessions = [s for s in self.sessions if s.session_id != session_id]  # type: ignore[attr-defined]


def drain(client) -> int:  # type: ignore[no-untyped-def]
    """Run queued background jobs to completion (the worker loop is off in tests)."""
    import asyncio

    return asyncio.run(client.app.state.worker.drain())


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings(data_dir=tmp_path / "data")
    s.ensure_dirs()
    return s


@pytest.fixture
def factory(settings: Settings):  # type: ignore[no-untyped-def]
    migrate_to(settings.db_path)
    return make_session_factory(make_engine(settings.db_path))


@pytest.fixture
def gateway() -> MockGateway:
    return MockGateway(default_fixtures())


@pytest.fixture
def client(settings: Settings, factory, gateway: MockGateway) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    app = create_app(settings, gateway, stt=FakeStt(), start_worker=False)
    sdk = FakeSdkSessions()
    app.state.sdk_sessions = sdk
    app.state.context.sdk_list_sessions = sdk.list
    app.state.context.sdk_delete_session = sdk.delete
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.headers["x-articulaite-token"] = app.state.local_token
        yield c


@pytest.fixture(autouse=True)
def _no_user_topics_between_tests() -> Iterator[None]:
    """Topics a test added never leak into the next test's question bank."""
    from app.services import user_library

    yield
    user_library.reset()
