"""Captions: turn indexed speech into timed cues.

Cues come from the transcript index, mapped from each clip's source bounds into
timeline time, so a cut or a move retimes its captions automatically. Exports
SRT for editing and review; `rein render --captions` also embeds the cues as a
soft subtitle track (mov_text), which players can toggle. Burning pixels would
need an ffmpeg build with libass.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .tools import ToolError, _open
from .validator import validate
from .view import timeline_payload


def cues_from_sentences(
    timeline: dict[str, Any], sentences: dict[str, list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    cues: list[dict[str, Any]] = []
    for track in timeline["tracks"]:
        # captions belong to the picture; an audio track carrying the same
        # media would only repeat every cue
        if track.get("kind") != "video":
            continue
        for clip in track["clips"]:
            source_in = float(clip["source_in"])
            source_out = float(clip["source_out"])
            start = float(clip["start"])
            speed = float(clip.get("speed", 1.0))
            for sentence in sentences.get(clip["media"], []):
                text = str(sentence.get("text") or "").strip()
                if not text:
                    continue
                sentence_start = float(sentence["start_s"])
                sentence_end = float(sentence["end_s"])
                if sentence_end <= source_in or sentence_start >= source_out:
                    continue
                cue_start = start + (max(sentence_start, source_in) - source_in) / speed
                cue_end = start + (min(sentence_end, source_out) - source_in) / speed
                if cue_end - cue_start < 0.15:
                    continue
                cues.append(
                    {
                        "start": round(cue_start, 3),
                        "end": round(cue_end, 3),
                        "text": _wrap(text),
                    }
                )
    cues.sort(key=lambda cue: (cue["start"], cue["end"]))
    return cues


def build_cues(project_path: str | Path) -> list[dict[str, Any]]:
    with _open(project_path) as (project, conn, _base):
        report = validate(project, _base)
        if not report.ok or report.resolved is None:
            issue = report.errors[0] if report.errors else None
            raise ToolError(
                "INVALID_PROJECT",
                "cannot build captions from an invalid timeline"
                + (f": {issue.code}: {issue.message}" if issue else ""),
            )
        timeline = timeline_payload(project, report.resolved)
        sentences: dict[str, list[dict[str, Any]]] = {}
        for media in timeline["media"]:
            rows = conn.execute(
                "SELECT start_ms, end_ms, text FROM sentences WHERE media_id = ? ORDER BY start_ms",
                (media["id"],),
            )
            sentences[media["id"]] = [
                {
                    "start_s": row["start_ms"] / 1000,
                    "end_s": row["end_ms"] / 1000,
                    "text": row["text"],
                }
                for row in rows
            ]
        return cues_from_sentences(timeline, sentences)


def _wrap(text: str, width: int = 42) -> str:
    words = text.split()
    lines: list[str] = []
    line = ""
    for word in words:
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        lines.append(line)
    return "\n".join(lines) if lines else text


def _timestamp(seconds: float, separator: str = ",") -> str:
    total_ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{millis:03d}"


def _cues_body(cues: list[dict[str, Any]], separator: str) -> str:
    blocks = []
    for index, cue in enumerate(cues, start=1):
        blocks.append(
            f"{index}\n"
            f"{_timestamp(cue['start'], separator)} --> {_timestamp(cue['end'], separator)}\n"
            f"{cue['text']}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def to_srt(cues: list[dict[str, Any]]) -> str:
    return _cues_body(cues, ",")


def write_srt(cues: list[dict[str, Any]], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_srt(cues), encoding="utf-8")
    return path


def write_vtt(cues: list[dict[str, Any]], path: str | Path) -> Path:
    # only the timestamp separator changes in WebVTT; caption text keeps its commas
    body = _cues_body(cues, ".")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("WEBVTT\n\n" + body, encoding="utf-8")
    return path


def to_json(cues: list[dict[str, Any]]) -> str:
    return json.dumps({"cues": cues}, ensure_ascii=False, indent=2)
