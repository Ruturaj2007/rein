from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Union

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
    speed: float = Field(default=1.0, ge=0.25, le=8.0)
    fade_in: float = Field(default=0.0, ge=0.0)
    fade_out: float = Field(default=0.0, ge=0.0)
    # a transition is centred on the cut at this clip's head: the last half
    # of the previous clip and the first half of this one are blended
    transition_in: float = Field(default=0.0, ge=0.0)
    transition_kind: Literal["dissolve", "wipe"] = "dissolve"
    # layout, on overlay video tracks: top-left corner in canvas pixels and
    # a width scale; opacity blends the picture over the layers beneath
    x: int = 0
    y: int = 0
    scale: float = Field(default=1.0, gt=0.0, le=4.0)
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_id(v)


class GraphicClip(BaseModel):
    """A procedural animation rendered by the Remotion sidecar.

    Nothing in the project points at pixels: the composition and props are the
    source, and the transparent WebM is a content-addressed cache entry.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["graphic"] = "graphic"
    id: str
    composition: str
    props: dict[str, Any] = Field(default_factory=dict)
    timeline_start: str = "0s"
    duration: float = Field(default=3.0, gt=0.0, le=60.0)
    fade_in: float = Field(default=0.0, ge=0.0)
    fade_out: float = Field(default=0.0, ge=0.0)
    x: int = 0
    y: int = 0
    scale: float = Field(default=1.0, gt=0.0, le=4.0)
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_id(v)

    @field_validator("composition")
    @classmethod
    def _check_composition(cls, v: str) -> str:
        return _validate_id(v)


class AudioClip(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["audio"] = "audio"
    id: str
    media: str
    source_in: str = "media.start"
    source_out: str = "media.end"
    timeline_start: str = "0s"
    speed: float = Field(default=1.0, ge=0.25, le=8.0)
    gain_db: float = -12.0
    fade_in: float = Field(default=0.0, ge=0.0)
    fade_out: float = Field(default=0.0, ge=0.0)
    duck_db: float = Field(default=0.0, ge=-40.0, le=0.0)
    duck_pad: float = Field(default=0.25, ge=0.0, le=2.0)

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_id(v)


Clip = Annotated[
    Union[VideoClip, AudioClip, GraphicClip], Field(discriminator="kind")
]


class Track(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["video", "audio", "graphics"]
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
