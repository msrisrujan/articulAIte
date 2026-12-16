"""Shared application services, built once in ``create_app``."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.agents.runner import AgentRunner
from app.audio.storage import MediaStore
from app.audio.stt import TranscriptionProvider
from app.audio.voice import VoiceService
from app.jobs.repository import JobRepository
from app.rubrics.registry import RubricDefinition
from app.services.events import EventBus
from app.settings import Settings
from app.usage.ledger import UsageLedger


@dataclass
class AppContext:
    settings: Settings
    factory: sessionmaker[Session]
    runner: AgentRunner
    ledger: UsageLedger
    stt: TranscriptionProvider
    store: MediaStore
    jobs: JobRepository
    # The version of each rubric that new answers are scored with: the newest version
    # published in the rubric studio, or the one from config/rubrics.json while there is none.
    rubrics: dict[str, RubricDefinition]
    events: EventBus
    wake: Callable[[], None] = field(default=lambda: None)  # nudge the job worker
    # The rubrics exactly as config/rubrics.json defines them. Never edited by the app.
    seed_rubrics: dict[str, RubricDefinition] = field(default_factory=dict)
    # Long-running work that must not hold up the job worker (a calibration run). Off in
    # tests, which run such work by hand.
    background: bool = True
    tasks: set[asyncio.Task[None]] = field(default_factory=set)
    # How the SDK's own session transcripts are listed and deleted. None uses the SDK's
    # functions; tests put stand-ins here so they never look at a real Claude folder.
    sdk_list_sessions: Callable[..., list[Any]] | None = None
    sdk_delete_session: Callable[..., None] | None = None
    # Natural question voices made on this computer (ADR 0010).
    voice: VoiceService | None = None
