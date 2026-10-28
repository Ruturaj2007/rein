"""Ducking: where somebody is talking, in timeline time.

Music should get out of the way of speech. The spans come from the transcript
index, mapped through each clip's source bounds and speed exactly the way
captions are, so a duck window survives a trim, a move or a 2x speed-up without
anyone having to restate it. Nothing is stored on the timeline: the windows are
derived at render time, so `project.json` stays the only hand-edited fact.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Sequence

MIN_GAP = 0.05


def speech_from_sentences(
    timeline: dict[str, Any], sentences: dict[str, list[dict[str, Any]]]
) -> list[tuple[float, float]]:
    """Merged speech spans in timeline seconds, from the video track's transcripts."""
    spans: list[tuple[float, float]] = []
    for track in timeline["tracks"]:
        if track["kind"] != "video":
            continue
        for clip in track["clips"]:
            source_in = float(clip["source_in"])
            source_out = float(clip["source_out"])
            start = float(clip["start"])
            speed = float(clip.get("speed", 1.0))
            for sentence in sentences.get(clip["media"], []):
                sentence_start = float(sentence["start_s"])
                sentence_end = float(sentence["end_s"])
                if sentence_end <= source_in or sentence_start >= source_out:
                    continue
                span_start = start + (max(sentence_start, source_in) - source_in) / speed
                span_end = start + (min(sentence_end, source_out) - source_in) / speed
                if span_end - span_start < MIN_GAP:
                    continue
                spans.append((round(span_start, 3), round(span_end, 3)))
    return merge(spans)


def merge(spans: Iterable[tuple[float, float]], tolerance: float = 0.0) -> list[tuple[float, float]]:
    """Sort spans and fuse those closer than ``tolerance`` seconds apart."""
    out: list[tuple[float, float]] = []
    for start, end in sorted(spans):
        if end <= 0:
            continue
        if out and start - out[-1][1] <= tolerance:
            if end > out[-1][1]:
                out[-1] = (out[-1][0], end)
        else:
            out.append((start, end))
    return out


def clip_windows(
    windows: Sequence[tuple[float, float]],
    pad: float,
    clip_start: float,
    clip_end: float,
) -> list[tuple[float, float]]:
    """The part of each window that falls inside a clip, padded and in clip-local seconds.

    ``pad`` is applied before merging so music never pumps between two sentences
    of one breath; the result is relative to ``clip_start`` because the render
    chain trims and resets timestamps before the volume filter runs.
    """
    if not windows or clip_end <= clip_start:
        return []
    padded = [(start - pad, end + pad) for start, end in windows]
    inside = [
        (max(clip_start, start), min(clip_end, end))
        for start, end in padded
        if min(clip_end, end) - max(clip_start, start) > 0
    ]
    clipped = merge(inside)
    return [(round(start - clip_start, 3), round(end - clip_start, 3)) for start, end in clipped]


def build_windows(project_path: str | Path) -> list[tuple[float, float]]:
    """Speech windows for a project, or an empty list when nothing was indexed."""
    from .tools import ToolError, _open
    from .validator import validate
    from .view import timeline_payload

    try:
        with _open(project_path) as (project, conn, base):
            report = validate(project, base)
            if not report.ok or report.resolved is None:
                return []
            timeline = timeline_payload(project, report.resolved)
            sentences: dict[str, list[dict[str, Any]]] = {}
            for media in timeline["media"]:
                rows = conn.execute(
                    "SELECT start_ms, end_ms FROM sentences WHERE media_id = ? ORDER BY start_ms",
                    (media["id"],),
                )
                sentences[media["id"]] = [
                    {"start_s": row["start_ms"] / 1000, "end_s": row["end_ms"] / 1000}
                    for row in rows
                ]
            return speech_from_sentences(timeline, sentences)
    except ToolError:
        return []

