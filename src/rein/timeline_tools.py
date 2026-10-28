"""Agent-facing tools for reading and editing the timeline.

One registry powers the agent loop and the MCP server. Read tools wrap the
index queries; edit tools are thin wrappers over `EditSession`, so every
change is validated, logged, and undoable.

Edits accept *anchors*, not invented timestamps: seconds, 'media.start/end',
'marker:name', 'clip:id.end', and 'word:<media>:<n>.start/end' /
'shot:<media>:<n>.start/end' for source bounds.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .media import MediaProbe, probe as default_probe
from .project import ProjectFileError, load_project
from .session import EditSession
from .tools import (
    ToolError,
    get_context,
    get_overview,
    get_shots,
    get_silences,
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

    def _edit(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if self.session is None:
            raise ToolError(
                "READ_ONLY", "this tool surface is read-only", "run the agent to make edits"
            )
        return self.session.apply(op, args)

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

    def frames(self, media: str, at_s: float, count: int = 4) -> dict[str, Any]:
        return view_frames(
            self.project_path, media, _float_or_none(at_s) or 0.0, count=_int(count, 4)
        )

    # -- edits -------------------------------------------------------------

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
        if entry.kind == "audio":
            for key, value in (
                ("gain_db", gain_db),
                ("fade_in", fade_in),
                ("fade_out", fade_out),
            ):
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

    def move_clip(self, track: str, clip_id: str, timeline_start: Any) -> dict[str, Any]:
        return self._edit(
            "move_clip",
            {"track": track, "clip_id": clip_id, "timeline_start": _anchor(timeline_start)},
        )

    def remove_clip(self, track: str, clip_id: str) -> dict[str, Any]:
        return self._edit("remove_clip", {"track": track, "clip_id": clip_id})

    def set_audio(
        self,
        track: str,
        clip_id: str,
        gain_db: Any = None,
        fade_in: Any = None,
        fade_out: Any = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"track": track, "clip_id": clip_id}
        for key, value in (("gain_db", gain_db), ("fade_in", fade_in), ("fade_out", fade_out)):
            if value is not None:
                args[key] = _float_or_none(value)
        if len(args) == 2:
            raise ToolError("BAD_ARGS", "set_audio needs gain_db, fade_in, or fade_out")
        return self._edit("set_audio", args)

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
            "view_frames": self.frames,
            "add_clip": self.add_clip,
            "trim_clip": self.trim_clip,
            "move_clip": self.move_clip,
            "remove_clip": self.remove_clip,
            "set_audio": self.set_audio,
            "set_marker": self.set_marker,
            "remove_marker": self.remove_marker,
            "undo": self.undo,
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
            "description": "List silences, longest first. Useful for cutting dead air; "
            "silence addresses ('a:sil:<ms>') are informational (use seconds to cut).",
            "parameters": _object(
                {
                    "media": _string("restrict to one media id"),
                    "min_s": {"type": "number", "description": "minimum duration (default 0.7)"},
                    "limit": {"type": "integer", "description": "max results (default 20)"},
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
                    "gain_db": {"type": "number", "description": "audio clips only"},
                    "fade_in": {"type": "number", "description": "audio clips: seconds"},
                    "fade_out": {"type": "number", "description": "audio clips: seconds"},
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
            "name": "set_audio",
            "description": "Adjust an audio clip's gain (dB) and fades (seconds). "
            "Music usually sits around -18 dB under speech.",
            "parameters": _object(
                {
                    "track": _string("track id"),
                    "clip_id": _string("clip id"),
                    "gain_db": {"type": "number"},
                    "fade_in": {"type": "number"},
                    "fade_out": {"type": "number"},
                },
                ["track", "clip_id"],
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
