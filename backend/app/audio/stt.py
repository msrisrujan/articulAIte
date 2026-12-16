"""Local speech-to-text (spec section 5.2). No cloud STT.

``FasterWhisperProvider`` runs CTranslate2 Whisper on CPU with int8 and word
timestamps. Models are downloaded once by ``make models``; at runtime we load with
``local_files_only=True`` so nothing is fetched unexpectedly.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any, Protocol

from app.audio.transcript import Segment, TranscriptData, Word

# Whisper tends to drop disfluencies; a disfluent prompt keeps more of them. Filler
# counts remain a lower bound and the UI says so (spec 5.3).
DISFLUENT_PROMPT = "Umm, so, uh, I think, like, we, uh, we basically, um, retried the job."


class TranscriptionProvider(Protocol):
    name: str

    def is_ready(self) -> bool: ...

    async def transcribe(self, wav_path: Path, vocabulary: list[str] | None = None) -> TranscriptData: ...


def _ms(seconds: float | None) -> int | None:
    return None if seconds is None else int(round(seconds * 1000))


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class FasterWhisperProvider:
    name = "faster-whisper"

    def __init__(self, model_name: str, models_dir: Path, compute_type: str = "int8") -> None:
        self.model_name = model_name
        self.models_dir = models_dir
        self.compute_type = compute_type
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self.model_name,
                device="cpu",
                compute_type=self.compute_type,
                download_root=str(self.models_dir),
                local_files_only=True,
            )
        return self._model

    def is_ready(self) -> bool:
        """True when the model files are already on disk. Never downloads."""
        return model_is_downloaded(self.model_name, self.models_dir)

    def _run(self, wav_path: Path, vocabulary: list[str] | None) -> TranscriptData:
        model = self._load()
        prompt = DISFLUENT_PROMPT
        if vocabulary:
            prompt += " Terms: " + ", ".join(vocabulary[:40]) + "."
        segments, info = model.transcribe(
            str(wav_path),
            language="en",
            word_timestamps=True,
            vad_filter=False,  # keep the original timeline; never trim pauses away
            condition_on_previous_text=False,
            initial_prompt=prompt,
            beam_size=5,
        )
        out: list[Segment] = []
        for i, seg in enumerate(segments):
            words = [
                Word(text=w.word.strip(), start_ms=_ms(w.start), end_ms=_ms(w.end), probability=w.probability)
                for w in (seg.words or [])
                if w.word.strip()
            ]
            out.append(
                Segment(
                    id=f"seg-{i}",
                    start_ms=_ms(seg.start),
                    end_ms=_ms(seg.end),
                    text=_clean(seg.text),
                    words=words,
                )
            )
        return TranscriptData(
            text=_clean(" ".join(s.text for s in out)),
            segments=out,
            language=getattr(info, "language", None),
            provider=self.name,
            model=self.model_name,
        )

    async def transcribe(self, wav_path: Path, vocabulary: list[str] | None = None) -> TranscriptData:
        # CTranslate2 releases the GIL, so a worker thread keeps the event loop free.
        return await asyncio.to_thread(self._run, wav_path, vocabulary)


def download_model(model_name: str, models_dir: Path) -> str:
    """Explicit, user-initiated model download (`make models`)."""
    from faster_whisper import download_model as _dl

    return str(_dl(model_name, cache_dir=str(models_dir)))


def model_is_downloaded(model_name: str, models_dir: Path) -> bool:
    try:
        from faster_whisper import download_model as _dl

        _dl(model_name, cache_dir=str(models_dir), local_files_only=True)
    except Exception:  # noqa: BLE001 - missing package, missing files or no cache
        return False
    return True


FIXTURE_PROVIDER = "fixture"


class FixtureTranscriber:
    """Stand-in recognizer for automated browser tests (ARTICULAITE_STT_PROVIDER=fixture).

    It ignores what was said and returns a fixed transcript spread over the length of
    the recording. Anything evaluated from it is stored and shown as sample data.
    """

    name = FIXTURE_PROVIDER
    SENTENCES = (
        "This is a sample transcript from the test speech provider.",
        "It stands in for real speech recognition during automated tests.",
        "Nothing here reflects what was said in the recording.",
    )

    def is_ready(self) -> bool:
        return True

    async def transcribe(self, wav_path: Path, vocabulary: list[str] | None = None) -> TranscriptData:
        import wave

        with wave.open(str(wav_path), "rb") as w:
            total_ms = int(w.getnframes() / w.getframerate() * 1000)
        slot = max(total_ms // len(self.SENTENCES), 1)
        segments: list[Segment] = []
        for i, sentence in enumerate(self.SENTENCES):
            tokens = sentence.split()
            start = i * slot
            step = max(int(slot * 0.8) // len(tokens), 1)
            words = [
                Word(text=t, start_ms=start + j * step, end_ms=start + (j + 1) * step, probability=None)
                for j, t in enumerate(tokens)
            ]
            segments.append(
                Segment(id=f"seg-{i}", start_ms=start, end_ms=words[-1].end_ms, text=sentence, words=words)
            )
        return TranscriptData(
            text=" ".join(self.SENTENCES), segments=segments, language="en", provider=self.name, model=None
        )


def build_transcriber(
    provider: str, model_name: str, models_dir: Path, compute_type: str
) -> TranscriptionProvider:
    if provider == FIXTURE_PROVIDER:
        return FixtureTranscriber()
    return FasterWhisperProvider(model_name, models_dir, compute_type)
