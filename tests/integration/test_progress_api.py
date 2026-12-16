"""Milestone 2b: progress dashboard, baseline check, goals and the daily plan."""

import sqlite3
from datetime import timedelta
from pathlib import Path

from conftest import drain
from sqlalchemy import select, text
from test_knowledge_api import approve, paste
from test_modes_api import answer, nxt
from test_practice_api import start
from tests_support import migrate_to

from app.db.models import Attempt, EvaluationRun, Goal, PracticePlan, PracticeSession, Report
from app.services import progress as progress_service


def answered(client, **body):
    s = start(client, **body)
    a = answer(client, s["turns"][0]["id"])
    drain(client)
    return s, a


def progress(client, **params):
    r = client.get("/api/v1/progress", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def make_real(factory, *finals):
    """Pretend the stored sample runs came from real judges, oldest first, with these scores."""
    with factory() as db, db.begin():
        runs = list(db.scalars(select(EvaluationRun).order_by(EvaluationRun.created_at, EvaluationRun.id)))
        for i, run in enumerate(runs):
            run.is_fixture = False
            if i < len(finals):
                run.final_score = finals[i]


def shift_attempts(factory, days):
    """Move every answer back in time, keeping their order (SQLite's datetime() would round
    them to whole seconds and tie answers given moments apart)."""
    with factory() as db, db.begin():
        for attempt in db.scalars(select(Attempt)):
            attempt.created_at = attempt.created_at - timedelta(days=days)


def finish(client, sid):
    r = client.post(f"/api/v1/sessions/{sid}/finish")
    assert r.status_code == 200, r.text
    drain(client)
    return r.json()


# --- Dashboard -------------------------------------------------------------------------------------


def test_with_no_practice_the_dashboard_is_empty_not_invented(client):
    p = progress(client)
    assert p["sample"] is False and p["hidden_answers"] == 0 and p["min_trend"] == 3
    assert p["series"] == [] and p["criteria"] == [] and p["recurring_gaps"] == [] and p["modes"] == []
    assert p["totals"] == {
        "answers": 0,
        "assessed": 0,
        "unique_questions": 0,
        "sessions": 0,
        "confirmed_errors": 0,
        "mean_coverage": None,  # unknown, not zero
        "practice_minutes": 0,
        "practice_sessions": 0,
    }
    assert p["baseline"] == {"status": "none", "session_id": None, "completed_at": None, "comparison": []}
    topics = [t for d in p["domains"] for t in d["topics"]]
    assert len(topics) == 40 and all(t["answers"] == 0 and t["latest_score"] is None for t in topics)
    assert sum(t["bank_questions"] for t in topics) == 28
    assert client.get("/api/v1/progress", params={"mode": "nope"}).status_code == 422
    assert client.get("/api/v1/progress", params={"days": 5}).status_code == 422


def test_sample_results_are_shown_only_when_asked_and_never_mixed(client, factory):
    for _ in range(3):
        answered(client, question_id="tech_idempotent_retries")
    answered(client, mode="leadership_scenario")
    real = progress(client)
    assert real["series"] == [] and real["totals"]["answers"] == 0 and real["hidden_answers"] == 4
    assert real["totals"]["practice_sessions"] == 4  # time practised is real either way
    sample = progress(client, sample="true")
    assert sample["sample"] is True and sample["hidden_answers"] == 0
    tech, lead = sample["series"]
    assert (tech["question_mode"], tech["question_mode_label"], tech["rubric_id"], tech["input_mode"]) == (
        "technical_deep_dive",
        "Technical deep dive",
        "technical",
        "text",
    )
    assert len(tech["points"]) == 3 and tech["trend_ready"] and tech["change"] == 0
    assert len(lead["points"]) == 1 and not lead["trend_ready"] and lead["change"] is None
    assert lead["needed_for_trend"] == 2
    assert sample["totals"]["answers"] == 4 and sample["totals"]["unique_questions"] == 2
    assert {m["id"] for m in sample["modes"]} == {"technical_deep_dive", "leadership_scenario"}
    only = progress(client, sample="true", mode="leadership_scenario")
    assert [s["question_mode"] for s in only["series"]] == ["leadership_scenario"]
    assert only["totals"]["answers"] == 1
    practiced = [t for d in sample["domains"] for t in d["topics"] if t["answers"]]
    assert sum(t["answers"] for t in practiced) == 4 and all(t["latest_score"] == 60 for t in practiced)

    # Once two of the four are real, each view holds its own kind only.
    with factory() as db, db.begin():
        first_two = list(db.scalars(select(EvaluationRun).order_by(EvaluationRun.created_at).limit(2)))
        for run in first_two:
            run.is_fixture = False
    assert progress(client)["totals"]["answers"] == 2 and progress(client)["hidden_answers"] == 2
    assert progress(client, sample="true")["totals"]["answers"] == 2


def test_trend_uses_comparable_answers_and_respects_the_period(client, factory):
    for _ in range(3):
        answered(client, question_id="tech_idempotent_retries")
    answered(client, question_id="tech_queue_ordering")
    make_real(factory, 48.0, 61.0, 74.0, 55.0)
    p = progress(client)
    line = p["series"][0]
    assert [pt["final"] for pt in line["points"]] == [48.0, 61.0, 74.0, 55.0]
    assert line["trend_ready"] and line["first"] == 48.0 and line["latest"] == 55.0 and line["change"] == 7.0
    assert p["totals"]["answers"] == 4 and p["totals"]["mean_coverage"] == 1.0
    group = p["criteria"][0]
    assert (group["rubric_id"], group["input_mode"]) == ("technical", "text")
    assert all(c["count"] == 4 and c["enough"] for c in group["criteria"])
    # Older answers fall out of a shorter period; nothing is extrapolated to fill it.
    with factory() as db, db.begin():
        db.execute(text("UPDATE attempt SET created_at = datetime(created_at, '-20 days')"))
        db.execute(text("UPDATE session SET created_at = datetime(created_at, '-20 days')"))
    assert progress(client, days=7)["series"] == [] and progress(client, days=7)["totals"]["answers"] == 0
    assert progress(client, days=30)["totals"]["answers"] == 4


def test_a_changed_judge_is_marked_in_the_trend_and_the_role_level_is_named(client, factory):
    for _ in range(4):
        answered(client, question_id="tech_idempotent_retries")
    make_real(factory, 48.0, 61.0, 74.0, 70.0)
    assert [pt["judge_changed"] for pt in progress(client)["series"][0]["points"]] == [False] * 4

    def judged_by(index, role, model):
        with factory() as db, db.begin():
            runs = list(
                db.scalars(select(EvaluationRun).order_by(EvaluationRun.created_at, EvaluationRun.id))
            )
            report = db.scalar(select(Report).where(Report.run_id == runs[index].id))
            report.content_json = {
                **report.content_json,
                "models": {**report.content_json["models"], role: model},
            }

    # A new coach model changes no score, so it is not a change of judge.
    judged_by(1, "coach", "another-model")
    assert [pt["judge_changed"] for pt in progress(client)["series"][0]["points"]] == [False] * 4
    for index in (2, 3):
        judged_by(index, "domain_judge", "another-model")
    line = progress(client)["series"][0]
    assert line["role_level"] == "senior"  # the level the question was written for
    assert [pt["judge_changed"] for pt in line["points"]] == [False, False, True, False]
    assert line["judge_changes"] == 1 and line["change"] == 22.0  # the line is kept, and labelled
    p = progress(client)
    assert p["criteria"][0]["role_level"] == "senior"
    assert all(row["role_level"] == "senior" for row in p["recurring_gaps"])


def test_held_feedback_and_feedback_on_a_deleted_source_stay_out_of_progress(client, factory):
    s = start(client, mode="mock_interview")
    answer(client, s["turns"][0]["id"])
    drain(client)
    assert progress(client, sample="true")["totals"]["answers"] == 0  # nothing judged yet, nothing shown
    finish(client, s["id"])
    assert progress(client, sample="true")["totals"]["answers"] == 1

    guide = paste(client)
    approve(client, guide["id"])
    answered(client, question_id="tech_idempotent_retries")
    assert progress(client, sample="true")["totals"]["answers"] == 2
    client.delete(f"/api/v1/sources/{guide['id']}", params={"confirm": "true"})
    assert progress(client, sample="true")["totals"]["answers"] == 1


# --- Baseline ----------------------------------------------------------------------------------------


def test_baseline_is_three_fixed_questions_with_feedback_at_the_end(client, gateway):
    assert "baseline" not in {m["id"] for m in client.get("/api/v1/modes").json()}
    assert client.post("/api/v1/sessions", json={"mode": "baseline"}).status_code == 422
    r = client.post("/api/v1/baseline")
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["mode"] == "baseline" and s["mode_label"] == "Baseline check"
    assert s["feedback_deferred"] and s["questions_remaining"] == 2 and not s["follow_up_available"]
    assert client.post("/api/v1/baseline").json()["id"] == s["id"]  # resumed, not started twice
    assert progress(client)["baseline"]["status"] == "in_progress"
    rubrics = [s["turns"][0]["rubric_id"]]
    answer(client, s["turns"][0]["id"])
    for _ in range(2):
        s = nxt(client, s["id"]).json()
        assert s["turns"][-1]["kind"] == "seed"  # never a follow-up
        rubrics.append(s["turns"][-1]["rubric_id"])
        answer(client, s["turns"][-1]["id"])
    assert rubrics == ["technical", "leadership", "briefing"]
    assert s["next_kind"] is None and nxt(client, s["id"]).status_code == 409
    assert gateway.calls == []  # nothing is judged before the end
    finish(client, s["id"])
    done = progress(client, sample="true")["baseline"]
    assert done["status"] == "done" and done["session_id"] == s["id"] and done["completed_at"]
    assert [(r["question_mode"], r["baseline"], r["latest"]) for r in done["comparison"]] == [
        ("technical_teach_back", 60.0, None),
        ("leadership_scenario", 60.0, None),
        ("executive_briefing", 60.0, None),
    ]
    # A later answer of the same kind, given the same way, is what the baseline is compared with.
    q = client.get(f"/api/v1/sessions/{s['id']}").json()["turns"][0]["question_id"]
    answered(client, mode="technical_teach_back", question_id=q)
    row = progress(client, sample="true")["baseline"]["comparison"][0]
    assert (row["latest"], row["change"], row["comparable_since"]) == (60.0, 0.0, 1)
    # A new baseline can be started once the last one is finished; it asks the same questions.
    again = client.post("/api/v1/baseline").json()
    assert again["id"] != s["id"] and again["turns"][0]["question_id"] == q


# --- Goals --------------------------------------------------------------------------------------------


def test_goals_point_at_the_catalog_and_deleting_asks_first(client):
    bad = client.post("/api/v1/goals", json={"kind": "topic", "ref": "not_a_topic"})
    assert bad.status_code == 422 and bad.json()["code"] == "unknown_goal_target"
    assert client.post("/api/v1/goals", json={"kind": "criterion", "ref": "depth"}).status_code == 422
    assert (
        client.post("/api/v1/goals", json={"kind": "topic", "ref": "ai_rag", "priority": 9}).status_code
        == 422
    )
    r = client.post(
        "/api/v1/goals",
        json={
            "kind": "topic",
            "ref": "ai_rag",
            "target": "Explain it to a CFO",
            "priority": 5,
            "due_date": "2027-01-31",
        },
    )
    assert r.status_code == 201, r.text
    g = r.json()
    assert (g["kind"], g["ref"], g["priority"], g["due_date"]) == ("topic", "ai_rag", 5, "2027-01-31")
    assert g["name"] and g["target"] == "Explain it to a CFO"
    area = client.post("/api/v1/goals", json={"kind": "domain", "ref": "leadership", "priority": 2}).json()
    assert [x["id"] for x in client.get("/api/v1/goals").json()] == [g["id"], area["id"]]  # highest first
    assert (
        client.put(
            f"/api/v1/goals/{g['id']}", json={"kind": "topic", "ref": "ai_rag", "due_date": "soon"}
        ).status_code
        == 422
    )
    edited = client.put(f"/api/v1/goals/{g['id']}", json={"kind": "topic", "ref": "ai_rag", "priority": 1})
    assert edited.json()["priority"] == 1 and edited.json()["due_date"] is None
    assert client.delete(f"/api/v1/goals/{g['id']}").status_code == 400
    assert client.delete(f"/api/v1/goals/{g['id']}", params={"confirm": "true"}).json() == {"deleted": True}
    assert client.delete(f"/api/v1/goals/{g['id']}", params={"confirm": "true"}).status_code == 404


def test_a_goal_is_measured_on_real_results_only_and_the_latest_answer_decides(client, factory):
    topic = client.post("/api/v1/goals", json={"kind": "topic", "ref": "sd_consistency_messaging"}).json()
    assert topic["progress"] == {
        "status": "not_started",
        "topics": 1,
        "practiced_topics": 0,
        "reached_topics": 0,
        "latest_score": None,
        "target_score": 70.0,
    }
    area = client.post("/api/v1/goals", json={"kind": "domain", "ref": "system_design"}).json()
    assert area["progress"]["topics"] >= 2 and area["progress"]["status"] == "not_started"
    assert progress(client)["goals"] == {"total": 2, "reached": 0}

    answered(client, question_id="tech_idempotent_retries")

    def goal(goal_id):
        return next(g for g in client.get("/api/v1/goals").json() if g["id"] == goal_id)["progress"]

    # Sample feedback is not an assessment, so it moves no goal.
    assert goal(topic["id"])["status"] == "not_started"
    make_real(factory, 82.0)
    assert (goal(topic["id"])["status"], goal(topic["id"])["latest_score"]) == ("reached", 82.0)
    one_of_many = goal(area["id"])
    assert (one_of_many["status"], one_of_many["practiced_topics"], one_of_many["reached_topics"]) == (
        "in_progress",
        1,
        1,
    )
    # Goals are counted over all time, whatever period or kind of question the page shows.
    assert progress(client, days=7, mode="leadership_scenario")["goals"] == {"total": 2, "reached": 1}
    assert progress(client, sample="true")["goals"] == {"total": 2, "reached": 1}
    # A later, weaker answer on the topic takes the goal back to in progress.
    answered(client, question_id="tech_idempotent_retries")
    make_real(factory, 82.0, 55.0)
    assert (goal(topic["id"])["status"], goal(topic["id"])["latest_score"]) == ("in_progress", 55.0)
    assert progress(client)["goals"] == {"total": 2, "reached": 0}


# --- Daily plan ---------------------------------------------------------------------------------------


def plan(client):
    r = client.get("/api/v1/plan/today")
    assert r.status_code == 200, r.text
    return r.json()


def test_the_first_plan_is_the_baseline_and_then_the_default_mix(client, gateway):
    p = plan(client)
    assert p["date"] == progress_service.local_today().isoformat() and p["minutes"] == 45
    assert [i["block"] for i in p["items"]] == ["baseline"] and p["real_answers"] == 0
    item = p["items"][0]
    assert item["status"] == "todo" and item["question_text"] is None and item["confidence"] == "none"
    assert p["priorities"] == [] and p["baseline"]["status"] == "none"
    assert plan(client) == p  # the same plan all day until it is rebuilt

    r = client.post("/api/v1/plan/today/items/baseline/start")
    assert r.status_code == 201 and r.json()["mode"] == "baseline"
    sid = r.json()["id"]
    assert client.post("/api/v1/plan/today/items/baseline/start").json()["id"] == sid
    assert plan(client)["items"][0]["status"] == "in_progress"
    finish(client, sid)
    # With the baseline finished the rest of the day is planned. The baseline stays, done.
    p = plan(client)
    mix = ["impromptu", "technical", "leadership", "interview"]
    assert [i["block"] for i in p["items"]] == ["baseline", *mix] and p["baseline"]["status"] == "done"
    assert (p["items"][0]["status"], p["items"][0]["session_id"]) == ("done", sid)
    assert (p["minutes"], p["planned_minutes"], p["remaining_minutes"]) == (45, 45 + 12, 45)

    assert client.post("/api/v1/plan/today", json={"minutes": 5}).status_code == 422
    p = client.post("/api/v1/plan/today", json={"minutes": 30}).json()
    assert [i["block"] for i in p["items"]] == ["baseline", *mix]
    assert (p["minutes"], p["planned_minutes"], p["remaining_minutes"]) == (30, 30 + 12, 30)
    rest = p["items"][1:]
    assert all(i["new_topic"] and i["question_text"] and i["status"] == "todo" for i in rest)
    assert all(i["evidence"]["scored_answers"] == 0 and i["confidence"] == "none" for i in rest)
    assert gateway.calls == []  # the plan is rules, never a model
    assert client.post("/api/v1/plan/today/items/nope/start").status_code == 404


def test_a_baseline_started_from_another_page_is_the_plans_baseline(client):
    assert [i["block"] for i in plan(client)["items"]] == ["baseline"]
    s = client.post("/api/v1/baseline").json()  # the Progress page, not the plan item
    item = plan(client)["items"][0]
    assert (item["status"], item["session_id"]) == ("in_progress", s["id"])
    finish(client, s["id"])
    p = plan(client)
    assert [i["block"] for i in p["items"]][:2] == ["baseline", "impromptu"]
    assert (p["items"][0]["status"], p["items"][0]["session_id"]) == ("done", s["id"])


def test_rebuilding_keeps_what_was_started_and_plans_the_rest(client):
    s = client.post("/api/v1/baseline").json()
    finish(client, s["id"])
    p = client.post("/api/v1/plan/today", json={"minutes": 45}).json()
    tech = next(i for i in p["items"] if i["block"] == "technical")
    lead = next(i for i in p["items"] if i["block"] == "leadership")
    session = client.post(f"/api/v1/plan/today/items/{tech['id']}/start").json()
    client.post(f"/api/v1/plan/today/items/{lead['id']}/skip")
    again = client.post("/api/v1/plan/today", json={"minutes": 20}).json()
    kept = [i for i in again["items"] if i["block"] == "technical"]
    assert len(kept) == 1 and again["items"][0] == kept[0]  # started items come first
    assert (kept[0]["question_id"], kept[0]["session_id"], kept[0]["status"], kept[0]["minutes"]) == (
        tech["question_id"],
        session["id"],
        "in_progress",
        tech["minutes"],
    )
    others = [i for i in again["items"] if i["block"] != "technical"]
    assert tech["question_id"] not in [i["question_id"] for i in others]
    # A skipped item was never started, so it is planned again.
    assert next(i for i in others if i["block"] == "leadership")["status"] == "todo"
    assert again["minutes"] == 20
    assert again["remaining_minutes"] == again["planned_minutes"] == sum(i["minutes"] for i in again["items"])


def test_plan_items_start_sessions_track_them_and_can_be_skipped(client, factory):
    s = client.post("/api/v1/baseline").json()
    finish(client, s["id"])
    p = client.post("/api/v1/plan/today", json={"minutes": 45}).json()
    tech = next(i for i in p["items"] if i["block"] == "technical")
    r = client.post(f"/api/v1/plan/today/items/{tech['id']}/start")
    assert r.status_code == 201, r.text
    session = r.json()
    assert session["mode"] == tech["mode"] and session["turns"][0]["question_id"] == tech["question_id"]
    assert session["turns"][0]["question_text"] == tech["question_text"]
    again = client.post(f"/api/v1/plan/today/items/{tech['id']}/start").json()
    assert again["id"] == session["id"]
    item = next(i for i in plan(client)["items"] if i["id"] == tech["id"])
    assert item["status"] == "in_progress" and item["session_id"] == session["id"]
    answer(client, session["turns"][0]["id"])
    drain(client)
    finish(client, session["id"])
    assert next(i for i in plan(client)["items"] if i["id"] == tech["id"])["status"] == "done"

    skipped = client.post("/api/v1/plan/today/items/impromptu/skip").json()
    assert next(i for i in skipped["items"] if i["id"] == "impromptu")["status"] == "skipped"
    assert skipped["planned_minutes"] == 45 - 5
    # Deleting the session an item started puts the item back, instead of pointing at nothing.
    client.delete(f"/api/v1/sessions/{session['id']}", params={"confirm": "true"})
    item = next(i for i in plan(client)["items"] if i["id"] == tech["id"])
    assert item["status"] == "todo" and item["session_id"] is None
    with factory() as db:
        assert len(list(db.scalars(select(PracticePlan)))) == 1


def test_real_results_drive_the_plan_and_the_priorities(client, factory):
    base = client.post("/api/v1/baseline").json()
    finish(client, base["id"])
    for _ in range(2):
        answered(client, mode="technical_teach_back", question_id="teach_caching_basics")
    answered(client, mode="leadership_scenario")
    make_real(factory, 41.0, 46.0, 88.0)
    shift_attempts(factory, days=1)
    client.post("/api/v1/goals", json={"kind": "domain", "ref": "leadership", "priority": 4})
    p = client.post("/api/v1/plan/today", json={"minutes": 45}).json()
    assert p["real_answers"] == 3 and not any("sample" in n.lower() for n in p["notes"])
    tech = next(i for i in p["items"] if i["block"] == "technical")
    assert tech["question_id"] == "teach_caching_basics" and tech["purpose"] == "weakness"
    assert tech["evidence"] == {"answers": 2, "scored_answers": 2, "latest_score": 46.0}
    assert tech["confidence"] == "low" and "from 2 scored answers" in tech["reason"]
    lead = next(i for i in p["items"] if i["block"] == "leadership")
    assert "You set a goal on this (priority 4)" in lead["reason"]
    assert [(x["topic_id"], x["latest_score"], x["confidence"]) for x in p["priorities"]] == [
        (tech["topic_id"], 46.0, "low")
    ]


def test_purge_removes_sources_goals_and_plans(client, factory):
    approve(client, paste(client)["id"])
    client.post("/api/v1/goals", json={"kind": "topic", "ref": "ai_rag"})
    plan(client)
    r = client.post("/api/v1/data/purge", json={"confirm": "DELETE ALL"}).json()
    assert (r["deleted_sources"], r["deleted_goals"]) == (1, 1)
    assert client.get("/api/v1/sources").json() == [] and client.get("/api/v1/goals").json() == []
    assert client.get("/api/v1/sources/search", params={"q": "delivery"}).json()["hits"] == []
    with factory() as db:
        assert db.scalar(select(PracticePlan)) is None and db.scalar(select(Goal)) is None
        assert db.scalar(select(PracticeSession)) is None
        assert db.execute(text("select count(*) from source_chunk_fts")).scalar() == 0


# --- Migration ------------------------------------------------------------------------------------------


def test_0005_adds_columns_without_touching_sources_or_runs(tmp_path: Path) -> None:
    db = tmp_path / "articulaite.sqlite3"
    migrate_to(db, "0004")
    con = sqlite3.connect(db)
    con.execute("pragma foreign_keys=on")
    con.execute(
        "insert into source(id, title, source_type, sha256, parse_status, created_at)"
        " values ('src1','Guide','txt','abc','parsed','2026-12-10')"
    )
    con.execute(
        "insert into source_chunk(id, source_id, ordinal, text, locator_json)"
        " values ('c1','src1',0,'some text','{}')"
    )
    con.execute(
        "insert into session(id, mode, persona, target_role, difficulty, duration_target_s, feedback_policy,"
        " status, blueprint_json, row_version, created_at) values"
        " ('s1','technical_deep_dive','p','',3,900,'immediate','ACTIVE','{}',1,'2026-12-10')"
    )
    con.execute(
        "insert into turn(id, session_id, ordinal, question_text, question_objectives_json, status, persona,"
        " difficulty, kind) values ('t1','s1',1,'q','[]','QUESTION_READY','p',3,'seed')"
    )
    con.execute(
        "insert into attempt(id, turn_id, input_mode, status, created_at)"
        " values ('a1','t1','text','EVALUATED','2026-12-10')"
    )
    con.execute("insert into rubric(id, name) values ('technical','Technical')")
    con.execute(
        "insert into rubric_version(id, rubric_id, semver, status, definition_json, hash)"
        " values ('rv1','technical','0.1.0','draft','{}','h')"
    )
    con.execute(
        "insert into evaluation_run(id, attempt_id, rubric_version_id, prompt_version, status, is_fixture,"
        " created_at) values ('r1','a1','rv1','p','completed',0,'2026-12-10')"
    )
    con.execute(
        "insert into criterion_result(id, run_id, criterion_id, status, rationale, evidence_ids_json,"
        " missing_json, action, quality) values ('cr1','r1','depth','scored','','[]','[]','','high')"
    )
    con.execute(
        "insert into profile(id, display_name, target_roles_json, interests_json, goals_json,"
        " share_with_coach, updated_at) values ('p1','', '[]', '[]', '[]', 0, '2026-12-10')"
    )
    con.execute(
        "insert into practice_plan(id, profile_id, date, items_json, status)"
        " values ('pp1','p1','2026-12-09','[]','planned')"
    )
    con.commit()
    con.close()
    migrate_to(db, "0005")
    con = sqlite3.connect(db)
    assert con.execute("select category, author, char_count, notes_json from source").fetchall() == [
        ("user_notes", "", 0, "[]")
    ]
    assert con.execute("select id from source_chunk").fetchall() == [("c1",)]
    assert con.execute("select id, invalidated_reason from evaluation_run").fetchall() == [("r1", None)]
    assert con.execute("select id from criterion_result").fetchall() == [("cr1",)]
    assert con.execute("select minutes, notes_json, created_at from practice_plan").fetchall() == [
        (45, "[]", None)
    ]
    con.close()
    migrate_to(db, "0004", down=True)
    con = sqlite3.connect(db)
    assert "category" not in {r[1] for r in con.execute("pragma table_info(source)")}
    assert "invalidated_reason" not in {r[1] for r in con.execute("pragma table_info(evaluation_run)")}
    assert con.execute("select id from source_chunk").fetchall() == [("c1",)]
    assert con.execute("select id from criterion_result").fetchall() == [("cr1",)]
    assert con.execute("select id from practice_plan").fetchall() == [("pp1",)]
