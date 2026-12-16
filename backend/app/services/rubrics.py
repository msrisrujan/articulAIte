"""Rubric studio: versions, drafts and publishing (spec 7, 12 and 15 Phase 3).

* A version that came from ``config/rubrics.json`` (a seed) is never edited here.
* A draft is made by cloning any version. Only a studio draft can be edited or deleted.
* Publishing checks every rule in ``registry.publish_problems`` and then freezes the
  version. Nothing stored for an earlier version is touched: results keep the version
  they were scored with, and a published version cannot be edited or unpublished.
* Studio versions count up the patch number (0.1.0 -> 0.1.1); seed versions end in .0,
  so a later seed can never collide with a version made here.
* The version in use for new scoring is the published version with the highest number;
  while nothing is published it is the seed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import EvaluationRun, Rubric, RubricVersion
from app.rubrics.registry import (
    ANCHOR_LEVELS,
    RubricDefinition,
    definition_hash,
    publish_problems,
    version_key,
)
from app.services import audit

SEED, STUDIO = "seed", "studio"
MAX_ANCHOR_CHARS = 600


class StudioError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def definition_of(row: RubricVersion) -> RubricDefinition:
    return RubricDefinition.model_validate(row.definition_json)


def _aware(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def stored_versions(db: Session, rubric_id: str) -> list[RubricVersion]:
    rows = list(db.scalars(select(RubricVersion).where(RubricVersion.rubric_id == rubric_id)))
    return sorted(rows, key=lambda r: version_key(r.semver), reverse=True)


def stored_version(db: Session, rubric_id: str, semver: str) -> RubricVersion | None:
    return db.scalar(
        select(RubricVersion).where(RubricVersion.rubric_id == rubric_id, RubricVersion.semver == semver)
    )


def run_counts(db: Session) -> dict[str, int]:
    """Finished evaluations per stored version id."""
    rows = db.execute(
        select(EvaluationRun.rubric_version_id, func.count())
        .where(EvaluationRun.status == "completed")
        .group_by(EvaluationRun.rubric_version_id)
    ).all()
    return {str(version_id): int(n) for version_id, n in rows}


# --- Which version scores new answers -----------------------------------------------------


def _beats(candidate: RubricDefinition, current: RubricDefinition) -> bool:
    if current.status != "published":
        return True
    return version_key(candidate.version) > version_key(current.version)


def active_definitions(db: Session, seeds: dict[str, RubricDefinition]) -> dict[str, RubricDefinition]:
    """For each seeded rubric, the definition that new answers are scored with."""
    active = dict(seeds)
    rows = db.scalars(
        select(RubricVersion).where(RubricVersion.origin == STUDIO, RubricVersion.status == "published")
    )
    for row in rows:
        if row.rubric_id not in active:
            continue  # its seed is gone from config/rubrics.json, so no question uses it
        candidate = definition_of(row)
        if _beats(candidate, active[row.rubric_id]):
            active[row.rubric_id] = candidate
    return active


def usable_for_scoring(db: Session, rubric_id: str, semver: str) -> RubricDefinition | None:
    """A stored version an answer may be scored again with: anything except a studio draft,
    which can still change."""
    row = stored_version(db, rubric_id, semver)
    if row is None or (row.origin == STUDIO and row.status != "published"):
        return None
    return definition_of(row)


# --- Views --------------------------------------------------------------------------------


def editable(row: RubricVersion) -> bool:
    return row.origin == STUDIO and row.status == "draft"


def _summary(
    *,
    semver: str,
    status: str,
    origin: str,
    parent: str | None,
    digest: str,
    published_at: datetime | None,
    updated_at: datetime | None,
    runs: int,
    active: bool,
    can_edit: bool,
    problems: int,
) -> dict[str, Any]:
    return {
        "version": semver,
        "status": status,
        "origin": origin,
        "parent_version": parent,
        "hash": digest,
        "published_at": _aware(published_at),
        "updated_at": _aware(updated_at),
        "runs": runs,
        "active": active,
        "editable": can_edit,
        "problem_count": problems,
    }


def _row_summary(row: RubricVersion, runs: dict[str, int], active: RubricDefinition | None) -> dict[str, Any]:
    d = definition_of(row)
    return _summary(
        semver=row.semver,
        status=row.status,
        origin=row.origin,
        parent=row.parent_semver,
        digest=row.hash,
        published_at=row.published_at,
        updated_at=row.updated_at,
        runs=runs.get(row.id, 0),
        active=active is not None and active.version == row.semver and definition_hash(active) == row.hash,
        can_edit=editable(row),
        problems=len(publish_problems(d)),
    )


def _seed_summary(seed: RubricDefinition, active: RubricDefinition | None) -> dict[str, Any]:
    return _summary(
        semver=seed.version,
        status=seed.status,
        origin=SEED,
        parent=None,
        digest=definition_hash(seed),
        published_at=None,
        updated_at=None,
        runs=0,
        active=active is not None and active.version == seed.version,
        can_edit=False,
        problems=len(publish_problems(seed)),
    )


def list_rubrics(
    db: Session, seeds: dict[str, RubricDefinition], active: dict[str, RubricDefinition]
) -> list[dict[str, Any]]:
    runs = run_counts(db)
    out: list[dict[str, Any]] = []
    for rubric_id, seed in seeds.items():
        current = active.get(rubric_id, seed)
        rows = stored_versions(db, rubric_id)
        versions = [_row_summary(r, runs, current) for r in rows]
        if not any(r.semver == seed.version for r in rows):
            versions.append(_seed_summary(seed, current))
            versions.sort(key=lambda v: version_key(v["version"]), reverse=True)
        draft = next((v["version"] for v in versions if v["editable"]), None)
        out.append(
            {
                "id": rubric_id,
                "name": current.name,
                "modes": list(current.modes),
                "active_version": current.version,
                "active_status": current.status,
                "draft_version": draft,
                "versions": versions,
            }
        )
    return out


def version_view(
    db: Session,
    seeds: dict[str, RubricDefinition],
    active: dict[str, RubricDefinition],
    rubric_id: str,
    semver: str,
) -> dict[str, Any]:
    seed = seeds.get(rubric_id)
    if seed is None:
        raise StudioError(404, "not_found", "Rubric not found.")
    current = active.get(rubric_id, seed)
    row = stored_version(db, rubric_id, semver)
    if row is not None:
        d = definition_of(row)
        summary = _row_summary(row, run_counts(db), current)
        parent_row = stored_version(db, rubric_id, row.parent_semver) if row.parent_semver else None
        parent = definition_of(parent_row) if parent_row else None
        if parent is None and row.parent_semver == seed.version:
            parent = seed
    elif seed.version == semver:
        d, summary, parent = seed, _seed_summary(seed, current), None
    else:
        raise StudioError(404, "not_found", "That rubric version does not exist.")
    return {
        "rubric_id": rubric_id,
        **summary,
        "definition": d.model_dump(mode="json"),
        "problems": publish_problems(d),
        "changes": describe_changes(parent, d) if parent is not None else [],
    }


# --- What changed between a draft and the version it was cloned from --------------------------


def describe_changes(parent: RubricDefinition, draft: RubricDefinition) -> list[str]:
    """Plain sentences for the publish confirmation. Pure."""
    out: list[str] = []
    if parent.name != draft.name:
        out.append("The rubric's name changed.")
    if parent.critical_error_cap != draft.critical_error_cap:
        before = "none" if parent.critical_error_cap is None else f"{parent.critical_error_cap:g}"
        after = "none" if draft.critical_error_cap is None else f"{draft.critical_error_cap:g}"
        out.append(f"Score cap for a confirmed critical error: {before} to {after}.")
    old = {c.id: c for c in parent.criteria}
    new = {c.id: c for c in draft.criteria}
    for cid in new.keys() - old.keys():
        out.append(f"New criterion: {new[cid].name} (weight {new[cid].weight:g}).")
    for cid in old.keys() - new.keys():
        out.append(f"Removed criterion: {old[cid].name} (weight {old[cid].weight:g}).")
    for cid, c in new.items():
        p = old.get(cid)
        if p is None:
            continue
        if p.weight != c.weight:
            out.append(f"{c.name}: weight {p.weight:g} to {c.weight:g}.")
        if p.name != c.name:
            out.append(f"{p.name} was renamed to {c.name}.")
        if p.required != c.required:
            out.append(f"{c.name}: {'now' if c.required else 'no longer'} required for an overall score.")
        if p.judge != c.judge:
            out.append(f"{c.name}: judged by the {c.judge} judge instead of the {p.judge} judge.")
        flags = (
            ("voice_only", "assessed for spoken answers only"),
            ("critical_error_capable", "able to raise a critical error"),
            ("may_be_inapplicable", "allowed to be marked not applicable"),
        )
        for attr, label in flags:
            if getattr(p, attr) != getattr(c, attr):
                out.append(f"{c.name}: {'now' if getattr(c, attr) else 'no longer'} {label}.")
        if sorted(p.evidence) != sorted(c.evidence):
            out.append(f"{c.name}: accepted evidence changed to {', '.join(c.evidence) or 'none'}.")
        if p.description != c.description:
            out.append(f"{c.name}: the description changed.")
        levels = [lvl for lvl in ANCHOR_LEVELS if p.anchors.get(lvl) != c.anchors.get(lvl)]
        extra = sorted((set(p.anchors) | set(c.anchors)) - set(ANCHOR_LEVELS))
        if levels or any(p.anchors.get(k) != c.anchors.get(k) for k in extra):
            out.append(f"{c.name}: the score descriptions changed (levels {', '.join(levels + extra)}).")
    for level in sorted(set(parent.role_weights) | set(draft.role_weights)):
        before_w, after_w = parent.role_weights.get(level), draft.role_weights.get(level)
        if before_w == after_w:
            continue
        if after_w is None:
            out.append(f"Role level '{level}': its own weights were removed.")
        elif before_w is None:
            out.append(f"Role level '{level}': now has its own weights.")
        else:
            out.append(f"Role level '{level}': its weights changed.")
    if parent.notes != draft.notes:
        out.append("The notes changed.")
    return out


# --- Drafts -------------------------------------------------------------------------------


def next_studio_version(source: str, existing: list[str]) -> str:
    """The next free patch number in the source version's major.minor line."""
    major, minor, _ = version_key(source)
    patches = [version_key(v)[2] for v in existing if version_key(v)[:2] == (major, minor)]
    return f"{major}.{minor}.{max([version_key(source)[2], *patches]) + 1}"


def _store_seed(db: Session, seed: RubricDefinition) -> RubricVersion:
    if db.get(Rubric, seed.id) is None:
        db.add(Rubric(id=seed.id, name=seed.name))
        db.flush()
    row = RubricVersion(
        rubric_id=seed.id,
        semver=seed.version,
        status=seed.status,
        definition_json=seed.model_dump(mode="json"),
        hash=definition_hash(seed),
        published_at=datetime.now(UTC) if seed.status == "published" else None,
        origin=SEED,
    )
    db.add(row)
    db.flush()
    return row


def create_draft(
    db: Session, seeds: dict[str, RubricDefinition], rubric_id: str, from_version: str
) -> RubricVersion:
    seed = seeds.get(rubric_id)
    if seed is None:
        raise StudioError(404, "not_found", "Rubric not found.")
    rows = stored_versions(db, rubric_id)
    open_draft = next((r for r in rows if editable(r)), None)
    if open_draft is not None:
        raise StudioError(
            409,
            "draft_exists",
            f"Version {open_draft.semver} is still a draft. Publish or delete it before starting another.",
            {"version": open_draft.semver},
        )
    source_row = next((r for r in rows if r.semver == from_version), None)
    if source_row is None:
        if seed.version != from_version:
            raise StudioError(404, "not_found", "That rubric version does not exist.")
        source_row = _store_seed(db, seed)
    source = definition_of(source_row)
    semver = next_studio_version(from_version, [r.semver for r in rows] + [seed.version])
    draft = source.model_copy(update={"version": semver, "status": "draft"})
    now = datetime.now(UTC)
    row = RubricVersion(
        rubric_id=rubric_id,
        semver=semver,
        status="draft",
        definition_json=draft.model_dump(mode="json"),
        hash=definition_hash(draft),
        origin=STUDIO,
        parent_semver=from_version,
        updated_at=now,
    )
    db.add(row)
    db.flush()
    audit.record(db, "rubric.draft_created", "rubric", rubric_id, version=semver, cloned_from=from_version)
    return row


def _draft(db: Session, rubric_id: str, semver: str, base_hash: str | None) -> RubricVersion:
    row = stored_version(db, rubric_id, semver)
    if row is None:
        raise StudioError(404, "not_found", "That rubric version does not exist.")
    if not editable(row):
        raise StudioError(
            409,
            "not_editable",
            "Only a draft made in the rubric studio can be changed. Clone this version to edit it.",
        )
    if base_hash is not None and base_hash != row.hash:
        raise StudioError(
            409,
            "draft_changed",
            "This draft was changed somewhere else after you opened it. Reload it, then make your "
            "changes again.",
        )
    return row


def save_draft(
    db: Session, rubric_id: str, semver: str, changes: dict[str, Any], base_hash: str
) -> RubricVersion:
    """Replace the editable parts of a draft. What a rubric is for (its id, version, modes
    and scope) is fixed by the version it was cloned from."""
    row = _draft(db, rubric_id, semver, base_hash)
    current = definition_of(row)
    for criterion in changes.get("criteria", []):
        for level, text in dict(criterion.get("anchors") or {}).items():
            if len(str(level)) > 4 or len(str(text)) > MAX_ANCHOR_CHARS:
                raise StudioError(
                    422,
                    "invalid_rubric",
                    f"A score description is limited to {MAX_ANCHOR_CHARS} characters.",
                    {"fields": [f"criteria.{criterion.get('id')}.anchors.{str(level)[:4]}"]},
                )
    data = {
        **changes,
        "id": current.id,
        "version": current.version,
        "status": "draft",
        "modes": list(current.modes),
        "scope": current.scope,
        "publish_min_coverage": current.publish_min_coverage,
    }
    try:
        draft = RubricDefinition.model_validate(data)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e.get("loc", ())) for e in exc.errors()})
        raise StudioError(
            422, "invalid_rubric", "The draft could not be saved as written.", {"fields": fields}
        ) from exc
    row.definition_json = draft.model_dump(mode="json")
    row.hash = definition_hash(draft)
    row.updated_at = datetime.now(UTC)
    audit.record(
        db,
        "rubric.draft_saved",
        "rubric",
        rubric_id,
        version=semver,
        criteria=len(draft.criteria),
        weight_total=round(sum(c.weight for c in draft.criteria), 4),
        problems=len(publish_problems(draft)),
    )
    return row


def delete_draft(db: Session, rubric_id: str, semver: str) -> None:
    row = _draft(db, rubric_id, semver, None)
    used = db.scalar(
        select(func.count()).select_from(EvaluationRun).where(EvaluationRun.rubric_version_id == row.id)
    )
    if used:  # cannot happen through the app: a draft never scores an answer
        raise StudioError(409, "version_in_use", "This version has results and cannot be deleted.")
    db.delete(row)
    audit.record(db, "rubric.draft_deleted", "rubric", rubric_id, version=semver)


def publish(db: Session, rubric_id: str, semver: str, base_hash: str) -> RubricDefinition:
    """Freeze a draft as a published version. Refused while any publish rule fails."""
    row = _draft(db, rubric_id, semver, base_hash)
    draft = definition_of(row)
    problems = publish_problems(draft)
    if problems:
        raise StudioError(
            422,
            "rubric_invalid",
            "This draft cannot be published yet. Fix the listed problems first.",
            {"problems": problems},
        )
    published = draft.model_copy(update={"status": "published"})
    now = datetime.now(UTC)
    row.status = "published"
    row.definition_json = published.model_dump(mode="json")
    row.hash = definition_hash(published)
    row.published_at = now
    row.updated_at = now
    audit.record(
        db,
        "rubric.published",
        "rubric",
        rubric_id,
        version=semver,
        cloned_from=row.parent_semver,
        criteria=len(published.criteria),
    )
    return published
