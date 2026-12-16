"""Milestone 2b: "your usual" delivery values, a personal baseline (spec 5.3)."""

import json
import shutil
from pathlib import Path

import pytest
from conftest import drain
from sqlalchemy import select
from test_practice_api import start

from app.agents.gateway import MockGateway
from app.db.models import MetricRun
from app.settings import AgentRole

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
SPEECH = (Path(__file__).resolve().parents[1] / "fixtures" / "speech_idempotency.ogg").read_bytes()


def speak(client, turn_id):
    r = client.post(
        f"/api/v1/turns/{turn_id}/attempts/audio", content=SPEECH, headers={"content-type": "audio/ogg"}
    )
    assert r.status_code == 202, r.text
    drain(client)
    return r.json()["id"]


def spoken(client, **body):
    return speak(client, start(client, **body)["turns"][0]["id"])


def metrics(client, attempt_id):
    return client.get(f"/api/v1/attempts/{attempt_id}").json()["metrics"]


@needs_ffmpeg
def test_your_usual_appears_after_three_earlier_spoken_answers(client, factory, gateway: MockGateway):
    first, second, third = (spoken(client) for _ in range(3))
    for attempt_id in (first, second, third):
        m = metrics(client, attempt_id)
        assert m["usual"] == {} and m["usual_min_answers"] == 3  # no baseline is made up
    with factory() as db, db.begin():
        runs = list(db.scalars(select(MetricRun)))
        for run, wpm in zip(runs, (120.0, 150.0, 180.0), strict=True):
            run_values = dict(run.values_json)
            run_values["gross_wpm"] = {**run_values["gross_wpm"], "value": wpm}
            run.values_json = run_values
    fourth = spoken(client)
    m = metrics(client, fourth)
    assert m["usual"]["gross_wpm"] == {"median": 150.0, "count": 3}
    assert set(m["usual"]) == {"gross_wpm", "articulation_rate", "pause_ratio", "filler_rate", "pitch_range"}
    assert m["metrics"]["gross_wpm"]["value"] != 150.0  # this answer is not part of its own usual
    assert metrics(client, first)["usual"] == {}  # an earlier answer is never compared with later ones
    # The articulation judge was told the speaker's own usual for this answer; no other judge was.
    calls = [c for c in gateway.calls if "usual" in c.user_payload]
    assert [c.role for c in calls] == [AgentRole.ARTICULATION_JUDGE]
    sent = json.loads(calls[0].user_payload)["metrics"]["gross_wpm"]
    assert sent["usual"] == {"value": 150.0, "from_answers": 3}


@needs_ffmpeg
def test_held_sessions_typed_answers_and_doubtful_measurements_are_left_out(client, factory):
    for _ in range(3):
        spoken(client)
    held = start(client, mode="mock_interview")
    held_attempt = speak(client, held["turns"][0]["id"])
    assert metrics(client, held_attempt) is None  # part of the feedback that is being held
    typed = start(client)
    client.post(f"/api/v1/turns/{typed['turns'][0]['id']}/attempts/text", json={"text": "A typed answer."})
    drain(client)
    with factory() as db, db.begin():
        doubtful = db.scalars(select(MetricRun)).first()
        assert doubtful is not None
        doubtful.quality_json = {**doubtful.quality_json, "low_evidence": ["heavy clipping"]}
    after = spoken(client)
    # Three spoken answers and the held one came before: one is doubtful and one is held.
    assert metrics(client, after)["usual"] == {}
    with factory() as db, db.begin():
        doubtful = db.scalars(select(MetricRun)).first()
        assert doubtful is not None
        doubtful.quality_json = {**doubtful.quality_json, "low_evidence": []}
    assert metrics(client, after)["usual"]["pitch_range"]["count"] == 3
    # Once the interview is finished its feedback is released, and its answer counts too.
    assert client.post(f"/api/v1/sessions/{held['id']}/finish").status_code == 200
    drain(client)
    assert metrics(client, after)["usual"]["pitch_range"]["count"] == 4
    assert metrics(client, held_attempt)["usual"]["pitch_range"]["count"] == 3
