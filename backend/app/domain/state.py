"""State machines for sessions, turns and attempts (spec 6.2). Pure."""

from __future__ import annotations


class InvalidTransition(Exception):
    def __init__(self, kind: str, current: str, target: str) -> None:
        super().__init__(f"{kind}: {current} -> {target} is not allowed")
        self.kind, self.current, self.target = kind, current, target


ATTEMPT: dict[str, set[str]] = {
    "UPLOADED": {"PROCESSING", "FAILED"},
    "PROCESSING": {"PROCESSING", "TRANSCRIBED", "FAILED"},  # PROCESSING again = crash recovery
    "TRANSCRIBED": {"EVALUATING"},
    "EVALUATING": {"EVALUATING", "EVALUATED", "TRANSCRIBED"},  # back to TRANSCRIBED = retryable failure
    "EVALUATED": {"EVALUATING"},  # re-evaluate, e.g. after a transcript correction
    "FAILED": set(),
}
TURN: dict[str, set[str]] = {
    "QUESTION_READY": {"ANSWERED", "SKIPPED"},
    "ANSWERED": {"ANSWERED", "EVALUATED", "SKIPPED"},  # SKIPPED only if the answer failed to process
    "EVALUATED": {"ANSWERED", "EVALUATED"},
    "SKIPPED": set(),
}
SESSION: dict[str, set[str]] = {
    "DRAFT": {"READY", "ACTIVE", "CANCELLED"},
    "READY": {"ACTIVE", "CANCELLED"},
    "ACTIVE": {"PAUSED", "COMPLETED", "FAILED", "CANCELLED"},
    "PAUSED": {"ACTIVE", "COMPLETED", "CANCELLED"},
    "COMPLETED": set(),
    "FAILED": set(),
    "CANCELLED": set(),
}
_MACHINES = {"attempt": ATTEMPT, "turn": TURN, "session": SESSION}


def check(kind: str, current: str, target: str) -> str:
    """Return ``target`` if the move is allowed, else raise ``InvalidTransition``."""
    if target not in _MACHINES[kind].get(current, set()):
        raise InvalidTransition(kind, current, target)
    return target


def can(kind: str, current: str, target: str) -> bool:
    return target in _MACHINES[kind].get(current, set())
