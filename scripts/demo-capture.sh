#!/usr/bin/env bash
# P3 of docs/proof-checklist.md: the 60-second demo capture, scripted so it can
# be re-shot after any change instead of hand-recorded once.
#
# Why a script and not a screen recording: a hand-recorded launch video is true
# for one commit. Every beat below drives the real editor page over the same
# HTTP API the React app uses, and every beat asserts what landed in
# project.json before the recording moves on — so a re-shoot after a regression
# fails here instead of shipping a demo of the previous behaviour.
#
# The capture is a screen recording of the served editor (`agent-browser
# record`), not a composite: title card, a 60s three-take cut, five edits
# (fade, two trims, a dissolve, an undo), one refusal, the op log, then the real
# render played back and the measured numbers on an end card. The captions are
# one absolutely-positioned div the script writes into the page; they are not a
# product feature and `docs/demo.md` says so.
#
# Synthetic footage only (ffmpeg lavfi). No model calls, no camera, no API key.
#
# The run touches two pieces of user state on purpose, and puts both back:
#   * `rein preview` appends this project to ~/.rein/recent.json — the file is
#     copied first and restored on exit, whatever happened.
#   * the browser session is private (`--session rein-demo`), never the user's.
#
# Usage: scripts/demo-capture.sh                (from anywhere; it cd's to the root)
#   REIN_DEMO_DIR=D     build in D instead of ~/.cache/rein-demo (not wiped)
#   REIN_DEMO_PORT=P    serve the editor on P instead of 8908
#   REIN_DEMO_AUDIO=0   leave the capture silent (no generated bed)
#
# Artefacts, kept after the run:
#   $WORK/demo.mp4            the 60-second capture, 1600x900, 30fps, AAC bed
#   $WORK/contact-sheet.png   twelve moments of the capture as one 4x3 image
#   $WORK/film/out.mp4        the cut the demo renders, still there to ffprobe
#
# Exit status: 0 only if every beat landed as asserted, the capture is a real
# 1600x900 30fps take of the right length, the render passes `look --file`, and
# the contact sheet exists. Any mismatch exits 1 at the beat that failed; the
# work dir is kept either way.

set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PY=$ROOT/.venv/bin/python
SESSION=rein-demo
PORT=${REIN_DEMO_PORT:-8908}
SIZE=960x540
FPS=30
CLIP_SECONDS=20
TONE_A=440
TONE_B=554.37
TONE_C=659.25
AUDIO=${REIN_DEMO_AUDIO:-1}

fail() {
  printf '\ndemo-capture: FAILED: %s\n' "$1" >&2
  exit 1
}

pass() {
  printf '  ok  %s\n' "$1"
}

DEFAULT_WORK="${XDG_CACHE_HOME:-$HOME/.cache}/rein-demo"
if [[ -n ${REIN_DEMO_DIR:-} ]]; then
  mkdir -p "$REIN_DEMO_DIR"
  WORK=$(cd "$REIN_DEMO_DIR" && pwd -P)
else
  if [[ -z ${HOME:-} || $DEFAULT_WORK != /* || $DEFAULT_WORK == "$HOME" ]]; then
    fail "refusing to clear $DEFAULT_WORK — set REIN_DEMO_DIR to choose the work dir"
  fi
  rm -rf "$DEFAULT_WORK"
  mkdir -p "$DEFAULT_WORK"
  WORK=$(cd "$DEFAULT_WORK" && pwd -P)
fi
FILM=$WORK/film
PROJECT=$FILM/project.json
CUT=$FILM/out.mp4
SILENT=$WORK/demo-silent.mp4
DEMO=$WORK/demo.mp4
SHEET=$WORK/contact-sheet.png
BED=$WORK/bed.m4a
RECENT=$HOME/.rein/recent.json
SAVED_RECENT=$WORK/recent.json.before

[[ -x $PY ]] || fail "no interpreter at $PY — create it with: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
command -v ffmpeg >/dev/null || fail "ffmpeg is not on PATH"
command -v agent-browser >/dev/null || fail "agent-browser is not on PATH (the capture driver)"
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  fail "port $PORT is already in use — set REIN_DEMO_PORT to a free port"
fi

PREVIEW_PID=
if [[ -f $RECENT ]]; then
  cp -p "$RECENT" "$SAVED_RECENT"
  HAD_RECENT=1
else
  HAD_RECENT=0
fi

cleanup() {
  local status=$?
  if [[ -n $PREVIEW_PID ]]; then
    kill "$PREVIEW_PID" 2>/dev/null || true
    wait "$PREVIEW_PID" 2>/dev/null || true
  fi
  agent-browser --session "$SESSION" close --all >/dev/null 2>&1 || true
  # The user's start screen must read exactly as it did before this run.
  if [[ $HAD_RECENT -eq 1 ]]; then
    cp -p "$SAVED_RECENT" "$RECENT" 2>/dev/null || true
  else
    rm -f "$RECENT" 2>/dev/null || true
  fi
  if [[ $status -ne 0 ]]; then
    printf '\ndemo-capture: work dir kept for inspection at %s\n' "$WORK" >&2
  fi
}
trap cleanup EXIT
trap 'fail "exit $? from: ${BASH_COMMAND:0:160}"' ERR

# rein is driven through this interpreter, never through PATH, so the capture
# shows this checkout and not another install that happens to be ahead of it.
rein() {
  PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m rein.cli "$@"
}

ab() {
  agent-browser --session "$SESSION" "$@"
}

# The driver speaks the editor's own HTTP API (no Origin header: the same-host
# guard lets it through, and sending one would only prove the guard). Every
# subcommand prints what it saw and exits non-zero when the expectation is not
# met, so a beat cannot pass by leaving the screen unchanged.
cat > "$WORK/drive.py" <<'PY'
"""Demo driver: post ops to the served editor and assert what landed.

Written by scripts/demo-capture.sh; not part of the package.
"""
import hashlib
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PORT = sys.argv[1]
PROJECT = Path(sys.argv[2])
CMD = sys.argv[3]
ARGS = sys.argv[4:]


def post(route, payload):
    request = urllib.request.Request(
        f"http://127.0.0.1:{PORT}{route}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def state():
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/state", timeout=60) as response:
        return json.loads(response.read())


def clips(doc):
    return [clip for track in doc["timeline"]["tracks"] for clip in track["clips"]]


def die(message):
    print(f"  !! {message}", file=sys.stderr)
    raise SystemExit(1)


if CMD == "edit":
    op, raw = ARGS[0], ARGS[1] if len(ARGS) > 1 else "{}"
    status, result = post("/api/edit", {"op": op, "args": json.loads(raw)})
    detail = " ".join(f"{k}={v}" for k, v in json.loads(raw).items())
    print(f"  {op} {detail} -> HTTP {status} ok={result.get('ok')}")
    if not result.get("ok"):
        print(json.dumps(result.get("error")), file=sys.stderr)
        raise SystemExit(1)
elif CMD == "refuse":
    op, raw, want = ARGS[0], ARGS[1], ARGS[2]
    before = hashlib.sha256(PROJECT.read_bytes()).hexdigest()
    status, result = post("/api/edit", {"op": op, "args": json.loads(raw)})
    after = hashlib.sha256(PROJECT.read_bytes()).hexdigest()
    code = (result.get("error") or {}).get("code")
    print(f"  {op} -> HTTP {status} ok={result.get('ok')} code={code}")
    if result.get("ok") or code != want:
        die(f"expected a refusal with {want}, got ok={result.get('ok')} code={code}")
    if before != after:
        die("a refused edit rewrote project.json — the file must stay byte-identical")
    print(f"  project.json unchanged sha256={before[:12]}")
elif CMD == "undo":
    status, result = post("/api/undo", {})
    print(f"  undo -> HTTP {status} ok={result.get('ok')} undoes=#{result.get('undoes')}")
    if not result.get("ok"):
        die(f"undo was refused: {result.get('error')}")
elif CMD == "expect-duration":
    want = float(ARGS[0])
    got = float(state()["timeline"]["duration"])
    print(f"  duration {got:.3f}s (expected {want:.3f}s)")
    if abs(got - want) > 0.001:
        die(f"timeline is {got}s, expected {want}s")
elif CMD == "expect-clip":
    clip_id, field, want = ARGS[0], ARGS[1], ARGS[2]
    found = [clip for clip in clips(state()) if clip["id"] == clip_id]
    if not found:
        die(f"no clip {clip_id!r} on the timeline")
    got = found[0].get(field)
    print(f"  clip {clip_id}.{field} = {got!r} (expected {want})")
    if str(got) != want:
        die(f"{clip_id}.{field} is {got!r}, expected {want}")
elif CMD == "wait-ready":
    # Press Undo on a settled page: the first click in the 2026-11-29 run did
    # not land and the cause was not reproducible afterwards, so the capture
    # waits for the preview proxy to be ready and then asserts the undo landed
    # instead of trusting the click.
    deadline = time.time() + float(ARGS[0] if ARGS else 90)
    while time.time() < deadline:
        preview = state().get("preview") or {}
        status = preview.get("status")
        if status in ("ready", "idle"):
            print(f"  preview {status}")
            break
        if status in ("error", "invalid"):
            # A proxy that failed to render leaves the stage broken; say what
            # FFmpeg said instead of waiting out the clock on it. The usual
            # cause is a second editor serving the same project: the proxy
            # path is per project, so two servers rewrite one file.
            die(f"the preview proxy is {status}: {preview.get('error')}")
        time.sleep(0.5)
    else:
        die(f"the preview never left {status!r} — the editor is stuck rendering")
elif CMD == "expect-log":
    # `rein` is not importable here; the log is read straight off disk.
    want = int(ARGS[0])
    path = PROJECT.parent / ".rein" / "ops.jsonl"
    landed = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    reversed_ids = [json.loads(line)["undoes"] for line in landed if '"undoes"' in line]
    print(f"  log {len(landed)} records, {len(reversed_ids)} reversed")
    if len(landed) != want:
        die(f"log holds {len(landed)} records, expected {want}")
elif CMD == "render":
    out = ARGS[0]
    started = time.time()
    proc = subprocess.run(
        [sys.executable, "-m", "rein.cli", "render", str(PROJECT), "-o", out],
        capture_output=True, text=True,
    )
    elapsed = time.time() - started
    if proc.returncode != 0:
        die(f"render failed (exit {proc.returncode}):\n{proc.stderr[-1500:]}")
    if not Path(out).exists() or Path(out).stat().st_size == 0:
        die(f"render exited 0 but wrote nothing at {out}")
    print(f"{elapsed:.2f}")
elif CMD == "look":
    out = ARGS[0]
    proc = subprocess.run(
        [sys.executable, "-m", "rein.cli", "look", str(PROJECT), "--file", out, "--json"],
        capture_output=True, text=True,
    )
    try:
        verdict = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        die(f"look printed no JSON:\n{proc.stdout}\n{proc.stderr}")
    errors = [issue for issue in verdict.get("issues") or [] if issue.get("severity") == "error"]
    facts = verdict.get("facts") or {}
    loudness = verdict.get("loudness") or {}
    if errors or not verdict.get("ok"):
        die(f"look rejects the render: {[issue.get('code') for issue in errors]}")
    print(json.dumps({
        "width": facts.get("width"), "height": facts.get("height"),
        "fps": facts.get("fps"), "frames": facts.get("frames"),
        "duration": facts.get("duration"), "vcodec": facts.get("vcodec"),
        "acodec": facts.get("acodec"), "lufs": loudness.get("input_i"),
    }))
else:
    die(f"unknown command {CMD}")
PY

printf '\n1. synthetic footage — three takes, three patterns, three tones\n'
mkclip() { # mkclip PATH SOURCE FREQUENCY
  # -t, not duration= in the source string: mandelbrot and life take no
  # duration option, and a source that silently ignored it would run forever.
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "$2=size=$SIZE:rate=$FPS" \
    -f lavfi -i "sine=frequency=$3:sample_rate=48000:duration=$CLIP_SECONDS" \
    -t "$CLIP_SECONDS" \
    -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest "$1"
}
mkdir -p "$WORK/footage"
mkclip "$WORK/footage/take-a.mp4" testsrc2 "$TONE_A"
mkclip "$WORK/footage/take-b.mp4" mandelbrot "$TONE_B"
mkclip "$WORK/footage/take-c.mp4" life "$TONE_C"
pass "three ${CLIP_SECONDS}s takes at $SIZE/$FPS — different sources and tones, so a trim or a dissolve is visible on the timeline"

printf '\n2. rein new — one first cut, 60 seconds\n'
rein new "$FILM" --media "$WORK/footage/take-a.mp4" "$WORK/footage/take-b.mp4" "$WORK/footage/take-c.mp4" --size "$SIZE" --fps "$FPS" >/dev/null
[[ -f $PROJECT ]] || fail "rein new wrote no project.json"

printf '\n3. serve the editor (background, no browser window)\n'
PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m rein.cli preview \
  "$PROJECT" --no-browser --port "$PORT" >"$WORK/preview.log" 2>&1 &
PREVIEW_PID=$!
ready=0
for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:$PORT/api/state" >"$WORK/state.json" 2>/dev/null; then ready=1; break; fi
  sleep 0.5
done
[[ $ready -eq 1 ]] || fail "the preview never answered on :$PORT — see $WORK/preview.log"
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" expect-duration 60.0
pass "editor answering on :$PORT with a 60.0s timeline"

printf '\n4. title card, then the capture\n'
cat > "$WORK/title.html" <<'HTML'
<!doctype html>
<html><head><meta charset="utf-8"><title>rein</title>
<style>
  html,body{margin:0;height:100%;background:#0b0b0d;color:#f5f5f7;
    font:400 26px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text",Helvetica,sans-serif;
    display:grid;place-items:center}
  .card{text-align:center;max-width:1100px;padding:0 48px}
  h1{font:600 132px/1 -apple-system,BlinkMacSystemFont,sans-serif;margin:0 0 26px;letter-spacing:-3px}
  .sub{color:#a1a1aa;margin:0 0 44px}
  .facts{color:#6b7280;font-size:20px;letter-spacing:.4px}
</style></head>
<body><div class="card">
  <h1>rein</h1>
  <p class="sub">The model decides <em>what</em> to cut.<br>rein owns <em>how</em>: integer frames, validated ops, an append-only log.</p>
  <p class="facts">ONE SCRIPTED TAKE · 60s OF SYNTHETIC FOOTAGE · NO MODEL CALLS</p>
</div></body></html>
HTML

ab set viewport 1600 900 >/dev/null
ab open "file://$WORK/title.html" >/dev/null
ab record start "$SILENT" --cursor >/dev/null
pass "recording → $SILENT"
sleep 4

# Captions are one fixed div the capture writes into the page. Positioned under
# the header (y≈64) so neither the timeline nor the inspector is covered.
cap() {
  ab eval "(function(){var d=document.getElementById('demo-cap');
if(!d){d=document.createElement('div');d.id='demo-cap';document.body.appendChild(d);}
d.setAttribute('style','position:fixed;left:50%;top:64px;transform:translateX(-50%);background:rgba(11,11,13,.9);color:#f5f5f7;font:500 24px/1.4 -apple-system,BlinkMacSystemFont,sans-serif;padding:12px 22px;border-radius:12px;border:1px solid rgba(255,255,255,.14);box-shadow:0 10px 30px rgba(0,0,0,.5);z-index:2147483647;max-width:72vw;text-align:center;pointer-events:none');
d.textContent='$1';return d.textContent;})()" >/dev/null
  printf '  · %s\n' "$1"
}

# Every edit bumps the preview proxy, and the new file starts at frame 0 —
# which is inside take-a's 0.8s fade, i.e. black. Park the playhead on a bright
# frame and press play so the picture stays alive while the timeline changes
# underneath it. Measured: the editor keeps the playhead across a proxy swap.
park() {
  ab eval "(function(){var v=document.querySelector('video');if(!v){return 'no video element';}v.currentTime=$1;return v.currentTime.toFixed(1);})()" >/dev/null
}

printf '\n5. the beats\n'
ab open "http://127.0.0.1:$PORT/" >/dev/null
ab wait 3000 >/dev/null
alive() { park 20; ab click "button.play" >/dev/null 2>&1 || true; }

park 8
ab click "button.play" >/dev/null 2>&1 || true
cap "Three takes laid end to end: 1:00.0 at 30 fps. Every cut is an integer frame."
sleep 6

cap "Anchored fades — 0.8s in on the first take, 0.5s out on the last."
sleep 1
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" edit set_fade '{"track": "v1", "clip_id": "take-a", "fade_in": 0.8}'
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" edit set_fade '{"track": "v1", "clip_id": "take-c", "fade_out": 0.5}'
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" expect-clip take-a fade_in 0.8
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" expect-clip take-c fade_out 0.5
alive
sleep 3

cap "Two trims, addressed by source time. The cut is 0:58.0 now."
sleep 1
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" edit trim_clip '{"track": "v1", "clip_id": "take-a", "source_out": "19s"}'
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" edit trim_clip '{"track": "v1", "clip_id": "take-b", "source_in": "1s"}'
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" expect-duration 58.0
alive
sleep 3

cap "A 0.4s dissolve across the cut, using the handles the trims left."
sleep 1
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" edit set_transition '{"track": "v1", "clip_id": "take-b", "transition_in": 0.4, "transition_kind": "dissolve"}'
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" expect-clip take-b transition_in 0.4
alive
sleep 3

cap "Undo: one click reverts it. The log keeps both records."
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" wait-ready 120
sleep 1
undone=0
# One click was not enough once; every retry is harmless because the assertion
# (not the click) decides, and an undo that already landed cannot land twice.
for _ in 1 2 3; do
  ab find text "Undo" click >/dev/null 2>&1 || fail "the Undo button was not clickable"
  sleep 1
  if "$PY" "$WORK/drive.py" "$PORT" "$PROJECT" expect-clip take-b transition_in 0.0 >/dev/null 2>&1; then
    undone=1
    break
  fi
  "$PY" "$WORK/drive.py" "$PORT" "$PROJECT" wait-ready 120
done
[[ $undone -eq 1 ]] || fail "the Undo button never landed an undo (three clicks)"
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" expect-clip take-b transition_in 0.0
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" expect-duration 58.0
alive
sleep 3

cap "And a request it refuses — NO_CLIP. project.json stays byte-identical."
sleep 1
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" refuse set_fade '{"track": "v1", "clip_id": "take-9", "fade_in": 0.5}' NO_CLIP
alive
sleep 3

cap "Same ops, same validator, one log: sequence, author, arguments."
ab find text "History" click >/dev/null 2>&1 || fail "the History tab was not clickable"
# Start the render now, behind the log: the capture should not spend eight
# static seconds watching FFmpeg, and a viewer watching a render happen learns
# nothing the numbers on the end card do not say better.
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" render "$CUT" >"$WORK/render.out" 2>"$WORK/render.err" &
RENDER_PID=$!
sleep 5

printf '\n6. the cut renders behind the log\n'
if ! wait "$RENDER_PID"; then
  cat "$WORK/render.err" >&2
  fail "the render failed"
fi
RENDER_SECONDS=$(cat "$WORK/render.out")
[[ -s $CUT ]] || fail "the render wrote nothing at $CUT"
VERDICT=$("$PY" "$WORK/drive.py" "$PORT" "$PROJECT" look "$CUT")
pass "render ${RENDER_SECONDS}s → $(printf '%s' "$VERDICT")"
cap "rein render: ${RENDER_SECONDS}s for the 0:58.0 cut, and look --file finds no errors."
sleep 3

# Play the render in the recorded tab: the payoff shot is the file rein wrote,
# not the proxy the editor shows. A page of our own rather than navigating to
# the mp4 directly — a bare file:// media document renders as a browser player
# and, on the first attempt, did not appear at all in the capture.
COUNTS=$(printf '%s' "$VERDICT" | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print(round(d["duration"],1), d["frames"], d["lufs"])')
read -r CUT_DURATION CUT_FRAMES CUT_LUFS <<<"$COUNTS"
cat > "$WORK/player.html" <<HTML
<!doctype html>
<html><head><meta charset="utf-8"><title>rein</title>
<style>
  html,body{margin:0;height:100%;background:#0b0b0d;display:grid;place-items:center;
    font:400 22px/1.5 -apple-system,BlinkMacSystemFont,sans-serif}
  .frame{text-align:center}
  video{width:1180px;display:block;box-shadow:0 24px 80px rgba(0,0,0,.65);border-radius:6px}
  .cap{color:#71717a;margin-top:22px;font-size:20px;letter-spacing:.4px}
</style></head>
<body><div class="frame">
  <video src="film/out.mp4" autoplay muted loop playsinline></video>
  <p class="cap">the cut rein wrote: ${CUT_DURATION}s · ${CUT_FRAMES} frames · mix ${CUT_LUFS} LUFS · look --file: no errors</p>
</div></body></html>
HTML
ab open "file://$WORK/player.html" >/dev/null
ab wait 1500 >/dev/null
PLAYING=$(ab eval "(function(){var v=document.querySelector('video');return v?(v.videoWidth+'x'+v.videoHeight+'|'+v.paused):'missing';})()")
PLAYING=${PLAYING//\"/}
[[ $PLAYING == "960x540|false" ]] || fail "the render did not play in the capture tab (got $PLAYING)"
pass "the finished cut plays back: 960x540, not paused"
sleep 5

printf '\n7. end card, with the numbers this run measured\n'
cat > "$WORK/end.html" <<HTML
<!doctype html>
<html><head><meta charset="utf-8"><title>rein</title>
<style>
  html,body{margin:0;height:100%;background:#0b0b0d;color:#f5f5f7;
    font:400 26px/1.55 -apple-system,BlinkMacSystemFont,"SF Pro Text",Helvetica,sans-serif;
    display:grid;place-items:center}
  .card{max-width:1180px;padding:0 48px}
  h1{font:600 76px/1 -apple-system,BlinkMacSystemFont,sans-serif;margin:0 0 8px;letter-spacing:-2px}
  .lead{color:#a1a1aa;margin:0 0 40px;font-size:24px}
  table{border-collapse:collapse;width:100%}
  td{padding:9px 0;border-bottom:1px solid rgba(255,255,255,.08);font-variant-numeric:tabular-nums}
  td:first-child{color:#71717a;width:46%}
  .foot{color:#52525b;font-size:18px;margin-top:36px}
</style></head>
<body><div class="card">
  <h1>every edit refused, attributed, or reversed</h1>
  <p class="lead">What this take measured, from the op log and the file itself:</p>
  <table>
    <tr><td>footage</td><td>3 × 20s synthetic takes · ${SIZE} @ ${FPS}fps</td></tr>
    <tr><td>cut</td><td>${CUT_DURATION}s · ${CUT_FRAMES} frames · h264/aac</td></tr>
    <tr><td>render wall-clock</td><td>${RENDER_SECONDS}s for a ${CUT_DURATION}s cut</td></tr>
    <tr><td>mix</td><td>${CUT_LUFS} LUFS</td></tr>
    <tr><td>refused</td><td>NO_CLIP — project.json byte-identical after the refusal</td></tr>
    <tr><td>log</td><td>5 landed edits · 1 reversed by undo · 0 silent failures</td></tr>
  </table>
  <p class="foot">rein render · rein look --file: no errors · re-shot by scripts/demo-capture.sh</p>
</div></body></html>
HTML
ab open "file://$WORK/end.html" >/dev/null
sleep 5

ab record stop >/dev/null
[[ -s $SILENT ]] || fail "the recorder wrote no file at $SILENT"
pass "recording stopped: $(du -h "$SILENT" | cut -f1)"

printf '\n8. the capture itself — what is actually in the file\n'
"$PY" "$WORK/drive.py" "$PORT" "$PROJECT" expect-log 6
PROBE=$(ffprobe -v error -select_streams v:0 \
  -show_entries stream=width,height,avg_frame_rate,nb_frames -show_entries format=duration \
  -of default=noprint_wrappers=1:nokey=1 "$SILENT" | tr '\n' ' ')
# `read` on a here-string, not on the raw process substitution: a substitution
# with no trailing newline returns 1 from read even when the fields are set,
# and under `set -e` that is a failed step for a value that arrived fine.
read -r WIDTH HEIGHT REC_FPS REC_FRAMES REC_SECONDS <<<"$PROBE"
[[ ${WIDTH:-0} -eq 1600 && ${HEIGHT:-0} -eq 900 ]] || fail "capture is ${WIDTH}x${HEIGHT}, expected 1600x900"
"$PY" - "$REC_SECONDS" <<'PY' || fail "the capture is $REC_SECONDS s, outside the 50-75s a 60-second demo needs"
import sys
seconds = float(sys.argv[1])
if not 50 <= seconds <= 75:
    raise SystemExit(1)
print(f"  capture {seconds:.2f}s — long enough for seven beats and a payoff, short enough to be a demo")
PY
pass "capture is 1600x900 @ ${REC_FPS}fps, ${REC_FRAMES} frames, ${REC_SECONDS}s"

printf '\n9. a quiet bed, so the capture is not dead silent\n'
if [[ $AUDIO -eq 1 ]]; then
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "sine=frequency=110:sample_rate=48000:duration=$REC_SECONDS" \
    -f lavfi -i "sine=frequency=164.81:sample_rate=48000:duration=$REC_SECONDS" \
    -f lavfi -i "sine=frequency=220:sample_rate=48000:duration=$REC_SECONDS" \
    -filter_complex "[0:a]volume=0.5[a0];[1:a]volume=0.36[a1];[2:a]volume=0.22[a2];[a0][a1][a2]amix=inputs=3:normalize=0,lowpass=f=900,tremolo=f=0.14:d=0.3,volume=0.6,afade=t=in:st=0:d=2,afade=t=out:st=$(awk -v d="$REC_SECONDS" 'BEGIN{printf "%.2f", d-2.5}'):d=2.5" \
    -c:a aac -b:a 96k "$BED"
  ffmpeg -hide_banner -loglevel error -y -i "$SILENT" -i "$BED" \
    -map 0:v:0 -map 1:a:0 -c:v copy -c:a copy -shortest "$DEMO"
else
  cp "$SILENT" "$DEMO"
fi
[[ -s $DEMO ]] || fail "the demo capture is empty at $DEMO"
# A bed that is inaudible is the same as no bed: measure it, do not assume it.
BED_LUFS=$(ffmpeg -hide_banner -nostats -i "$DEMO" -af ebur128 -f null - 2>&1 \
  | awk '/Integrated loudness/{found=1} found && /I:/{print $2; exit}')
[[ -n ${BED_LUFS:-} ]] || fail "could not measure the demo capture's loudness"
"$PY" - "$BED_LUFS" <<'PY' || fail "the bed measures $BED_LUFS LUFS — it is either silent or too loud for a demo"
import sys
lufs = float(sys.argv[1])
if not -40.0 < lufs < -20.0:
    raise SystemExit(1)
print(f"  bed {lufs} LUFS integrated — present, and quiet enough to sit under the picture")
PY

printf '\n10. the contact sheet — twelve moments, one image\n'
# A fixed 4x3 grid, sampled at fractions of the capture, composed with PIL: the
# recorder's own keyframe sheet ran to 2600x5104 and nobody reads a sheet that
# tall. Fractions, not absolute seconds, so a re-shoot with slightly different
# beat lengths still lands on the beats.
"$PY" - "$DEMO" "$SHEET" <<'PY' || fail "the contact sheet was not composed"
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

video, sheet = Path(sys.argv[1]), Path(sys.argv[2])
duration = float(subprocess.run(
    ["ffprobe", "-v", "error", "-show_entries", "format=duration",
     "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
    capture_output=True, text=True, check=True).stdout.strip())
fractions = [0.03, 0.10, 0.17, 0.24, 0.31, 0.38, 0.50, 0.62, 0.72, 0.82, 0.90, 0.97]
times = [duration * fraction for fraction in fractions]

stamps = video.parent / "sheet-frames"
stamps.mkdir(exist_ok=True)
tiles = []
for index, at in enumerate(times):
    out = stamps / f"t{index:02d}.png"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-ss", f"{at:.3f}", "-i", str(video), "-frames:v", "1",
                    "-vf", "scale=480:-1", str(out)], check=True)
    tiles.append(Image.open(out).convert("RGB"))

fonts = ["/System/Library/Fonts/SFNS.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"]
def font(size: int):
    for path in fonts:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()

label_h, pad, cols = 30, 6, 4
tw, th = tiles[0].size
rows = (len(tiles) + cols - 1) // cols
width = cols * tw + (cols + 1) * pad
height = 64 + rows * (th + label_h) + (rows + 1) * pad
sheet_image = Image.new("RGB", (width, height), (11, 11, 13))
draw = ImageDraw.Draw(sheet_image)
draw.text((pad + 6, 14), f"rein — scripted demo capture · {duration:.1f}s · 1600x900 @ 30fps",
          fill=(245, 245, 247), font=font(26))
draw.text((pad + 6, 42), "twelve moments sampled from the capture; no model calls",
          fill=(113, 113, 122), font=font(15))
for index, (tile, at) in enumerate(zip(tiles, times)):
    row, column = divmod(index, cols)
    x = pad + column * (tw + pad)
    y = 64 + pad + row * (th + label_h + pad)
    sheet_image.paste(tile, (x, y))
    draw.text((x + 2, y + th + 4), f"{at:0.1f}s", fill=(161, 161, 170), font=font(15))
sheet_image.save(sheet)
print(f"  composed {len(tiles)} tiles at {width}x{height}")
PY
[[ -s $SHEET ]] || fail "the contact sheet was not written"
pass "contact sheet: $SHEET ($(du -h "$SHEET" | cut -f1))"

printf '\ndemo-capture: PASS — a scripted 60-second take, every beat asserted.\n'
printf 'artefact: %s\n' "$DEMO"
printf 'sheet:    %s\n' "$SHEET"
printf 'render:   %s\n' "$CUT"
printf 'numbers:  %s\n' "$VERDICT"
[[ -s $DEMO && -s $SHEET && -s $CUT ]] || fail "an artefact vanished before the script could report it"