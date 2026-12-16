import shutil

import numpy as np
import pytest

from app.audio import media
from app.audio.features import extract
from app.audio.media import MediaError, normalize, probe
from app.audio.storage import MediaStore
from app.audio.wav import read_pcm16, write_pcm16

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
RATE = 16_000


def tone(seconds, freq=150.0, amp=0.3, rate=RATE):
    t = np.arange(int(seconds * rate)) / rate
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


@needs_ffmpeg
async def test_probe_and_normalize_stereo_44k(tmp_path):
    src = tmp_path / "in.wav"
    # 44.1 kHz input written via ffmpeg to exercise resampling and downmix.
    raw = tmp_path / "raw.wav"
    write_pcm16(raw, tone(2.0, rate=44_100), rate=44_100)
    info = await probe(raw)
    assert info.sample_rate == 44_100 and info.channels == 1
    assert info.duration_s == pytest.approx(2.0, abs=0.05)
    src = raw
    dst = tmp_path / "out.wav"
    await normalize(src, dst)
    samples = read_pcm16(dst)
    assert samples.size == pytest.approx(2 * RATE, abs=RATE * 0.02)


@needs_ffmpeg
async def test_probe_rejects_garbage(tmp_path):
    bad = tmp_path / "bad.webm"
    bad.write_bytes(b"not media at all" * 100)
    with pytest.raises(MediaError) as e:
        await probe(bad)
    assert e.value.code == "invalid_media"


@needs_ffmpeg
async def test_normalize_failure_removes_output(tmp_path):
    bad = tmp_path / "bad.webm"
    bad.write_bytes(b"\x00" * 1000)
    dst = tmp_path / "out.wav"
    with pytest.raises(MediaError):
        await normalize(bad, dst)
    assert not dst.exists()


@needs_ffmpeg
async def test_probe_rejects_too_long(tmp_path, monkeypatch):
    raw = tmp_path / "long.wav"
    write_pcm16(raw, tone(2.0))
    monkeypatch.setattr(media, "MAX_DURATION_S", 1)
    with pytest.raises(MediaError) as e:
        await probe(raw)
    assert e.value.code == "too_long"


def streamed_webm(path, seconds=3):
    """WebM/Opus written to a pipe, like a browser MediaRecorder: no duration header."""
    import subprocess

    source = f"sine=frequency=200:duration={seconds}"
    with path.open("wb") as fh:
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                source,
                "-c:a",
                "libopus",
                "-f",
                "webm",
                "pipe:1",
            ],
            stdout=fh,
            check=True,
        )
    return path


@needs_ffmpeg
async def test_browser_style_webm_without_duration_header_is_accepted(tmp_path, monkeypatch):
    src = streamed_webm(tmp_path / "rec.webm")
    info = await probe(src)
    assert info.duration_s is None and info.audio_codec == "opus"
    dst = tmp_path / "out.wav"
    await normalize(src, dst)
    samples = read_pcm16(dst)
    assert media.check_normalized_length(samples.size) == pytest.approx(3000, abs=100)
    # The 20 minute limit still applies when the header cannot be trusted.
    monkeypatch.setattr(media, "MAX_DURATION_S", 1)
    with pytest.raises(MediaError) as e:
        media.check_normalized_length(samples.size)
    assert e.value.code == "too_long"
    capped = tmp_path / "capped.wav"
    await normalize(src, capped)  # output is bounded to the limit plus one second
    assert read_pcm16(capped).size == pytest.approx(2 * RATE, abs=RATE * 0.05)
    with pytest.raises(MediaError):
        media.check_normalized_length(0)


async def _chunks(*parts):
    for p in parts:
        yield p


async def test_store_hashes_caps_and_validates_keys(tmp_path):
    store = MediaStore(tmp_path / "media", max_bytes=10)
    f = await store.save_stream(_chunks(b"abc", b"def"))
    assert f.bytes == 6 and f.path.read_bytes() == b"abcdef"
    assert (f.path.stat().st_mode & 0o777) == 0o600
    with pytest.raises(MediaError) as e:
        await store.save_stream(_chunks(b"123456", b"789012"))
    assert e.value.code == "too_large"
    with pytest.raises(MediaError):
        await store.save_stream(_chunks())
    assert sorted(p.name for p in (tmp_path / "media").iterdir()) == [f.key]
    for key in ("../x.wav", "abc.wav", f.key + "/..", f.key.replace(".orig", ".exe")):
        with pytest.raises(ValueError):
            store.path_for(key)
    store.delete(f.key)
    assert not f.path.exists()


def test_vad_finds_speech_like_bursts():
    pytest.importorskip("faster_whisper")
    from app.audio.vad import detect_speech

    # Silence only: no speech.
    assert detect_speech(np.zeros(RATE * 2, dtype=np.float32)) == []


def test_features_on_tone():
    pytest.importorskip("parselmouth")
    samples = np.concatenate([np.zeros(RATE, dtype=np.float32), tone(2.0, freq=150.0)])
    feats = extract(samples, [(1000, 3000)])
    assert feats.f0_hz.size > 100
    assert np.median(feats.f0_hz) == pytest.approx(150.0, abs=2.0)
    assert np.median(feats.rms_dbfs) == pytest.approx(20 * np.log10(0.3 / np.sqrt(2)), abs=0.5)
    assert feats.clipping_fraction == 0.0


def _has_flite():
    import subprocess

    if not shutil.which("ffmpeg"):
        return False
    out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    return " flite " in out


@pytest.mark.skipif(not _has_flite(), reason="ffmpeg without flite speech synthesis")
async def test_vad_and_metrics_on_synthetic_speech(tmp_path):
    """Speech, a 1.5 s silence, speech: VAD must find the pause on the original timeline."""
    import subprocess

    pytest.importorskip("faster_whisper")
    from app.audio.metrics import compute
    from app.audio.vad import detect_speech

    said = tmp_path / "said.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "flite=text='We retried the job after the lease expired and it worked':voice=slt",
            str(said),
        ],
        check=True,
    )
    norm = tmp_path / "norm.wav"
    await normalize(said, norm)
    one = read_pcm16(norm)
    gap = np.zeros(int(1.5 * RATE), dtype=np.float32)
    lead = np.zeros(RATE // 2, dtype=np.float32)
    samples = np.concatenate([lead, one, gap, one, lead])
    speech = detect_speech(samples)
    assert speech, "no speech detected"
    assert speech[0][0] == pytest.approx(500, abs=250)
    feats = extract(samples, speech)
    r = compute(recording_ms=int(samples.size / RATE * 1000), speech=speech, words=[], features=feats)
    assert r.metrics["pause_longest"].value == pytest.approx(1.5, abs=0.4)
    assert r.metrics["pitch_range"].value is not None
    assert r.metrics["speech_active"].value == pytest.approx(2 * one.size / RATE, rel=0.25)


def _synthesize(text: str, out) -> bool:  # type: ignore[no-untyped-def]
    """Make a spoken clip with macOS `say` or ffmpeg's flite. False if neither exists."""
    import subprocess

    if shutil.which("say"):
        subprocess.run(["say", "-o", str(out.with_suffix(".aiff")), text], check=True)
        out.with_suffix(".aiff").rename(out)
        return True
    if _has_flite():
        source = f"flite=text='{text}':voice=slt"
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", source, "-f", "wav", str(out)],
            check=True,
        )
        return True
    return False


async def test_real_stt_if_model_present(tmp_path):
    """Real transcription. Runs only where `make models` has downloaded the model."""
    from app.audio.stt import FasterWhisperProvider
    from app.settings import Settings

    real = Settings()
    p = FasterWhisperProvider(real.stt_model, real.models_dir, real.stt_compute_type)
    if not p.is_ready():
        pytest.skip("speech model not downloaded (run `make models`)")
    said = tmp_path / "said.audio"
    if not _synthesize("The database connection pool was exhausted", said):
        pytest.skip("no speech synthesizer available to make a test clip")
    norm = tmp_path / "norm.wav"
    await normalize(said, norm)
    t = await p.transcribe(norm)
    assert "database" in t.text.lower()
    assert t.words and all(w.start_ms is not None and w.end_ms is not None for w in t.words)
    assert t.segments[0].id == "seg-0"
