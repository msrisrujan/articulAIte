import numpy as np
import pytest

from app.audio.features import FrameFeatures
from app.audio.metrics import compute, norm_token
from app.audio.transcript import Word
from app.audio.vad import merge_intervals


def words(texts, start=0, step=400):
    return [
        Word(text=t, start_ms=start + i * step, end_ms=start + i * step + 300) for i, t in enumerate(texts)
    ]


def test_merge_intervals():
    assert merge_intervals([(500, 900), (0, 100), (100, 200), (850, 1000), (5, 5)]) == [(0, 200), (500, 1000)]
    assert merge_intervals([(0, 100), (150, 200)], gap_ms=60) == [(0, 200)]


def test_norm_token():
    assert norm_token("Um,") == "um"
    assert norm_token("Don't!") == "don't"
    assert norm_token("...") == ""


def test_pace_known_duration():
    # 60 lexical words over a 30 s speech span with 20 s active speech.
    speech = [(1000, 11000), (21000, 31000)]
    r = compute(recording_ms=32000, speech=speech, words=words(["word"] * 60), features=None)
    m = r.metrics
    assert m["gross_wpm"].value == 120.0
    assert m["articulation_rate"].value == 180.0
    assert m["leading_silence"].value == 1.0
    assert m["trailing_silence"].value == 1.0
    assert m["pause_count"].value == 1
    assert m["pause_longest"].value == 10.0
    assert m["pause_ratio"].value == pytest.approx(0.333, abs=1e-3)


def test_pause_threshold():
    speech = [(0, 1000), (1499, 2000), (2500, 3000)]  # gaps 499 ms and 500 ms
    m = compute(recording_ms=3000, speech=speech, words=words(["a"] * 5), features=None).metrics
    assert m["pause_count"].value == 1
    assert m["pause_count"].spans == [{"start_ms": 2000, "end_ms": 2500}]


def test_fillers_and_candidates():
    w = words(["Um,", "so", "we", "uh", "you", "know", "shipped", "it"])
    m = compute(recording_ms=5000, speech=[(0, 4000)], words=w, features=None).metrics
    assert m["filler_count"].value == 2
    assert m["filler_rate"].value == 25.0
    assert m["filler_rate"].reason and "Lower bound" in m["filler_rate"].reason
    texts = sorted(s["text"] for s in m["filler_candidates"].spans)
    assert texts == ["so", "you know"]
    # Fillers are not counted as lexical words for pace.
    assert m["gross_wpm"].value == pytest.approx(6 / (4000 / 60000), abs=0.1)


def test_repetitions():
    w = words(["we", "we", "retried", "the", "job", "the", "job", "today"])
    m = compute(recording_ms=5000, speech=[(0, 4000)], words=w, features=None).metrics
    assert m["repetitions"].value == 2
    assert [s["text"] for s in m["repetitions"].spans] == ["we we", "the job the job"]


def test_no_words_is_none_not_zero():
    r = compute(recording_ms=5000, speech=[(0, 4000)], words=[], features=None)
    m = r.metrics
    for key in ("gross_wpm", "articulation_rate", "filler_rate", "filler_count", "repetitions"):
        assert m[key].value is None, key
        assert m[key].reason
    assert "no word timings" in r.low_evidence


def test_no_speech_is_none():
    r = compute(recording_ms=5000, speech=[], words=[], features=None)
    for key in ("speech_span", "pause_count", "pause_ratio", "pause_longest", "gross_wpm"):
        assert r.metrics[key].value is None, key
    assert "less than 5 seconds of speech" in r.low_evidence


def test_pitch_needs_enough_frames_and_energy():
    few = FrameFeatures(np.full(10, 120.0), np.array([]), 0.0)
    m = compute(recording_ms=5000, speech=[(0, 4000)], words=words(["a"]), features=few).metrics
    assert m["pitch_range"].value is None
    assert m["energy_median"].value is None and m["energy_range"].value is None

    f0 = np.concatenate([np.full(50, 100.0), np.full(50, 200.0)])
    feats = FrameFeatures(f0, np.linspace(-40, -20, 100), 0.02)
    r = compute(recording_ms=5000, speech=[(0, 4000)], words=words(["a"]), features=feats)
    assert r.metrics["pitch_range"].value == pytest.approx(12.0, abs=0.01)
    assert r.metrics["energy_range"].value == pytest.approx(16.0, abs=0.1)
    assert "audio clipping" in r.low_evidence


def test_partial_timing_flags_low_evidence():
    w = words(["a"] * 20) + [Word(text="b", start_ms=None, end_ms=None)] * 10
    r = compute(recording_ms=20000, speech=[(0, 19000)], words=w, features=None)
    assert r.quality["timing_coverage"] == pytest.approx(0.667, abs=1e-3)
    assert "word timings incomplete" in r.low_evidence
    assert r.as_json()["version"] == "1.0.0"
