"""Time literal parsing. All timeline math is integer frames at the project fps."""

from __future__ import annotations

import re

_HMS = re.compile(r"^(\d{1,3}):([0-5]?\d):([0-5]?\d)(?:\.(\d{1,3}))?$")
_UNITS = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)$")
_FRAMES = re.compile(r"^(\d+)f$")
_TRAILING_OFFSET = re.compile(r"^(.*?)([+-]\d+(?:\.\d+)?(?:ms|s|m|f))$")
_OFFSET = re.compile(r"^([+-])(\d+(?:\.\d+)?)(ms|s|m|f)$")


def parse_seconds(literal: str) -> float:
    literal = literal.strip()
    m = _HMS.match(literal)
    if m:
        h, mnt, sec, frac = m.groups()
        ms = int(frac.ljust(3, "0")) / 1000 if frac else 0.0
        return int(h) * 3600 + int(mnt) * 60 + int(sec) + ms
    m = _UNITS.match(literal)
    if m:
        h, mnt, sec = m.groups()
        return int(h or 0) * 3600 + int(mnt or 0) * 60 + float(sec or 0)
    raise ValueError(f"invalid time literal: {literal!r}")


def seconds_to_frames(seconds: float, fps: int) -> int:
    return round(seconds * fps)


def frames_to_seconds(frames: int, fps: int) -> float:
    return frames / fps


def split_anchor(expr: str) -> tuple[str, str | None]:
    expr = expr.strip()
    m = _TRAILING_OFFSET.match(expr)
    if m:
        return m.group(1).strip(), m.group(2)
    return expr, None


def offset_frames(token: str, fps: int) -> int:
    m = _OFFSET.match(token.strip())
    if not m:
        raise ValueError(f"invalid offset: {token!r}")
    sign = 1 if m.group(1) == "+" else -1
    value = float(m.group(2))
    unit = m.group(3)
    if unit == "f":
        frames = value
    elif unit == "ms":
        frames = value / 1000 * fps
    elif unit == "s":
        frames = value * fps
    else:
        frames = value * 60 * fps
    return sign * round(frames)


def format_time(frames: int, fps: int) -> str:
    return f"{frames_to_seconds(frames, fps):.3f}s"
