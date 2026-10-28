from __future__ import annotations

import re
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _validate_id(value: str) -> str:
    if not _ID.match(value):
        raise ValueError(
            "ids must start with a letter or digit and contain only letters, digits, '_', '.', '-'"
        )
    return value


class Media(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    path: str
    kind: Literal["video", "audio"]

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_id(v)


class VideoClip(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["video"] = "video"
    id: str
    media: str
    source_in: str = "media.start"
    source_out: str = "media.end"
    timeline_start: str = "auto"

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_id(v)


class AudioClip(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["audio"] = "audio"
    id: str
    media: str
    source_in: str = "media.start"
    source_out: str = "media.end"
    timeline_start: str = "0s"
    gain_db: float = -12.0
    fade_in: float = 0.0
    fade_out: float = 0.0

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_id(v)


Clip = Annotated[Union[VideoClip, AudioClip], Field(discriminator="kind")]


class Track(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["video", "audio"]
    clips: list[Clip] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_id(v)


class Marker(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    at: str

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        return _validate_id(v)


class Project(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "untitled"
    fps: int = 30
    width: int = 1920
    height: int = 1080
    sample_rate: int = 48000
    media: list[Media] = Field(default_factory=list)
    markers: list[Marker] = Field(default_factory=list)
    tracks: list[Track] = Field(default_factory=list)
