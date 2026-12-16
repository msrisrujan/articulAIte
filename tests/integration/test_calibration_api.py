"""Calibration runs: repeatability, discrepancy, and the guards around real judges."""

from __future__ import annotations

import asyncio
import json

import pytest
from conftest import FakeStt
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests_support import scored

from app.agents.fixtures import judge_fixture
from app.db.models import AuditEvent, CalibrationRun, EvaluationRun, Report, UsageEvent
from app.main import create_app
from app.services import calibration
from app.settings import AgentRole, GatewayMode

API = "/api/v1/calibration"


def run(client, **body):
    r = client.post(f"{API}/runs", json=body)
    assert r.status_code == 202, r.text
    asyncio.run(calibration.execute(client.app.state.context, r.json()["id"]))
    return client.get(f"{API}/runs/{r.json()['id']}").json()


def targets(view):
    return {t["id"]: t for t in view["summary"]["targets"]}


def test_the_cases_are_listed_with_what_each_one_tests(client):
    data = client.get(API).json()
    assert data["dataset_version"] == "0.1.0" and len(data["cases"]) == 22 and data["problems"] == []
    assert data["gateway_mode"] == "mock" and data["runs"] == [] and data["running"] is False
    assert (data["default_repeats"], data["max_repeats"]) == (3, 5)
    silence = next(c for c in data["cases"] if c["kind"] == "silence")
    assert silence["input_mode"] == "voice" and silence["expected_review"] == "draft"
    assert "nothing may be scored" in silence["tests"]
    plan = client.post(f"{API}/plan", json={}).json()
    assert plan["model_calls"] == 43 * 3 and len(plan["case_ids"]) == 22 and plan["repeats"] == 3
    assert plan["needs_confirmation"] is False  # mock mode calls no model
    assert plan["rubrics"]["technical"]["version"] == "0.1.0"
    one = client.post(f"{API}/plan", json={"repeats": 1, "rubric_id": "behavioral"}).json()
    assert one["case_ids"] == ["incomplete_star", "fabricated_experience_bait"] and one["model_calls"] == 5
    assert client.post(f"{API}/plan", json={"repeats": 9}).status_code == 422
    assert client.post(f"{API}/plan", json={"case_ids": ["nope"]}).json()["code"] == "case_not_found"
    assert client.post(f"{API}/plan", json={"rubric_version": "0.1.0"}).json()["code"] == "rubric_required"
    missing = client.post(f"{API}/plan", json={"rubric_id": "technical", "rubric_version": "4.0.0"})
    assert missing.status_code == 404 and missing.json()["code"] == "version_not_found"


def test_a_mock_run_is_sample_data_and_writes_no_assessment(client, gateway, factory):
    view = run(client)
    assert (view["status"], view["is_fixture"], view["error_code"]) == ("completed", True, None)
    assert view["cases_done"] == view["cases_planned"] == 22 and view["model_calls"] == 129
    assert len(gateway.calls) == 129
    assert all(len(case["repeats"]) == 3 for case in view["results"])
    t = targets(view)
    assert t["schema_validity"]["value"] == 1.0 and t["evidence_validity"]["value"] == 1.0
    assert t["repeat_median_range"]["value"] == 0.0  # the fixture gives the same score every time
    assert t["median_abs_diff"]["value"] > 0  # and that score is not what the cases expect
    assert t["made_up_figures"]["value"] == 0
    silence = next(c for c in view["results"] if c["case_id"] == "silence")
    assert all(p["published"] is False and p["final"] is None for p in silence["repeats"])
    assert silence["measures"]["false_pass"] is False
    with factory() as db:
        # A calibration pass is never an answer: no runs, no reports, and nothing was reserved.
        assert db.scalars(select(EvaluationRun)).all() == [] and db.scalars(select(Report)).all() == []
        assert all(u.session_id is None and u.reserved_cost == 0 for u in db.scalars(select(UsageEvent)))
        events = [(e.action, e.details_json) for e in db.scalars(select(AuditEvent).order_by(AuditEvent.at))]
        assert events[0][0] == "calibration.started" and events[0][1]["model_calls"] == 129
        assert events[1] == (
            "calibration.finished",
            {"status": "completed", "error": None, "cases_done": 22, "sample": True},
        )
        stored = json.dumps(db.scalars(select(CalibrationRun)).one().results_json)
    # Scores, statuses and counts only: no case text and nothing a judge wrote.
    assert "idempotency" not in stored and "Sample data" not in stored and "rationale" not in stored
    overview = client.get(API).json()
    assert [r["status"] for r in overview["runs"]] == ["completed"] and overview["runs"][0]["results"] == []


def test_results_show_how_far_the_judges_are_from_themselves_and_from_the_expected_scores(client, gateway):
    """Acceptance: calibration results show model repeatability and discrepancy."""
    wobble = iter([9, 7, 8])

    def unsteady(call):
        return scored({"correctness": next(wobble)}, default=8)(call)

    gateway._fixtures[AgentRole.DOMAIN_JUDGE] = unsteady
    view = run(client, case_ids=["short_high_quality"])
    case = view["results"][0]
    assert case["rubric_version"] == "0.1.0" and case["expected_review"] == "draft"
    by_id = {c["id"]: c for c in case["measures"]["criteria"]}
    correctness = by_id["correctness"]
    assert correctness["scores"] == [9, 7, 8] and correctness["range"] == 2 and correctness["median"] == 8
    assert correctness["expected"] == {"min": 8, "max": 10, "status": None}
    assert correctness["abs_diff"] == pytest.approx(1.0) and correctness["in_range"] is True
    assert by_id["depth"]["range"] == 0 and by_id["depth"]["abs_diff"] == pytest.approx(0.5)
    assert by_id["concision"]["scores"] == [6, 6, 6]  # the other judge's fixture is steady
    assert by_id["concision"]["abs_diff"] == pytest.approx(3.0) and by_id["concision"]["in_range"] is False
    s = view["summary"]
    assert s["repeatability"] == {
        "median_range": 0.0,
        "max_range": 2,
        "criteria_compared": 7,
        "critical_error_agreement": 1.0,
    }
    assert s["discrepancy"]["criteria_compared"] == 5 and s["discrepancy"]["max_abs_diff"] == pytest.approx(
        3.0
    )
    assert s["discrepancy"]["within_expected_range"] == pytest.approx(3 / 5)
    assert s["discrepancy"]["critical_error_as_expected"] == 1.0
    assert case["measures"]["final_range"] == pytest.approx(
        case["measures"]["finals"][0] - case["measures"]["finals"][1]
    )
    assert targets(view)["repeat_median_range"]["met"] is True


def test_a_lenient_or_careless_judge_misses_the_targets(client, gateway):
    def lenient(call):
        out = scored({}, default=9)(call)
        # One judgment (trade-offs, not a required criterion) quotes words the answer never had.
        quote = {"kind": "transcript", "segment_id": "seg-0", "quote": "words never spoken here"}
        out["criteria"][3]["evidence"] = [quote]
        return out

    replies = iter(["ok", "broken", "ok"])

    def flaky(call):
        return judge_fixture(call) if next(replies) == "ok" else {"criteria": "not a list"}

    gateway._fixtures[AgentRole.DOMAIN_JUDGE] = lenient
    gateway._fixtures[AgentRole.ARTICULATION_JUDGE] = flaky
    view = run(client, case_ids=["concise_wrong"])
    case = view["results"][0]
    t = targets(view)
    # A wrong answer was given a passing score: the one thing the guard cases exist to catch.
    assert case["must_not_pass"] is True and case["measures"]["false_pass"] is True
    assert (t["false_passes"]["value"], t["false_passes"]["met"]) == (1, False)
    assert t["schema_validity"]["value"] == pytest.approx(5 / 6) and t["schema_validity"]["met"] is False
    # The made-up quote was caught: that score was refused, and the target says so.
    assert t["evidence_validity"]["met"] is False and case["repeats"][0]["scores_refused"] == 1
    assert case["repeats"][0]["criteria"]["tradeoffs"] == {
        "score": None,
        "status": "insufficient_evidence",
        "applicable": True,
    }
    assert case["repeats"][1]["published"] is False  # with one judge unusable, no overall score
    assert case["measures"]["critical_as_expected"] is False  # no error was reported for a false claim
    assert view["summary"]["discrepancy"]["critical_error_as_expected"] == 0.0
    assert t["median_abs_diff"]["met"] is False
    assert view["status"] == "completed"  # a poor result is still a result; nothing is loosened


def test_real_judges_need_a_confirmation_and_stop_at_the_usage_cap(settings, factory, gateway):
    settings.gateway_mode = GatewayMode.SDK  # real mode, with the mock standing in for the model
    app = create_app(settings, gateway, stt=FakeStt(), start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.headers["x-articulaite-token"] = app.state.local_token
        plan = client.post(f"{API}/plan", json={"repeats": 1, "rubric_id": "impromptu"}).json()
        assert plan == {**plan, "model_calls": 1, "needs_confirmation": True, "gateway_mode": "sdk"}
        refused = client.post(f"{API}/runs", json={"repeats": 1, "rubric_id": "impromptu"})
        assert refused.status_code == 400 and refused.json()["code"] == "confirmation_required"
        assert (
            refused.json()["details"] == {"model_calls": 1} and "1 model calls" in refused.json()["message"]
        )
        assert gateway.calls == []
        with factory() as db:
            assert db.scalars(select(CalibrationRun)).all() == []

        settings.daily_usage_cap_usd = 0.01  # less than one judge call reserves
        view = run(client, repeats=2, rubric_id="technical", confirm_real_calls=True)
        assert (view["status"], view["error_code"]) == ("stopped", "usage_cap")
        assert view["cases_done"] == 1 and len(view["results"][0]["repeats"]) == 1
        assert view["results"][0]["repeats"][0]["ok"] is False and gateway.calls == []
        assert view["summary"]["passes_ok"] == 0 and targets(view)["schema_validity"]["value"] == 0.0


def test_one_run_at_a_time_and_a_run_can_be_cancelled_or_recovered(client, settings, gateway, factory):
    first = client.post(f"{API}/runs", json={"repeats": 1})
    assert first.status_code == 202 and first.json()["status"] == "queued"
    assert client.get(API).json()["running"] is True
    second = client.post(f"{API}/runs", json={"repeats": 1})
    assert second.status_code == 409 and second.json()["code"] == "calibration_running"
    stopped = client.post(f"{API}/runs/{first.json()['id']}/cancel").json()
    assert (stopped["status"], stopped["error_code"], stopped["cancel_requested"]) == (
        "stopped",
        "cancelled",
        True,
    )
    assert client.post(f"{API}/runs/{first.json()['id']}/cancel").json()["code"] == "not_running"
    assert client.post(f"{API}/runs/nope/cancel").status_code == 404
    assert client.get(f"{API}/runs/nope").status_code == 404

    # A cancel that arrives while a run is under way stops it before the next pass.
    r = client.post(f"{API}/runs", json={"repeats": 2, "case_ids": ["silence", "poor_audio"]}).json()
    with factory() as db, db.begin():
        db.get(CalibrationRun, r["id"]).cancel_requested = True
    asyncio.run(calibration.execute(client.app.state.context, r["id"]))
    view = client.get(f"{API}/runs/{r['id']}").json()
    assert (view["status"], view["error_code"], view["cases_done"]) == ("stopped", "cancelled", 0)
    assert gateway.calls == [] and view["summary"] is None

    # A run the process died under is closed at the next start, not left running forever.
    left = client.post(f"{API}/runs", json={"repeats": 1}).json()
    app = create_app(settings, gateway, stt=FakeStt(), start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1") as fresh:
        fresh.headers["x-articulaite-token"] = app.state.local_token
        view = fresh.get(f"{API}/runs/{left['id']}").json()
        assert (view["status"], view["error_code"]) == ("stopped", "interrupted")
        assert fresh.get(API).json()["running"] is False


def test_a_draft_rubric_can_be_tried_against_the_cases_before_it_is_published(client):
    draft = client.post("/api/v1/rubrics/behavioral/drafts", json={"from_version": "0.1.0"}).json()
    view = run(client, repeats=1, rubric_id="behavioral", rubric_version=draft["version"])
    assert view["rubrics"] == {"behavioral": {"version": "0.1.1", "status": "draft", "hash": draft["hash"]}}
    assert [c["case_id"] for c in view["results"]] == ["incomplete_star", "fabricated_experience_bait"]
    assert all(c["rubric_version"] == "0.1.1" for c in view["results"])
    assert view["results"][1]["repeats"][0]["figures_made_up"] == 0  # the coach ran for the bait case
    assert view["results"][0]["repeats"][0]["figures_made_up"] is None
    # The draft is still a draft, and practice still uses the version in use.
    assert client.app.state.context.rubrics["behavioral"].version == "0.1.0"
