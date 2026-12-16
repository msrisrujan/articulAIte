"""The articulation trainer's rules (ADR 0011). Pure functions, no I/O.

A drill is one prompt answered several times in a row. Each round after the first has one
focus: a single thing to change, chosen here from the previous round's stored results.
Whether the focus was met is also decided here, by comparing two rounds' stored numbers.
No model chooses a focus, sets a target or decides whether it was met.

A focus is checked against the round before it only when the two rounds can be compared:
the same input mode, the same rubric version, and never sample (``is_fixture``) results
against real ones. Otherwise the check is ``unknown`` with a reason, never a guess.
The thresholds below are coaching heuristics for review, not validated norms.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

# --- Answer structures ------------------------------------------------------------------


@dataclass(frozen=True)
class Framework:
    id: str
    name: str
    best_for: str
    steps: tuple[tuple[str, str], ...]  # (label, what goes there)


FRAMEWORKS: dict[str, Framework] = {
    f.id: f
    for f in (
        Framework("free", "No set structure", "Finding your own shape first.", ()),
        Framework(
            "prep",
            "Point, reason, example, point",
            "Opinions and quick answers.",
            (
                ("Point", "Your answer in one sentence."),
                ("Reason", "The main reason it is true."),
                ("Example", "One concrete example or number."),
                ("Point", "Say the answer again, sharper."),
            ),
        ),
        Framework(
            "bluf",
            "Bottom line first",
            "Updates, briefings and asks.",
            (
                ("Bottom line", "The conclusion or decision, first."),
                ("Support", "Two or three facts behind it."),
                ("Next step", "What you need or what happens next."),
            ),
        ),
        Framework(
            "star",
            "Situation, task, action, result",
            "Stories about something you did.",
            (
                ("Situation", "Where and when, in one or two sentences."),
                ("Task", "What you had to achieve."),
                ("Action", "What you did, in the first person."),
                ("Result", "What changed, with a number if you have one."),
            ),
        ),
        Framework(
            "what_so_what",
            "What, so what, now what",
            "Explaining an idea or an event.",
            (
                ("What", "What it is or what happened."),
                ("So what", "Why it matters to this listener."),
                ("Now what", "What to do about it."),
            ),
        ),
        Framework(
            "problem_solution",
            "Problem, solution, benefit",
            "Persuading someone.",
            (
                ("Problem", "The problem, in the listener's terms."),
                ("Solution", "What you propose."),
                ("Benefit", "What they get, and the cost of doing nothing."),
            ),
        ),
        Framework(
            "past_present_future",
            "Past, present, future",
            "Introductions and change stories.",
            (
                ("Past", "Where it started."),
                ("Present", "Where it is now."),
                ("Future", "Where it goes next."),
            ),
        ),
    )
}


def framework_objectives(framework_id: str) -> list[str]:
    """What the judges are told this answer should do. App-chosen text only."""
    f = FRAMEWORKS[framework_id]
    out = ["Answer the prompt directly and early.", "Take one clear position or main point and stay with it."]
    if f.steps:
        shape = ", then ".join(f"{label.lower()} ({hint.rstrip('.').lower()})" for label, hint in f.steps)
        out.append(f"Follow the structure the speaker chose, in order: {shape}.")
    else:
        out.append("Use a simple shape the listener can follow.")
    return out


# --- Round lengths ----------------------------------------------------------------------

LADDERS = {
    "steady": "Same time every round",
    "compress": "Less time each round",
}
WINDOWS = (30, 45, 60, 90, 120)
MIN_ROUNDS, MAX_ROUNDS, MAX_EXTRA_ROUNDS = 2, 6, 8
MIN_WINDOW = 20
COMPRESS_FACTOR = 0.75


def round_windows(first_seconds: int, rounds: int, ladder: str) -> list[int]:
    """Seconds for each round. "compress" takes about a quarter off each time, in steps of
    5 seconds and never under ``MIN_WINDOW``: saying the same thing in less time is the
    classic way to make an answer tighter."""
    out = [first_seconds]
    for _ in range(rounds - 1):
        prev = out[-1]
        if ladder == "compress":
            nxt = max(MIN_WINDOW, int(5 * round(prev * COMPRESS_FACTOR / 5)))
        else:
            nxt = prev
        out.append(nxt)
    return out


def window_for(windows: list[int], number: int) -> int:
    """A round past the plan (one the speaker added) keeps the last round's time."""
    return windows[min(number, len(windows)) - 1]


# --- Round facts ------------------------------------------------------------------------


@dataclass(frozen=True)
class RoundFacts:
    """What was stored for one judged round. ``None`` means not available, never zero."""

    number: int
    window_s: int
    input_mode: str  # voice | text
    is_fixture: bool
    rubric: str  # "id@version", what the round was judged with
    final: float | None = None
    criteria: dict[str, int | None] = field(default_factory=dict)  # 0..10
    metrics: dict[str, float | None] = field(default_factory=dict)
    wording: dict[str, Any] = field(default_factory=dict)


def comparable(a: RoundFacts, b: RoundFacts) -> str | None:
    """None when two rounds can be compared, else the reason they cannot."""
    if a.is_fixture != b.is_fixture:
        return "One round has sample results and the other real ones."
    if a.input_mode != b.input_mode:
        return "One round was spoken and the other typed."
    if a.rubric != b.rubric:
        return "The rounds were judged with different rubric versions."
    return None


# --- Focus ------------------------------------------------------------------------------

Measure = Literal["metric", "wording", "criterion", "time"]


@dataclass(frozen=True)
class Focus:
    id: str
    label: str
    instruction: str
    measure: Measure
    key: str  # metric id, wording key or criterion id
    unit: str = ""
    voice_only: bool = False


FOCI: dict[str, Focus] = {
    f.id: f
    for f in (
        Focus(
            "time",
            "Land inside the time",
            "Say less, not faster: drop one point and finish before the time is up.",
            "time",
            "response_duration",
            "s",
            voice_only=True,
        ),
        Focus(
            "position",
            "Lead with your point",
            "Say your answer in the first sentence, then support it.",
            "criterion",
            "position",
        ),
        Focus(
            "relevance",
            "Answer the actual prompt",
            "Repeat the prompt to yourself, then answer exactly that, early.",
            "criterion",
            "relevance",
        ),
        Focus(
            "structure",
            "Follow a clear shape",
            "Use the structure on screen, one step at a time, and signpost each step.",
            "criterion",
            "structure",
        ),
        Focus(
            "fillers",
            "Pause instead of filling",
            "When you need a moment, close your mouth and pause. Silence sounds confident.",
            "metric",
            "filler_count",
            "fillers",
            voice_only=True,
        ),
        Focus(
            "weak_words",
            "Commit to your words",
            "Drop softeners like “kind of” and “basically”. Say it plainly.",
            "wording",
            "weak_word_count",
            "weak words",
        ),
        Focus(
            "concision",
            "Cut to the essentials",
            "Keep only what supports your point. One example, not three.",
            "criterion",
            "concision",
        ),
        Focus(
            "sentences",
            "Shorter sentences",
            "One idea per sentence. Stop, breathe, start the next one.",
            "wording",
            "longest_sentence_words",
            "words",
        ),
        Focus(
            "pace",
            "Steady the pace",
            "Aim for an easy conversational speed with room to breathe.",
            "metric",
            "gross_wpm",
            "words per minute",
            voice_only=True,
        ),
        Focus(
            "openers",
            "Vary how sentences start",
            "Start sentences with the point, not with “so” or “and”.",
            "wording",
            "top_opener_count",
            "sentences",
        ),
        Focus(
            "repetition",
            "Say it once",
            "Trust the listener heard you: no restarts or repeated phrases.",
            "metric",
            "repetitions",
            "repeats",
            voice_only=True,
        ),
        Focus(
            "support",
            "Back it up",
            "Add one specific example, number or fact.",
            "criterion",
            "support",
        ),
    )
}

# Coaching heuristics (draft, ADR 0011). Pace window as in spec 5.3.
OVER_TIME = 1.15  # more than this share of the window is "over time"
UNDER_TIME = 0.5  # less than this share is "too short" for the time check
PACE_LOW, PACE_HIGH = 120.0, 160.0
CRITERION_LOW = 6  # a criterion score at or under this is worth a round's focus
STRONG = 8  # at or over this, "keep it there" counts as met
FILLERS_MANY = 4
WEAK_WORDS_MANY = 4
LONG_SENTENCE = 35
OPENER_MANY = 3
REPEATS_MANY = 3


def _value(focus: Focus, r: RoundFacts) -> float | None:
    if focus.voice_only and r.input_mode != "voice":
        return None
    v: Any
    if focus.measure == "criterion":
        v = r.criteria.get(focus.key)
    elif focus.measure == "wording":
        v = r.wording.get(focus.key)
    else:
        v = r.metrics.get(focus.key)
    if isinstance(v, bool) or not isinstance(v, int | float):
        return None
    return float(v)


def available(focus: Focus, r: RoundFacts) -> bool:
    return _value(focus, r) is not None


@dataclass(frozen=True)
class Suggestion:
    focus: Focus
    reason: str | None  # why this round, or None when it is only an option
    recommended: bool = False


def _clock(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60}:{s % 60:02d}"


def _trigger(focus: Focus, r: RoundFacts, v: float) -> str | None:
    n = r.number
    if focus.id == "time" and v > r.window_s * OVER_TIME:
        return f"Round {n} took {_clock(v)} for a {_clock(r.window_s)} window."
    if focus.measure == "criterion" and v <= CRITERION_LOW:
        return f"“{focus.label}” was the weak spot in round {n} ({int(v)} of 10)."
    if focus.id == "fillers" and v >= FILLERS_MANY:
        return f"Round {n} had {int(v)} fillers."
    if focus.id == "weak_words" and v >= WEAK_WORDS_MANY:
        return f"Round {n} had {int(v)} weak words."
    if focus.id == "sentences" and v >= LONG_SENTENCE:
        return f"The longest sentence in round {n} ran to {int(v)} words."
    if focus.id == "pace" and not PACE_LOW <= v <= PACE_HIGH:
        return (
            f"Round {n} was {int(v)} words per minute; {int(PACE_LOW)} to {int(PACE_HIGH)} is easy to follow."
        )
    if focus.id == "openers" and v >= OPENER_MANY:
        return f"{int(v)} sentences in round {n} started the same way."
    if focus.id == "repetition" and v >= REPEATS_MANY:
        return f"Round {n} repeated itself {int(v)} times."
    return None


def suggest(last: RoundFacts | None) -> list[Suggestion]:
    """Foci for the next round, the recommended one first.

    Order is the priority: running over time first (it changes everything else), then
    whether the answer lands at all (point, relevance, shape), then the habits that blur
    it (fillers, weak words), then polish. With nothing flagged, the lowest scored
    criterion is recommended. Foci that cannot be measured for this round are left out.
    """
    if last is None:
        return []
    usable = [f for f in FOCI.values() if available(f, last)]
    flagged: list[Suggestion] = []
    rest: list[Suggestion] = []
    for f in usable:
        reason = _trigger(f, last, _value(f, last) or 0.0)
        (flagged if reason else rest).append(Suggestion(f, reason))
    if not flagged:
        scored = [s for s in rest if s.focus.measure == "criterion"]
        if scored:
            low = min(scored, key=lambda s: _value(s.focus, last) or 0.0)
            v = int(_value(low.focus, last) or 0)
            rest.remove(low)
            flagged.append(
                Suggestion(low.focus, f"Your lowest criterion in round {last.number} ({v} of 10).")
            )
    ordered = flagged + rest
    if not ordered:
        return []
    return [Suggestion(ordered[0].focus, ordered[0].reason, True), *ordered[1:]]


def _pace_gap(v: float) -> float:
    return max(PACE_LOW - v, v - PACE_HIGH, 0.0)


# --- Did the focus work? ----------------------------------------------------------------

Status = Literal["met", "improved", "not_met", "unknown"]


@dataclass(frozen=True)
class FocusResult:
    status: Status
    before: float | None
    after: float | None
    detail: str


def check(focus_id: str, prev: RoundFacts, cur: RoundFacts) -> FocusResult:
    """Whether round ``cur`` did what its focus asked, compared with ``prev``."""
    focus = FOCI[focus_id]
    after = _value(focus, cur)
    if focus.id == "time":
        if after is None:
            return FocusResult("unknown", None, None, "No recording length for this round.")
        before = _value(focus, prev)
        if UNDER_TIME * cur.window_s <= after <= cur.window_s * OVER_TIME:
            return FocusResult("met", before, after, f"{_clock(after)} for a {_clock(cur.window_s)} window.")
        if after > cur.window_s * OVER_TIME:
            return FocusResult(
                "not_met", before, after, f"{_clock(after)} for a {_clock(cur.window_s)} window."
            )
        return FocusResult(
            "not_met", before, after, f"{_clock(after)} is short for a {_clock(cur.window_s)} window."
        )
    why = comparable(prev, cur)
    if why:
        return FocusResult("unknown", None, after, why)
    before = _value(focus, prev)
    if before is None or after is None:
        return FocusResult("unknown", before, after, "Not measured in both rounds.")
    if focus.id == "pace":
        inside = PACE_LOW <= after <= PACE_HIGH
        if inside:
            return FocusResult("met", before, after, f"{int(after)} words per minute.")
        status: Status = "improved" if _pace_gap(after) < _pace_gap(before) else "not_met"
        return FocusResult(status, before, after, f"{int(before)} then {int(after)} words per minute.")
    if focus.measure == "criterion":
        if after > before or (after >= STRONG and after >= before):
            return FocusResult("met", before, after, f"{int(before)} then {int(after)} of 10.")
        return FocusResult("not_met", before, after, f"{int(before)} then {int(after)} of 10.")
    # Counts where fewer is better.
    if after < before or after == 0:
        return FocusResult("met", before, after, f"{int(before)} then {int(after)} {focus.unit}.")
    return FocusResult("not_met", before, after, f"{int(before)} then {int(after)} {focus.unit}.")
