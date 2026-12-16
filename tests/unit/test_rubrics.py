from __future__ import annotations

from pathlib import Path

import pytest

from app.rubrics.registry import RubricDefinition, load_rubrics, publish_problems

SEED = Path(__file__).resolve().parents[2] / "config" / "rubrics.json"


def test_seed_rubrics_load_and_would_publish() -> None:
    rubrics = load_rubrics(SEED)
    assert {r.id for r in rubrics} >= {"technical", "leadership", "behavioral", "presentation"}
    for r in rubrics:
        assert publish_problems(r) == [], r.id


def _rubric(**over):  # type: ignore[no-untyped-def]
    anchors = {k: "x" for k in ("0", "2", "4", "6", "8", "10")}
    data = {
        "id": "test_rubric",
        "name": "T",
        "version": "1.0.0",
        "status": "draft",
        "modes": ["m"],
        "criteria": [
            {
                "id": "crit_a",
                "name": "A",
                "description": "d",
                "weight": 60,
                "judge": "domain",
                "required": True,
                "evidence": ["transcript"],
                "anchors": anchors,
            },
            {
                "id": "crit_b",
                "name": "B",
                "description": "d",
                "weight": 40,
                "judge": "articulation",
                "evidence": ["transcript"],
                "anchors": anchors,
            },
        ],
    }
    data.update(over)
    return RubricDefinition.model_validate(data)


def test_weights_must_sum_to_100() -> None:
    r = _rubric()
    assert publish_problems(r) == []
    bad = r.model_copy(update={"criteria": [r.criteria[0]]})
    assert any("sum to 100" in p for p in publish_problems(bad))


def test_duplicate_ids_and_missing_anchors() -> None:
    r = _rubric()
    c2 = r.criteria[1].model_copy(update={"id": "crit_a", "anchors": {"0": "x"}})
    problems = publish_problems(r.model_copy(update={"criteria": [r.criteria[0], c2]}))
    assert any("unique" in p for p in problems)
    assert any("missing anchors" in p for p in problems)


def test_cap_requires_capable_criterion() -> None:
    assert any("critical_error_cap" in p for p in publish_problems(_rubric(critical_error_cap=59)))


def test_unknown_fields_rejected() -> None:
    with pytest.raises(ValueError):
        _rubric(surprise=True)


# --- Milestone 3: rules added for the rubric studio ----------------------------------------


def _hashes() -> dict[str, str]:
    from app.rubrics.registry import definition_hash

    return {r.id: definition_hash(r) for r in load_rubrics(SEED)}


def test_role_weights_do_not_change_the_hash_of_a_version_stored_before_they_existed() -> None:
    """A database written by an earlier release holds these hashes. If one moved, the app
    would refuse to score with a rubric it had already used."""
    assert _hashes() == {
        "technical": "7b1f35766ee539ce2badd295a931379645fa5352a7fb2e211eb92f15e017ab34",
        "leadership": "9304aa405393e76cd94c2731ba0a6c20b711c7d9db34cd035507c88e79043f0a",
        "behavioral": "4349ea41acc9526aaffc2a79e7e14f192fa19d741ddb9425059c797095e5767f",
        "presentation": "b08caaa91cd3399dcdf8cace706f13b6e9395d793349dc6112aa880ca6aabbc6",
        "impromptu": "95333ff675c568015f1b540e361ead4cd6d1da0fd5e2029ac47c3743d5fd425b",
        "briefing": "d1a29286733765a7caf4ce95ddfa961bd997bf2ec9c66c0bbae38054a545a6be",
    }


def test_role_weights_must_name_known_criteria_and_still_sum_to_100() -> None:
    from app.rubrics.registry import definition_hash

    plain = _rubric()
    good = _rubric(role_weights={"director": {"crit_a": 30, "crit_b": 70}})
    assert publish_problems(good) == []
    assert definition_hash(good) != definition_hash(plain)  # weights for a level are part of a version
    assert any(
        "sum to 100" in p for p in publish_problems(_rubric(role_weights={"director": {"crit_a": 30}}))
    )
    assert any("unknown criteria" in p for p in publish_problems(_rubric(role_weights={"vp": {"nope": 100}})))
    assert any(
        "above 0" in p for p in publish_problems(_rubric(role_weights={"vp": {"crit_a": 0, "crit_b": 100}}))
    )
    assert any(
        "lower case" in p for p in publish_problems(_rubric(role_weights={"Director ": {"crit_a": 60}}))
    )
    many = {f"level {i}": {"crit_a": 60} for i in range(11)}
    assert any("at most 10 role levels" in p for p in publish_problems(_rubric(role_weights=many)))


def test_effective_rubric_applies_a_levels_weights_and_says_so() -> None:
    from app.domain.scoring import CriterionJudgment, CriterionStatus, InputMode, aggregate
    from app.rubrics.registry import effective_rubric

    r = _rubric(role_weights={"director": {"crit_a": 20, "crit_b": 80}})
    judgments = [
        CriterionJudgment("crit_a", CriterionStatus.SCORED, 10),
        CriterionJudgment("crit_b", CriterionStatus.SCORED, 5),
    ]
    same, level = effective_rubric(r, "staff")
    assert same is r and level is None  # no weights for that level: the rubric's own stand
    assert aggregate(same, judgments, InputMode.TEXT).final_score == pytest.approx(80.0)
    weighted, level = effective_rubric(r, "  Director ")
    assert level == "director" and [c.weight for c in weighted.criteria] == [20, 80]
    assert weighted.version == r.version and [c.id for c in weighted.criteria] == ["crit_a", "crit_b"]
    assert aggregate(weighted, judgments, InputMode.TEXT).final_score == pytest.approx(60.0)
    assert effective_rubric(r, None) == (r, None) and effective_rubric(r, "") == (r, None)


def test_publish_rules_that_keep_a_published_rubric_scorable() -> None:
    r = _rubric()
    a, b = r.criteria

    def problems(*criteria, **over):  # type: ignore[no-untyped-def]
        return publish_problems(r.model_copy(update={"criteria": list(criteria), **over}))

    # A rubric that only has voice-only criteria could never score a typed answer.
    spoken = [c.model_copy(update={"voice_only": True}) for c in (a, b)]
    assert any("typed answers" in p for p in problems(*spoken))
    # Evidence the app cannot check would make every judgment of that criterion unusable.
    assert any("can check" in p for p in problems(a, b.model_copy(update={"evidence": ["source"]})))
    assert any("transcript evidence" in p for p in problems(a.model_copy(update={"evidence": ["metric"]}), b))
    acoustic = b.model_copy(update={"judge": "acoustic", "evidence": ["transcript"]})
    assert any("measurement evidence" in p for p in problems(a, acoustic))
    # Only the domain judge's reported errors are verified, so only its criteria may raise one.
    capable = b.model_copy(update={"critical_error_capable": True})
    assert any("domain judge can raise" in p for p in problems(a, capable))
    assert any("required" in p for p in problems(a.model_copy(update={"required": False}), b))
