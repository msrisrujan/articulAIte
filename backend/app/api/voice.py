"""Spoken questions made on this computer (ADR 0010).

Only text the app chose can be spoken: a question as it was asked in a session, one of
the fixed phrases, or the fixed sample. There is no endpoint that reads arbitrary text.
"""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import FileResponse

from app.api import deps
from app.api.errors import ApiError
from app.audio import voice
from app.audio.voice import VoiceError, VoiceService
from app.db.models import PracticeSession, Turn
from app.services.context import AppContext

router = APIRouter(prefix="/api/v1")
ContextDep = Annotated[AppContext, Depends(deps.context)]
VoiceId = Annotated[str | None, Query(pattern=r"^[a-z]{2}_[a-z]{2,20}$")]


def _service(ctx: AppContext) -> VoiceService:
    if ctx.voice is None or voice.engine(ctx.settings) != "local":
        raise ApiError(
            409,
            "voice_not_installed",
            "The natural voice is not in use. Run `make voices` and choose it in Settings.",
        )
    return ctx.voice


async def _audio(service: VoiceService, text: str, voice_id: str | None = None) -> FileResponse:
    try:
        path = await asyncio.to_thread(service.speak, text, voice_id)
    except VoiceError as exc:
        status = 409 if exc.code == "voice_not_installed" else 422 if exc.code == "nothing_to_say" else 500
        raise ApiError(status, exc.code, exc.message, retryable=status == 500) from exc
    # The same address gives a different clip after a voice or speed change: always revalidate.
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-cache"})


@router.get("/turns/{turn_id}/question-audio", response_class=FileResponse)
async def question_audio(turn_id: Annotated[str, Path(max_length=36)], ctx: ContextDep) -> FileResponse:
    """The question of a turn, read by the natural voice."""
    service = _service(ctx)
    with ctx.factory() as db:
        turn = db.get(Turn, turn_id)
        if turn is None:
            raise ApiError(404, "not_found", "Question not found.")
        session = db.get(PracticeSession, turn.session_id)
        own = ((session.blueprint_json or {}).get("drill") or {}).get("prompt_source") if session else None
        if turn.kind == "drill" and own != "deck":
            # A drill prompt the speaker typed is their text, not the app's: never spoken.
            raise ApiError(404, "not_found", "Only the app's own prompts are read aloud.")
        text = turn.question_text
    return await _audio(service, text)


@router.get("/voice/sample", response_class=FileResponse)
async def voice_sample(
    ctx: ContextDep, voice_id: Annotated[VoiceId, Query(alias="voice")] = None
) -> FileResponse:
    """A fixed sentence in one of the natural voices, for choosing a voice in Settings."""
    if voice_id is not None and voice_id not in voice.VOICES:
        raise ApiError(404, "not_found", "No such voice.")
    return await _audio(_service(ctx), voice.SAMPLE, voice_id)


@router.get("/voice/phrases/{name}", response_class=FileResponse)
async def voice_phrase(
    name: Annotated[str, Path(pattern=r"^[a-z_]{1,40}$")], ctx: ContextDep
) -> FileResponse:
    """One of the app's fixed spoken phrases, such as the end of a hands-free session."""
    text = voice.PHRASES.get(name)
    if text is None:
        raise ApiError(404, "not_found", "No such phrase.")
    return await _audio(_service(ctx), text)
