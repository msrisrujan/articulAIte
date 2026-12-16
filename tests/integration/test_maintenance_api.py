"""Backups, restore into a fresh folder, cleanup after deletes, and the usage summary."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import FakeStt, drain
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests_support import answer_text, migrate_to, start_session

import app as app_package
from app.db.models import AuditEvent, UsageEvent
from app.main import create_app
from app.services import backup as backup_service
from app.services.backup import BackupError
from app.settings import Settings

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
ROOT = Path(__file__).resolve().parents[2]


def speak(client, turn_id):
    from test_practice_api import wav_bytes

    r = client.post(f"/api/v1/turns/{turn_id}/attempts/audio", content=wav_bytes())
    assert r.status_code == 202, r.text
    drain(client)
    return client.get(f"/api/v1/attempts/{r.json()['id']}").json()


def practise(client):
    """One typed answer and one spoken answer, both judged."""
    typed = start_session(client, question_id="tech_idempotent_retries")
    a = answer_text(client, typed["turns"][0]["id"])
    drain(client)
    spoken = start_session(client)
    b = speak(client, spoken["turns"][0]["id"])
    assert b["status"] == "EVALUATED" and b["audio"]["url"]
    return typed, a, spoken, b


def media_files(settings):
    return sorted(p.name for p in settings.media_dir.iterdir())


def open_app(data_dir, gateway):
    settings = Settings(data_dir=data_dir)
    app = create_app(settings, gateway, stt=FakeStt(), start_worker=False)
    client = TestClient(app, base_url="http://127.0.0.1")
    client.headers["x-articulaite-token"] = app.state.local_token
    return client


@needs_ffmpeg
def test_a_backup_is_restored_into_a_fresh_data_folder_and_the_app_runs_on_it(
    client, settings, gateway, tmp_path
):
    """Acceptance: backup restored into fresh local data directory."""
    typed, a, spoken, b = practise(client)
    client.put("/api/v1/settings", json={"tts_rate": 0.8})
    draft = client.post("/api/v1/rubrics/technical/drafts", json={"from_version": "0.1.0"}).json()
    listing = client.post("/api/v1/backups", json={"include_recordings": True})
    assert listing.status_code == 201, listing.text
    listing = listing.json()
    made = listing["backups"][0]
    assert (
        made["recordings_included"] and made["restorable"] and made["app_version"] == app_package.__version__
    )
    assert made["schema_revision"] == "0007" and made["files"] == 3 and made["recordings_missing"] == 0
    assert made["counts"] == {
        "sessions": 2,
        "answers": 2,
        "evaluations": 2,
        "sources": 0,
        "rubric_versions": 2,
        "recordings": 1,
    }
    folder = Path(listing["folder"]) / made["name"]
    assert folder.parent == settings.data_dir / "backups"
    assert listing["restore_command"] == f'make restore ARGS="--from {folder} --to ~/articulaite-restored"'
    manifest = json.loads((folder / "manifest.json").read_text())
    assert [f["path"] for f in manifest["files"]] == [
        "articulaite.sqlite3",
        *[f"media/{k}" for k in media_files(settings)],
    ]
    assert oct(folder.stat().st_mode & 0o777) == "0o700"
    assert all(oct(p.stat().st_mode & 0o777) == "0o600" for p in folder.rglob("*") if p.is_file())

    # Work done after the backup is not in it.
    later = start_session(client, question_id="tech_idempotent_retries")

    fresh = tmp_path / "restored"
    result = backup_service.restore_backup(folder, fresh)
    assert result["counts"]["sessions"] == 2 and result["recordings_restored"] == 2
    assert result["recordings_not_in_backup"] == 0 and result["schema_revision"] == "0007"
    assert sorted(p.name for p in (fresh / "media").iterdir()) == media_files(settings)
    with open_app(fresh, gateway) as restored:
        history = restored.get("/api/v1/history").json()
        assert history["total"] == 2 and later["id"] not in [i["id"] for i in history["items"]]
        again = restored.get(f"/api/v1/attempts/{a['id']}").json()
        assert again["evaluation"] == a_view(client, a["id"])["evaluation"]
        voice = restored.get(f"/api/v1/attempts/{b['id']}").json()
        assert voice["audio"]["url"] and voice["audio"]["deleted"] is False
        audio = restored.get(voice["audio"]["url"])
        assert audio.status_code == 200 and audio.content[:4] == b"RIFF"
        assert restored.get("/api/v1/settings").json()["playback"]["rate"] == 0.8
        assert (
            restored.get(f"/api/v1/rubrics/technical/versions/{draft['version']}").json()["status"] == "draft"
        )
        assert restored.get("/api/v1/health").json()["status"] != "fail"
        log = restored.get("/api/v1/audit?prefix=backup.").json()["items"]
        assert [e["action"] for e in log] == ["backup.restored"]
        assert log[0]["details"]["recordings_restored"] == 2 and log[0]["subject_id"] == made["name"]
        # The restored copy is a working app: a new answer can be judged in it.
        s = start_session(restored, question_id="tech_idempotent_retries")
        new = answer_text(restored, s["turns"][0]["id"])
        drain(restored)
        assert restored.get(f"/api/v1/attempts/{new['id']}").json()["status"] == "EVALUATED"
    # The data folder that was in use is untouched by the restore.
    assert client.get("/api/v1/history").json()["total"] == 3


def a_view(client, attempt_id):
    return client.get(f"/api/v1/attempts/{attempt_id}").json()


@needs_ffmpeg
def test_a_backup_without_recordings_restores_feedback_and_says_playback_is_gone(
    client, settings, gateway, tmp_path
):
    _, _, _, b = practise(client)
    measured = client.get(f"/api/v1/attempts/{b['id']}").json()["metrics"]
    assert measured["metrics"]["filler_count"]["value"] == 1
    listing = client.post("/api/v1/backups", json={}).json()
    made = listing["backups"][0]
    assert made["recordings_included"] is False and made["files"] == 1
    assert not (Path(listing["folder"]) / made["name"] / "media").exists()
    result = backup_service.restore_backup(Path(listing["folder"]) / made["name"], tmp_path / "no-audio")
    assert result["recordings_restored"] == 0 and result["recordings_not_in_backup"] == 1
    with open_app(tmp_path / "no-audio", gateway) as restored:
        voice = restored.get(f"/api/v1/attempts/{b['id']}").json()
        assert voice["audio"]["deleted"] is True and voice["audio"]["url"] is None
        assert voice["transcript"]["text"] and voice["evaluation"]["report"]["score"]["final"] is not None
        assert voice["metrics"] == measured  # the measurements were kept exactly, values and reasons


def test_restore_checks_the_backup_and_never_writes_over_existing_data(client, settings, tmp_path):
    s = start_session(client, question_id="tech_idempotent_retries")
    answer_text(client, s["turns"][0]["id"])
    drain(client)
    made = client.post("/api/v1/backups", json={}).json()
    folder = Path(made["folder"]) / made["backups"][0]["name"]

    def refused(src, dest):
        with pytest.raises(BackupError) as err:
            backup_service.restore_backup(src, dest)
        return err.value.code

    # Into the folder in use, or any folder with files: refused before anything is copied.
    before = sorted(p.name for p in settings.data_dir.iterdir())
    assert refused(folder, settings.data_dir) == "destination_not_empty"
    assert sorted(p.name for p in settings.data_dir.iterdir()) == before
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "notes.txt").write_text("mine")
    assert refused(folder, occupied) == "destination_not_empty"
    assert [p.name for p in occupied.iterdir()] == ["notes.txt"]
    assert refused(tmp_path / "no-such-backup", tmp_path / "x1") == "not_found"

    def copy(name):
        target = tmp_path / name
        shutil.copytree(folder, target)
        return target, json.loads((target / "manifest.json").read_text())

    def rewrite(target, manifest):
        (target / "manifest.json").write_text(json.dumps(manifest))

    # A database changed after the backup was made no longer matches its checksum.
    tampered, _ = copy("tampered")
    with (tampered / "articulaite.sqlite3").open("ab") as fh:
        fh.write(b"extra")
    assert refused(tampered, tmp_path / "x2") == "file_changed"
    # A manifest cannot point outside the backup, at a link, or at a file type a backup never holds.
    for i, path in enumerate(
        ("../../etc/passwd", "/etc/passwd", "media/../articulaite.sqlite3", "media/notes.txt", "local-token")
    ):
        evil, manifest = copy(f"evil{i}")
        manifest["files"].append({"path": path, "bytes": 1, "sha256": "0" * 64})
        rewrite(evil, manifest)
        assert refused(evil, tmp_path / f"y{i}") == "bad_manifest", path
        assert not (tmp_path / f"y{i}").exists()
    linked, manifest = copy("linked")
    key = "0" * 32 + ".wav"
    (linked / "media").mkdir()
    os.symlink("/etc/hostname", linked / "media" / key)
    manifest["files"].append({"path": f"media/{key}", "bytes": 1, "sha256": "0" * 64})
    rewrite(linked, manifest)
    assert refused(linked, tmp_path / "x3") == "file_missing"
    twice, manifest = copy("twice")
    manifest["files"].append(dict(manifest["files"][0]))
    rewrite(twice, manifest)
    assert refused(twice, tmp_path / "x4") == "bad_manifest"
    # Made by something else, by a format this version cannot check, or by a newer app.
    other, manifest = copy("other")
    rewrite(other, {**manifest, "app": "something-else"})
    assert refused(other, tmp_path / "x5") == "bad_manifest"
    legacy, manifest = copy("legacy")
    rewrite(legacy, {"created_at": "20261201-000000", "app_version": "0.1.0", "media_included": False})
    assert refused(legacy, tmp_path / "x6") == "bad_manifest"
    old_format, manifest = copy("oldformat")
    rewrite(old_format, {**manifest, "format": 0})
    assert refused(old_format, tmp_path / "x7") == "unsupported_format"
    newer, manifest = copy("newer")
    rewrite(newer, {**manifest, "schema_revision": "9999"})
    assert refused(newer, tmp_path / "x8") == "newer_backup"
    assert not any((tmp_path / f"x{i}").exists() for i in range(1, 9))


def test_a_backup_from_an_older_schema_is_brought_up_to_date_on_restore(settings, tmp_path, gateway):
    """A backup made before this release (schema 0005) restores into the current schema."""
    migrate_to(settings.db_path, "0005")
    con = sqlite3.connect(settings.db_path)
    con.execute("INSERT INTO rubric (id, name) VALUES ('technical', 'Technical')")
    con.execute(
        "INSERT INTO rubric_version (id, rubric_id, semver, status, definition_json, hash) "
        "VALUES ('v1', 'technical', '0.1.0', 'draft', '{}', 'h')"
    )
    con.commit()
    con.close()
    made = backup_service.create_backup(settings, include_recordings=False)
    assert made["schema_revision"] == "0005" and made["counts"]["rubric_versions"] == 1
    folder = settings.data_dir / "backups" / made["name"]
    result = backup_service.restore_backup(folder, tmp_path / "upgraded")
    assert (result["from_schema_revision"], result["schema_revision"]) == ("0005", "0007")
    con = sqlite3.connect(tmp_path / "upgraded" / "articulaite.sqlite3")
    assert con.execute("SELECT origin FROM rubric_version").fetchall() == [("seed",)]
    assert con.execute("SELECT action FROM audit_event").fetchall() == [("backup.restored",)]
    con.close()


def test_backups_are_listed_deleted_by_name_only_and_kept_by_delete_everything(client, settings):
    assert client.get("/api/v1/backups").json()["backups"] == []
    first = client.post("/api/v1/backups", json={}).json()["backups"][0]["name"]
    listing = client.post("/api/v1/backups", json={}).json()
    names = [b["name"] for b in listing["backups"]]
    assert len(names) == 2 and first in names and len(set(names)) == 2  # same second: a distinct name
    root = settings.data_dir / "backups"
    # Things in the folder that are not this app's backups are neither listed nor deletable.
    (root / "notes").mkdir()
    (root / "20260101-000000").mkdir()  # the right name, but no manifest
    legacy = root / "20260102-000000"
    legacy.mkdir()
    (legacy / "manifest.json").write_text(
        '{"created_at": "20260102-000000", "app_version": "0.1.0", "media_included": true}'
    )
    listing = client.get("/api/v1/backups").json()
    assert [b["name"] for b in listing["backups"]] == [*sorted(names, reverse=True), "20260102-000000"]
    old = listing["backups"][-1]
    assert old["restorable"] is False and old["bytes"] is None and old["recordings_included"] is True

    assert client.delete(f"/api/v1/backups/{first}").status_code == 400  # needs confirm=true
    for bad in ("notes", "..", "%2E%2E", "20260101-000000%2F..", "articulaite.sqlite3"):
        r = client.delete(f"/api/v1/backups/{bad}?confirm=true")
        assert r.status_code in (404, 422), bad
    assert client.delete("/api/v1/backups/20261231-235959?confirm=true").status_code == 404
    assert (root / "notes").is_dir() and settings.db_path.exists()
    assert client.delete(f"/api/v1/backups/{first}?confirm=true").json() == {"deleted": True}
    assert not (root / first).exists()

    purged = client.post("/api/v1/data/purge", json={"confirm": "DELETE ALL"}).json()
    assert purged["backups_kept"] == 2 and len(client.get("/api/v1/backups").json()["backups"]) == 2
    events = [e["action"] for e in client.get("/api/v1/audit").json()["items"]]
    assert events == ["data.purged", "backup.deleted", "backup.created", "backup.created"]


@needs_ffmpeg
def test_deleting_cleans_up_what_the_app_left_outside_its_database(client, settings, factory):
    """Acceptance: deletion cleans app-owned artifacts, and only those."""
    sdk = client.app.state.sdk_sessions
    sandbox = settings.agent_sandbox_dir
    sdk.sessions = [SimpleNamespace(session_id=f"s{i}", cwd=str(sandbox)) for i in range(3)]
    sdk.sessions.append(SimpleNamespace(session_id="someone-elses", cwd=str(Path.home())))
    _, _, spoken, b = practise(client)
    kept = media_files(settings)
    assert len(kept) == 2
    media = settings.media_dir
    old_orphan, new_orphan = media / ("a" * 32 + ".wav"), media / ("b" * 32 + ".orig")
    stranger = media / "holiday.jpg"
    for p in (old_orphan, new_orphan, stranger):
        p.write_bytes(b"x")
    hour_ago = time.time() - 3600
    os.utime(old_orphan, (hour_ago, hour_ago))
    os.utime(stranger, (hour_ago, hour_ago))

    # "Clean up" removes the recording nothing refers to and this app's SDK transcripts.
    r = client.post("/api/v1/data/cleanup")
    assert r.json() == {"orphan_files_deleted": 1, "sdk_transcripts_deleted": 3, "voice_clips_deleted": 0}
    assert sdk.deleted == ["s0", "s1", "s2"] and [s.session_id for s in sdk.sessions] == ["someone-elses"]
    # A file that may belong to an upload in progress, files the app did not write and every
    # recording an answer still uses are left alone.
    assert media_files(settings) == sorted([*kept, new_orphan.name, stranger.name])
    assert client.get(b["audio"]["url"]).status_code == 200

    # Deleting a session removes its recordings and, with nothing else running, the transcripts.
    sdk.sessions.append(SimpleNamespace(session_id="s9", cwd=str(sandbox)))
    assert client.delete(f"/api/v1/sessions/{spoken['id']}?confirm=true").json() == {
        "deleted_sessions": 1,
        "deleted_recordings": 1,
    }
    assert sdk.deleted[-1] == "s9" and media_files(settings) == sorted([new_orphan.name, stranger.name])
    assert client.get(b["audio"]["url"]).status_code == 404

    # Delete everything also sweeps the recording file that had been too new to judge.
    sdk.sessions.append(SimpleNamespace(session_id="s10", cwd=str(sandbox)))
    purged = client.post("/api/v1/data/purge", json={"confirm": "DELETE ALL"}).json()
    assert purged["deleted_orphan_files"] == 1 and purged["deleted_sdk_transcripts"] == 1
    assert purged["deleted_sessions"] == 1 and purged["backups_kept"] == 0
    assert media_files(settings) == [stranger.name]
    assert [s.session_id for s in sdk.sessions] == ["someone-elses"]  # never this app's to delete
    with factory() as db:
        log = [(e.action, e.details_json) for e in db.scalars(select(AuditEvent).order_by(AuditEvent.at))]
    assert [a for a, _ in log] == ["data.cleaned", "session.deleted", "data.purged"]
    assert log[0][1] == {"orphan_files_deleted": 1, "sdk_transcripts_deleted": 3, "voice_clips_deleted": 0}
    assert log[2][1]["orphan_files_deleted"] == 1 and log[2][1]["sessions"] == 1


def test_cleanup_waits_for_work_in_progress_and_reports_unknown_as_unknown(client):
    s = start_session(client, question_id="tech_idempotent_retries")
    answer_text(client, s["turns"][0]["id"])  # queued for judging, not drained
    r = client.post("/api/v1/data/cleanup")
    assert r.status_code == 409 and r.json()["code"] == "busy" and r.json()["retryable"] is True
    drain(client)

    def broken(**_):
        raise RuntimeError("the SDK could not list sessions")

    client.app.state.context.sdk_list_sessions = broken
    r = client.post("/api/v1/data/cleanup")
    assert r.status_code == 200 and r.json() == {
        "orphan_files_deleted": 0,
        "sdk_transcripts_deleted": None,
        "voice_clips_deleted": 0,
    }
    # A delete still succeeds when the transcripts cannot be reached.
    assert client.delete(f"/api/v1/sessions/{s['id']}?confirm=true").status_code == 200


def test_usage_is_summed_by_day_and_role_and_unknown_cost_is_not_zero(client, factory):
    s = start_session(client, question_id="tech_idempotent_retries")
    answer_text(client, s["turns"][0]["id"])
    drain(client)
    empty = client.get("/api/v1/usage").json()
    # Mock calls reached no model: they are counted apart and add nothing to the estimate.
    assert empty["total"] == {
        "calls": 0,
        "sample_calls": 3,
        "calls_without_cost": 0,
        "reported_usd_estimate": None,
        "counted_usd_estimate": 0.0,
    }
    assert empty["gateway_mode"] == "mock" and (
        empty["session_cap_usd_estimate"],
        empty["day_cap_usd_estimate"],
    ) == (2.0, 10.0)
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    with factory() as db, db.begin():
        db.add(
            UsageEvent(role="domain_judge", model="m1", reported_cost=0.031, reserved_cost=0.4, timestamp=now)
        )
        db.add(
            UsageEvent(role="domain_judge", model="m1", reported_cost=0.029, reserved_cost=0.4, timestamp=now)
        )
        db.add(UsageEvent(role="coach", model=None, reported_cost=None, reserved_cost=0.4, timestamp=now))
        db.add(
            UsageEvent(
                role="coach",
                model="m1",
                reported_cost=0.5,
                reserved_cost=0.4,
                timestamp=now - timedelta(days=3),
            )
        )
        db.add(
            UsageEvent(
                role="coach",
                model="m1",
                reported_cost=9.0,
                reserved_cost=0.4,
                timestamp=now - timedelta(days=45),
            )
        )
    u = client.get("/api/v1/usage").json()
    assert u["days"] == 30 and u["to_date"] == now.date().isoformat()
    assert u["total"]["calls"] == 4 and u["total"]["calls_without_cost"] == 1
    assert u["total"]["reported_usd_estimate"] == pytest.approx(0.56)
    assert u["total"]["counted_usd_estimate"] == pytest.approx(0.96)  # the unknown call counts as its reserve
    today, earlier = u["by_day"]
    assert today["date"] == now.date().isoformat() and today["calls"] == 3 and today["sample_calls"] == 3
    assert earlier["calls"] == 1 and earlier["reported_usd_estimate"] == pytest.approx(0.5)
    roles = {r["role"]: r for r in u["by_role"]}
    assert roles["domain_judge"]["reported_usd_estimate"] == pytest.approx(0.06)
    assert roles["coach"]["calls"] == 2 and roles["coach"]["calls_without_cost"] == 1
    assert (
        roles["articulation_judge"]["calls"] == 0
        and roles["articulation_judge"]["reported_usd_estimate"] is None
    )
    week = client.get("/api/v1/usage?days=2").json()
    assert week["total"]["calls"] == 3 and len(week["by_day"]) == 1
    assert client.get("/api/v1/usage?days=0").status_code == 422
    assert client.get("/api/v1/usage?days=4000").status_code == 422


def test_the_backup_and_restore_commands_work_from_the_terminal(settings, tmp_path, factory):
    env = {**os.environ, "ARTICULAITE_DATA_DIR": str(settings.data_dir)}
    made = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "backup.py")],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Backup written to" in made.stdout and "recordings not included" in made.stdout
    folder = next((settings.data_dir / "backups").iterdir())
    target = tmp_path / "cli-restore"
    cmd = [sys.executable, str(ROOT / "scripts" / "restore.py"), "--from", str(folder), "--to", str(target)]
    done = subprocess.run(cmd, env=env, capture_output=True, text=True, check=True)
    assert f"Restored into {target}" in done.stdout and "make start" in done.stdout
    assert (target / "articulaite.sqlite3").exists()
    again = subprocess.run(cmd, env=env, capture_output=True, text=True)
    assert again.returncode == 1 and "Not restored" in again.stdout and "already has files" in again.stdout
