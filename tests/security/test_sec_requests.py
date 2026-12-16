"""Security regression suite, part 2: requests (spec 13, 16).

Threats covered here: another page in the browser sending requests (CSRF, a wrong Host
or Origin), malformed, hostile and duplicate ids, requests that are sent twice or that
act on something that has changed since, and oversized input.
"""

from __future__ import annotations

import json
import re
from urllib.parse import quote

import pytest
from conftest import drain
from sqlalchemy import func, select
from tests_support import answer_text, clone, publish, save, silent_wav, start_session

from app.audio.media import MAX_UPLOAD_BYTES as MAX_RECORDING_BYTES
from app.db.models import Attempt, EvaluationRun, Source
from app.domain.calibration import Dataset
from app.knowledge.extract import MAX_UPLOAD_BYTES as MAX_DOCUMENT_BYTES
from app.questions import load_questions, question_bank
from app.services import calibration, practice
from app.services.calibration import CASES_PATH

pytestmark = pytest.mark.security

CHANGING = {"POST", "PUT", "DELETE", "PATCH"}
REFUSALS = {400, 404, 405, 409, 413, 415, 422}
HOSTILE_IDS = (
    "../../../../etc/passwd",
    "..%2f..%2f..%2fetc%2fpasswd",
    "/etc/passwd",
    "local-token",
    "articulaite.sqlite3",
    "' OR '1'='1' --",
    '"; DROP TABLE session; --',
    "<script>alert(1)</script>",
    "%00",
    "‮\u0000",
    "0",
    "-1",
    "8f4b6c0e-0000-4000-8000-000000000000",
    "a" * 3000,
)


def api_routes(client):
    """Every operation the API offers, from its own description."""
    paths = client.get("/api/openapi.json").json()["paths"]
    return [(method.upper(), path) for path, item in sorted(paths.items()) for method in sorted(item)]


def fill(path: str, value: str = "x") -> str:
    return re.sub(r"\{[^}]+\}", quote(value, safe=""), path)


def test_every_route_that_changes_something_needs_the_local_token_and_an_allowed_origin(client):
    routes = api_routes(client)
    changing = [(m, p) for m, p in routes if m in CHANGING]
    assert len(changing) >= 50 and len(routes) >= 85, (len(changing), len(routes))
    token = client.headers.pop("x-articulaite-token")
    for method, path in changing:
        url = fill(path)
        no_token = client.request(method, url, json={})
        assert no_token.status_code == 403 and no_token.json()["code"] == "bad_token", (method, path)
        guessed = client.request(method, url, json={}, headers={"x-articulaite-token": "0" * len(token)})
        assert guessed.status_code == 403 and guessed.json()["code"] == "bad_token", (method, path)
        elsewhere = client.request(
            method, url, json={}, headers={"x-articulaite-token": token, "origin": "https://evil.example"}
        )
        assert elsewhere.status_code == 403 and elsewhere.json()["code"] == "bad_origin", (method, path)
    # A page on another site reaching this computer through its own host name is refused for
    # every route, reading included (DNS rebinding).
    for method, path in routes:
        r = client.request(
            method, fill(path), json={}, headers={"host": "evil.example", "x-articulaite-token": token}
        )
        assert r.status_code == 421 and r.json()["code"] == "bad_host", (method, path)
    for host in (
        "127.0.0.1.evil.example",
        "localhost.evil.example:8765",
        "evil.example:8765",
        "testserver",
        "",
    ):
        assert client.get("/api/v1/local-token", headers={"host": host}).status_code == 421, host


def test_no_response_lets_another_site_read_it_and_a_plain_form_post_changes_nothing(client, factory):
    cross = {"origin": "https://evil.example", "access-control-request-method": "POST"}
    preflight = client.options("/api/v1/sessions", headers=cross)
    assert preflight.status_code in (400, 405)
    for r in (
        preflight,
        client.options("/api/v1/local-token", headers=cross),
        client.get("/api/v1/local-token", headers={"origin": "https://evil.example"}),
        client.get("/api/v1/history", headers={"origin": "https://evil.example"}),
    ):
        assert not [h for h in r.headers if h.lower().startswith("access-control-")], r.url
    # What a hidden form on another site can send: no custom header, a form content type.
    token = client.headers.pop("x-articulaite-token")
    for content_type in (
        "text/plain",
        "application/x-www-form-urlencoded",
        "multipart/form-data; boundary=x",
    ):
        r = client.post(
            "/api/v1/data/purge",
            content='{"confirm": "DELETE ALL"}',
            headers={"content-type": content_type, "origin": "https://evil.example"},
        )
        assert r.status_code == 403, content_type
        same_site_no_token = client.post(
            "/api/v1/data/purge", content='{"confirm": "DELETE ALL"}', headers={"content-type": content_type}
        )
        assert same_site_no_token.status_code == 403, content_type
    # The token in a query string or a cookie is not accepted: only the header a page must set itself.
    r = client.post(f"/api/v1/data/purge?x-articulaite-token={token}", json={"confirm": "DELETE ALL"})
    assert r.status_code == 403
    client.cookies.set("x-articulaite-token", token)
    assert client.post("/api/v1/data/purge", json={"confirm": "DELETE ALL"}).status_code == 403


def test_unknown_malformed_and_hostile_ids_are_refused_and_never_become_a_path(client, settings):
    s = start_session(client)
    answer_text(client, s["turns"][0]["id"])
    drain(client)
    token = (settings.data_dir / "local-token").read_text()
    with_ids = [(m, p) for m, p in api_routes(client) if "{" in p]
    assert len(with_ids) >= 45, len(with_ids)
    checked = 0
    for method, path in with_ids:
        for bad in HOSTILE_IDS:
            # A server error would be raised here by the test client; every answer is a refusal.
            r = client.request(method, fill(path, bad), json={}, params={"confirm": "true"})
            assert r.status_code in REFUSALS, (method, path, bad, r.status_code)
            assert "root:" not in r.text and "SQLite format" not in r.text and token not in r.text
            if r.headers.get("content-type", "").startswith("application/json"):
                assert bad not in r.text or len(bad) < 3, (method, path, bad)  # ids are not echoed back
            checked += 1
    assert checked == len(with_ids) * len(HOSTILE_IDS)
    # Nothing was deleted or damaged by any of it.
    assert (
        client.get(f"/api/v1/sessions/{s['id']}").json()["turns"][0]["attempts"][0]["status"] == "EVALUATED"
    )
    assert settings.db_path.is_file() and (settings.data_dir / "local-token").is_file()


def test_duplicates_are_refused_or_recognised_never_silently_merged(client, factory, tmp_path):
    text = "Queues with redelivery give at-least-once delivery, so a consumer must be idempotent. " * 2
    first = client.post("/api/v1/sources/text", json={"title": "Queues", "text": text})
    assert first.status_code == 201
    again = client.post("/api/v1/sources/text", json={"title": "Another name", "text": text})
    assert again.status_code == 409 and again.json()["code"] == "already_imported"
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Source)) == 1

    draft = clone(client)
    second = client.post("/api/v1/rubrics/technical/drafts", json={"from_version": "0.1.0"})
    assert second.status_code == 409 and second.json()["code"] == "draft_exists"
    criteria = draft["definition"]["criteria"]
    twice = save(client, draft, criteria=[*criteria, criteria[0]])
    if twice.status_code == 200:  # saved as a draft with the problem listed; it cannot be published
        assert any("unique" in p for p in twice.json()["problems"])
        refused = publish(client, twice.json())
        assert refused.status_code == 422 and refused.json()["code"] == "rubric_invalid"
    else:
        assert twice.status_code == 422

    # The files the app loads at startup are checked the same way.
    q = question_bank()[0].model_dump(mode="json")
    path = tmp_path / "questions.json"
    path.write_text(json.dumps({"questions": [q, q]}))
    with pytest.raises(ValueError, match="duplicate question"):
        load_questions(path)
    cases = json.loads(CASES_PATH.read_text())
    cases["cases"].append(cases["cases"][0])
    with pytest.raises(ValueError):
        Dataset.model_validate(cases)
    assert calibration.dataset().cases  # the committed file is sound


def test_a_request_sent_twice_does_its_work_once(client, gateway, factory, settings):
    s = start_session(client)
    turn = s["turns"][0]["id"]
    key = {"Idempotency-Key": "retry-1"}
    body = {"text": "We generate an idempotency key before the first attempt. " * 2}
    first = client.post(f"/api/v1/turns/{turn}/attempts/text", json=body, headers=key)
    replay = client.post(f"/api/v1/turns/{turn}/attempts/text", json=body, headers=key)
    assert first.status_code == replay.status_code == 202 and first.json()["id"] == replay.json()["id"]
    drain(client)
    calls = len(gateway.calls)
    late = client.post(f"/api/v1/turns/{turn}/attempts/text", json=body, headers=key)
    assert late.json()["id"] == first.json()["id"] and late.json()["status"] == "EVALUATED"
    assert drain(client) == 0 and len(gateway.calls) == calls  # nothing was judged a second time
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == 1
        assert db.scalar(select(func.count()).select_from(EvaluationRun)) == 1

    # The same key on another question is another request.
    other = start_session(client, question_id="tech_cache_stampede")
    elsewhere = client.post(f"/api/v1/turns/{other['turns'][0]['id']}/attempts/text", json=body, headers=key)
    assert elsewhere.status_code == 202 and elsewhere.json()["id"] != first.json()["id"]
    drain(client)

    # A recording uploaded twice is stored once.
    spoken = start_session(client, question_id="tech_latency_regression")
    url = f"/api/v1/turns/{spoken['turns'][0]['id']}/attempts/audio"
    up1 = client.post(url, content=silent_wav(), headers={"Idempotency-Key": "upload-1"})
    files = sorted(p.name for p in settings.media_dir.iterdir())
    up2 = client.post(url, content=silent_wav(), headers={"Idempotency-Key": "upload-1"})
    assert up1.status_code == up2.status_code == 202 and up1.json()["id"] == up2.json()["id"]
    assert sorted(p.name for p in settings.media_dir.iterdir()) == files and len(files) == 1
    drain(client)

    # Deleting twice: the second request finds nothing, and deletes nothing else.
    gone = client.delete(f"/api/v1/sessions/{other['id']}", params={"confirm": "true"})
    assert gone.status_code == 200 and gone.json()["deleted_sessions"] == 1
    assert client.delete(f"/api/v1/sessions/{other['id']}", params={"confirm": "true"}).status_code == 404
    assert client.get(f"/api/v1/sessions/{s['id']}").status_code == 200
    # A destructive request is never accepted on the strength of an earlier confirmation.
    assert client.post("/api/v1/data/purge", json={}).status_code in (400, 422)
    assert client.delete(f"/api/v1/sessions/{s['id']}").status_code == 400
    assert client.get(f"/api/v1/sessions/{s['id']}").status_code == 200


def test_a_request_about_something_that_has_since_changed_is_refused(client, gateway):
    s = start_session(client)
    a = answer_text(client, s["turns"][0]["id"])
    drain(client)
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    old_run = a["evaluation"]["run_id"]
    reason = "I named the unique constraint in my last sentence."
    opened = client.post(
        f"/api/v1/attempts/{a['id']}/disputes",
        json={"run_id": old_run, "criterion_id": None, "reason": reason},
    )
    assert opened.status_code == 202
    busy = client.post(
        f"/api/v1/attempts/{a['id']}/disputes",
        json={"run_id": old_run, "criterion_id": None, "reason": reason},
    )
    assert busy.status_code == 409 and busy.json()["code"] == "attempt_busy"
    drain(client)
    stale = client.post(
        f"/api/v1/attempts/{a['id']}/disputes",
        json={"run_id": old_run, "criterion_id": None, "reason": reason},
    )
    assert stale.status_code == 409 and stale.json()["code"] == "not_current"  # that result was replaced
    history = client.get(f"/api/v1/attempts/{a['id']}/runs").json()
    assert len(history["runs"]) == 2 and len(history["disputes"]) == 1

    # A rubric draft saved or published from an old copy of the page.
    draft = clone(client)
    newer = save(client, draft, notes="first edit")
    assert newer.status_code == 200
    from_old_page = save(client, draft, notes="edit made from the page before the first edit")
    assert from_old_page.status_code == 409 and from_old_page.json()["code"] == "draft_changed"
    old_publish = publish(client, draft)
    assert old_publish.status_code == 409 and old_publish.json()["code"] == "draft_changed"
    assert publish(client, newer.json()).status_code == 200
    replayed = publish(client, newer.json())
    assert replayed.status_code == 409  # already published: it is frozen
    frozen = save(client, newer.json(), notes="after publishing")
    assert frozen.status_code == 409 and frozen.json()["code"] == "not_editable"
    versions = {v["version"]: v["status"] for v in client.get("/api/v1/rubrics").json()[0]["versions"]}
    assert versions == {"0.1.0": "draft", "0.1.1": "published"}

    # An answer in a finished, deleted or busy state cannot be acted on as if it were current.
    client.post(f"/api/v1/sessions/{s['id']}/finish")
    assert client.post(f"/api/v1/sessions/{s['id']}/pause").status_code == 409
    assert client.post(f"/api/v1/turns/{s['turns'][0]['id']}/skip").status_code == 409
    assert (
        client.post(f"/api/v1/attempts/{a['id']}/rescore", json={"rubric_version": "9.9.9"}).status_code
        == 404
    )


def test_oversized_input_is_refused_before_it_is_stored_or_sent(client, settings, gateway, factory):
    s = start_session(client)
    turn = s["turns"][0]["id"]
    audio_url = f"/api/v1/turns/{turn}/attempts/audio"

    # A recording over the limit: refused on its declared size, and again while it streams in.
    declared = client.post(audio_url, content=b"x", headers={"content-length": str(MAX_RECORDING_BYTES + 1)})
    assert declared.status_code == 413 and declared.json()["code"] == "too_large"
    client.app.state.context.store.max_bytes = 4096
    streamed = client.post(audio_url, content=b"\x00" * 20_000)
    assert streamed.status_code == 413 and streamed.json()["code"] == "too_large"
    assert list(settings.media_dir.iterdir()) == []  # the partial file is gone
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0

    # A document over 10 MB.
    big = b"a" * (MAX_DOCUMENT_BYTES + 1)
    r = client.post("/api/v1/sources/upload", params={"filename": "big.txt"}, content=big)
    assert r.status_code == 413 and r.json()["code"] == "too_large"
    lied = client.post(
        "/api/v1/sources/upload",
        params={"filename": "big.txt"},
        content=b"small",
        headers={"content-length": str(MAX_DOCUMENT_BYTES + 1)},
    )
    assert lied.status_code == 413
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Source)) == 0

    # Text fields are bounded, and what was sent is not echoed back in the refusal.
    canary = "ZZ-OVERSIZE-CANARY"
    too_long = {
        f"/api/v1/turns/{turn}/attempts/text": {"text": canary + "a" * practice.MAX_TEXT_CHARS},
        "/api/v1/sources/text": {"title": "t", "text": canary + "a" * 400_001},
        "/api/v1/interviews/plans": {"target_role": "x", "job_description": canary + "a" * 60_001},
        "/api/v1/profile/facts": {"statement": canary + "a" * 5_000},
        "/api/v1/sessions": {"mode": "technical_deep_dive", "role_level": canary + "a" * 60},
        "/api/v1/rubrics/technical/drafts": {"from_version": canary + "1" * 5_000},
    }
    for url, body in too_long.items():
        r = client.post(url, json=body)
        assert r.status_code == 422, (url, r.status_code)
        assert canary not in r.text, url
    draft = clone(client)
    criteria = draft["definition"]["criteria"]
    assert save(client, draft, criteria=criteria * 3).status_code == 422  # more than 20 criteria
    assert save(client, draft, notes="n" * 2001).status_code == 422
    a = answer_text(client, turn)
    drain(client)
    run_id = client.get(f"/api/v1/attempts/{a['id']}").json()["evaluation"]["run_id"]
    long_note = client.post(
        f"/api/v1/attempts/{a['id']}/disputes",
        json={"run_id": run_id, "criterion_id": None, "reason": canary + "a" * 1001},
    )
    assert long_note.status_code == 422 and canary not in long_note.text
    assert not any(canary in c.user_payload for c in gateway.calls)
    # Page sizes are bounded too.
    for url in (
        "/api/v1/history?limit=100000",
        "/api/v1/audit?limit=100000",
        "/api/v1/sources/search?q=a&limit=999",
    ):
        assert client.get(url).status_code == 422, url
