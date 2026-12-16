"""Scoring history, disputes and the activity log (milestone 3)."""

from __future__ import annotations

import json

import pytest
from conftest import drain
from sqlalchemy import select
from tests_support import answer_text, scored, start_session

from app.agents import prompts
from app.agents.gateway import AgentOutcome, AgentResult
from app.db.models import AuditEvent, EvaluationRun, Report, ScoreDispute
from app.settings import AgentRole

REASON = "I named the unique constraint and the same transaction in my last sentence."


def judged(client, **session):
    s = start_session(client, question_id="tech_idempotent_retries", **session)
    a = answer_text(client, s["turns"][0]["id"])
    drain(client)
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "EVALUATED"
    return s, a


def dispute(client, a, **over):
    body = {"run_id": a["evaluation"]["run_id"], "criterion_id": "correctness", "reason": REASON}
    body.update(over)
    return client.post(f"/api/v1/attempts/{a['id']}/disputes", json=body)


def calls(gateway, role):
    return [c for c in gateway.calls if c.role is role]


def test_a_disputed_score_is_scored_again_and_the_original_is_kept(client, gateway, factory):
    _, a = judged(client)
    first = a["evaluation"]
    stored = client.get(f"/api/v1/evaluations/{first['run_id']}").json()
    history = client.get(f"/api/v1/attempts/{a['id']}/runs").json()
    assert history["disputes"] == [] and history["disputes_left"] == 3 and history["gateway_mode"] == "mock"

    # The second look finds more in the same answer.
    gateway._fixtures[AgentRole.DOMAIN_JUDGE] = scored({"correctness": 8})
    before_calls = len(gateway.calls)
    r = dispute(client, a)
    assert r.status_code == 202, r.text
    pending = r.json()
    assert [(d["status"], d["criterion_id"], d["reason"], d["outcome"]) for d in pending["disputes"]] == [
        ("open", "correctness", REASON, None)
    ]
    assert pending["disputes_left"] == 2
    assert client.get(f"/api/v1/attempts/{a['id']}").json()["status"] == "EVALUATING"
    assert dispute(client, a).json()["code"] == "attempt_busy"  # one at a time
    drain(client)

    history = client.get(f"/api/v1/attempts/{a['id']}/runs").json()
    d = history["disputes"][0]
    new, old = history["runs"]
    assert (new["trigger"], new["current"], new["dispute_id"]) == ("dispute", True, d["id"])
    assert (old["run_id"], old["trigger"], old["current"]) == (first["run_id"], "first", False)
    assert new["rubric_version"] == old["rubric_version"] == "0.1.0"  # same rubric version, by design
    assert (
        d["status"] == "rescored" and d["resolution_run_id"] == new["run_id"] and d["run_id"] == old["run_id"]
    )
    assert d["outcome"]["changed"] is True
    assert d["outcome"]["before"] == {
        "run_id": old["run_id"],
        "final": pytest.approx(60.0),
        "coverage": pytest.approx(1.0),
        "criterion_score": 6,
    }
    assert d["outcome"]["after"]["criterion_score"] == 8
    assert d["outcome"]["after"]["final"] == pytest.approx((20 * 8 + 70 * 6) / 90 * 10)
    # The result that was questioned is exactly what it was.
    kept = client.get(f"/api/v1/evaluations/{first['run_id']}").json()
    assert kept["report"] == stored["report"] and kept["final"] == stored["final"]
    assert client.get(f"/api/v1/attempts/{a['id']}").json()["evaluation"]["run_id"] == new["run_id"]

    # Only the judge that owns the criterion was told about the dispute, as data.
    domain = calls(gateway, AgentRole.DOMAIN_JUDGE)[-1]
    payload = json.loads(domain.user_payload)
    assert payload["dispute"] == {"criterion_id": "correctness", "note": REASON}
    assert domain.prompt_version == f"{prompts.DOMAIN_JUDGE_VERSION}+{prompts.DISPUTE_VERSION}"
    assert domain.system_prompt.endswith(prompts.DISPUTE_ADDENDUM) and REASON not in domain.system_prompt
    assert domain.system_prompt.startswith(prompts.DOMAIN_JUDGE_PROMPT)
    later = gateway.calls[before_calls:]
    articulation = next(c for c in later if c.role is AgentRole.ARTICULATION_JUDGE)
    assert "dispute" not in json.loads(articulation.user_payload)
    assert articulation.prompt_version == prompts.ARTICULATION_JUDGE_VERSION
    assert articulation.system_prompt == prompts.ARTICULATION_JUDGE_PROMPT
    assert all(REASON not in c.user_payload for c in later if c.role is not AgentRole.DOMAIN_JUDGE)
    assert (
        new["judge"] != old["judge"] and "+dispute-1" in new["judge"]
    )  # a different judge is named, not hidden
    # The activity log says what happened without the words that were typed or any score.
    with factory() as db:
        events = list(db.scalars(select(AuditEvent).order_by(AuditEvent.at)))
        assert [e.action for e in events] == ["dispute.opened", "dispute.rescored"]
        assert events[1].details_json == {
            "dispute_id": d["id"],
            "run_id": new["run_id"],
            "criterion": "correctness",
            "changed": True,
        }
        assert REASON not in json.dumps([e.details_json for e in events])
        assert len(db.scalars(select(Report)).all()) == 2


def test_a_dispute_about_the_whole_result_reaches_every_judge(client, gateway):
    _, a = judged(client)
    n = len(gateway.calls)
    assert dispute(client, a, criterion_id=None).status_code == 202
    drain(client)
    judges = [c for c in gateway.calls[n:] if c.role is not AgentRole.COACH]
    assert len(judges) == 2
    assert all(
        json.loads(c.user_payload)["dispute"] == {"criterion_id": None, "note": REASON} for c in judges
    )
    coach = next(c for c in gateway.calls[n:] if c.role is AgentRole.COACH)
    assert "dispute" not in json.loads(coach.user_payload) and coach.system_prompt == prompts.COACH_PROMPT
    d = client.get(f"/api/v1/attempts/{a['id']}/runs").json()["disputes"][0]
    assert d["status"] == "rescored" and d["outcome"]["changed"] is False
    assert d["outcome"]["before"]["criterion_score"] is None  # no single criterion was named


def test_disputes_are_bounded_and_only_about_the_current_result(client):
    _, a = judged(client)
    assert dispute(client, a, reason="too short").status_code == 422
    assert dispute(client, a, reason="x" * 2001).status_code == 422
    spaced = dispute(client, a, reason="a  b " + " " * 30)
    assert spaced.status_code == 422 and spaced.json()["code"] == "invalid_reason"
    assert dispute(client, a, criterion_id="no_such_thing").json()["code"] == "unknown_criterion"
    assert dispute(client, a, run_id="not-a-run").json()["code"] == "not_current"
    first_run = a["evaluation"]["run_id"]
    for i in range(3):
        current = client.get(f"/api/v1/attempts/{a['id']}").json()["evaluation"]["run_id"]
        if i == 1:
            # A result that has since been replaced can no longer be questioned.
            assert dispute(client, a, run_id=first_run).json()["code"] == "not_current"
        assert dispute(client, a, run_id=current).status_code == 202
        drain(client)
    history = client.get(f"/api/v1/attempts/{a['id']}/runs").json()
    assert history["disputes_left"] == 0 and len(history["runs"]) == 4
    current = history["runs"][0]["run_id"]
    limit = dispute(client, a, run_id=current)
    assert limit.status_code == 409 and limit.json()["code"] == "dispute_limit"
    assert client.get("/api/v1/evaluations/nope").status_code == 404
    assert client.get("/api/v1/attempts/nope/runs").status_code == 404


def test_a_failed_rescoring_leaves_the_dispute_open_to_another_try(client, gateway, factory):
    _, a = judged(client)
    original = gateway.run

    async def down(call):
        return AgentResult(AgentOutcome.ERROR, call.role, call.prompt_version, None)

    gateway.run = down
    assert dispute(client, a).status_code == 202
    drain(client)
    history = client.get(f"/api/v1/attempts/{a['id']}/runs").json()
    d = history["disputes"][0]
    assert d["status"] == "failed" and d["error_code"] == "judges_unavailable"
    assert d["error_message"] == "The judges did not return a usable result."
    failed, kept = history["runs"]
    assert (failed["status"], failed["current"], failed["final"]) == ("failed", False, None)
    assert kept["current"] is True  # the earlier result still stands
    view = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert view["status"] == "TRANSCRIBED" and view["evaluation"]["run_id"] == a["evaluation"]["run_id"]

    gateway.run = original
    r = client.post(f"/api/v1/disputes/{d['id']}/retry")
    assert r.status_code == 202, r.text
    drain(client)
    history = client.get(f"/api/v1/attempts/{a['id']}/runs").json()
    assert history["disputes"][0]["status"] == "rescored" and history["disputes_left"] == 2
    assert [x["status"] for x in history["runs"]] == ["completed", "failed", "completed"]
    assert client.post(f"/api/v1/disputes/{d['id']}/retry").json()["code"] == "not_failed"
    assert client.post("/api/v1/disputes/nope/retry").status_code == 404
    with factory() as db:
        actions = [e.action for e in db.scalars(select(AuditEvent).order_by(AuditEvent.at))]
        assert actions == ["dispute.opened", "dispute.failed", "dispute.rescored"]


def test_nothing_about_scores_is_available_while_a_session_holds_its_feedback(client, factory):
    s = start_session(client, mode="mock_interview")
    assert s["feedback_deferred"] is True
    a = answer_text(client, s["turns"][0]["id"])
    assert drain(client) == 0 and a["status"] == "TRANSCRIBED"
    for method, path, body in (
        ("get", f"/api/v1/attempts/{a['id']}/runs", None),
        ("post", f"/api/v1/attempts/{a['id']}/rescore", {}),
        ("post", f"/api/v1/attempts/{a['id']}/disputes", {"run_id": "x", "reason": REASON}),
    ):
        r = getattr(client, method)(path, json=body) if body is not None else getattr(client, method)(path)
        assert r.status_code == 409 and r.json()["code"] == "feedback_deferred", path
    with factory() as db:
        assert db.scalars(select(EvaluationRun)).all() == [] and db.scalars(select(ScoreDispute)).all() == []


def test_deleting_an_answers_session_deletes_its_disputes_but_not_the_activity_log(client, factory):
    s, a = judged(client)
    assert dispute(client, a).status_code == 202
    drain(client)
    assert client.delete(f"/api/v1/sessions/{s['id']}?confirm=true").status_code == 200
    with factory() as db:
        assert db.scalars(select(ScoreDispute)).all() == []
        assert db.scalars(select(EvaluationRun)).all() == []
        assert len(db.scalars(select(AuditEvent)).all()) >= 2  # ids and statuses only; kept


def test_the_activity_log_pages_and_filters(client):
    _, a = judged(client)
    client.post(f"/api/v1/attempts/{a['id']}/rescore", json={})
    drain(client)
    dispute(client, client.get(f"/api/v1/attempts/{a['id']}").json())
    drain(client)
    page = client.get("/api/v1/audit").json()
    assert page["total"] == 3
    assert [e["action"] for e in page["items"]] == ["dispute.rescored", "dispute.opened", "answer.rescored"]
    rescored = page["items"][2]
    assert rescored["subject_type"] == "attempt" and rescored["subject_id"] == a["id"]
    assert rescored["details"]["reason"] == "again" and rescored["details"]["rubric_version"] == "0.1.0"
    assert rescored["details"]["sample"] is True
    assert client.get("/api/v1/audit?prefix=dispute.").json()["total"] == 2
    assert [e["action"] for e in client.get("/api/v1/audit?limit=1&offset=1").json()["items"]] == [
        "dispute.opened"
    ]
    assert client.get("/api/v1/audit?prefix=DROP%20TABLE").status_code == 422
    assert client.get("/api/v1/audit?limit=500").status_code == 422
