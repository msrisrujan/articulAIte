"""Practice modes (spec section 4). All modes share one session state machine.

A mode says which seed questions it draws from, who may ask them, and when feedback
is shown. The rubric comes from each question, so a mock interview can mix rubrics.
A presentation rehearsal has no seed questions: the user supplies what they present.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.personas import PERSONAS, persona_label


@dataclass(frozen=True)
class ModeSpec:
    id: str
    label: str
    summary: str
    persona: str  # default interviewer
    plan: tuple[str, ...]  # question modes, in order; a single entry repeats until questions run out
    fixed_plan: bool  # True: the session ends when the plan is covered
    default_minutes: int
    delayed_feedback: bool  # True: no scores or coaching until the session is finished
    feedback_choice: bool  # may the user choose feedback at the end instead?
    answer_seconds: tuple[int, ...] = ()  # selectable answer windows (impromptu)
    follow_ups: bool = True
    has_topics: bool = False
    other_personas: tuple[str, ...] = ()  # interviewers the user may choose instead
    presentation: bool = False  # the user supplies the material; there is no question bank
    listed: bool = True  # False: started from its own screen, not offered in practice setup

    @property
    def persona_label(self) -> str:
        return persona_label(self.persona)

    @property
    def personas(self) -> tuple[str, ...]:
        return (self.persona, *self.other_personas)


MODES: dict[str, ModeSpec] = {
    m.id: m
    for m in (
        ModeSpec(
            id="technical_deep_dive",
            label="Technical deep dive",
            summary="Implementation, failure modes, diagnosis and trade-offs on one topic at a time.",
            persona="principal_engineer",
            plan=("technical_deep_dive",),
            fixed_plan=False,
            default_minutes=20,
            delayed_feedback=False,
            feedback_choice=True,
            has_topics=True,
            other_personas=(
                "data_engineering_director",
                "ai_platform_architect",
                "skeptical_peer",
                "cto",
            ),
        ),
        ModeSpec(
            id="technical_teach_back",
            label="Technical teach-back",
            summary="Explain a concept with an example, its limits and how it is used in practice.",
            persona="principal_engineer",
            plan=("technical_teach_back",),
            fixed_plan=False,
            default_minutes=10,
            delayed_feedback=False,
            feedback_choice=True,
            has_topics=True,
            other_personas=("data_engineering_director", "ai_platform_architect", "skeptical_peer"),
        ),
        ModeSpec(
            id="system_design_defense",
            label="System design defense",
            summary="Requirements, scale estimates, a design, its trade-offs, failure and recovery.",
            persona="principal_engineer",
            plan=("system_design_defense",),
            fixed_plan=False,
            default_minutes=30,
            delayed_feedback=False,
            feedback_choice=True,
            other_personas=("ai_platform_architect", "skeptical_peer", "cto"),
        ),
        ModeSpec(
            id="impromptu",
            label="Impromptu articulation",
            summary="Take a clear position in 30, 60 or 90 seconds.",
            persona="coach",
            plan=("impromptu",),
            fixed_plan=False,
            default_minutes=5,
            delayed_feedback=False,
            feedback_choice=False,
            answer_seconds=(30, 60, 90),
            follow_ups=False,
        ),
        ModeSpec(
            id="leadership_scenario",
            label="Leadership scenario",
            summary="Decisions, stakeholders, people and business impact.",
            persona="cto",
            plan=("leadership_scenario",),
            fixed_plan=False,
            default_minutes=15,
            delayed_feedback=False,
            feedback_choice=True,
            other_personas=("cio", "cpo", "skeptical_peer", "hiring_manager"),
        ),
        ModeSpec(
            id="behavioral_interview",
            label="Behavioral interview",
            summary="Specific past situations: what you did, what happened, what you learned.",
            persona="hiring_manager",
            plan=("behavioral_interview",),
            fixed_plan=False,
            default_minutes=15,
            delayed_feedback=False,
            feedback_choice=True,
            other_personas=("recruiter", "cto"),
        ),
        ModeSpec(
            id="executive_briefing",
            label="Executive briefing",
            summary="Bottom line first, options, risk, the decision you need and the next step.",
            persona="cfo",
            plan=("executive_briefing",),
            fixed_plan=False,
            default_minutes=10,
            delayed_feedback=False,
            feedback_choice=False,
            follow_ups=True,
            other_personas=("board_member", "cio", "cto", "cpo"),
        ),
        ModeSpec(
            id="presentation_rehearsal",
            label="Presentation rehearsal",
            summary="Rehearse your own presentation against its purpose, audience and time.",
            persona="coach",
            plan=(),
            fixed_plan=True,
            default_minutes=15,
            delayed_feedback=False,
            feedback_choice=False,
            follow_ups=False,
            presentation=True,
        ),
        ModeSpec(
            id="baseline",
            label="Baseline check",
            summary="Three short answers (technical, leadership, briefing) to measure from.",
            persona="coach",
            plan=("technical_teach_back", "leadership_scenario", "executive_briefing"),
            fixed_plan=True,
            default_minutes=12,
            delayed_feedback=True,
            feedback_choice=False,
            follow_ups=False,
            listed=False,
        ),
        ModeSpec(
            id="articulation_drill",
            label="Articulation trainer",
            summary="One prompt, several rounds: one thing to change each time, checked by the app.",
            persona="coach",
            plan=(),
            fixed_plan=True,
            default_minutes=10,
            delayed_feedback=False,
            feedback_choice=False,
            follow_ups=False,
            listed=False,
        ),
        ModeSpec(
            id="mock_interview",
            label="Full mock interview",
            summary="A mixed interview with follow-ups. No feedback or hints until you finish.",
            persona="hiring_manager",
            plan=(
                "behavioral_interview",
                "technical_deep_dive",
                "leadership_scenario",
                "technical_deep_dive",
            ),
            fixed_plan=True,
            default_minutes=45,
            delayed_feedback=True,
            feedback_choice=False,
        ),
    )
}

# Follow-up questions stop after this many in a row on one seed question (spec 4).
MAX_CONSECUTIVE_FOLLOW_UPS = 2

assert all(p in PERSONAS for m in MODES.values() for p in m.personas)
