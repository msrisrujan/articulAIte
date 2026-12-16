"""Rubric studio rules that need no database."""

from __future__ import annotations

import pytest

from app.rubrics.registry import RubricDefinition, version_key
from app.services import audit
from app.services.rubrics import describe_changes, next_studio_version

ANCHORS = {k: f"level {k}" for k in ("0", "2", "4", "6", "8", "10")}


def rubric(**over):  # type: ignore[no-untyped-def]
    data = {
        "id": "test_rubric",
        "name": "Test",
        "version": "0.1.0",
        "status": "draft",
        "modes": ["m"],
        "critical_error_cap": 59,
        "criteria": [
            {
                "id": "accuracy",
                "name": "Accuracy",
                "description": "d",
                "weight": 60,
                "judge": "domain",
                "required": True,
                "critical_error_capable": True,
                "evidence": ["transcript"],
                "anchors": ANCHORS,
            },
            {
                "id": "structure",
                "name": "Structure",
                "description": "d",
                "weight": 40,
                "judge": "articulation",
                "evidence": ["transcript"],
                "anchors": ANCHORS,
            },
        ],
    }
    data.update(over)
    return RubricDefinition.model_validate(data)


def test_studio_versions_count_up_the_patch_number_and_never_reuse_one() -> None:
    assert next_studio_version("0.1.0", ["0.1.0"]) == "0.1.1"
    assert next_studio_version("0.1.0", ["0.1.0", "0.1.1", "0.1.2"]) == "0.1.3"
    # Cloning an old version still takes the next free number in its line.
    assert next_studio_version("0.1.1", ["0.1.0", "0.1.1", "0.1.4"]) == "0.1.5"
    # A later seed (0.2.0) has its own line; its numbers do not collide with 0.1.x.
    assert next_studio_version("0.2.0", ["0.1.0", "0.1.7", "0.2.0"]) == "0.2.1"
    assert version_key("0.10.2") > version_key("0.9.30")  # compared as numbers, not as text


def test_changes_are_described_in_sentences_without_quoting_the_text_that_changed() -> None:
    parent = rubric()
    a, b = parent.criteria
    draft = parent.model_copy(
        update={
            "name": "Test, revised",
            "critical_error_cap": 49,
            "notes": "a private note",
            "role_weights": {"director": {"accuracy": 50, "structure": 50}},
            "criteria": [
                a.model_copy(update={"weight": 70, "anchors": {**ANCHORS, "8": "a new description"}}),
                b.model_copy(update={"weight": 20, "required": True, "name": "Shape"}),
                b.model_copy(update={"id": "brevity", "name": "Brevity", "weight": 10}),
            ],
        }
    )
    changes = describe_changes(parent, draft)
    text = " ".join(changes)
    assert "Accuracy: weight 60 to 70." in changes and "Shape: weight 40 to 20." in changes
    assert "New criterion: Brevity (weight 10)." in changes
    assert "Structure was renamed to Shape." in changes
    assert "Shape: now required for an overall score." in changes
    assert "Score cap for a confirmed critical error: 59 to 49." in changes
    assert "Accuracy: the score descriptions changed (levels 8)." in changes
    assert "Role level 'director': now has its own weights." in changes
    assert "The rubric's name changed." in changes and "The notes changed." in changes
    assert "a new description" not in text and "a private note" not in text
    assert describe_changes(parent, parent) == []
    removed = describe_changes(draft, parent)
    assert "Removed criterion: Brevity (weight 10)." in removed
    assert "Role level 'director': its own weights were removed." in removed


def test_the_activity_log_takes_known_actions_and_short_values_only() -> None:
    class Db:
        def __init__(self) -> None:
            self.rows: list[object] = []

        def add(self, row: object) -> None:
            self.rows.append(row)

    db = Db()
    row = audit.record(db, "rubric.published", "rubric", "technical", version="0.1.1", note="x" * 500, n=3)  # type: ignore[arg-type]
    assert db.rows == [row] and row.details_json == {"version": "0.1.1", "note": "x" * 80, "n": 3}
    listed = audit.record(db, "data.purged", "data", ids=["a" * 200] * 50, ok=True, none=None)  # type: ignore[arg-type]
    assert len(listed.details_json["ids"]) == 20 and len(listed.details_json["ids"][0]) == 80
    assert listed.details_json["ok"] is True and listed.details_json["none"] is None
    with pytest.raises(ValueError):
        audit.record(db, "something.else", "x")  # type: ignore[arg-type]
