"""Transcript data shapes. The ASR transcript is immutable; edits are new revisions."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class Word(BaseModel):
    model_config = ConfigDict(frozen=True)
    text: str
    start_ms: int | None
    end_ms: int | None
    probability: float | None = None


class Segment(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str = Field(pattern=r"^seg-\d+$")
    start_ms: int | None
    end_ms: int | None
    text: str
    words: list[Word] = Field(default_factory=list)
    edited: bool = False  # True when this text did not come from the recording


class TranscriptData(BaseModel):
    model_config = ConfigDict(frozen=True)
    text: str
    segments: list[Segment]
    language: str | None = None
    provider: str
    model: str | None = None

    @property
    def words(self) -> list[Word]:
        return [w for s in self.segments for w in s.words]
