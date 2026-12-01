#!/usr/bin/env bash
# first-five-minutes.sh — the install-to-cut path, run for real, from a wheel.
#
# This is the executable half of docs/first-five-minutes.md. It builds a wheel
# from this checkout, installs it into a throwaway venv made by the project's own
# interpreter, and walks the path a stranger walks: install -> doctor -> demo ->
# new -> render -> look --file. It then re-checks the three frictions the page
# names, so a fix or a regression changes this script's verdict instead of the
# page quietly going stale.
#
# It exits non-zero on a wrong result, not merely on a failed command: the render
# is probed (size, frame count, an audio stream) and `look --file` must pass.
# `set -e` alone would call a command that printed a warning success.
#
# The work dir is a fixed path, wiped and rebuilt before the run and kept after
# it, so the artefacts the doc points at survive the script exiting.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PY="$REPO/.venv/bin/python"
WORK="$HOME/.cache/rein-5min"

die() { echo "FAIL: $*" >&2; exit 1; }

[[ -x "$PY" ]] || die "no project interpreter at $PY — run this from a checkout with .venv"

rm -rf "$WORK"
mkdir -p "$WORK/dist"

# ---- timing: one line per stage, seconds with two decimals -------------------
now() { python3 -c 'import time; print(f"{time.time():.3f}")'; }
elapsed() { python3 -c "print(f'{$2 - $1:.2f}')"; }

stages=()   # "name|seconds|note"
stage() {   # stage <name> <start> <end> [note]
    stages+=("$1|$(elapsed "$2" "$3")|${4:-}")
}

echo "== repo $REPO"
echo "== work $WORK"
echo

# ---- 1. build the wheel from this checkout ----------------------------------
t0=$(now)
"$PY" -m build --wheel --outdir "$WORK/dist" >"$WORK/build.log" 2>&1 \
    || { cat "$WORK/build.log" >&2; die "wheel build failed"; }
WHL="$(ls "$WORK"/dist/*.whl | head -1)"
t1=$(now)
stage "build wheel" "$t0" "$t1" "$(basename "$WHL")"
echo "built $(basename "$WHL")"

# ---- 2. fresh venv + pip install -------------------------------------------
t0=$(now)
"$PY" -m venv "$WORK/venv"
"$WORK/venv/bin/pip" install --quiet "$WHL"
t1=$(now)
stage "venv + pip install" "$t0" "$t1" "$("$WORK/venv/bin/pip" list --format=freeze | wc -l | tr -d ' ') packages"
echo "installed into a fresh venv ($( "$WORK/venv/bin/rein" --version ))"

# reactivate the venv the way a stranger must: the console script is not on PATH
export PATH="$WORK/venv/bin:$PATH"
command -v rein >/dev/null || die "rein not on PATH even after prepending venv/bin"

# ---- 3. one synthetic take, so no footage is needed -------------------------
t0=$(now)
ffmpeg -hide_banner -loglevel error \
    -f lavfi -i "testsrc2=size=960x540:rate=30:duration=8" \
    -f lavfi -i "sine=frequency=440:duration=8" \
    -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest "$WORK/take.mp4"
t1=$(now)
stage "make take.mp4 (8s)" "$t0" "$t1" "$(du -h "$WORK/take.mp4" | cut -f1)"

# ---- 4. the path, in order --------------------------------------------------
echo
echo "---- rein doctor"
t0=$(now); rein doctor >"$WORK/doctor.txt" 2>&1 || die "rein doctor exited non-zero"; t1=$(now)
stage "rein doctor" "$t0" "$t1" "exit 0"
grep -q "not shipped in the wheel" "$WORK/doctor.txt" && echo "  (graphics sidecar correctly reported as not in the wheel)"

echo "---- rein demo"
t0=$(now); ( cd "$WORK" && rein demo >"$WORK/demo.txt" 2>&1 ) || die "rein demo exited non-zero"; t1=$(now)
DEMO="$WORK/rein-demo/out.mp4"
[[ -s "$DEMO" ]] || die "rein demo wrote no picture"
sz=$(stat -f%z "$DEMO")
[[ "$sz" -gt 100000 ]] || die "rein demo output only $sz bytes"
stage "rein demo" "$t0" "$t1" "$sz B"

echo "---- rein new film --media take.mp4 --size 960x540"
t0=$(now); ( cd "$WORK" && rein new film --media take.mp4 --size 960x540 >"$WORK/new.txt" 2>&1 ) || die "rein new exited non-zero"; t1=$(now)
stage "rein new" "$t0" "$t1"

echo "---- rein render film/project.json -o film/out.mp4"
t0=$(now); ( cd "$WORK" && rein render film/project.json -o film/out.mp4 >"$WORK/render.txt" 2>&1 ) || die "rein render exited non-zero"; t1=$(now)
OUT="$WORK/film/out.mp4"
[[ -s "$OUT" ]] || die "render wrote no picture"
stage "rein render" "$t0" "$t1" "$(du -h "$OUT" | cut -f1)"

# probe the artefact: size, frame count, and a real audio stream. "exists and is
# non-empty" is the floor, so this is the actual check.
read -r W H <<<"$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0 "$OUT" | tr ',' ' ')"
FRAMES=$(ffprobe -v error -select_streams v:0 -count_frames -show_entries stream=nb_read_frames -of csv=p=0 "$OUT")
AUDIO=$(ffprobe -v error -select_streams a -show_entries stream=codec_name -of csv=p=0 "$OUT" | head -1)
[[ "$W" == "960" && "$H" == "540" ]] || die "picture is ${W}x${H}, expected 960x540"
[[ -n "$FRAMES" && "$FRAMES" -ge 200 ]] || die "only ${FRAMES:-0} frames, expected >= 200"
[[ -n "$AUDIO" ]] || die "render has no audio stream"
echo "  probed: ${W}x${H}, ${FRAMES} frames, audio ${AUDIO}"

echo "---- rein look film/project.json --file film/out.mp4"
t0=$(now); ( cd "$WORK" && rein look film/project.json --file film/out.mp4 >"$WORK/look.txt" 2>&1 ) || die "look --file exit non-zero (the render is wrong)"; t1=$(now)
grep -q "^OK" "$WORK/look.txt" || die "look --file did not say OK"
stage "rein look --file" "$t0" "$t1" "OK"

# ---- 5. the frictions the page names, re-checked ----------------------------
echo
FRICTION=()

# F3: a wheel has no graphics lane. `graphic` is accepted; the *render* refuses.
if grep -q "not shipped in the wheel" "$WORK/doctor.txt"; then
    ( cd "$WORK" && rein graphic film/project.json --composition title \
        --props '{"text":"Hello"}' --at 1s --duration 2 >"$WORK/graphic.txt" 2>&1 ) \
        || die "adding a title from a wheel should be accepted (it only writes the EDL)"
    ( cd "$WORK" && rein render film/project.json -o "$WORK/film/titled.mp4" >"$WORK/graphic-render.txt" 2>&1 ) \
        && die "render of a title from a wheel unexpectedly succeeded — re-check F3"
    grep -q "no graphics lane" "$WORK/graphic-render.txt" || die "title render refused without the graphics hint"
    FRICTION+=("title render from a wheel refuses with 'no graphics lane' (expected)")
fi

# F4: whisper is an extra. `rein index` must refuse with the exact pip command.
if ! "$WORK/venv/bin/python" -c "import faster_whisper" >/dev/null 2>&1; then
    ( cd "$WORK" && rein index film/project.json >"$WORK/index.txt" 2>&1 ) \
        && die "rein index unexpectedly succeeded without faster-whisper"
    grep -q 'rein-video\[index\]' "$WORK/index.txt" || die "index refusal did not name the extra"
    FRICTION+=("index without the extra refuses naming 'rein-video[index]' (expected)")
fi

# ---- summary ---------------------------------------------------------------
echo
echo "== path, measured from a clean state =="
printf '%-22s %8s  %s\n' stage seconds note
for row in ${stages[@]+"${stages[@]}"}; do
    IFS='|' read -r n s note <<<"$row"
    printf '%-22s %8s  %s\n' "$n" "$s" "$note"
done
total=0
for row in ${stages[@]+"${stages[@]}"}; do IFS='|' read -r _ s _ <<<"$row"; total=$(python3 -c "print($total+$s)"); done
printf '%-22s %8s\n' "TOTAL" "$(python3 -c "print(f'{$total:.2f}')")"
echo
echo "artefacts:"
echo "  $OUT  (${W}x${H}, ${FRAMES} frames, h264/aac)"
echo "  $DEMO  (${sz} B)"
for f in ${FRICTION[@]+"${FRICTION[@]}"}; do echo "  friction: $f"; done
echo
echo "OK: pip install -> rendered, looked-at cut in $(python3 -c "print(f'{$total:.2f}')")s of measured work"
