"""Timeline edit operations.

Every edit is a small JSON-serializable record with a forward op and its
inverse. Ops mutate a plain project dict; the session is responsible for
validation, persistence, and the append-only log.

Op names and arg shapes are part of the agent-facing surface — keep them
stable and self-describing.
"""

from __future__ import annotations

from typing import Any

AUDIO_FIELDS = ("gain_db", "fade_in", "fade_out")


class OpError(Exception):
    def __init__(self, code: str, message: str, hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint


def _track(doc: dict[str, Any], track_id: str) -> dict[str, Any]:
    for track in doc.get("tracks", []):
        if track["id"] == track_id:
            return track
    raise OpError(
        "NO_TRACK",
        f"track {track_id!r} does not exist",
        "tracks are listed by `get_timeline`",
    )


def _clip_index(track: dict[str, Any], clip_id: str) -> int:
    for index, clip in enumerate(track["clips"]):
        if clip["id"] == clip_id:
            return index
    raise OpError(
        "NO_CLIP",
        f"clip {clip_id!r} does not exist on track {track['id']!r}",
        "clip ids are listed by `get_timeline`",
    )


def _clip(track: dict[str, Any], clip_id: str) -> dict[str, Any]:
    return track["clips"][_clip_index(track, clip_id)]


def _require_clip_args(args: dict[str, Any]) -> tuple[str, str]:
    track_id = args.get("track")
    clip_id = args.get("clip_id")
    if not isinstance(track_id, str) or not isinstance(clip_id, str):
        raise OpError("BAD_ARGS", "track and clip_id are required")
    return track_id, clip_id


def build_inverse(doc: dict[str, Any], op: str, args: dict[str, Any]) -> dict[str, Any]:
    """Return the op that would undo ``op``/``args`` on ``doc``."""
    if op == "add_clip":
        track_id, clip = args.get("track"), args.get("clip")
        if not isinstance(track_id, str) or not isinstance(clip, dict):
            raise OpError("BAD_ARGS", "track and clip are required")
        _track(doc, track_id)
        return {"op": "remove_clip", "args": {"track": track_id, "clip_id": clip["id"]}}

    if op == "remove_clip":
        track_id, clip_id = _require_clip_args(args)
        track = _track(doc, track_id)
        index = _clip_index(track, clip_id)
        return {
            "op": "add_clip",
            "args": {"track": track_id, "clip": track["clips"][index], "index": index},
        }

    if op == "trim_clip":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        return {
            "op": "trim_clip",
            "args": {
                "track": track_id,
                "clip_id": clip_id,
                "source_in": clip.get("source_in", "media.start"),
                "source_out": clip.get("source_out", "media.end"),
            },
        }

    if op == "move_clip":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        return {
            "op": "move_clip",
            "args": {
                "track": track_id,
                "clip_id": clip_id,
                "timeline_start": clip.get("timeline_start", "auto"),
            },
        }

    if op == "set_audio":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") != "audio":
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not an audio clip")
        fields = {key: clip.get(key) for key in AUDIO_FIELDS if key in args}
        if not fields:
            raise OpError("BAD_ARGS", f"set_audio needs one of {', '.join(AUDIO_FIELDS)}")
        return {
            "op": "set_audio",
            "args": {"track": track_id, "clip_id": clip_id, **fields},
        }

    if op == "set_markers":
        markers = args.get("markers")
        if not isinstance(markers, list):
            raise OpError("BAD_ARGS", "markers must be a list")
        return {"op": "set_markers", "args": {"markers": doc.get("markers", [])}}

    raise OpError("UNKNOWN_OP", f"unknown op {op!r}")


def apply_op(doc: dict[str, Any], op: str, args: dict[str, Any]) -> None:
    """Apply ``op`` to ``doc`` in place. Does not validate the result."""
    if op == "add_clip":
        track_id, clip = args.get("track"), args.get("clip")
        if not isinstance(track_id, str) or not isinstance(clip, dict):
            raise OpError("BAD_ARGS", "track and clip are required")
        if "id" not in clip:
            raise OpError("BAD_ARGS", "clip needs an id")
        track = _track(doc, track_id)
        if any(c["id"] == clip["id"] for c in track["clips"]):
            raise OpError("DUP_CLIP_ID", f"clip id {clip['id']!r} already exists")
        index = args.get("index")
        if index is None or index >= len(track["clips"]):
            track["clips"].append(dict(clip))
        else:
            track["clips"].insert(int(index), dict(clip))
        return

    if op == "remove_clip":
        track_id, clip_id = _require_clip_args(args)
        track = _track(doc, track_id)
        track["clips"].pop(_clip_index(track, clip_id))
        return

    if op == "trim_clip":
        track_id, clip_id = _require_clip_args(args)
        if "source_in" not in args and "source_out" not in args:
            raise OpError("BAD_ARGS", "trim_clip needs source_in and/or source_out")
        clip = _clip(_track(doc, track_id), clip_id)
        for key in ("source_in", "source_out"):
            if key in args:
                clip[key] = args[key]
        return

    if op == "move_clip":
        track_id, clip_id = _require_clip_args(args)
        start = args.get("timeline_start")
        if not isinstance(start, str):
            raise OpError("BAD_ARGS", "timeline_start must be a time string")
        _clip(_track(doc, track_id), clip_id)["timeline_start"] = start
        return

    if op == "set_audio":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") != "audio":
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not an audio clip")
        changed = False
        for key in AUDIO_FIELDS:
            if key in args:
                clip[key] = args[key]
                changed = True
        if not changed:
            raise OpError("BAD_ARGS", f"set_audio needs one of {', '.join(AUDIO_FIELDS)}")
        return

    if op == "set_markers":
        markers = args.get("markers")
        if not isinstance(markers, list):
            raise OpError("BAD_ARGS", "markers must be a list")
        doc["markers"] = markers
        return

    raise OpError("UNKNOWN_OP", f"unknown op {op!r}")
