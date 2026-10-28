from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .media import MediaError, MediaProbe, probe as default_probe
from .models import AudioClip, Project
from .resolver import ResolveError, ResolvedTimeline, resolve
from .source_index import SourceIndex
from .timecode import format_time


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

    video_track_count = 0
    for track in project.tracks:
        if track.kind == "video":
            video_track_count += 1
        if not track.clips:
            warn("EMPTY_TRACK", f"tracks[{track.id}]", "track has no clips")
        for clip in track.clips:
            cpath = f"tracks[{track.id}].clips[{clip.id}]"
            expected = "video" if track.kind == "video" else "audio"
            if clip.kind != expected:
                err(
                    "TRACK_KIND_MISMATCH",
                    cpath,
                    f"{clip.kind} clip on a {track.kind} track",
                )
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

    if video_track_count != 1:
        err(
            "UNSUPPORTED_LAYOUT",
            "tracks",
            f"v1 needs exactly one video track, found {video_track_count}",
        )
    if len([t for t in project.tracks if t.kind == "audio"]) > 1:
        err("UNSUPPORTED_LAYOUT", "tracks", "v1 supports at most one audio (music) track")
    if not any(c.kind == "video" for t in project.tracks for c in t.clips):
        err("NO_VIDEO_CLIPS", "tracks", "project has no video clips")

    if report.errors:
        return report

    source_index = SourceIndex.open(base_dir)
    try:
        resolved = resolve(project, paths, probes, source_index=source_index)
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
