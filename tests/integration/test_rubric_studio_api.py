"""Rubric studio: versions, drafts, publishing, and what stays unchanged (milestone 3)."""

from __future__ import annotations

import copy

import pytest
from conftest import FakeStt, drain
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests_support import (
    answer_text,
    body_of,
    clone,
    publish,
    save,
    split_scores,
    start_session,
    with_weights,
)

from app.db.models import EvaluationRun, Report, RubricVersion
from app.main import create_app
from app.rubrics.registry import definition_hash
from app.services.practice import PracticeError, ensure_rubric_version

API = "/api/v1/rubrics"
# Moves weight from the domain criteria to the articulation criteria; still sums to 100.
NEW_WEIGHTS = {
    "correctness": 10,
    "depth": 10,
    "failure_modes": 10,
    "tradeoffs": 10,
    "structure": 20,
    "concision": 20,
    "audience_translation": 10,
    "delivery": 10,
}


def test_the_studio_lists_the_seed_rubrics_and_stores_nothing_until_asked(client, factory):
    rubrics = client.get(API).json()
    assert [r["id"] for r in rubrics] == [
        "technical",
        "leadership",
        "behavioral",
        "presentation",
        "impromptu",
        "briefing",
    ]
    tech = rubrics[0]
    assert tech["active_version"] == "0.1.0" and tech["draft_version"] is None
    assert [(v["version"], v["origin"], v["active"], v["editable"], v["runs"]) for v in tech["versions"]] == [
        ("0.1.0", "seed", True, False, 0)
    ]
    view = client.get(f"{API}/technical/versions/0.1.0").json()
    assert view["definition"]["criteria"][0]["id"] == "correctness" and view["problems"] == []
    with factory() as db:
        assert db.scalars(select(RubricVersion)).all() == []  # looking at a rubric writes nothing
    assert client.get(f"{API}/technical/versions/9.9.9").status_code == 404
    assert client.get(f"{API}/nope/versions/0.1.0").status_code == 404
    assert client.get(f"{API}/technical/versions/latest").status_code == 422


def test_a_draft_is_a_copy_that_can_be_edited_while_the_original_cannot(client):
    draft = clone(client)
    assert (draft["version"], draft["status"], draft["origin"], draft["parent_version"]) == (
        "0.1.1",
        "draft",
        "studio",
        "0.1.0",
    )
    assert draft["editable"] and not draft["active"] and draft["changes"] == [] and draft["problems"] == []
    # One open draft per rubric: a second clone is refused and says which draft is open.
    again = client.post(f"{API}/technical/drafts", json={"from_version": "0.1.0"})
    assert again.status_code == 409 and again.json()["code"] == "draft_exists"
    assert again.json()["details"] == {"version": "0.1.1"}

    saved = save(
        client, draft, criteria=with_weights(draft, NEW_WEIGHTS), notes="Weights for my own practice."
    )
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    assert saved["hash"] != draft["hash"] and saved["problems"] == []
    assert (
        "Technical correctness: weight 20 to 10." in saved["changes"]
        and "The notes changed." in saved["changes"]
    )
    # A save made from a copy loaded before that one is refused instead of overwriting it.
    stale = save(client, draft, notes="from another tab")
    assert stale.status_code == 409 and stale.json()["code"] == "draft_changed"
    # The seed it was cloned from is not editable, and neither is its version number.
    seed = client.get(f"{API}/technical/versions/0.1.0").json()
    locked = client.put(f"{API}/technical/drafts/0.1.0", json=body_of(seed))
    assert locked.status_code == 409 and locked.json()["code"] == "not_editable"
    assert client.get(f"{API}/technical/versions/0.1.0").json()["hash"] == seed["hash"]

    listed = client.get(API).json()[0]
    assert listed["draft_version"] == "0.1.1" and listed["active_version"] == "0.1.0"
    assert [(v["version"], v["status"], v["active"]) for v in listed["versions"]] == [
        ("0.1.1", "draft", False),
        ("0.1.0", "draft", True),
    ]


def test_invalid_weights_cannot_publish(client):
    """Acceptance: a version whose weights do not add up to 100 can be saved as a draft but
    never published, and the version in use does not change."""
    draft = clone(client)
    criteria = with_weights(draft, {**NEW_WEIGHTS, "correctness": 5})  # 95 in total
    saved = save(client, draft, criteria=criteria)
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    assert saved["problems"] == ["weights must sum to 100 (got 95)"] and saved["problem_count"] == 1
    refused = publish(client, saved)
    assert refused.status_code == 422 and refused.json()["code"] == "rubric_invalid"
    assert refused.json()["details"] == {"problems": ["weights must sum to 100 (got 95)"]}
    assert client.get(f"{API}/technical/versions/0.1.1").json()["status"] == "draft"
    assert client.app.state.context.rubrics["technical"].version == "0.1.0"
    # Role-level weights are held to the same rule.
    uneven = save(
        client, saved, criteria=with_weights(saved, NEW_WEIGHTS), role_weights={"director": {"depth": 50}}
    )
    assert uneven.status_code == 200 and uneven.json()["problems"] == [
        "role level 'director': weights must sum to 100 (got 140)"
    ]
    assert publish(client, uneven.json()).status_code == 422
    # Once it adds up it publishes, but only with a confirmation and the hash that was reviewed.
    fixed = save(client, uneven.json(), role_weights={}).json()
    assert fixed["problems"] == []
    assert publish(client, fixed, confirm=False).status_code == 400
    assert publish(client, fixed, base_hash="0" * 64).json()["code"] == "draft_changed"
    done = publish(client, fixed)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "published" and done.json()["active"] is True


def test_publishing_changes_new_scores_and_leaves_stored_results_exactly_as_they_were(
    client, gateway, factory
):
    """Acceptance: historical score and version unchanged."""
    split_scores(gateway)
    s = start_session(client, question_id="tech_idempotent_retries")
    a = answer_text(client, s["turns"][0]["id"])
    drain(client)
    first = client.get(f"/api/v1/attempts/{a['id']}").json()["evaluation"]
    assert first["report"]["rubric"]["version"] == "0.1.0"
    assert first["report"]["score"]["final"] == pytest.approx((65 * 9 + 25 * 3) / 90 * 10)
    before = client.get(f"/api/v1/evaluations/{first['run_id']}").json()
    assert before["trigger"] == "first" and before["current"] is True and before["rubric_version"] == "0.1.0"
    with factory() as db:
        seed_row = db.scalar(select(RubricVersion).where(RubricVersion.semver == "0.1.0"))
        stored_before = (
            seed_row.hash,
            copy.deepcopy(seed_row.definition_json),
            seed_row.status,
            seed_row.origin,
        )
        run_before = db.get(EvaluationRun, first["run_id"])
        numbers_before = (
            run_before.final_score,
            run_before.raw_score,
            run_before.coverage,
            run_before.rubric_version_id,
        )

    draft = clone(client)
    assert draft["runs"] == 0
    saved = save(client, draft, criteria=with_weights(draft, NEW_WEIGHTS)).json()
    assert publish(client, saved).status_code == 200
    listed = client.get(API).json()[0]
    assert listed["active_version"] == "0.1.1" and listed["active_status"] == "published"
    assert [(v["version"], v["active"], v["runs"]) for v in listed["versions"]] == [
        ("0.1.1", True, 0),
        ("0.1.0", False, 1),
    ]

    # The stored result did not move: same numbers, same version, same report, same rubric text.
    after = client.get(f"/api/v1/evaluations/{first['run_id']}").json()
    assert after == before
    assert client.get(f"/api/v1/attempts/{a['id']}").json()["evaluation"] == first
    with factory() as db:
        seed_row = db.scalar(select(RubricVersion).where(RubricVersion.semver == "0.1.0"))
        assert (seed_row.hash, seed_row.definition_json, seed_row.status, seed_row.origin) == stored_before
        run = db.get(EvaluationRun, first["run_id"])
        assert (run.final_score, run.raw_score, run.coverage, run.rubric_version_id) == numbers_before

    # Scoring the same answer again uses the published version and is a new run beside the old one.
    r = client.post(f"/api/v1/attempts/{a['id']}/rescore", json={})
    assert r.status_code == 202, r.text
    drain(client)
    history = client.get(f"/api/v1/attempts/{a['id']}/runs").json()
    assert [(x["trigger"], x["rubric_version"], x["current"]) for x in history["runs"]] == [
        ("again", "0.1.1", True),
        ("first", "0.1.0", False),
    ]
    assert history["runs"][0]["final"] == pytest.approx((40 * 9 + 50 * 3) / 90 * 10)
    assert history["runs"][1]["final"] == pytest.approx(before["final"])
    now = client.get(f"/api/v1/attempts/{a['id']}").json()["evaluation"]
    assert now["run_id"] != first["run_id"]
    assert now["report"]["rubric"] == {
        "id": "technical",
        "version": "0.1.1",
        "status": "published",
        "role_level": None,
    }
    old = client.get(f"/api/v1/evaluations/{first['run_id']}").json()
    assert old["report"] == before["report"] and old["final"] == before["final"] and old["current"] is False

    # The earlier version can still be chosen for a new run; that does not edit anything either.
    assert [(v["version"], v["active"]) for v in history["versions"]] == [("0.1.1", True), ("0.1.0", False)]
    r = client.post(f"/api/v1/attempts/{a['id']}/rescore", json={"rubric_version": "0.1.0"})
    assert r.status_code == 202, r.text
    drain(client)
    runs = client.get(f"/api/v1/attempts/{a['id']}/runs").json()["runs"]
    assert [(x["trigger"], x["rubric_version"]) for x in runs] == [
        ("rubric", "0.1.0"),
        ("again", "0.1.1"),
        ("first", "0.1.0"),
    ]
    assert runs[0]["final"] == pytest.approx(before["final"])
    with factory() as db:
        assert len(db.scalars(select(Report)).all()) == 3  # one stored report per run, none replaced
    # A new answer is scored with the published version.
    s2 = start_session(client, question_id="tech_idempotent_retries")
    a2 = answer_text(client, s2["turns"][0]["id"])
    drain(client)
    rep = client.get(f"/api/v1/attempts/{a2['id']}").json()["evaluation"]["report"]
    assert rep["rubric"]["version"] == "0.1.1" and rep["criteria"][0]["weight"] == 10


def test_a_published_version_is_frozen_and_a_draft_never_scores(client):
    s = start_session(client, question_id="tech_idempotent_retries")
    a = answer_text(client, s["turns"][0]["id"])
    drain(client)
    draft = clone(client)
    # A draft can still change, so no answer may be scored with it.
    r = client.post(f"/api/v1/attempts/{a['id']}/rescore", json={"rubric_version": "0.1.1"})
    assert r.status_code == 404 and r.json()["code"] == "version_not_found"
    assert (
        client.post(f"/api/v1/attempts/{a['id']}/rescore", json={"rubric_version": "7.7.7"}).status_code
        == 404
    )
    assert client.delete(f"{API}/technical/drafts/0.1.1").status_code == 400  # needs confirm=true
    assert client.delete(f"{API}/technical/drafts/0.1.1?confirm=true").json() == {"deleted": True}
    assert client.get(f"{API}/technical/versions/0.1.1").status_code == 404
    assert client.get(API).json()[0]["draft_version"] is None

    # The deleted draft's number is free again; once published, a number is taken for good.
    draft = clone(client)
    assert draft["version"] == "0.1.1"
    published = publish(client, draft).json()
    assert published["status"] == "published" and published["editable"] is False
    assert save(client, published, notes="late edit").json()["code"] == "not_editable"
    gone = client.delete(f"{API}/technical/drafts/0.1.1?confirm=true")
    assert gone.status_code == 409 and gone.json()["code"] == "not_editable"
    assert publish(client, published).json()["code"] == "not_editable"
    # The next draft is cloned from the published version and takes the next number.
    nxt = clone(client, from_version="0.1.1")
    assert (nxt["version"], nxt["parent_version"]) == ("0.1.2", "0.1.1")
    events = client.get("/api/v1/audit?prefix=rubric.").json()
    assert events["total"] == 5
    assert [e["action"] for e in events["items"]] == [
        "rubric.draft_created",
        "rubric.published",
        "rubric.draft_created",
        "rubric.draft_deleted",
        "rubric.draft_created",
    ]
    assert events["items"][1]["details"] == {"version": "0.1.1", "cloned_from": "0.1.0", "criteria": 8}


def test_a_draft_is_validated_and_bounded_when_saved(client):
    draft = clone(client, "leadership")
    criteria = copy.deepcopy(draft["definition"]["criteria"])

    def put(**over):
        return save(client, draft, "leadership", **over)

    too_many = [{**criteria[0], "id": f"extra_{i}", "weight": 1} for i in range(21)]
    assert put(criteria=too_many).status_code == 422
    long_anchor = copy.deepcopy(criteria)
    long_anchor[0]["anchors"]["8"] = "x" * 601
    r = put(criteria=long_anchor)
    assert r.status_code == 422 and r.json()["code"] == "invalid_rubric"
    assert r.json()["details"] == {"fields": ["criteria.decision_ownership.anchors.8"]}
    assert "x" * 50 not in r.text  # the text that was typed is not echoed back
    bad_judge = copy.deepcopy(criteria)
    bad_judge[0]["judge"] = "the_user"
    assert put(criteria=bad_judge).status_code == 422
    assert put(name="").status_code == 422 and put(notes="n" * 2001).status_code == 422
    assert put(critical_error_cap=140).status_code == 422
    assert put(modes=["technical_deep_dive"]).status_code == 422  # what a rubric is for is not editable
    # An incomplete draft is still saved: its problems are reported, not refused.
    partial = copy.deepcopy(criteria)
    del partial[0]["anchors"]["10"]
    partial[1]["evidence"] = []
    r = put(criteria=partial, critical_error_cap=59)
    assert r.status_code == 200, r.text
    assert r.json()["problems"] == [
        "decision_ownership: missing anchors 10",
        "business_impact: needs at least one evidence kind",
        "critical_error_cap set but no criterion can raise a critical error",
    ]
    assert client.get(f"{API}/leadership/versions/0.1.1").json()["definition"]["modes"] == [
        "leadership_scenario",
        "executive_briefing",
    ]


def test_the_published_version_is_still_in_use_after_a_restart(client, settings, gateway):
    draft = clone(client, "impromptu")
    assert publish(client, draft, "impromptu").status_code == 200
    app = create_app(settings, gateway, stt=FakeStt(), start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1") as fresh:
        fresh.headers["x-articulaite-token"] = app.state.local_token
        ctx = app.state.context
        assert ctx.rubrics["impromptu"].version == "0.1.1" and ctx.rubrics["impromptu"].status == "published"
        assert (
            ctx.seed_rubrics["impromptu"].version == "0.1.0" and ctx.rubrics["technical"].version == "0.1.0"
        )
        listed = {r["id"]: r for r in fresh.get(API).json()}
        assert listed["impromptu"]["active_version"] == "0.1.1"
        s = start_session(fresh, mode="impromptu")
        a = answer_text(fresh, s["turns"][0]["id"])
        drain(fresh)
        rep = fresh.get(f"/api/v1/attempts/{a['id']}").json()["evaluation"]["report"]
        assert rep["rubric"]["version"] == "0.1.1"


def test_a_seed_edited_in_the_config_file_cannot_take_over_a_studio_version(client, factory):
    draft = clone(client)
    assert publish(client, draft).status_code == 200
    seeds = client.app.state.context.seed_rubrics
    impostor = seeds["technical"].model_copy(update={"version": "0.1.1", "name": "Edited by hand"})
    with factory() as db, db.begin():
        with pytest.raises(PracticeError) as err:
            ensure_rubric_version(db, impostor)
        assert err.value.code == "rubric_version_taken"
        row = db.scalar(select(RubricVersion).where(RubricVersion.semver == "0.1.1"))
        assert row.origin == "studio" and row.definition_json["name"] == seeds["technical"].name
        assert row.hash == definition_hash(client.app.state.context.rubrics["technical"])
