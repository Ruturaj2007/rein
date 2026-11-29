#!/usr/bin/env bash
# P2 of docs/proof-checklist.md: the pipeline from a clean state to a checked
# render, in one command.
#
# Why this exists: the suite fakes media through probe_fn and nothing in rein
# opens the rendered file, so a green suite has coexisted with an encode that
# wrote no picture, dropped the audio, or froze on one frame. This is the check
# a stranger runs before believing the pipeline works at all: synthetic footage
# in, a few anchored edits, a render out, and then rein's own `look --file` asked
# what the file actually is. It fails on the *artefact*, not on a command's exit
# code — a green render that is missing its audio is a red run here.
#
# The artefact has to outlive the run. An earlier version wiped its work dir in
# the EXIT trap on success, so the path it printed ("artefact: .../out.mp4") was
# gone by the time anyone looked — a tick that points at nothing. The work dir is
# now a fixed path that is wiped and rebuilt *before* the run and kept *after*
# it, so the printed render is a file you can ffprobe once the script exits.
#
# Synthetic footage only; it never calls a model and never touches ~/.rein.
#
# Usage: scripts/smoke-e2e.sh            (from anywhere; it cd's to the root)
#   REIN_SMOKE_DIR=D    build in D instead of ~/.cache/rein-smoke-e2e (not wiped)
#   REIN_SMOKE_CLEAN=1  remove the work dir on success (then nothing survives)
#
# Exit status: 0 only if the render is a real, audible, moving picture whose
# duration matches the resolved timeline, and if the three deliberate corruptions
# below are each caught. Any failure exits 1 at the failing check; nothing is
# skipped to make the run green.

set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PY=$ROOT/.venv/bin/python
CLEAN=${REIN_SMOKE_CLEAN:-0}
SIZE=640x360
FPS=30
SECONDS_PER_CLIP=3

fail() {
  printf '\nsmoke-e2e: FAILED: %s\n' "$1" >&2
  exit 1
}

# The work dir is fixed by default, so the artefact it prints has a stable home
# and the run always starts from a clean state. A caller-supplied dir is used
# as-is and never wiped — that path is theirs.
DEFAULT_WORK="${XDG_CACHE_HOME:-$HOME/.cache}/rein-smoke-e2e"
if [[ -n ${REIN_SMOKE_DIR:-} ]]; then
  mkdir -p "$REIN_SMOKE_DIR"
  WORK=$(cd "$REIN_SMOKE_DIR" && pwd -P)
else
  if [[ -z ${HOME:-} || $DEFAULT_WORK != /* || $DEFAULT_WORK == "$HOME" ]]; then
    fail "refusing to clear $DEFAULT_WORK — set REIN_SMOKE_DIR to choose the work dir"
  fi
  rm -rf "$DEFAULT_WORK"
  mkdir -p "$DEFAULT_WORK"
  WORK=$(cd "$DEFAULT_WORK" && pwd -P)
fi
FILM=$WORK/film
OUT=$FILM/out.mp4

# Every command goes through run() so the log is a transcript, not a summary.
run() {
  printf '+'
  printf ' %q' "$@"
  printf '\n'
  "$@"
}

pass() {
  printf '  ok  %s\n' "$1"
}

# rein is driven through this interpreter, never through PATH, so the script
# tests this checkout and not some other install that happens to be ahead of it.
rein() {
  PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m rein.cli "$@"
}

trap 'fail "exit $? from: ${BASH_COMMAND:0:160}"' ERR
# Keep the work dir in every case except an explicit REIN_SMOKE_CLEAN=1 on
# success: the render under it is the artefact the run is for.
trap 'status=$?; if [[ $status -ne 0 ]]; then printf "\nsmoke-e2e: work dir kept for inspection at %s\n" "$WORK" >&2; elif [[ $CLEAN -eq 1 ]]; then rm -rf "$WORK"; else printf "smoke-e2e: work dir kept at %s\n" "$WORK"; fi' EXIT

[[ -x $PY ]] || fail "no interpreter at $PY — create it with: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
command -v ffmpeg >/dev/null || fail "ffmpeg is not on PATH"
mkdir -p "$FILM"

printf '\n1. synthetic footage (no camera, no model)\n'
clip() { # clip PATH SOURCE FREQUENCY
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "$2=size=$SIZE:rate=$FPS:duration=$SECONDS_PER_CLIP" \
    -f lavfi -i "sine=frequency=$3:sample_rate=48000:duration=$SECONDS_PER_CLIP" \
    -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest "$1"
}
clip "$WORK/a.mp4" testsrc2 440
clip "$WORK/b.mp4" testsrc 660
pass "two ${SECONDS_PER_CLIP}s clips at $SIZE/$FPS — different patterns and tones, so a frozen frame or a silent half is visible"

printf '\n2. rein new — import and lay the first cut\n'
run rein new "$FILM" --media "$WORK/a.mp4" "$WORK/b.mp4" --size "$SIZE" --fps "$FPS"
PROJECT=$FILM/project.json
[[ -f $PROJECT ]] || fail "rein new wrote no project.json"

printf '\n3. anchored edits — land some, refuse one, reverse one\n'
# The edits go through EditSession (the same path the CLI and the agent use):
# the cut needs a source handle on both sides before a transition is legal, and
# trimming to make one has no CLI verb. The block prints each result and exits
# non-zero if any expected outcome differs — a refused edit that reports success
# is the failure mode this guards.
PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" "$PY" - "$PROJECT" <<'PY'
import sys
from pathlib import Path

from rein.project import load_project
from rein.session import EditSession, read_log

project = Path(sys.argv[1])
doc = load_project(project)
track = doc.tracks[0].id
ids = [clip.id for clip in doc.tracks[0].clips]
if len(ids) != 2:
    raise SystemExit(f"the first cut laid {len(ids)} clips, expected 2")
a, b = ids

session = EditSession(project, author="smoke")
sequence = [
    # fades anchored to each end of the picture
    ("set_fade", {"track": track, "clip_id": a, "fade_in": 0.4}),
    ("set_fade", {"track": track, "clip_id": b, "fade_out": 0.4}),
    # trims written as time anchors, which also leave the handles a transition needs
    ("trim_clip", {"track": track, "clip_id": a, "source_out": "2.5s"}),
    ("trim_clip", {"track": track, "clip_id": b, "source_in": "0.3s"}),
    # a dissolve centred on the cut at 2.5s; it keeps the timeline length
    ("set_transition", {"track": track, "clip_id": b, "transition_in": 0.3, "transition_kind": "dissolve"}),
    # this one is landed only to be reversed, so the run shows undo too
    ("set_fade", {"track": track, "clip_id": a, "fade_in": 0.8}),
]
for op, args in sequence:
    result = session.apply(op, args)
    if not result.get("ok"):
        raise SystemExit(f"{op} was refused: {result.get('error')}")
    print(f"  ok   {op:<16} {args}")

undone = session.undo()
if not undone.get("ok"):
    raise SystemExit(f"undo was refused: {undone.get('error')}")
print(f"  ok   {'undo':<16} reversed seq {undone.get('undoes')}")

# a proposal the validator must refuse: a clip that is not on the track
refused = session.apply("remove_clip", {"track": track, "clip_id": "take-missing"})
code = (refused.get("error") or {}).get("code")
if refused.get("ok") or code != "NO_CLIP":
    raise SystemExit(f"removing a missing clip should be refused NO_CLIP, got {refused}")
print(f"  ok   {'remove_clip':<16} refused {code} (a missing clip is not silently ignored)")

records = read_log(project)
edits = [record for record in records if "undoes" not in record]
reversed_ids = {record["undoes"] for record in records if "undoes" in record}
live = [record for record in edits if record["seq"] not in reversed_ids]
if (len(edits), len(live)) != (6, 5):
    raise SystemExit(f"log says {len(edits)} landed and {len(live)} live; expected 6 and 5")
print(f"  ok   {'log':<16} {len(edits)} landed, {len(live)} live, 1 reversed, 1 refused")
PY

printf '\n4. render\n'
# wall clock in seconds, via python: macOS date(1) has no %N
started=$($PY -c 'import time; print(time.time())')
run rein render "$PROJECT" -o "$OUT"
elapsed=$($PY -c 'import sys, time; print(f"{time.time() - float(sys.argv[1]):.2f}")' "$started")
[[ -s $OUT ]] || fail "render wrote no non-empty file at $OUT"
pass "rendered $OUT in ${elapsed}s"

printf '\n5. look --file — what the artefact actually is\n'
# look's exit code is one signal; the verdict is the check. The block below reads
# the JSON, asserts the picture and the audio are really there, and prints the
# numbers — losing the audio, the picture or the duration is a red run.
rein look "$PROJECT" --file "$OUT" --json > "$WORK/verdict.json" 2>"$WORK/look.err" || true
PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" "$PY" - \
  "$WORK/verdict.json" "$PROJECT" "$OUT" "$WORK" "$SIZE" "$FPS" <<'PY'
import json
import os
import subprocess
import sys
from pathlib import Path

verdict_path, project, out = sys.argv[1], sys.argv[2], sys.argv[3]
work, size, fps = Path(sys.argv[4]), sys.argv[5], int(sys.argv[6])
want_w, want_h = (int(part) for part in size.split("x"))

data = json.loads(Path(verdict_path).read_text(encoding="utf-8"))
facts = data.get("facts") or {}
timeline = data.get("timeline") or {}

problems = []
if not data.get("ok"):
    problems.append("look reports the render is not ok")
for issue in data.get("issues") or []:
    if issue.get("severity") == "error":
        problems.append(f"{issue.get('code')}: {issue.get('message')}")

# picture
if not facts.get("vcodec"):
    problems.append("no video codec — the render has no picture")
if (facts.get("width"), facts.get("height")) != (want_w, want_h):
    problems.append(f"picture is {facts.get('width')}x{facts.get('height')}, expected {want_w}x{want_h}")
if not facts.get("frames"):
    problems.append("zero frames in the render")
# audio
if not facts.get("acodec"):
    problems.append("no audio codec — the render has no sound")
if not facts.get("channels"):
    problems.append("audio has no channels")
# duration agrees with the resolved timeline, within one frame
fd = float(facts.get("duration") or 0.0)
td = float(timeline.get("duration") or 0.0)
if not fd or not td or abs(fd - td) > 1.0 / fps:
    problems.append(f"render is {fd}s, the resolved timeline is {td}s (drift > 1 frame)")

if problems:
    print("\n  the render is wrong:")
    for problem in problems:
        print(f"    - {problem}")
    raise SystemExit(1)

fps_seen = float(facts.get("fps") or 0.0)
loudness = data.get("loudness") or {}
mix = f"{loudness.get('input_i', 0):.1f} LUFS" if loudness else "not measured"
print(f"  ok   verdict clean: {facts['width']}x{facts['height']} {fps_seen:.3f}fps "
      f"{facts['frames']} frames {fd:.3f}s, {facts['vcodec']}/{facts['acodec']}, mix {mix}")
print(f"  ok   duration matches the timeline ({td:.3f}s); no error issues")

# 6. the check must be able to fail: three deliberate corruptions, each of which
# `look --file` has to catch. A verdict that never fires is not known to work.
print("\n6. the check fires — three corrupt renders must each be refused")
# the heredoc is launched with PYTHONPATH already pointing at this checkout's src
env = dict(os.environ)
corruptions = [
    ("trunc", ["-t", "3"], "DURATION_DRIFT"),   # cut short
    ("mute", ["-an"], "MISSING_AUDIO"),         # audio dropped
    ("still", None, "FROZEN_SPAN"),             # one frame over and over
]
for name, args, expected in corruptions:
    bad = work / f"bad-{name}.mp4"
    if args is None:
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "lavfi", "-i", f"color=c=gray:size={size}:rate={fps}:duration={fd}",
                   "-f", "lavfi", "-i", f"sine=frequency=440:duration={fd}",
                   "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(bad)]
    else:
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", out,
                   *args, "-c:v", "libx264", "-c:a", "aac", str(bad)]
    subprocess.run(command, check=True)
    proc = subprocess.run(
        [sys.executable, "-m", "rein.cli", "look", project, "--file", str(bad), "--json"],
        capture_output=True, text=True, env=env,
    )
    try:
        got = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise SystemExit(f"{name}: look printed no JSON:\n{proc.stdout}\n{proc.stderr}")
    codes = [issue.get("code") for issue in got.get("issues") or []]
    if got.get("ok") or proc.returncode == 0 or expected not in codes:
        raise SystemExit(f"{name}: look accepted a corrupt render (exit {proc.returncode}, {codes})")
    print(f"  ok   {name:<6} caught: {expected} (look exit {proc.returncode})")
PY

printf '\nsmoke-e2e: PASS — the pipeline runs end to end and the render is a real, audible, moving picture.\n'
printf 'artefact: %s\n' "$OUT"
[[ -s $OUT ]] || fail "the render vanished before the script could report it"
