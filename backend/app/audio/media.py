"""Media validation and normalization with ffprobe/ffmpeg (spec section 5.1).

* Fixed argv only, never a shell; inputs restricted to the local ``file`` protocol.
* Validate the *actual* media with ffprobe: must contain an audio stream, size and
  duration within limits.
* Normalize to 16 kHz mono PCM WAV for STT/VAD/metrics; the original is kept for
  playback and is never modified.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_DURATION_S = 20 * 60
TARGET_RATE = 16_000
FFMPEG_TIMEOUT_S = 180


class MediaError(Exception):
    """User-visible validation error (maps to HTTP 422/413)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class MediaInfo:
    duration_s: float | None  # None when the container has no duration header
    format_name: str
    audio_codec: str
    sample_rate: int | None
    channels: int | None


def _tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise MediaError("dependency_missing", f"{name} is not installed")
    return path


async def _run(argv: list[str], timeout: float) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except (TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode or 0, out, err


async def probe(path: Path) -> MediaInfo:
    if path.stat().st_size > MAX_UPLOAD_BYTES:
        raise MediaError("too_large", "Recording is larger than 100 MB.")
    argv = [
        _tool("ffprobe"),
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        f"file:{path}",
    ]
    code, out, _ = await _run(argv, 60)
    if code != 0:
        raise MediaError("invalid_media", "The file could not be read as audio or video.")
    try:
        data = json.loads(out)
    except ValueError as exc:
        raise MediaError("invalid_media", "The file could not be read as audio or video.") from exc
    audio = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if not audio:
        raise MediaError("no_audio", "The file has no audio track.")
    fmt = data.get("format", {})
    # Browser recordings (MediaRecorder WebM) are streamed and carry no duration in
    # the header. That is not an error: the length is checked after normalization.
    duration: float | None
    try:
        duration = float(fmt.get("duration") or audio[0].get("duration") or 0) or None
    except (TypeError, ValueError):
        duration = None
    if duration is not None and duration > MAX_DURATION_S:
        raise MediaError("too_long", "Recordings are limited to 20 minutes per answer.")
    a = audio[0]
    return MediaInfo(
        duration_s=duration,
        format_name=str(fmt.get("format_name", "")),
        audio_codec=str(a.get("codec_name", "")),
        sample_rate=int(a["sample_rate"]) if a.get("sample_rate") else None,
        channels=int(a["channels"]) if a.get("channels") else None,
    )


async def normalize(src: Path, dst: Path) -> None:
    """Convert any supported input to 16 kHz mono 16-bit PCM WAV. No trimming."""
    argv = [
        _tool("ffmpeg"),
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-protocol_whitelist",
        "file",
        "-i",
        f"file:{src}",
        "-vn",
        "-sn",
        "-dn",
        "-map",
        "0:a:0",
        "-ac",
        "1",
        "-ar",
        str(TARGET_RATE),
        "-t",
        str(MAX_DURATION_S + 1),  # bound the output even if the header lied about length
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        f"file:{dst}",
    ]
    try:
        code, _, _ = await _run(argv, FFMPEG_TIMEOUT_S)
    except BaseException:
        dst.unlink(missing_ok=True)
        raise
    if code != 0 or not dst.exists():
        dst.unlink(missing_ok=True)
        raise MediaError("normalize_failed", "The recording could not be converted for analysis.")


def check_normalized_length(sample_count: int) -> int:
    """Validate the decoded length and return it in milliseconds."""
    if sample_count <= 0:
        raise MediaError("invalid_media", "The recording has no audio to analyze.")
    ms = sample_count * 1000 // TARGET_RATE
    if ms > MAX_DURATION_S * 1000:
        raise MediaError("too_long", "Recordings are limited to 20 minutes per answer.")
    return ms
