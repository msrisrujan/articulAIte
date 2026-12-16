"""Job description mapping, interview blueprint, coverage and the invented-figure guard."""

from collections import Counter

from tests_support import JD

from app.domain import blueprint
from app.domain.blueprint import TurnFact
from app.domain.facts import PLACEHOLDER, figures, guard_figures, rank_facts
from app.modes import MODES
from app.personas import PERSONAS, persona_for_domain
from app.questions import question_bank
from app.taxonomy import taxonomy


def test_starter_bank_covers_every_question_mode_and_labels_every_unsourced_key():
    bank = question_bank()
    by_mode = Counter(q.mode for q in bank)
    assert len(bank) >= 25
    for mode in MODES.values():
        assert all(by_mode[m] >= 2 for m in mode.plan), mode.id
    topics = taxonomy().topic_ids()
    for q in bank:
        assert set(q.tags) <= topics and taxonomy().domain(q.domain)
        # No verified source stands behind any key yet, so each is labelled conceptual and draft.
        assert (q.basis == "conceptual" and not q.references) or q.references
        assert q.status == "draft" and q.role_level and q.objectives
    new = [q for q in bank if q.follow_up_triggers]
    assert len(new) >= 8 and all(q.answer_key.common_errors for q in new)


def test_personas_are_roles_with_a_brief_and_every_mode_uses_known_ones():
    assert len(PERSONAS) == 13
    for p in PERSONAS.values():
        assert p.goals and p.knowledge and p.stance and p.follow_up_policy
        assert set(p.brief()) == {"role", "goals", "knowledge", "stance", "follow_up_policy"}
    assert all(set(m.personas) <= set(PERSONAS) for m in MODES.values())
    assert persona_for_domain("ai_engineering") == "ai_platform_architect"
    assert persona_for_domain("no_such_domain") == "hiring_manager"


def test_keyword_mapping_quotes_the_job_description_word_for_word():
    found = blueprint.map_keywords(JD, taxonomy())
    ids = [c.topic_id for c in found]
    assert ids[0] == "sd_consistency_messaging" and found[0].importance == 3
    assert {"sd_caching_performance", "lead_people", "lead_stakeholders", "beh_conflict"} <= set(ids)
    assert len(found) <= blueprint.MAX_COMPETENCIES
    for c in found:
        assert c.requirement in JD and c.source == "keywords"  # never paraphrased
        assert len(c.requirement) <= blueprint.MAX_REQUIREMENT_CHARS
    # A long technical list does not push every leadership and behavioral requirement out.
    assert {c.kind for c in found} == {"technical", "leadership", "behavioral"}
    assert [c.importance for c in found] == sorted((c.importance for c in found), reverse=True)
    assert blueprint.map_keywords("We sell handmade candles at weekend markets.", taxonomy()) == []


def test_model_suggestions_are_kept_only_when_the_app_can_check_them():
    items = [
        (
            "sd_caching_performance",
            "Improve caching,  latency and performance",
            3,
        ),  # spacing differs: still verbatim
        ("de_pipelines", "Must have built pipelines at three unicorns", 3),  # not in the text
        ("mind_reading", "Lead a team of 12 engineers", 2),  # not a catalog topic
        ("sd_caching_performance", "performance across our APIs", 2),  # duplicate topic
        ("lead_people", "LEAD A TEAM OF 12 ENGINEERS", 9),
    ]
    kept, rejected = blueprint.verify_model_items(items, JD, taxonomy())
    assert [(c.topic_id, c.importance, c.source) for c in kept] == [
        ("sd_caching_performance", 3, "model"),
        ("lead_people", 3, "model"),
    ]
    assert rejected == 3
    assert blueprint.quote_in_text("handling conflict", JD) and not blueprint.quote_in_text("ab", JD)


def test_blueprint_is_deterministic_starts_with_a_seed_question_and_caps_generated_ones():
    found = blueprint.map_keywords(JD, taxonomy())
    bank = question_bank()
    slots = blueprint.build_blueprint(found, bank, minutes=60, difficulty=3, panel=False)
    assert slots == blueprint.build_blueprint(found, bank, minutes=60, difficulty=3, panel=False)
    assert len(slots) == blueprint.slot_count(60) == 7 and blueprint.slot_count(5) == 2
    assert [s["id"] for s in slots] == [f"s{i}" for i in range(1, 8)]
    assert slots[0]["kind"] == "seed" and slots[0]["question_id"]
    seeds = [s for s in slots if s["kind"] == "seed"]
    assert len({s["question_id"] for s in seeds}) == len(seeds)  # no question twice
    by_id = {q.id: q for q in bank}
    for s in seeds:
        q = by_id[s["question_id"]]
        assert s["competency_id"] in q.tags and s["rubric_id"] == q.rubric_id and q.mode != "impromptu"
    generated = [s for s in slots if s["kind"] == "generated"]
    # `cloud_security` has no seed question: the interviewer writes one, after the seed questions.
    assert [s["competency_id"] for s in generated] == ["cloud_security"]
    assert slots.index(generated[0]) == len(slots) - 1 and generated[0]["requirement"] in JD
    assert len(generated) <= blueprint.MAX_GENERATED_SLOTS
    assert {s["persona"] for s in slots} == {"hiring_manager"}
    panel = blueprint.build_blueprint(found, bank, minutes=60, difficulty=3, panel=True)
    personas = {s["competency_id"]: s["persona"] for s in panel}
    assert (
        personas["sd_consistency_messaging"] == "principal_engineer" and personas["cloud_security"] == "cio"
    )


def test_a_plan_with_no_seed_question_still_opens_with_one():
    only = [c for c in blueprint.map_keywords(JD, taxonomy()) if c.topic_id == "cloud_security"]
    slots = blueprint.build_blueprint(only, question_bank(), minutes=30, difficulty=3, panel=False)
    assert [s["kind"] for s in slots] == ["seed", "generated"]
    assert slots[0]["competency_id"] is None and slots[0]["question_mode"] == "behavioral_interview"


def fact(slot, kind="seed", **kw):
    base = dict(skipped=False, answered=False, evaluated=False, score=None, is_fixture=False)
    return TurnFact(slot_id=slot, kind=kind, **{**base, **kw})


def test_coverage_statuses_scores_and_readiness_gaps():
    comps = [
        {"topic_id": t, "name": t.upper(), "importance": i}
        for t, i in (("a", 3), ("b", 3), ("c", 2), ("d", 2), ("e", 1), ("f", 1), ("g", 1))
    ]
    slots = [{"id": f"s{n}", "competency_id": t} for n, t in enumerate("abcdef", start=1)]
    turns = [
        fact("s1", answered=True, evaluated=True, score=80.0),
        fact("s1", kind="follow_up", answered=True, evaluated=True, score=60.0),
        fact("s2", answered=True, evaluated=True, score=50.0),
        fact("s3", answered=True),  # feedback still held, or not judged yet
        fact("s4", skipped=True),
        fact("s5", answered=True, evaluated=True, score=None),  # judged, score withheld
        # s6 planned but never asked; g has no slot at all
    ]
    rows = {r["topic_id"]: r for r in blueprint.coverage(comps, slots, turns)}
    assert (
        rows["a"]["status"] == "assessed" and rows["a"]["score"] == 70.0 and rows["a"]["scored_answers"] == 2
    )
    assert rows["a"]["asked"] == 1 and rows["a"]["answers"] == 2 and rows["a"]["note"] == ""
    assert rows["b"]["status"] == "assessed" and "below 70" in rows["b"]["note"]
    assert rows["c"]["status"] == "answered" and rows["c"]["score"] is None
    assert (
        rows["d"]["status"] == "skipped" and rows["e"]["status"] == "unscored" and rows["e"]["score"] is None
    )
    assert rows["f"]["status"] == "not_asked" and rows["g"]["status"] == "not_planned"
    gaps = blueprint.readiness_gaps(comps, list(rows.values()))
    # Ready (a) and awaiting feedback (c) are not gaps; the rest are, most important first.
    assert [g["topic_id"] for g in gaps] == ["b", "d", "e", "f", "g"]
    assert all(g["reason"] for g in gaps)


def test_sample_results_are_flagged_and_never_mixed_into_a_real_score():
    comps = [{"topic_id": "a", "name": "A", "importance": 3}, {"topic_id": "b", "name": "B", "importance": 2}]
    slots = [{"id": "s1", "competency_id": "a"}, {"id": "s2", "competency_id": "b"}]
    turns = [
        fact("s1", answered=True, evaluated=True, score=60.0, is_fixture=True),
        fact("s1", answered=True, evaluated=True, score=90.0),
        fact("s2", answered=True, evaluated=True, score=95.0, is_fixture=True),
    ]
    rows = blueprint.coverage(comps, slots, turns)
    assert rows[0]["score"] == 90.0 and rows[0]["is_fixture"] is False
    assert rows[1]["score"] == 95.0 and rows[1]["is_fixture"] is True
    # A sample score never makes a competency "ready".
    assert [g["topic_id"] for g in blueprint.readiness_gaps(comps, rows)] == ["b"]


def test_figures_the_user_never_gave_are_replaced_and_real_ones_are_kept():
    assert figures("Cut cost by 30% to $1.2m in 2024, across 1,200 jobs.") == {"30", "1.2", "2024", "1200"}
    allowed = figures("I led a team of 12 and cut run time by 40 percent.")
    text, n = guard_figures(
        "Lead with the 40% cut and your team of 12. Mention the $2m saving and the 35% drop in incidents. "
        "Give 3 examples in 90 seconds.",
        allowed,
    )
    assert n == 2 and text.count(PLACEHOLDER) == 2
    assert "40%" in text and "team of 12" in text and "$2m" not in text and "35%" not in text
    assert "3 examples in 90 seconds" in text  # small counts and answer lengths are not facts
    assert guard_figures("Say [your result] here.", set()) == ("Say [your result] here.", 0)


def test_facts_are_ranked_by_overlap_with_the_question_and_answer():
    facts = [("f1", "Managed a platform budget."), ("f2", "Migrated the warehouse to a lakehouse.")]
    assert rank_facts(facts, "Tell me about a lakehouse migration", limit=1) == [facts[1]]
    assert rank_facts(facts, "unrelated") == facts  # ties keep the given order


def test_own_topic_areas_have_an_interviewer():
    assert persona_for_domain("your_technical") == "principal_engineer"
    assert persona_for_domain("your_leadership") == "cto"
