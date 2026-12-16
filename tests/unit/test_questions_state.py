import pytest

from app.domain import state
from app.questions import load_questions
from app.rubrics.registry import load_rubrics
from app.services.practice import pick_question, segment_text
from app.settings import REPO_ROOT


def test_seed_questions_are_valid_and_reference_real_rubrics():
    questions = load_questions()
    rubrics = {r.id for r in load_rubrics(REPO_ROOT / "config" / "rubrics.json")}
    assert len(questions) >= 22
    for q in questions:
        assert q.rubric_id in rubrics
        assert q.status == "draft"  # the owner reviews keys before they can cap a score
        assert len(q.answer_key.key_points) >= 3
        if q.mode == "technical_deep_dive":  # opinion and story questions have no false claims to list
            assert q.answer_key.common_errors
        key = q.answer_key
        entries = [*key.key_points, *key.acceptable_alternatives, *key.common_errors]
        assert len(key.ids()) == len(entries)  # ids are unique within a key
        assert key.error_refs() == {e.id for e in (*key.key_points, *key.common_errors)}


def test_pick_question_respects_mode_topic_difficulty_and_used():
    tech = "technical_deep_dive"
    first = pick_question(tech, used=set(), topic="Distributed systems")
    assert first.topic == "Distributed systems" and first.mode == tech
    assert pick_question(tech, used={first.id}, topic="Distributed systems").id != first.id  # other topics
    assert pick_question(tech, used=set(), difficulty=4).difficulty == 4
    assert pick_question(tech, used=set(), question_id="nope") is None
    assert pick_question("impromptu", used=set()).rubric_id == "impromptu"
    assert pick_question("impromptu", used=set(), question_id=first.id) is None  # wrong mode
    assert pick_question("no_such_mode", used=set()) is None


def test_every_mode_draws_from_questions_that_exist():
    from collections import Counter

    from app.modes import MODES

    pools = Counter(q.mode for q in load_questions())
    for mode in MODES.values():
        for pool, needed in Counter(mode.plan).items():
            assert pools[pool] >= needed, (mode.id, pool)
        assert mode.default_minutes > 0 and mode.persona_label
    assert MODES["mock_interview"].delayed_feedback and not MODES["mock_interview"].feedback_choice


def test_segment_text_splits_sentences_and_lines():
    segs = segment_text("First point. Second point!\nThird line without stop")
    assert [s.text for s in segs] == ["First point.", "Second point!", "Third line without stop"]
    assert [s.id for s in segs] == ["seg-0", "seg-1", "seg-2"] and segs[0].start_ms is None


def test_state_machines():
    assert state.check("attempt", "UPLOADED", "PROCESSING") == "PROCESSING"
    assert state.can("attempt", "EVALUATED", "EVALUATING")
    with pytest.raises(state.InvalidTransition):
        state.check("attempt", "FAILED", "EVALUATING")
    with pytest.raises(state.InvalidTransition):
        state.check("attempt", "UPLOADED", "EVALUATED")
    with pytest.raises(state.InvalidTransition):
        state.check("session", "COMPLETED", "ACTIVE")
    assert not state.can("turn", "QUESTION_READY", "EVALUATED")
    assert state.check("session", "ACTIVE", "PAUSED") == "PAUSED"
    assert state.check("session", "PAUSED", "COMPLETED") == "COMPLETED"
    assert state.can("turn", "QUESTION_READY", "SKIPPED") and not state.can("turn", "EVALUATED", "SKIPPED")
    assert not state.can("turn", "SKIPPED", "ANSWERED")
