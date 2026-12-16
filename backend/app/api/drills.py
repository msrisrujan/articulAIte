"""Articulation trainer API (ADR 0011): options, prompts, drills, rounds and focus."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api import deps
from app.api.errors import ApiError
from app.db.models import PracticeSession
from app.domain import drill as rules
from app.drill_prompts import prompt_deck
from app.services import drill
from app.services.context import AppContext
from app.services.practice import PracticeError

router = APIRouter(prefix="/api/v1")
ContextDep = Annotated[AppContext, Depends(deps.context)]


def _api(exc: PracticeError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


# --- Views ------------------------------------------------------------------------------


class FrameworkStep(BaseModel):
    label: str
    hint: str


class FrameworkView(BaseModel):
    id: str
    name: str
    best_for: str
    steps: list[FrameworkStep]


class Choice(BaseModel):
    id: str
    label: str


class FocusView(BaseModel):
    id: str
    label: str
    instruction: str


class DrillOptions(BaseModel):
    frameworks: list[FrameworkView]
    ladders: list[Choice]
    windows: list[int]
    min_rounds: int
    max_rounds: int
    categories: list[Choice]
    foci: list[FocusView]


class PromptView(BaseModel):
    id: str
    category: str
    category_label: str
    text: str


class FocusResultView(BaseModel):
    status: Literal["met", "improved", "not_met", "unknown"]
    before: float | None
    after: float | None
    detail: str


class WordingView(BaseModel):
    version: str
    word_count: int
    sentence_count: int
    weak_word_count: int
    weak_words_per_100: float | None
    hedges: dict[str, int]
    empty_words: dict[str, int]
    repeated_openers: dict[str, int]
    longest_sentence_words: int | None
    long_sentences: int
    top_opener_count: int


class RoundView(BaseModel):
    number: int
    attempt_id: str
    status: str
    input_mode: str
    window_s: int
    focus: FocusView | None
    focus_result: FocusResultView | None
    is_fixture: bool
    final_score: float | None
    criteria: dict[str, int | None]
    metrics: dict[str, float | None]
    wording: WordingView | None
    outline: list[str]
    headline: str | None


class Suggestion(BaseModel):
    id: str
    label: str
    instruction: str
    reason: str | None
    recommended: bool


class NextRound(BaseModel):
    number: int
    window_s: int
    chosen_focus: str | None
    suggestions: list[Suggestion]


class DrillView(BaseModel):
    session_id: str
    turn_id: str
    status: str
    prompt: str
    prompt_source: Literal["deck", "own"]
    framework: FrameworkView
    ladder: str
    planned_rounds: int
    can_add_round: bool
    rounds: list[RoundView]
    next_round: NextRound | None
    criterion_names: dict[str, str]


class DrillSummary(BaseModel):
    session_id: str
    prompt: str
    status: str
    rounds: int
    planned_rounds: int
    created_at: str


# --- Requests ---------------------------------------------------------------------------


class CreateDrill(BaseModel):
    """A prompt from the deck (``prompt_id``) or one the speaker typed (``prompt``)."""

    prompt_id: str | None = Field(default=None, max_length=20)
    prompt: str | None = Field(default=None, max_length=500)
    framework: str = Field(default="prep", max_length=40)
    rounds: int = Field(default=3, ge=rules.MIN_ROUNDS, le=rules.MAX_ROUNDS)
    first_seconds: int = Field(default=60, ge=10, le=600)
    ladder: str = Field(default="steady", max_length=20)


class ChooseFocus(BaseModel):
    round: int = Field(ge=2, le=rules.MAX_EXTRA_ROUNDS)
    focus: str | None = Field(default=None, max_length=40)


# --- Routes -----------------------------------------------------------------------------


def _drill_session(db: Session, session_id: str) -> PracticeSession:
    row = db.get(PracticeSession, session_id)
    if row is None or not drill.is_drill(row):
        raise ApiError(404, "not_found", "Drill not found.")
    return row


@router.get("/drills/options")
async def drill_options() -> DrillOptions:
    deck = prompt_deck()
    return DrillOptions(
        frameworks=[
            FrameworkView(
                id=f.id,
                name=f.name,
                best_for=f.best_for,
                steps=[FrameworkStep(label=a, hint=b) for a, b in f.steps],
            )
            for f in rules.FRAMEWORKS.values()
        ],
        ladders=[Choice(id=k, label=v) for k, v in rules.LADDERS.items()],
        windows=list(rules.WINDOWS),
        min_rounds=rules.MIN_ROUNDS,
        max_rounds=rules.MAX_ROUNDS,
        categories=[Choice(id=k, label=v) for k, v in deck.categories.items()],
        foci=[FocusView(id=f.id, label=f.label, instruction=f.instruction) for f in rules.FOCI.values()],
    )


@router.get("/drills/prompt")
async def drill_prompt(
    category: Annotated[str | None, Query(max_length=20)] = None,
    exclude: Annotated[str | None, Query(max_length=20)] = None,
) -> PromptView:
    """A prompt from the deck, picked at random (optionally from one category)."""
    deck = prompt_deck()
    if category is not None and category not in deck.categories:
        raise ApiError(404, "not_found", "No such category.")
    p = deck.pick(category, exclude)
    return PromptView(id=p.id, category=p.category, category_label=deck.categories[p.category], text=p.text)


@router.get("/drills")
async def list_drills(ctx: ContextDep) -> list[DrillSummary]:
    with ctx.factory() as db:
        return [DrillSummary.model_validate(d) for d in drill.recent_drills(db)]


@router.post("/drills", status_code=201)
async def create_drill(body: CreateDrill, ctx: ContextDep) -> DrillView:
    with ctx.factory() as db, db.begin():
        try:
            session = drill.create_drill(
                db,
                ctx.rubrics,
                prompt_id=body.prompt_id,
                prompt_text=body.prompt,
                framework=body.framework,
                rounds=body.rounds,
                first_seconds=body.first_seconds,
                ladder=body.ladder,
                usage_cap_usd=ctx.settings.session_usage_cap_usd,
            )
        except PracticeError as exc:
            raise _api(exc) from exc
        turn = drill.drill_turn(db, session)
        ctx.events.add(db, session.id, "session.updated", status=session.status)
        ctx.events.add(db, session.id, "question.ready", turn_id=turn.id)
        return DrillView.model_validate(drill.drill_view(db, session))


@router.get("/drills/{session_id}")
async def get_drill(session_id: str, ctx: ContextDep) -> DrillView:
    with ctx.factory() as db:
        try:
            return DrillView.model_validate(drill.drill_view(db, _drill_session(db, session_id)))
        except PracticeError as exc:
            raise _api(exc) from exc


@router.post("/drills/{session_id}/focus")
async def choose_focus(session_id: str, body: ChooseFocus, ctx: ContextDep) -> DrillView:
    with ctx.factory() as db, db.begin():
        session = _drill_session(db, session_id)
        try:
            drill.set_focus(db, session, body.round, body.focus)
        except PracticeError as exc:
            raise _api(exc) from exc
        db.flush()
        return DrillView.model_validate(drill.drill_view(db, session))


@router.post("/drills/{session_id}/rounds")
async def add_round(session_id: str, ctx: ContextDep) -> DrillView:
    """One more round than planned (up to the limit)."""
    with ctx.factory() as db, db.begin():
        session = _drill_session(db, session_id)
        try:
            drill.add_round(session)
        except PracticeError as exc:
            raise _api(exc) from exc
        db.flush()
        return DrillView.model_validate(drill.drill_view(db, session))
