"""Practice modes, pause/resume/skip/finish, feedback at the end and live events."""

import json
import shutil
from datetime import UTC, datetime, timedelta

import pytest
from conftest import drain
from sqlalchemy import select
from test_practice_api import ANSWER, start, wav_bytes

from app.agents.gateway import AgentOutcome, AgentResult
from app.db.models import PracticeSession, SessionEvent
from app.services.events import EventBus
from app.services.library import active_seconds
from app.settings import AgentRole

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def answer(client, turn_id, text=ANSWER):
    r = client.post(f"/api/v1/turns/{turn_id}/attempts/text", json={"text": text})
    assert r.status_code == 202, r.text
    return r.json()


def nxt(client, sid, kind="auto"):
    return client.post(f"/api/v1/sessions/{sid}/turns", json={"kind": kind})


def events(client, sid, after=0, **kwargs):
    r = client.get(f"/api/v1/sessions/{sid}/events", params={"follow": "false", "after": after}, **kwargs)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    out = []
    for frame in r.text.split("\n\n"):
        data = [line[6:] for line in frame.splitlines() if line.startswith("data: ")]
        if data:
            out.append(json.loads(data[0]))
    return out, r.text


def test_modes_are_listed_and_each_uses_its_own_rubric(client, gateway):
    modes = {m["id"]: m for m in client.get("/api/v1/modes").json()}
    assert set(modes) == {
        "technical_deep_dive",
        "technical_teach_back",
        "system_design_defense",
        "impromptu",
        "leadership_scenario",
        "behavioral_interview",
        "executive_briefing",
        "presentation_rehearsal",
        "mock_interview",
    }
    assert modes["impromptu"]["answer_seconds"] == [30, 60, 90] and not modes["impromptu"]["follow_ups"]
    assert modes["mock_interview"]["delayed_feedback"] and modes["mock_interview"]["question_count"] == 4
    assert "Distributed systems" in modes["technical_deep_dive"]["topics"]
    assert (
        modes["presentation_rehearsal"]["presentation"] and not modes["technical_deep_dive"]["presentation"]
    )
    assert all(m["question_count"] >= 2 for m in modes.values() if not m["presentation"])
    assert all(m["personas"][0]["label"] == m["persona_label"] for m in modes.values())
    for mode, rubric in (
        ("impromptu", "impromptu"),
        ("leadership_scenario", "leadership"),
        ("behavioral_interview", "behavioral"),
        ("technical_teach_back", "technical"),
        ("system_design_defense", "technical"),
        ("executive_briefing", "briefing"),
    ):
        s = start(client, mode=mode)
        turn = s["turns"][0]
        assert s["mode"] == mode and s["mode_label"] == modes[mode]["label"]
        assert s["persona_label"] == modes[mode]["persona_label"] and turn["rubric_id"] == rubric
        a = answer(client, turn["id"])
        drain(client)
        rep = client.get(f"/api/v1/attempts/{a['id']}").json()["evaluation"]["report"]
        assert rep["rubric"]["id"] == rubric and rep["score"]["coverage"] is not None
    assert len(client.get("/api/v1/questions", params={"mode": "impromptu"}).json()) == 5
    assert client.post("/api/v1/sessions", json={"mode": "karaoke"}).status_code == 422


def test_impromptu_answer_window_reaches_the_articulation_judge_only(client, gateway):
    s = start(client, mode="impromptu", answer_seconds=30)
    assert s["answer_seconds"] == 30 and s["follow_up_available"] is False
    assert start(client, mode="impromptu")["answer_seconds"] == 60  # the middle option by default
    bad = client.post("/api/v1/sessions", json={"mode": "impromptu", "answer_seconds": 45})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_answer_window"
    answer(client, s["turns"][0]["id"])
    drain(client)
    roles = [c.role for c in gateway.calls]
    assert AgentRole.DOMAIN_JUDGE not in roles  # the impromptu rubric has no domain criteria
    art = next(c for c in gateway.calls if c.role is AgentRole.ARTICULATION_JUDGE)
    assert json.loads(art.user_payload)["expected_answer_seconds"] == 30
    r = nxt(client, s["id"], "follow_up")
    assert r.status_code == 409 and r.json()["code"] == "follow_up_limit"


def test_mock_interview_holds_all_feedback_until_finish(client, gateway):
    s = start(client, mode="mock_interview")
    sid, first = s["id"], s["turns"][0]
    assert s["feedback_policy"] == "end" and s["feedback_deferred"] is True
    assert first["rubric_id"] == "behavioral" and first["objectives"] == []  # no hints
    assert s["questions_remaining"] == 3 and s["next_kind"] == "follow_up"
    a = answer(client, first["id"])
    assert a["status"] == "TRANSCRIBED" and a["awaiting_end"] is True and a["evaluation"] is None
    assert drain(client) == 0 and gateway.calls == []  # nothing is judged yet
    r = client.post(f"/api/v1/attempts/{a['id']}/evaluate")
    assert r.status_code == 409 and r.json()["code"] == "feedback_deferred"
    report = client.get(f"/api/v1/sessions/{sid}/report").json()
    assert report["feedback_deferred"] is True and report["turns"][0]["report"] is None
    assert report["turns"][0]["score"] is None and report["criteria_summary"] == []
    assert client.get(f"/api/v1/sessions/{sid}/export").status_code == 409

    # The interview asks one follow-up, then moves to the next planned question.
    s = nxt(client, sid).json()
    follow = s["turns"][1]
    assert follow["is_follow_up"] and follow["objectives"] == [] and follow["rubric_id"] == "behavioral"
    call = gateway.calls[-1]
    payload = json.loads(call.user_payload)
    assert call.role is AgentRole.INTERVIEWER and payload["weakest_areas"] == []
    assert payload["persona"]["role"] == "Hiring manager" and s["next_kind"] == "new"
    blocked = nxt(client, sid)
    assert blocked.status_code == 409 and blocked.json()["code"] == "turn_open"
    answer(client, follow["id"])
    s = nxt(client, sid).json()
    assert s["turns"][2]["rubric_id"] == "technical" and not s["turns"][2]["is_follow_up"]
    assert s["questions_remaining"] == 2
    answer(client, s["turns"][2]["id"])

    done = client.post(f"/api/v1/sessions/{sid}/finish").json()
    assert done["status"] == "COMPLETED" and done["feedback_deferred"] is False
    assert done["turns"][0]["objectives"]  # visible once the interview is over
    assert drain(client) == 3
    report = client.get(f"/api/v1/sessions/{sid}/report").json()
    assert report["awaiting_feedback"] == 0 and report["feedback_deferred"] is False
    assert [t["rubric"]["id"] for t in report["turns"]] == ["behavioral", "behavioral", "technical"]
    assert all(t["report"]["is_fixture"] and t["is_fixture"] for t in report["turns"])
    groups = {(g["rubric_id"], g["input_mode"]): g for g in report["criteria_summary"]}
    assert set(groups) == {("behavioral", "text"), ("technical", "text")}
    own = next(c for c in groups[("behavioral", "text")]["criteria"] if c["id"] == "personal_ownership")
    assert own == {"id": "personal_ownership", "name": own["name"], "mean": 6.0, "count": 2}
    # A finished session still accepts a retake, and it is judged straight away.
    again = answer(client, first["id"], ANSWER + " I owned the rollout myself.")
    assert again["status"] == "EVALUATING" and drain(client) == 1


@needs_ffmpeg
def test_spoken_answer_in_a_delayed_session_waits_and_hides_measurements(client, gateway):
    s = start(client, mode="technical_deep_dive", feedback_at_end=True)
    assert s["feedback_policy"] == "end"
    turn = s["turns"][0]
    a = client.post(f"/api/v1/turns/{turn['id']}/attempts/audio", content=wav_bytes()).json()
    assert drain(client) == 1  # processed, not evaluated
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "TRANSCRIBED" and a["awaiting_end"] and a["transcript"]["origin"] == "asr"
    assert a["metrics"] is None and a["evaluation"] is None and gateway.calls == []
    client.post(f"/api/v1/sessions/{s['id']}/finish")
    assert drain(client) == 1
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "EVALUATED" and a["metrics"]["metrics"]["response_duration"]["value"]
    # Modes without the choice ignore the flag.
    assert start(client, mode="impromptu", feedback_at_end=True)["feedback_policy"] == "immediate"


def test_interview_continues_when_the_follow_up_cannot_be_written(client, gateway):
    s = start(client, mode="mock_interview")
    answer(client, s["turns"][0]["id"])

    async def down(call):
        return AgentResult(
            outcome=AgentOutcome.ERROR, role=call.role, prompt_version=call.prompt_version, model=None
        )

    gateway.run = down
    r = nxt(client, s["id"])
    assert r.status_code == 201, r.text
    turns = r.json()["turns"]
    assert len(turns) == 2 and not turns[1]["is_follow_up"] and turns[1]["rubric_id"] == "technical"
    # Asked for explicitly, the failure is reported instead.
    answer(client, turns[1]["id"])
    r = nxt(client, s["id"], "follow_up")
    assert r.status_code == 502 and r.json()["code"] == "interviewer_unavailable"


def test_follow_ups_stop_after_two_in_a_row(client):
    s = start(client)
    sid, turn_id = s["id"], s["turns"][0]["id"]
    for _ in range(2):
        answer(client, turn_id)
        drain(client)
        s = nxt(client, sid, "follow_up").json()
        turn_id = s["turns"][-1]["id"]
    assert s["follow_up_available"] is False
    answer(client, turn_id)
    drain(client)
    r = nxt(client, sid, "follow_up")
    assert r.status_code == 409 and r.json()["code"] == "follow_up_limit"
    s = nxt(client, sid).json()  # auto moves on to a new question
    assert not s["turns"][-1]["is_follow_up"] and s["follow_up_available"] is True


def test_pause_blocks_answers_until_resume(client):
    s = start(client)
    sid, turn = s["id"], s["turns"][0]
    paused = client.post(f"/api/v1/sessions/{sid}/pause").json()
    assert paused["status"] == "PAUSED"
    assert client.post(f"/api/v1/sessions/{sid}/pause").json()["status"] == "PAUSED"  # idempotent
    r = client.post(f"/api/v1/turns/{turn['id']}/attempts/text", json={"text": ANSWER})
    assert r.status_code == 409 and r.json()["code"] == "session_paused"
    assert client.post(f"/api/v1/turns/{turn['id']}/skip").json()["code"] == "session_paused"
    assert nxt(client, sid).json()["code"] == "session_paused"
    assert client.post(f"/api/v1/sessions/{sid}/resume").json()["status"] == "ACTIVE"
    answer(client, turn["id"])
    client.post(f"/api/v1/sessions/{sid}/pause")
    assert client.post(f"/api/v1/sessions/{sid}/finish").json()["status"] == "COMPLETED"
    r = client.post(f"/api/v1/sessions/{sid}/resume")
    assert r.status_code == 409 and r.json()["code"] == "invalid_state"
    assert client.post("/api/v1/sessions/nope/pause").status_code == 404


def test_skip_is_explicit_and_final(client):
    s = start(client)
    sid, turn = s["id"], s["turns"][0]
    s = client.post(f"/api/v1/turns/{turn['id']}/skip").json()
    assert s["turns"][0]["status"] == "SKIPPED"
    assert client.post(f"/api/v1/turns/{turn['id']}/skip").status_code == 200  # idempotent
    r = client.post(f"/api/v1/turns/{turn['id']}/attempts/text", json={"text": ANSWER})
    assert r.status_code == 409 and r.json()["code"] == "turn_skipped"
    r = nxt(client, sid, "follow_up")
    assert r.status_code == 409 and r.json()["code"] == "not_answered"
    s = nxt(client, sid).json()
    second = s["turns"][1]
    answer(client, second["id"])
    drain(client)
    r = client.post(f"/api/v1/turns/{second['id']}/skip")
    assert r.status_code == 409 and r.json()["code"] in ("already_answered", "invalid_state")
    report = client.get(f"/api/v1/sessions/{sid}/report").json()
    assert report["turns"][0]["status"] == "SKIPPED" and report["turns"][0]["score"] is None


def test_events_are_ordered_resumable_and_carry_no_content(client):
    s = start(client)
    sid, turn = s["id"], s["turns"][0]
    answer(client, turn["id"])
    drain(client)
    client.post(f"/api/v1/sessions/{sid}/pause")
    client.post(f"/api/v1/sessions/{sid}/resume")
    client.post(f"/api/v1/sessions/{sid}/finish")
    evs, raw = events(client, sid)
    assert [e["sequence"] for e in evs] == list(range(1, len(evs) + 1))
    assert [e["type"] for e in evs] == [
        "session.updated",
        "question.ready",
        "transcript.ready",
        "job.started",
        "evaluation.scored",
        "evaluation.ready",
        "report.ready",
        "session.updated",
        "session.updated",
        "session.updated",
    ]
    assert evs[1]["turn_id"] == turn["id"] and evs[3]["job_id"] and evs[4]["data"]["run_id"]
    assert evs[4]["data"]["run_id"] == evs[5]["data"]["run_id"]  # quick feedback, then the full report
    assert [e["data"]["status"] for e in evs if e["type"] == "session.updated"] == [
        "ACTIVE",
        "PAUSED",
        "ACTIVE",
        "COMPLETED",
    ]
    assert all(set(e) >= {"event_id", "type", "session_id", "sequence", "timestamp", "data"} for e in evs)
    assert raw.startswith("retry: ") and "idempotency" not in raw and turn["question_text"][:30] not in raw
    # A reconnecting client continues after the last event it saw.
    assert client.get(f"/api/v1/sessions/{sid}").json()["last_event_sequence"] == 10
    later, _ = events(client, sid, headers={"Last-Event-ID": "7"})
    assert [e["sequence"] for e in later] == [8, 9, 10]
    assert [e["sequence"] for e in events(client, sid, after=8)[0]] == [9, 10]
    assert client.get("/api/v1/sessions/nope/events").status_code == 404


async def test_event_stream_delivers_new_events_and_heartbeats(client, factory):
    sid = start(client)["id"]
    bus = EventBus(factory)
    stream = bus.stream(sid, after=2, heartbeat_s=0.05)
    assert (await anext(stream)).startswith("retry:")
    assert await anext(stream) == ": keep-alive\n\n"  # nothing new yet
    with factory() as db, db.begin():
        bus.add(db, sid, "session.updated", status="PAUSED")
    frame = await anext(stream)
    assert frame.startswith("id: 3\nevent: session.updated\n") and '"status": "PAUSED"' in frame
    await stream.aclose()
    assert not bus._waiters  # the subscription is released
    with factory() as db, db.begin(), pytest.raises(ValueError):
        bus.add(db, sid, "made.up")


def test_practice_time_excludes_paused_stretches(client, factory):
    sid = start(client)["id"]
    client.post(f"/api/v1/sessions/{sid}/pause")
    client.post(f"/api/v1/sessions/{sid}/resume")
    t0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    with factory() as db, db.begin():
        session = db.get(PracticeSession, sid)
        session.created_at = t0
        rows = db.scalars(
            select(SessionEvent)
            .where(SessionEvent.session_id == sid, SessionEvent.type == "session.updated")
            .order_by(SessionEvent.sequence)
        ).all()
        # started 12:00, paused 12:05, resumed 12:30
        for row, minutes in zip(rows, (0, 5, 30), strict=True):
            row.timestamp = t0 + timedelta(minutes=minutes)
    with factory() as db:
        session = db.get(PracticeSession, sid)
        assert active_seconds(db, session, now=t0 + timedelta(minutes=40)) == 15 * 60
        session.ended_at = t0 + timedelta(minutes=32)
        assert active_seconds(db, session, now=t0 + timedelta(hours=5)) == 7 * 60
