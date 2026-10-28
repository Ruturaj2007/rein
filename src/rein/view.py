"""Serializable views of project state for tools, the agent, and the CLI."""

from __future__ import annotations

from typing import Any

from .models import Project
from .resolver import ResolvedTimeline
from .validator import Issue


def seconds(frame: int, fps: int) -> float:
    return round(frame / fps, 3) if fps else 0.0


def timeline_payload(project: Project, resolved: ResolvedTimeline) -> dict[str, Any]:
    """Compact timeline: times in seconds, anchors preserved for provenance."""
    by_id = {clip.id: clip for track in project.tracks for clip in track.clips}
    tracks: list[dict[str, Any]] = []
    for track in project.tracks:
        clips: list[dict[str, Any]] = []
        for clip in resolved.tracks.get(track.id, []):
            source = by_id.get(clip.clip_id)
            entry: dict[str, Any] = {
                "id": clip.clip_id,
                "kind": clip.kind,
                "media": clip.composition if clip.kind == "graphic" else clip.media_id,
                "start": seconds(clip.timeline_start, resolved.fps),
                "end": seconds(clip.timeline_end, resolved.fps),
                "source_in": seconds(clip.source_in, resolved.fps),
                "source_out": seconds(clip.source_out, resolved.fps),
                "speed": clip.speed,
                "fade_in": clip.fade_in,
                "fade_out": clip.fade_out,
                "anchor_in": getattr(source, "source_in", None) if source else None,
                "anchor_out": getattr(source, "source_out", None) if source else None,
            }
            if clip.kind == "audio":
                entry["gain_db"] = clip.gain_db
                entry["duck_db"] = clip.duck_db
                entry["duck_pad"] = clip.duck_pad
            else:
                entry["transition_in"] = seconds(clip.transition_in, resolved.fps)
                entry["transition_kind"] = clip.transition_kind
                entry["x"] = clip.x
                entry["y"] = clip.y
                entry["scale"] = clip.scale
                entry["opacity"] = clip.opacity
            if clip.kind == "graphic":
                entry["composition"] = clip.composition
                entry["props"] = clip.props
                entry["duration"] = seconds(clip.duration, resolved.fps)
                entry["anchor_in"] = None
                entry["anchor_out"] = None
            clips.append(entry)
        tracks.append({"id": track.id, "kind": track.kind, "clips": clips})

    return {
        "name": project.name,
        "fps": resolved.fps,
        "width": resolved.width,
        "height": resolved.height,
        "duration": seconds(resolved.duration, resolved.fps),
        "tracks": tracks,
        "markers": {
            name: seconds(frame, resolved.fps) for name, frame in resolved.markers.items()
        },
        "media": [
            {"id": media.id, "path": media.path, "kind": media.kind}
            for media in project.media
        ],
    }


def issues_payload(issues: list[Issue]) -> list[dict[str, str]]:
    return [
        {
            "code": issue.code,
            "path": issue.path,
            "message": issue.message,
            **({"hint": issue.hint} if issue.hint else {}),
        }
        for issue in issues
    ]
