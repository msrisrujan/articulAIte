import io
import json
import shutil
import wave

import numpy as np
import pytest
from conftest import drain

from app.agents.gateway import AgentOutcome, AgentResult
from app.settings import AgentRole

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
ANSWER = (
    "We generate an idempotency key before the first attempt. "
    "The provider returns the original result on a repeated charge. "
    "We record the outcome under a unique constraint in the same transaction."
)


def wav_bytes(seconds=14.0, rate=44_100):
    t = np.arange(int(seconds * rate)) / rate
    pcm = (0.2 * np.sin(2 * np.pi * 180 * t) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def start(client, **body):
    r = client.post("/api/v1/sessions", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_text_answer_reaches_a_labelled_fixture_report(client):
    s = start(client, topic="Distributed systems")
    turn = s["turns"][0]
    assert turn["question_id"] == "tech_idempotent_retries" and s["gateway_mode"] == "mock"
    r = client.post(f"/api/v1/turns/{turn['id']}/attempts/text", json={"text": ANSWER})
    assert r.status_code == 202
    a = r.json()
    assert a["status"] == "EVALUATING" and a["transcript"]["origin"] == "text_input"
    assert [x["id"] for x in a["transcript"]["segments"]] == ["seg-0", "seg-1", "seg-2"]
    assert drain(client) == 1
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "EVALUATED" and a["metrics"] is None and a["audio"] is None
    rep = a["evaluation"]["report"]
    assert a["evaluation"]["is_fixture"] is True and rep["is_fixture"] is True
    assert rep["rubric"] == {"id": "technical", "version": "0.1.0", "status": "draft", "role_level": None}
    delivery = next(c for c in rep["criteria"] if c["id"] == "delivery")
    assert delivery["applicable"] is False and delivery["score"] is None  # not assessed, not zero
    assert rep["score"]["published"] and rep["score"]["final"] == pytest.approx(60.0)
    assert rep["score"]["coverage"] == pytest.approx(1.0)
    for c in rep["criteria"]:
        if c["score"] is not None:
            assert c["evidence"] and c["evidence"][0]["quote"] in ANSWER
    assert rep["coach"]["headline"].startswith("Sample data")
    # Quick feedback: the same judgments, picked by code, labelled as sample data too.
    quick = a["quick"]
    assert quick["run_id"] == a["evaluation"]["run_id"] and quick["is_fixture"] is True
    assert not quick["pending"]
    assert quick["score"]["final"] == rep["score"]["final"] and rep["quick"]["fixes"] == quick["fixes"]
    assert quick["fixes"], "the sample judges leave room to improve"
    assert all(f["score"] is None or f["score"] < 8 for f in quick["fixes"])
    s = client.get(f"/api/v1/sessions/{s['id']}").json()
    assert s["turns"][0]["status"] == "EVALUATED"
    assert s["turns"][0]["attempts"][0]["final_score"] == pytest.approx(60.0)
    # Mock calls reserve nothing: no model was used.
    assert s["usage"]["session_used_usd_estimate"] == 0


@needs_ffmpeg
def test_voice_answer_transcript_metrics_and_seekable_evidence(client):
    s = start(client)
    turn = s["turns"][0]
    r = client.post(
        f"/api/v1/turns/{turn['id']}/attempts/audio",
        content=wav_bytes(),
        headers={"content-type": "audio/wav", "Idempotency-Key": "k1"},
    )
    assert r.status_code == 202, r.text
    a = r.json()
    assert a["status"] == "UPLOADED" and a["audio"]["url"] is None
    # A retried upload with the same key returns the same attempt, not a second one.
    again = client.post(
        f"/api/v1/turns/{turn['id']}/attempts/audio",
        content=wav_bytes(1.0),
        headers={"Idempotency-Key": "k1"},
    )
    assert again.json()["id"] == a["id"]
    assert drain(client) == 2  # process, then evaluate
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "EVALUATED", a
    assert a["audio"]["duration_ms"] == pytest.approx(14_000, abs=50)
    assert a["transcript"]["origin"] == "asr" and a["transcript"]["revision"] == 1
    m = a["metrics"]
    assert m["version"] == "1.0.0" and m["metrics"]["response_duration"]["value"] == pytest.approx(
        14.0, abs=0.1
    )
    assert m["metrics"]["filler_count"]["value"] == 1  # the fake transcript has one "Um"
    # Evidence quotes carry word-level timestamps from the original recording.
    rep = a["evaluation"]["report"]
    ev = next(c for c in rep["criteria"] if c["id"] == "correctness")["evidence"][0]
    assert ev["segment_id"] == "seg-0" and ev["start_ms"] == 1000 and ev["end_ms"] == 1000 + 7 * 400 + 300
    assert ev["id"]
    # Playback is by id, supports seeking, and never exposes a path.
    audio = client.get(a["audio"]["url"], headers={"Range": "bytes=0-99"})
    assert (
        audio.status_code == 206
        and audio.headers["content-type"] == "audio/wav"
        and len(audio.content) == 100
    )
    dumped = json.dumps(a)
    assert "/data/" not in dumped and ".wav" not in dumped and ".orig" not in dumped
    assert client.get("/api/v1/audio/does-not-exist").status_code == 404


@needs_ffmpeg
def test_browser_recording_without_duration_header_reaches_a_report(client, tmp_path):
    from test_audio import streamed_webm

    turn = start(client)["turns"][0]
    body = streamed_webm(tmp_path / "rec.webm", seconds=14).read_bytes()
    a = client.post(
        f"/api/v1/turns/{turn['id']}/attempts/audio",
        content=body,
        headers={"content-type": "audio/webm;codecs=opus"},
    ).json()
    drain(client)
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "EVALUATED", a["error_code"]
    assert a["audio"]["duration_ms"] == pytest.approx(14_000, abs=100)
    assert a["evaluation"]["report"]["score"]["coverage"] is not None


@needs_ffmpeg
def test_transcript_correction_is_a_new_revision_and_leaves_metrics_alone(client):
    turn = start(client)["turns"][0]
    a = client.post(f"/api/v1/turns/{turn['id']}/attempts/audio", content=wav_bytes()).json()
    drain(client)
    before = client.get(f"/api/v1/attempts/{a['id']}").json()
    r = client.post(
        f"/api/v1/attempts/{a['id']}/transcript",
        json={"segments": [{"id": "seg-1", "text": "The queue is at-least-once so we dedupe with the key."}]},
    )
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["transcript"]["revision"] == 2 and after["transcript"]["origin"] == "user_edit"
    assert after["transcript_revisions"] == 2 and after["evaluation_is_stale"] is True
    seg = after["transcript"]["segments"][1]
    assert seg["edited"] is True and seg["words"] == [] and seg["start_ms"] == 6000
    assert after["transcript"]["segments"][0] == before["transcript"]["segments"][0]
    assert after["metrics"] == before["metrics"]  # delivery metrics come from the recording only
    assert (
        client.post(
            f"/api/v1/attempts/{a['id']}/transcript", json={"segments": [{"id": "seg-9", "text": "x"}]}
        ).status_code
        == 422
    )
    # Re-evaluating uses the corrected text; evidence from an edited segment is flagged.
    assert client.post(f"/api/v1/attempts/{a['id']}/evaluate").status_code == 202
    assert client.post(f"/api/v1/attempts/{a['id']}/evaluate").status_code == 409  # already running
    drain(client)
    final = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert final["status"] == "EVALUATED" and final["evaluation_is_stale"] is False
    assert final["evaluation"]["run_id"] != before["evaluation"]["run_id"]
    evidence = [
        e
        for c in final["evaluation"]["report"]["criteria"]
        for e in c["evidence"]
        if e["segment_id"] == "seg-1"
    ]
    assert evidence and all(e["edited"] for e in evidence)
    assert final["metrics"] == before["metrics"]


@needs_ffmpeg
def test_bad_audio_and_missing_speech_model_fail_clearly(client):
    s = start(client)
    turn = s["turns"][0]
    a = client.post(f"/api/v1/turns/{turn['id']}/attempts/audio", content=b"definitely not audio" * 50).json()
    drain(client)
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "FAILED" and a["error_code"] == "invalid_media" and a["error_message"]
    assert a["evaluation"] is None
    assert list(client.app.state.context.store.root.iterdir()) == []  # unusable uploads are not kept
    assert client.post(f"/api/v1/turns/{turn['id']}/attempts/audio", content=b"").status_code == 422
    # A failed attempt does not block trying again.
    client.app.state.context.stt.ready = False
    b = client.post(f"/api/v1/turns/{turn['id']}/attempts/audio", content=wav_bytes(2.0)).json()
    drain(client)
    b = client.get(f"/api/v1/attempts/{b['id']}").json()
    assert (
        b["status"] == "FAILED" and b["error_code"] == "stt_not_ready" and "make models" in b["error_message"]
    )


def test_guards_busy_attempt_token_and_idempotent_text(client):
    turn = start(client)["turns"][0]
    url = f"/api/v1/turns/{turn['id']}/attempts/text"
    first = client.post(url, json={"text": ANSWER}, headers={"Idempotency-Key": "abc"}).json()
    assert (
        client.post(url, json={"text": ANSWER}, headers={"Idempotency-Key": "abc"}).json()["id"]
        == first["id"]
    )
    busy = client.post(url, json={"text": ANSWER})
    assert busy.status_code == 409 and busy.json()["code"] == "attempt_busy"
    assert client.post(url, json={"text": "   "}).status_code in (409, 422)
    no_token = client.post(url, json={"text": ANSWER}, headers={"x-articulaite-token": "wrong"})
    assert no_token.status_code in (401, 403)
    assert client.get("/api/v1/attempts/nope").status_code == 404
    assert client.post("/api/v1/sessions", json={"question_id": "missing"}).status_code == 404
    assert client.post("/api/v1/sessions", json={"difficulty": 9}).status_code == 422


def test_next_question_follow_up_and_session_end(client, gateway):
    s = start(client)
    sid, turn = s["id"], s["turns"][0]
    # A follow-up needs an evaluated answer first.
    assert client.post(f"/api/v1/sessions/{sid}/turns", json={"kind": "follow_up"}).status_code == 409
    client.post(f"/api/v1/turns/{turn['id']}/attempts/text", json={"text": ANSWER})
    drain(client)
    r = client.post(f"/api/v1/sessions/{sid}/turns", json={"kind": "follow_up"})
    assert r.status_code == 201, r.text
    s = r.json()
    assert len(s["turns"]) == 2 and s["turns"][1]["is_follow_up"] and s["turns"][1]["objectives"]
    call = next(c for c in gateway.calls if c.role is AgentRole.INTERVIEWER)
    payload = json.loads(call.user_payload)
    assert payload["weakest_areas"] and payload["transcript_segments"][0]["id"] == "seg-0"
    # A follow-up has no answer key; it can still be evaluated.
    client.post(f"/api/v1/turns/{s['turns'][1]['id']}/attempts/text", json={"text": ANSWER})
    drain(client)
    domain = [c for c in gateway.calls if c.role is AgentRole.DOMAIN_JUDGE][-1]
    assert json.loads(domain.user_payload)["answer_key"] is None
    remaining = s["questions_remaining"]
    for _ in range(remaining):
        r = client.post(f"/api/v1/sessions/{sid}/turns", json={"kind": "new"})
        assert r.status_code == 201
        # The next question waits until this one is answered or skipped.
        blocked = client.post(f"/api/v1/sessions/{sid}/turns", json={"kind": "new"})
        assert blocked.status_code == 409 and blocked.json()["code"] == "turn_open"
        assert client.post(f"/api/v1/turns/{r.json()['turns'][-1]['id']}/skip").status_code == 200
    out = client.post(f"/api/v1/sessions/{sid}/turns", json={"kind": "new"})
    assert out.status_code == 409 and out.json()["code"] == "no_more_questions"
    ids = [
        t["question_id"] for t in client.get(f"/api/v1/sessions/{sid}").json()["turns"] if t["question_id"]
    ]
    assert len(ids) == len(set(ids))
    done = client.post(f"/api/v1/sessions/{sid}/finish").json()
    assert done["status"] == "COMPLETED" and done["ended_at"] and done["next_kind"] is None
    assert client.post(f"/api/v1/sessions/{sid}/finish").json()["status"] == "COMPLETED"  # idempotent
    assert client.post(f"/api/v1/sessions/{sid}/turns", json={"kind": "new"}).status_code == 409


def test_plan_limit_leaves_answer_retryable(client, gateway):
    turn = start(client)["turns"][0]
    original = gateway.run

    async def limited(call):
        return AgentResult(
            outcome=AgentOutcome.USAGE_LIMITED, role=call.role, prompt_version=call.prompt_version, model=None
        )

    gateway.run = limited
    a = client.post(f"/api/v1/turns/{turn['id']}/attempts/text", json={"text": ANSWER}).json()
    drain(client)
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "TRANSCRIBED" and a["error_code"] == "plan_usage_limited"
    assert a["evaluation"] is None and "usage limit" in a["error_message"]
    gateway.run = original
    assert client.post(f"/api/v1/attempts/{a['id']}/evaluate").status_code == 202
    drain(client)
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "EVALUATED" and a["error_code"] is None


@needs_ffmpeg
def test_model_outage_keeps_the_recording_and_does_not_duplicate_the_answer(client, gateway):
    """Spec Phase 1: a provider outage preserves the recording; a retry is the same answer."""
    session = start(client)
    turn = session["turns"][0]
    original = gateway.run

    async def down(call):
        return AgentResult(
            outcome=AgentOutcome.ERROR, role=call.role, prompt_version=call.prompt_version, model=None
        )

    gateway.run = down
    r = client.post(f"/api/v1/turns/{turn['id']}/attempts/audio", content=wav_bytes())
    assert r.status_code == 202, r.text
    drain(client)
    a = client.get(f"/api/v1/attempts/{r.json()['id']}").json()
    # Nothing was judged, and everything recorded and measured locally is still there.
    assert a["status"] == "TRANSCRIBED" and a["error_code"] and a["evaluation"] is None
    assert a["transcript"]["origin"] == "asr" and a["metrics"]["metrics"]["response_duration"]["value"]
    assert client.get(a["audio"]["url"], headers={"Range": "bytes=0-9"}).status_code == 206

    gateway.run = original
    assert client.post(f"/api/v1/attempts/{a['id']}/evaluate").status_code == 202
    drain(client)
    after = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert after["status"] == "EVALUATED" and after["error_code"] is None
    # Same answer, same recording, same measurements: the retry made nothing new.
    assert after["audio"]["url"] == a["audio"]["url"]
    assert after["metrics"] == a["metrics"] and after["transcript"] == a["transcript"]
    attempts = client.get(f"/api/v1/sessions/{session['id']}").json()["turns"][0]["attempts"]
    assert [x["id"] for x in attempts] == [a["id"]]


def test_handler_crash_marks_attempt_failed_not_stuck(client, gateway):
    turn = start(client)["turns"][0]

    async def boom(call):
        raise RuntimeError("secret transcript text must not be logged")

    gateway.run = boom
    a = client.post(f"/api/v1/turns/{turn['id']}/attempts/text", json={"text": ANSWER}).json()
    drain(client)
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "TRANSCRIBED" and a["error_code"] == "evaluation_error"


def test_restart_recovers_interrupted_work(client):
    from app.services.pipeline import recover_on_startup

    ctx = client.app.state.context
    turn = start(client)["turns"][0]
    a = client.post(f"/api/v1/turns/{turn['id']}/attempts/text", json={"text": ANSWER}).json()
    # The process "dies" while the job is running: the lease is still valid.
    job = ctx.jobs.claim("dead-worker", lease_s=900)
    assert job is not None
    assert drain(client) == 0  # nothing can pick it up while the stale lease holds
    assert recover_on_startup(ctx) == (1, 0)
    assert client.get(f"/api/v1/attempts/{a['id']}").json()["status"] == "EVALUATING"
    assert drain(client) == 1
    assert client.get(f"/api/v1/attempts/{a['id']}").json()["status"] == "EVALUATED"

    # A job that keeps dying is given up on, and the answer becomes retryable instead of stuck.
    assert client.post(f"/api/v1/attempts/{a['id']}/evaluate").status_code == 202
    for _ in range(2):  # evaluation jobs allow two attempts
        assert ctx.jobs.claim("dead-worker", lease_s=900) is not None
        recovered = recover_on_startup(ctx)
    assert recovered == (1, 1)
    after = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert after["status"] == "TRANSCRIBED" and after["error_code"] == "evaluation_error"
    assert after["evaluation"]["report"] is not None  # the earlier completed feedback is still shown
    assert client.post(f"/api/v1/attempts/{a['id']}/evaluate").status_code == 202
    drain(client)
    assert client.get(f"/api/v1/attempts/{a['id']}").json()["status"] == "EVALUATED"


def test_openapi_lists_practice_routes(client):
    paths = client.get("/api/openapi.json").json()["paths"]
    for p in (
        "/api/v1/sessions",
        "/api/v1/turns/{turn_id}/attempts/audio",
        "/api/v1/attempts/{attempt_id}/transcript",
        "/api/v1/sessions/{session_id}/events",
        "/api/v1/sessions/{session_id}/report",
        "/api/v1/sessions/{session_id}/export",
        "/api/v1/turns/{turn_id}/comparison",
        "/api/v1/history",
        "/api/v1/modes",
    ):
        assert p in paths
