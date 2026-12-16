"""Job description mapping, interview blueprint and competency coverage (spec 4, 9, 15). Pure.

A pasted job description is mapped onto the topic taxonomy. Every competency carries a
requirement quoted verbatim from the job description, so the plan never claims the role
asks for something the text does not say. Which questions are asked, who asks them and
what counts as covered are all decided here, in application code.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from app.personas import persona_for_domain
from app.questions import SeedQuestion
from app.taxonomy import Taxonomy

MAX_COMPETENCIES = 12
MAX_REQUIREMENT_CHARS = 300
MAX_GENERATED_SLOTS = 2
READY_SCORE = 70.0  # below this a scored competency is reported as a gap
# Impromptu prompts are timed opinion drills, not interview questions.
INTERVIEW_QUESTION_MODES = frozenset(
    {
        "technical_deep_dive",
        "technical_teach_back",
        "system_design_defense",
        "leadership_scenario",
        "behavioral_interview",
        "executive_briefing",
    }
)
_KIND_ORDER = {"behavioral": 0, "technical": 1, "leadership": 2}
_GENERATED_RUBRIC = {"technical": "technical", "leadership": "leadership", "behavioral": "behavioral"}
_BULLET = re.compile(r"^\s*(?:[-*•·]+|\(?\d{1,2}[.)])\s*")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Competency:
    topic_id: str
    name: str
    domain_id: str
    domain_name: str
    kind: str  # technical | leadership | behavioral
    importance: int  # 3 central, 2 clearly required, 1 mentioned
    requirement: str  # copied verbatim from the job description
    source: str  # keywords | model

    def as_json(self) -> dict[str, Any]:
        return asdict(self)


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def quote_in_text(quote: str, text: str) -> bool:
    """True when ``quote`` appears in ``text`` word for word (case and spacing aside)."""
    q = _squash(quote)
    return len(q) >= 3 and q in _squash(text)


def jd_sentences(text: str) -> list[str]:
    """Lines and sentences of a job description, each still a verbatim piece of it."""
    out: list[str] = []
    for line in text.splitlines():
        line = _BULLET.sub("", line).strip()
        for part in _SENTENCE_END.split(line):
            part = part.strip()
            if len(part) >= 8:
                out.append(part)
    return out


def _clip(sentence: str) -> str:
    if len(sentence) <= MAX_REQUIREMENT_CHARS:
        return sentence
    cut = sentence[:MAX_REQUIREMENT_CHARS]
    return cut[: cut.rfind(" ")] if " " in cut else cut


def _keyword_pattern(keyword: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z0-9])" + re.escape(keyword.lower()) + r"(?:e?s)?(?![a-z0-9])")


def _competency(
    taxonomy: Taxonomy, topic_id: str, importance: int, requirement: str, source: str
) -> Competency:
    topic, domain = taxonomy.topic(topic_id), taxonomy.domain_of(topic_id)
    assert topic is not None and domain is not None
    return Competency(
        topic_id=topic.id,
        name=topic.name,
        domain_id=domain.id,
        domain_name=domain.name,
        kind=domain.kind,
        importance=importance,
        requirement=requirement,
        source=source,
    )


def map_keywords(text: str, taxonomy: Taxonomy, limit: int = MAX_COMPETENCIES) -> list[Competency]:
    """Deterministic mapping: a topic is a competency when the job description uses one
    of its keywords. The requirement is the sentence that uses the most of them."""
    sentences = jd_sentences(text)
    lowered = [s.lower() for s in sentences]
    found: list[tuple[int, int, int, Competency]] = []
    for position, (topic, _domain) in enumerate((t, d) for d in taxonomy.domains for t in d.topics):
        patterns = [_keyword_pattern(k) for k in topic.keywords]
        per_sentence = [sum(1 for p in patterns if p.search(s)) for s in lowered]
        matched_sentences = sum(1 for n in per_sentence if n)
        if not matched_sentences:
            continue
        distinct = sum(1 for p in patterns if any(p.search(s) for s in lowered))
        strength = max(matched_sentences, distinct)
        importance = 3 if strength >= 3 else 2 if strength == 2 else 1
        best = max(range(len(sentences)), key=lambda i: (per_sentence[i], -i))
        found.append(
            (
                -importance,
                -(matched_sentences + distinct),
                position,
                _competency(taxonomy, topic.id, importance, _clip(sentences[best]), "keywords"),
            )
        )
    ranked = [c for *_, c in sorted(found, key=lambda f: f[:3])]
    return _balanced(ranked, limit)


def _balanced(ranked: list[Competency], limit: int) -> list[Competency]:
    """The top ``limit`` competencies, without letting one kind crowd out the others: a
    long technical list must not push every leadership and behavioral requirement off."""
    if len(ranked) <= limit:
        return ranked
    quota = (limit * 3 + 4) // 5  # at most 60% from one kind while others are waiting
    chosen: list[Competency] = []
    for c in ranked:
        if len(chosen) < limit and sum(1 for x in chosen if x.kind == c.kind) < quota:
            chosen.append(c)
    for c in ranked:
        if len(chosen) < limit and c not in chosen:
            chosen.append(c)
    return sorted(chosen, key=ranked.index)


def verify_model_items(
    items: Iterable[tuple[str, str, int]], text: str, taxonomy: Taxonomy, limit: int = MAX_COMPETENCIES
) -> tuple[list[Competency], int]:
    """Keep only model-proposed competencies the application can check: the topic exists
    and the requirement is quoted word for word from the job description.

    ``items`` are (topic_id, requirement, importance). Returns (kept, rejected count).
    """
    kept: list[Competency] = []
    seen: set[str] = set()
    rejected = 0
    for topic_id, requirement, importance in items:
        quote = requirement.strip()
        if (
            taxonomy.topic(topic_id) is None
            or topic_id in seen
            or len(quote) > 600
            or not quote_in_text(quote, text)
        ):
            rejected += 1
            continue
        seen.add(topic_id)
        kept.append(_competency(taxonomy, topic_id, min(3, max(1, importance)), _clip(quote), "model"))
    kept.sort(key=lambda c: -c.importance)  # stable: the model's order within an importance
    return kept[:limit], rejected


# --- Blueprint ---------------------------------------------------------------------------


def slot_count(minutes: int) -> int:
    """About nine minutes per question with its follow-up."""
    return max(2, min(8, round(minutes / 9)))


def _pick(
    competency: Competency, bank: Sequence[SeedQuestion], used: set[str], difficulty: int
) -> SeedQuestion | None:
    candidates = [
        q
        for q in bank
        if competency.topic_id in q.tags and q.id not in used and q.mode in INTERVIEW_QUESTION_MODES
    ]
    if not candidates:
        return None
    return min(
        candidates, key=lambda q: (q.tags[0] != competency.topic_id, abs(q.difficulty - difficulty), q.id)
    )


def bank_questions(competency: Competency, bank: Sequence[SeedQuestion]) -> int:
    return sum(1 for q in bank if competency.topic_id in q.tags and q.mode in INTERVIEW_QUESTION_MODES)


def build_blueprint(
    competencies: Sequence[Competency],
    bank: Sequence[SeedQuestion],
    *,
    minutes: int,
    difficulty: int,
    panel: bool,
) -> list[dict[str, Any]]:
    """Ordered question slots for an interview. Deterministic for the same inputs.

    Each competency gets a seed question tagged with it, the most important first. When
    the bank has none, up to ``MAX_GENERATED_SLOTS`` slots ask the interviewer to write
    one at that point. Longer interviews give the most important competencies a second
    question. A seed question always comes first so the interview can start without a
    model call.
    """
    total = slot_count(minutes)
    used: set[str] = set()
    picks: list[tuple[Competency, SeedQuestion | None]] = []
    generated = 0
    for round_no in range(3):
        for c in competencies:
            if len(picks) >= total:
                break
            if round_no and c.importance < 2:
                continue
            question = _pick(c, bank, used, difficulty)
            if question is not None:
                used.add(question.id)
                picks.append((c, question))
            elif round_no == 0 and generated < MAX_GENERATED_SLOTS:
                generated += 1
                picks.append((c, None))
    order = sorted(
        range(len(picks)), key=lambda i: (picks[i][1] is None, _KIND_ORDER.get(picks[i][0].kind, 9), i)
    )
    slots: list[dict[str, Any]] = []
    if not any(q is not None for _, q in picks):
        opener = next((q for q in bank if q.mode == "behavioral_interview"), None)
        if opener is not None:
            slots.append(_slot(len(slots) + 1, None, opener, difficulty, panel))
    for i in order:
        c, question = picks[i]
        slots.append(_slot(len(slots) + 1, c, question, difficulty, panel))
    return slots


def _slot(
    number: int, c: Competency | None, question: SeedQuestion | None, difficulty: int, panel: bool
) -> dict[str, Any]:
    domain_id = c.domain_id if c else (question.domain if question else "behavioral")
    if question is not None:
        rubric = question.rubric_id
    else:
        assert c is not None
        rubric = "briefing" if c.domain_id == "executive_communication" else _GENERATED_RUBRIC[c.kind]
    return {
        "id": f"s{number}",
        "kind": "seed" if question else "generated",
        "question_id": question.id if question else None,
        "question_mode": question.mode if question else None,
        "competency_id": c.topic_id if c else None,
        "requirement": c.requirement if c else "",
        "persona": persona_for_domain(domain_id) if panel else "hiring_manager",
        "difficulty": question.difficulty if question else difficulty,
        "rubric_id": rubric,
    }


# --- Coverage and readiness ------------------------------------------------------------------


@dataclass(frozen=True)
class TurnFact:
    """What coverage needs to know about one turn of a session that follows the plan."""

    slot_id: str
    kind: str  # seed | generated | follow_up
    skipped: bool
    answered: bool  # a usable answer was submitted
    evaluated: bool  # that answer has a completed evaluation
    score: float | None  # published overall score for the answer, if any
    is_fixture: bool


STATUS_NOTES = {
    "not_planned": "Not in this plan. A longer interview makes room for it.",
    "not_asked": "Planned but not asked yet.",
    "skipped": "Asked and skipped.",
    "answered": "Answered. Feedback comes when the interview is finished.",
    "unscored": "Answered, but there was not enough evidence for a score.",
}


def coverage(
    competencies: Sequence[dict[str, Any]], slots: Sequence[dict[str, Any]], turns: Sequence[TurnFact]
) -> list[dict[str, Any]]:
    """Where each competency stands across the plan's sessions.

    The caller leaves ``evaluated`` and ``score`` unset for a session that is still
    holding its feedback, so nothing from a judge shows before the interview is finished.
    A score is the mean of the published scores for that competency's answers; sample
    (mock) results are flagged and never mixed into a real mean.
    """
    by_slot: dict[str, list[TurnFact]] = {}
    for t in turns:
        by_slot.setdefault(t.slot_id, []).append(t)
    rows: list[dict[str, Any]] = []
    for c in competencies:
        topic_id = str(c["topic_id"])
        slot_ids = [str(s["id"]) for s in slots if s.get("competency_id") == topic_id]
        facts = [t for sid in slot_ids for t in by_slot.get(sid, [])]
        openers = [t for t in facts if t.kind != "follow_up"]
        answered = [t for t in facts if t.answered]
        evaluated = [t for t in answered if t.evaluated]
        real = [t for t in evaluated if not t.is_fixture]
        counted = real or evaluated  # sample results only when there is nothing real
        scores = [t.score for t in counted if t.score is not None]
        if not slot_ids:
            status = "not_planned"
        elif not openers:
            status = "not_asked"
        elif evaluated:
            status = "assessed" if scores else "unscored"
        elif answered:
            status = "answered"
        elif all(t.skipped for t in openers):
            status = "skipped"
        else:
            status = "not_asked"  # the question is open and waiting for an answer
        score = sum(scores) / len(scores) if scores else None
        rows.append(
            {
                "topic_id": topic_id,
                "status": status,
                "planned_questions": len(slot_ids),
                "asked": len(openers),
                "answers": len(answered),
                "score": round(score, 1) if score is not None else None,
                "scored_answers": len(scores),
                "is_fixture": bool(counted) and not real,
                "note": _note(status, score, sample=bool(counted) and not real),
            }
        )
    return rows


SAMPLE_NOTE = "Only sample (mock mode) results exist for this competency. They are not an assessment."


def _note(status: str, score: float | None, *, sample: bool) -> str:
    if sample:
        return SAMPLE_NOTE
    if status == "assessed" and score is not None:
        return "" if score >= READY_SCORE else f"Scored below {READY_SCORE:.0f}. Practise this again."
    return STATUS_NOTES.get(status, "")


def readiness_gaps(
    competencies: Sequence[dict[str, Any]], rows: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Competencies that are not yet shown to be ready, most important first."""
    by_topic = {str(c["topic_id"]): c for c in competencies}
    gaps = []
    for row in rows:
        c = by_topic[str(row["topic_id"])]
        ready = row["status"] == "assessed" and (row["score"] or 0) >= READY_SCORE and not row["is_fixture"]
        if ready or row["status"] == "answered":
            continue
        gaps.append(
            {
                "topic_id": row["topic_id"],
                "name": c["name"],
                "importance": c["importance"],
                "reason": row["note"],
            }
        )
    gaps.sort(key=lambda g: -int(g["importance"]))
    return gaps
