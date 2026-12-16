"""Shared helpers for tests (importable because pytest adds tests/ to sys.path)."""

from __future__ import annotations

import copy as _copy
import io as _io
import struct as _struct
import wave as _wave
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND = Path(__file__).resolve().parents[1] / "backend"


def migrate_to(db_path: Path, revision: str = "head", *, down: bool = False) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.attributes["db_path"] = str(db_path)
    (command.downgrade if down else command.upgrade)(cfg, revision)


# A sample job description used by the interview-plan tests.
JD = """Engineering Manager, Platform

About the role
We are looking for a leader to own our platform services and the distributed systems behind them.

Responsibilities
- Lead a team of 12 engineers; hire, coach and manage performance.
- Own the roadmap and budget for the platform, and present trade-offs to executives.
- Build reliable services on a message queue, with idempotency for every payment.
- Improve caching, latency and performance across our APIs.
- Work with security on access control and compliance.

Requirements
* 8+ years building distributed systems.
* Experience influencing stakeholders and handling conflict across teams.
"""


def scored(scores: dict[str, int], default: int = 6):  # type: ignore[no-untyped-def]
    """A judge fixture that gives the named criteria the given scores. Still sample data:
    the mock gateway labels everything it returns ``is_fixture``."""
    from app.agents.fixtures import judge_fixture

    def fixture(call):  # type: ignore[no-untyped-def]
        out = judge_fixture(call)
        for c in out["criteria"]:
            if c["status"] == "scored":
                c["score"] = scores.get(c["criterion_id"], default)
        return out

    return fixture


TECHNICAL_ANSWER = (
    "We generate an idempotency key before the first attempt. "
    "The provider returns the original result on a repeated charge. "
    "We record the outcome under a unique constraint in the same transaction."
)


def answer_text(client, turn_id: str, text: str = TECHNICAL_ANSWER):  # type: ignore[no-untyped-def]
    r = client.post(f"/api/v1/turns/{turn_id}/attempts/text", json={"text": text})
    assert r.status_code == 202, r.text
    return r.json()


def start_session(client, **body):  # type: ignore[no-untyped-def]
    r = client.post("/api/v1/sessions", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# --- Rubric studio ---------------------------------------------------------------------------

RUBRICS_API = "/api/v1/rubrics"


def clone(client, rubric_id="technical", from_version="0.1.0"):  # type: ignore[no-untyped-def]
    r = client.post(f"{RUBRICS_API}/{rubric_id}/drafts", json={"from_version": from_version})
    assert r.status_code == 201, r.text
    return r.json()


def body_of(view, **over):  # type: ignore[no-untyped-def]
    d = _copy.deepcopy(view["definition"])
    body = {
        "base_hash": view["hash"],
        "name": d["name"],
        "critical_error_cap": d["critical_error_cap"],
        "criteria": d["criteria"],
        "notes": d["notes"],
        "role_weights": d["role_weights"],
    }
    body.update(over)
    return body


def with_weights(view, weights):  # type: ignore[no-untyped-def]
    criteria = _copy.deepcopy(view["definition"]["criteria"])
    for c in criteria:
        c["weight"] = weights[c["id"]]
    return criteria


def save(client, view, rubric_id="technical", **over):  # type: ignore[no-untyped-def]
    return client.put(f"{RUBRICS_API}/{rubric_id}/drafts/{view['version']}", json=body_of(view, **over))


def publish(client, view, rubric_id="technical", **over):  # type: ignore[no-untyped-def]
    body = {"version": view["version"], "base_hash": view["hash"], "confirm": True}
    body.update(over)
    return client.post(f"{RUBRICS_API}/{rubric_id}/publish", json=body)


def split_scores(gateway):  # type: ignore[no-untyped-def]
    """Strong content, weak communication: the overall score now depends on the weights."""
    from app.settings import AgentRole

    gateway._fixtures[AgentRole.DOMAIN_JUDGE] = scored({}, default=9)
    gateway._fixtures[AgentRole.ARTICULATION_JUDGE] = scored({}, default=3)


def silent_wav(seconds: float = 1.0) -> bytes:
    """A valid recording with nothing in it, for tests that only need an upload."""
    buf = _io.BytesIO()
    with _wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(_struct.pack("<h", 0) * int(16000 * seconds))
    return buf.getvalue()
