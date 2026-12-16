"""Read models over stored practice data: history, session report, retake comparison
and export (spec 8, 11). Pure reads; nothing here calls a model or changes a score.

Aggregates follow the spec's comparability rules: criterion means are taken only
over attempts judged with the same rubric version and the same input mode, always
shown with their count, and never mix sample (fixture) results with real ones.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Attempt,
    AudioAsset,
    EvaluationRun,
    MetricRun,
    PracticeSession,
    Report,
    RubricVersion,
    SessionEvent,
    Transcript,
    Turn,
)
from app.modes import MODES
from app.services.practice import feedback_deferred

CLAIM_LABELS = {"supported": "Supported", "contradicted": "Contradicted", "unverified": "Not verified"}
COMPARED_METRICS = ("response_duration", "gross_wpm", "pause_ratio", "filler_rate", "pitch_range")


def aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def active_seconds(db: Session, session: PracticeSession, now: datetime | None = None) -> int:
    """Time the session has been running, not counting paused stretches."""
    now = now or datetime.now(UTC)
    start = aware(session.created_at)
    end = aware(session.ended_at) if session.ended_at else now
    total = 0.0
    running_since: datetime | None = start
    events = db.scalars(
        select(SessionEvent)
        .where(SessionEvent.session_id == session.id, SessionEvent.type == "session.updated")
        .order_by(SessionEvent.sequence)
    )
    for ev in events:
        status = (ev.data_json or {}).get("status")
        at = aware(ev.timestamp)
        if status == "PAUSED" and running_since is not None:
            total += (at - running_since).total_seconds()
            running_since = None
        elif status == "ACTIVE" and running_since is None:
            running_since = at
        elif status == "COMPLETED" and running_since is not None:
            total += (at - running_since).total_seconds()
            running_since = None
            end = at
    if running_since is not None:
        total += (end - running_since).total_seconds()
    return max(int(total), 0)


def latest_run(db: Session, attempt_id: str) -> EvaluationRun | None:
    return db.scalar(
        select(EvaluationRun)
        .where(EvaluationRun.attempt_id == attempt_id, EvaluationRun.status == "completed")
        .order_by(EvaluationRun.created_at.desc(), EvaluationRun.id)
        .limit(1)
    )


def _score(run: EvaluationRun | None, report: dict[str, Any] | None) -> dict[str, Any] | None:
    if run is None:
        return None
    s = (report or {}).get("score", {})
    return {
        "final": run.final_score,
        "raw": run.raw_score,
        "coverage": run.coverage,
        "published": bool(s.get("published", run.final_score is not None)),
        "cap_applied": bool(s.get("cap_applied", False)),
        "readiness": s.get("readiness"),
        "assessed_count": s.get("assessed_count"),
        "applicable_count": s.get("applicable_count"),
    }


def _rubric_ref(db: Session, run: EvaluationRun) -> dict[str, str]:
    rv = db.get(RubricVersion, run.rubric_version_id)
    assert rv is not None
    return {"id": rv.rubric_id, "version": rv.semver, "status": rv.status}


# --- History ----------------------------------------------------------------------------


def history(
    db: Session,
    *,
    mode: str | None = None,
    status: str | None = None,
    query: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    stmt = select(PracticeSession)
    if mode:
        stmt = stmt.where(PracticeSession.mode == mode)
    if status:
        stmt = stmt.where(PracticeSession.status == status)
    if since:
        stmt = stmt.where(PracticeSession.created_at >= since)
    if until:
        stmt = stmt.where(PracticeSession.created_at < until)
    if query:
        like = f"%{_escape_like(query)}%"
        matching = select(Turn.session_id).where(Turn.question_text.ilike(like, escape="\\"))
        stmt = stmt.where(PracticeSession.id.in_(matching))
    sessions = list(db.scalars(stmt.order_by(PracticeSession.created_at.desc(), PracticeSession.id)))
    total = len(sessions)
    return [_history_item(db, s) for s in sessions[offset : offset + limit]], total


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _history_item(db: Session, session: PracticeSession) -> dict[str, Any]:
    turns = list(db.scalars(select(Turn).where(Turn.session_id == session.id).order_by(Turn.ordinal)))
    answered = 0
    scores: list[dict[str, Any]] = []
    pending = 0
    is_fixture = False
    for t in turns:
        attempt = db.get(Attempt, t.active_attempt_id) if t.active_attempt_id else None
        if attempt is None or attempt.status == "FAILED":
            continue
        answered += 1
        run = latest_run(db, attempt.id)
        if run is None:
            pending += 1
            continue
        is_fixture = is_fixture or run.is_fixture
        scores.append({"final": run.final_score, "coverage": run.coverage})
    spec = MODES.get(session.mode)
    return {
        "id": session.id,
        "mode": session.mode,
        "mode_label": spec.label if spec else session.mode,
        "status": session.status,
        "created_at": aware(session.created_at).isoformat(),
        "ended_at": aware(session.ended_at).isoformat() if session.ended_at else None,
        "first_question": turns[0].question_text if turns else "",
        "turn_count": len(turns),
        "answered_count": answered,
        "scores": scores,
        "awaiting_feedback": pending,
        "is_fixture": is_fixture,
        "feedback_policy": session.feedback_policy,
    }


# --- Session report ---------------------------------------------------------------------


def session_report(db: Session, session: PracticeSession) -> dict[str, Any]:
    turns = list(db.scalars(select(Turn).where(Turn.session_id == session.id).order_by(Turn.ordinal)))
    items: list[dict[str, Any]] = []
    groups: dict[tuple[str, str, str, bool], dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    names: dict[tuple[str, str], str] = {}
    pending = 0
    deferred = feedback_deferred(session)
    for t in turns:
        attempt = db.get(Attempt, t.active_attempt_id) if t.active_attempt_id else None
        # While feedback is held until the end, nothing scored is shown for this session.
        run = latest_run(db, attempt.id) if attempt and not deferred else None
        report_row = db.scalar(select(Report).where(Report.run_id == run.id)) if run else None
        report = dict(report_row.content_json) if report_row else None
        if attempt is not None and run is None and attempt.status in ("TRANSCRIBED", "EVALUATING"):
            pending += 1
        rubric = _rubric_ref(db, run) if run else None
        if run and report and rubric:
            key = (rubric["id"], rubric["version"], attempt.input_mode if attempt else "", run.is_fixture)
            for c in report.get("criteria", []):
                names[(rubric["id"], c["id"])] = c["name"]
                if c.get("applicable") and c.get("score") is not None:
                    groups[key][c["id"]].append(int(c["score"]))
        attempts_n = len(db.scalars(select(Attempt.id).where(Attempt.turn_id == t.id)).all())
        items.append(
            {
                "turn_id": t.id,
                "ordinal": t.ordinal,
                "status": t.status,
                "question_text": t.question_text,
                "is_follow_up": t.question_id is None,
                "attempt_id": attempt.id if attempt else None,
                "attempt_status": attempt.status if attempt else None,
                "attempt_count": attempts_n,
                "input_mode": attempt.input_mode if attempt else None,
                "rubric": rubric,
                "is_fixture": bool(run and run.is_fixture),
                "invalidated_reason": run.invalidated_reason if run else None,
                "score": _score(run, report),
                "report": report,
            }
        )
    summary = [
        {
            "rubric_id": rubric_id,
            "rubric_version": version,
            "input_mode": input_mode,
            "is_fixture": fixture,
            "criteria": [
                {
                    "id": cid,
                    "name": names.get((rubric_id, cid), cid),
                    "mean": sum(vals) / len(vals),
                    "count": len(vals),
                }
                for cid, vals in by_criterion.items()
            ],
        }
        for (rubric_id, version, input_mode, fixture), by_criterion in groups.items()
    ]
    spec = MODES.get(session.mode)
    return {
        "session": {
            "id": session.id,
            "mode": session.mode,
            "mode_label": spec.label if spec else session.mode,
            "status": session.status,
            "feedback_policy": session.feedback_policy,
            "difficulty": session.difficulty,
            "created_at": aware(session.created_at).isoformat(),
            "ended_at": aware(session.ended_at).isoformat() if session.ended_at else None,
            "active_seconds": active_seconds(db, session),
        },
        "feedback_deferred": deferred,
        "turns": items,
        "criteria_summary": summary,
        "awaiting_feedback": pending,
    }


# --- Retake comparison ------------------------------------------------------------------


def _same_question_turn_ids(db: Session, turn: Turn) -> list[str]:
    """A seed question is the same question in every session where it was asked in the
    same wording (a role level may have its own); a generated follow-up exists only in
    its own turn."""
    if turn.question_id and turn.question_version:
        same_wording = (
            Turn.role_level.is_(None) if turn.role_level is None else Turn.role_level == turn.role_level
        )
        return list(
            db.scalars(
                select(Turn.id).where(
                    Turn.question_id == turn.question_id,
                    Turn.question_version == turn.question_version,
                    same_wording,
                )
            )
        )
    return [turn.id]


def turn_comparison(db: Session, turn: Turn) -> dict[str, Any]:
    """Every evaluated attempt at one question, oldest first, with deltas between
    consecutive comparable attempts (same rubric version and weights, same input mode,
    and never sample data against real data)."""
    rows: list[dict[str, Any]] = []
    attempts = db.scalars(
        select(Attempt)
        .where(Attempt.turn_id.in_(_same_question_turn_ids(db, turn)))
        .order_by(Attempt.created_at, Attempt.id)
    )
    for a in attempts:
        run = latest_run(db, a.id)
        if run is None:
            continue
        report_row = db.scalar(select(Report).where(Report.run_id == run.id))
        report = dict(report_row.content_json) if report_row else {}
        audio = db.scalar(select(AudioAsset).where(AudioAsset.attempt_id == a.id))
        mrun = db.scalar(select(MetricRun).where(MetricRun.audio_id == audio.id)) if audio else None
        values = dict(mrun.values_json) if mrun else {}
        owner = db.get(Turn, a.turn_id)
        rows.append(
            {
                "attempt_id": a.id,
                "turn_id": a.turn_id,
                "session_id": owner.session_id if owner else "",
                "created_at": aware(a.created_at).isoformat(),
                "input_mode": a.input_mode,
                "rubric": {
                    **_rubric_ref(db, run),
                    "role_level": (report.get("rubric") or {}).get("role_level"),
                },
                "is_fixture": run.is_fixture,
                "score": _score(run, report),
                "criteria": {
                    c["id"]: c.get("score") for c in report.get("criteria", []) if c.get("applicable")
                },
                "metrics": {
                    m: values[m].get("value") for m in COMPARED_METRICS if isinstance(values.get(m), dict)
                },
                "comparable_with_previous": False,
                "delta": None,
            }
        )
    for prev, cur in zip(rows, rows[1:], strict=False):
        same = (
            prev["rubric"]["id"] == cur["rubric"]["id"]
            and prev["rubric"]["version"] == cur["rubric"]["version"]
            and prev["rubric"]["role_level"] == cur["rubric"]["role_level"]
            and prev["input_mode"] == cur["input_mode"]
            and prev["is_fixture"] == cur["is_fixture"]
        )
        cur["comparable_with_previous"] = same
        if same:
            cur["delta"] = {
                "final": _diff(cur["score"]["final"], prev["score"]["final"]),
                "criteria": {
                    cid: _diff(score, prev["criteria"].get(cid)) for cid, score in cur["criteria"].items()
                },
                "metrics": {m: _diff(v, prev["metrics"].get(m)) for m, v in cur["metrics"].items()},
            }
    names: dict[str, str] = {}
    if rows:
        last_run = latest_run(db, rows[-1]["attempt_id"])
        report_row = db.scalar(select(Report).where(Report.run_id == last_run.id)) if last_run else None
        if report_row:
            names = {c["id"]: c["name"] for c in report_row.content_json.get("criteria", [])}
    return {
        "turn_id": turn.id,
        "question_text": turn.question_text,
        "criterion_names": names,
        "attempts": rows,
    }


def _diff(new: float | int | None, old: float | int | None) -> float | None:
    """None when either side is missing: a delta is never invented."""
    if new is None or old is None:
        return None
    return round(float(new) - float(old), 3)


# --- Export -----------------------------------------------------------------------------


def export_json(db: Session, session: PracticeSession) -> dict[str, Any]:
    data = session_report(db, session)
    for item in data["turns"]:
        attempt_id = item["attempt_id"]
        attempt = db.get(Attempt, attempt_id) if attempt_id else None
        transcript = (
            db.get(Transcript, attempt.selected_transcript_id)
            if attempt and attempt.selected_transcript_id
            else None
        )
        audio = db.scalar(select(AudioAsset).where(AudioAsset.attempt_id == attempt.id)) if attempt else None
        mrun = db.scalar(select(MetricRun).where(MetricRun.audio_id == audio.id)) if audio else None
        item["transcript"] = (
            {
                "revision": transcript.revision,
                "origin": transcript.origin,
                "text": transcript.text,
                "segments": [
                    {k: s.get(k) for k in ("id", "start_ms", "end_ms", "text", "edited")}
                    for s in transcript.segments_json
                ],
            }
            if transcript
            else None
        )
        item["metrics"] = (
            {"version": mrun.algorithm_version, "values": dict(mrun.values_json)} if mrun else None
        )
    data["export"] = {
        "format": "articulaite-session",
        "version": 1,
        "exported_at": datetime.now(UTC).isoformat(),
    }
    return data


def _one(n: float | None) -> str:
    return "not available" if n is None else f"{n:.1f}"


def _pct(n: float | None) -> str:
    return "not available" if n is None else f"{round(n * 100)}%"


def _clock(ms: int | None) -> str:
    if ms is None:
        return ""
    total = ms // 1000
    return f"{total // 60}:{total % 60:02d}"


def export_markdown(data: dict[str, Any]) -> str:
    s = data["session"]
    out: list[str] = [
        f"# {s['mode_label']} practice session",
        "",
        f"- Date: {s['created_at'][:10]}",
        f"- Status: {s['status'].lower()}",
        f"- Practice time: {s['active_seconds'] // 60} min",
        "",
        "Scores are rehearsal feedback from draft rubrics, not hiring predictions.",
        "",
    ]
    for item in data["turns"]:
        kind = " (follow-up)" if item["is_follow_up"] else ""
        out += [f"## Question {item['ordinal']}{kind}", "", item["question_text"], ""]
        if item["status"] == "SKIPPED":
            out += ["Skipped.", ""]
            continue
        report = item.get("report")
        transcript = item.get("transcript")
        if report is None:
            out += ["No feedback yet for this answer.", ""]
        else:
            sc = report["score"]
            if report.get("is_fixture"):
                out += ["**Sample data (mock mode): not a real assessment.**", ""]
            if sc["published"] and sc["final"] is not None:
                line = f"**Score: {_one(sc['final'])} / 100**"
                if sc["cap_applied"]:
                    line += f" (capped; uncapped {_one(sc['raw'])}. {sc['cap_reason']})"
                out.append(line)
            else:
                out.append("**Overall score withheld:** " + "; ".join(sc["withheld_reasons"]))
            rubric = report["rubric"]
            out += [
                f"Coverage {_pct(sc['coverage'])} "
                f"({sc['assessed_count']} of {sc['applicable_count']} criteria). "
                f"Rubric {rubric['id']} {rubric['version']} ({rubric['status']}).",
                "",
                "| Criterion | Score | Weight |",
                "| --- | --- | --- |",
            ]
            for c in report["criteria"]:
                if not c["applicable"]:
                    score = "not assessed"
                elif c["score"] is None:
                    score = "not enough evidence"
                else:
                    score = f"{c['score']} / 10"
                out.append(f"| {c['name']} | {score} | {c['weight']:g} |")
            out.append("")
            for err in report.get("critical_errors", []):
                label = "Confirmed error" if err["confirmed"] else "Possible error (not confirmed)"
                out += [f"- **{label}:** {err['claim']} {err['explanation']}"]
            if report.get("critical_errors"):
                out.append("")
            checks = report.get("claim_checks") or []
            if checks:
                out += ["**Claims checked**", ""]
                for chk in checks:
                    label = CLAIM_LABELS.get(chk["verdict"], chk["verdict"])
                    basis = chk.get("basis") or {}
                    cited = ""
                    if basis.get("kind") == "source":
                        where = f", {basis['where']}" if basis.get("where") else ""
                        cited = f" (source: {basis.get('title')}{where})"
                    elif basis.get("kind") == "answer_key":
                        cited = " (the question's answer key)"
                    out.append(f"- {label}: {chk['claim']}{cited}")
                out.append("")
            for c in report["criteria"]:
                quotes = [e for e in c["evidence"] if e["kind"] == "transcript" and e.get("quote")]
                if not (c["rationale"] or quotes):
                    continue
                out.append(f"**{c['name']}.** {c['rationale']}".rstrip())
                for e in quotes:
                    at = f" ({_clock(e['start_ms'])})" if e.get("start_ms") is not None else ""
                    out.append(f"> {e['quote']}{at}")
                if c.get("action"):
                    out.append(f"Next time: {c['action']}")
                out.append("")
            coach = report.get("coach")
            if coach:
                out += ["### Coaching", "", coach["headline"], ""]
                for p in coach["priorities"]:
                    out.append(f"1. {p['issue']} {p['why_it_matters']} {p['next_step']}")
                if coach["priorities"]:
                    out.append("")
                d = coach["drill"]
                out += [f"Drill ({d['minutes']} min): {d['title']}. {d['instructions']}", ""]
        if transcript:
            label = {"asr": "as recognized", "user_edit": "corrected by you", "text_input": "typed"}.get(
                transcript["origin"], transcript["origin"]
            )
            out += [f"### Transcript ({label})", "", transcript["text"], ""]
        metrics = item.get("metrics")
        if metrics:
            out += ["### Delivery measurements", "", "| Measure | Value |", "| --- | --- |"]
            for m in metrics["values"].values():
                value = "not available" if m["value"] is None else f"{m['value']} {m['unit']}"
                out.append(f"| {m['label']} | {value} |")
            out.append("")
    # Markdown viewers render HTML written inside a document. Answers, questions and model
    # text are data, so every "<" is written as "&lt;": it reads the same and is never markup.
    return ("\n".join(out).rstrip() + "\n").replace("<", "&lt;")
