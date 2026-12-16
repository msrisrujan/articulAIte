"""Your topics (ADR 0013): topics and questions the user adds join the question bank,
the labs, the practice setup, interview plans and progress, and never cap a score."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from conftest import drain
from tests_support import answer_text, migrate_to, start_session

from app.settings import AgentRole

QUESTION = {
    "mode": "technical_deep_dive",
    "body": "A pod keeps restarting in production with no clear error. Walk me through how you find out why.",
    "points": ["Read the pod events and the previous container's logs", "Check probes and resource limits"],
    "mistakes": ["Deleting the pod and calling it fixed"],
    "difficulty": 4,
    "answer_seconds": 120,
}


def add_topic(client, **over):  # type: ignore[no-untyped-def]
    body = {"name": "Kubernetes", "kind": "technical", "keywords": ["k8s", "container orchestration"], **over}
    r = client.post("/api/v1/topics", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def add_question(client, topic_id, **over):  # type: ignore[no-untyped-def]
    r = client.post(f"/api/v1/topics/{topic_id}/questions", json={**QUESTION, **over})
    assert r.status_code == 201, r.text
    return r.json()


def test_a_topic_and_its_question_appear_everywhere_questions_are_listed(client):
    assert client.get("/api/v1/topics").json() == []
    topic = add_topic(client, description="Our clusters run on managed Kubernetes.")
    assert topic["area"] == "Your technical topics" and topic["questions"] == []
    assert topic["keywords"] == ["k8s", "container orchestration"]
    topic = add_question(client, topic["id"])
    q = topic["questions"][0]
    assert q["id"].startswith("uq_") and q["mode_label"] == "Technical deep dive"
    assert q["points"] == QUESTION["points"] and q["answer_seconds"] == 120

    listed = {x["id"]: x for x in client.get("/api/v1/questions").json()}
    assert listed[q["id"]]["topic"] == "Kubernetes" and listed[q["id"]]["status"] == "draft"
    assert listed[q["id"]]["tags"] == [topic["id"]] and listed[q["id"]]["domain"] == "your_technical"
    areas = {d["id"]: d for d in client.get("/api/v1/taxonomy").json()}
    assert areas["your_technical"]["topics"] == [{"id": topic["id"], "name": "Kubernetes"}]
    modes = {m["id"]: m for m in client.get("/api/v1/modes").json()}
    assert "Kubernetes" in modes["technical_deep_dive"]["topics"]
    progress = client.get("/api/v1/progress").json()
    mine = next(d for d in progress["domains"] if d["id"] == "your_technical")
    assert mine["topics"][0]["bank_questions"] == 1


def test_names_kinds_and_text_are_checked(client):
    add_topic(client)
    again = client.post("/api/v1/topics", json={"name": " kubernetes ", "kind": "leadership"})
    assert again.status_code == 409 and again.json()["code"] == "topic_exists"
    shipped = client.post("/api/v1/topics", json={"name": "Caching and performance", "kind": "technical"})
    assert shipped.status_code == 409  # a shipped topic already has that name
    assert client.post("/api/v1/topics", json={"name": "X", "kind": "technical"}).status_code == 422
    assert client.post("/api/v1/topics", json={"name": "Sales", "kind": "sales"}).status_code == 422
    t = add_topic(client, name="Negotiation", kind="leadership")
    bad = [
        {**QUESTION, "points": []},
        {**QUESTION, "body": "too short"},
        {**QUESTION, "mode": "presentation_rehearsal"},
        {**QUESTION, "difficulty": 9},
        {**QUESTION, "extra": "field"},
    ]
    for body in bad:
        assert client.post(f"/api/v1/topics/{t['id']}/questions", json=body).status_code == 422, body
    assert client.post("/api/v1/topics/ut_nope/questions", json=QUESTION).status_code == 404
    renamed = client.patch(f"/api/v1/topics/{t['id']}", json={"name": "Negotiating deals", "keywords": []})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Negotiating deals"


def test_practising_a_question_judges_it_against_the_points_and_never_caps_the_score(client, gateway):
    topic = add_question(client, add_topic(client)["id"])
    q = topic["questions"][0]
    s = start_session(client, mode="technical_deep_dive", question_id=q["id"])
    turn = s["turns"][0]
    assert turn["question_text"] == QUESTION["body"] and turn["answer_seconds"] == 120
    answer_text(client, turn["id"], "I would read the events and the previous logs, then the probes.")
    drain(client)
    sent = next(json.loads(c.user_payload) for c in gateway.calls if c.role is AgentRole.DOMAIN_JUDGE)
    assert [k["text"] for k in sent["answer_key"]["key_points"]] == QUESTION["points"]
    assert sent["answer_key"]["common_errors"][0]["text"] == QUESTION["mistakes"][0]
    # The topic's description stays on this computer.
    assert not any("managed Kubernetes" in c.user_payload for c in gateway.calls)

    # Archived: gone from every list, but the earlier answer keeps its question.
    after = client.post(f"/api/v1/topics/questions/{q['id']}/archive")
    assert after.status_code == 200 and after.json()["questions"] == []
    assert q["id"] not in {x["id"] for x in client.get("/api/v1/questions").json()}
    report = client.get(f"/api/v1/sessions/{s['id']}/report").json()
    assert report["turns"][0]["question_text"] == QUESTION["body"]
    gone = client.post("/api/v1/sessions", json={"mode": "technical_deep_dive", "question_id": q["id"]})
    assert gone.status_code == 404
    assert client.post(f"/api/v1/topics/questions/{q['id']}/archive").status_code == 404


def test_an_archived_topic_leaves_the_catalog_and_its_name_can_be_used_again(client):
    topic = add_question(client, add_topic(client)["id"])
    left = client.post(f"/api/v1/topics/{topic['id']}/archive").json()
    assert left == []
    assert all(d["id"] != "your_technical" for d in client.get("/api/v1/taxonomy").json())
    assert topic["questions"][0]["id"] not in {x["id"] for x in client.get("/api/v1/questions").json()}
    assert client.patch(f"/api/v1/topics/{topic['id']}", json={"name": "Again"}).status_code == 404
    add_topic(client)  # the name is free again


def test_a_job_description_maps_onto_a_topic_by_its_name_or_keywords(client):
    topic = add_question(client, add_topic(client)["id"])
    jd = (
        "Platform Lead\n\nYou will run our K8S clusters and the deploy pipeline for every team.\n"
        "Lead a team of engineers; coach and manage performance.\n"
    )
    r = client.post("/api/v1/interviews/plans", json={"target_role": "Platform lead", "job_description": jd})
    assert r.status_code == 201, r.text
    comps = {c["topic_id"]: c for c in r.json()["competencies"]}
    assert (
        comps[topic["id"]]["requirement"]
        == "You will run our K8S clusters and the deploy pipeline for every team."
    )
    assert comps[topic["id"]]["bank_questions"] == 1


def test_0007_adds_the_two_tables_and_removes_them_again(tmp_path: Path):
    db = tmp_path / "articulaite.sqlite3"
    migrate_to(db, "0007")
    con = sqlite3.connect(db)
    con.execute("pragma foreign_keys=on")
    con.execute(
        "insert into user_topic(id, name, kind, created_at) "
        "values ('ut_1','Kubernetes','technical','2026-12-16')"
    )
    con.execute(
        "insert into user_question(id, topic_id, mode, body, created_at)"
        " values ('uq_1','ut_1','impromptu','Say something useful about clusters.','2026-12-16')"
    )
    con.commit()
    row = con.execute("select difficulty, points_json, archived_at from user_question").fetchone()
    assert row == (3, "[]", None)
    con.close()
    migrate_to(db, "0006", down=True)
    con = sqlite3.connect(db)
    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    con.close()
    assert not {"user_topic", "user_question"} & tables and "turn" in tables
