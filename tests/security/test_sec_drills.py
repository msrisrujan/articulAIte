"""Articulation trainer (ADR 0011): the natural voice never reads a prompt the speaker typed,
and no focus, word count or check is ever sent to a model."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import drain

from app.agents.gateway import MockGateway
from app.settings import Settings

pytestmark = pytest.mark.security


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings(data_dir=tmp_path / "data", tts_provider="fixture")
    s.ensure_dirs()
    return s


def test_a_typed_prompt_is_never_spoken_by_the_natural_voice(client):
    own = client.post("/api/v1/drills", json={"prompt": "Read this caller text aloud please"}).json()
    r = client.get(f"/api/v1/turns/{own['turn_id']}/question-audio")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    deck = client.post("/api/v1/drills", json={"prompt_id": "opinion-01"}).json()
    r = client.get(f"/api/v1/turns/{deck['turn_id']}/question-audio")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"


def test_trainer_numbers_and_foci_stay_on_this_computer(client, gateway: MockGateway):
    d = client.post("/api/v1/drills", json={"prompt": "Explain your plan", "framework": "bluf"}).json()
    client.post(f"/api/v1/turns/{d['turn_id']}/attempts/text", json={"text": "I think basically it is fine."})
    drain(client)
    client.post(f"/api/v1/drills/{d['session_id']}/focus", json={"round": 2, "focus": "weak_words"})
    client.post(f"/api/v1/turns/{d['turn_id']}/attempts/text", json={"text": "It is fine."})
    drain(client)
    sent = " ".join(c.user_payload + c.system_prompt for c in gateway.calls)
    assert gateway.calls
    for private in ("weak_word", "Commit to your words", "focus", "hedges"):
        assert private not in sent
