from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.agents.gateway import AgentOutcome, MockGateway


def test_health_reports_checks_without_secrets(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    names = {c["name"] for c in body["checks"]}
    assert names == {
        "database",
        "ffmpeg",
        "speech_to_text",
        "text_to_speech",
        "claude_sign_in",
        "sdk_transcripts",
    }
    db = next(c for c in body["checks"] if c["name"] == "database")
    assert db["status"] == "ok" and "wal" in db["detail"].lower()
    assert body["gateway_mode"] == "mock"
    assert "token" not in r.text.lower()


def test_settings_view_has_no_secret_fields(client: TestClient) -> None:
    body = client.get("/api/v1/settings").json()
    assert body["auth"] == "none" and body["provider"]["kind"] == "mock"
    assert "api_key" not in str(body).lower()


def test_smoke_call_through_mock_gateway(client: TestClient, gateway: MockGateway) -> None:
    r = client.post("/api/v1/agent/smoke", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] == AgentOutcome.SUCCESS.value and body["is_fixture"] is True
    assert body["answer"]["status"] == "ok"
    assert len(gateway.calls) == 1


@pytest.mark.security
def test_mutation_requires_token_and_good_origin(client: TestClient) -> None:
    token = client.headers.pop("x-articulaite-token")
    assert client.post("/api/v1/agent/smoke", json={}).json()["code"] == "bad_token"
    r = client.post(
        "/api/v1/agent/smoke",
        json={},
        headers={"x-articulaite-token": token, "origin": "https://evil.example"},
    )
    assert r.status_code == 403 and r.json()["code"] == "bad_origin"
    ok = client.post(
        "/api/v1/agent/smoke",
        json={},
        headers={"x-articulaite-token": token, "origin": "http://127.0.0.1:5173"},
    )
    assert ok.status_code == 200


@pytest.mark.security
def test_dns_rebinding_host_rejected(client: TestClient) -> None:
    r = client.get("/api/v1/health", headers={"host": "attacker.example"})
    assert r.status_code == 421


def test_usage_cap_blocks_calls(client: TestClient) -> None:
    assert client.post("/api/v1/agent/smoke", json={}).status_code == 200
    calls = len(client.app.state.gateway.calls)  # type: ignore[attr-defined]
    client.app.state.settings.daily_usage_cap_usd = 0.05  # type: ignore[attr-defined]  # below one call
    r = client.post("/api/v1/agent/smoke", json={})
    assert r.status_code == 429 and r.json()["code"] == "usage_cap"
    assert len(client.app.state.gateway.calls) == calls  # type: ignore[attr-defined]  # nothing was sent


def test_validation_errors_do_not_echo_input(client: TestClient) -> None:
    r = client.post("/api/v1/agent/smoke", json={"question": {"secret": "do-not-echo"}})
    assert r.status_code == 422
    assert "do-not-echo" not in r.text
