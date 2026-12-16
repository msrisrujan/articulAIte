"""Role-specific overrides (milestone 3): a question's wording and a rubric's weights for a
role level, what is recorded about them, and what stays comparable."""

from __future__ import annotations

import json

import pytest
from conftest import drain
from tests_support import JD, answer_text, clone, publish, save, split_scores, start_session

from app.questions import RoleVariant, SeedQuestion, find_question, load_questions, question_bank
from app.settings import AgentRole

# Less weight on the two technical basics, more on structure and explaining to the audience.
DIRECTOR = {"correctness": 10, "depth": 10, "structure": 20, "audience_translation": 10}
BASE_FINAL = (65 * 9 + 25 * 3) / 90 * 10  # the rubric's own weights, typed answer
DIRECTOR_FINAL = (50 * 9 + 40 * 3) / 90 * 10  # the director weights, typed answer


def answered(client, **session):
    s = start_session(client, **session)
    a = answer_text(client, s["turns"][0]["id"])
    drain(client)
    a = client.get(f"/api/v1/attempts/{a['id']}").json()
    assert a["status"] == "EVALUATED", a
    return s, a


def next_question(client, s):
    r = client.post(f"/api/v1/sessions/{s['id']}/turns", json={"kind": s["next_kind"]})
    assert r.status_code == 201, r.text
    return r.json()


def sample_lines(client):
    return client.get("/api/v1/progress", params={"sample": "true"}).json()["series"]


def director_weights(client):
    draft = clone(client)
    saved = save(client, draft, role_weights={"director": DIRECTOR})
    assert saved.status_code == 200, saved.text
    assert publish(client, saved.json()).status_code == 200
    return saved.json()["version"]


def test_a_question_is_asked_in_the_wording_for_the_sessions_role_level(client, gateway):
    assert client.get("/api/v1/role-levels").json() == [{"level": "director", "questions": 4, "rubrics": []}]
    listed = {q["id"]: q for q in client.get("/api/v1/questions?mode=leadership_scenario").json()}
    assert listed["lead_underperformer"]["role_level"] == "senior"
    assert listed["lead_underperformer"]["role_variants"] == ["director"]
    assert listed["lead_priority_conflict"]["role_variants"] == []
    question = find_question("lead_underperformer", "0.1.0")
    assert question is not None
    wording = question.role_variants["director"]

    own = start_session(client, mode="leadership_scenario", question_id="lead_underperformer")
    assert own["role_level"] == "" and own["turns"][0]["role_level"] is None
    assert own["turns"][0]["question_text"] == question.body

    # The level is matched whatever its spelling; the turn records the wording that was asked.
    s = start_session(
        client, mode="leadership_scenario", question_id="lead_underperformer", role_level="  Director "
    )
    turn = s["turns"][0]
    assert s["role_level"] == "director" and turn["role_level"] == "director"
    assert turn["question_text"] == wording.body and turn["question_text"] != question.body
    assert turn["objectives"] == list(wording.objectives)
    assert "manager who reports to you" in turn["question_text"]

    # The judges and the coach are given the question as it was asked.
    a = answer_text(client, turn["id"], "I would first talk with the manager in private. " * 3)
    drain(client)
    sent = [json.loads(c.user_payload) for c in gateway.calls if c.role is AgentRole.DOMAIN_JUDGE]
    assert sent and sent[-1]["question"] == wording.body
    assert sent[-1]["objectives"] == list(wording.objectives)
    report = client.get(f"/api/v1/attempts/{a['id']}").json()["evaluation"]["report"]
    assert report["question"]["text"] == wording.body
    assert report["rubric"]["role_level"] is None  # the leadership rubric has no director weights

    # A level nothing is written for, and a question with no wording for the level: unchanged.
    vp = start_session(client, mode="leadership_scenario", question_id="lead_underperformer", role_level="VP")
    assert vp["role_level"] == "vp" and vp["turns"][0]["role_level"] is None
    assert vp["turns"][0]["question_text"] == question.body
    plain = start_session(
        client, mode="leadership_scenario", question_id="lead_priority_conflict", role_level="director"
    )
    assert plain["role_level"] == "director" and plain["turns"][0]["role_level"] is None
    assert client.post("/api/v1/sessions", json={"role_level": "x" * 51}).status_code == 422


def test_the_next_question_in_a_session_also_uses_the_role_wording(client):
    s = start_session(
        client, mode="leadership_scenario", question_id="lead_launch_slip", role_level="director"
    )
    assert s["turns"][0]["role_level"] is None  # this one has no director wording
    seen = {}
    for _ in range(10):
        s = client.post(f"/api/v1/turns/{s['turns'][-1]['id']}/skip").json()
        if s["next_kind"] != "new":
            break
        s = next_question(client, s)
        last = s["turns"][-1]
        seen[last["question_id"]] = last
    with_wording = {q.id: q for q in question_bank() if "director" in q.role_variants}
    asked = [t for qid, t in seen.items() if qid in with_wording]
    assert asked, sorted(seen)
    for t in asked:
        assert t["role_level"] == "director"
        assert t["question_text"] == with_wording[t["question_id"]].role_variants["director"].body
    assert all(t["role_level"] is None for qid, t in seen.items() if qid not in with_wording)


def test_answers_to_different_wordings_are_never_compared_as_the_same_question(client):
    base1, _ = answered(client, mode="leadership_scenario", question_id="lead_underperformer")
    base2, _ = answered(client, mode="leadership_scenario", question_id="lead_underperformer")
    lead, a = answered(
        client, mode="leadership_scenario", question_id="lead_underperformer", role_level="director"
    )
    same = client.get(f"/api/v1/turns/{base2['turns'][0]['id']}/comparison").json()
    assert [r["session_id"] for r in same["attempts"]] == [base1["id"], base2["id"]]
    assert same["attempts"][1]["comparable_with_previous"] is True
    other = client.get(f"/api/v1/turns/{lead['turns'][0]['id']}/comparison").json()
    assert [r["attempt_id"] for r in other["attempts"]] == [a["id"]]
    assert "manager who reports to you" in other["question_text"]

    # Progress keeps the two wordings on separate lines, each named for its level.
    lines = sample_lines(client)
    leadership = {
        (s["role_level"], s["answers"]) for s in lines if s["question_mode"] == "leadership_scenario"
    }
    assert leadership == {("senior", 2), ("director", 1)}


def test_role_weights_change_the_overall_score_and_the_report_says_which_were_used(client, gateway):
    version = director_weights(client)
    assert version == "0.1.1"
    assert client.get("/api/v1/role-levels").json() == [
        {"level": "director", "questions": 4, "rubrics": ["technical"]}
    ]
    split_scores(gateway)
    # A question with no director wording, so the two answers differ only in the weights.
    own, a = answered(client, question_id="tech_cache_stampede")
    lead, b = answered(client, question_id="tech_cache_stampede", role_level="director")
    assert own["turns"][0]["question_text"] == lead["turns"][0]["question_text"]
    first, second = a["evaluation"]["report"], b["evaluation"]["report"]
    assert first["rubric"] == {
        "id": "technical",
        "version": "0.1.1",
        "status": "published",
        "role_level": None,
    }
    assert second["rubric"] == {
        "id": "technical",
        "version": "0.1.1",
        "status": "published",
        "role_level": "director",
    }
    assert first["score"]["final"] == pytest.approx(BASE_FINAL)
    assert second["score"]["final"] == pytest.approx(DIRECTOR_FINAL)
    # The judges scored the same; only the weights the application applied differ.
    assert {c["id"]: c["score"] for c in first["criteria"]} == {
        c["id"]: c["score"] for c in second["criteria"]
    }
    weights = {c["id"]: c["weight"] for c in second["criteria"]}
    assert weights["correctness"] == 10 and weights["structure"] == 20 and weights["failure_modes"] == 15
    assert {c["id"]: c["weight"] for c in first["criteria"]}["correctness"] == 20

    # Same question, same rubric version, different weights: shown side by side, never as a change.
    rows = client.get(f"/api/v1/turns/{lead['turns'][0]['id']}/comparison").json()["attempts"]
    assert [r["rubric"]["role_level"] for r in rows] == [None, "director"]
    assert rows[1]["comparable_with_previous"] is False and rows[1]["delta"] is None

    # Progress: a line of its own, named for the weights.
    lines = sample_lines(client)
    technical = {s["rubric_version"]: s["answers"] for s in lines if s["rubric_id"] == "technical"}
    assert technical == {"0.1.1": 1, "0.1.1 (director weights)": 1}

    # Scoring the director answer again with the seed version uses that version's own weights.
    r = client.post(f"/api/v1/attempts/{b['id']}/rescore", json={"rubric_version": "0.1.0"})
    assert r.status_code == 202, r.text
    drain(client)
    runs = client.get(f"/api/v1/attempts/{b['id']}/runs").json()["runs"]
    assert [(x["rubric_version"], x["role_level"]) for x in runs] == [("0.1.0", None), ("0.1.1", "director")]
    assert runs[0]["final"] == pytest.approx(BASE_FINAL) and runs[1]["final"] == pytest.approx(DIRECTOR_FINAL)


def test_an_interview_plan_carries_its_role_level_into_the_session(client):
    plan = client.post(
        "/api/v1/interviews/plans",
        json={"target_role": "Director of Data Engineering", "role_level": "Director", "job_description": JD},
    )
    assert plan.status_code == 201, plan.text
    s = client.post(f"/api/v1/interviews/plans/{plan.json()['id']}/sessions").json()
    assert s["role_level"] == "director" and s["feedback_deferred"] is True
    with_wording = {q.id: q for q in question_bank() if "director" in q.role_variants}
    seen = {}
    for _ in range(40):
        last = s["turns"][-1]
        if last["kind"] == "seed":
            seen[last["question_id"]] = last
        s = client.post(f"/api/v1/turns/{last['id']}/skip").json()
        if s["next_kind"] is None:
            break
        s = next_question(client, s)
    asked = [t for qid, t in seen.items() if qid in with_wording]
    assert asked, sorted(seen)  # the plan asks about managing performance, which has director wording
    for t in asked:
        assert t["role_level"] == "director"
        assert t["question_text"] == with_wording[t["question_id"]].role_variants["director"].body


def test_role_wording_in_the_question_file_is_checked_when_it_is_loaded(tmp_path):
    q = question_bank()[0].model_dump(mode="json")

    def load(variants):
        path = tmp_path / "questions.json"
        path.write_text(json.dumps({"questions": [{**q, "role_variants": variants}]}))
        return load_questions(path)

    good = {"body": "Explain this to the executive team in two minutes.", "objectives": ["Lead with the ask"]}
    loaded = load({"vp": good})[0]
    asked, level = loaded.for_level("VP")
    assert level == "vp" and asked.body == good["body"] and asked.objectives == ["Lead with the ask"]
    assert asked.answer_key == loaded.answer_key and asked.rubric_id == loaded.rubric_id  # the key stays
    assert asked.difficulty == loaded.difficulty and asked.role_level == "vp"
    harder, _ = load({"vp": {**good, "difficulty": 5, "answer_seconds": 120}})[0].for_level("vp")
    assert (harder.difficulty, harder.answer_seconds) == (5, 120)
    assert loaded.for_level("")[1] is None and loaded.for_level("director")[1] is None
    with pytest.raises(ValueError, match="lower case"):
        load({"VP ": good})
    with pytest.raises(ValueError, match="already written"):
        load({q["role_level"]: good})
    with pytest.raises(ValueError):
        load({"vp": {"body": "too short", "objectives": ["x"]}})
    with pytest.raises(ValueError):
        load({"vp": {**good, "answer_key": {}}})  # a variant cannot carry its own key
    with pytest.raises(ValueError, match="at most 10"):
        load({f"level {i}": good for i in range(11)})
    assert isinstance(loaded, SeedQuestion) and isinstance(loaded.role_variants["vp"], RoleVariant)
