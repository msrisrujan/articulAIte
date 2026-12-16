from __future__ import annotations

import sqlite3
from pathlib import Path

from tests_support import migrate_to


def test_fresh_migration_creates_schema_and_fts(tmp_path: Path) -> None:
    db = tmp_path / "articulaite.sqlite3"
    migrate_to(db, "head")
    con = sqlite3.connect(db)
    names = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    for table in (
        "session",
        "turn",
        "attempt",
        "transcript",
        "evaluation_run",
        "criterion_result",
        "job",
        "session_event",
        "usage_event",
        "source_chunk_fts",
        "idempotency",
    ):
        assert table in names
    con.execute(
        "insert into source_chunk_fts(text, chunk_id, source_id) "
        "values ('idempotent replay of delta', 'c1', 's1')"
    )
    hits = con.execute(
        "select chunk_id from source_chunk_fts where source_chunk_fts match 'replay'"
    ).fetchall()
    assert hits == [("c1",)]


def test_downgrade_to_base(tmp_path: Path) -> None:
    db = tmp_path / "articulaite.sqlite3"
    migrate_to(db, "head")
    migrate_to(db, "base", down=True)
    con = sqlite3.connect(db)
    names = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert names <= {"alembic_version"}


def test_0002_adds_practice_columns_and_keeps_rows(tmp_path: Path) -> None:
    db = tmp_path / "articulaite.sqlite3"
    migrate_to(db, "0001")
    con = sqlite3.connect(db)
    con.execute(
        "insert into session(id, mode, persona, target_role, difficulty, duration_target_s, feedback_policy,"
        " status, blueprint_json, row_version, created_at) values"
        " ('s1','technical_deep_dive','p','',3,900,'immediate','ACTIVE','{}',1,'2026-12-10')"
    )
    con.execute(
        "insert into turn(id, session_id, ordinal, question_text, question_objectives_json, status, persona,"
        " difficulty) values ('t1','s1',1,'q','[]','QUESTION_READY','p',3)"
    )
    con.execute(
        "insert into attempt(id, turn_id, input_mode, status, created_at)"
        " values ('a1','t1','text','UPLOADED','2026-12-10')"
    )
    con.commit()
    con.close()
    migrate_to(db, "0002")
    con = sqlite3.connect(db)

    def cols(table: str) -> set[str]:
        return {r[1] for r in con.execute(f"pragma table_info({table})")}

    assert "error_code" in cols("attempt")
    assert "normalized_key" in cols("audio_asset")
    assert {"transcript_id", "error_code"} <= cols("evaluation_run")
    assert con.execute("select id, error_code from attempt").fetchall() == [("a1", None)]
    con.close()
    migrate_to(db, "0001", down=True)
    con = sqlite3.connect(db)
    assert "error_code" not in cols("attempt")
    assert con.execute("select id from attempt").fetchall() == [("a1",)]


def test_0003_backfills_turn_rubric(tmp_path: Path) -> None:
    db = tmp_path / "articulaite.sqlite3"
    migrate_to(db, "0002")
    con = sqlite3.connect(db)
    con.execute(
        "insert into session(id, mode, persona, target_role, difficulty, duration_target_s, feedback_policy,"
        " status, blueprint_json, row_version, created_at) values"
        " ('s1','technical_deep_dive','p','',3,900,'immediate','ACTIVE','{}',1,'2026-12-10')"
    )
    con.execute(
        "insert into turn(id, session_id, ordinal, question_text, question_objectives_json, status, persona,"
        " difficulty) values ('t1','s1',1,'q','[]','QUESTION_READY','p',3)"
    )
    con.commit()
    con.close()
    migrate_to(db, "head")
    con = sqlite3.connect(db)
    assert con.execute("select rubric_id from turn").fetchall() == [("technical",)]
    con.close()
    migrate_to(db, "0002", down=True)
    con = sqlite3.connect(db)
    assert "rubric_id" not in {r[1] for r in con.execute("pragma table_info(turn)")}
    assert con.execute("select id from turn").fetchall() == [("t1",)]


def test_out_of_date_database_is_reported_in_one_clear_line(tmp_path: Path) -> None:
    """Starting the app on a database from an older version says what to run."""
    from sqlalchemy import text

    from app.db.session import make_engine, make_session_factory
    from app.services.health import check_db, known_schemas, schema_problem
    from app.settings import Settings

    s = Settings(data_dir=tmp_path / "data")
    assert "make setup" in (schema_problem(s) or "")  # no database at all
    s.ensure_dirs()
    migrate_to(s.db_path, "0001")
    head, _ = known_schemas()
    problem = schema_problem(s) or ""
    assert "schema 0001" in problem and f"needs {head}" in problem and "make migrate" in problem
    factory = make_session_factory(make_engine(s.db_path))
    check = check_db(factory)
    assert check.status == "fail" and "make migrate" in check.detail

    migrate_to(s.db_path, "head")
    assert schema_problem(s) is None and check_db(factory).status == "ok"

    # A database from a newer version of the app is not something `make migrate` can fix.
    with factory() as db, db.begin():
        db.execute(text("UPDATE alembic_version SET version_num = '9999'"))
    assert "newer version" in (schema_problem(s) or "") and check_db(factory).status == "fail"


def _seed_practice_rows(con: sqlite3.Connection) -> None:
    con.execute(
        "insert into session(id, mode, persona, target_role, difficulty, duration_target_s, feedback_policy,"
        " status, blueprint_json, row_version, created_at) values"
        " ('s1','technical_deep_dive','p','',3,900,'immediate','ACTIVE','{}',1,'2026-12-10')"
    )
    con.execute(
        "insert into turn(id, session_id, ordinal, question_id, question_text, question_objectives_json,"
        " status, persona, difficulty, rubric_id) values"
        " ('t1','s1',1,'idempotent_retries','q','[]','QUESTION_READY','p',3,'technical'),"
        " ('t2','s1',2,NULL,'follow-up','[]','QUESTION_READY','p',3,'technical')"
    )
    con.execute(
        "insert into attempt(id, turn_id, input_mode, status, created_at)"
        " values ('a1','t1','text','UPLOADED','2026-12-10')"
    )
    con.execute(
        "insert into profile(id, display_name, target_roles_json, interests_json, goals_json,"
        " updated_at) values ('p1','', '[]', '[]', '[]', '2026-12-10')"
    )
    con.commit()


def test_0004_keeps_every_session_turn_and_answer(tmp_path: Path) -> None:
    """Rebuilding ``session`` or ``turn`` would cascade-delete answers, so 0004 only adds columns."""
    db = tmp_path / "articulaite.sqlite3"
    migrate_to(db, "0003")
    con = sqlite3.connect(db)
    _seed_practice_rows(con)
    con.close()
    migrate_to(db, "0004")
    con = sqlite3.connect(db)
    assert con.execute("select id, kind, slot_id from turn order by id").fetchall() == [
        ("t1", "seed", None),
        ("t2", "follow_up", None),
    ]
    assert con.execute("select id from attempt").fetchall() == [("a1",)]
    assert con.execute("select id, plan_id from session").fetchall() == [("s1", None)]
    assert con.execute("select share_with_coach from profile").fetchall() == [(0,)]
    assert con.execute("select count(*) from interview_plan").fetchone() == (0,)
    con.close()
    migrate_to(db, "0003", down=True)
    con = sqlite3.connect(db)
    assert con.execute("select id from turn order by id").fetchall() == [("t1",), ("t2",)]
    assert con.execute("select id from attempt").fetchall() == [("a1",)]
    names = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert "interview_plan" not in names
    assert "kind" not in {r[1] for r in con.execute("pragma table_info(turn)")}


def test_0006_adds_studio_columns_and_tables_without_touching_runs(tmp_path: Path) -> None:
    """``rubric_version``, ``evaluation_run`` and ``turn`` are parents of other tables, so
    0006 only adds columns to them; every stored result has to survive both directions."""
    db = tmp_path / "articulaite.sqlite3"
    migrate_to(db, "0005")
    con = sqlite3.connect(db)
    con.execute("pragma foreign_keys=on")
    _seed_practice_rows(con)
    con.execute("insert into rubric(id, name) values ('technical','Technical')")
    con.execute(
        "insert into rubric_version(id, rubric_id, semver, status, definition_json, hash)"
        " values ('rv1','technical','0.1.0','draft','{}','h')"
    )
    con.execute(
        "insert into evaluation_run(id, attempt_id, rubric_version_id, prompt_version, status, is_fixture,"
        " final_score, created_at) values ('r1','a1','rv1','p','completed',0,61.5,'2026-12-10')"
    )
    con.execute(
        "insert into criterion_result(id, run_id, criterion_id, score, status, rationale, evidence_ids_json,"
        " missing_json, action, quality) values ('cr1','r1','depth',6,'scored','','[]','[]','','high')"
    )
    con.execute(
        "insert into report(id, run_id, version, content_json, created_at)"
        " values ('rep1','r1',1,'{\"score\": {\"final\": 61.5}}','2026-12-10')"
    )
    con.commit()
    con.close()
    migrate_to(db, "0006")
    con = sqlite3.connect(db)
    con.execute("pragma foreign_keys=on")
    assert con.execute("select id, origin, parent_semver, updated_at from rubric_version").fetchall() == [
        ("rv1", "seed", None, None)
    ]
    assert con.execute('select id, final_score, "trigger", dispute_id from evaluation_run').fetchall() == [
        ("r1", 61.5, "first", None)
    ]
    assert con.execute("select id, score from criterion_result").fetchall() == [("cr1", 6)]
    assert con.execute("select content_json from report").fetchall() == [('{"score": {"final": 61.5}}',)]
    # Questions asked before role wording existed were asked in their own wording.
    assert con.execute("select id, role_level from turn order by id").fetchall() == [
        ("t1", None),
        ("t2", None),
    ]
    assert con.execute("select id, turn_id from attempt").fetchall() == [("a1", "t1")]
    con.execute("update turn set role_level = 'director' where id = 't1'")
    names = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert {"score_dispute", "audit_event", "calibration_run"} <= names
    con.execute(
        "insert into score_dispute(id, attempt_id, run_id, reason, status, outcome_json, created_at)"
        " values ('d1','a1','r1','because','open','{}','2026-12-10')"
    )
    con.commit()
    con.execute("delete from attempt where id = 'a1'")  # a dispute goes with its answer
    con.commit()
    assert con.execute("select count(*) from score_dispute").fetchone() == (0,)
    con.execute(
        "insert into attempt(id, turn_id, input_mode, status, created_at)"
        " values ('a2','t1','text','UPLOADED','2026-12-10')"
    )
    con.commit()
    con.close()
    migrate_to(db, "0005", down=True)
    con = sqlite3.connect(db)
    assert "role_level" not in {r[1] for r in con.execute("pragma table_info(turn)")}
    assert con.execute("select id, turn_id from attempt").fetchall() == [("a2", "t1")]  # answers survive
    names = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert not {"score_dispute", "audit_event", "calibration_run"} & names
    assert "origin" not in {r[1] for r in con.execute("pragma table_info(rubric_version)")}
    assert "trigger" not in {r[1] for r in con.execute("pragma table_info(evaluation_run)")}
    assert con.execute("select id from rubric_version").fetchall() == [("rv1",)]
    assert con.execute("select id from turn order by id").fetchall() == [("t1",), ("t2",)]


def test_0008_adds_quick_feedback_without_touching_runs(tmp_path: Path) -> None:
    """``evaluation_run`` is the parent of results, claims and reports: 0008 only adds a column."""
    db = tmp_path / "articulaite.sqlite3"
    migrate_to(db, "0007")
    con = sqlite3.connect(db)
    con.execute("pragma foreign_keys=on")
    _seed_practice_rows(con)
    con.execute("insert into rubric(id, name) values ('technical','Technical')")
    con.execute(
        "insert into rubric_version(id, rubric_id, semver, status, definition_json, hash)"
        " values ('rv1','technical','0.1.0','draft','{}','h')"
    )
    con.execute(
        "insert into evaluation_run(id, attempt_id, rubric_version_id, prompt_version, status, is_fixture,"
        " final_score, created_at) values ('r1','a1','rv1','p','completed',0,61.5,'2026-12-10')"
    )
    con.execute(
        "insert into criterion_result(id, run_id, criterion_id, score, status, rationale, evidence_ids_json,"
        " missing_json, action, quality) values ('cr1','r1','depth',6,'scored','','[]','[]','','high')"
    )
    con.execute(
        "insert into report(id, run_id, version, content_json, created_at)"
        " values ('rep1','r1',1,'{}','2026-12-10')"
    )
    con.commit()
    con.close()
    migrate_to(db, "0008")
    con = sqlite3.connect(db)
    assert con.execute("select id, final_score, quick_json from evaluation_run").fetchall() == [
        ("r1", 61.5, None)
    ]
    assert con.execute("select id from criterion_result").fetchall() == [("cr1",)]
    assert con.execute("select id from report").fetchall() == [("rep1",)]
    con.execute("update evaluation_run set quick_json = '{}' where id = 'r1'")
    con.commit()
    con.close()
    migrate_to(db, "0007", down=True)
    con = sqlite3.connect(db)
    assert "quick_json" not in {r[1] for r in con.execute("pragma table_info(evaluation_run)")}
    assert con.execute("select id, final_score from evaluation_run").fetchall() == [("r1", 61.5)]
    assert con.execute("select id from criterion_result").fetchall() == [("cr1",)]
    assert con.execute("select id from report").fetchall() == [("rep1",)]
    assert con.execute("select id from attempt").fetchall() == [("a1",)]
    con.close()


def test_the_models_and_the_migrated_schema_have_the_same_columns(tmp_path: Path) -> None:
    """A column added to a model without a migration (or the other way round) fails here."""
    from app.db.models import Base

    db = tmp_path / "articulaite.sqlite3"
    migrate_to(db, "head")
    con = sqlite3.connect(db)
    for name, table in Base.metadata.tables.items():
        migrated = {r[1] for r in con.execute(f'pragma table_info("{name}")')}
        assert migrated == set(table.columns.keys()), name
