"""The personal delivery baseline: pure rules (milestone 2b, spec 5.3)."""

from app.domain import delivery


def run(**values):
    return {k: {"value": v, "unit": "x"} for k, v in values.items()}


def test_no_usual_until_three_earlier_answers_have_the_measure():
    two = [run(gross_wpm=150.0, pitch_range=4.0), run(gross_wpm=160.0, pitch_range=5.0)]
    assert delivery.usual(two) == {}
    assert delivery.usual([]) == {}
    three = [*two, run(gross_wpm=140.0, pitch_range=None)]  # pitch missing once: still only two
    assert delivery.usual(three) == {"gross_wpm": {"median": 150.0, "count": 3}}


def test_the_usual_is_a_median_and_a_missing_measure_is_never_a_zero():
    history = [
        run(gross_wpm=150.0, pause_ratio=0.1, filler_rate=None),
        run(gross_wpm=210.0, pause_ratio=0.3, filler_rate=None),  # one fast answer does not move it
        run(gross_wpm=148.0, pause_ratio=0.2, filler_rate=None),
        {"gross_wpm": {"value": True}, "pause_ratio": {"value": "n/a"}},  # not numbers: skipped
        {},
    ]
    assert delivery.usual(history) == {
        "gross_wpm": {"median": 150.0, "count": 3},
        "pause_ratio": {"median": 0.2, "count": 3},
    }


def test_only_the_most_recent_answers_count_and_loudness_has_no_usual():
    # Newest first: twenty recent answers at 150, then older ones at 90 that no longer count.
    history = [run(gross_wpm=150.0, energy_range=30.0)] * delivery.MAX_HISTORY + [run(gross_wpm=90.0)] * 30
    assert delivery.usual(history) == {"gross_wpm": {"median": 150.0, "count": delivery.MAX_HISTORY}}
    assert "energy_range" not in delivery.USUAL_METRICS and "pitch_range" in delivery.USUAL_METRICS
