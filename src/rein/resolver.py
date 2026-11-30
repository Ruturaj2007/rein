from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .compositions import CompositionError, graphic_key
from .media import MediaProbe
from .models import Project
from .source_index import SourceIndex, SourceIndexLookupError, match_source_anchor
from .timecode import (
    format_time,
    offset_frames,
    parse_seconds,
    seconds_to_frames,
    split_anchor,
)

_MARKER = re.compile(r"^marker:([A-Za-z0-9_.-]+)$")
_CLIP_REF = re.compile(r"^clip:([A-Za-z0-9_.-]+)\.(start|end)$")
_FRAMES_ONLY = re.compile(r"^(\d+)f$")


class ResolveError(Exception):
    def __init__(self, code: str, path: str, message: str, hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.path = path
        self.message = message
        self.hint = hint


class _Unresolved(Exception):
    """Anchor references a clip that has not been resolved yet."""


@dataclass
class ResolvedClip:
    clip_id: str
    track_id: str
    kind: str
    media_id: str
    media_path: Path
    timeline_start: int
    duration: int
    source_in: int
    source_out: int
    speed: float = 1.0
    gain_db: float = 0.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    duck_db: float = 0.0
    duck_pad: float = 0.0
    transition_in: int = 0
    transition_kind: str = "dissolve"
    x: int = 0
    y: int = 0
    scale: float = 1.0
    opacity: float = 1.0
    composition: str | None = None
    props: dict[str, Any] = field(default_factory=dict)

    @property
    def timeline_end(self) -> int:
        return self.timeline_start + self.duration


@dataclass
class ResolvedTimeline:
    fps: int
    width: int
    height: int
    sample_rate: int
    tracks: dict[str, list[ResolvedClip]]
    markers: dict[str, int]
    duration: int
    video_track_id: str | None = None
    video_track_ids: list[str] = field(default_factory=list)
    audio_track_ids: list[str] = field(default_factory=list)
    graphic_track_ids: list[str] = field(default_factory=list)
    probes: dict[str, MediaProbe] = field(default_factory=dict)
    base_dir: Path = field(default_factory=Path)


def _base_frames(
    base: str,
    *,
    fps: int,
    media_frames: int | None,
    markers: dict[str, int],
    clip_ranges: dict[str, tuple[int, int]],
    path: str,
    source_index: SourceIndex | None = None,
    source_media: str | None = None,
    allow_source: bool = False,
) -> int:
    raw = base.strip()
    keyword = raw.lower()
    if keyword == "media.start":
        return 0
    if keyword == "media.end":
        if media_frames is None:
            raise ResolveError(
                "ANCHOR_NO_MEDIA", path, "'media.end' is only valid for clip source bounds"
            )
        return media_frames

    source = match_source_anchor(raw)
    if source is not None:
        kind, media, idx, edge = source
        if not allow_source:
            raise ResolveError(
                "SOURCE_ANCHOR_POSITION",
                path,
                f"source anchor {raw!r} can only be used as source_in/source_out",
                "timeline positions use seconds, 'marker:name', 'clip:id.start'/'clip:id.end', "
                "or 'auto'",
            )
        if source_media is not None and media != source_media:
            raise ResolveError(
                "SOURCE_ANCHOR_MEDIA",
                path,
                f"source anchor addresses media {media!r} but the clip uses {source_media!r}",
                "source anchors must address the clip's own media",
            )
        if source_index is None:
            raise ResolveError(
                "ANCHOR_NO_INDEX",
                path,
                f"cannot resolve source anchor {raw!r}: no media index found",
                "run `rein index <project.json>` first",
            )
        try:
            seconds = source_index.seconds(media, kind, idx, edge)
        except SourceIndexLookupError as exc:
            raise ResolveError(exc.code, path, exc.message, exc.hint) from None
        return seconds_to_frames(seconds, fps)

    m = _MARKER.match(raw)
    if m:
        name = m.group(1)
        if name not in markers:
            raise ResolveError(
                "UNKNOWN_MARKER", path, f"unknown marker {name!r}", "define it in project.markers"
            )
        return markers[name]

    m = _CLIP_REF.match(raw)
    if m:
        clip_id, edge = m.group(1), m.group(2)
        if clip_id not in clip_ranges:
            raise _Unresolved(clip_id)
        start, end = clip_ranges[clip_id]
        return start if edge == "start" else end

    m = _FRAMES_ONLY.match(raw)
    if m:
        return int(m.group(1))

    if keyword == "auto":
        raise ResolveError("ANCHOR_AUTO", path, "'auto' is only valid as a timeline_start")

    try:
        return seconds_to_frames(parse_seconds(raw), fps)
    except ValueError:
        raise ResolveError(
            "BAD_ANCHOR",
            path,
            f"cannot parse anchor {base!r}",
            "use absolute time ('1.5s', '00:00:12.250', '90f'), 'media.start'/'media.end', "
            "'marker:name', 'clip:id.start'/'clip:id.end', 'word:id:n.start/end', "
            "'shot:id:n.start/end', or 'auto'",
        ) from None


def resolve_anchor(
    expr: str,
    *,
    fps: int,
    media_frames: int | None = None,
    markers: dict[str, int] | None = None,
    clip_ranges: dict[str, tuple[int, int]] | None = None,
    path: str = "",
    source_index: SourceIndex | None = None,
    source_media: str | None = None,
    allow_source: bool = False,
) -> int:
    base, offset = split_anchor(expr)
    frames = _base_frames(
        base,
        fps=fps,
        media_frames=media_frames,
        markers=markers or {},
        clip_ranges=clip_ranges or {},
        path=path,
        source_index=source_index,
        source_media=source_media,
        allow_source=allow_source,
    )
    if offset:
        frames += offset_frames(offset, fps)
    return frames


def _resolve_markers(project: Project, fps: int) -> dict[str, int]:
    markers: dict[str, int] = {}
    for marker in project.markers:
        path = f"markers[{marker.name}]"
        base, _ = split_anchor(marker.at)
        if (
            _MARKER.match(base.strip())
            or _CLIP_REF.match(base.strip())
            or match_source_anchor(base)
        ):
            raise ResolveError(
                "MARKER_REF",
                path,
                "markers must use absolute time; they cannot reference markers, clips, or media",
                "use e.g. '12.5s'",
            )
        markers[marker.name] = resolve_anchor(marker.at, fps=fps, path=path)
    return markers


def resolve(
    project: Project,
    media_paths: dict[str, Path],
    probes: dict[str, MediaProbe],
    source_index: SourceIndex | None = None,
    base_dir: Path | None = None,
) -> ResolvedTimeline:
    # Absolute, always: a decided path is compared against a process's own cwd
    # further down the line (the Remotion sidecar runs with a different one, and
    # `rein render film/project.json` would otherwise resolve a graphic's cache
    # into the sidecar's directory and then not find it)
    base = Path(base_dir).resolve() if base_dir is not None else Path.cwd()
    fps = project.fps
    markers = _resolve_markers(project, fps)
    clip_ranges: dict[str, tuple[int, int]] = {}
    # why a clip was deferred: the anchor it could not resolve yet, so the final
    # refusal names the binding that stalled rather than only the clip
    deferred: dict[str, str] = {}
    resolved_by_track: dict[str, list[ResolvedClip]] = {t.id: [] for t in project.tracks}
    pending = [(track, clip) for track in project.tracks for clip in track.clips]
    total = len(pending)

    passes = 0
    progress = True
    while len(clip_ranges) < total and progress:
        passes += 1
        if passes > total + 1:
            break
        progress = False
        for track in project.tracks:
            for index, clip in enumerate(track.clips):
                if clip.id in clip_ranges:
                    continue
                path = f"tracks[{track.id}].clips[{clip.id}]"

                try:
                    if clip.timeline_start.strip().lower() == "auto":
                        previous_id = track.clips[index - 1].id if index > 0 else None
                        if previous_id is not None and previous_id not in clip_ranges:
                            continue
                        start = clip_ranges[previous_id][1] if previous_id else 0
                    else:
                        start = resolve_anchor(
                            clip.timeline_start,
                            fps=fps,
                            markers=markers,
                            clip_ranges=clip_ranges,
                            path=f"{path}.timeline_start",
                        )
                except _Unresolved:
                    continue

                if start < 0:
                    raise ResolveError(
                        "TIMELINE_NEGATIVE",
                        path,
                        f"clip {clip.id!r} starts at negative time {format_time(start, fps)}",
                    )

                composition: str | None = None
                graphic_props: dict[str, Any] = {}
                if clip.kind == "graphic":
                    duration = seconds_to_frames(float(clip.duration), fps)
                    if duration < 1:
                        raise ResolveError(
                            "ZERO_DURATION",
                            path,
                            f"graphic {clip.id!r} is shorter than one timeline frame",
                            "give the composition at least 1/fps seconds",
                        )
                    source_in, source_out = 0, duration
                    speed = 1.0
                    composition = clip.composition
                    graphic_props = dict(clip.props)
                    try:
                        key = graphic_key(
                            composition,
                            graphic_props,
                            duration_frames=duration,
                            fps=fps,
                            width=project.width,
                            height=project.height,
                        )
                    except CompositionError as exc:
                        raise ResolveError(exc.code, path, exc.message) from None
                    media_id = f"graphic:{key[:12]}"
                    media_path = base / ".rein" / "graphics" / f"{key}.webm"
                else:
                    media_frames = seconds_to_frames(probes[clip.media].duration, fps)
                    try:
                        source_in = resolve_anchor(
                            clip.source_in,
                            fps=fps,
                            media_frames=media_frames,
                            markers=markers,
                            clip_ranges=clip_ranges,
                            path=f"{path}.source_in",
                            source_index=source_index,
                            source_media=clip.media,
                            allow_source=True,
                        )
                        source_out = resolve_anchor(
                            clip.source_out,
                            fps=fps,
                            media_frames=media_frames,
                            markers=markers,
                            clip_ranges=clip_ranges,
                            path=f"{path}.source_out",
                            source_index=source_index,
                            source_media=clip.media,
                            allow_source=True,
                        )
                    except _Unresolved as exc:
                        # A `clip:` anchor is a *timeline* position, so it can
                        # only be read from a clip that already resolved. Defer
                        # rather than escape: a later pass may resolve the
                        # referenced clip (order should not decide the outcome),
                        # and if it never does the loop ends and the refusal
                        # below names this binding instead of a traceback.
                        deferred.setdefault(clip.id, str(exc.args[0]))
                        continue
                    if source_in < 0 or source_out > media_frames:
                        raise ResolveError(
                            "SOURCE_OUT_OF_BOUNDS",
                            path,
                            f"source range {format_time(source_in, fps)}-{format_time(source_out, fps)} "
                            f"exceeds media {clip.media!r} duration {format_time(media_frames, fps)}",
                            "'media.start' / 'media.end' or clamp within the media duration",
                        )
                    if source_out <= source_in:
                        raise ResolveError(
                            "ZERO_DURATION",
                            path,
                            f"source_out ({format_time(source_out, fps)}) must be after "
                            f"source_in ({format_time(source_in, fps)})",
                        )

                    speed = float(getattr(clip, "speed", 1.0))
                    duration = int(round((source_out - source_in) / speed))
                    if duration < 1:
                        raise ResolveError(
                            "ZERO_DURATION",
                            path,
                            f"clip {clip.id!r} is shorter than one timeline frame at {speed}x",
                            "use a slower speed or a longer source range",
                        )
                    media_id = clip.media
                    media_path = media_paths[clip.media]
                transition_seconds = float(getattr(clip, "transition_in", 0.0))
                transition_frames = seconds_to_frames(transition_seconds, fps)
                if transition_seconds > 0 and transition_frames < 1:
                    # a blend shorter than a frame is still a request; let the
                    # validator say it is too short rather than drop it silently
                    transition_frames = 1
                resolved_by_track[track.id].append(
                    ResolvedClip(
                        clip_id=clip.id,
                        track_id=track.id,
                        kind=clip.kind,
                        media_id=media_id,
                        media_path=media_path,
                        timeline_start=start,
                        duration=duration,
                        source_in=source_in,
                        source_out=source_out,
                        speed=speed,
                        gain_db=float(getattr(clip, "gain_db", 0.0)),
                        fade_in=float(getattr(clip, "fade_in", 0.0)),
                        fade_out=float(getattr(clip, "fade_out", 0.0)),
                        duck_db=float(getattr(clip, "duck_db", 0.0)),
                        duck_pad=float(getattr(clip, "duck_pad", 0.0)),
                        transition_in=transition_frames,
                        transition_kind=str(
                            getattr(clip, "transition_kind", "dissolve")
                        ),
                        x=int(getattr(clip, "x", 0)),
                        y=int(getattr(clip, "y", 0)),
                        scale=float(getattr(clip, "scale", 1.0)),
                        opacity=float(getattr(clip, "opacity", 1.0)),
                        composition=composition,
                        props=graphic_props,
                    )
                )
                clip_ranges[clip.id] = (start, start + duration)
                progress = True

    unresolved = [clip.id for _, clip in pending if clip.id not in clip_ranges]
    if unresolved:
        # A clip can stall on its own timeline_start (a cycle or a typo) or on a
        # `clip:` anchor in a source bound; say which, so the reader is not sent
        # hunting through every anchor of a clip that has only one bad one.
        stuck = [
            f"{clip_id}'s source_in/source_out references clip {deferred[clip_id]!r}, "
            "which never resolves"
            for clip_id in sorted(unresolved)
            if clip_id in deferred
        ]
        hint = "check for cyclic clip:<id> references or unknown clip ids"
        if stuck:
            hint = (
                "a source_in/source_out cannot use 'clip:<id>' of itself or of a clip "
                "that never resolves; use 'media.start'/'media.end', seconds, or a "
                "'word:'/'shot:' anchor"
            )
        raise ResolveError(
            "UNRESOLVABLE_ANCHORS",
            "tracks",
            f"could not resolve clips: {', '.join(sorted(unresolved))}"
            + (f" — {'; '.join(stuck)}" if stuck else ""),
            hint,
        )

    for track_id in resolved_by_track:
        resolved_by_track[track_id].sort(key=lambda c: c.timeline_start)

    video_track_ids = [t.id for t in project.tracks if t.kind == "video"]
    audio_track_ids = [t.id for t in project.tracks if t.kind == "audio"]
    graphic_track_ids = [t.id for t in project.tracks if t.kind == "graphics"]
    total_duration = max(
        (
            clip.timeline_end
            for tid in video_track_ids + graphic_track_ids
            for clip in resolved_by_track[tid]
        ),
        default=0,
    )

    return ResolvedTimeline(
        fps=fps,
        width=project.width,
        height=project.height,
        sample_rate=project.sample_rate,
        tracks=resolved_by_track,
        markers=markers,
        duration=total_duration,
        video_track_id=video_track_ids[0] if video_track_ids else None,
        video_track_ids=video_track_ids,
        audio_track_ids=audio_track_ids,
        graphic_track_ids=graphic_track_ids,
        probes=probes,
        base_dir=base,
    )
