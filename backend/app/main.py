"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from functools import partial

from fastapi import FastAPI
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app import __version__
from app.agents.gateway import AgentGateway, build_gateway
from app.agents.runner import AgentRunner
from app.api.calibration import router as calibration_router
from app.api.drills import router as drills_router
from app.api.errors import install_error_handlers
from app.api.interviews import router as interviews_router
from app.api.knowledge import router as knowledge_router
from app.api.library import router as library_router
from app.api.maintenance import router as maintenance_router
from app.api.practice import router as practice_router
from app.api.profile import router as profile_router
from app.api.progress import router as progress_router
from app.api.routes import router
from app.api.rubrics import router as rubrics_router
from app.api.scoring import router as scoring_router
from app.api.topics import router as topics_router
from app.api.voice import router as voice_router
from app.audio.storage import MediaStore
from app.audio.stt import TranscriptionProvider, build_transcriber
from app.audio.voice import VoiceService
from app.db.session import make_engine, make_session_factory
from app.jobs.repository import JobRepository
from app.jobs.worker import Worker
from app.questions import question_bank
from app.rubrics.registry import RubricDefinition, load_rubrics
from app.security.headers import SecurityHeadersMiddleware
from app.security.local_guard import LocalGuardMiddleware, load_or_create_token
from app.services import calibration, pipeline, retention, runtime_settings, user_library
from app.services import rubrics as rubric_studio
from app.services.context import AppContext
from app.services.events import EventBus
from app.services.health import schema_problem
from app.services.practice import JOB_EVALUATE, JOB_PROCESS
from app.settings import REPO_ROOT, Settings, get_settings
from app.ui import install_ui, own_origins, ui_problem
from app.usage.ledger import UsageLedger

RUBRICS_PATH = REPO_ROOT / "config" / "rubrics.json"


def _active_rubrics(
    factory: sessionmaker[Session], seeds: dict[str, RubricDefinition]
) -> dict[str, RubricDefinition]:
    """The rubric versions new answers are scored with. Versions published in the rubric
    studio live in the database; until its schema is in place the seeds stand."""
    try:
        with factory() as db:
            return rubric_studio.active_definitions(db, seeds)
    except SQLAlchemyError:
        return dict(seeds)  # the database is not migrated yet; `schema_problem` says so at startup


def create_app(
    settings: Settings | None = None,
    gateway: AgentGateway | None = None,
    *,
    stt: TranscriptionProvider | None = None,
    start_worker: bool = True,
) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_dirs()
    engine = make_engine(settings.db_path)
    factory = make_session_factory(engine)
    token = load_or_create_token(settings.data_dir / "local-token")
    gateway = gateway or build_gateway(settings)
    runtime_settings.load_overrides(factory, settings)  # choices saved from the Settings page
    user_library.reset()
    with contextlib.suppress(SQLAlchemyError):
        user_library.refresh_from(factory)  # the topics and questions the user added (ADR 0013)
    ledger = UsageLedger(factory, settings)
    jobs = JobRepository(factory)
    seeds = {r.id: r for r in load_rubrics(RUBRICS_PATH)}
    unknown = sorted({q.rubric_id for q in question_bank()} - set(seeds))
    if unknown:
        raise RuntimeError(f"config/questions.json refers to unknown rubric(s): {', '.join(unknown)}")
    rubrics = _active_rubrics(factory, seeds)
    ctx = AppContext(
        settings=settings,
        factory=factory,
        runner=AgentRunner(gateway, ledger, settings),
        ledger=ledger,
        stt=stt
        or build_transcriber(
            settings.stt_provider, settings.stt_model, settings.models_dir, settings.stt_compute_type
        ),
        store=MediaStore(settings.media_dir),
        jobs=jobs,
        rubrics=rubrics,
        events=EventBus(factory),
        seed_rubrics=seeds,
        voice=VoiceService(settings),
    )
    worker = Worker(
        jobs,
        {
            JOB_PROCESS: partial(pipeline.process_attempt, ctx),
            JOB_EVALUATE: partial(pipeline.evaluate_attempt, ctx),
        },
    )
    ctx.wake = worker.wake
    ctx.background = start_worker

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        pipeline.recover_on_startup(ctx)
        with contextlib.suppress(SQLAlchemyError), factory() as db, db.begin():
            calibration.recover(db)
        retention.apply_audio_retention(ctx)
        tasks = (
            [asyncio.create_task(worker.run_forever()), asyncio.create_task(retention.run_daily(ctx))]
            if start_worker
            else []
        )
        try:
            yield
        finally:
            tasks += list(ctx.tasks)
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(
        title="ArticulAIte",
        version=__version__,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = factory
    app.state.gateway = gateway
    app.state.ledger = ledger
    app.state.local_token = token
    app.state.context = ctx
    app.state.worker = worker
    # With the UI served from here, the UI's own address is a page origin too.
    origins = settings.allowed_origins + (own_origins(settings.port) if settings.serve_ui else [])
    app.add_middleware(LocalGuardMiddleware, token=token, allowed_origins=origins)
    app.add_middleware(SecurityHeadersMiddleware)  # added last, so it also covers refusals
    install_error_handlers(app)
    app.include_router(router)
    app.include_router(practice_router)
    app.include_router(library_router)
    app.include_router(profile_router)
    app.include_router(interviews_router)
    app.include_router(knowledge_router)
    app.include_router(progress_router)
    app.include_router(rubrics_router)
    app.include_router(scoring_router)
    app.include_router(calibration_router)
    app.include_router(maintenance_router)
    app.include_router(voice_router)
    app.include_router(drills_router)
    app.include_router(topics_router)
    if settings.serve_ui:
        install_ui(app, settings.ui_dir)
    return app


def run() -> None:  # pragma: no cover - entry point
    import uvicorn

    s = get_settings()
    if s.host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Refusing to bind to a non-loopback address (spec section 11).")
    problem = schema_problem(s) or (ui_problem(s.ui_dir) if s.serve_ui else None)
    if problem:
        raise SystemExit(problem)
    if s.serve_ui:
        print(f"ArticulAIte is starting at http://{s.host}:{s.port}/ (Ctrl+C stops it)")
    # No access log: request addresses can hold what the user typed (a history or knowledge
    # search), and nothing the user wrote belongs in a log.
    uvicorn.run("app.main:create_app", factory=True, host=s.host, port=s.port, access_log=False)
