"""Progress and the daily plan: pure rules (milestone 2b)."""

from datetime import UTC, date, datetime, timedelta

from app.domain import planner, progress
from app.domain.planner import GoalInfo, QuestionInfo
from app.domain.progress import AnswerFact

TODAY = date(2026, 12, 10)
NOON = datetime(2026, 12, 10, 12, tzinfo=UTC)
_n = 0


def fact(final, *, days_ago=0, mode="technical_deep_dive", rubric="technical", version="0.1.0",
         input_mode="voice", question="q_cdc", topic="de_cdc", criteria=None, **kw):  # fmt: skip
    global _n
    _n += 1
    return AnswerFact(
        attempt_id=f"a{_n:03d}",
        turn_id=f"t{_n}",
        session_id=kw.pop("session", f"s{_n}"),
        at=NOON - timedelta(days=days_ago, minutes=-_n),
        question_mode=mode,
        question_id=question,
        rubric_id=rubric,
        rubric_version=version,
        input_mode=input_mode,
        is_fixture=False,
        final=final,
        coverage=kw.pop("coverage", 1.0),
        cap_applied=kw.pop("cap_applied", False),
        criteria=criteria or {},
        criterion_names={"structure": "Structure", "depth": "Depth"},
        topic_id=topic,
        **kw,
    )


# --- Comparable series ---------------------------------------------------------------------------


def test_only_comparable_answers_share_a_line():
    facts = [
        fact(50, days_ago=9),
        fact(60, days_ago=5),
        fact(72, days_ago=1),
        fact(90, days_ago=4, input_mode="text"),  # typed: its own line
        fact(40, days_ago=3, version="0.2.0"),  # another rubric version: its own line
        fact(65, days_ago=2, mode="technical_teach_back"),  # another kind of question
        fact(None, days_ago=0, coverage=0.5),  # overall withheld: counted, not a point
    ]
    lines = progress.series(facts)
    assert len(lines) == 4
    main = lines[0]
    assert (main["question_mode"], main["rubric_version"], main["input_mode"]) == (
        "technical_deep_dive",
        "0.1.0",
        "voice",
    )
    assert [p["final"] for p in main["points"]] == [50, 60, 72]
    assert main["answers"] == 4 and main["withheld"] == 1
    assert main["trend_ready"] and main["needed_for_trend"] == 0
    assert (main["first"], main["latest"], main["change"]) == (50, 72, 22)
    for line in lines[1:]:
        # One answer is never a trend, however good or bad it is.
        assert len(line["points"]) == 1 and not line["trend_ready"] and line["change"] is None
        assert line["needed_for_trend"] == 2 and line["latest"] == line["first"]
    assert progress.series([]) == []


def test_two_points_are_not_a_trend():
    line = progress.series([fact(40, days_ago=2), fact(80, days_ago=1)])[0]
    assert not line["trend_ready"] and line["change"] is None and line["needed_for_trend"] == 1


def test_role_level_keeps_lines_apart_and_a_changed_judge_is_marked_not_hidden():
    facts = [
        fact(50, days_ago=6, role_level="senior", judge="model-a|judge-1", criteria={"depth": 5}),
        fact(58, days_ago=5, role_level="senior", judge="model-a|judge-1", criteria={"depth": 6}),
        fact(None, days_ago=4, role_level="senior", judge="model-b|judge-1"),  # no point, no mark
        fact(70, days_ago=3, role_level="senior", judge="model-b|judge-1", criteria={"depth": 7}),
        fact(74, days_ago=2, role_level="senior", judge="model-b|judge-1", criteria={"depth": 8}),
        fact(90, days_ago=1, role_level="staff", judge="model-b|judge-1", criteria={"depth": 9}),
    ]
    lines = progress.series(facts)
    assert [(line["role_level"], len(line["points"])) for line in lines] == [("senior", 4), ("staff", 1)]
    senior = lines[0]
    # The line is kept across the change of judge, and the first answer after it says so.
    assert [p["judge_changed"] for p in senior["points"]] == [False, False, True, False]
    assert senior["judge_changes"] == 1 and senior["change"] == 24
    assert lines[1]["judge_changes"] == 0 and lines[1]["points"][0]["judge_changed"] is False
    # Criteria and recurring gaps follow the same rule: another level is another group.
    groups = progress.criterion_means(facts)
    assert [(g["role_level"], g["criteria"][0]["count"]) for g in groups] == [("senior", 4), ("staff", 1)]
    assert [g["judge_versions"] for g in groups] == [2, 1]  # the senior averages mix two judges
    assert (
        progress.normal_level("  Senior   Manager ") == "senior manager" and progress.normal_level(None) == ""
    )


def test_the_judge_signature_covers_the_judges_and_ignores_the_coach():
    models = {"domain_judge": "model-a", "articulation_judge": "model-a", "coach": "model-a"}
    versions = {
        "domain_judge": "domain-judge-4",
        "articulation_judge": "articulation-judge-3",
        "coach": "coach-3",
    }
    same = progress.judge_signature(models, versions)
    assert same == "articulation_judge=model-a/articulation-judge-3;domain_judge=model-a/domain-judge-4"
    # A new coach model or new coach instructions change no score, so they are not a change of judge.
    assert progress.judge_signature({**models, "coach": "model-b"}, {**versions, "coach": "coach-4"}) == same
    assert progress.judge_signature({**models, "domain_judge": "model-b"}, versions) != same
    assert (
        progress.judge_signature(models, {**versions, "articulation_judge": "articulation-judge-4"}) != same
    )
    assert progress.judge_signature(None, None) == ""  # a report from before this was recorded


def test_a_goal_follows_the_latest_score_and_an_area_needs_every_topic():
    facts = [
        fact(82, days_ago=5, topic="de_cdc"),
        fact(64, days_ago=1, topic="de_cdc"),  # a good answer long ago does not keep it reached
        fact(75, days_ago=2, topic="ai_rag"),
        fact(None, days_ago=1, topic="ai_evals"),  # practised, but nothing scored
    ]
    stats = progress.topic_stats(facts)
    one = progress.goal_progress(["de_cdc"], stats)
    assert (one["status"], one["latest_score"], one["target_score"]) == ("in_progress", 64, 70.0)
    assert progress.goal_progress(["ai_rag"], stats)["status"] == "reached"
    assert progress.goal_progress(["ai_evals"], stats) == {
        "status": "in_progress",
        "topics": 1,
        "practiced_topics": 1,
        "reached_topics": 0,
        "latest_score": None,  # not a zero
        "target_score": 70.0,
    }
    area = progress.goal_progress(["ai_rag", "de_cdc", "ai_agents"], stats)
    assert (area["status"], area["topics"], area["practiced_topics"], area["reached_topics"]) == (
        "in_progress",
        3,
        2,
        1,
    )
    assert area["latest_score"] is None  # an area has no single score
    assert progress.goal_progress(["ai_agents"], stats)["status"] == "not_started"
    assert progress.goal_progress([], stats)["status"] == "not_started"  # nothing to measure it on
    assert progress.goal_progress(["ai_rag"], progress.topic_stats([fact(70, topic="ai_rag")]))["status"] == (
        "reached"
    )


def test_criterion_means_keep_versions_and_modes_apart_and_never_count_missing_as_zero():
    facts = [
        fact(60, criteria={"structure": 4, "depth": 8}),
        fact(60, criteria={"structure": 3, "depth": None}),  # depth had no evidence: not a zero
        fact(60, criteria={"structure": 8, "depth": 6}),
        fact(60, criteria={"structure": 2}, input_mode="text"),
    ]
    groups = progress.criterion_means(facts)
    voice = next(g for g in groups if g["input_mode"] == "voice")
    assert [(c["id"], c["mean"], c["count"], c["low_count"], c["enough"]) for c in voice["criteria"]] == [
        ("structure", 5.0, 3, 2, True),
        ("depth", 7.0, 2, 0, False),
    ]
    text = next(g for g in groups if g["input_mode"] == "text")
    assert text["criteria"] == [
        {"id": "structure", "name": "Structure", "mean": 2.0, "count": 1, "low_count": 1, "enough": False}
    ]
    assert voice["judge_versions"] == 1 and text["judge_versions"] == 1
    gaps = progress.recurring_gaps(facts)
    assert [(g["criterion_id"], g["low_count"], g["count"], g["input_mode"]) for g in gaps] == [
        ("structure", 2, 3, "voice")
    ]


def test_topics_report_latest_and_best_without_averaging_across_rubrics():
    facts = [
        fact(80, days_ago=6, topic="de_cdc"),
        fact(55, days_ago=2, topic="de_cdc", rubric="leadership"),
        fact(None, days_ago=1, topic="de_cdc"),
        fact(66, topic=None),
    ]
    stats = progress.topic_stats(facts)
    assert set(stats) == {"de_cdc"}
    row = stats["de_cdc"]
    assert (row["answers"], row["assessed"], row["best"], row["below_ready"]) == (3, 2, 80, 1)
    assert row["latest"]["final"] == 55 and row["latest"]["rubric_id"] == "leadership"
    totals = progress.totals(facts)
    assert (totals["answers"], totals["assessed"], totals["unique_questions"]) == (4, 3, 1)


def test_baseline_is_compared_only_with_later_comparable_answers():
    facts = [
        fact(50, days_ago=10, baseline=True, mode="technical_teach_back"),
        fact(45, days_ago=10, baseline=True, mode="leadership_scenario", rubric="leadership"),
        fact(58, days_ago=6, mode="technical_teach_back"),
        fact(70, days_ago=2, mode="technical_teach_back"),
        fact(95, days_ago=1, mode="technical_teach_back", input_mode="text"),  # typed: not comparable
    ]
    tech, lead = progress.baseline_comparison(facts)
    assert (tech["baseline"], tech["latest"], tech["change"], tech["comparable_since"]) == (50, 70, 20, 2)
    assert (lead["baseline"], lead["latest"], lead["change"], lead["comparable_since"]) == (45, None, None, 0)
    assert tech["judge_changed"] is False and lead["judge_changed"] is False
    # The comparison is still made when the judge changed since the baseline, and it says so.
    later = [*facts, fact(75, days_ago=0, mode="technical_teach_back", judge="another judge")]
    tech = progress.baseline_comparison(later)[0]
    assert (tech["latest"], tech["change"], tech["judge_changed"]) == (75, 25, True)


# --- Daily plan ------------------------------------------------------------------------------------

QUESTIONS = [
    QuestionInfo("imp_a", "impromptu", "exec_briefing", "Executive briefings", "leadership", 2),
    QuestionInfo("imp_b", "impromptu", "lead_strategy", "Strategy", "leadership", 2),
    QuestionInfo("tb_cdc", "technical_teach_back", "de_cdc", "Change data capture", "data_engineering", 3),
    QuestionInfo("tb_rag", "technical_teach_back", "ai_rag", "RAG", "ai_engineering", 3),
    QuestionInfo("tb_indexes", "technical_teach_back", "sd_indexing", "Database indexes", "system_design", 3),
    QuestionInfo("lead_deleg", "leadership_scenario", "lead_delegation", "Delegation", "leadership", 3),
    QuestionInfo("lead_budget", "leadership_scenario", "lead_budget", "Budget", "leadership", 3),
    QuestionInfo("beh_conflict", "behavioral_interview", "beh_conflict", "Conflict", "behavioral", 3),
    QuestionInfo("beh_failure", "behavioral_interview", "beh_failure", "Failure", "behavioral", 3),
]


def plan(facts, **kw):
    args = {"today": TODAY, "minutes": 45, "questions": QUESTIONS, "goals": [], "baseline_done": True}
    return planner.build_plan(facts=facts, **{**args, **kw})


def by_block(items):
    return {i["block"]: i for i in items}


def test_with_nothing_real_the_plan_is_the_baseline_and_nothing_is_invented():
    items, notes = plan([], baseline_done=False)
    assert [i["block"] for i in items] == ["baseline"] and notes == []
    assert items[0]["evidence"] == {"answers": 0, "scored_answers": 0, "latest_score": None}
    assert items[0]["confidence"] == "none" and "no real results" in items[0]["reason"]
    # Baseline done but nothing real scored (mock mode): the default mix, every topic new, said plainly.
    items, notes = plan([])
    assert [i["block"] for i in items] == ["impromptu", "technical", "leadership", "interview"]
    assert all(i["new_topic"] and i["confidence"] == "none" for i in items)
    assert all("have not practiced" in i["reason"] for i in items)
    assert any("No real results yet" in n for n in notes) and any("no repetition drill" in n for n in notes)


def test_minutes_follow_the_mix_and_always_add_up():
    assert planner.block_minutes(45) == {
        "impromptu": 5,
        "technical": 15,
        "leadership": 10,
        "interview": 10,
        "corrective": 5,
    }
    for total in (15, 20, 30, 45, 60, 90, 120):
        shares = planner.block_minutes(total)
        assert sum(shares.values()) == total and min(shares.values()) >= 2
    assert sum(planner.block_minutes(5).values()) == 15 and sum(planner.block_minutes(500).values()) == 120
    items, _ = plan([])  # no drill today: its minutes go to the technical block
    assert sum(i["minutes"] for i in items) == 45 and by_block(items)["technical"]["minutes"] == 20


def test_the_weakest_topic_is_chosen_and_the_reason_states_the_evidence():
    facts = [
        fact(85, days_ago=2, mode="technical_teach_back", question="tb_cdc", topic="de_cdc"),
        fact(48, days_ago=2, mode="technical_teach_back", question="tb_rag", topic="ai_rag"),
        fact(52, days_ago=1, mode="technical_teach_back", question="tb_rag", topic="ai_rag"),
        fact(75, days_ago=1, mode="leadership_scenario", question="lead_deleg", topic="lead_delegation"),
        fact(75, days_ago=1, mode="behavioral_interview", question="beh_conflict", topic="beh_conflict"),
        fact(75, days_ago=1, mode="impromptu", question="imp_a", topic="exec_briefing"),
    ]
    items, _ = plan(facts)
    blocks = by_block(items)
    tech = blocks["technical"]
    assert tech["question_id"] == "tb_rag" and tech["purpose"] == "weakness"
    assert tech["evidence"] == {"answers": 2, "scored_answers": 2, "latest_score": 52}
    assert tech["confidence"] == "low"
    assert "latest score on RAG is 52, from 2 scored answers" in tech["reason"]
    assert "2 of them were below 70" in tech["reason"] and "early signal" in tech["reason"]
    # The lowest recent answer comes back as the repetition drill, on a question not already planned.
    drill = blocks["corrective"]
    assert drill["purpose"] == "weakness" and drill["minutes"] == 5
    assert drill["question_id"] not in {i["question_id"] for i in items if i is not drill}
    assert "lowest recent score" in drill["reason"]
    assert len({i["question_id"] for i in items}) == len(items)


def test_a_goal_raises_a_topic_and_new_topics_are_capped():
    facts = [
        fact(72, days_ago=1, mode="technical_teach_back", question="tb_cdc", topic="de_cdc"),
        fact(72, days_ago=1, mode="leadership_scenario", question="lead_deleg", topic="lead_delegation"),
        fact(72, days_ago=1, mode="behavioral_interview", question="beh_conflict", topic="beh_conflict"),
        fact(72, days_ago=1, mode="impromptu", question="imp_a", topic="exec_briefing"),
    ]
    plain, _ = plan(facts)
    # Unpracticed topics are attractive, but only two new ones fit in one plan.
    assert sum(i["new_topic"] for i in plain) == planner.MAX_NEW_TOPICS
    assert [i["new_topic"] for i in plain[:4]] == [True, True, False, False]
    goal = [GoalInfo(kind="topic", ref="sd_indexing", priority=5)]
    with_goal, _ = plan(facts, goals=goal)
    tech = by_block(with_goal)["technical"]
    assert tech["question_id"] == "tb_indexes" and tech["purpose"] == "goal"
    assert "You set a goal on this (priority 5)" in tech["reason"]
    area = [GoalInfo(kind="domain", ref="ai_engineering", priority=5)]
    assert by_block(plan(facts, goals=area)[0])["technical"]["question_id"] == "tb_rag"
    # An open gap in the interview plan pulls the interview block toward it.
    gap, _ = plan(facts, gap_topics=["beh_failure"])
    assert by_block(gap)["interview"]["question_id"] == "beh_failure"
    assert "open gap in your latest interview plan" in by_block(gap)["interview"]["reason"]


def test_spaced_review_brings_back_an_old_question_and_today_is_not_repeated():
    facts = [
        fact(64, days_ago=6, mode="leadership_scenario", question="lead_budget", topic="lead_budget"),
        fact(90, days_ago=0, mode="technical_teach_back", question="tb_cdc", topic="de_cdc"),
        fact(90, days_ago=0, mode="technical_teach_back", question="tb_rag", topic="ai_rag"),
    ]
    items, _ = plan(facts)
    blocks = by_block(items)
    review = blocks["leadership"]
    assert review["question_id"] == "lead_budget" and review["purpose"] == "spaced_review"
    assert "6 days ago" in review["reason"] and "score of 64" in review["reason"]
    # Both other teach-back questions were answered today, so the third is offered.
    assert blocks["technical"]["question_id"] == "tb_indexes"
    assert "corrective" not in blocks  # the only answer under 80 is already in the plan as the review


def test_priorities_are_only_real_scored_topics_below_ready():
    names = {"de_cdc": "Change data capture", "ai_rag": "RAG"}
    assert planner.priorities([], names) == []
    facts = [
        fact(48, topic="ai_rag"),
        fact(88, topic="de_cdc"),
        fact(None, topic="lead_budget"),
    ]
    assert planner.priorities(facts, names) == [
        {
            "topic_id": "ai_rag",
            "topic_name": "RAG",
            "latest_score": 48,
            "scored_answers": 1,
            "confidence": "low",
        }
    ]
