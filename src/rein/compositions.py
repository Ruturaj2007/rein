"""Built-in Remotion compositions and the props they accept.

The Node project under ``graphics/`` mirrors these ids. This module is the
authority for validation, cache keys and the composition picker in the UI, so
the Python side never has to start Node just to know what a title accepts.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

_VERSION = 1

_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class CompositionError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


COMPOSITIONS: dict[str, dict[str, Any]] = {
    "title": {
        "remotion": "ReinTitle",
        "label": "Title",
        "description": "A centred title with an optional subtitle and accent rule.",
        "props": {
            "text": {
                "type": "string",
                "required": True,
                "min_length": 1,
                "max_length": 120,
            },
            "subtitle": {"type": "string", "max_length": 160, "default": ""},
            "accent": {"type": "color", "default": "#e8c37a"},
        },
    },
    "lower-third": {
        "remotion": "ReinLowerThird",
        "label": "Lower third",
        "description": "A name and role in a quiet panel at the bottom of the frame.",
        "props": {
            "name": {
                "type": "string",
                "required": True,
                "min_length": 1,
                "max_length": 80,
            },
            "role": {"type": "string", "max_length": 80, "default": ""},
            "accent": {"type": "color", "default": "#e8c37a"},
            "side": {"type": "enum", "values": ["left", "right"], "default": "left"},
        },
    },
}


def composition_ids() -> list[str]:
    return list(COMPOSITIONS)


def _spec(composition: str) -> dict[str, Any]:
    spec = COMPOSITIONS.get(composition)
    if spec is None:
        known = ", ".join(COMPOSITIONS)
        raise CompositionError(
            "UNKNOWN_COMPOSITION",
            f"unknown composition {composition!r}; built in: {known}",
        )
    return spec


def _check(prop: str, rule: dict[str, Any], value: Any) -> Any:
    kind = rule["type"]
    if kind == "string":
        if not isinstance(value, str):
            raise CompositionError("GRAPHIC_PROP", f"{prop} must be a string")
        value = value.strip()
        minimum = rule.get("min_length", 0)
        maximum = rule.get("max_length")
        if len(value) < minimum:
            raise CompositionError("GRAPHIC_PROP", f"{prop} must not be empty")
        if maximum is not None and len(value) > maximum:
            raise CompositionError(
                "GRAPHIC_PROP", f"{prop} is longer than {maximum} characters"
            )
        return value
    if kind == "color":
        if not isinstance(value, str) or not _COLOR.match(value):
            raise CompositionError(
                "GRAPHIC_PROP", f"{prop} must be a #rrggbb colour, got {value!r}"
            )
        return value.lower()
    if kind == "enum":
        if value not in rule["values"]:
            options = ", ".join(rule["values"])
            raise CompositionError(
                "GRAPHIC_PROP", f"{prop} must be one of {options}, got {value!r}"
            )
        return value
    raise CompositionError("GRAPHIC_PROP", f"{prop} has an unsupported rule")


def normalize_props(composition: str, props: dict[str, Any] | None) -> dict[str, Any]:
    """Validate ``props`` and fill defaults, so cache keys are canonical."""
    spec = _spec(composition)
    if props is None:
        props = {}
    if not isinstance(props, dict):
        raise CompositionError("GRAPHIC_PROP", "props must be an object")
    rules = spec["props"]
    unknown = sorted(set(props) - set(rules))
    if unknown:
        raise CompositionError(
            "GRAPHIC_PROP",
            f"unknown prop {unknown[0]!r} for {composition}; accepted: {', '.join(rules)}",
        )
    cleaned: dict[str, Any] = {}
    for prop, rule in rules.items():
        if prop in props:
            cleaned[prop] = _check(prop, rule, props[prop])
        elif rule.get("required"):
            raise CompositionError("GRAPHIC_PROP", f"{composition} needs {prop}")
        else:
            cleaned[prop] = rule.get("default", "")
    return cleaned


def render_payload(
    composition: str,
    props: dict[str, Any],
    *,
    duration_frames: int,
    fps: int,
    width: int,
    height: int,
) -> dict[str, Any]:
    """The exact props handed to Remotion; also the cache identity."""
    return {
        "version": _VERSION,
        "composition": composition,
        "durationInFrames": duration_frames,
        "fps": fps,
        "width": width,
        "height": height,
        "props": normalize_props(composition, props),
    }


def graphic_key(
    composition: str,
    props: dict[str, Any],
    *,
    duration_frames: int,
    fps: int,
    width: int,
    height: int,
) -> str:
    payload = render_payload(
        composition,
        props,
        duration_frames=duration_frames,
        fps=fps,
        width=width,
        height=height,
    )
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()
