"""History, session report, retake comparison, export, deletion and settings."""

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import FakeStt, drain
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_modes_api import answer
from test_practice_api import ANSWER, start, wav_bytes

from app.agents.fixtures import default_fixtures
from app.agents.gateway import MockGateway
from app.db.models import AudioAsset, Job, SessionEvent, Transcript, UsageEvent
from app.main import create_app
from app.services import retention
from app.settings import Settings

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
FIXTURE_AUDIO = Path(__file__).resolve().parents[1] / "fixtures" / "speech_idempotency.ogg"


def speak(client, turn_id, body=None):
    r = client.post(f"/api/v1/turns/{turn_id}/attempts/audio", content=body or wav_bytes())
    assert r.status_code == 202, r.text
    drain(client)
    return client.get(f"/api/v1/attempts/{r.json()['id']}").json()


def media_files(client):
    return sorted(p.name for p in client.app.state.context.store.root.iterdir())


def test_history_lists_filters_and_searches(client):
    tech = start(client, topic="Distributed systems")
    answer(client, tech["turns"][0]["id"])
    drain(client)
    lead = start(client, mode="leadership_scenario")
    client.post(f"/api/v1/sessions/{lead['id']}/finish")
    page = client.get("/api/v1/history").json()
    assert page["total"] == 2 and [i["id"] for i in page["items"]] == [lead["id"], tech["id"]]
    item = page["items"][1]
    assert item["mode_label"] == "Technical deep dive" and item["status"] == "ACTIVE"
    assert item["answered_count"] == 1 and item["turn_count"] == 1 and item["is_fixture"] is True
    assert item["scores"] == [{"final": pytest.approx(60.0), "coverage": pytest.approx(1.0)}]
    assert item["first_question"] == tech["turns"][0]["question_text"]
    assert page["items"][0]["scores"] == [] and page["items"][0]["answered_count"] == 0

    def ids(**params):
        r = client.get("/api/v1/history", params=params)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]]

    assert ids(mode="leadership_scenario") == [lead["id"]]
    assert ids(status="COMPLETED") == [lead["id"]] and ids(status="ACTIVE") == [tech["id"]]
    assert ids(q="REDELIVER the job") == [tech["id"]] and ids(q="no such words") == []
    assert ids(q="%") == []  # wildcards in the search box are plain text
    assert ids(limit=1) == [lead["id"]] and ids(limit=1, offset=1) == [tech["id"]]
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    assert ids(since=tomorrow) == [] and len(ids(since=yesterday, until=tomorrow)) == 2
    assert client.get("/api/v1/history", params={"mode": "karaoke"}).status_code == 422
    assert client.get("/api/v1/history", params={"status": "DRAFT"}).status_code == 422


@needs_ffmpeg
def test_retakes_compare_only_like_with_like(client):
    s = start(client, question_id="tech_idempotent_retries")
    turn = s["turns"][0]
    first = answer(client, turn["id"])
    drain(client)
    second = answer(client, turn["id"], ANSWER + " We also alert on duplicate keys.")
    drain(client)
    spoken = speak(client, turn["id"])
    spoken_again = speak(client, turn["id"])
    cmp = client.get(f"/api/v1/turns/{turn['id']}/comparison").json()
    rows = cmp["attempts"]
    assert [r["attempt_id"] for r in rows] == [first["id"], second["id"], spoken["id"], spoken_again["id"]]
    assert rows[0]["delta"] is None and rows[0]["comparable_with_previous"] is False
    assert rows[1]["comparable_with_previous"] is True and rows[1]["delta"]["final"] == 0.0
    assert rows[1]["delta"]["criteria"]["correctness"] == 0.0 and rows[1]["metrics"] == {}
    # Typed and spoken answers are never compared with each other.
    assert rows[2]["comparable_with_previous"] is False and rows[2]["delta"] is None
    assert rows[3]["comparable_with_previous"] is True
    assert rows[3]["delta"]["metrics"]["response_duration"] == 0.0
    assert "delivery" in rows[3]["criteria"] and "delivery" not in rows[1]["criteria"]
    assert cmp["criterion_names"]["correctness"] and cmp["question_text"] == turn["question_text"]
    # The same seed question in a later session joins the same comparison.
    other = start(client, question_id="tech_idempotent_retries")
    third = answer(client, other["turns"][0]["id"])
    drain(client)
    rows = client.get(f"/api/v1/turns/{other['turns'][0]['id']}/comparison").json()["attempts"]
    assert len(rows) == 5 and rows[-1]["attempt_id"] == third["id"]
    assert rows[-1]["session_id"] == other["id"] and rows[-1]["comparable_with_previous"] is False
    assert client.get("/api/v1/turns/nope/comparison").status_code == 404


@needs_ffmpeg
def test_export_markdown_and_json_have_the_report_but_no_storage_details(client):
    s = start(client)
    turn = s["turns"][0]
    speak(client, turn["id"])
    nxt = client.post(f"/api/v1/sessions/{s['id']}/turns", json={"kind": "new"}).json()
    client.post(f"/api/v1/turns/{nxt['turns'][1]['id']}/skip")
    md = client.get(f"/api/v1/sessions/{s['id']}/export")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert md.headers["content-disposition"].startswith('attachment; filename="practice-')
    text = md.text
    assert text.startswith("# Technical deep dive practice session")
    assert turn["question_text"] in text and "Sample data (mock mode): not a real assessment." in text
    assert "**Score: " in text and "| Technical correctness | 6 / 10 | 20 |" in text and "Skipped." in text
    assert "### Transcript (as recognized)" in text and FakeStt.SEGMENTS[0][0] in text
    assert "### Delivery measurements" in text and "(0:01)" in text  # evidence keeps its timestamp
    js = client.get(f"/api/v1/sessions/{s['id']}/export", params={"format": "json"})
    data = js.json()
    assert (
        js.headers["content-type"] == "application/json" and data["export"]["format"] == "articulaite-session"
    )
    assert data["turns"][0]["transcript"]["segments"][0]["start_ms"] == 1000
    assert data["turns"][0]["metrics"]["version"] == "1.0.0" and data["turns"][1]["transcript"] is None
    for body in (text, js.text):
        assert "/data/" not in body and ".wav" not in body and ".orig" not in body
    assert client.get(f"/api/v1/sessions/{s['id']}/export", params={"format": "pdf"}).status_code == 422
    assert client.get("/api/v1/sessions/nope/export").status_code == 404


@needs_ffmpeg
def test_deleted_recording_is_gone_but_feedback_stays(client):
    turn = start(client)["turns"][0]
    a = speak(client, turn["id"])
    url = a["audio"]["url"]
    assert client.get(url).status_code == 200 and len(media_files(client)) == 2
    r = client.delete(f"/api/v1/attempts/{a['id']}/audio")
    assert r.status_code == 400 and r.json()["code"] == "confirmation_required"
    assert len(media_files(client)) == 2
    after = client.delete(f"/api/v1/attempts/{a['id']}/audio", params={"confirm": "true"}).json()
    assert after["audio"] == {"id": a["audio"]["id"], "duration_ms": a["audio"]["duration_ms"], "url": None,
                              "deleted": True}  # fmt: skip
    assert media_files(client) == [] and client.get(url).status_code == 404
    assert after["transcript"] == a["transcript"] and after["metrics"] == a["metrics"]
    assert after["evaluation"]["report"] == a["evaluation"]["report"]
    again = client.delete(f"/api/v1/attempts/{a['id']}/audio", params={"confirm": "true"})
    assert again.status_code == 200  # repeating it is harmless
    typed = answer(client, start(client)["turns"][0]["id"])
    r = client.delete(f"/api/v1/attempts/{typed['id']}/audio", params={"confirm": "true"})
    assert r.status_code == 409 and r.json()["code"] == "attempt_busy"
    drain(client)
    assert (
        client.delete(f"/api/v1/attempts/{typed['id']}/audio", params={"confirm": "true"}).status_code == 404
    )


@needs_ffmpeg
def test_deleting_a_session_removes_everything_derived_from_it(client, factory):
    keep = start(client)
    answer(client, keep["turns"][0]["id"])
    drain(client)
    s = start(client)
    a = speak(client, s["turns"][0]["id"])
    busy = answer(client, s["turns"][0]["id"])  # still waiting for the worker
    assert client.delete(f"/api/v1/sessions/{s['id']}").json()["code"] == "confirmation_required"
    r = client.delete(f"/api/v1/sessions/{s['id']}", params={"confirm": "true"})
    assert r.status_code == 409 and r.json()["code"] == "session_busy"
    drain(client)
    assert client.get(f"/api/v1/attempts/{busy['id']}").json()["status"] == "EVALUATED"
    r = client.delete(f"/api/v1/sessions/{s['id']}", params={"confirm": "true"})
    assert r.status_code == 200 and r.json() == {"deleted_sessions": 1, "deleted_recordings": 1}
    assert media_files(client) == []
    for url in (f"/api/v1/sessions/{s['id']}", f"/api/v1/attempts/{a['id']}", a["audio"]["url"],
                f"/api/v1/sessions/{s['id']}/report", f"/api/v1/sessions/{s['id']}/events"):  # fmt: skip
        assert client.get(url).status_code == 404
    assert [i["id"] for i in client.get("/api/v1/history").json()["items"]] == [keep["id"]]
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(AudioAsset)) == 0
        assert db.scalar(select(func.count()).select_from(Transcript)) == 1  # the other session's
        assert db.scalar(select(func.count()).select_from(Job).where(Job.session_id == s["id"])) == 0
        assert (
            db.scalar(
                select(func.count()).select_from(SessionEvent).where(SessionEvent.session_id == s["id"])
            )
            == 0
        )
    assert client.delete(f"/api/v1/sessions/{s['id']}", params={"confirm": "true"}).status_code == 404
    # The other session is untouched.
    assert client.get(f"/api/v1/sessions/{keep['id']}/report").json()["turns"][0]["report"]


@needs_ffmpeg
def test_purge_needs_the_exact_phrase_and_keeps_settings_and_usage(client, factory):
    for _ in range(2):
        speak(client, start(client)["turns"][0]["id"])
    client.put("/api/v1/settings", json={"tts_rate": 0.9})
    with factory() as db:
        usage_rows = db.scalar(select(func.count()).select_from(UsageEvent))
    assert usage_rows
    r = client.post("/api/v1/data/purge", json={"confirm": "delete all"})
    assert r.status_code == 400 and client.get("/api/v1/history").json()["total"] == 2
    topic = client.post("/api/v1/topics", json={"name": "Kubernetes", "kind": "technical"}).json()
    assert topic["id"].startswith("ut_")
    r = client.post("/api/v1/data/purge", json={"confirm": "DELETE ALL"})
    assert r.json() == {
        "deleted_sessions": 2,
        "deleted_recordings": 2,
        "deleted_plans": 0,
        "deleted_facts": 0,
        "deleted_stories": 0,
        "deleted_sources": 0,
        "deleted_goals": 0,
        "deleted_topics": 1,
        "deleted_orphan_files": 0,
        "deleted_sdk_transcripts": 0,
        "backups_kept": 0,
    }
    assert client.get("/api/v1/history").json() == {"items": [], "total": 0} and media_files(client) == []
    assert client.get("/api/v1/settings").json()["playback"]["rate"] == 0.9
    with factory() as db:
        # The usage log is what the daily guard counts, so it outlives the sessions.
        assert db.scalar(select(func.count()).select_from(UsageEvent)) == usage_rows
        assert db.scalar(select(func.count()).select_from(UsageEvent).where(UsageEvent.session_id.is_(None)))


def test_settings_are_editable_validated_and_survive_a_restart(client, settings):
    before = client.get("/api/v1/settings").json()
    assert before["usage_caps"]["session_usd_estimate"] == 2.0 and before["audio_retention_days"] is None
    assert before["playback"]["hands_free_pause_s"] == 6.0  # long enough to think mid-answer
    assert before["speech"] == {
        "provider": "faster_whisper",
        "model": "small.en",
        "models": ["tiny.en", "base.en", "small.en", "medium.en"],
    }
    r = client.put(
        "/api/v1/settings",
        json={
            "session_usage_cap_usd": 3,
            "daily_usage_cap_usd": 12,
            "auto_read_questions": True,
            "tts_voice": "Samantha",
            "tts_rate": 1.1,
            "hands_free": True,
            "hands_free_pause_s": 2.5,
            "voice_engine": "browser",
            "tts_kokoro_voice": "bm_george",
            "audio_retention_days": 30,
            "stt_model": "base.en",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["usage_caps"]["session_usd_estimate"] == 3 and body["usage_caps"]["daily_usd_estimate"] == 12
    assert body["playback"] == {
        "auto_read_questions": True,
        "voice": "Samantha",
        "rate": 1.1,
        "hands_free": True,
        "hands_free_pause_s": 2.5,
        "engine": "browser",
        "voice_engine": "browser",
        "natural_voice": "bm_george",
        "natural_voices": body["playback"]["natural_voices"],
        "natural_installed": False,
    }
    assert {"id": "bm_george", "label": "George (British, male)"} in body["playback"]["natural_voices"]
    assert body["audio_retention_days"] == 30 and body["speech"]["model"] == "base.en"
    assert client.app.state.context.stt.model_name == "base.en"
    assert start(client)["usage"]["session_cap_usd_estimate"] == 3
    # Invalid changes are refused as a whole.
    for bad in (
        {"session_usage_cap_usd": 20},  # larger than the daily guard
        {"daily_usage_cap_usd": 1},  # smaller than the session guard
        {"tts_rate": 5},
        {"hands_free_pause_s": 0.5},  # would end an answer at every breath
        {"hands_free_pause_s": 30},
        {"hands_free_pause_s": 15.5},  # the slider stops at 15
        {"voice_engine": "cloud"},
        {"tts_kokoro_voice": "zz_nobody"},  # not one of the natural voices
        {"tts_kokoro_voice": "../x"},
        {"stt_model": "large-v3"},
        {"gateway_mode": "sdk"},  # not editable here
        {"audio_retention_days": 0},
    ):
        assert client.put("/api/v1/settings", json=bad).status_code == 422, bad
    assert client.get("/api/v1/settings").json() == body
    assert (
        client.put("/api/v1/settings", json={"keep_audio_forever": True}).json()["audio_retention_days"]
        is None
    )
    assert "token" not in json.dumps(body).lower() and "key" not in json.dumps(body).lower()
    # A new process with default environment settings picks the saved choices up again.
    fresh = Settings(data_dir=settings.data_dir)
    app = create_app(fresh, MockGateway(default_fixtures()), stt=FakeStt(), start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        again = c.get("/api/v1/settings").json()
    assert again["usage_caps"]["session_usd_estimate"] == 3 and again["playback"]["voice"] == "Samantha"
    assert again["speech"]["model"] == "base.en" and again["audio_retention_days"] is None


@needs_ffmpeg
def test_recordings_older_than_the_retention_setting_are_deleted(client):
    ctx = client.app.state.context
    a = speak(client, start(client)["turns"][0]["id"])
    assert retention.apply_audio_retention(ctx) == 0  # no retention limit set: keep
    client.put("/api/v1/settings", json={"audio_retention_days": 7})
    assert retention.apply_audio_retention(ctx, now=datetime.now(UTC) + timedelta(days=6)) == 0
    assert client.get(a["audio"]["url"]).status_code == 200
    assert retention.apply_audio_retention(ctx, now=datetime.now(UTC) + timedelta(days=8)) == 1
    after = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert after["audio"]["deleted"] and after["audio"]["url"] is None and media_files(client) == []
    assert after["transcript"] and after["metrics"] and after["evaluation"]["report"]
    assert retention.apply_audio_retention(ctx, now=datetime.now(UTC) + timedelta(days=9)) == 0


@needs_ffmpeg
def test_committed_speech_clip_runs_through_to_an_evidence_report(client):
    """Real audio (synthetic speech, Opus in Ogg) through normalization, speech
    detection, measurements and the evidence report. Recognition is the stand-in here;
    the real recognizer is exercised by test_audio where the model is installed."""
    turn = start(client)["turns"][0]
    a = speak(client, turn["id"], FIXTURE_AUDIO.read_bytes())
    assert a["status"] == "EVALUATED", a["error_code"]
    assert a["audio"]["duration_ms"] == pytest.approx(12_000, abs=300)
    m = a["metrics"]["metrics"]
    assert m["response_duration"]["value"] == pytest.approx(12.0, abs=0.3)
    assert 4.0 < m["speech_active"]["value"] <= 12.1  # speech was detected in the clip
    assert m["pitch_median"]["value"] is not None
    ev = a["evaluation"]["report"]["criteria"][0]["evidence"][0]
    assert ev["start_ms"] is not None and ev["quote"]
    assert client.get(a["audio"]["url"], headers={"Range": "bytes=0-9"}).status_code == 206


@needs_ffmpeg
def test_test_speech_provider_is_labelled_and_never_a_real_assessment(tmp_path):
    from tests_support import migrate_to

    s = Settings(data_dir=tmp_path / "data", stt_provider="fixture")
    s.ensure_dirs()
    migrate_to(s.db_path)

    class RealLooking(MockGateway):
        """A gateway whose results are not marked as fixtures, as the SDK gateway's are."""

        async def run(self, call):  # type: ignore[no-untyped-def]
            result = await super().run(call)
            result.is_fixture = False
            return result

    app = create_app(s, RealLooking(default_fixtures()), start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.headers["x-articulaite-token"] = app.state.local_token
        stt = next(x for x in c.get("/api/v1/health").json()["checks"] if x["name"] == "speech_to_text")
        assert stt["status"] == "warn" and "sample text" in stt["detail"]
        a = speak(c, start(c)["turns"][0]["id"])
        assert a["status"] == "EVALUATED" and a["sample_transcript"] is True
        assert "sample transcript" in a["transcript"]["text"]
        assert a["evaluation"]["is_fixture"] is True and a["evaluation"]["report"]["is_fixture"] is True
        assert any("test speech provider" in n for n in a["evaluation"]["report"]["notes"])
        typed = answer(c, start(c)["turns"][0]["id"])
        drain(c)
        typed = c.get(f"/api/v1/attempts/{typed['id']}").json()
        assert typed["sample_transcript"] is False and typed["evaluation"]["is_fixture"] is False
