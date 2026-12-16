"""Non-secret settings the user can change in the UI (spec 11, 12).

Values are stored in the ``settings`` table and laid over the environment defaults at
startup. There is nothing secret here: model access is the user's Claude plan sign-in.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import SettingRow
from app.settings import Settings

STT_MODELS = ("tiny.en", "base.en", "small.en", "medium.en")


class SettingsUpdate(BaseModel):
    """Every field is optional; only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")
    session_usage_cap_usd: float | None = Field(default=None, ge=0.25, le=50)
    daily_usage_cap_usd: float | None = Field(default=None, ge=0.5, le=200)
    stt_model: Literal["tiny.en", "base.en", "small.en", "medium.en"] | None = None
    auto_read_questions: bool | None = None
    tts_voice: str | None = Field(default=None, max_length=120)
    tts_rate: float | None = Field(default=None, ge=0.5, le=1.5)
    voice_engine: Literal["auto", "browser", "local"] | None = None
    tts_kokoro_voice: str | None = Field(default=None, pattern=r"^[a-z]{2}_[a-z]{2,20}$")
    hands_free: bool | None = None
    hands_free_pause_s: float | None = Field(default=None, ge=1.5, le=15)
    audio_retention_days: int | None = Field(default=None, ge=1, le=3650)
    keep_audio_forever: bool | None = None  # true clears audio_retention_days


EDITABLE = tuple(k for k in SettingsUpdate.model_fields if k != "keep_audio_forever")


def load_overrides(factory: sessionmaker[Session], settings: Settings) -> None:
    try:
        with factory() as db:
            rows = {r.key: r.value_json for r in db.scalars(select(SettingRow))}
    except OperationalError:
        # The database has not been migrated yet; /health tells the user to run `make migrate`.
        return
    for key in EDITABLE:
        if key in rows:
            _apply(settings, key, rows[key])


def _apply(settings: Settings, key: str, value: Any) -> None:
    # Stored values were validated when saved; re-validate so a hand-edited row cannot
    # put the app in a bad state.
    try:
        checked = SettingsUpdate.model_validate({key: value}) if value is not None else None
    except ValueError:
        return
    setattr(settings, key, getattr(checked, key) if checked is not None else None)


def save(factory: sessionmaker[Session], settings: Settings, update: SettingsUpdate) -> list[str]:
    changes: dict[str, Any] = {
        k: v for k, v in update.model_dump(exclude_unset=True).items() if k in EDITABLE
    }
    if update.keep_audio_forever:
        changes["audio_retention_days"] = None
    elif "audio_retention_days" in changes and changes["audio_retention_days"] is None:
        del changes["audio_retention_days"]
    changes = {k: v for k, v in changes.items() if v is not None or k == "audio_retention_days"}
    if changes.get("session_usage_cap_usd", settings.session_usage_cap_usd) > changes.get(
        "daily_usage_cap_usd", settings.daily_usage_cap_usd
    ):
        raise ValueError("The session guard cannot be larger than the daily guard.")
    with factory() as db, db.begin():
        for key, value in changes.items():
            row = db.get(SettingRow, key)
            if row is None:
                db.add(SettingRow(key=key, value_json=value))
            else:
                row.value_json = value
    for key, value in changes.items():
        setattr(settings, key, value)
    return sorted(changes)
