"""Agent-facing tools for reading and editing the timeline.

One registry powers the agent loop and the MCP server. Read tools wrap the
index queries; edit tools are thin wrappers over `EditSession`, so every
change is validated, logged, and undoable.

Edits accept *anchors*, not invented timestamps: seconds, 'media.start/end',
'marker:name', 'clip:id.end', and 'word:<media>:<n>.start/end' /
'shot:<media>:<n>.start/end' for source bounds.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable

from .comments import CommentError
from .comments import add_comment as create_comment
from .comments import read_comments
from .comments import set_resolved as resolve_comment_record
from .compositions import COMPOSITIONS, CompositionError, normalize_props
from .cuts import filler_map
from .cuts import min_keep_frames
from .cuts import pause_map
from .cuts import speech_segments
from .duck import build_windows
from .media import MediaProbe, probe as default_probe
from .project import ProjectFileError, load_project
from .session import EditSession
from .timecode import format_time
from .timecode import seconds_to_frames
from .tools import (
    ToolError,
    get_context,
    get_overview,
    get_shots,
    get_silences,
    get_beats,
    search_transcript,
    view_frames,
)
from .validator import validate
from .view import issues_payload, timeline_payload

_ANCHOR_DOC = (
    "Anchor string. Absolute: '1.5s', '00:00:12.250', '90f'. "
    "Source bounds also accept 'media.start'/'media.end', "
    "'word:<media>:<n>.start|end', 'shot:<media>:<n>.start|end'. "
    "Timeline positions also accept 'auto', 'marker:<name>', 'clip:<id>.start|end'. "
    "Optional offsets: '+0.5s', '-2f', '+100ms'."
)


def _anchor(value: Any, default: str | None = None) -> str:
    if value is None:
        if default is None:
            raise ToolError("BAD_ARGS", "a time anchor is required")
        return default
    if isinstance(value, (int, float)):
        return f"{value}s"
    return str(value)


def _int(value: Any, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ToolError("BAD_ARGS", f"expected a number, got {value!r}") from None


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ToolError("BAD_ARGS", f"expected a number, got {value!r}") from None


def _whole(value: Any, name: str) -> int:
    """Canvas pixels are whole numbers; refuse to silently truncate a fraction."""
    number = _float_or_none(value)
    if number is None or number != int(number):
        raise ToolError(
            "BAD_ARGS", f"{name} must be a whole number of pixels, got {value!r}"
        )
    return int(number)


class ToolBox:
    def __init__(
        self,
        project_path: Path,
        session: EditSession | None,
        probe_fn: Callable[[Path], MediaProbe] = default_probe,
    ):
        self.project_path = Path(project_path)
        self.session = session
        self.probe_fn = probe_fn

    # -- plumbing ----------------------------------------------------------

    def _edit(
        self, op: str, args: dict[str, Any], *, note: str | None = None
    ) -> dict[str, Any]:
        if self.session is None:
            raise ToolError(
                "READ_ONLY", "this tool surface is read-only", "run the agent to make edits"
            )
        return self.session.apply(op, args, note=note)

    def _next_clip_id(self) -> str:
        project = load_project(self.project_path)
        existing = {clip.id for track in project.tracks for clip in track.clips}
        number = 1
        while f"c{number}" in existing:
            number += 1
        return f"c{number}"

    def _markers(self) -> list[dict[str, str]]:
        project = load_project(self.project_path)
        return [marker.model_dump(mode="json") for marker in project.markers]

    # -- reads -------------------------------------------------------------

    def get_timeline(self) -> dict[str, Any]:
        if self.session is not None:
            return self.session.timeline()
        project = load_project(self.project_path)
        report = validate(project, self.project_path.parent, probe_fn=self.probe_fn)
        if not report.ok or report.resolved is None:
            return {"ok": False, "errors": issues_payload(report.errors)}
        return {
            "ok": True,
            "timeline": timeline_payload(project, report.resolved),
            "warnings": issues_payload(report.warnings),
        }

    def get_digest(self) -> dict[str, Any]:
        return get_overview(self.project_path)

    def search(self, query: str, media: str | None = None, limit: int = 8) -> dict[str, Any]:
        return search_transcript(self.project_path, query, media=media, limit=_int(limit, 8))

    def context(self, address: str, before: int = 3, after: int = 3) -> dict[str, Any]:
        return get_context(
            self.project_path, address, before=_int(before, 3), after=_int(after, 3)
        )

    def shots(
        self,
        media: str | None = None,
        start_s: float | None = None,
        end_s: float | None = None,
        limit: int = 30,
    ) -> dict[str, Any]:
        return get_shots(
            self.project_path,
            media=media,
            start_s=_float_or_none(start_s),
            end_s=_float_or_none(end_s),
            limit=_int(limit, 30),
        )

    def silences(
        self, media: str | None = None, min_s: float = 0.7, limit: int = 20
    ) -> dict[str, Any]:
        return get_silences(
            self.project_path,
            media=media,
            min_s=_float_or_none(min_s) or 0.7,
            limit=_int(limit, 20),
        )

    def beats(
        self,
        media: str | None = None,
        start_s: float | None = None,
        end_s: float | None = None,
        limit: int = 60,
    ) -> dict[str, Any]:
        return get_beats(
            self.project_path,
            media=media,
            start_s=_float_or_none(start_s),
            end_s=_float_or_none(end_s),
            limit=_int(limit, 60),
        )

    def frames(self, media: str, at_s: float, count: int = 4) -> dict[str, Any]:
        return view_frames(
            self.project_path, media, _float_or_none(at_s) or 0.0, count=_int(count, 4)
        )

    def list_compositions(self) -> dict[str, Any]:
        """The built-in graphic compositions and the props each one accepts."""
        return {
            "compositions": [
                {
                    "id": name,
                    "label": spec["label"],
                    "description": spec["description"],
                    "props": spec["props"],
                }
                for name, spec in COMPOSITIONS.items()
            ]
        }

    # -- edits -------------------------------------------------------------

    def get_comments(self, include_resolved: bool = False) -> dict[str, Any]:
        return {
            "ok": True,
            "comments": read_comments(
                self.project_path, include_resolved=bool(include_resolved)
            ),
        }

    def add_comment(self, at: Any, text: str) -> dict[str, Any]:
        if self.session is None:
            raise ToolError(
                "READ_ONLY", "this tool surface is read-only", "run the agent to make edits"
            )
        try:
            comment = create_comment(
                self.project_path,
                float(at),
                str(text),
                author=self.session.author,
            )
        except CommentError as exc:
            raise ToolError(exc.code, exc.message) from None
        return {"ok": True, "comment": comment}

    def resolve_comment(self, id: str, resolved: bool = True) -> dict[str, Any]:
        if self.session is None:
            raise ToolError(
                "READ_ONLY", "this tool surface is read-only", "run the agent to make edits"
            )
        try:
            comment = resolve_comment_record(
                self.project_path, str(id), bool(resolved), author=self.session.author
            )
        except CommentError as exc:
            raise ToolError(exc.code, exc.message) from None
        return {"ok": True, "comment": comment}

    def add_clip(
        self,
        track: str,
        media: str,
        source_in: Any = None,
        source_out: Any = None,
        timeline_start: Any = "auto",
        gain_db: Any = None,
        fade_in: Any = None,
        fade_out: Any = None,
        speed: Any = None,
        duck_db: Any = None,
        duck_pad: Any = None,
        x: Any = None,
        y: Any = None,
        scale: Any = None,
        opacity: Any = None,
    ) -> dict[str, Any]:
        project = load_project(self.project_path)
        entry = next((item for item in project.media if item.id == media), None)
        if entry is None:
            available = ", ".join(item.id for item in project.media) or "none"
            raise ToolError(
                "NO_MEDIA", f"media {media!r} is not in the project", f"available: {available}"
            )
        clip: dict[str, Any] = {
            "kind": entry.kind,
            "id": self._next_clip_id(),
            "media": media,
            "source_in": _anchor(source_in, "media.start"),
            "source_out": _anchor(source_out, "media.end"),
            "timeline_start": _anchor(timeline_start, "auto"),
        }
        if speed is not None:
            clip["speed"] = _float_or_none(speed)
        for key, value in (("fade_in", fade_in), ("fade_out", fade_out)):
            if value is not None:
                clip[key] = _float_or_none(value)
        if entry.kind == "audio" and gain_db is not None:
            clip["gain_db"] = _float_or_none(gain_db)
        if entry.kind == "audio":
            for key, value in (("duck_db", duck_db), ("duck_pad", duck_pad)):
                if value is not None:
                    clip[key] = _float_or_none(value)
        if entry.kind == "video":
            for key, value in (("x", x), ("y", y)):
                if value is not None:
                    clip[key] = _whole(value, key)
            for key, value in (("scale", scale), ("opacity", opacity)):
                if value is not None:
                    clip[key] = _float_or_none(value)
        return self._edit("add_clip", {"track": track, "clip": clip})

    def trim_clip(
        self,
        track: str,
        clip_id: str,
        source_in: Any = None,
        source_out: Any = None,
    ) -> dict[str, Any]:
        if source_in is None and source_out is None:
            raise ToolError("BAD_ARGS", "trim_clip needs source_in and/or source_out")
        args: dict[str, Any] = {"track": track, "clip_id": clip_id}
        if source_in is not None:
            args["source_in"] = _anchor(source_in)
        if source_out is not None:
            args["source_out"] = _anchor(source_out)
        return self._edit("trim_clip", args)

    def trim_head(
        self,
        track: str,
        clip_id: str,
        source_in: Any,
        timeline_start: Any,
    ) -> dict[str, Any]:
        return self._edit(
            "trim_head",
            {
                "track": track,
                "clip_id": clip_id,
                "source_in": _anchor(source_in),
                "timeline_start": _anchor(timeline_start),
            },
        )

    def move_clip(self, track: str, clip_id: str, timeline_start: Any) -> dict[str, Any]:
        return self._edit(
            "move_clip",
            {"track": track, "clip_id": clip_id, "timeline_start": _anchor(timeline_start)},
        )

    def remove_clip(self, track: str, clip_id: str) -> dict[str, Any]:
        return self._edit("remove_clip", {"track": track, "clip_id": clip_id})

    def set_speed(self, track: str, clip_id: str, speed: Any) -> dict[str, Any]:
        value = _float_or_none(speed)
        if value is None:
            raise ToolError("BAD_ARGS", "set_speed needs speed")
        return self._edit(
            "set_speed", {"track": track, "clip_id": clip_id, "speed": value}
        )

    def set_audio(self, track: str, clip_id: str, gain_db: Any) -> dict[str, Any]:
        value = _float_or_none(gain_db)
        if value is None:
            raise ToolError("BAD_ARGS", "set_audio needs gain_db")
        return self._edit("set_audio", {"track": track, "clip_id": clip_id, "gain_db": value})

    def set_fade(
        self,
        track: str,
        clip_id: str,
        fade_in: Any = None,
        fade_out: Any = None,
    ) -> dict[str, Any]:
        """Ramp a clip in from / out to black (video) and silence (audio)."""
        args: dict[str, Any] = {"track": track, "clip_id": clip_id}
        for key, value in (("fade_in", fade_in), ("fade_out", fade_out)):
            if value is not None:
                args[key] = _float_or_none(value)
        if len(args) == 2:
            raise ToolError("BAD_ARGS", "set_fade needs fade_in or fade_out")
        return self._edit("set_fade", args)

    def set_transition(
        self,
        track: str,
        clip_id: str,
        transition_in: Any = None,
        transition_kind: Any = None,
    ) -> dict[str, Any]:
        """Blend a clip's head with the clip before it, centred on the cut."""
        args: dict[str, Any] = {"track": track, "clip_id": clip_id}
        if transition_in is not None:
            args["transition_in"] = _float_or_none(transition_in)
        if transition_kind is not None:
            if transition_kind not in ("dissolve", "wipe"):
                raise ToolError(
                    "BAD_ARGS",
                    f"transition_kind is 'dissolve' or 'wipe', got {transition_kind!r}",
                )
            args["transition_kind"] = transition_kind
        if len(args) == 2:
            raise ToolError(
                "BAD_ARGS", "set_transition needs transition_in or transition_kind"
            )
        return self._edit("set_transition", args)

    def set_layout(
        self,
        track: str,
        clip_id: str,
        x: Any = None,
        y: Any = None,
        scale: Any = None,
        opacity: Any = None,
    ) -> dict[str, Any]:
        """Place an overlay clip on the canvas; x/y are pixels, scale is a width."""
        args: dict[str, Any] = {"track": track, "clip_id": clip_id}
        for key, value in (("x", x), ("y", y)):
            if value is not None:
                args[key] = _whole(value, key)
        for key, value in (("scale", scale), ("opacity", opacity)):
            if value is not None:
                args[key] = _float_or_none(value)
        if len(args) == 2:
            raise ToolError("BAD_ARGS", "set_layout needs x, y, scale or opacity")
        return self._edit("set_layout", args)

    def set_graphic(
        self,
        track: str,
        clip_id: str,
        composition: Any = None,
        props: Any = None,
        duration: Any = None,
    ) -> dict[str, Any]:
        """Rewrite a graphic's composition, props or on-screen duration."""
        args: dict[str, Any] = {"track": track, "clip_id": clip_id}
        if composition is not None:
            if not isinstance(composition, str) or not composition.strip():
                raise ToolError("BAD_ARGS", "composition must be a non-empty string")
            args["composition"] = composition.strip()
        if props is not None:
            if not isinstance(props, dict):
                raise ToolError("BAD_ARGS", "props must be an object")
            args["props"] = props
        if duration is not None:
            args["duration"] = _float_or_none(duration)
        if len(args) == 2:
            raise ToolError("BAD_ARGS", "set_graphic needs composition, props or duration")
        return self._edit("set_graphic", args)

    def add_graphic(
        self,
        composition: Any,
        props: Any = None,
        track: Any = None,
        timeline_start: Any = "auto",
        duration: Any = 3.0,
        fade_in: Any = None,
        fade_out: Any = None,
        x: Any = None,
        y: Any = None,
        scale: Any = None,
        opacity: Any = None,
    ) -> dict[str, Any]:
        """Add a procedural graphic (title, lower third) above the picture."""
        if not isinstance(composition, str) or not composition.strip():
            raise ToolError("BAD_ARGS", "composition must be one of the ids from list_compositions")
        try:
            canonical = normalize_props(composition.strip(), props)
        except CompositionError as exc:
            raise ToolError(exc.code, exc.message) from None
        project = load_project(self.project_path)
        if track is None:
            existing = next(
                (item for item in project.tracks if item.kind == "graphics"), None
            )
            track = existing.id if existing is not None else "graphics"
        seconds = _float_or_none(duration)
        if seconds is None or seconds <= 0:
            raise ToolError("BAD_ARGS", "duration is a number of seconds above 0")
        clip: dict[str, Any] = {
            "kind": "graphic",
            "id": self._next_clip_id(),
            "composition": composition.strip(),
            "props": canonical,
            "timeline_start": _anchor(timeline_start, "auto"),
            "duration": seconds,
        }
        for key, value in (("fade_in", fade_in), ("fade_out", fade_out)):
            if value is not None:
                clip[key] = _float_or_none(value)
        for key, value in (("x", x), ("y", y)):
            if value is not None:
                clip[key] = _whole(value, key)
        for key, value in (("scale", scale), ("opacity", opacity)):
            if value is not None:
                clip[key] = _float_or_none(value)
        return self._edit(
            "add_graphic",
            {"track": track, "clip": clip},
            note=f"add {composition.strip()} graphic",
        )

    def set_duck(
        self,
        track: str,
        clip_id: str,
        duck_db: Any = None,
        duck_pad: Any = None,
    ) -> dict[str, Any]:
        """Pull a music clip down while the picture carries speech."""
        args: dict[str, Any] = {"track": track, "clip_id": clip_id}
        for key, value in (("duck_db", duck_db), ("duck_pad", duck_pad)):
            if value is not None:
                args[key] = _float_or_none(value)
        if len(args) == 2:
            raise ToolError("BAD_ARGS", "set_duck needs duck_db or duck_pad")
        project = load_project(self.project_path)
        track_entry = next((item for item in project.tracks if item.id == track), None)
        if track_entry is None or track_entry.kind != "audio":
            raise ToolError("BAD_ARGS", f"{track!r} is not an audio track, so it cannot duck")
        if (args.get("duck_db") or 0) < 0 and not build_windows(self.project_path):
            raise ToolError(
                "NO_SPEECH_TO_DUCK",
                "nothing in the timeline has an indexed voice to step back for",
                "run `rein index`, or set duck_db 0 to keep music at full level",
            )
        return self._edit("set_duck", args)

    def _tighten_scope(self, track: str, clip_id: Any):
        """What a tighten will touch: the project, the clips asked for, their placement."""
        clip_id = None if clip_id is None else str(clip_id)
        project = load_project(self.project_path)
        entry = next((item for item in project.tracks if item.id == track), None)
        if entry is None:
            available = ", ".join(item.id for item in project.tracks) or "none"
            raise ToolError(
                "NO_TRACK", f"track {track!r} does not exist", f"available: {available}"
            )
        wanted = [clip for clip in entry.clips if clip_id is None or clip.id == clip_id]
        if not wanted:
            raise ToolError(
                "NO_CLIP",
                f"clip {clip_id!r} is not on track {track!r}",
                "clip ids are listed by `get_timeline`",
            )
        report = validate(project, self.project_path.parent, probe_fn=self.probe_fn)
        if not report.ok or report.resolved is None:
            first = report.errors[0]
            raise ToolError(first.code, first.message, first.hint)
        resolved = {clip.clip_id: clip for clip in report.resolved.tracks[track]}
        return project, track, clip_id, wanted, resolved

    def _tighten(
        self, scope, spans: dict[str, list[tuple[int, int]]], *, min_gap: int, pad: int
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Split each clip in scope around ``spans``, as a replacement clip list.

        Drops are source-frame ranges per media id. Everything the resolver knows
        is preserved: untouched bounds keep their anchor, sub-clips after the first
        pack with "auto", and a fade is clamped to the span it now lives in.
        """
        project, track, _clip_id, wanted, resolved = scope
        fps = project.fps
        doc = project.model_dump(mode="json")
        doc_track = next(item for item in doc["tracks"] if item["id"] == track)
        wanted_ids = {clip.id for clip in wanted}
        used = {clip.id for item in project.tracks for clip in item.clips}

        def fresh_id(base: str) -> str:
            number = 1
            while f"{base}s{number}" in used:
                number += 1
            candidate = f"{base}s{number}"
            used.add(candidate)
            return candidate

        clips: list[dict[str, Any]] = []
        cut: list[dict[str, Any]] = []
        for clip_doc in doc_track["clips"]:
            if clip_doc["id"] not in wanted_ids:
                clips.append(clip_doc)
                continue
            place = resolved[clip_doc["id"]]
            kept, dropped = speech_segments(
                place.source_in,
                place.source_out,
                spans.get(place.media_id, []),
                min_gap=min_gap,
                pad=pad,
                min_keep=min_keep_frames(place.speed),
            )
            if not dropped:
                clips.append(clip_doc)
                continue

            last = len(kept) - 1
            for index, (start, end) in enumerate(kept):
                piece = dict(clip_doc)
                piece["id"] = fresh_id(clip_doc["id"]) if index else clip_doc["id"]
                # only restate a bound that actually moved, so 'media.end' and word anchors survive
                piece["source_in"] = (
                    clip_doc["source_in"] if start == place.source_in else format_time(start, fps)
                )
                piece["source_out"] = (
                    clip_doc["source_out"] if end == place.source_out else format_time(end, fps)
                )
                piece["timeline_start"] = clip_doc["timeline_start"] if not index else "auto"
                # a fade has to fit the span it now lives in, with a frame to spare
                budget = max(0.0, (int(round((end - start) / place.speed)) - 1) / fps)
                wanted_in = clip_doc["fade_in"] if not index else 0.0
                wanted_out = clip_doc["fade_out"] if index == last else 0.0
                piece["fade_in"] = round(min(wanted_in, budget), 3)
                piece["fade_out"] = round(min(wanted_out, budget - piece["fade_in"]), 3)
                # a transition belongs to the head that was cut, so only the
                # first piece keeps it — and only if it still fits
                wanted_transition = clip_doc.get("transition_in", 0.0) if not index else 0.0
                kept_transition = min(wanted_transition, budget)
                piece["transition_in"] = (
                    round(kept_transition, 3) if kept_transition >= 2 / fps else 0.0
                )
                clips.append(piece)

            cut.append(
                {
                    "clip_id": clip_doc["id"],
                    "segments": len(kept),
                    "removed": [
                        [round(start / fps, 3), round(end / fps, 3)] for start, end in dropped
                    ],
                    "seconds_removed": round(sum(end - start for start, end in dropped) / fps, 3),
                }
            )
        return clips, cut

    def _tighten_commit(
        self,
        track: str,
        clips: list[dict[str, Any]],
        cut: list[dict[str, Any]],
        *,
        noun: str,
        detail: str | None = None,
    ) -> dict[str, Any]:
        """Write a tighten as one replace_clips op, with a note that says what went."""
        seconds = round(sum(item["seconds_removed"] for item in cut), 3)
        touched = len(cut)
        note = (
            f"cut {seconds:g} s of {noun} from {touched} "
            f"clip{'s' if touched != 1 else ''} on {track}"
        )
        if detail:
            note = f"{note} ({detail})"
        result = self._edit("replace_clips", {"track": track, "clips": clips}, note=note)
        if result.get("ok"):
            result["cut"] = {"track": track, "clips": cut, "seconds_removed": seconds}
            result["note"] = note
        return result

    def cut_silences(
        self,
        track: str,
        clip_id: Any = None,
        min_gap: Any = 0.4,
        pad: Any = 0.1,
    ) -> dict[str, Any]:
        """Cut indexed pauses out of one clip, or out of every clip on a track."""
        gap_s = _float_or_none(min_gap)
        pad_s = _float_or_none(pad)
        if gap_s is None or gap_s <= 0:
            raise ToolError(
                "BAD_ARGS", "min_gap is the shortest pause worth cutting, in seconds above 0"
            )
        if pad_s is None or pad_s < 0:
            raise ToolError("BAD_ARGS", "pad is breathing room left around each cut, 0 or more")

        scope = self._tighten_scope(track, clip_id)
        project, track, clip_id, wanted, _resolved = scope
        fps = project.fps
        pauses = {
            media: [
                (
                    seconds_to_frames(start / 1000, fps),
                    seconds_to_frames(end / 1000, fps),
                )
                for start, end in rows
            ]
            for media, rows in pause_map(
                self.project_path, sorted({clip.media for clip in wanted}), gap_s
            ).items()
        }
        clips, cut = self._tighten(
            scope,
            pauses,
            min_gap=seconds_to_frames(gap_s, fps),
            pad=seconds_to_frames(pad_s, fps),
        )
        if not cut:
            return {
                "cut": {"track": track, "clips": [], "seconds_removed": 0.0},
                "note": (
                    f"nothing cut: no indexed pause of at least {gap_s:g}s falls inside "
                    f"{clip_id or f'track {track!r}'} — see `get_silences`, or lower min_gap"
                ),
            }
        return self._tighten_commit(track, clips, cut, noun="dead air")

    def cut_fillers(
        self, track: str, clip_id: Any = None, pad: Any = 0.0
    ) -> dict[str, Any]:
        """Cut indexed filler words ("uh", "um") out of one clip or a whole track."""
        pad_s = _float_or_none(pad)
        if pad_s is None or pad_s < 0 or pad_s > 0.25:
            raise ToolError(
                "BAD_ARGS",
                "pad is the margin taken around each filler word, 0 to 0.25 seconds",
                "word timings are accurate to about 50 ms, so a wide pad clips live speech",
            )

        scope = self._tighten_scope(track, clip_id)
        project, track, clip_id, wanted, _resolved = scope
        fps = project.fps
        media_of = {clip.id: clip.media for clip in wanted}
        fillers = filler_map(self.project_path, sorted({clip.media for clip in wanted}))
        if not any(fillers.values()):
            return {
                "cut": {"track": track, "clips": [], "seconds_removed": 0.0},
                "note": (
                    f"nothing cut: no filler word is flagged in "
                    f"{clip_id or f'track {track!r}'} — `get_digest` counts them per media"
                ),
            }
        spans = {
            media: [
                (
                    # outwards, never inwards: rounding a word's bounds to the
                    # nearest frame can leave a third of its onset in the render,
                    # and a half-heard "um" is worse than one frame of extra air
                    math.floor(start / 1000 * fps),
                    math.ceil(end / 1000 * fps),
                )
                for start, end, _word in rows
            ]
            for media, rows in fillers.items()
        }
        clips, cut = self._tighten(
            scope, spans, min_gap=1, pad=seconds_to_frames(pad_s, fps)
        )
        if not cut:
            return {
                "cut": {"track": track, "clips": [], "seconds_removed": 0.0},
                "note": (
                    f"nothing cut: the flagged fillers in "
                    f"{clip_id or f'track {track!r}'} fall outside the kept ranges"
                ),
            }
        for item in cut:
            # say what was removed, in words: a filler cut is an editorial claim
            rows = fillers.get(media_of[item["clip_id"]], [])
            words = sorted(
                {
                    text
                    for start, end, text in rows
                    for edge in item["removed"]
                    if start / 1000 < edge[1] and end / 1000 > edge[0]
                }
            )
            item["words"] = words[:8]
        heard = sorted({word for item in cut for word in item["words"]})
        detail = ", ".join(f'"{word}"' for word in heard[:6]) or None
        return self._tighten_commit(track, clips, cut, noun="filler words", detail=detail)

    def set_marker(self, name: str, at: Any) -> dict[str, Any]:
        markers = [m for m in self._markers() if m["name"] != name]
        markers.append({"name": name, "at": _anchor(at)})
        return self._edit("set_markers", {"markers": markers})

    def remove_marker(self, name: str) -> dict[str, Any]:
        markers = self._markers()
        if not any(m["name"] == name for m in markers):
            raise ToolError("NO_MARKER", f"marker {name!r} does not exist")
        return self._edit(
            "set_markers", {"markers": [m for m in markers if m["name"] != name]}
        )

    def undo(self) -> dict[str, Any]:
        if self.session is None:
            raise ToolError("READ_ONLY", "this tool surface is read-only")
        return self.session.undo()

    # -- dispatch ----------------------------------------------------------

    def handlers(self) -> dict[str, Callable[..., dict[str, Any]]]:
        return {
            "get_timeline": self.get_timeline,
            "get_digest": self.get_digest,
            "search_transcript": self.search,
            "get_context": self.context,
            "get_shots": self.shots,
            "get_silences": self.silences,
            "get_beats": self.beats,
            "view_frames": self.frames,
            "list_compositions": self.list_compositions,
            "get_comments": self.get_comments,
            "add_clip": self.add_clip,
            "trim_clip": self.trim_clip,
            "trim_head": self.trim_head,
            "move_clip": self.move_clip,
            "remove_clip": self.remove_clip,
            "set_speed": self.set_speed,
            "set_audio": self.set_audio,
            "set_fade": self.set_fade,
            "set_transition": self.set_transition,
            "set_layout": self.set_layout,
            "add_graphic": self.add_graphic,
            "set_graphic": self.set_graphic,
            "set_duck": self.set_duck,
            "cut_silences": self.cut_silences,
            "cut_fillers": self.cut_fillers,
            "set_marker": self.set_marker,
            "remove_marker": self.remove_marker,
            "undo": self.undo,
            "add_comment": self.add_comment,
            "resolve_comment": self.resolve_comment,
        }

    def call(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        handlers = self.handlers()
        handler = handlers.get(name)
        if handler is None:
            return {
                "ok": False,
                "error": {"code": "UNKNOWN_TOOL", "message": f"no tool named {name!r}"},
                "available": sorted(handlers),
            }
        try:
            payload = handler(**(args or {}))
        except ToolError as exc:
            error = {"code": exc.code, "message": exc.message}
            if exc.hint:
                error["hint"] = exc.hint
            return {"ok": False, "error": error}
        except ProjectFileError as exc:
            return {
                "ok": False,
                "error": {"code": "PROJECT_UNREADABLE", "message": str(exc)},
            }
        except TypeError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "BAD_ARGS",
                    "message": f"invalid arguments for {name}: {exc}",
                },
            }
        return {"ok": True, **payload}


# -- OpenAI-style schemas ---------------------------------------------------


def _string(description: str) -> dict[str, Any]:
    return {"type": "string", "description": description}


def _object(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    schema["additionalProperties"] = False
    return schema


def tool_schemas(include_edits: bool = True) -> list[dict[str, Any]]:
    read_tools = [
        {
            "name": "get_timeline",
            "description": "Current timeline: tracks, clips (start/end and source bounds in "
            "seconds), markers, media. Call before and after edits.",
            "parameters": _object({}),
        },
        {
            "name": "get_digest",
            "description": "Overview of indexed media: chapters, word/shot/silence counts. "
            "Use to decide which media to work with.",
            "parameters": _object({}),
        },
        {
            "name": "search_transcript",
            "description": "Search spoken words in indexed media. Returns addresses like "
            "'a:word:123' and spans; use those addresses (word:<media>:<n>.start/end) as "
            "source cut points.",
            "parameters": _object(
                {
                    "query": _string("words to find; all terms must match (any-match fallback)"),
                    "media": _string("restrict to one media id"),
                    "limit": {"type": "integer", "description": "max results (default 8)"},
                },
                ["query"],
            ),
        },
        {
            "name": "get_context",
            "description": "Zoom into a word address: the word, neighbours, its sentence, "
            "and the shot that contains it.",
            "parameters": _object(
                {
                    "address": _string("word address, e.g. 'a:word:42'"),
                    "before": {"type": "integer", "description": "words of left context"},
                    "after": {"type": "integer", "description": "words of right context"},
                },
                ["address"],
            ),
        },
        {
            "name": "get_shots",
            "description": "List detected shots with spans. Shot addresses are valid source cut "
            "points ('shot:<media>:<n>.start/end').",
            "parameters": _object(
                {
                    "media": _string("restrict to one media id"),
                    "start_s": {"type": "number", "description": "only shots ending after this"},
                    "end_s": {"type": "number", "description": "only shots starting before this"},
                    "limit": {"type": "integer", "description": "max results (default 30)"},
                }
            ),
        },
        {
            "name": "get_silences",
            "description": "List silences, longest first. To cut them out of a track in one "
            "edit use cut_silences; silence addresses ('a:sil:<ms>') are informational, "
            "so trim with seconds.",
            "parameters": _object(
                {
                    "media": _string("restrict to one media id"),
                    "min_s": {"type": "number", "description": "minimum duration (default 0.7)"},
                    "limit": {"type": "integer", "description": "max results (default 20)"},
                }
            ),
        },
        {
            "name": "get_beats",
            "description": "List a media file's beat grid with tempo. Use `beat:<media>:<n>.start` "
            "as a source anchor for rhythm cuts.",
            "parameters": _object(
                {
                    "media": _string("restrict to one media id"),
                    "start_s": {"type": "number", "description": "earliest source time"},
                    "end_s": {"type": "number", "description": "latest source time"},
                    "limit": {"type": "integer", "description": "max results (default 60)"},
                }
            ),
        },
        {
            "name": "view_frames",
            "description": "Build a filmstrip image around a timestamp for a visual check. "
            "Returns a local PNG path; you cannot see pixels, so report it to the user.",
            "parameters": _object(
                {
                    "media": _string("media id"),
                    "at_s": {"type": "number", "description": "center timestamp in seconds"},
                    "count": {"type": "integer", "description": "frames (1-8, default 4)"},
                },
                ["media", "at_s"],
            ),
        },
        {
            "name": "list_compositions",
            "description": "List the built-in procedural graphics (title, lower-third) and the "
            "props each accepts, with defaults. Call before add_graphic.",
            "parameters": _object({}),
        },
        {
            "name": "get_comments",
            "description": "Review notes on the timeline: id, time (seconds), author, text, "
            "resolved. Read unresolved notes before editing.",
            "parameters": _object(
                {
                    "include_resolved": {
                        "type": "boolean",
                        "description": "include already-resolved notes (default false)",
                    }
                }
            ),
        },
    ]
    if not include_edits:
        return read_tools

    edit_tools = [
        {
            "name": "add_clip",
            "description": "Add a clip to a track. The clip id is generated for you. "
            + _ANCHOR_DOC,
            "parameters": _object(
                {
                    "track": _string("track id from get_timeline"),
                    "media": _string("media id from get_timeline/get_digest"),
                    "source_in": _string("source start anchor (default media.start)"),
                    "source_out": _string("source end anchor (default media.end)"),
                    "timeline_start": _string("timeline anchor (default 'auto')"),
                    "speed": {
                        "type": "number",
                        "minimum": 0.25,
                        "maximum": 8,
                        "description": "playback rate; 2 shortens a 2s source span to 1s",
                    },
                    "gain_db": {"type": "number", "description": "audio clips only"},
                    "fade_in": {"type": "number", "description": "seconds, any clip kind"},
                    "fade_out": {"type": "number", "description": "seconds, any clip kind"},
                    "duck_db": {
                        "type": "number",
                        "minimum": -40,
                        "maximum": 0,
                        "description": "audio clips only: dB to give up during speech",
                    },
                    "duck_pad": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 2,
                        "description": "audio clips only: seconds of padding around speech",
                    },
                    "x": {
                        "type": "integer",
                        "description": "overlay video only: pixels from the canvas left edge",
                    },
                    "y": {
                        "type": "integer",
                        "description": "overlay video only: pixels from the canvas top edge",
                    },
                    "scale": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "maximum": 4,
                        "description": "overlay video only: width as a fraction of the canvas",
                    },
                    "opacity": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 1,
                        "description": "overlay video only: 0 invisible, 1 solid",
                    },
                },
                ["track", "media"],
            ),
        },
        {
            "name": "trim_clip",
            "description": "Change a clip's source bounds (keeps its timeline position). "
            + _ANCHOR_DOC,
            "parameters": _object(
                {
                    "track": _string("track id"),
                    "clip_id": _string("clip id"),
                    "source_in": _string("new source start"),
                    "source_out": _string("new source end"),
                },
                ["track", "clip_id"],
            ),
        },
        {
            "name": "trim_head",
            "description": "Trim a clip from the head: move its source in-point and timeline start "
            "together so the remaining material stays put and the clip keeps its end. " + _ANCHOR_DOC,
            "parameters": _object(
                {
                    "track": _string("track id"),
                    "clip_id": _string("clip id"),
                    "source_in": _string("new source start"),
                    "timeline_start": _string("new timeline start"),
                },
                ["track", "clip_id", "source_in", "timeline_start"],
            ),
        },
        {
            "name": "move_clip",
            "description": "Move a clip to a new timeline position. " + _ANCHOR_DOC,
            "parameters": _object(
                {
                    "track": _string("track id"),
                    "clip_id": _string("clip id"),
                    "timeline_start": _string("new timeline anchor"),
                },
                ["track", "clip_id", "timeline_start"],
            ),
        },
        {
            "name": "remove_clip",
            "description": "Remove a clip. Undo restores it at the same position.",
            "parameters": _object(
                {"track": _string("track id"), "clip_id": _string("clip id")},
                ["track", "clip_id"],
            ),
        },
        {
            "name": "set_speed",
            "description": "Set a clip's playback speed. The source range stays unchanged; its "
            "timeline duration is source duration divided by speed.",
            "parameters": _object(
                {
                    "track": _string("track id"),
                    "clip_id": _string("clip id"),
                    "speed": {
                        "type": "number",
                        "minimum": 0.25,
                        "maximum": 8,
                        "description": "0.5 for half speed, 2 for double speed",
                    },
                },
                ["track", "clip_id", "speed"],
            ),
        },
        {
            "name": "set_audio",
            "description": "Set an audio clip's gain in dB. Music usually sits around "
            "-18 dB under speech; use set_fade for ramps.",
            "parameters": _object(
                {
                    "track": _string("track id"),
                    "clip_id": _string("clip id"),
                    "gain_db": {"type": "number"},
                },
                ["track", "clip_id", "gain_db"],
            ),
        },
        {
            "name": "set_fade",
            "description": "Ramp a clip in from black and silence, or out to black and "
            "silence, in seconds inside its own timeline span. A dip to black between two "
            "clips is fade_out on the outgoing clip plus fade_in on the incoming one; the "
            "fades must together stay shorter than the clip.",
            "parameters": _object(
                {
                    "track": _string("track id"),
                    "clip_id": _string("clip id"),
                    "fade_in": {"type": "number", "minimum": 0, "description": "seconds"},
                    "fade_out": {"type": "number", "minimum": 0, "description": "seconds"},
                },
                ["track", "clip_id"],
            ),
        },
        {
            "name": "set_transition",
            "description": "Blend a video clip's head with the clip before it on the same "
            "track: a cross-dissolve or a wipe, centred on the cut and using unused media "
            "from both sides as handle. The clips must already meet exactly "
            "(timeline_start = clip:<previous>.end), the transition may be no longer than "
            "either clip, and neither clip may fade at that edge. The timeline keeps its "
            "length. transition_in 0 removes it.",
            "parameters": _object(
                {
                    "track": _string("video track id"),
                    "clip_id": _string("incoming clip id"),
                    "transition_in": {
                        "type": "number",
                        "minimum": 0,
                        "description": "seconds the blend lasts, e.g. 0.6",
                    },
                    "transition_kind": {
                        "type": "string",
                        "enum": ["dissolve", "wipe"],
                        "description": "dissolve fades the two pictures, wipe sweeps left",
                    },
                },
                ["track", "clip_id"],
            ),
        },
        {
            "name": "set_layout",
            "description": "Place, resize or fade a clip on an overlay video track or a graphics "
            "track: x/y are canvas pixels from the top-left, scale is the clip's width as a "
            "fraction of the canvas (1 = full width), opacity blends it over the layers beneath. "
            "The first video track is the full-frame bed and has no layout. Overlays are drawn "
            "in track order after the base, and graphics above every video overlay, only during "
            "their own timeline span.",
            "parameters": _object(
                {
                    "track": _string("overlay video or graphics track id"),
                    "clip_id": _string("clip id"),
                    "x": {"type": "integer", "description": "pixels from the left edge"},
                    "y": {"type": "integer", "description": "pixels from the top edge"},
                    "scale": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "maximum": 4,
                        "description": "width as a fraction of the canvas",
                    },
                    "opacity": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 1,
                        "description": "1 solid, 0 invisible",
                    },
                },
                ["track", "clip_id"],
            ),
        },
        {
            "name": "add_graphic",
            "description": "Add a procedural graphic above the picture: a title or lower third "
            "rendered from a Remotion composition and cached as transparent video. The graphics "
            "lane is created on first use. Props come from list_compositions; text is real text, "
            "not baked pixels, so it stays editable. " + _ANCHOR_DOC,
            "parameters": _object(
                {
                    "composition": _string("composition id from list_compositions, e.g. 'title'"),
                    "props": {
                        "type": "object",
                        "description": "composition props, e.g. {\"text\": \"One take\", "
                        "\"subtitle\": \"a deterministic edit\"}",
                    },
                    "track": _string(
                        "graphics track id (default: the existing one, or 'graphics')"
                    ),
                    "timeline_start": _string("timeline anchor (default 'auto')"),
                    "duration": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "maximum": 60,
                        "description": "seconds on screen (default 3)",
                    },
                    "fade_in": {"type": "number", "minimum": 0, "description": "seconds"},
                    "fade_out": {"type": "number", "minimum": 0, "description": "seconds"},
                    "x": {"type": "integer", "description": "pixels from the canvas left edge"},
                    "y": {"type": "integer", "description": "pixels from the canvas top edge"},
                    "scale": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "maximum": 4,
                        "description": "width as a fraction of the canvas",
                    },
                    "opacity": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 1,
                        "description": "1 solid, 0 invisible",
                    },
                },
                ["composition"],
            ),
        },
        {
            "name": "set_graphic",
            "description": "Change a graphic's composition, props or on-screen duration. Props "
            "replace the old object, so pass the full set the composition expects "
            "(list_compositions shows the rules). Layout is set_layout; fades are set_fade; "
            "position on the timeline is move_clip.",
            "parameters": _object(
                {
                    "track": _string("graphics track id"),
                    "clip_id": _string("graphic clip id"),
                    "composition": _string("new composition id"),
                    "props": {"type": "object", "description": "the full prop object"},
                    "duration": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "maximum": 60,
                        "description": "seconds on screen",
                    },
                },
                ["track", "clip_id"],
            ),
        },
        {
            "name": "set_duck",
            "description": "Make an audio clip (usually music) step back while the picture has "
            "speech. duck_db is how much quieter it gets during speech (negative, e.g. -12); "
            "duck_pad is the seconds of breathing room added around each speech span. The spans "
            "come from the transcript index, so `rein index` must have run, and they follow "
            "trims, moves and speed automatically. duck_db 0 turns ducking off.",
            "parameters": _object(
                {
                    "track": _string("track id"),
                    "clip_id": _string("audio clip id"),
                    "duck_db": {
                        "type": "number",
                        "minimum": -40,
                        "maximum": 0,
                        "description": "gain change in dB during speech",
                    },
                    "duck_pad": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 2,
                        "description": "seconds of padding around each speech span",
                    },
                },
                ["track", "clip_id"],
            ),
        },
        {
            "name": "cut_silences",
            "description": "Cut indexed dead air out of a clip (clip_id) or out of every "
            "clip on a track (omit clip_id). Pauses of at least min_gap seconds become cuts: "
            "the clip is split into sub-clips that keep the speech and drop the silence, and "
            "the whole track tightens by one undoable edit. Needs `rein index`, since the "
            "pauses come from the silences table. pad keeps that many seconds of pause on "
            "either side of a cut so no syllable gets clipped. Fades survive on the outer "
            "edges; speed, gain and ducking carry onto every sub-clip.",
            "parameters": _object(
                {
                    "track": _string("track id"),
                    "clip_id": _string("clip id, or omit for the whole track"),
                    "min_gap": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "maximum": 30,
                        "description": "shortest pause to cut, in seconds (default 0.4)",
                    },
                    "pad": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 2,
                        "description": "seconds of pause to keep around each cut (default 0.1)",
                    },
                },
                ["track"],
            ),
        },
        {
            "name": "cut_fillers",
            "description": "Cut indexed filler words ('uh', 'um', 'erm') out of a clip "
            "(clip_id) or out of every clip on a track (omit clip_id), as one undoable edit. "
            "Fillers come from the transcript the index already flagged, so this needs "
            "`rein index`; the result reports which words went. Unlike dead air these cuts "
            "land inside sentences, so the picture jumps: prefer it for narration you want "
            "tight, and keep pad at 0 because word timings are only accurate to ~50 ms.",
            "parameters": _object(
                {
                    "track": _string("track id"),
                    "clip_id": _string("clip id, or omit for the whole track"),
                    "pad": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 0.25,
                        "description": "seconds to cut on either side of each filler (default 0)",
                    },
                },
                ["track"],
            ),
        },
        {
            "name": "add_comment",
            "description": "Leave a review note at a timeline time (seconds). Notes are for "
            "direction and review, not edits.",
            "parameters": _object(
                {
                    "at": {"type": "number", "description": "timeline position in seconds"},
                    "text": _string("the note"),
                },
                ["at", "text"],
            ),
        },
        {
            "name": "resolve_comment",
            "description": "Mark a review note resolved (or reopen with resolved=false).",
            "parameters": _object(
                {
                    "id": _string("comment id from get_comments"),
                    "resolved": {"type": "boolean"},
                },
                ["id"],
            ),
        },
        {
            "name": "set_marker",
            "description": "Create or move a named timeline marker. " + _ANCHOR_DOC,
            "parameters": _object(
                {"name": _string("marker name"), "at": _string("timeline anchor")},
                ["name", "at"],
            ),
        },
        {
            "name": "remove_marker",
            "description": "Delete a named marker.",
            "parameters": _object({"name": _string("marker name")}, ["name"]),
        },
        {
            "name": "undo",
            "description": "Undo the last edit (including your own).",
            "parameters": _object({}),
        },
    ]
    return read_tools + edit_tools


FINISH_TOOL = {
    "name": "finish",
    "description": "End the session. Summary is what you tell the user you did.",
    "parameters": _object({"summary": _string("concise summary of the edit")}, ["summary"]),
}


def openai_tools(include_edits: bool = True) -> list[dict[str, Any]]:
    schemas = tool_schemas(include_edits) + ([FINISH_TOOL] if include_edits else [])
    return [{"type": "function", "function": schema} for schema in schemas]
