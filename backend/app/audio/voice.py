"""Natural question voices made on this computer (ADR 0010).

Questions can be read by the browser's own voices or by Kokoro, a small open neural
text-to-speech model run locally with ONNX Runtime. Nothing is sent anywhere: the model
files are downloaded once (`make voices`) and the audio is made here and cached on disk
under a name that is a hash, so the cache holds no readable text.

Only text the app chose is ever spoken: a question as it was asked, or one of the fixed
phrases and the fixed sample below. No endpoint speaks arbitrary text.
"""

from __future__ import annotations

import hashlib
import io
import logging
import shutil
import threading
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from app.settings import Settings

log = logging.getLogger(__name__)

RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"


@dataclass(frozen=True)
class ModelFile:
    name: str
    sha256: str
    bytes: int


MODEL_FILES = (
    ModelFile(
        "kokoro-v1.0.onnx", "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5", 325_532_387
    ),
    ModelFile(
        "voices-v1.0.bin", "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d", 28_214_398
    ),
)

# English voices only: the questions are in English. (id, label shown in Settings)
VOICES: dict[str, str] = {
    "af_heart": "Heart (American, female)",
    "af_bella": "Bella (American, female)",
    "af_nicole": "Nicole (American, female, soft)",
    "af_sarah": "Sarah (American, female)",
    "af_nova": "Nova (American, female)",
    "am_michael": "Michael (American, male)",
    "am_fenrir": "Fenrir (American, male)",
    "am_puck": "Puck (American, male)",
    "am_echo": "Echo (American, male)",
    "bf_emma": "Emma (British, female)",
    "bf_isabella": "Isabella (British, female)",
    "bm_george": "George (British, male)",
    "bm_fable": "Fable (British, male)",
}
DEFAULT_VOICE = "af_heart"

SAMPLE = (
    "Hello. This is how your interview questions will sound. Take a moment, then answer when you are ready."
)
PHRASES: dict[str, str] = {
    "last_question": "That was the last question. Finish the session when you are ready.",
}
MAX_CHARS = 2000  # longer text is cut at a sentence end; questions are far shorter
CACHE_LIMIT = 400  # files kept in the cache; the oldest go first

Engine = Literal["browser", "local"]


class VoiceError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class Synthesizer(Protocol):
    def __call__(self, text: str, voice: str, speed: float) -> tuple[Any, int]: ...


def model_dir(settings: Settings) -> Path:
    return settings.models_dir / "kokoro"


def cache_dir(settings: Settings) -> Path:
    return settings.data_dir / "voice-cache"


def installed(settings: Settings) -> bool:
    folder = model_dir(settings)
    return all(
        (folder / f.name).is_file() and (folder / f.name).stat().st_size == f.bytes for f in MODEL_FILES
    )


def download(settings: Settings, fetch: Callable[[str], Any], say: Callable[[str], None] = print) -> Path:
    """Save the model files once, checking each against its published SHA-256.

    ``fetch`` opens a URL; it is passed in by `scripts/download_voice.py` so that the app
    itself holds no code that fetches an address. A file only takes its final name after
    its hash matched, so a cut-off or altered download is never used. Files already
    present with the right size are kept."""
    folder = model_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    for f in MODEL_FILES:
        target = folder / f.name
        if target.is_file() and target.stat().st_size == f.bytes:
            say(f"Already downloaded: {f.name}")
            continue
        say(f"Downloading {f.name} ({f.bytes // 1_000_000} MB) ...")
        part = folder / f"{f.name}.part"
        digest = hashlib.sha256()
        with fetch(f"{RELEASE}/{f.name}") as response, part.open("wb") as out:
            while chunk := response.read(1 << 20):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != f.sha256 or part.stat().st_size != f.bytes:
            part.unlink(missing_ok=True)
            raise VoiceError("voice_failed", f"{f.name} did not match its published checksum; not kept.")
        part.replace(target)
    return folder


def engine(settings: Settings) -> Engine:
    """The engine in use: the local voice when chosen (or left on auto) and installed."""
    if settings.voice_engine == "browser":
        return "browser"
    return "local" if settings.tts_provider == "fixture" or installed(settings) else "browser"


def _clip(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= MAX_CHARS:
        return text
    cut = text[:MAX_CHARS]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return cut[: end + 1] if end > MAX_CHARS // 2 else cut


def _wav(samples: Any, rate: int) -> bytes:
    import numpy as np

    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


class _Kokoro:
    """Loads the model once, on first use, and makes one clip at a time."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.lock = threading.Lock()
        self.model: Any = None

    def __call__(self, text: str, voice: str, speed: float) -> tuple[Any, int]:
        with self.lock:
            if self.model is None:
                from kokoro_onnx import Kokoro

                self.model = Kokoro(
                    str(self.folder / MODEL_FILES[0].name), str(self.folder / MODEL_FILES[1].name)
                )
            samples, rate = self.model.create(
                text, voice=voice, speed=speed, lang="en-us" if voice[0] == "a" else "en-gb"
            )
            return samples, int(rate)


def _fixture(text: str, voice: str, speed: float) -> tuple[Any, int]:
    """Browser tests: a short silent clip, so the audio path runs without the model."""
    import numpy as np

    return np.zeros(int(24_000 * 0.4), dtype=np.float32), 24_000


class VoiceService:
    def __init__(self, settings: Settings, synthesizer: Synthesizer | None = None) -> None:
        self.settings = settings
        self._synth: Synthesizer | None = synthesizer
        self._lock = threading.Lock()

    def _synthesizer(self) -> Synthesizer:
        if self._synth is None:
            if self.settings.tts_provider == "fixture":
                self._synth = _fixture
            else:
                if not installed(self.settings):
                    raise VoiceError(
                        "voice_not_installed", "The natural voice is not installed. Run `make voices`."
                    )
                self._synth = _Kokoro(model_dir(self.settings))
        return self._synth

    def voice_id(self) -> str:
        v = self.settings.tts_kokoro_voice
        return v if v in VOICES else DEFAULT_VOICE

    def speak(self, text: str, voice: str | None = None) -> Path:
        """Return a WAV file of ``text``, making it once and reusing it after that."""
        text = _clip(text)
        if not text:
            raise VoiceError("nothing_to_say", "There is nothing to read.")
        voice = voice if voice in VOICES else self.voice_id()
        speed = min(max(float(self.settings.tts_rate or 1.0), 0.5), 1.5)
        key = hashlib.sha256(
            f"kokoro-v1.0|{self.settings.tts_provider}|{voice}|{speed:.2f}|{text}".encode()
        ).hexdigest()
        folder = cache_dir(self.settings)
        path = folder / f"{key}.wav"
        if path.is_file():
            path.touch()
            return path
        synth = self._synthesizer()
        try:
            samples, rate = synth(text, voice, speed)
        except VoiceError:
            raise
        except Exception as exc:  # noqa: BLE001 - never log the text, only the kind of failure
            log.warning("voice synthesis failed: %s", type(exc).__name__)
            raise VoiceError("voice_failed", "The natural voice could not read this.") from exc
        data = _wav(samples, rate)
        with self._lock:
            folder.mkdir(parents=True, exist_ok=True)
            tmp = folder / f"{key}.{threading.get_ident()}.tmp"
            tmp.write_bytes(data)
            tmp.replace(path)
            self._trim(folder)
        return path

    @staticmethod
    def _trim(folder: Path) -> None:
        files = sorted(folder.glob("*.wav"), key=lambda p: p.stat().st_mtime)
        for old in files[: max(0, len(files) - CACHE_LIMIT)]:
            old.unlink(missing_ok=True)

    def clear_cache(self) -> int:
        folder = cache_dir(self.settings)
        if not folder.is_dir():
            return 0
        count = sum(1 for _ in folder.glob("*.wav"))
        shutil.rmtree(folder, ignore_errors=True)
        return count
