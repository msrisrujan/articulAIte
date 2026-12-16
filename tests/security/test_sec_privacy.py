"""Security regression suite, part 4: what is written down and what a page may show (spec 13, 16).

Threats covered here: answers, notes, searches or the local token ending up in a log, a
live event or the activity log, and text that carries markup (HTML, script) being shown or
exported as anything but text.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import pytest
from conftest import drain
from sqlalchemy import select
from tests_support import JD, answer_text, clone, publish, save, start_session

from app import main as app_main
from app.db.models import AuditEvent, IdempotencyRecord, Job, SessionEvent, SettingRow, UsageEvent
from app.security import local_guard
from app.security.headers import CONTENT_SECURITY_POLICY
from app.services import events as session_events
from app.services import pipeline

pytestmark = pytest.mark.security

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "frontend" / "src"
CANARY = "ZQX-CANARY"
MARKUP = (
    '<img src=x onerror=alert(1)><script>alert(document.cookie)</script><a href="javascript:alert(2)">x</a>'
)
ANSWER = (
    f"{CANARY}-ANSWER we generate an idempotency key before the first attempt. {MARKUP} "
    "The provider returns the original result on a repeated charge."
)


def everything_typed(client):
    """One of everything a person can type into the app, each carrying a marker."""
    fact = client.post(
        "/api/v1/profile/facts", json={"statement": f"{CANARY}-FACT I led 12 engineers."}
    ).json()
    client.put(f"/api/v1/profile/facts/{fact['id']}", json={"status": "confirmed"})
    client.put("/api/v1/profile", json={"share_with_coach": True, "display_name": f"{CANARY}-NAME {MARKUP}"})
    source = client.post(
        "/api/v1/sources/text",
        json={
            "title": f"{CANARY}-TITLE {MARKUP}",
            "text": (
                f"{CANARY}-SOURCE queues give at-least-once delivery, "
                f"so consumers must be idempotent {MARKUP}"
            ),
            "author": f"{CANARY}-AUTHOR",
        },
    ).json()
    client.post(f"/api/v1/sources/{source['id']}/approve")
    plan = client.post(
        "/api/v1/interviews/plans",
        json={
            "target_role": f"{CANARY}-ROLE {MARKUP}"[:200],
            "job_description": f"{JD}\n- {CANARY}-JD {MARKUP}\n",
            "use_model": True,
        },
    ).json()
    draft = clone(client)
    saved = save(client, draft, name=f"Technical {CANARY}-RUBRIC {MARKUP}", notes=f"{CANARY}-NOTES")
    assert saved.status_code == 200, saved.text
    assert publish(client, saved.json()).status_code == 200
    s = start_session(client)
    a = answer_text(client, s["turns"][0]["id"], ANSWER)
    drain(client)
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    client.post(
        f"/api/v1/attempts/{a['id']}/disputes",
        json={
            "run_id": a["evaluation"]["run_id"],
            "criterion_id": None,
            "reason": f"{CANARY}-DISPUTE {MARKUP}",
        },
    )
    drain(client)
    client.get("/api/v1/history", params={"q": f"{CANARY}-SEARCH"})
    client.get("/api/v1/sources/search", params={"q": f"{CANARY}-SEARCH idempotent"})
    client.post(f"/api/v1/sessions/{s['id']}/finish")
    client.post("/api/v1/backups", json={})
    return {"session": s, "attempt": a, "source": source, "plan": plan, "fact": fact}


def test_nothing_typed_and_no_token_reaches_a_log_a_live_event_or_the_activity_log(
    client, factory, settings, caplog, capfd, monkeypatch
):
    caplog.set_level(logging.DEBUG)
    made = everything_typed(client)

    # A failure deep inside a job: the error text may quote the answer, so only its type is logged.
    async def explode(*args, **kwargs):
        raise RuntimeError(f"could not score: {ANSWER}")

    monkeypatch.setattr(pipeline, "evaluate", explode)
    again = client.post(f"/api/v1/attempts/{made['attempt']['id']}/rescore", json={})
    assert again.status_code == 202, again.text
    drain(client)
    assert "failed: RuntimeError" in caplog.text  # the failure was logged ...

    token = (settings.data_dir / "local-token").read_text()
    out, err = capfd.readouterr()
    # The app's own records; the test's HTTP client logs the addresses it requests, the app does not.
    records = [r for r in caplog.records if not r.name.startswith("httpx")]
    assert {r.name for r in records} >= {"articulaite.worker"}
    logged = out + err + "".join(f"{r.name} {r.getMessage()} {r.args} {r.exc_text}" for r in records)
    assert CANARY not in logged and "onerror" not in logged  # ... without a word anyone typed
    assert token not in logged

    with factory() as db:
        events = list(db.scalars(select(SessionEvent)))
        audit = list(db.scalars(select(AuditEvent)))
        jobs = list(db.scalars(select(Job)))
        usage = list(db.scalars(select(UsageEvent)))
        replays = list(db.scalars(select(IdempotencyRecord)))
        saved_settings = list(db.scalars(select(SettingRow)))
    assert len(events) >= 4 and len(audit) >= 5 and jobs and usage
    for e in events:
        frame = session_events.envelope(e)
        assert set(frame) == {
            "event_id",
            "type",
            "session_id",
            "turn_id",
            "job_id",
            "sequence",
            "timestamp",
            "data",
        }
        assert e.type in session_events.EVENT_TYPES
        for key, value in frame["data"].items():
            # Ids, types and statuses only: short, one word, never prose.
            assert value is None or isinstance(value, int | str), (e.type, key)
            assert not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9_.\-]{0,64}", value), (e.type, key)
    written = json.dumps(
        [e.data_json for e in events]
        + [[a.action, a.subject_type, a.subject_id, a.details_json] for a in audit]
        + [[j.type, j.idempotency_key, j.payload_json, j.error_code] for j in jobs]
        + [[u.role, u.model, u.outcome] for u in usage]
        + [[r.scope, r.key, r.response_json] for r in replays]
        + [[r.key, r.value_json] for r in saved_settings],
        default=str,
    )
    assert CANARY not in written and "onerror" not in written and token not in written
    # The activity log as the API returns it.
    page = client.get("/api/v1/audit", params={"limit": 100}).json()
    assert page["total"] >= 5 and CANARY not in json.dumps(page) and "<" not in json.dumps(page)
    for event in page["items"]:
        for value in event["details"].values():
            assert not isinstance(value, str) or len(value) <= 80, event


def test_the_server_starts_on_this_computer_only_and_keeps_no_request_log(monkeypatch, settings):
    started: dict = {}

    def fake_run(target, **kwargs):
        started.update(kwargs, target=target)

    import uvicorn

    monkeypatch.setattr(uvicorn, "run", fake_run)
    monkeypatch.setattr(app_main, "get_settings", lambda: settings)
    monkeypatch.setattr(app_main, "schema_problem", lambda s: None)
    app_main.run()
    # Request addresses can hold what was typed into a search box.
    assert started["access_log"] is False and started["host"] == "127.0.0.1"
    for host in ("0.0.0.0", "192.168.1.20", "example.com", ""):  # noqa: S104 - asserting it is refused
        started.clear()
        monkeypatch.setattr(
            app_main, "get_settings", lambda host=host: settings.model_copy(update={"host": host})
        )
        with pytest.raises(SystemExit):
            app_main.run()
        assert started == {}
    # The token file is private to this user, and compared in constant time.
    token_file = settings.data_dir / "tok"
    local_guard.load_or_create_token(token_file)
    assert token_file.stat().st_mode & 0o077 == 0 and len(token_file.read_text()) >= 40
    assert "compare_digest" in Path(local_guard.__file__).read_text()
    for folder in (settings.data_dir, settings.media_dir, settings.agent_sandbox_dir):
        assert folder.stat().st_mode & 0o077 == 0, folder


def test_markup_in_anything_typed_is_returned_and_exported_as_text_only(client):
    made = everything_typed(client)
    sid, aid = made["session"]["id"], made["attempt"]["id"]
    pages = [
        "/api/v1/history",
        "/api/v1/profile",
        "/api/v1/profile/facts",
        "/api/v1/sources",
        f"/api/v1/sources/{made['source']['id']}",
        "/api/v1/sources/search?q=idempotent",
        "/api/v1/interviews/plans",
        f"/api/v1/interviews/plans/{made['plan']['id']}",
        "/api/v1/rubrics",
        "/api/v1/rubrics/technical/versions/0.1.1",
        f"/api/v1/sessions/{sid}",
        f"/api/v1/sessions/{sid}/report",
        f"/api/v1/attempts/{aid}",
        f"/api/v1/attempts/{aid}/runs",
        "/api/v1/progress?sample=true",
        "/api/v1/audit",
        "/api/v1/backups",
        "/api/v1/usage",
    ]
    carried = 0
    for url in pages:
        r = client.get(url)
        assert r.status_code == 200, url
        # Data, never a page: a browser shown this address will not run anything in it.
        assert r.headers["content-type"] == "application/json", url
        assert r.headers["x-content-type-options"] == "nosniff", url
        assert r.headers["cache-control"] == "no-store", url
        carried += "onerror" in r.text
    assert carried >= 8  # the markup is stored and returned exactly as typed, as JSON strings

    md = client.get(f"/api/v1/sessions/{sid}/export?format=md")
    assert md.headers["content-type"].startswith("text/markdown")
    assert md.headers["content-disposition"].startswith("attachment; filename=")
    assert md.headers["x-content-type-options"] == "nosniff"
    assert re.fullmatch(
        r'attachment; filename="practice-\d{4}-\d{2}-\d{2}-[0-9a-f]{8}\.md"',
        md.headers["content-disposition"],
    )
    assert f"{CANARY}-ANSWER" in md.text and "<" not in md.text  # every "<" is written as "&lt;"
    assert "&lt;script>alert(document.cookie)&lt;/script>" in md.text
    as_json = client.get(f"/api/v1/sessions/{sid}/export?format=json")
    assert as_json.headers["content-type"] == "application/json"
    assert as_json.headers["content-disposition"].endswith('.json"')

    # A link is only ever a web link; a script address is refused at the door.
    for bad in (
        "javascript:alert(1)",
        " javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "data:text/html;base64,PHNjcmlwdD4=",
    ):
        r = client.put(f"/api/v1/sources/{made['source']['id']}", json={"url": bad})
        assert r.status_code == 422, bad
    quoted = client.put(
        f"/api/v1/sources/{made['source']['id']}", json={"url": 'https://x.example/"><script>1</script>'}
    )
    assert quoted.status_code == 422
    # The page rules forbid inline script even if markup did reach a page.
    assert "script-src 'self'" in CONTENT_SECURITY_POLICY and "unsafe" not in CONTENT_SECURITY_POLICY


def test_the_ui_code_never_turns_text_into_markup_or_loads_anything_from_elsewhere():
    banned = (
        "dangerouslySetInnerHTML",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function(",
        "srcDoc",
        "sessionStorage",
        "indexedDB",
        "document.cookie",
    )
    files = [p for p in UI.rglob("*.ts*") if ".test." not in p.name and p.name != "generated.ts"]
    assert len(files) >= 30
    for path in files:
        text = path.read_text()
        for word in banned:
            assert word not in text, (path.relative_to(UI).as_posix(), word)
        # The browser's own storage holds one thing: the light or dark theme choice.
        if "localStorage" in text:
            assert path.relative_to(UI).as_posix() == "app/theme.ts"
            assert re.findall(r"localStorage\.\w+\(([^,)]+)", text) == ["KEY", "KEY"]
        # Every address the UI itself requests is on this app (the API or a recorded blob).
        for url in re.findall(r"""["'`](https?://[^"'`\s]+)""", text):
            assert (
                url.startswith(("http://www.w3.org/", "https://"))
                and "fetch(" not in text.split(url)[0][-80:]
            ), url
        for call in re.findall(r"""(?:fetch|EventSource)\(\s*([`"'][^`"']*)""", text):
            assert call[1:].startswith("/api/v1"), (path.name, call)
        # A link that opens elsewhere never hands the app's page to the other site.
        for tag in re.findall(r"<a\b[^>]*target=\"_blank\"[^>]*>", text):
            assert "noopener" in tag and "noreferrer" in tag, tag
        for href in re.findall(r"href=\{([^}]+)\}", text):
            assert href.startswith("`/api/v1/") or href == "safeUrl", (path.name, href)
    source_page = (UI / "features" / "knowledge" / "SourcePage.tsx").read_text()
    assert re.search(r"safeUrl = source\.url && /\^https\?:\\/\\//\.test\(source\.url\)", source_page)
    index = (ROOT / "frontend" / "index.html").read_text()
    assert "http" not in index.replace('lang="en"', "")  # no font, script or style from another site
    assert not re.search(r"<script(?![^>]*\bsrc=)", index)  # and no inline script for the page rules to block
