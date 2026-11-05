from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .compositions import CompositionError, normalize_props
from .media import MediaError, MediaProbe, probe as default_probe
from .models import AudioClip, Project
from .resolver import ResolveError, ResolvedTimeline, resolve
from .source_index import SourceIndex
from .timecode import format_time, seconds_to_frames


@dataclass
class Issue:
    code: str
    path: str
    message: str
    hint: str | None = None
    severity: str = "error"


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)
    resolved: ResolvedTimeline | None = None

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors


def _check_unique(report: Report, ids: list[str], path: str, code: str) -> None:
    seen: set[str] = set()
    for item in ids:
        if item in seen:
            report.issues.append(
                Issue(code, path, f"duplicate id {item!r}", "ids must be unique")
            )
        seen.add(item)


def validate(
    project: Project,
    base_dir: Path,
    probe_fn: Callable[[Path], MediaProbe] = default_probe,
) -> Report:
    report = Report()

    def err(code: str, path: str, message: str, hint: str | None = None) -> None:
        report.issues.append(Issue(code, path, message, hint))

    def warn(code: str, path: str, message: str, hint: str | None = None) -> None:
        report.issues.append(Issue(code, path, message, hint, severity="warning"))

    if not (1 <= project.fps <= 120):
        err("PROJECT_FPS", "fps", f"fps must be between 1 and 120, got {project.fps}")
    if project.width <= 0 or project.height <= 0:
        err("PROJECT_SIZE", "width/height", "output dimensions must be positive")
    elif project.width % 2 or project.height % 2:
        err(
            "PROJECT_SIZE",
            "width/height",
            "output dimensions must be even for H.264",
            "e.g. 1920x1080",
        )
    if not (8000 <= project.sample_rate <= 192000):
        err(
            "PROJECT_SAMPLE_RATE",
            "sample_rate",
            f"sample_rate must be between 8000 and 192000, got {project.sample_rate}",
        )

    _check_unique(report, [m.id for m in project.media], "media", "DUP_MEDIA_ID")
    _check_unique(report, [m.name for m in project.markers], "markers", "DUP_MARKER")
    _check_unique(report, [t.id for t in project.tracks], "tracks", "DUP_TRACK_ID")
    _check_unique(
        report, [c.id for t in project.tracks for c in t.clips], "tracks", "DUP_CLIP_ID"
    )

    probes: dict[str, MediaProbe] = {}
    paths: dict[str, Path] = {}
    for media in project.media:
        path = (base_dir / media.path).resolve()
        paths[media.id] = path
        if not path.exists():
            err(
                "MEDIA_MISSING",
                f"media[{media.id}]",
                f"file not found: {path}",
                "paths are relative to the project file",
            )
            continue
        try:
            info = probe_fn(path)
        except MediaError as exc:
            err("MEDIA_UNREADABLE", f"media[{media.id}]", str(exc))
            continue
        if media.kind == "video" and not info.has_video:
            err("MEDIA_KIND", f"media[{media.id}]", "declared as video but has no video stream")
        if media.kind == "audio" and not info.has_audio:
            err("MEDIA_KIND", f"media[{media.id}]", "declared as audio but has no audio stream")
        probes[media.id] = info

    video_tracks = [track for track in project.tracks if track.kind == "video"]
    for track in project.tracks:
        if not track.clips:
            warn("EMPTY_TRACK", f"tracks[{track.id}]", "track has no clips")
        for clip in track.clips:
            cpath = f"tracks[{track.id}].clips[{clip.id}]"
            expected = {"video": "video", "audio": "audio", "graphics": "graphic"}[
                track.kind
            ]
            if clip.kind != expected:
                err(
                    "TRACK_KIND_MISMATCH",
                    cpath,
                    f"{clip.kind} clip on a {track.kind} track",
                )
            if clip.kind == "graphic":
                try:
                    normalize_props(clip.composition, clip.props)
                except CompositionError as exc:
                    err(exc.code, cpath, exc.message)
                continue
            if clip.media not in paths:
                err(
                    "UNKNOWN_MEDIA",
                    cpath,
                    f"clip references unknown media {clip.media!r}",
                    "add it to project.media",
                )
            elif clip.media in probes:
                info = probes[clip.media]
                if clip.kind == "video" and not info.has_audio:
                    warn(
                        "MEDIA_NO_AUDIO",
                        cpath,
                        f"media {clip.media!r} has no audio; silence will be inserted",
                    )
                if isinstance(clip, AudioClip) and clip.gain_db > 0:
                    warn(
                        "GAIN_POSITIVE",
                        cpath,
                        f"gain {clip.gain_db:+.1f} dB may clip",
                        "keep music under 0 dB",
                    )

    if video_tracks and not video_tracks[0].clips:
        err(
            "BASE_TRACK_EMPTY",
            f"tracks[{video_tracks[0].id}]",
            "the first video track is the base layer and needs at least one clip",
            "put the bed picture on the first video track; later tracks are overlays",
        )
    if len([t for t in project.tracks if t.kind == "audio"]) > 1:
        err("UNSUPPORTED_LAYOUT", "tracks", "v1 supports at most one audio (music) track")
    if len([t for t in project.tracks if t.kind == "graphics"]) > 1:
        err("UNSUPPORTED_LAYOUT", "tracks", "v1 supports at most one graphics track")
    if not any(c.kind == "video" for t in project.tracks for c in t.clips):
        # A project with media in it and nothing placed yet is a normal working
        # state: an import lands the media and its clip together, and undo has
        # to be able to walk back to an empty timeline. What actually needs
        # protecting is the render, so this warns here and the renderer refuses
        # an empty picture at the point where it matters.
        warn(
            "NO_VIDEO_CLIPS",
            "tracks",
            "there are no video clips yet, so there is nothing to render",
            "`rein first-cut` lays everything imported end to end",
        )

    if report.errors:
        return report

    source_index = SourceIndex.open(base_dir)
    try:
        resolved = resolve(
            project, paths, probes, source_index=source_index, base_dir=base_dir
        )
    except ResolveError as exc:
        err(exc.code, exc.path, exc.message, exc.hint)
        return report
    finally:
        if source_index is not None:
            source_index.close()

    for track_id, clips in resolved.tracks.items():
        for earlier, later in zip(clips, clips[1:]):
            if later.timeline_start < earlier.timeline_end:
                overlap = earlier.timeline_end - later.timeline_start
                err(
                    "TRACK_OVERLAP",
                    f"tracks[{track_id}].clips[{later.clip_id}]",
                    f"starts at {format_time(later.timeline_start, resolved.fps)} but "
                    f"{earlier.clip_id!r} ends at {format_time(earlier.timeline_end, resolved.fps)} "
                    f"(overlap {format_time(overlap, resolved.fps)})",
                    f"set timeline_start to {format_time(earlier.timeline_end, resolved.fps)} or later",
                )

    base_id = resolved.video_track_id
    for track_id, clips in resolved.tracks.items():
        is_base = track_id == base_id
        for clip in clips:
            if clip.kind != "video":
                continue
            path = f"tracks[{track_id}].clips[{clip.clip_id}]"
            laid_out = (
                clip.x != 0
                or clip.y != 0
                or clip.scale != 1.0
                or clip.opacity != 1.0
            )
            if is_base and laid_out:
                err(
                    "LAYOUT_ON_BASE",
                    path,
                    "the first video track is the full-frame bed, so x/y/scale/opacity "
                    "have nothing to composite over",
                    "move this clip to a later video track to place it over the picture",
                )
            if not is_base and clip.transition_in > 0:
                err(
                    "TRANSITION_ON_OVERLAY",
                    path,
                    "overlay clips are composited one by one, so they cannot blend "
                    "with the clip before them",
                    "set transition_in to 0; transitions join clips on the base track",
                )

    video_id = resolved.video_track_id
    video_clips = resolved.tracks.get(video_id, []) if video_id else []
    for index, incoming in enumerate(video_clips):
        d = incoming.transition_in
        if d <= 0:
            continue
        path = f"tracks[{video_id}].clips[{incoming.clip_id}]"
        if index == 0:
            err(
                "TRANSITION_NOT_JOINED",
                path,
                f"clip {incoming.clip_id!r} starts the video track, so there is no cut to "
                f"dissolve from",
                "transition_in belongs on the incoming half of a cut; set it to 0 here",
            )
            continue
        outgoing = video_clips[index - 1]
        if outgoing.timeline_end != incoming.timeline_start:
            err(
                "TRANSITION_NOT_JOINED",
                path,
                f"a transition needs the clips to meet: {outgoing.clip_id!r} ends at "
                f"{format_time(outgoing.timeline_end, resolved.fps)} but "
                f"{incoming.clip_id!r} starts at "
                f"{format_time(incoming.timeline_start, resolved.fps)}",
                f"set timeline_start to "
                f"{format_time(outgoing.timeline_end, resolved.fps)} or drop the transition",
            )
            continue
        if d < 2:
            err(
                "TRANSITION_TOO_SHORT",
                path,
                f"transition_in is {d} frame at {resolved.fps} fps",
                f"a transition needs at least two frames; try {2 / resolved.fps:.3f}s",
            )
            continue
        shortest = min(outgoing.duration, incoming.duration)
        if d > shortest:
            err(
                "TRANSITION_TOO_LONG",
                path,
                f"transition_in is {format_time(d, resolved.fps)} but the cut joins clips of "
                f"{format_time(outgoing.duration, resolved.fps)} and "
                f"{format_time(incoming.duration, resolved.fps)}",
                "a transition can be no longer than either clip; "
                f"use {format_time(shortest, resolved.fps)} or less",
            )
            continue
        if incoming.fade_in > 0 or outgoing.fade_out > 0:
            named = []
            if outgoing.fade_out > 0:
                named.append(f"{outgoing.clip_id!r} fades out")
            if incoming.fade_in > 0:
                named.append(f"{incoming.clip_id!r} fades in")
            err(
                "TRANSITION_FADE_CONFLICT",
                path,
                f"a transition and a dip to black both claim this cut: {', '.join(named)}",
                "a transition already blends the two clips; drop the fade at this edge",
            )
            continue
        # the blend is centred on the cut, so both clips give up half of it
        # as handle: the outgoing clip plays past its out point, the incoming
        # one starts before its in point
        head, tail = d // 2, d - d // 2
        after = math.ceil(tail * outgoing.speed)
        before = math.ceil(head * incoming.speed)
        out_frames = seconds_to_frames(
            resolved.probes[outgoing.media_id].duration, resolved.fps
        )
        in_frames = seconds_to_frames(
            resolved.probes[incoming.media_id].duration, resolved.fps
        )
        if outgoing.source_out + after > out_frames:
            err(
                "TRANSITION_NO_HANDLE",
                path,
                f"the transition needs {after} source frames of handle after "
                f"{outgoing.clip_id!r}'s out point, but its media runs out after "
                f"{format_time(out_frames - outgoing.source_out, resolved.fps)}",
                "trim the outgoing clip a little earlier, or shorten the transition",
            )
        if incoming.source_in - before < 0:
            err(
                "TRANSITION_NO_HANDLE",
                path,
                f"the transition needs {before} source frames of handle before "
                f"{incoming.clip_id!r}'s in point, but only "
                f"{format_time(incoming.source_in, resolved.fps)} of media comes before it",
                "trim the incoming clip a little later, or shorten the transition",
            )

    for clips in resolved.tracks.values():
        for clip in clips:
            fades = clip.fade_in + clip.fade_out
            if fades <= 0:
                continue
            fade_frames = int(round(fades * resolved.fps))
            if fade_frames >= clip.duration:
                err(
                    "FADE_TOO_LONG",
                    f"tracks[{clip.track_id}].clips[{clip.clip_id}]",
                    f"fade_in + fade_out is {fades:.3f}s but the clip is only "
                    f"{format_time(clip.duration, resolved.fps)} long",
                    "shorten the fades or the clip",
                )

    for name, frame in resolved.markers.items():
        if frame > resolved.duration:
            warn(
                "MARKER_AFTER_END",
                f"markers[{name}]",
                f"marker at {format_time(frame, resolved.fps)} is after the timeline end "
                f"({format_time(resolved.duration, resolved.fps)})",
            )

    if report.errors:
        return report
    report.resolved = resolved
    return report
