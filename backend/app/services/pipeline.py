"""Background job handlers: audio processing and evaluation (spec 5, 6.2).

Both handlers can be re-run after a crash. Expected problems are recorded on the
attempt (``error_code``) and shown to the user; only unexpected ones raise.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from app.audio import metrics as metrics_mod
from app.audio.features import extract
from app.audio.media import MediaError, check_normalized_length, normalize, probe
from app.audio.stt import FIXTURE_PROVIDER
from app.audio.transcript import Segment, TranscriptData
from app.audio.vad import VAD_VERSION, detect_speech
from app.audio.wav import read_pcm16
from app.db.models import (
    Attempt,
    AudioAsset,
    ClaimCheck,
    CriterionResult,
    EvaluationRun,
    Evidence,
    Job,
    MetricRun,
    PracticeSession,
    Report,
    ScoreDispute,
    Transcript,
    Turn,
)
from app.domain import state
from app.domain.evidence import VerifiedBasis, VerifiedEvidence
from app.domain.facts import rank_facts
from app.domain.scoring import InputMode
from app.knowledge.retrieve import pack_hash, retrieve
from app.questions import SeedQuestion
from app.rubrics.registry import effective_rubric
from app.services import audit, drill
from app.services import rubrics as rubric_studio
from app.services.context import AppContext
from app.services.delivery import usual_for
from app.services.evaluation import DisputeNote, EvaluationInput, EvaluationOutcome, evaluate
from app.services.practice import (
    JOB_EVALUATE,
    JOB_PROCESS,
    ensure_rubric_version,
    feedback_deferred,
    session_role_level,
    turn_answer_seconds,
    turn_question,
)
from app.services.profile import confirmed_facts_for_coach
from app.services.report import build_report
from app.taxonomy import taxonomy

# Rubrics where the answer is about the user's own experience or their own material. For
# these the coach may be given confirmed facts, and figures it writes are checked.
PERSONAL_RUBRICS = frozenset({"behavioral", "leadership", "briefing", "presentation"})
# Why an evaluation run exists (EvaluationRun.trigger).
TRIGGERS = frozenset({"first", "again", "rubric", "dispute"})


def enqueue_process(ctx: AppContext, attempt_id: str, session_id: str, turn_id: str) -> None:
    ctx.jobs.enqueue(
        type=JOB_PROCESS,
        idempotency_key=attempt_id,
        payload={"attempt_id": attempt_id},
        session_id=session_id,
        turn_id=turn_id,
    )


def enqueue_evaluate(
    ctx: AppContext,
    attempt_id: str,
    session_id: str,
    turn_id: str,
    *,
    trigger: str | None = None,
    rubric_version: str | None = None,
    dispute_id: str | None = None,
) -> None:
    """Queue one evaluation. ``rubric_version`` scores the answer with that stored version
    instead of the one in use; ``dispute_id`` makes the run the answer to that dispute."""
    payload: dict[str, Any] = {"attempt_id": attempt_id}
    if trigger:
        payload["trigger"] = trigger
    if rubric_version:
        payload["rubric_version"] = rubric_version
    if dispute_id:
        payload["dispute_id"] = dispute_id
    ctx.jobs.enqueue(
        type=JOB_EVALUATE,
        idempotency_key=f"{attempt_id}:{uuid.uuid4().hex}",
        payload=payload,
        session_id=session_id,
        turn_id=turn_id,
        max_attempts=2,
    )


def _fail_attempt(ctx: AppContext, attempt_id: str, code: str, job_id: str | None = None) -> None:
    with ctx.factory() as db, db.begin():
        attempt = db.get(Attempt, attempt_id)
        if attempt is not None and state.can("attempt", attempt.status, "FAILED"):
            attempt.status = "FAILED"
            attempt.error_code = code
            _emit(ctx, db, attempt, "job.failed", job_id=job_id, error_code=code)


def _emit(ctx: AppContext, db: Any, attempt: Attempt, type: str, **data: Any) -> None:
    turn = db.get(Turn, attempt.turn_id)
    if turn is not None:
        ctx.events.add(db, turn.session_id, type, turn_id=turn.id, attempt_id=attempt.id, **data)


UNUSABLE_MEDIA = {"invalid_media", "no_audio", "too_long", "too_large", "normalize_failed"}


def _discard_media(ctx: AppContext, audio_id: str, *keys: str) -> None:
    """A file that cannot be used as a recording is not kept."""
    for key in keys:
        ctx.store.delete(key)
    with ctx.factory() as db, db.begin():
        row = db.get(AudioAsset, audio_id)
        if row is not None:
            row.retention_state = "deleted"
            row.normalized_key = None


async def process_attempt(ctx: AppContext, job: Job) -> None:
    attempt_id = str(job.payload_json["attempt_id"])
    with ctx.factory() as db, db.begin():
        attempt = db.get(Attempt, attempt_id)
        if attempt is None or attempt.status not in ("UPLOADED", "PROCESSING"):
            return
        audio = db.scalar(select(AudioAsset).where(AudioAsset.attempt_id == attempt_id))
        if audio is None:
            attempt.status, attempt.error_code = "FAILED", "missing_audio"
            return
        attempt.status = state.check("attempt", attempt.status, "PROCESSING")
        audio_id, orig_key = audio.id, audio.storage_key
        wav_key = audio.normalized_key or ctx.store.new_key("wav")
        turn = db.get(Turn, attempt.turn_id)
        assert turn is not None
        session_id, turn_id = turn.session_id, turn.id
        vocabulary = _vocabulary(turn)
        _emit(ctx, db, attempt, "job.started", job_id=job.id, job_type=job.type)

    try:
        await probe(ctx.store.path_for(orig_key))
        wav_path = ctx.store.path_for(wav_key)
        await normalize(ctx.store.path_for(orig_key), wav_path)
        wav_path.chmod(0o600)
        if not ctx.stt.is_ready():
            raise MediaError("stt_not_ready", "The speech model is not downloaded. Run `make models`.")
        samples = await asyncio.to_thread(read_pcm16, wav_path)
        recording_ms = check_normalized_length(int(samples.size))
        transcript = await ctx.stt.transcribe(wav_path, vocabulary)
        speech = await asyncio.to_thread(detect_speech, samples)
        features = await asyncio.to_thread(extract, samples, speech)
    except MediaError as exc:
        _fail_attempt(ctx, attempt_id, exc.code, job.id)
        if exc.code in UNUSABLE_MEDIA:
            _discard_media(ctx, audio_id, orig_key, wav_key)
        return
    except Exception:
        _fail_attempt(ctx, attempt_id, "processing_error", job.id)
        raise
    run = metrics_mod.compute(
        recording_ms=recording_ms, speech=speech, words=transcript.words, features=features
    )
    if not transcript.text.strip():
        with ctx.factory() as db, db.begin():
            row = db.get(AudioAsset, audio_id)
            assert row is not None
            row.normalized_key, row.duration_ms = wav_key, recording_ms
        _fail_attempt(ctx, attempt_id, "no_speech", job.id)
        return

    with ctx.factory() as db, db.begin():
        attempt = db.get(Attempt, attempt_id)
        row = db.get(AudioAsset, audio_id)
        assert attempt is not None and row is not None
        row.normalized_key, row.duration_ms = wav_key, recording_ms
        existing = db.scalar(
            select(Transcript).where(Transcript.attempt_id == attempt_id, Transcript.revision == 1)
        )
        t_row = existing or _store_transcript(db, attempt_id, transcript)
        if existing is None:
            quality: dict[str, Any] = dict(run.quality)
            quality.update(
                low_evidence=run.low_evidence,
                speech_intervals=[list(i) for i in speech],
                vad_version=VAD_VERSION,
                stt={"provider": transcript.provider, "model": transcript.model},
            )
            db.add(
                MetricRun(
                    audio_id=audio_id,
                    transcript_id=t_row.id,
                    algorithm_version=run.version,
                    values_json=run.as_json()["metrics"],
                    quality_json=quality,
                )
            )
        attempt.selected_transcript_id = attempt.selected_transcript_id or t_row.id
        attempt.status = state.check("attempt", attempt.status, "TRANSCRIBED")
        _emit(ctx, db, attempt, "transcript.ready", job_id=job.id)
        _emit(ctx, db, attempt, "metrics.ready", job_id=job.id)
        session = db.get(PracticeSession, session_id)
        assert session is not None
        # Delayed-feedback sessions hold evaluation until the session is finished.
        evaluate_now = not feedback_deferred(session)
        if evaluate_now:
            attempt.status = state.check("attempt", attempt.status, "EVALUATING")
    if evaluate_now:
        enqueue_evaluate(ctx, attempt_id, session_id, turn_id)


def _retrieval_terms(turn: Turn, question: SeedQuestion | None) -> str:
    """What the application searches the approved sources for: the question, what a strong
    answer covers and the question's topics. Built by the application, never by a model."""
    parts = [turn.question_text, *[str(o) for o in turn.question_objectives_json]]
    if question is not None:
        known = taxonomy()
        parts += [t.name for t in (known.topic(tag) for tag in question.tags) if t is not None]
        parts += [e.text for e in question.answer_key.key_points]
    return " ".join(parts)


def _vocabulary(turn: Turn) -> list[str]:
    """Technical terms from the question, to bias recognition (never from the answer)."""
    words = {w.strip(".,?!()'\"") for w in turn.question_text.split()}
    return sorted(w for w in words if len(w) > 7)[:20]


def _store_transcript(db: Any, attempt_id: str, data: TranscriptData) -> Transcript:
    row = Transcript(
        attempt_id=attempt_id,
        revision=1,
        origin="asr",
        text=data.text,
        segments_json=[s.model_dump() for s in data.segments],
    )
    db.add(row)
    db.flush()
    return row


async def evaluate_attempt(ctx: AppContext, job: Job) -> None:
    attempt_id = str(job.payload_json["attempt_id"])
    with ctx.factory() as db, db.begin():
        attempt = db.get(Attempt, attempt_id)
        if attempt is None or attempt.status != "EVALUATING" or not attempt.selected_transcript_id:
            return
        turn = db.get(Turn, attempt.turn_id)
        transcript = db.get(Transcript, attempt.selected_transcript_id)
        assert turn is not None and transcript is not None
        session = db.get(PracticeSession, turn.session_id)
        assert session is not None
        question = turn_question(turn)
        rubric_id = turn.rubric_id or (question.rubric_id if question else "technical")
        wanted = job.payload_json.get("rubric_version")
        dispute = _open_dispute(db, attempt_id, job.payload_json.get("dispute_id"))
        if wanted:
            # Scored again with a version the user chose: any stored version but a draft.
            chosen = rubric_studio.usable_for_scoring(db, rubric_id, str(wanted))
            stored = rubric_studio.stored_version(db, rubric_id, str(wanted))
            if chosen is None or stored is None:
                attempt.status, attempt.error_code = "TRANSCRIBED", "rubric_unavailable"
                _close_dispute(db, dispute, None, "rubric_unavailable")
                _emit(ctx, db, attempt, "job.failed", job_id=job.id, error_code="rubric_unavailable")
                return
            base, version = chosen, stored
        else:
            base = ctx.rubrics[rubric_id]
            version = ensure_rubric_version(db, base)
        # The session's role level picks that level's weights when the rubric defines them.
        rubric, weights_level = effective_rubric(base, session_role_level(session))
        earlier = db.scalar(
            select(func.count())
            .select_from(EvaluationRun)
            .where(EvaluationRun.attempt_id == attempt_id, EvaluationRun.status == "completed")
        )
        trigger = str(job.payload_json.get("trigger") or ("again" if earlier else "first"))
        # A run left "running" by a crash is closed before a new one starts.
        for stale in db.scalars(
            select(EvaluationRun).where(
                EvaluationRun.attempt_id == attempt_id, EvaluationRun.status == "running"
            )
        ):
            stale.status, stale.error_code = "failed", "interrupted"
        metric_values: dict[str, Any] | None = None
        low_evidence: list[str] = []
        fixture_speech = False
        usual: dict[str, dict[str, float | int]] = {}
        if attempt.input_mode == "voice":
            audio = db.scalar(select(AudioAsset).where(AudioAsset.attempt_id == attempt_id))
            mrun = db.scalar(select(MetricRun).where(MetricRun.audio_id == audio.id)) if audio else None
            if mrun is not None:
                metric_values = dict(mrun.values_json)
                low_evidence = list(mrun.quality_json.get("low_evidence", []))
                fixture_speech = (mrun.quality_json.get("stt") or {}).get("provider") == FIXTURE_PROVIDER
                usual = usual_for(db, attempt, mrun)
        personal = rubric.id in PERSONAL_RUBRICS
        setup = (session.blueprint_json or {}).get("presentation") if turn.kind == "presentation" else None
        facts = confirmed_facts_for_coach(db) if personal else []
        # Only the domain judge reads sources, and only excerpts of approved ones.
        sources = (
            retrieve(db, question_terms=_retrieval_terms(turn, question), answer_text=transcript.text)
            if any(c.judge == "domain" for c in rubric.criteria)
            else []
        )
        inp = EvaluationInput(
            session_id=session.id,
            question_text=turn.question_text,
            objectives=list(turn.question_objectives_json),
            answer_key=question.answer_key if question else None,
            key_verified=bool(question and question.status == "verified"),
            rubric=rubric,
            segments=[Segment.model_validate(s) for s in transcript.segments_json],
            input_mode=InputMode(attempt.input_mode),
            metrics=metric_values,
            low_evidence=low_evidence,
            expected_answer_seconds=(
                drill.attempt_window(db, session, turn, attempt_id)
                if turn.kind == drill.KIND
                else turn_answer_seconds(session, turn)
            ),
            presentation=dict(setup) if isinstance(setup, dict) else None,
            confirmed_facts=rank_facts(facts, f"{turn.question_text} {transcript.text}"),
            guard_figures=personal,
            sources=sources,
            usual_delivery=usual,
            role_level=weights_level,
            dispute=DisputeNote(dispute.criterion_id, dispute.reason) if dispute else None,
        )
        run = EvaluationRun(
            attempt_id=attempt_id,
            rubric_version_id=version.id,
            prompt_version="",
            status="running",
            transcript_id=transcript.id,
            source_pack_hash=pack_hash(sources),
            trigger=trigger if trigger in TRIGGERS else "again",
            dispute_id=dispute.id if dispute else None,
        )
        db.add(run)
        db.flush()
        run_id, turn_id = run.id, turn.id
        question_status = question.status if question else None
        _emit(ctx, db, attempt, "job.started", job_id=job.id, job_type=job.type)

    async def scored(quick: dict[str, Any]) -> None:
        # Show the main fixes now; the coach's report follows. Ids only go in the event.
        if fixture_speech:
            quick = {**quick, "is_fixture": True}
        with ctx.factory() as db, db.begin():
            live_run, live_attempt = db.get(EvaluationRun, run_id), db.get(Attempt, attempt_id)
            if live_run is None or live_attempt is None or live_run.status != "running":
                return
            live_run.quick_json = quick
            _emit(ctx, db, live_attempt, "evaluation.scored", job_id=job.id, run_id=run_id)

    try:
        outcome = await evaluate(ctx.runner, inp, on_scored=scored)
    except BaseException:
        with ctx.factory() as db, db.begin():
            failed_run, failed_attempt = db.get(EvaluationRun, run_id), db.get(Attempt, attempt_id)
            assert failed_run is not None and failed_attempt is not None
            failed_run.status, failed_run.error_code = "failed", "evaluation_error"
            failed_attempt.status, failed_attempt.error_code = "TRANSCRIBED", "evaluation_error"
            _close_dispute(db, _dispute_of(db, failed_run), None, "evaluation_error")
            _emit(ctx, db, failed_attempt, "job.failed", job_id=job.id, error_code="evaluation_error")
        raise
    if fixture_speech:
        # A stand-in transcript is not the user's speech, so this is never a real assessment.
        outcome.is_fixture = True
        outcome.notes.append("The transcript came from the test speech provider, not from the recording.")
    _persist(ctx, attempt_id, turn_id, run_id, inp, outcome, question_status, job.id)


def _persist(
    ctx: AppContext,
    attempt_id: str,
    turn_id: str,
    run_id: str,
    inp: EvaluationInput,
    out: EvaluationOutcome,
    question_status: str | None,
    job_id: str | None = None,
) -> None:
    with ctx.factory() as db, db.begin():
        attempt = db.get(Attempt, attempt_id)
        run = db.get(EvaluationRun, run_id)
        turn = db.get(Turn, turn_id)
        assert attempt is not None and run is not None and turn is not None
        run.is_fixture = out.is_fixture
        run.prompt_version = ",".join(sorted(out.prompt_versions.values()))
        run.model_id = ",".join(sorted({m for m in out.models.values() if m})) or None
        if out.failed:
            run.status, run.error_code = "failed", out.error_code
            attempt.error_code = out.error_code
            if state.can("attempt", attempt.status, "TRANSCRIBED"):
                attempt.status = "TRANSCRIBED"
            _close_dispute(db, _dispute_of(db, run), None, out.error_code)
            _emit(ctx, db, attempt, "job.failed", job_id=job_id, error_code=out.error_code)
            return
        s = out.score
        run.status = "completed"
        run.coverage, run.raw_score, run.final_score = s.coverage, s.raw_score, s.final_score
        run.cap_reason = s.cap_reason
        evidence_ids: dict[tuple[str, int], str] = {}
        for oc in s.criteria:
            vj = out.judgments.get(oc.criterion_id)
            ids: list[str] = []
            for i, e in enumerate(vj.evidence if vj else []):
                locator = (
                    {"metric_id": e.metric_id, "value": e.metric_value}
                    if e.kind == "metric"
                    else {
                        "transcript_id": run.transcript_id,
                        "segment_id": e.segment_id,
                        "start_ms": e.start_ms,
                        "end_ms": e.end_ms,
                    }
                )
                ev = Evidence(
                    attempt_id=attempt_id,
                    kind=e.kind,
                    locator_json=locator,
                    quote=e.quote,
                    quality="medium" if (e.edited or e.relocated) else "high",
                )
                db.add(ev)
                db.flush()
                ids.append(ev.id)
                evidence_ids[(oc.criterion_id, i)] = ev.id
            db.add(
                CriterionResult(
                    run_id=run_id,
                    criterion_id=oc.criterion_id,
                    score=oc.score,
                    status=oc.status.value if oc.status else "not_judged",
                    rationale=vj.rationale if vj else "",
                    evidence_ids_json=ids,
                    missing_json=vj.missing if vj else [],
                    action=vj.action if vj else "",
                    quality="low" if (vj and vj.downgraded) else ("high" if len(ids) >= 2 else "medium"),
                )
            )
        for claim in out.claims:
            _store_claim(db, run, claim.claim, claim.verdict, claim.evidence, claim.basis)
        for ce in out.critical_errors:
            if ce.source is not None:  # an error that rests on a source is a contradicted claim
                _store_claim(db, run, ce.claim, "contradicted", ce.evidence, ce.source)
        content = build_report(inp, out, question_status=question_status, evidence_ids=evidence_ids)
        db.add(Report(run_id=run_id, content_json=content))
        _close_dispute(db, _dispute_of(db, run), run, None)
        if run.trigger in ("again", "rubric"):
            audit.record(
                db,
                "answer.rescored",
                "attempt",
                attempt_id,
                run_id=run_id,
                reason=run.trigger,
                rubric=inp.rubric.id,
                rubric_version=inp.rubric.version,
                sample=out.is_fixture,
            )
        attempt.error_code = None
        attempt.status = state.check("attempt", attempt.status, "EVALUATED")
        if turn.active_attempt_id == attempt_id and state.can("turn", turn.status, "EVALUATED"):
            turn.status = "EVALUATED"
        _emit(ctx, db, attempt, "evaluation.ready", job_id=job_id, run_id=run_id)
        _emit(ctx, db, attempt, "report.ready", job_id=job_id, run_id=run_id)


def _open_dispute(db: Any, attempt_id: str, dispute_id: Any) -> ScoreDispute | None:
    row = db.get(ScoreDispute, str(dispute_id)) if dispute_id else None
    return row if row is not None and row.attempt_id == attempt_id and row.status != "rescored" else None


def _dispute_of(db: Any, run: EvaluationRun) -> ScoreDispute | None:
    return db.get(ScoreDispute, run.dispute_id) if run.dispute_id else None


def _run_summary(db: Any, run: EvaluationRun | None, criterion_id: str | None) -> dict[str, Any]:
    """The numbers a dispute compares: the overall result and the disputed criterion."""
    if run is None:
        return {"run_id": None, "final": None, "coverage": None, "criterion_score": None}
    score = (
        db.scalar(
            select(CriterionResult.score).where(
                CriterionResult.run_id == run.id, CriterionResult.criterion_id == criterion_id
            )
        )
        if criterion_id
        else None
    )
    return {
        "run_id": run.id,
        "final": run.final_score,
        "coverage": run.coverage,
        "criterion_score": score,
    }


def _close_dispute(
    db: Any, dispute: ScoreDispute | None, run: EvaluationRun | None, error: str | None
) -> None:
    """Record what scoring again led to. The disputed run itself is never changed."""
    if dispute is None:
        return
    dispute.resolved_at = datetime.now(UTC)
    if run is None:
        dispute.status, dispute.error_code = "failed", error or "evaluation_error"
        audit.record(db, "dispute.failed", "attempt", dispute.attempt_id, dispute_id=dispute.id, error=error)
        return
    db.flush()  # the new run's criterion results are read back below
    before = _run_summary(db, db.get(EvaluationRun, dispute.run_id), dispute.criterion_id)
    after = _run_summary(db, run, dispute.criterion_id)
    changed = (before["final"], before["criterion_score"]) != (after["final"], after["criterion_score"])
    dispute.status, dispute.error_code = "rescored", None
    dispute.resolution_run_id = run.id
    dispute.outcome_json = {"before": before, "after": after, "changed": changed}
    audit.record(
        db,
        "dispute.rescored",
        "attempt",
        dispute.attempt_id,
        dispute_id=dispute.id,
        run_id=run.id,
        criterion=dispute.criterion_id,
        changed=changed,
    )


def _store_claim(
    db: Any,
    run: EvaluationRun,
    claim: str,
    verdict: str,
    spoken: VerifiedEvidence,
    basis: VerifiedBasis | None,
) -> None:
    """One claim check with its evidence: where it was said, and the source excerpt it
    rests on when there is one. The source id is what marks this run if the source is deleted."""
    said = Evidence(
        attempt_id=run.attempt_id,
        kind="transcript",
        locator_json={
            "transcript_id": run.transcript_id,
            "segment_id": spoken.segment_id,
            "start_ms": spoken.start_ms,
            "end_ms": spoken.end_ms,
        },
        quote=spoken.quote,
        quality="medium" if (spoken.edited or spoken.relocated) else "high",
    )
    db.add(said)
    db.flush()
    evidence_ids = [said.id]
    source_ids: list[str] = []
    if basis is not None and basis.kind == "source" and basis.source_id:
        cited = Evidence(
            attempt_id=run.attempt_id,
            kind="source",
            locator_json={"chunk_id": basis.chunk_id, **(basis.locator or {})},
            quote=basis.quote,
            source_id=basis.source_id,
            quality="high",
        )
        db.add(cited)
        db.flush()
        evidence_ids.append(cited.id)
        source_ids.append(basis.source_id)
    db.add(
        ClaimCheck(
            run_id=run.id,
            claim=claim,
            verdict=verdict,
            source_ids_json=source_ids,
            evidence_ids_json=evidence_ids,
        )
    )


def recover_on_startup(ctx: AppContext) -> tuple[int, int]:
    """Called once before the worker starts. Returns (jobs re-queued or failed, attempts released).

    This is a single-process app, so any job still marked running was orphaned by a
    crash or restart: its lease is released now instead of after it times out. An
    answer left mid-processing with no job behind it is put back in a state the user
    can act on, so nothing shows "processing" forever.
    """
    recovered = ctx.jobs.recover_expired(now=datetime.now(UTC) + timedelta(days=1))
    released = 0
    with ctx.factory() as db, db.begin():
        live = {
            str(j.payload_json.get("attempt_id"))
            for j in db.scalars(select(Job).where(Job.state.in_(("queued", "running"))))
        }
        busy = select(Attempt).where(Attempt.status.in_(("UPLOADED", "PROCESSING", "EVALUATING")))
        for attempt in db.scalars(busy):
            if attempt.id in live:
                continue
            if attempt.status == "EVALUATING" and attempt.selected_transcript_id:
                attempt.status, attempt.error_code = "TRANSCRIBED", "evaluation_error"
            else:
                attempt.status, attempt.error_code = "FAILED", "processing_error"
            released += 1
        for run in db.scalars(select(EvaluationRun).where(EvaluationRun.status == "running")):
            if run.attempt_id not in live:
                run.status, run.error_code = "failed", "interrupted"
        for dispute in db.scalars(select(ScoreDispute).where(ScoreDispute.status == "open")):
            if dispute.attempt_id not in live:
                dispute.status, dispute.error_code = "failed", "interrupted"
    return recovered, released
