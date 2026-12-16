"""Articulation trainer rules (ADR 0011): word counts, round windows, focus choice and checks."""

from __future__ import annotations

import pytest

from app.domain import drill as rules
from app.domain import wording
from app.drill_prompts import prompt_deck

# --- Word choice --------------------------------------------------------------------------


def test_weak_words_are_counted_once_each_longest_phrase_first():
    w = wording.analyze("To be honest, I think it is kind of basically fine. I mean it just works, honestly.")
    assert w.hedges == {"i think": 1, "kind of": 1}
    assert w.empty_words == {"basically": 1, "honestly": 1, "i mean": 1, "just": 1, "to be honest": 1}
    assert w.weak_word_count == 7
    assert w.word_count == 17 and w.weak_words_per_100 == pytest.approx(41.2)


def test_words_inside_other_words_are_not_weak_words():
    w = wording.analyze("Justice is really a justification. Maybelline is a brand.")
    assert w.empty_words == {"really": 1} and w.hedges == {}


def test_repeated_openers_and_long_sentences():
    long = " ".join(["word"] * 40)
    text = f"So we start. So we continue. So we finish. And then {long}."
    w = wording.analyze(text)
    assert w.repeated_openers == {"so": 3}
    assert w.top_opener_count == 3
    assert w.longest_sentence_words == 42 and w.long_sentences == 1 and w.sentence_count == 4


def test_empty_text_has_no_rate_rather_than_zero():
    w = wording.analyze("")
    assert w.word_count == 0 and w.weak_words_per_100 is None and w.longest_sentence_words is None


# --- Prompts and structures -----------------------------------------------------------------


def test_prompt_deck_loads_and_picks_within_a_category():
    deck = prompt_deck()
    assert len(deck.prompts) >= 36 and set(deck.categories) >= {"opinion", "explain", "story"}
    for _ in range(10):
        p = deck.pick("story", exclude="story-01")
        assert p.category == "story" and p.id != "story-01"


def test_framework_objectives_name_each_step_in_order():
    objectives = rules.framework_objectives("prep")
    assert objectives[-1].startswith("Follow the structure the speaker chose, in order: point (")
    assert "reason" in objectives[-1] and "example" in objectives[-1]
    assert rules.framework_objectives("free")[-1] == "Use a simple shape the listener can follow."


@pytest.mark.parametrize(
    ("first", "ladder", "expected"),
    [
        (60, "steady", [60, 60, 60]),
        (60, "compress", [60, 45, 35]),
        (30, "compress", [30, 20, 20]),
        (120, "compress", [120, 90, 70]),
    ],
)
def test_round_windows(first, ladder, expected):
    assert rules.round_windows(first, 3, ladder) == expected


def test_an_added_round_keeps_the_last_window():
    assert rules.window_for([60, 45, 35], 5) == 35


# --- Focus ----------------------------------------------------------------------------------


def facts(number=1, **kw):
    base = dict(
        number=number,
        window_s=60,
        input_mode="voice",
        is_fixture=False,
        rubric="impromptu@0.1.0",
        criteria={"relevance": 8, "position": 8, "structure": 8, "support": 7, "concision": 8},
        metrics={"response_duration": 55.0, "gross_wpm": 140.0, "filler_count": 1.0, "repetitions": 0.0},
        wording={"weak_word_count": 1, "longest_sentence_words": 18, "top_opener_count": 0},
    )
    base.update(kw)
    return rules.RoundFacts(**base)


def test_running_over_time_comes_first():
    s = rules.suggest(facts(metrics={"response_duration": 80.0, "gross_wpm": 200.0, "filler_count": 9.0}))
    assert (
        s[0].recommended and s[0].focus.id == "time" and s[0].reason == "Round 1 took 1:20 for a 1:00 window."
    )
    flagged = [x.focus.id for x in s if x.reason]
    assert flagged == ["time", "fillers", "pace"]


def test_a_weak_point_comes_before_habits():
    s = rules.suggest(facts(criteria={"position": 4, "structure": 8}, metrics={"filler_count": 6.0}))
    assert [x.focus.id for x in s if x.reason] == ["position", "fillers"]


def test_with_nothing_flagged_the_lowest_criterion_is_recommended():
    s = rules.suggest(facts())
    assert s[0].focus.id == "support" and s[0].reason == "Your lowest criterion in round 1 (7 of 10)."
    assert sum(1 for x in s if x.recommended) == 1


def test_a_typed_round_never_suggests_a_voice_focus():
    s = rules.suggest(facts(input_mode="text", metrics={}))
    ids = {x.focus.id for x in s}
    assert not ids & {"time", "fillers", "pace", "repetition"}
    assert "weak_words" in ids


def test_nothing_measured_suggests_nothing():
    assert rules.suggest(facts(input_mode="text", criteria={}, metrics={}, wording={})) == []
    assert rules.suggest(None) == []


def test_fewer_fillers_meets_the_focus():
    r = rules.check("fillers", facts(metrics={"filler_count": 5.0}), facts(2, metrics={"filler_count": 2.0}))
    assert (r.status, r.before, r.after) == ("met", 5.0, 2.0) and r.detail == "5 then 2 fillers."
    r = rules.check("fillers", facts(metrics={"filler_count": 2.0}), facts(2, metrics={"filler_count": 3.0}))
    assert r.status == "not_met"


def test_time_is_judged_against_the_rounds_own_window():
    r = rules.check("time", facts(), facts(2, window_s=45, metrics={"response_duration": 50.0}))
    assert r.status == "met"
    r = rules.check("time", facts(), facts(2, window_s=45, metrics={"response_duration": 60.0}))
    assert r.status == "not_met" and r.detail == "1:00 for a 0:45 window."
    r = rules.check("time", facts(), facts(2, window_s=45, metrics={"response_duration": 10.0}))
    assert r.status == "not_met" and "short" in r.detail


def test_pace_closer_to_the_window_is_improved_not_met():
    r = rules.check("pace", facts(metrics={"gross_wpm": 200.0}), facts(2, metrics={"gross_wpm": 175.0}))
    assert r.status == "improved"
    r = rules.check("pace", facts(metrics={"gross_wpm": 200.0}), facts(2, metrics={"gross_wpm": 150.0}))
    assert r.status == "met"


def test_criterion_must_rise_unless_already_strong():
    assert (
        rules.check("structure", facts(criteria={"structure": 5}), facts(2, criteria={"structure": 7})).status
        == "met"
    )
    assert (
        rules.check("structure", facts(criteria={"structure": 6}), facts(2, criteria={"structure": 6})).status
        == "not_met"
    )
    assert (
        rules.check("structure", facts(criteria={"structure": 9}), facts(2, criteria={"structure": 9})).status
        == "met"
    )


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"is_fixture": True}, "One round has sample results and the other real ones."),
        ({"input_mode": "text"}, "One round was spoken and the other typed."),
        ({"rubric": "impromptu@0.2.0"}, "The rounds were judged with different rubric versions."),
    ],
)
def test_rounds_that_cannot_be_compared_are_unknown(change, reason):
    r = rules.check("weak_words", facts(), facts(2, **change))
    assert r.status == "unknown" and r.detail == reason and r.before is None


def test_a_missing_measure_is_unknown_not_zero():
    r = rules.check("fillers", facts(metrics={"filler_count": None}), facts(2, metrics={"filler_count": 0.0}))
    assert r.status == "unknown" and r.before is None
