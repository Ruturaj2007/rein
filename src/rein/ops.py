"""Timeline edit operations.

Every edit is a small JSON-serializable record with a forward op and its
inverse. Ops mutate a plain project dict; the session is responsible for
validation, persistence, and the append-only log.

Op names and arg shapes are part of the agent-facing surface — keep them
stable and self-describing.
"""

from __future__ import annotations

import copy
from typing import Any

GAIN_FIELDS = ("gain_db",)
FADE_FIELDS = ("fade_in", "fade_out")
DUCK_FIELDS = ("duck_db", "duck_pad")
TRANSITION_FIELDS = ("transition_in", "transition_kind")
TRANSITION_KINDS = ("dissolve", "wipe")
LAYOUT_FIELDS = ("x", "y", "scale", "opacity")
LAYOUT_DEFAULTS = {"x": 0, "y": 0, "scale": 1.0, "opacity": 1.0}
GRAPHIC_FIELDS = ("composition", "props", "duration")


def _replacement_clips(
    doc: dict[str, Any], args: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The track to rewrite and the clip dicts that should replace its contents."""
    track_id = args.get("track")
    if not isinstance(track_id, str):
        raise OpError("BAD_ARGS", "track is required")
    track = _track(doc, track_id)
    clips = args.get("clips")
    if not isinstance(clips, list):
        raise OpError("BAD_ARGS", "replace_clips needs a clips list")
    ids = [clip.get("id") if isinstance(clip, dict) else None for clip in clips]
    if any(not isinstance(clip_id, str) for clip_id in ids):
        raise OpError("BAD_ARGS", "every replacement clip needs an id")
    if len(set(ids)) != len(ids):
        raise OpError("DUP_CLIP_ID", f"replacement clips repeat an id: {ids}")
    return track, clips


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


def _refuse_graphic_trim(clip: dict[str, Any]) -> None:
    if clip.get("kind") == "graphic":
        raise OpError(
            "BAD_ARGS",
            "graphic clips have no source range, so they cannot be trimmed",
            "use set_graphic duration to change how long it stays on screen, "
            "and move_clip to place it",
        )


def _require_clip_args(args: dict[str, Any]) -> tuple[str, str]:
    track_id = args.get("track")
    clip_id = args.get("clip_id")
    if not isinstance(track_id, str) or not isinstance(clip_id, str):
        raise OpError("BAD_ARGS", "track and clip_id are required")
    return track_id, clip_id


def _checked_track(value: Any) -> dict[str, Any]:
    """A track added by hand still has to look like one."""
    if not isinstance(value, dict) or not isinstance(value.get("id"), str):
        raise OpError("BAD_ARGS", "add_track needs a track object with an id")
    if value.get("kind") not in ("video", "audio", "graphics"):
        raise OpError(
            "BAD_ARGS",
            f"track kind is video, audio or graphics, got {value.get('kind')!r}",
        )
    clips = value.get("clips")
    if clips is not None and not isinstance(clips, list):
        raise OpError("BAD_ARGS", "a track's clips must be a list")
    return value


def build_inverse(doc: dict[str, Any], op: str, args: dict[str, Any]) -> dict[str, Any]:
    """Return the op that would undo ``op``/``args`` on ``doc``."""
    if op == "add_clip":
        track_id, clip = args.get("track"), args.get("clip")
        if not isinstance(track_id, str) or not isinstance(clip, dict):
            raise OpError("BAD_ARGS", "track and clip are required")
        _track(doc, track_id)
        return {"op": "remove_clip", "args": {"track": track_id, "clip_id": clip["id"]}}

    if op == "add_graphic":
        track_id, clip = args.get("track"), args.get("clip")
        if not isinstance(track_id, str) or not isinstance(clip, dict):
            raise OpError("BAD_ARGS", "track and clip are required")
        if clip.get("kind") != "graphic":
            raise OpError("BAD_ARGS", "add_graphic needs a graphic clip")
        if "id" not in clip:
            raise OpError("BAD_ARGS", "clip needs an id")
        # a missing graphics track is created by the forward op; undo removes
        # the clip and leaves the (now empty) lane in place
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
        _refuse_graphic_trim(clip)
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

    if op == "trim_head":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        _refuse_graphic_trim(clip)
        return {
            "op": "trim_head",
            "args": {
                "track": track_id,
                "clip_id": clip_id,
                "source_in": clip.get("source_in", "media.start"),
                "timeline_start": clip.get("timeline_start", "auto"),
            },
        }

    if op == "set_speed":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") == "graphic":
            raise OpError(
                "BAD_ARGS",
                "graphic clips play at a fixed rate",
                "use set_graphic duration to change how long a graphic stays on screen",
            )
        if "speed" not in args:
            raise OpError("BAD_ARGS", "set_speed needs speed")
        return {
            "op": "set_speed",
            "args": {"track": track_id, "clip_id": clip_id, "speed": clip.get("speed", 1.0)},
        }

    if op == "set_audio":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") != "audio":
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not an audio clip")
        fields = {key: clip.get(key) for key in GAIN_FIELDS if key in args}
        if not fields:
            raise OpError("BAD_ARGS", f"set_audio needs one of {', '.join(GAIN_FIELDS)}")
        return {
            "op": "set_audio",
            "args": {"track": track_id, "clip_id": clip_id, **fields},
        }

    if op == "set_fade":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        fields = {key: clip.get(key, 0.0) for key in FADE_FIELDS if key in args}
        if not fields:
            raise OpError("BAD_ARGS", f"set_fade needs one of {', '.join(FADE_FIELDS)}")
        return {
            "op": "set_fade",
            "args": {"track": track_id, "clip_id": clip_id, **fields},
        }

    if op == "set_duck":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") != "audio":
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not an audio clip")
        fields = {key: clip.get(key, 0.0) for key in DUCK_FIELDS if key in args}
        if not fields:
            raise OpError("BAD_ARGS", f"set_duck needs one of {', '.join(DUCK_FIELDS)}")
        return {
            "op": "set_duck",
            "args": {"track": track_id, "clip_id": clip_id, **fields},
        }

    if op == "set_transition":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") != "video":
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not a video clip")
        fields = {
            key: clip.get(key, 0.0 if key == "transition_in" else "dissolve")
            for key in TRANSITION_FIELDS
            if key in args
        }
        if not fields:
            raise OpError(
                "BAD_ARGS", f"set_transition needs one of {', '.join(TRANSITION_FIELDS)}"
            )
        return {
            "op": "set_transition",
            "args": {"track": track_id, "clip_id": clip_id, **fields},
        }

    if op == "set_layout":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") not in ("video", "graphic"):
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not a video or graphic clip")
        fields = {
            key: clip.get(key, LAYOUT_DEFAULTS[key]) for key in LAYOUT_FIELDS if key in args
        }
        if not fields:
            raise OpError("BAD_ARGS", f"set_layout needs one of {', '.join(LAYOUT_FIELDS)}")
        return {
            "op": "set_layout",
            "args": {"track": track_id, "clip_id": clip_id, **fields},
        }

    if op == "set_graphic":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") != "graphic":
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not a graphic clip")
        fields = {
            key: copy.deepcopy(clip.get(key)) for key in GRAPHIC_FIELDS if key in args
        }
        if not fields:
            raise OpError("BAD_ARGS", f"set_graphic needs one of {', '.join(GRAPHIC_FIELDS)}")
        return {
            "op": "set_graphic",
            "args": {"track": track_id, "clip_id": clip_id, **fields},
        }

    if op == "replace_clips":
        track, _ = _replacement_clips(doc, args)
        return {
            "op": "replace_clips",
            "args": {"track": args["track"], "clips": copy.deepcopy(track["clips"])},
        }

    if op == "set_markers":
        markers = args.get("markers")
        if not isinstance(markers, list):
            raise OpError("BAD_ARGS", "markers must be a list")
        return {"op": "set_markers", "args": {"markers": doc.get("markers", [])}}

    if op == "add_media":
        media = args.get("media")
        if not isinstance(media, dict) or not isinstance(media.get("id"), str):
            raise OpError("BAD_ARGS", "add_media needs a media object with an id")
        if any(item["id"] == media["id"] for item in doc.get("media", [])):
            raise OpError("DUP_MEDIA_ID", f"media id {media['id']!r} already exists")
        return {"op": "remove_media", "args": {"id": media["id"]}}

    if op == "remove_media":
        media_id = args.get("id")
        if not isinstance(media_id, str):
            raise OpError("BAD_ARGS", "remove_media needs an id")
        entry = next((item for item in doc.get("media", []) if item["id"] == media_id), None)
        if entry is None:
            raise OpError("NO_MEDIA", f"media {media_id!r} does not exist")
        return {"op": "add_media", "args": {"media": copy.deepcopy(entry)}}

    if op == "add_track":
        track = _checked_track(args.get("track"))
        if any(item["id"] == track["id"] for item in doc.get("tracks", [])):
            raise OpError("DUP_TRACK_ID", f"track id {track['id']!r} already exists")
        return {"op": "remove_track", "args": {"id": track["id"]}}

    if op == "remove_track":
        track_id = args.get("id")
        if not isinstance(track_id, str):
            raise OpError("BAD_ARGS", "remove_track needs an id")
        track = next((item for item in doc.get("tracks", []) if item["id"] == track_id), None)
        if track is None:
            raise OpError("NO_TRACK", f"track {track_id!r} does not exist")
        if track.get("clips"):
            raise OpError(
                "TRACK_NOT_EMPTY",
                f"track {track_id!r} still holds {len(track['clips'])} clip(s)",
                "remove or move the clips first; the last clip on the bed is the picture",
            )
        return {
            "op": "add_track",
            "args": {
                "track": copy.deepcopy(track),
                "index": doc.get("tracks", []).index(track),
            },
        }

    if op == "batch":
        steps = _batch_steps(args)
        scratch = copy.deepcopy(doc)
        inverses: list[dict[str, Any]] = []
        for name, step_args in steps:
            inverses.append(build_inverse(scratch, name, step_args))
            apply_op(scratch, name, step_args)
        # undo runs the inverses backwards, like rewinding a tape
        return {"op": "batch", "args": {"ops": list(reversed(inverses))}}

    raise OpError("UNKNOWN_OP", f"unknown op {op!r}")


def _batch_steps(args: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Validate a batch's step list, without running it."""
    steps = args.get("ops")
    if not isinstance(steps, list) or not steps:
        raise OpError("BAD_ARGS", "batch needs a non-empty ops list")
    out: list[tuple[str, dict[str, Any]]] = []
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get("op"), str):
            raise OpError("BAD_ARGS", "every batch step needs an op")
        name = step["op"]
        if name == "batch":
            raise OpError("BAD_ARGS", "a batch cannot hold another batch")
        step_args = step.get("args") or {}
        if not isinstance(step_args, dict):
            raise OpError("BAD_ARGS", f"the args of a {name} step must be an object")
        out.append((name, step_args))
    return out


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
        if (
            isinstance(index, bool)
            or not isinstance(index, int)
            or index < 0
            or index >= len(track["clips"])
        ):
            track["clips"].append(dict(clip))
        else:
            track["clips"].insert(index, dict(clip))
        return

    if op == "add_graphic":
        track_id, clip = args.get("track"), args.get("clip")
        if not isinstance(track_id, str) or not isinstance(clip, dict):
            raise OpError("BAD_ARGS", "track and clip are required")
        if clip.get("kind") != "graphic":
            raise OpError("BAD_ARGS", "add_graphic needs a graphic clip")
        if "id" not in clip:
            raise OpError("BAD_ARGS", "clip needs an id")
        track = next((item for item in doc.get("tracks", []) if item["id"] == track_id), None)
        if track is None:
            created = {"id": track_id, "kind": "graphics", "clips": []}
            # keep the graphics lane with the picture tracks, above the bed but
            # before the music, so get_timeline reads top-down like the frame
            index = next(
                (
                    number
                    for number, item in enumerate(doc.get("tracks", []))
                    if item.get("kind") == "audio"
                ),
                len(doc.get("tracks", [])),
            )
            doc.setdefault("tracks", []).insert(index, created)
            track = created
        elif track.get("kind") != "graphics":
            raise OpError(
                "BAD_ARGS",
                f"track {track_id!r} is a {track.get('kind')} track, not a graphics track",
                "graphics need a track with kind 'graphics'",
            )
        if any(item["id"] == clip["id"] for item in track["clips"]):
            raise OpError("DUP_CLIP_ID", f"clip id {clip['id']!r} already exists")
        track["clips"].append(dict(clip))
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
        _refuse_graphic_trim(clip)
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

    if op == "trim_head":
        track_id, clip_id = _require_clip_args(args)
        source_in = args.get("source_in")
        start = args.get("timeline_start")
        if not isinstance(source_in, str) or not isinstance(start, str):
            raise OpError(
                "BAD_ARGS",
                "trim_head needs source_in and timeline_start time strings",
            )
        clip = _clip(_track(doc, track_id), clip_id)
        _refuse_graphic_trim(clip)
        clip["source_in"] = source_in
        clip["timeline_start"] = start
        return

    if op == "set_speed":
        track_id, clip_id = _require_clip_args(args)
        speed = args.get("speed")
        if not isinstance(speed, (int, float)) or speed < 0.25 or speed > 8:
            raise OpError("BAD_ARGS", "speed must be a number from 0.25 to 8")
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") == "graphic":
            raise OpError(
                "BAD_ARGS",
                "graphic clips play at a fixed rate",
                "use set_graphic duration to change how long a graphic stays on screen",
            )
        clip["speed"] = float(speed)
        return

    if op == "set_audio":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") != "audio":
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not an audio clip")
        changed = False
        for key in GAIN_FIELDS:
            if key in args:
                gain = args[key]
                if not isinstance(gain, (int, float)):
                    raise OpError("BAD_ARGS", "gain_db must be a number")
                clip[key] = float(gain)
                changed = True
        if not changed:
            raise OpError("BAD_ARGS", f"set_audio needs one of {', '.join(GAIN_FIELDS)}")
        return

    if op == "set_fade":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        changed = False
        for key in FADE_FIELDS:
            if key in args:
                value = args[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                    raise OpError("BAD_ARGS", f"{key} must be a number of seconds, 0 or more")
                clip[key] = float(value)
                changed = True
        if not changed:
            raise OpError("BAD_ARGS", f"set_fade needs one of {', '.join(FADE_FIELDS)}")
        return

    if op == "set_duck":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") != "audio":
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not an audio clip")
        changed = False
        for key in DUCK_FIELDS:
            if key in args:
                value = args[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise OpError("BAD_ARGS", f"{key} must be a number")
                if key == "duck_db" and value > 0:
                    raise OpError("BAD_ARGS", "duck_db is the level you give up, so it must be 0 or less")
                if key == "duck_pad" and value < 0:
                    raise OpError("BAD_ARGS", "duck_pad is a number of seconds, 0 or more")
                clip[key] = float(value)
                changed = True
        if not changed:
            raise OpError("BAD_ARGS", f"set_duck needs one of {', '.join(DUCK_FIELDS)}")
        return

    if op == "set_transition":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") != "video":
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not a video clip")
        changed = False
        if "transition_in" in args:
            value = args["transition_in"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise OpError("BAD_ARGS", "transition_in is a number of seconds, 0 or more")
            clip["transition_in"] = float(value)
            changed = True
        if "transition_kind" in args:
            kind = args["transition_kind"]
            if kind not in TRANSITION_KINDS:
                raise OpError(
                    "BAD_ARGS",
                    f"transition_kind is one of {', '.join(TRANSITION_KINDS)}, got {kind!r}",
                )
            clip["transition_kind"] = kind
            changed = True
        if not changed:
            raise OpError(
                "BAD_ARGS", f"set_transition needs one of {', '.join(TRANSITION_FIELDS)}"
            )
        return

    if op == "set_layout":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") not in ("video", "graphic"):
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not a video or graphic clip")
        changed = False
        for key in ("x", "y"):
            if key not in args:
                continue
            value = args[key]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or float(value) != int(value)
            ):
                raise OpError("BAD_ARGS", f"{key} is a whole number of canvas pixels")
            clip[key] = int(value)
            changed = True
        if "scale" in args:
            value = args["scale"]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 0 < value <= 4
            ):
                raise OpError("BAD_ARGS", "scale is above 0 and at most 4")
            clip["scale"] = float(value)
            changed = True
        if "opacity" in args:
            value = args["opacity"]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 0 <= value <= 1
            ):
                raise OpError("BAD_ARGS", "opacity is between 0 and 1")
            clip["opacity"] = float(value)
            changed = True
        if not changed:
            raise OpError("BAD_ARGS", f"set_layout needs one of {', '.join(LAYOUT_FIELDS)}")
        return

    if op == "set_graphic":
        track_id, clip_id = _require_clip_args(args)
        clip = _clip(_track(doc, track_id), clip_id)
        if clip.get("kind") != "graphic":
            raise OpError("BAD_ARGS", f"clip {clip_id!r} is not a graphic clip")
        changed = False
        if "composition" in args:
            composition = args["composition"]
            if not isinstance(composition, str) or not composition.strip():
                raise OpError("BAD_ARGS", "composition must be a non-empty string")
            clip["composition"] = composition.strip()
            changed = True
        if "props" in args:
            props = args["props"]
            if not isinstance(props, dict):
                raise OpError("BAD_ARGS", "props must be an object")
            clip["props"] = copy.deepcopy(props)
            changed = True
        if "duration" in args:
            duration = args["duration"]
            if (
                isinstance(duration, bool)
                or not isinstance(duration, (int, float))
                or not 0 < duration <= 60
            ):
                raise OpError("BAD_ARGS", "duration is a number of seconds above 0 and at most 60")
            clip["duration"] = float(duration)
            changed = True
        if not changed:
            raise OpError("BAD_ARGS", f"set_graphic needs one of {', '.join(GRAPHIC_FIELDS)}")
        return

    if op == "replace_clips":
        track, clips = _replacement_clips(doc, args)
        track["clips"] = copy.deepcopy(clips)
        return

    if op == "set_markers":
        markers = args.get("markers")
        if not isinstance(markers, list):
            raise OpError("BAD_ARGS", "markers must be a list")
        doc["markers"] = markers
        return

    if op == "add_media":
        media = args.get("media")
        if not isinstance(media, dict) or not isinstance(media.get("id"), str):
            raise OpError("BAD_ARGS", "add_media needs a media object with an id")
        if any(item["id"] == media["id"] for item in doc.get("media", [])):
            raise OpError("DUP_MEDIA_ID", f"media id {media['id']!r} already exists")
        doc.setdefault("media", []).append(copy.deepcopy(media))
        return

    if op == "remove_media":
        media_id = args.get("id")
        if not isinstance(media_id, str):
            raise OpError("BAD_ARGS", "remove_media needs an id")
        media = doc.get("media", [])
        index = next((i for i, item in enumerate(media) if item["id"] == media_id), None)
        if index is None:
            raise OpError("NO_MEDIA", f"media {media_id!r} does not exist")
        media.pop(index)
        return

    if op == "add_track":
        track = _checked_track(args.get("track"))
        tracks = doc.setdefault("tracks", [])
        if any(item["id"] == track["id"] for item in tracks):
            raise OpError("DUP_TRACK_ID", f"track id {track['id']!r} already exists")
        index = args.get("index")
        if isinstance(index, int) and 0 <= index < len(tracks):
            tracks.insert(index, copy.deepcopy(track))
        else:
            tracks.append(copy.deepcopy(track))
        return

    if op == "remove_track":
        track_id = args.get("id")
        if not isinstance(track_id, str):
            raise OpError("BAD_ARGS", "remove_track needs an id")
        tracks = doc.get("tracks", [])
        index = next((i for i, item in enumerate(tracks) if item["id"] == track_id), None)
        if index is None:
            raise OpError("NO_TRACK", f"track {track_id!r} does not exist")
        if tracks[index].get("clips"):
            raise OpError(
                "TRACK_NOT_EMPTY",
                f"track {track_id!r} still holds {len(tracks[index]['clips'])} clip(s)",
                "remove or move the clips first; the last clip on the bed is the picture",
            )
        tracks.pop(index)
        return

    if op == "batch":
        for name, step_args in _batch_steps(args):
            apply_op(doc, name, step_args)
        return

    raise OpError("UNKNOWN_OP", f"unknown op {op!r}")
