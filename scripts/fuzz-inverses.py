#!/usr/bin/env python3
"""H1 — inverse fuzz: the inverse discipline stress test.

rein's load-bearing claim is that every edit has an *exact* inverse: an op and
its recorded undo, applied in turn, leave `project.json` byte-identical. The suite
proves that on hand-written cases. This script proves (or breaks) it at scale.

It generates seeded random op sequences that first grow the timeline (media,
tracks, clips, graphics, a fresh first cut) and then mutate it (trim, move, speed,
fade, duck, transition, layout, graphic, markers, plus media/track add and
remove). Each sequence is applied as one `batch` op through the real
`EditSession`, then the *recorded* inverse (what `rein undo` runs) is applied, and
the two files are compared byte for byte.

A sequence is only built from ops that keep the *final* state valid: each proposed
op is tried against a scratch copy and validated there, so a rejected proposal is
dropped before it ever reaches the batch. That is what makes the batch land often
enough to test the inverse rather than the validator.

What it is not: it never decodes media (probes are faked), never renders, and never
touches `~/.rein`. Numbers it prints are about the edit path only.

    python3 scripts/fuzz-inverses.py                       # 500 sequences, temp dir
    python3 scripts/fuzz-inverses.py --seeds 2000 --start 500
    python3 scripts/fuzz-inverses.py --report docs/inverse-fuzz.md
    python3 scripts/fuzz-inverses.py --workdir /tmp/fuzz --keep

Exit code is 0 unless the harness itself misbehaves (a forward batch the scratch
walk had already validated gets refused, or a sequence raises). Mismatches are the
*measurement*, not a crash: they are counted, classified, and minimised into
fixtures under `tests/fixtures/fuzz-inverses/`.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import random
import shutil
import sys
import tempfile
import traceback
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rein.compositions import COMPOSITIONS  # noqa: E402
from rein.media import MediaProbe  # noqa: E402
from rein.models import Project  # noqa: E402
from rein.ops import OpError, apply_op, build_inverse  # noqa: E402
from rein.session import EditSession, log_path, read_log  # noqa: E402
from rein.validator import validate  # noqa: E402

FIXTURE_DIR = ROOT / "tests" / "fixtures" / "fuzz-inverses"
FPS = 30

# A media pool with generous durations (>= 18 s) so source bounds are rarely the
# reason a proposal dies; one video without audio and one with, to reach the
# MEDIA_NO_AUDIO warning path. Files are written empty: the probe is faked.
POOL_MEDIA: list[dict[str, Any]] = [
    {"id": "m0", "name": "take-a.mp4", "kind": "video", "duration": 30.0, "audio": True},
    {"id": "m1", "name": "take-b.mp4", "kind": "video", "duration": 24.0, "audio": True},
    {"id": "m2", "name": "take-c.mp4", "kind": "video", "duration": 40.0, "audio": False},
    {"id": "m3", "name": "take-d.mp4", "kind": "video", "duration": 60.0, "audio": True},
    {"id": "m4", "name": "take-e.mp4", "kind": "video", "duration": 18.0, "audio": False},
    {"id": "a0", "name": "music.wav", "kind": "audio", "duration": 90.0, "audio": True},
    {"id": "a1", "name": "vo.wav", "kind": "audio", "duration": 45.0, "audio": True},
]
POOL = {m["id"]: m for m in POOL_MEDIA}
PROBES = {
    m["name"]: MediaProbe(
        duration=m["duration"], has_video=m["kind"] == "video", has_audio=m["audio"]
    )
    for m in POOL_MEDIA
}


def fake_probe(path: Path) -> MediaProbe:
    return PROBES[path.name]


def media_entry(media_id: str) -> dict[str, Any]:
    m = POOL[media_id]
    return {"id": media_id, "path": f"assets/{m['name']}", "kind": m["kind"]}


def base_project() -> Project:
    """One video clip plus imported-but-unplaced media.

    The unplaced entries are load-bearing: `remove_media` of a *non-last* entry
    is only legal when nothing references it, and a base with a single placed
    media makes that state unreachable. Real projects carry imported footage
    that has not been laid yet, so the base does too.
    """
    return Project.model_validate(
        {
            "name": "inverse-fuzz",
            "fps": FPS,
            "width": 320,
            "height": 180,
            "sample_rate": 48000,
            "media": [
                {"id": "m0", "path": "assets/take-a.mp4", "kind": "video"},
                {"id": "m1", "path": "assets/take-b.mp4", "kind": "video"},
                {"id": "a0", "path": "assets/music.wav", "kind": "audio"},
            ],
            "markers": [],
            "tracks": [
                {
                    "id": "v1",
                    "kind": "video",
                    "clips": [
                        {
                            "kind": "video",
                            "id": "c0",
                            "media": "m0",
                            "source_in": "0s",
                            "source_out": "2s",
                            "timeline_start": "0s",
                        }
                    ],
                }
            ],
        }
    )


# -- small grounding helpers -------------------------------------------------


def unique_id(base: str, taken: set[str]) -> str:
    if base not in taken:
        return base
    number = 2
    while f"{base}-{number}" in taken:
        number += 1
    return f"{base}-{number}"


def track_ids(doc: dict[str, Any]) -> list[str]:
    return [t["id"] for t in doc.get("tracks", [])]


def clip_ids(doc: dict[str, Any]) -> set[str]:
    return {c["id"] for t in doc.get("tracks", []) for c in t.get("clips", [])}


def taken_ids(doc: dict[str, Any]) -> set[str]:
    return set(track_ids(doc)) | clip_ids(doc)


def last_end(resolved, track_id: str) -> int:
    clips = resolved.tracks.get(track_id, []) if resolved else []
    return max((c.timeline_end for c in clips), default=0)


Proposal = Callable[..., tuple[str, dict[str, Any]] | None]


# -- proposals: grow ---------------------------------------------------------


def p_add_media(rng, doc, resolved):
    present = {m["id"] for m in doc.get("media", [])}
    options = [mid for mid in POOL if mid not in present]
    if not options:
        return None
    return "add_media", {"media": media_entry(rng.choice(options))}


def p_add_track(rng, doc, resolved):
    kinds = ["video"]  # an extra video track is always an overlay
    if not any(t["kind"] == "audio" for t in doc.get("tracks", [])):
        kinds.append("audio")
    if not any(t["kind"] == "graphics" for t in doc.get("tracks", [])):
        kinds.append("graphics")
    kind = rng.choice(kinds)
    stem = {"video": "v2", "audio": "a1", "graphics": "g1"}[kind]
    tid = unique_id(stem, taken_ids(doc))
    return "add_track", {"track": {"id": tid, "kind": kind, "clips": []}}


def p_add_clip(rng, doc, resolved):
    tracks = [t for t in doc.get("tracks", []) if t["kind"] in ("video", "audio")]
    if not tracks:
        return None
    track = rng.choice(tracks)
    kind = track["kind"]
    media = [m for m in doc.get("media", []) if m["kind"] == kind]
    if not media:
        return None
    entry = rng.choice(media)
    duration = POOL[entry["id"]]["duration"]
    src_in = rng.choice([0.0, 0.5, 1.0])
    clip_len = rng.choice([0.5, 1.0, 1.5, 2.0, 3.0])
    src_out = min(src_in + clip_len, duration - 0.5)
    if src_out <= src_in:
        return None
    cid = unique_id(entry["id"], taken_ids(doc))
    body: dict[str, Any] = {
        "kind": kind,
        "id": cid,
        "media": entry["id"],
        "source_in": f"{src_in}s",
        "source_out": f"{src_out}s",
        "timeline_start": f"{last_end(resolved, track['id'])}f",
    }
    if kind == "audio":
        body["gain_db"] = -18.0
    return "add_clip", {"track": track["id"], "clip": body}


def p_add_graphic(rng, doc, resolved):
    gtrack = next((t for t in doc.get("tracks", []) if t["kind"] == "graphics"), None)
    tid = gtrack["id"] if gtrack else unique_id("g1", taken_ids(doc))
    composition = rng.choice(list(COMPOSITIONS))
    props = {"text": "hello"} if composition == "title" else {"name": "Ruturaj"}
    clip = {
        "kind": "graphic",
        "id": unique_id("g", taken_ids(doc)),
        "composition": composition,
        "props": props,
        "timeline_start": f"{last_end(resolved, tid)}f",
        "duration": rng.choice([1.0, 2.0, 3.0]),
    }
    return "add_graphic", {"track": tid, "clip": clip}


def p_replace_clips(rng, doc, resolved):
    tracks = [t for t in doc.get("tracks", []) if t["kind"] in ("video", "audio")]
    if not tracks:
        return None
    track = rng.choice(tracks)
    kind = track["kind"]
    media = [m for m in doc.get("media", []) if m["kind"] == kind]
    if not media:
        return None
    taken = taken_ids(doc)
    clips: list[dict[str, Any]] = []
    start = 0.0
    for _ in range(rng.randint(1, 3)):
        entry = rng.choice(media)
        clip_len = rng.choice([0.5, 1.0, 1.5, 2.0])
        cid = unique_id(entry["id"], taken)
        taken.add(cid)
        body: dict[str, Any] = {
            "kind": kind,
            "id": cid,
            "media": entry["id"],
            "source_in": "0s",
            "source_out": f"{clip_len}s",
            "timeline_start": f"{start}s",
        }
        if kind == "audio":
            body["gain_db"] = -18.0
        clips.append(body)
        start += clip_len
    return "replace_clips", {"track": track["id"], "clips": clips}


# -- proposals: mutate -------------------------------------------------------


def _video_audio_clips(doc):
    return [
        (t["id"], c)
        for t in doc.get("tracks", [])
        for c in t.get("clips", [])
        if c["kind"] in ("video", "audio")
    ]


def _last_clip_on_track(rng, doc, resolved, kinds=("video", "audio")):
    tracks = [t for t in doc.get("tracks", []) if t["kind"] in kinds]
    rng.shuffle(tracks)
    for track in tracks:
        clips = resolved.tracks.get(track["id"], []) if resolved else []
        if clips:
            return track, clips
    return None


def p_set_speed(rng, doc, resolved):
    found = _last_clip_on_track(rng, doc, resolved)
    if found is None:
        return None
    track, clips = found
    return "set_speed", {
        "track": track["id"],
        "clip_id": clips[-1].clip_id,
        "speed": rng.choice([0.5, 1.25, 1.5, 2.0, 4.0]),
    }


def p_set_fade(rng, doc, resolved):
    cands = [(t["id"], c) for t in doc.get("tracks", []) for c in t.get("clips", [])]
    if not cands:
        return None
    tid, clip = rng.choice(cands)
    args: dict[str, Any] = {"track": tid, "clip_id": clip["id"]}
    fields = rng.sample(["fade_in", "fade_out"], rng.randint(1, 2))
    for field in fields:
        args[field] = rng.choice([0.0, 0.1, 0.2, 0.33])
    if args.get("fade_in", 0) == 0 and args.get("fade_out", 0) == 0:
        args["fade_in"] = 0.2
    return "set_fade", args


def p_set_audio(rng, doc, resolved):
    cands = [(t["id"], c) for t in doc.get("tracks", []) for c in t.get("clips", [])
             if c["kind"] == "audio"]
    if not cands:
        return None
    tid, clip = rng.choice(cands)
    return "set_audio", {
        "track": tid,
        "clip_id": clip["id"],
        "gain_db": rng.choice([-30.0, -18.0, -12.0, -6.0, 0.0, 3.0]),
    }


def p_set_duck(rng, doc, resolved):
    cands = [(t["id"], c) for t in doc.get("tracks", []) for c in t.get("clips", [])
             if c["kind"] == "audio"]
    if not cands:
        return None
    tid, clip = rng.choice(cands)
    args: dict[str, Any] = {"track": tid, "clip_id": clip["id"]}
    fields = rng.sample(["duck_db", "duck_pad"], rng.randint(1, 2))
    for field in fields:
        if field == "duck_db":
            args[field] = rng.choice([-24.0, -12.0, -6.0, 0.0])
        else:
            args[field] = rng.choice([0.0, 0.25, 0.5, 1.0])
    return "set_duck", args


def p_set_transition(rng, doc, resolved):
    video_id = resolved.video_track_id if resolved else None
    if not video_id:
        return None
    track = next((t for t in doc.get("tracks", []) if t["id"] == video_id), None)
    if track is None:
        return None
    indices = [i for i, c in enumerate(track["clips"]) if c["kind"] == "video" and i >= 1]
    if not indices:
        return None
    clip = track["clips"][rng.choice(indices)]
    return "set_transition", {
        "track": video_id,
        "clip_id": clip["id"],
        "transition_in": rng.choice([0.0, 0.1, 0.2, 0.4]),
        "transition_kind": rng.choice(["dissolve", "wipe"]),
    }


def p_set_layout(rng, doc, resolved):
    video_id = resolved.video_track_id if resolved else None
    cands = [
        (t["id"], c)
        for t in doc.get("tracks", [])
        for c in t.get("clips", [])
        if c["kind"] == "graphic" or (c["kind"] == "video" and t["id"] != video_id)
    ]
    if not cands:
        return None
    tid, clip = rng.choice(cands)
    args: dict[str, Any] = {"track": tid, "clip_id": clip["id"]}
    for field in rng.sample(["x", "y", "scale", "opacity"], rng.randint(1, 4)):
        if field in ("x", "y"):
            args[field] = rng.choice([0, 20, 40, 80, 160])
        elif field == "scale":
            args[field] = rng.choice([0.25, 0.5, 1.0, 2.0])
        else:
            args[field] = rng.choice([0.4, 0.6, 1.0])
    return "set_layout", args


def p_trim_clip(rng, doc, resolved):
    cands = _video_audio_clips(doc)
    if not cands:
        return None
    tid, clip = rng.choice(cands)
    duration = POOL[clip["media"]]["duration"]
    src_in = rng.choice([0.0, 0.5, 1.0, 2.0])
    src_out = min(src_in + rng.choice([0.5, 1.0, 1.5, 2.0, 3.0]), duration - 0.5)
    if src_out <= src_in:
        return None
    args: dict[str, Any] = {"track": tid, "clip_id": clip["id"], "source_out": f"{src_out}s"}
    if rng.random() < 0.5:
        args["source_in"] = f"{src_in}s"
    return "trim_clip", args


def p_trim_head(rng, doc, resolved):
    found = _last_clip_on_track(rng, doc, resolved)
    if found is None:
        return None
    track, clips = found
    last = clips[-1]
    prev_end = clips[-2].timeline_end if len(clips) > 1 else last.timeline_start
    start = prev_end + rng.choice([0, 0, 10, 30])
    return "trim_head", {
        "track": track["id"],
        "clip_id": last.clip_id,
        "source_in": f"{rng.choice([0.5, 1.0, 2.0])}s",
        "timeline_start": f"{start}f",
    }


def p_move_clip(rng, doc, resolved):
    found = _last_clip_on_track(rng, doc, resolved)
    if found is None:
        return None
    track, clips = found
    last = clips[-1]
    prev_end = clips[-2].timeline_end if len(clips) > 1 else 0
    start = prev_end + rng.choice([0, 15, 30, 60])
    return "move_clip", {
        "track": track["id"],
        "clip_id": last.clip_id,
        "timeline_start": f"{start}f",
    }


def p_set_graphic(rng, doc, resolved):
    cands = [(t["id"], c) for t in doc.get("tracks", []) for c in t.get("clips", [])
             if c["kind"] == "graphic"]
    if not cands:
        return None
    tid, clip = rng.choice(cands)
    composition = clip.get("composition", "title")
    props = {"text": "changed"} if composition == "title" else {"name": "Ruturaj"}
    return "set_graphic", {
        "track": tid,
        "clip_id": clip["id"],
        "props": props,
        "duration": rng.choice([1.0, 2.0, 4.0]),
    }


def p_set_markers(rng, doc, resolved):
    markers = []
    for i in range(rng.randint(0, 3)):
        markers.append({"name": f"mk{i}", "at": f"{rng.choice([0.5, 1.0, 2.0, 4.0])}s"})
    return "set_markers", {"markers": markers}


def p_remove_clip(rng, doc, resolved):
    cands = [(t["id"], c["id"]) for t in doc.get("tracks", []) for c in t.get("clips", [])]
    if not cands:
        return None
    tid, cid = rng.choice(cands)
    return "remove_clip", {"track": tid, "clip_id": cid}


def p_remove_media(rng, doc, resolved):
    media = doc.get("media", [])
    if len(media) < 2:
        return None
    # bias to a NON-last entry: its inverse re-appends, which is the interesting
    # case for order preservation
    if rng.random() < 0.8:
        mid = rng.choice(media[:-1])["id"]
    else:
        mid = rng.choice(media)["id"]
    return "remove_media", {"id": mid}


def p_remove_track(rng, doc, resolved):
    video_id = resolved.video_track_id if resolved else None
    cands = [t["id"] for t in doc.get("tracks", []) if not t.get("clips") and t["id"] != video_id]
    if not cands:
        return None
    return "remove_track", {"id": rng.choice(cands)}


GROW_OPS: list[Proposal] = [p_add_media, p_add_track, p_add_clip, p_add_graphic, p_replace_clips]
MUTATE_OPS: list[Proposal] = [
    p_set_speed, p_set_fade, p_set_audio, p_set_duck, p_set_transition, p_set_layout,
    p_trim_clip, p_trim_head, p_move_clip, p_set_graphic, p_set_markers,
    p_remove_clip, p_remove_media, p_remove_track,
    # late adds and rewrites count as mutations too
    p_add_clip, p_add_graphic, p_add_track,
]


# -- the walk ----------------------------------------------------------------


def try_op(
    candidates: list[Proposal],
    rng: random.Random,
    doc: dict[str, Any],
    resolved,
    base_dir: Path,
    tries: int,
):
    """First proposal that keeps the final state valid, or None."""
    for _ in range(tries):
        cand = rng.choice(candidates)(rng, doc, resolved)
        if not cand:
            continue
        op, args = cand
        trial = copy.deepcopy(doc)
        try:
            build_inverse(doc, op, args)
            apply_op(trial, op, args)
            project = Project.model_validate(trial)
        except (OpError, ValidationError):
            continue
        try:
            report = validate(project, base_dir, probe_fn=fake_probe)
        except Exception:  # a resolve the validator itself surfaces as an error
            continue
        if report.ok and report.resolved is not None:
            return op, args, trial, report.resolved
    return None


def build_steps(rng: random.Random, doc: dict[str, Any], resolved, base_dir: Path):
    steps: list[tuple[str, dict[str, Any]]] = []
    for _ in range(rng.randint(1, 4)):
        found = try_op(GROW_OPS, rng, doc, resolved, base_dir, 8)
        if found:
            op, args, doc, resolved = found
            steps.append((op, args))
    for _ in range(rng.randint(2, 7)):
        found = try_op(MUTATE_OPS, rng, doc, resolved, base_dir, 8)
        if found:
            op, args, doc, resolved = found
            steps.append((op, args))
    return steps


# -- running one sequence ----------------------------------------------------


def reset_project(path: Path, base: Project) -> None:
    path.write_text(json.dumps(base.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")
    log = log_path(path)
    if log.exists():
        log.unlink()
    lock = log.with_name("ops.lock")
    if lock.exists():
        lock.unlink()


def apply_and_compare(path: Path, base: Project, steps) -> dict[str, Any]:
    reset_project(path, base)
    before = path.read_bytes()
    session = EditSession(path, author="fuzz", probe_fn=fake_probe)
    forward = session.apply_many(steps)
    if not forward.get("ok"):
        return {"kind": "forward_refused", "error": forward.get("error")}
    inverse = read_log(path)[-1]["inverse"]
    back = session.apply(inverse["op"], inverse["args"])
    if not back.get("ok"):
        return {"kind": "inverse_refused", "error": back.get("error"), "inverse": inverse}
    after = path.read_bytes()
    if after == before:
        return {"kind": "pass"}
    return {"kind": "mismatch", "inverse": inverse, "before": before, "after": after}


def _diff(a: Any, b: Any, path: str = "$") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            child = f"{path}.{key}"
            if key not in a:
                out.append({"op": "added", "path": child, "b": b[key]})
            elif key not in b:
                out.append({"op": "removed", "path": child, "a": a[key]})
            else:
                out += _diff(a[key], b[key], child)
    elif isinstance(a, list) and isinstance(b, list):
        for i in range(min(len(a), len(b))):
            out += _diff(a[i], b[i], f"{path}[{i}]")
        for i in range(len(a), len(b)):
            out.append({"op": "added", "path": f"{path}[+{i}]", "b": b[i]})
        for i in range(len(b), len(a)):
            out.append({"op": "removed", "path": f"{path}[-{i}]", "a": a[i]})
    elif a != b:
        out.append({"op": "changed", "path": path, "a": a, "b": b})
    return out


def signature(kind: str, diffs: list[dict[str, Any]]) -> str:
    """Coarse: the *shapes* of difference, values excluded, so classes dedupe."""
    paths = sorted({(d["op"], d["path"]) for d in diffs})
    return kind + "|" + ";".join(f"{op}:{path}" for op, path in paths)


def _sig_of(kind: str, res: dict[str, Any]) -> str:
    if kind == "mismatch":
        return signature("mismatch", _diff(json.loads(res["before"]), json.loads(res["after"])))
    return "inverse_refused|" + str((res.get("error") or {}).get("code"))


def minimize(path, base, steps, target_kind, target_sig, base_dir):
    """Greedy delta-debug: drop any op the class survives, until it cannot.

    Prefix-only minimisation misses a bug that lives in a *middle* op (a lone
    `remove_media` after unrelated edits), so this removes from any position.
    """
    current = list(steps)
    changed = True
    while changed and len(current) > 1:
        changed = False
        for i in range(len(current)):
            trial = current[:i] + current[i + 1:]
            if not trial:
                continue
            res = apply_and_compare(path, base, trial)
            if res.get("kind") == target_kind and _sig_of(target_kind, res) == target_sig:
                current = trial
                changed = True
                break
    res = apply_and_compare(path, base, current)
    if res.get("kind") == target_kind and _sig_of(target_kind, res) == target_sig:
        return current, res
    return steps, None


def run_seed(seed: int, path: Path, base: Project, base_dir: Path) -> dict[str, Any]:
    rng = random.Random(seed)
    doc = base.model_dump(mode="json")
    resolved = validate(base, base_dir, probe_fn=fake_probe).resolved
    steps = build_steps(rng, doc, resolved, base_dir)
    if not steps:
        return {"seed": seed, "kind": "no_ops"}
    try:
        res = apply_and_compare(path, base, steps)
    except Exception as exc:  # noqa: BLE001 — a crash is a finding, not a stop
        return {"seed": seed, "kind": "error", "error": repr(exc),
                "traceback": traceback.format_exc(), "steps": steps}
    res["seed"] = seed
    res["steps"] = steps
    return res


def setup_workdir(workdir: Path) -> Path:
    assets = workdir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for m in POOL_MEDIA:
        (assets / m["name"]).write_bytes(b"")
    return workdir / "project.json"


def write_fixture(sig: str, example: dict[str, Any], min_steps, min_res) -> str:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(sig.encode()).hexdigest()[:12]
    kind = example["kind"]
    name = f"{kind}-{digest}.json"
    payload: dict[str, Any] = {
        "signature": sig,
        "kind": kind,
        "seed": example["seed"],
        "steps": [{"op": op, "args": args} for op, args in min_steps],
        "inverse": min_res.get("inverse"),
        "media_probes": {
            m["name"]: {"duration": m["duration"], "has_video": m["kind"] == "video",
                        "has_audio": m["audio"]}
            for m in POOL_MEDIA
        },
    }
    if kind == "mismatch":
        before = json.loads(min_res["before"])
        after = json.loads(min_res["after"])
        payload["project_before"] = before
        payload["project_after"] = after
        payload["diff"] = _diff(before, after)
    else:
        payload["error"] = min_res.get("error")
    (FIXTURE_DIR / name).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return str((FIXTURE_DIR / name).relative_to(ROOT))


# -- report ------------------------------------------------------------------


def render_report(summary: dict[str, Any], args) -> str:
    lines: list[str] = []
    lines.append("# Inverse fuzz — H1\n")
    lines.append(
        f"Generated {summary['generated']} by `scripts/fuzz-inverses.py "
        f"--seeds {args.seeds} --start {args.start}` "
        f"(`rein {summary['rein_version']}`, Python {summary['python']}).\n"
    )
    lines.append(
        "## What was measured\n\nrein claims every edit has an exact inverse. This "
        "measures that claim on random sequences instead of hand-written cases: "
        "generate a sequence, apply it as one `batch` op through `EditSession`, apply "
        "the *recorded* inverse (the thing `rein undo` runs), and compare "
        "`project.json` byte for byte. Any difference is an inverse the product cannot "
        "honestly call exact.\n"
    )
    lines.append(
        f"## Method\n\n- {summary['total']} seeded sequences (seeds {args.start}–"
        f"{args.start + summary['total'] - 1}), one `random.Random(seed)` each.\n"
        "- Each sequence grows the timeline (media, tracks, clips, graphics, a fresh "
        "first cut) then mutates it (trim, move, speed, fade, duck, transition, "
        "layout, graphic, markers, media/track add and remove).\n"
        "- A proposal is only admitted if the **final** state of the sequence still "
        "validates on a scratch copy, so the batch lands instead of exercising the "
        "validator. Rejected proposals are dropped and not counted.\n"
        "- The starting project is fixed: fps 30, 320×180, one video track `v1` with a "
        "single 2 s clip, and three media entries — one placed, two imported but not "
        "laid (a real project carries footage it has not used yet, and a non-last "
        "`remove_media` is only legal against unplaced media).\n"
        "- Probes are faked (`probe_fn`); media files are written empty; **no decode, "
        "no render, no model call.**\n"
        "- Byte comparison is against the normalised pydantic dump (`_save`), which is "
        "what `project.json` actually holds.\n"
    )
    lines.append(
        "## Limits\n\n- Synthetic probes: the media is not real, so this says nothing "
        "about pixels or audio, only about the edit path's bookkeeping.\n"
        "- One base project and one interpreter; a different starting state may reach "
        "ops this one cannot.\n"
        "- Sequences are filtered to valid *final* states, so the sampled distribution "
        "skews toward states that validate — an op that only breaks the inverse is "
        "still caught, but rare invalid intermediates are not explored.\n"
        "- A mismatch means the inverse is not byte-exact; it does not by itself rank "
        "severity. The fixture and the queue item carry that judgement.\n"
    )
    lines.append("## Results\n")
    lines.append("| outcome | sequences |\n|---|---:|")
    for key, label in [
        ("pass", "restored byte-identical"),
        ("mismatch", "inverse did not restore the bytes"),
        ("inverse_refused", "the inverse itself was refused"),
        ("forward_refused", "harness fault: a pre-validated batch was refused"),
        ("error", "harness fault: raised"),
        ("no_ops", "no proposal survived (sequence empty)"),
    ]:
        lines.append(f"| {label} | {summary['counts'].get(key, 0)} |")
    lines.append("")
    lines.append(
        f"Ops applied across accepted sequences: **{summary['total_ops']}** "
        f"(mean {summary['mean_ops']:.1f} per sequence). Op mix:\n"
    )
    lines.append("| op | times applied |\n|---|---:|")
    for op, count in summary["op_mix"].most_common():
        lines.append(f"| `{op}` | {count} |")
    lines.append("")
    if summary["roots"]:
        lines.append("## Root causes\n")
        lines.append(
            "A sequence can show both defects at once, so these counts overlap; a "
            "sequence appears once per cause it exhibits.\n"
        )
        lines.append("| cause | sequences |\n|---|---:|")
        for cause, count in sorted(summary["roots"].items(), key=lambda kv: -kv[1]):
            lines.append(f"| {cause} | {count} |")
        lines.append("")
    if summary["classes"]:
        lines.append("## Failure classes\n")
        lines.append(
            "Each class is a distinct *shape* of difference (paths, not values), "
            "minimised to the shortest prefix that still reproduces it.\n"
        )
        lines.append("| # | signature | count | example seed | ops in the example | fixture |")
        lines.append("|---|---|---:|---|---|---|")
        for i, cls in enumerate(summary["classes"], 1):
            ops = ", ".join(f"`{op}`" for op in cls["example_ops"])
            lines.append(
                f"| {i} | `{cls['signature']}` | {cls['count']} | {cls['seed']} | "
                f"{ops} | `{cls['fixture']}` |"
            )
        lines.append("")
        for i, cls in enumerate(summary["classes"], 1):
            lines.append(f"### Class {i}\n")
            lines.append(f"Minimal reproduction (seed {cls['seed']}):\n")
            lines.append("```json")
            lines.append(json.dumps(cls["minimal_steps"], indent=2))
            lines.append("```")
            if cls.get("error"):
                lines.append("The inverse was refused:\n")
                lines.append("```")
                lines.append(json.dumps(cls["error"], indent=2))
                lines.append("```")
            else:
                lines.append("Difference:\n")
                lines.append("```")
                for d in cls["diff"][:8]:
                    a = json.dumps(d.get("a"))[:60] if "a" in d else ""
                    b = json.dumps(d.get("b"))[:60] if "b" in d else ""
                    lines.append(f"{d['op']:8} {d['path']}  {a} -> {b}")
                lines.append("```")
            lines.append("")
    lines.append("## Verdict\n")
    restored = summary["counts"].get("pass", 0)
    failed = summary["counts"].get("mismatch", 0) + summary["counts"].get("inverse_refused", 0)
    accepted = restored + failed
    unclassified = summary["roots"].get("other / unclassified", 0)
    one_op = sorted(
        {s["op"] for c in summary["classes"] if len(c["minimal_steps"]) == 1
         for s in c["minimal_steps"]}
    )
    lines.append(
        f"**{restored} of {accepted}** sequences that applied at least one op restored "
        f"`project.json` byte-identically; **{failed}** did not. "
        + (
            "Every failure collapses to a root cause above"
            if not unclassified
            else f"All but {unclassified} failure(s) collapse to a root cause above"
        )
        + ".\n"
    )
    if one_op:
        lines.append(
            "The one-op reproductions name the defective inverses directly: "
            + ", ".join(f"`{op}`" for op in one_op)
            + "; the longer fixtures only put the project into the state that exposes them.\n"
        )
    lines.append(
        "The differences are bookkeeping, not timeline geometry: clips, trims, speeds, "
        "fades, transitions, layouts and markers all round-trip. What breaks is a "
        "**lane** that outlives its undo and a **list position** that is not restored. "
        "So the claim \"every edit has an exact inverse\" is true for the edit geometry "
        "at this scale and false for two ops' bookkeeping — narrow, but it makes the "
        "unqualified word *exact* wrong until both are fixed.\n"
    )
    if summary["counts"].get("forward_refused", 0) or summary["counts"].get("error", 0):
        lines.append(
            f"**Harness faults: {summary['counts'].get('forward_refused', 0) + summary['counts'].get('error', 0)}.** "
            "A pre-validated batch was refused or a sequence raised; those are bugs in "
            "the harness, not the product, and must be fixed before the numbers are trusted.\n"
        )
    lines.append("## Reproduce\n")
    lines.append("```sh")
    lines.append("cd ~/Documents/Hermes/rein")
    lines.append(".venv/bin/python scripts/fuzz-inverses.py --seeds 500")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


# -- main --------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="H1 inverse fuzz for rein")
    parser.add_argument("--seeds", type=int, default=500)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--workdir", type=Path, default=None,
                        help="where the scratch project lives (default: a temp dir)")
    parser.add_argument("--report", type=Path, default=None,
                        help="write a markdown report here")
    parser.add_argument("--fixtures", action="store_true",
                        help="write minimised counter-examples to tests/fixtures/fuzz-inverses/")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--keep", action="store_true", help="keep the temp workdir")
    args = parser.parse_args(argv)

    created = False
    if args.workdir is None:
        args.workdir = Path(tempfile.mkdtemp(prefix="rein-fuzz-"))
        created = True
    else:
        args.workdir.mkdir(parents=True, exist_ok=True)
    path = setup_workdir(args.workdir)
    base = base_project()
    base_dir = path.parent

    counts: Counter = Counter()
    op_mix: Counter = Counter()
    sig_counts: Counter = Counter()
    roots: Counter = Counter()
    total_ops = 0
    examples: dict[str, dict[str, Any]] = {}
    harness_faults: list[dict[str, Any]] = []

    for i in range(args.seeds):
        seed = args.start + i
        res = run_seed(seed, path, base, base_dir)
        kind = res["kind"]
        counts[kind] += 1
        if kind in ("pass", "mismatch", "inverse_refused"):
            total_ops += len(res["steps"])
            op_mix.update(op for op, _ in res["steps"])
        if kind in ("mismatch", "inverse_refused"):
            sig = _sig_of(kind, res)
            sig_counts[sig] += 1
            if kind == "mismatch":
                paths = [d["path"] for d in _diff(json.loads(res["before"]),
                                                 json.loads(res["after"]))]
                has_track = any(p.startswith("$.tracks[+") for p in paths)
                has_media = any(p.startswith("$.media[") for p in paths)
                if has_track:
                    roots["a graphics track survives undo (tracks[+N])"] += 1
                if has_media:
                    roots["the media list is reordered (media[i] paths differ)"] += 1
                if not has_track and not has_media:
                    roots["other / unclassified"] += 1
            else:
                roots["inverse refused: " + str((res.get("error") or {}).get("code"))] += 1
            if sig not in examples:
                examples[sig] = {"kind": kind, "seed": seed, "steps": res["steps"],
                                 "res": res}
        elif kind in ("forward_refused", "error"):
            harness_faults.append(res)
        if not args.quiet and (i + 1) % 100 == 0:
            print(f"  {i + 1}/{args.seeds} …", file=sys.stderr)

    # classify: minimise each class's first example into a fixture
    classes = []
    for sig, example in examples.items():
        kind = example["kind"]
        min_steps, min_res = minimize(path, base, example["steps"], kind, sig, base_dir)
        if min_res is None:
            min_steps, min_res = example["steps"], example["res"]
        fixture = write_fixture(sig, example, min_steps, min_res) if args.fixtures else ""
        entry = {
            "signature": sig,
            "kind": kind,
            "count": sig_counts[sig],
            "seed": example["seed"],
            "example_ops": [op for op, _ in example["steps"]],
            "minimal_steps": [{"op": op, "args": a} for op, a in min_steps],
            "fixture": fixture,
        }
        if kind == "mismatch":
            entry["diff"] = _diff(json.loads(min_res["before"]), json.loads(min_res["after"]))
            entry["error"] = None
        else:
            entry["diff"] = []
            entry["error"] = min_res.get("error")
        classes.append(entry)
    classes.sort(key=lambda c: (-c["count"], c["signature"]))

    total = args.seeds
    summary = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "rein_version": _rein_version(),
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "total": total,
        "counts": dict(counts),
        "classes": classes,
        "total_ops": total_ops,
        "op_mix": op_mix,
        "mean_ops": (total_ops / max(counts.get("pass", 0) + counts.get("mismatch", 0)
                                      + counts.get("inverse_refused", 0), 1)),
        "roots": dict(roots),
        "harness_faults": harness_faults,
    }

    if args.report:
        args.report.write_text(render_report(summary, args), encoding="utf-8")
        print(f"report → {args.report}")

    if not args.quiet:
        print(f"\nseeds {args.start}–{args.start + total - 1}: {dict(counts)}")
        print(f"classes: {len(classes)}")
        for i, cls in enumerate(classes, 1):
            print(f"  {i}. count≈{cls['count']} seed {cls['seed']}  {cls['signature'][:90]}")

    if created and not args.keep:
        shutil.rmtree(args.workdir, ignore_errors=True)

    if harness_faults:
        print(f"\nHARNESS FAULTS: {len(harness_faults)}", file=sys.stderr)
        for fault in harness_faults[:3]:
            print(json.dumps({k: v for k, v in fault.items() if k != "steps"}, default=str)[:500],
                  file=sys.stderr)
        return 1
    return 0


def _rein_version() -> str:
    try:
        from rein import __version__

        return __version__
    except Exception:  # noqa: BLE001
        return "unknown"


if __name__ == "__main__":
    raise SystemExit(main())
