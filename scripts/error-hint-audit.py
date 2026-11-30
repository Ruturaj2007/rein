#!/usr/bin/env python3
"""H6: every refusal rein can produce carries a hint that names an action.

Two measurements, one report.

Static. Walk every module, map each ``raise <Error>(...)`` against the class's
``__init__`` signature, and record the ``code`` and ``hint`` that site can
produce; do the same for the validator's ``err``/``warn`` helpers and the
``Issue`` constructor. That inventory is exhaustive over call sites, including
branches no test reaches.

Dynamic. Provoke the codes with planted inputs and read the hint off the object
that was actually raised: every validator code (mutated projects through the
real ``validate``), the op surface (every op x a grid of malformed args, through
both ``build_inverse`` and ``apply_op``), ``CreateError`` (bad files into the
real front door), ``AgentError`` (a local HTTP server returning each status) and
``GraphicError`` (a bad ``REIN_GRAPHICS_DIR``). A code that appears in the
inventory but never fired is reported as unprovoked, not as passing.

A hint is *screened*, not judged: the screen cannot tell whether a sentence
helps a human. MISSING means no hint; RESTATEMENT means the hint's words are
the message's words; WEAK means a hint with no action marker; ACTION means it
names a command, flag, setting, path, or concrete value. ACTION is necessary,
not sufficient -- the report prints every hint so a reader can disagree.

    .venv/bin/python scripts/error-hint-audit.py            # human summary
    .venv/bin/python scripts/error-hint-audit.py --out docs/error-hint-audit.md \
        --json docs/error-hint-audit.json
"""

from __future__ import annotations

import argparse
import ast
import copy
import json
import os
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "rein"
sys.path.insert(0, str(ROOT / "src"))

from rein.agent import AgentError, OpenAIClient  # noqa: E402
from rein.create import CreateError, add_files, create_project  # noqa: E402
from rein.graphics import GraphicError, sidecar_root  # noqa: E402
from rein.media import MediaError, MediaProbe  # noqa: E402
from rein.models import (  # noqa: E402
    AudioClip,
    GraphicClip,
    Marker,
    Media,
    Project,
    Track,
    VideoClip,
)
from rein.ops import OpError, apply_op, build_inverse  # noqa: E402
from rein.validator import validate  # noqa: E402

SCRATCH = Path(os.environ.get("TMPDIR", tempfile.gettempdir())) / "rein-h6"


# --------------------------------------------------------------------------
# screening
# --------------------------------------------------------------------------

ACTION_MARKERS = [
    r"`",                       # a command in backticks
    r"--\w",                    # a flag
    r"\bREIN_[A-Z_]+",          # a setting
    r"\bnpm \w",
    r"\bffmpeg\b",
    r"\bffprobe\b",
    r"\be\.g\.",
    r"\d+x\d+",                 # a concrete value
    r"\b(use|set|add|run|move|remove|trim|try|install|put|choose|pass|open|"
    r"change|shorten|drop|keep|check|define|clamp|give|wait|delete|rename|"
    r"clone|see|rebuild|fix|copy|downgrade|raise|lower|available)\b",
    r"\btop up\b",
    r"\bpoint it\b",
]
_ACTION = [re.compile(p, re.IGNORECASE) for p in ACTION_MARKERS]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 3}


def screen(hint: str | None, message: str) -> str:
    if hint is None or not hint.strip():
        return "MISSING"
    text = hint.strip()
    overlap = _words(text) & _words(message or "")
    hint_words = _words(text)
    if hint_words and len(overlap) / len(hint_words) >= 0.6:
        return "RESTATEMENT"
    if any(p.search(text) for p in _ACTION):
        return "ACTION"
    return "WEAK"


RANK = {"ACTION": 0, "WEAK": 1, "RESTATEMENT": 2, "MISSING": 3}


def worst(*verdicts: str) -> str:
    return max((v for v in verdicts if v), key=lambda v: RANK[v], default="ACTION")


@dataclass
class Site:
    module: str
    line: int
    family: str
    code: str
    hint_kind: str          # "literal" | "name" | "call" | "absent" | f-string
    hint_text: str | None
    message_text: str | None
    verdict: str


# --------------------------------------------------------------------------
# static inventory
# --------------------------------------------------------------------------

def _init_params(tree: ast.Module) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        for item in node.body:
            if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                names = [a.arg for a in item.args.args if a.arg != "self"]
                out[node.name] = names
    return out


def _node_text(node: ast.AST | None) -> tuple[str, str | None]:
    """(kind, literal-text-or-<dynamic>) for an argument node."""
    if node is None:
        return "absent", None
    if isinstance(node, ast.Constant):
        if node.value is None:
            return "absent", None
        if isinstance(node.value, str):
            return "literal", node.value
        return "literal", str(node.value)
    if isinstance(node, ast.JoinedStr):
        joined = "".join(
            v.value if isinstance(v, ast.Constant) else "{…}" for v in node.values
        )
        return "f-string", joined
    if isinstance(node, ast.Name):
        return "name", f"<{node.id}>"
    if isinstance(node, ast.Call):
        return "call", "<" + _call_name(node.func) + "(...)>"
    return type(node).__name__, "<dynamic>"


def _call_name(func: ast.AST) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return "?"


def _usable_default(node: ast.AST | None) -> bool:
    """A `= None` default carries nothing; a class attribute or real default does."""
    return node is not None and not (isinstance(node, ast.Constant) and node.value is None)


def _class_specs(trees: dict[str, ast.Module]) -> dict[str, dict]:
    """Parameter names and defaults for every error class's ``__init__``.

    Defaults matter: ``ProjectFileError`` ships a class-level hint, so a raise
    with one argument still carries an action and must not be scored MISSING.
    """
    specs: dict[str, dict] = {}
    for tree in trees.values():
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            spec: dict = {"params": [], "defaults": {}}
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                    params = [a.arg for a in item.args.args if a.arg != "self"]
                    spec["params"] = params
                    defaults = item.args.defaults
                    offset = len(params) - len(defaults)
                    for index, default in enumerate(defaults):
                        name_ = params[offset + index]
                        if _usable_default(default):
                            spec["defaults"].setdefault(name_, default)
                    for arg, default in zip(item.args.kwonlyargs, item.args.kw_defaults):
                        if _usable_default(default):
                            spec["defaults"].setdefault(arg.arg, default)
            if not spec["params"]:
                # a dataclass (Issue) declares its fields instead of __init__
                fields = [
                    item.target.id for item in node.body
                    if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
                ]
                if fields:
                    spec["params"] = fields
                    for item in node.body:
                        if (isinstance(item, ast.AnnAssign)
                                and isinstance(item.target, ast.Name)
                                and _usable_default(item.value)):
                            spec["defaults"][item.target.id] = item.value
            # a class-level default (ProjectFileError.code) is what a one-argument
            # raise actually carries
            for item in node.body:
                if (isinstance(item, ast.Assign) and len(item.targets) == 1
                        and isinstance(item.targets[0], ast.Name)
                        and isinstance(item.value, ast.Constant)):
                    name_ = item.targets[0].id
                    if name_ in ("code", "hint"):
                        spec["defaults"].setdefault(name_, item.value)
            specs[node.name] = spec
    return specs


def _screened(kind: str, text: str | None, message: str | None) -> str:
    """Score a hint we can see; refuse to score one computed at runtime."""
    if kind == "absent":
        return "MISSING"
    if kind in ("literal", "f-string", "default"):
        return screen(text, message or "")
    return "UNSCREENED"


def static_inventory() -> tuple[list[Site], dict[str, bool]]:
    trees: dict[str, ast.Module] = {}
    for path in sorted(SRC.glob("*.py")):
        trees[path.name] = ast.parse(path.read_text(encoding="utf-8"))
    specs = _class_specs(trees)
    params = {name: spec["params"] for name, spec in specs.items()}
    default_hint = {name: spec["defaults"].get("hint") for name, spec in specs.items()}
    # a class with no hint parameter cannot carry an action, whatever its call
    # sites say -- that is a structural gap, not an omission
    capable = {name: "hint" in spec["params"] for name, spec in specs.items()}

    sites: list[Site] = []
    # control flow, not a refusal: these never reach a user as an error message
    non_refusals = {"UserAbort", "_Unresolved"}
    for name, tree in trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                cls = _call_name(node.exc.func)
                if cls not in params or cls in non_refusals:
                    continue
                names = params[cls] or ["message"]
                values: dict[str, ast.AST] = {}
                for index, arg in enumerate(node.exc.args):
                    if index < len(names):
                        values[names[index]] = arg
                for kw in node.exc.keywords:
                    if kw.arg:
                        values[kw.arg] = kw.value
                used_default = False
                if "hint" not in values and default_hint.get(cls) is not None:
                    values["hint"] = default_hint[cls]  # type: ignore[assignment]
                    used_default = True
                if "code" not in values and "code" in params[cls]:
                    code_default = specs[cls]["defaults"].get("code")
                    if code_default is not None:
                        values["code"] = code_default  # type: ignore[assignment]
                code_kind, code_text = _node_text(values.get("code"))
                hint_kind, hint_text = _node_text(values.get("hint"))
                if used_default and hint_kind == "literal":
                    hint_kind = "default"
                msg_kind, msg_text = _node_text(values.get("message"))
                known_hint = hint_text if hint_kind in ("literal", "f-string", "default") else None
                code_label = (code_text if code_kind == "literal"
                              else "<no code>" if code_kind == "absent"
                              else "<dynamic>")
                sites.append(
                    Site(
                        module=name,
                        line=node.lineno,
                        family=cls,
                        code=code_label,
                        hint_kind=hint_kind,
                        hint_text=known_hint,
                        message_text=msg_text if msg_kind in ("literal", "f-string") else None,
                        verdict=_screened(hint_kind, hint_text, msg_text),
                    )
                )
            if isinstance(node, ast.Call) and _call_name(node.func) in ("err", "warn"):
                if len(node.args) < 3:
                    continue
                code_kind, code_text = _node_text(node.args[0])
                hint_node = node.args[3] if len(node.args) > 3 else None
                for kw in node.keywords:
                    if kw.arg == "hint":
                        hint_node = kw.value
                hint_kind, hint_text = _node_text(hint_node)
                msg_kind, msg_text = _node_text(node.args[2])
                sites.append(
                    Site(
                        module=name,
                        line=node.lineno,
                        family="validator." + _call_name(node.func),
                        code=code_text if code_kind == "literal" else "<dynamic>",
                        hint_kind=hint_kind,
                        hint_text=hint_text if hint_kind in ("literal", "f-string") else None,
                        message_text=msg_text if msg_kind in ("literal", "f-string") else None,
                        verdict=_screened(hint_kind, hint_text, msg_text),
                    )
                )
            if isinstance(node, ast.Call) and _call_name(node.func) == "Issue":
                if len(node.args) < 3:
                    continue
                code_kind, code_text = _node_text(node.args[0])
                hint_node = node.args[3] if len(node.args) > 3 else None
                hint_kind, hint_text = _node_text(hint_node)
                msg_kind, msg_text = _node_text(node.args[2])
                sites.append(
                    Site(
                        module=name,
                        line=node.lineno,
                        family="Issue",
                        code=code_text if code_kind == "literal" else "<dynamic>",
                        hint_kind=hint_kind,
                        hint_text=hint_text if hint_kind in ("literal", "f-string") else None,
                        message_text=msg_text if msg_kind in ("literal", "f-string") else None,
                        verdict=_screened(hint_kind, hint_text, msg_text),
                    )
                )
    return sites, capable


# --------------------------------------------------------------------------
# dynamic: validator
# --------------------------------------------------------------------------

def ok_probe(path: Path) -> MediaProbe:
    return MediaProbe(4.0, True, True, 960, 540, 30.0)


def silent_video(path: Path) -> MediaProbe:
    return MediaProbe(4.0, True, False, 960, 540, 30.0)


def audio_only(path: Path) -> MediaProbe:
    return MediaProbe(4.0, False, True, None, None, None)


def unreadable(path: Path) -> MediaProbe:
    raise MediaError("ffprobe failed for take.mp4: moov atom not found")


def base_project() -> Project:
    return Project(
        name="audit",
        fps=30,
        width=960,
        height=540,
        sample_rate=48000,
        media=[Media(id="take", path="take.mp4", kind="video")],
        tracks=[Track(id="v1", kind="video", clips=[VideoClip(id="a", media="take")])],
    )


def with_clip(project: Project, *, track: str = "v1", clip: object | None = None,
              kind: str = "video") -> Project:
    target = next((t for t in project.tracks if t.id == track), None)
    if target is None:
        target = Track(id=track, kind=kind, clips=[])  # type: ignore[arg-type]
        project.tracks.append(target)
    if clip is not None:
        target.clips.append(clip)  # type: ignore[arg-type]
    return project


def second_video_clip(clip_id: str = "b", start: str = "4s", **kwargs: object) -> VideoClip:
    return VideoClip(id=clip_id, media="take", timeline_start=start, **kwargs)  # type: ignore[arg-type]


@dataclass
class VCase:
    code: str
    planted: str
    build: "object"          # callable -> (Project, probe_fn)
    severity: str = "error"


def validator_cases() -> list[VCase]:
    def p(mut, probe=ok_probe):
        def build():
            project = base_project()
            mut(project)
            return project, probe
        return build

    def add_second(p_, **kwargs):
        p_.tracks[0].clips.append(second_video_clip(**kwargs))

    cases = [
        VCase("PROJECT_FPS", "fps=0", p(lambda x: setattr(x, "fps", 0))),
        VCase("PROJECT_SIZE", "width=1919 (odd)", p(lambda x: setattr(x, "width", 1919))),
        VCase("PROJECT_SAMPLE_RATE", "sample_rate=100", p(lambda x: setattr(x, "sample_rate", 100))),
        VCase("DUP_MEDIA_ID", "two media with id take",
              p(lambda x: x.media.append(Media(id="take", path="take.mp4", kind="video")))),
        VCase("DUP_MARKER", "two markers named m",
              p(lambda x: x.markers.extend([Marker(name="m", at="1s"), Marker(name="m", at="2s")]))),
        VCase("DUP_TRACK_ID", "second track id v1",
              p(lambda x: x.tracks.append(Track(id="v1", kind="video", clips=[])))),
        VCase("DUP_CLIP_ID", "clip id a on two tracks",
              p(lambda x: x.tracks.append(Track(id="v2", kind="video",
                                                clips=[VideoClip(id="a", media="take")])))),
        VCase("MEDIA_MISSING", "media path that is not on disk",
              p(lambda x: setattr(x.media[0], "path", "nope.mp4"))),
        VCase("MEDIA_UNREADABLE", "probe raises MediaError", p(lambda x: None, unreadable)),
        VCase("MEDIA_KIND", "declared video, probe says no video stream",
              p(lambda x: None, audio_only)),
        VCase("EMPTY_TRACK", "an empty overlay track",
              p(lambda x: x.tracks.append(Track(id="v2", kind="video", clips=[]))), "warning"),
        VCase("TRACK_KIND_MISMATCH", "video clip on an audio track",
              p(lambda x: x.tracks.append(Track(id="a1", kind="audio",
                                                clips=[VideoClip(id="b", media="take")])))),
        VCase("UNKNOWN_MEDIA", "clip.media points at nothing",
              p(lambda x: setattr(x.tracks[0].clips[0], "media", "ghost"))),
        VCase("MEDIA_NO_AUDIO", "probe says the video is silent",
              p(lambda x: None, silent_video), "warning"),
        VCase("GAIN_POSITIVE", "music gain +3 dB",
              p(lambda x: x.tracks.append(Track(id="a1", kind="audio", clips=[
                  AudioClip(id="m", media="take", gain_db=3.0)]))), "warning"),
        VCase("BASE_TRACK_EMPTY", "first video track empty, second has the picture",
              p(lambda x: (x.tracks[0].clips.clear(),
                           x.tracks.append(Track(id="v2", kind="video",
                                                 clips=[VideoClip(id="b", media="take")]))))),
        VCase("UNSUPPORTED_LAYOUT", "two audio tracks",
              p(lambda x: x.tracks.extend([
                  Track(id="a1", kind="audio", clips=[AudioClip(id="m1", media="take")]),
                  Track(id="a2", kind="audio", clips=[AudioClip(id="m2", media="take")])]))),
        VCase("NO_VIDEO_CLIPS", "audio only",
              p(lambda x: (x.tracks.clear(),
                           x.tracks.append(Track(id="a1", kind="audio",
                                                 clips=[AudioClip(id="m", media="take")])))),
              "warning"),
        VCase("TRACK_OVERLAP", "second clip starts at 1s over a 4s clip",
              p(lambda x: add_second(x, start="1s"))),
        VCase("LAYOUT_ON_BASE", "base clip x=10",
              p(lambda x: setattr(x.tracks[0].clips[0], "x", 10))),
        VCase("TRANSITION_ON_OVERLAY", "transition_in on an overlay clip",
              p(lambda x: x.tracks.append(Track(id="v2", kind="video", clips=[
                  VideoClip(id="b", media="take", timeline_start="0s", transition_in=0.5)])))),
        VCase("TRANSITION_NOT_JOINED", "transition on the track's first clip",
              p(lambda x: setattr(x.tracks[0].clips[0], "transition_in", 0.5))),
        VCase("TRANSITION_TOO_SHORT", "transition_in = 0.01s at 30 fps",
              p(lambda x: add_second(x, transition_in=0.01))),
        VCase("TRANSITION_TOO_LONG", "transition_in = 5s over 4s clips",
              p(lambda x: add_second(x, transition_in=5.0))),
        VCase("TRANSITION_FADE_CONFLICT", "transition + fade_in on the same edge",
              p(lambda x: add_second(x, transition_in=0.5, fade_in=0.2))),
        VCase("TRANSITION_NO_HANDLE", "transition with no handle at media start",
              p(lambda x: add_second(x, transition_in=0.4))),
        VCase("FADE_TOO_LONG", "fade_in 2s + fade_out 3s on a 4s clip",
              p(lambda x: (setattr(x.tracks[0].clips[0], "fade_in", 2.0),
                           setattr(x.tracks[0].clips[0], "fade_out", 3.0)))),
        VCase("MARKER_AFTER_END", "marker at 99s",
              p(lambda x: x.markers.append(Marker(name="late", at="99s"))), "warning"),
        # resolver codes reachable through validate()
        VCase("UNKNOWN_MARKER", "timeline_start = marker:nope",
              p(lambda x: setattr(x.tracks[0].clips[0], "timeline_start", "marker:nope"))),
        VCase("BAD_ANCHOR", "timeline_start = hello",
              p(lambda x: setattr(x.tracks[0].clips[0], "timeline_start", "hello"))),
        VCase("TIMELINE_NEGATIVE", "timeline_start = 0s-1s (negative offset)",
              p(lambda x: setattr(x.tracks[0].clips[0], "timeline_start", "0s-1s"))),
        VCase("ZERO_DURATION", "graphic duration 0.01s at 30 fps",
              p(lambda x: x.tracks.append(Track(id="g1", kind="graphics", clips=[
                  GraphicClip(id="g", composition="title", duration=0.01,
                              props={"text": "hi"})])))),
        VCase("SOURCE_OUT_OF_BOUNDS", "source_out 9s on a 4s media",
              p(lambda x: setattr(x.tracks[0].clips[0], "source_out", "9s"))),
        VCase("ANCHOR_NO_INDEX", "source_in = word:take:1.start, no index",
              p(lambda x: setattr(x.tracks[0].clips[0], "source_in", "word:take:1.start"))),
        VCase("MARKER_REF", "marker defined as marker:y",
              p(lambda x: x.markers.append(Marker(name="x", at="marker:y")))),
        VCase("UNRESOLVABLE_ANCHORS", "timeline_start = clip:ghost.start",
              p(lambda x: x.tracks[0].clips.append(second_video_clip(
                  clip_id="b", start="clip:ghost.start")))),
    ]
    return cases


@dataclass
class Firing:
    code: str
    hint: str | None
    severity: str
    verdict: str


def run_validator(cases: list[VCase]) -> tuple[list[dict], dict[str, list[Firing]]]:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    seen: dict[str, list[Firing]] = {}
    for case in cases:
        work = Path(tempfile.mkdtemp(dir=SCRATCH))
        (work / "take.mp4").write_bytes(b"")
        project, probe = case.build()
        report = validate(project, work, probe_fn=probe)
        issues = report.issues
        for issue in issues:
            seen.setdefault(issue.code, []).append(
                Firing(issue.code, issue.hint, issue.severity, screen(issue.hint, issue.message))
            )
        match = [i for i in issues if i.code == case.code]
        rows.append({
            "code": case.code,
            "planted": case.planted,
            "severity": case.severity,
            "fired": bool(match),
            "hint": match[0].hint if match else None,
            "message": match[0].message if match else None,
            "verdict": screen(match[0].hint, match[0].message) if match else "NOT CAUGHT",
            "extra": sorted({i.code for i in issues if i.code != case.code}),
        })
    return rows, seen


# --------------------------------------------------------------------------
# dynamic: ops
# --------------------------------------------------------------------------

BASE_DOC = {
    "name": "audit",
    "fps": 30,
    "width": 960,
    "height": 540,
    "sample_rate": 48000,
    "media": [
        {"id": "take", "path": "take.mp4", "kind": "video"},
        {"id": "music", "path": "music.wav", "kind": "audio"},
    ],
    "markers": [{"name": "m", "at": "1s"}],
    "tracks": [
        {"id": "v1", "kind": "video", "clips": [
            {"kind": "video", "id": "a", "media": "take", "timeline_start": "0s",
             "source_in": "media.start", "source_out": "media.end"}]},
        {"id": "a1", "kind": "audio", "clips": [
            {"kind": "audio", "id": "m", "media": "music", "timeline_start": "0s",
             "source_in": "media.start", "source_out": "media.end"}]},
        {"id": "v2", "kind": "video", "clips": []},
        {"id": "g1", "kind": "graphics", "clips": []},
    ],
}

OPS = [
    "add_clip", "add_graphic", "remove_clip", "trim_clip", "move_clip", "trim_head",
    "set_speed", "set_audio", "set_fade", "set_duck", "set_transition", "set_layout",
    "set_graphic", "replace_clips", "set_markers", "add_media", "remove_media",
    "add_track", "remove_track", "batch",
]

VARIANTS: list[tuple[str, dict]] = [
    ("empty args", {}),
    ("unknown track", {"track": "nope", "clip_id": "a"}),
    ("unknown clip", {"track": "v1", "clip_id": "nope"}),
    ("empty clip object", {"track": "v1", "clip": {}}),
    ("clip without media", {"track": "v1", "clip": {"id": "z"}}),
    ("duplicate clip id", {"track": "v2", "clip": {"id": "a", "kind": "video",
                                                   "media": "take"}}),
    ("graphic into a video track", {"track": "v1", "clip": {"id": "g", "kind": "graphic",
                                                            "composition": "title"}}),
    ("unknown id", {"id": "nope"}),
    ("speed 0", {"track": "v1", "clip_id": "a", "speed": 0}),
    ("gain as text", {"track": "a1", "clip_id": "m", "gain_db": "loud"}),
    ("negative fade", {"track": "v1", "clip_id": "a", "fade_in": -1}),
    ("unknown transition kind", {"track": "v1", "clip_id": "a",
                                 "transition_kind": "spin"}),
    ("fractional pixel", {"track": "v1", "clip_id": "a", "x": 1.5}),
    ("scale 9", {"track": "v1", "clip_id": "a", "scale": 9}),
    ("graphic duration 0", {"track": "g1", "clip_id": "a", "duration": 0}),
    ("int timeline_start", {"track": "v1", "clip_id": "a", "timeline_start": 3}),
    ("trim without range", {"track": "v1", "clip_id": "a"}),
    ("remove a non-empty track", {"id": "v1"}),
    ("remove media in use", {"id": "take"}),
    ("add duplicate track", {"track": {"id": "v1", "kind": "video", "clips": []}}),
    ("batch with an unknown step", {"ops": [{"op": "nope", "args": {}}]}),
    ("nested batch", {"ops": [{"op": "batch", "args": {"ops": [{"op": "set_fade",
                                                                "args": {}}]}}]}),
    ("batch with no ops", {"ops": []}),
    ("replace_clips without clips", {"track": "v1"}),
]


def run_ops() -> tuple[dict[str, dict], list[dict]]:
    seen: dict[str, dict] = {}
    misses: list[dict] = []
    attempts = 0
    for op in OPS:
        for label, variant in VARIANTS:
            for entry, fn in (("build_inverse", build_inverse), ("apply_op", apply_op)):
                attempts += 1
                doc = copy.deepcopy(BASE_DOC)
                try:
                    fn(doc, op, dict(variant))
                except OpError as exc:
                    record = seen.setdefault(exc.code, {"count": 0, "hints": [], "all": [],
                                                        "sites": []})
                    record["count"] += 1
                    record["all"].append(exc.hint)
                    if exc.hint:
                        record["hints"].append(exc.hint)
                    record["sites"].append(f"{op}/{label}/{entry}")
                except Exception as exc:  # a non-OpError is itself a finding
                    misses.append({"op": op, "variant": label, "entry": entry,
                                   "type": type(exc).__name__, "text": str(exc)[:120]})
    return seen, misses


# --------------------------------------------------------------------------
# dynamic: create
# --------------------------------------------------------------------------

def run_create() -> list[dict]:
    rows: list[dict] = []
    work = Path(tempfile.mkdtemp(dir=SCRATCH))
    take = work / "take.mp4"
    take.write_bytes(b"")
    empty = work / "empty.mp4"
    empty.write_bytes(b"")
    folder = work / "folder"
    folder.mkdir()

    def attempt(label: str, fn):
        try:
            fn()
            rows.append({"code": "NO ERROR", "planted": label, "hint": None,
                         "verdict": "NOT CAUGHT"})
        except CreateError as exc:
            rows.append({"code": exc.code, "planted": label, "hint": exc.hint,
                         "verdict": screen(exc.hint, exc.message)})
        except Exception as exc:
            rows.append({"code": type(exc).__name__, "planted": label, "hint": None,
                         "verdict": "NOT_CREATE_ERROR", "text": str(exc)[:120]})

    attempt("missing file", lambda: create_project(
        work / "p1", files=[work / "ghost.mp4"], probe_fn=ok_probe))
    attempt("a directory as media", lambda: create_project(
        work / "p2", files=[folder], probe_fn=ok_probe))
    attempt("file with neither stream", lambda: create_project(
        work / "p3", files=[empty], probe_fn=lambda _p: MediaProbe(1.0, False, False)))
    attempt("audio only, first_cut on", lambda: create_project(
        work / "p4", files=[take], probe_fn=audio_only))

    created, _ = create_project(work / "p5", files=[take], probe_fn=ok_probe)
    attempt("project already exists", lambda: create_project(work / "p5", files=[take],
                                                             probe_fn=ok_probe))
    attempt("add with no files", lambda: add_files(created, []))
    return rows


# --------------------------------------------------------------------------
# dynamic: agent
# --------------------------------------------------------------------------

class _Handler(BaseHTTPRequestHandler):
    status = 402
    body = b'{"error": "planted"}'

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        self.send_response(type(self).status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(type(self).body)

    def log_message(self, *args):  # silence
        pass


def run_agent() -> list[dict]:
    rows: list[dict] = []
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}/v1"

    try:
        for status in (400, 401, 402, 403, 404, 418, 429, 500, 503):
            _Handler.status = status
            _Handler.body = b'{"error": "planted"}'
            client = OpenAIClient(model="x", api_key="k", base_url=base, timeout=5)
            try:
                client.complete([{"role": "user", "content": "hi"}], [])
            except AgentError as exc:
                rows.append({"code": f"{exc.code} HTTP {status}", "planted": f"HTTP {status}",
                             "hint": exc.hint, "verdict": screen(exc.hint, exc.message)})

        _Handler.status = 200
        _Handler.body = b"not json at all"
        client = OpenAIClient(model="x", api_key="k", base_url=base, timeout=5)
        try:
            client.complete([{"role": "user", "content": "hi"}], [])
        except AgentError as exc:
            rows.append({"code": exc.code, "planted": "HTTP 200, body is not JSON",
                         "hint": exc.hint, "verdict": screen(exc.hint, exc.message)})

        _Handler.body = b'{"choices": []}'
        try:
            client.complete([{"role": "user", "content": "hi"}], [])
        except AgentError as exc:
            rows.append({"code": exc.code, "planted": "HTTP 200, no choices",
                         "hint": exc.hint, "verdict": screen(exc.hint, exc.message)})
    finally:
        server.shutdown()
        server.server_close()

    # unreachable: a port that was closed a moment ago
    probe = HTTPServer(("127.0.0.1", 0), _Handler)
    dead_port = probe.server_address[1]
    probe.server_close()
    client = OpenAIClient(model="x", api_key="k",
                          base_url=f"http://127.0.0.1:{dead_port}/v1", timeout=2)
    try:
        client.complete([{"role": "user", "content": "hi"}], [])
    except AgentError as exc:
        rows.append({"code": exc.code, "planted": "connection refused", "hint": exc.hint,
                     "verdict": screen(exc.hint, exc.message)})

    # no key: from_env with the environment and .env cleared
    work = Path(tempfile.mkdtemp(dir=SCRATCH))
    with clean_env():
        old = os.getcwd()
        os.chdir(work)
        try:
            OpenAIClient.from_env(work)
        except AgentError as exc:
            rows.append({"code": exc.code, "planted": "no REIN_API_KEY anywhere",
                         "hint": exc.hint, "verdict": screen(exc.hint, exc.message)})
        finally:
            os.chdir(old)
    return rows


@contextmanager
def clean_env():
    keys = ["REIN_API_KEY", "TOKENHARBOR_API_KEY", "REIN_BASE_URL",
            "TOKENHARBOR_BASE_URL", "REIN_MODEL", "REIN_GRAPHICS_DIR"]
    saved = {k: os.environ.get(k) for k in keys}
    for k in keys:
        os.environ.pop(k, None)
    try:
        yield
    finally:
        for k, value in saved.items():
            if value is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = value


# --------------------------------------------------------------------------
# dynamic: graphics
# --------------------------------------------------------------------------

def run_graphics() -> list[dict]:
    rows: list[dict] = []
    empty = Path(tempfile.mkdtemp(dir=SCRATCH))
    os.environ["REIN_GRAPHICS_DIR"] = str(empty)
    try:
        try:
            sidecar_root()
            rows.append({"code": "NO ERROR", "planted": "REIN_GRAPHICS_DIR -> empty dir",
                         "hint": None, "verdict": "NOT CAUGHT"})
        except GraphicError as exc:
            rows.append({"code": "GRAPHICS_DIR", "planted": "REIN_GRAPHICS_DIR -> empty dir",
                         "hint": exc.hint, "verdict": screen(exc.hint, str(exc))})
    finally:
        os.environ.pop("REIN_GRAPHICS_DIR", None)
    return rows


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------

def md_cell(text: str | None, limit: int = 110) -> str:
    if text is None:
        return "—"
    text = " ".join(text.split()).replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def build_report(sites: list[Site], capable: dict[str, bool],
                 validator_rows: list[dict],
                 validator_seen: dict[str, list[Firing]], op_seen: dict[str, dict],
                 op_misses: list[dict], create_rows: list[dict],
                 agent_rows: list[dict], graphic_rows: list[dict]) -> tuple[str, dict]:
    by_family: dict[str, list[Site]] = {}
    for site in sites:
        by_family.setdefault(site.family, []).append(site)

    literal = [s for s in sites if s.code not in ("<dynamic>", "<no code>")]
    no_code = [s for s in sites if s.code == "<no code>"]
    no_code_by_family: dict[str, int] = {}
    for site in no_code:
        no_code_by_family[site.family] = no_code_by_family.get(site.family, 0) + 1
    # a hint passed as a name/expression is not screenable statically; it is
    # counted, but it does not vote on a code's verdict
    judged = [s for s in literal if s.verdict in RANK]
    unjudged = [s for s in literal if s.verdict not in RANK]
    verdicts = {v: sum(1 for s in judged if s.verdict == v) for v in RANK}
    dynamic_sites = [s for s in sites if s.code == "<dynamic>"]

    # per-code worst static verdict
    code_sites: dict[str, list[Site]] = {}
    for site in judged:
        code_sites.setdefault(site.code, []).append(site)
    static_worst = {code: worst(*(s.verdict for s in items)) for code, items in code_sites.items()}

    missing_sites = [s for s in judged if s.verdict == "MISSING"]
    structural_missing = [
        s for s in missing_sites if s.family in capable and not capable[s.family]
    ]
    omitted_missing = [s for s in missing_sites if s not in structural_missing]
    struct_families: dict[str, int] = {}
    for site in structural_missing:
        struct_families[site.family] = struct_families.get(site.family, 0) + 1

    dynamic_codes = {row["code"] for row in validator_rows if row["fired"]}
    dynamic_codes |= set(validator_seen)
    dynamic_codes |= set(op_seen)
    dynamic_codes |= {row["code"] for row in create_rows if row["code"] != "NO ERROR"}
    dynamic_codes |= {row["code"].split(" ")[0] for row in agent_rows}
    unprovoked = sorted(code for code in static_worst if code not in dynamic_codes)

    lines: list[str] = []
    add = lines.append
    add("# H6 — the refusal-hint sweep")
    add("")
    add("Generated by `scripts/error-hint-audit.py` (rerun it; the report is not "
        "hand-maintained).")
    add("")
    add("Every refusal rein can produce was inventoried from the source (AST, so "
        "unreached branches count) and then provoked with planted input, reading the "
        "hint off the object that actually raised. A hint is screened, not judged: the "
        "screen flags structure, and every hint is printed for a human to disagree with.")
    add("")
    add("## Headline")
    add("")
    no_code_note = ", ".join(
        f"`{fam}` {n}" for fam, n in sorted(no_code_by_family.items(), key=lambda kv: -kv[1])
    )
    add(f"- **{len(literal)}** static refusal sites produce a **literal** code; "
        f"**{len(dynamic_sites)}** compute their code at runtime; "
        f"**{len(no_code)}** carry no stable code at all ({no_code_note}).")
    add(f"- Static screen over the {len(judged)} sites whose hint is visible in the "
        f"source: **{verdicts['ACTION']} ACTION**, **{verdicts['WEAK']} WEAK**, "
        f"**{verdicts['RESTATEMENT']} RESTATEMENT**, **{verdicts['MISSING']} MISSING**; "
        f"{len(unjudged)} more pass a computed hint (`_http_hint(...)`) that cannot be "
        f"scored without running the code.")
    add(f"- Dynamic: **{len(validator_rows)}** validator probes "
        f"({sum(1 for r in validator_rows if r['fired'])} fired the planted code), "
        f"**{sum(v['count'] for v in op_seen.values())}** op refusals over "
        f"{len(OPS)} ops × {len(VARIANTS)} arg shapes × 2 entry points, "
        f"**{len(create_rows)}** create probes, **{len(agent_rows)}** agent probes.")
    weak_codes = sorted(c for c, v in static_worst.items() if v in ("MISSING", "RESTATEMENT", "WEAK"))
    add(f"- Of the {len(missing_sites)} MISSING sites, **{len(structural_missing)} sit in "
        f"a class with no `hint` parameter at all** (cannot speak even in principle) "
        f"and **{len(omitted_missing)} omitted a hint the class accepts**.")
    if struct_families:
        add("  - no hint field: " + ", ".join(
            f"`{fam}` {count}" for fam, count in sorted(
                struct_families.items(), key=lambda kv: -kv[1])))
    add(f"- Codes whose every static site falls short of an action ({len(weak_codes)}): "
        + (", ".join(f"`{c}`" for c in weak_codes) if weak_codes else "none") + ".")
    add("")

    add("## Static inventory")
    add("")
    add("| family | sites | ACTION | WEAK | RESTATEMENT | MISSING |")
    add("|---|---|---|---|---|---|")
    for family, items in sorted(by_family.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        lit = [s for s in items if s.verdict in RANK]
        counts = {v: sum(1 for s in lit if s.verdict == v) for v in RANK}
        add(f"| `{family}` | {len(items)} | {counts['ACTION']} | {counts['WEAK']} | "
            f"{counts['RESTATEMENT']} | {counts['MISSING']} |")
    add("")
    add(f"`<dynamic>` codes are re-raised from a caught exception; their hint is whatever "
        f"the original site supplied, and whether it survives the hop is measured below "
        f"(a site that drops `exc.hint` shows up as MISSING in the dynamic table). "
        f"{len(unjudged)} literal-code sites pass the hint as an expression and are "
        f"counted in the site total but not scored.")
    add("")

    add("## Codes that fall short (static)")
    add("")
    add("Every code where the *worst* site lacks an action hint. One row per code; "
        "the hint text is from the worst site.")
    add("")
    add("| code | worst | sites | hint param | hint as written |")
    add("|---|---|---|---|---|")
    for code in weak_codes:
        items = [s for s in code_sites[code]]
        w = static_worst[code]
        sample = next((s for s in items if s.verdict == w), items[0])
        caps = {capable.get(s.family) for s in items
                if not s.family.startswith(("validator", "Issue"))}
        param = ("—" if not caps else
                 "yes" if caps == {True} else "no" if caps == {False} else "mixed")
        add(f"| `{code}` | {w} | {len(items)} | {param} | {md_cell(sample.hint_text)} |")
    add("")

    add("## Validator matrix")
    add("")
    add("| code | planted | fired | hint | screen | also raised |")
    add("|---|---|---|---|---|---|")
    for row in validator_rows:
        add(f"| `{row['code']}` | {md_cell(row['planted'], 60)} | "
            f"{'yes' if row['fired'] else '**NO**'} | {md_cell(row['hint'])} | "
            f"{row['verdict']} | {', '.join(f'`{c}`' for c in row['extra']) or '—'} |")
    add("")

    add("## Op matrix")
    add("")
    add(f"Every op × {len(VARIANTS)} malformed arg shapes × both entry points "
        f"(`build_inverse`, `apply_op`). Codes raised, how many of those raises carried a "
        "hint at all, and the hint from the worst-scoring one.")
    add("")
    add("| code | raised | with a hint | hint at its worst | screen |")
    add("|---|---|---|---|---|")
    for code, record in sorted(op_seen.items()):
        verdicts_by_hint = [(screen(h, ""), h) for h in record["all"]]
        worst_hint = next((h for v, h in verdicts_by_hint if v == "MISSING"), None)
        if worst_hint is None:
            worst_hint = max(verdicts_by_hint, key=lambda pair: RANK[pair[0]])[1]
        worst_verdict = max((v for v, _ in verdicts_by_hint), key=lambda v: RANK[v])
        add(f"| `{code}` | {record['count']} | {len(record['hints'])} | "
            f"{md_cell(worst_hint)} | {worst_verdict} |")
    add("")
    if op_misses:
        add("**Non-`OpError` exceptions during the op grid** (each is a defect: the "
            "caller expects a refusal, not a crash):")
        add("")
        for miss in op_misses:
            add(f"- `{miss['op']}` / {miss['variant']} / {miss['entry']} → "
                f"`{miss['type']}`: `{md_cell(miss['text'], 90)}`")
        add("")

    add("## Create matrix")
    add("")
    add("| code | planted | hint | screen |")
    add("|---|---|---|---|")
    for row in create_rows:
        add(f"| `{row['code']}` | {md_cell(row['planted'], 50)} | {md_cell(row['hint'])} | "
            f"{row['verdict']} |")
    add("")

    add("## Agent matrix")
    add("")
    add("A local HTTP server returned each status; no provider was contacted and no "
        "token was spent.")
    add("")
    add("| code | planted | hint | screen |")
    add("|---|---|---|---|")
    for row in agent_rows:
        add(f"| `{row['code']}` | {md_cell(row['planted'], 50)} | {md_cell(row['hint'])} | "
            f"{row['verdict']} |")
    add("")

    add("## Graphics matrix")
    add("")
    add("| code | planted | hint | screen |")
    add("|---|---|---|---|")
    for row in graphic_rows:
        add(f"| `{row['code']}` | {md_cell(row['planted'], 50)} | {md_cell(row['hint'])} | "
            f"{row['verdict']} |")
    add("")

    add("## Unprovoked")
    add("")
    if unprovoked:
        add("Codes that appear in the static inventory but never fired in any dynamic "
            "cell. That is not proof they lack a hint — only proof this script does not "
            "reach them, so they are listed rather than claimed:")
        add("")
        add(", ".join(f"`{c}`" for c in unprovoked))
    else:
        add("Every literal code in the inventory fired at least once.")
    add("")

    add("## What this does not cover")
    add("")
    add("- **Semantic quality.** The screen matches markers; a hint can name `--force` "
        "and still be wrong. Every hint is printed above so the reading is auditable, "
        "but the ACTION count is an upper bound on \"the hint helps\".")
    add("- **The preview/HTTP surface.** Its refusals are JSON error objects built in "
        "`preview.py` handlers, not exceptions from the modules swept here.")
    add("- **`WorkspaceError`, `UploadError`, `CommentError`, `LookError`, "
        "`IndexBuildError`, `RenderError`, `SessionError` raise sites** are inventoried "
        "statically only; provoking them needs a served workspace, a multipart upload "
        "or a full render, which is the H7/H8 surface.")
    add("- **Remotion's own failures.** `GraphicError` around the sidecar was provoked "
        "only for a bad `REIN_GRAPHICS_DIR`; the render path needs Node.")
    add("")

    add("## Method notes")
    add("")
    add("- Static: `ast` over `src/rein/*.py`; every `raise <Error>(...)` is mapped "
        "against that class's `__init__` parameter names (positional *and* keyword), "
        "plus the validator's `err`/`warn` helpers and `Issue(...)`.")
    add("- Screen: MISSING = no hint; RESTATEMENT = ≥60% of the hint's content words "
        "appear in the message; ACTION = contains a command, flag, `REIN_*` setting, "
        "`e.g.`, a `WxH` value, or an imperative from a fixed verb list; anything else "
        "is WEAK.")
    add("- Dynamic: the real functions — `validate`, `build_inverse`/`apply_op`, "
        "`create_project`, `OpenAIClient.complete`, `sidecar_root`. No mocks except the "
        "media probe (fakes are the suite's standard) and the local HTTP server.")
    add("")

    summary = {
        "sites": len(literal),
        "dynamic_code_sites": len(dynamic_sites),
        "verdicts": verdicts,
        "validator": {"cases": len(validator_rows),
                      "fired": sum(1 for r in validator_rows if r["fired"])},
        "ops": {"attempts": sum(v["count"] for v in op_seen.values()),
                "codes": sorted(op_seen)},
        "weak_codes": weak_codes,
        "unprovoked": unprovoked,
    }
    return "\n".join(lines) + "\n", summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", help="write the markdown report here")
    parser.add_argument("--json", dest="json_out", help="write the summary JSON here")
    args = parser.parse_args()

    SCRATCH.mkdir(parents=True, exist_ok=True)
    sites, capable = static_inventory()
    validator_rows, validator_seen = run_validator(validator_cases())
    op_seen, op_misses = run_ops()
    create_rows = run_create()
    agent_rows = run_agent()
    graphic_rows = run_graphics()
    report, summary = build_report(sites, capable, validator_rows, validator_seen, op_seen,
                                   op_misses, create_rows, agent_rows, graphic_rows)

    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(summary, indent=2) + "\n",
                                       encoding="utf-8")
    if not args.out:
        print(report)

    print(f"sites={summary['sites']} dynamic={summary['dynamic_code_sites']} "
          f"verdicts={summary['verdicts']} "
          f"validator_fired={summary['validator']['fired']}/{summary['validator']['cases']} "
          f"op_refusals={summary['ops']['attempts']} "
          f"weak_codes={len(summary['weak_codes'])} "
          f"op_crashes={len(op_misses)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
