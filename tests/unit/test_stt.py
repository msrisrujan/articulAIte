from pathlib import Path
from types import SimpleNamespace

from app.audio.stt import FasterWhisperProvider, model_is_downloaded


class FakeModel:
    def __init__(self):
        self.kwargs = None

    def transcribe(self, path, **kwargs):
        self.kwargs = kwargs
        w = lambda t, s, e: SimpleNamespace(word=t, start=s, end=e, probability=0.9)  # noqa: E731
        segs = [
            SimpleNamespace(
                start=0.0,
                end=1.2,
                text="  Um, we   retried. ",
                words=[w(" Um,", 0.0, 0.3), w(" we", 0.4, 0.5), w(" retried.", 0.5, 1.2), w("  ", 1.2, 1.2)],
            ),
            SimpleNamespace(start=2.0, end=2.5, text=" Done.", words=None),
        ]
        return iter(segs), SimpleNamespace(language="en")


async def test_provider_maps_segments_and_words(tmp_path):
    p = FasterWhisperProvider("fake", tmp_path)
    p._model = FakeModel()
    t = await p.transcribe(Path("x.wav"), vocabulary=["idempotency", "WAL"])
    assert t.text == "Um, we retried. Done."
    assert [s.id for s in t.segments] == ["seg-0", "seg-1"]
    assert [(w.text, w.start_ms, w.end_ms) for w in t.words] == [
        ("Um,", 0, 300),
        ("we", 400, 500),
        ("retried.", 500, 1200),
    ]
    assert t.segments[1].words == [] and t.segments[1].start_ms == 2000
    k = p._model.kwargs
    assert k["vad_filter"] is False and k["word_timestamps"] is True
    assert "idempotency" in k["initial_prompt"]


def test_model_not_downloaded_is_not_ready(tmp_path):
    assert model_is_downloaded("small.en", tmp_path) is False
    assert FasterWhisperProvider("small.en", tmp_path).is_ready() is False
