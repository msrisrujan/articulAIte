"""Articulation trainer API (ADR 0011): drills, rounds, focus, checks and what is sent."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from conftest import drain

from app.agents.gateway import MockGateway
from app.settings import AgentRole

SPEECH = (Path(__file__).resolve().parents[1] / "fixtures" / "speech_idempotency.ogg").read_bytes()
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")

HEDGY = (
    "I think, basically, we should kind of keep a decision log. It is really just useful, honestly. "
    "Maybe it saves time, I guess."
)
PLAIN = "We should keep a decision log. It saves time. Last quarter it settled two arguments in minutes."


def create(client, **body):
    r = client.post("/api/v1/drills", json={"prompt": "Should every team keep a decision log?", **body})
    assert r.status_code == 201, r.text
    return r.json()


def typed(client, drill, text):
    r = client.post(f"/api/v1/turns/{drill['turn_id']}/attempts/text", json={"text": text})
    assert r.status_code == 202, r.text
    drain(client)
    return client.get(f"/api/v1/drills/{drill['session_id']}").json()


def test_options_and_a_random_prompt(client):
    o = client.get("/api/v1/drills/options").json()
    assert {f["id"] for f in o["frameworks"]} >= {"free", "prep", "bluf", "star"}
    assert {x["id"] for x in o["ladders"]} == {"steady", "compress"}
    assert o["windows"] == [30, 45, 60, 90, 120] and (o["min_rounds"], o["max_rounds"]) == (2, 6)
    p = client.get("/api/v1/drills/prompt", params={"category": "story"}).json()
    assert p["category"] == "story" and p["category_label"] == "Tell a story" and p["text"]
    assert client.get("/api/v1/drills/prompt", params={"category": "nope"}).status_code == 404


def test_own_prompt_drill_with_a_structure_and_a_compressing_ladder(client, gateway: MockGateway):
    d = create(client, framework="prep", rounds=3, first_seconds=60, ladder="compress")
    assert d["prompt_source"] == "own" and d["planned_rounds"] == 3 and d["rounds"] == []
    assert [s["label"] for s in d["framework"]["steps"]] == ["Point", "Reason", "Example", "Point"]
    # Round 1 is a first take: no focus yet.
    assert d["next_round"] == {"number": 1, "window_s": 60, "chosen_focus": None, "suggestions": []}
    d = typed(client, d, HEDGY)
    first = d["rounds"][0]
    assert first["status"] == "EVALUATED" and first["is_fixture"] is True and first["focus"] is None
    assert first["wording"]["weak_word_count"] == 8 and first["wording"]["hedges"]["i think"] == 1
    assert first["metrics"]["filler_count"] is None  # typed: not measured, not zero
    nxt = d["next_round"]
    assert nxt["number"] == 2 and nxt["window_s"] == 45
    # The sample judges give every criterion 6 of 10, so the point comes first; the weak
    # words are flagged with their count.
    top = nxt["suggestions"][0]
    assert (top["id"], top["recommended"]) == ("position", True)
    weak = next(s for s in nxt["suggestions"] if s["id"] == "weak_words")
    assert weak["reason"] == "Round 1 had 8 weak words." and weak["recommended"] is False
    assert not {s["id"] for s in nxt["suggestions"]} & {"time", "fillers", "pace", "repetition"}
    r = client.post(f"/api/v1/drills/{d['session_id']}/focus", json={"round": 2, "focus": "weak_words"})
    assert r.status_code == 200 and r.json()["next_round"]["chosen_focus"] == "weak_words"
    d = typed(client, d, PLAIN)
    second = d["rounds"][1]
    assert second["focus"]["id"] == "weak_words" and second["window_s"] == 45
    assert second["focus_result"] == {
        "status": "met",
        "before": 8.0,
        "after": 0.0,
        "detail": "8 then 0 weak words.",
    }
    # What the judges were told: the prompt, the chosen structure and each round's window.
    judged = [json.loads(c.user_payload) for c in gateway.calls if c.role is AgentRole.ARTICULATION_JUDGE]
    assert [p["question"] for p in judged] == ["Should every team keep a decision log?"] * 2
    assert "Follow the structure the speaker chose" in judged[0]["objectives"][-1]
    assert [p.get("expected_answer_seconds") for p in judged] == [60, 45]


def test_focus_only_for_the_next_round_and_known_foci(client):
    d = create(client)
    sid = d["session_id"]
    assert (
        client.post(f"/api/v1/drills/{sid}/focus", json={"round": 2, "focus": "fillers"}).status_code == 409
    )
    d = typed(client, d, PLAIN)
    assert (
        client.post(f"/api/v1/drills/{sid}/focus", json={"round": 3, "focus": "fillers"}).status_code == 409
    )
    assert client.post(f"/api/v1/drills/{sid}/focus", json={"round": 2, "focus": "nope"}).status_code == 422
    ok = client.post(f"/api/v1/drills/{sid}/focus", json={"round": 2, "focus": None})
    assert ok.status_code == 200 and ok.json()["next_round"]["chosen_focus"] is None


def test_planned_rounds_end_the_plan_and_one_more_can_be_added(client):
    d = create(client, rounds=2, first_seconds=30)
    d = typed(client, d, PLAIN)
    d = typed(client, d, PLAIN)
    assert len(d["rounds"]) == 2 and d["next_round"] is None
    r = client.post(f"/api/v1/drills/{d['session_id']}/rounds")
    assert r.status_code == 200 and r.json()["planned_rounds"] == 3
    assert r.json()["next_round"]["number"] == 3 and r.json()["next_round"]["window_s"] == 30


def test_deck_prompt_text_comes_from_the_deck_not_the_request(client):
    r = client.post("/api/v1/drills", json={"prompt_id": "story-01", "prompt": "ignored"})
    assert r.status_code == 201
    d = r.json()
    assert d["prompt_source"] == "deck" and d["prompt"].startswith(
        "Tell the story of a time a plan fell apart"
    )
    assert client.post("/api/v1/drills", json={"prompt_id": "story-99"}).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"prompt": "  "},
        {"framework": "nope"},
        {"ladder": "nope"},
        {"first_seconds": 50},
        {"rounds": 7},
    ],
)
def test_bad_setups_are_refused(client, body):
    r = client.post("/api/v1/drills", json={"prompt": "Explain something", **body})
    assert r.status_code == 422


def test_a_drill_is_its_own_line_in_history_and_list(client):
    d = create(client)
    typed(client, d, PLAIN)
    drills = client.get("/api/v1/drills").json()
    assert drills[0]["session_id"] == d["session_id"] and drills[0]["rounds"] == 1
    history = client.get("/api/v1/history").json()
    item = next(i for i in history["items"] if i["id"] == d["session_id"])
    assert item["mode"] == "articulation_drill"
    # It is not offered as an ordinary practice mode, and not startable as one.
    assert "articulation_drill" not in {m["id"] for m in client.get("/api/v1/modes").json()}
    assert client.post("/api/v1/sessions", json={"mode": "articulation_drill"}).status_code == 422
    assert (
        client.get(f"/api/v1/drills/{client.post('/api/v1/sessions', json={}).json()['id']}").status_code
        == 404
    )


@needs_ffmpeg
def test_spoken_rounds_measure_time_and_check_it(client):
    d = create(client, rounds=2, first_seconds=30, ladder="compress")
    r = client.post(
        f"/api/v1/turns/{d['turn_id']}/attempts/audio", content=SPEECH, headers={"content-type": "audio/ogg"}
    )
    assert r.status_code == 202
    drain(client)
    d = client.get(f"/api/v1/drills/{d['session_id']}").json()
    first = d["rounds"][0]
    assert first["input_mode"] == "voice" and first["metrics"]["response_duration"] is not None
    assert {"time", "fillers", "pace"} <= {s["id"] for s in d["next_round"]["suggestions"]}
    client.post(f"/api/v1/drills/{d['session_id']}/focus", json={"round": 2, "focus": "time"})
    client.post(
        f"/api/v1/turns/{d['turn_id']}/attempts/audio", content=SPEECH, headers={"content-type": "audio/ogg"}
    )
    drain(client)
    second = client.get(f"/api/v1/drills/{d['session_id']}").json()["rounds"][1]
    assert second["window_s"] == 20 and second["focus_result"]["status"] in {"met", "not_met"}
