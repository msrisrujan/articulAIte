"""The natural question voice (ADR 0010): local only, app-chosen text only, cached under hashed names."""

from __future__ import annotations

import hashlib
import io
import logging
import wave
from pathlib import Path

import pytest
from test_practice_api import start

from app.audio import voice
from app.audio.voice import ModelFile, VoiceError, VoiceService
from app.settings import Settings


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings(data_dir=tmp_path / "data", tts_provider="fixture")
    s.ensure_dirs()
    return s


def _seconds(body: bytes) -> float:
    with wave.open(io.BytesIO(body)) as w:
        assert w.getnchannels() == 1 and w.getsampwidth() == 2
        return w.getnframes() / w.getframerate()


def test_a_question_is_read_by_the_local_voice_and_reused(client, settings):
    turn = start(client, topic="Distributed systems")["turns"][0]
    r = client.get(f"/api/v1/turns/{turn['id']}/question-audio")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert _seconds(r.content) > 0
    cached = list(voice.cache_dir(settings).glob("*.wav"))
    assert len(cached) == 1
    # The cache name is a hash: no question text sits in a file name.
    assert len(cached[0].stem) == 64 and turn["question_text"][:12] not in cached[0].name
    assert client.get(f"/api/v1/turns/{turn['id']}/question-audio").content == r.content
    assert len(list(voice.cache_dir(settings).glob("*.wav"))) == 1
    assert client.get("/api/v1/turns/no-such-turn/question-audio").status_code == 404


def test_only_fixed_phrases_and_known_voices_can_be_spoken(client):
    assert client.get("/api/v1/voice/sample").status_code == 200
    assert client.get("/api/v1/voice/sample?voice=bm_george").status_code == 200
    assert client.get("/api/v1/voice/sample?voice=zz_nobody").status_code == 404
    assert client.get("/api/v1/voice/sample?voice=../../etc").status_code == 422
    assert client.get("/api/v1/voice/phrases/last_question").status_code == 200
    assert client.get("/api/v1/voice/phrases/anything_else").status_code == 404
    # There is no route that reads text the caller supplies.
    assert client.get("/api/v1/voice/say?text=hello").status_code == 404
    assert client.post("/api/v1/voice/sample", json={"text": "hello"}).status_code == 405


def test_choosing_the_browser_voice_turns_the_local_voice_off(client):
    turn = start(client, topic="Distributed systems")["turns"][0]
    assert client.get("/api/v1/settings").json()["playback"]["engine"] == "local"
    playback = client.put("/api/v1/settings", json={"voice_engine": "browser"}).json()["playback"]
    assert playback["engine"] == "browser" and playback["voice_engine"] == "browser"
    r = client.get(f"/api/v1/turns/{turn['id']}/question-audio")
    assert r.status_code == 409 and r.json()["code"] == "voice_not_installed"


def test_without_the_model_files_questions_stay_on_browser_voices(tmp_path):
    s = Settings(data_dir=tmp_path / "data")
    assert voice.engine(s) == "browser" and not voice.installed(s)
    with pytest.raises(VoiceError) as err:
        VoiceService(s).speak("Tell me about a hard decision.")
    assert err.value.code == "voice_not_installed"
    folder = voice.model_dir(s)
    folder.mkdir(parents=True)
    for f in voice.MODEL_FILES:
        (folder / f.name).write_bytes(b"x")  # wrong size: an interrupted download
    assert voice.engine(s) == "browser"


def test_cleanup_and_delete_everything_remove_spoken_questions(client, settings):
    turn = start(client, topic="Distributed systems")["turns"][0]
    client.get(f"/api/v1/turns/{turn['id']}/question-audio")
    client.get("/api/v1/voice/sample")
    assert client.post("/api/v1/data/cleanup").json()["voice_clips_deleted"] == 2
    assert not voice.cache_dir(settings).exists()
    client.get("/api/v1/voice/sample")
    assert client.post("/api/v1/data/purge", json={"confirm": "DELETE ALL"}).status_code == 200
    assert not list(voice.cache_dir(settings).glob("*.wav"))


@pytest.mark.security
def test_a_failed_synthesis_never_logs_the_text(tmp_path, caplog):
    s = Settings(data_dir=tmp_path / "data")

    def broken(text: str, voice_id: str, speed: float):  # type: ignore[no-untyped-def]
        raise RuntimeError(f"could not read {text}")

    service = VoiceService(s, synthesizer=broken)
    with caplog.at_level(logging.DEBUG), pytest.raises(VoiceError) as err:
        service.speak("My salary at Acme was 412,000.")
    assert err.value.code == "voice_failed"
    assert "412,000" not in caplog.text and "Acme" not in caplog.text and "RuntimeError" in caplog.text


def test_long_text_is_cut_at_a_sentence_and_speed_follows_settings(tmp_path):
    seen: list[tuple[str, str, float]] = []

    def record(text: str, voice_id: str, speed: float):  # type: ignore[no-untyped-def]
        seen.append((text, voice_id, speed))
        return [0.0] * 2400, 24_000

    s = Settings(data_dir=tmp_path / "data", tts_rate=1.2, tts_kokoro_voice="am_michael")
    service = VoiceService(s, synthesizer=record)
    service.speak(("A sentence here. " * 300).strip(), voice="not_a_voice")
    text, voice_id, speed = seen[0]
    assert len(text) <= voice.MAX_CHARS and text.endswith(".") and voice_id == "am_michael" and speed == 1.2
    with pytest.raises(VoiceError):
        service.speak("   ")


def test_download_keeps_a_file_only_when_its_checksum_matches(tmp_path, monkeypatch):
    s = Settings(data_dir=tmp_path / "data")
    good, bad = b"model bytes", b"tampered!!!"
    files = (ModelFile("kokoro-v1.0.onnx", hashlib.sha256(good).hexdigest(), len(good)),)
    monkeypatch.setattr(voice, "MODEL_FILES", files)
    with pytest.raises(VoiceError):
        voice.download(s, fetch=lambda url: io.BytesIO(bad), say=lambda _: None)
    assert not any(voice.model_dir(s).iterdir())  # nothing half-written is left behind
    urls: list[str] = []

    def fetch(url: str) -> io.BytesIO:
        urls.append(url)
        return io.BytesIO(good)

    voice.download(s, fetch=fetch, say=lambda _: None)
    assert (voice.model_dir(s) / "kokoro-v1.0.onnx").read_bytes() == good
    assert urls == [f"{voice.RELEASE}/kokoro-v1.0.onnx"] and urls[0].startswith("https://github.com/")
    voice.download(s, fetch=fetch, say=lambda _: None)  # already there: not fetched again
    assert len(urls) == 1
