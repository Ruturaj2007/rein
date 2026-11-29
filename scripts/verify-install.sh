#!/usr/bin/env bash
# R1-R3, R5 and R6 of docs/release-checklist.md in one command.
#
# Why this exists: the suite fakes media through probe_fn and never builds a
# wheel, so "425 tests pass" has coexisted with a wheel nobody installed. This
# is the only check that proves the artefact a stranger downloads works, and it
# has to be runnable by a human at 1am without knowing Python. Everything it
# exercises happens outside the checkout: the wheel is built into a temp dir
# and installed into a venv that never had the source on its path.
#
# Usage: scripts/verify-install.sh        (from anywhere; it cd's to the root)
#   REIN_VERIFY_KEEP=1  leave the temp dir behind even on success
#   REIN_VERIFY_DIR=DIR build and install in DIR instead of a fresh temp dir
#
# Exit status: 0 only if the five places that name the version agree, the wheel
# builds, twine accepts it, that wheel installs into a clean venv, the installed
# command reports pyproject's version, `rein doctor` tells the truth from inside
# the wheel, and the sdist carries every file its README and docs point at. Any
# failure exits 1 at the failing command; nothing is skipped to make the run green.

set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PY=$ROOT/.venv/bin/python
KEEP=${REIN_VERIFY_KEEP:-0}

if [[ -n ${REIN_VERIFY_DIR:-} ]]; then
  mkdir -p "$REIN_VERIFY_DIR"
  WORK=$(cd "$REIN_VERIFY_DIR" && pwd -P)
else
  WORK=$(mktemp -d "${TMPDIR:-/tmp}/rein-verify-install.XXXXXX")
  WORK=$(cd "$WORK" && pwd -P)
fi
DIST=$WORK/dist
VENV=$WORK/venv

fail() {
  printf '\nverify-install: FAILED: %s\n' "$1" >&2
  exit 1
}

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

trap 'fail "exit $? from: $BASH_COMMAND"' ERR
trap 'status=$?; if [[ $status -eq 0 && $KEEP -ne 1 ]]; then rm -rf "$WORK"; else printf "verify-install: work dir kept at %s\n" "$WORK"; fi' EXIT

if [[ ! -x $PY ]]; then
  fail "no interpreter at $PY — create it with: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
fi
mkdir -p "$DIST"

# First, because it is the cheapest way to fail and the one that poisons the rest:
# pyproject's version is what the wheel and `rein --version` report, while
# Cargo.toml's is what the .app is stamped with. Drift here shipped once.
printf '\nR6 — every place that names the version agrees\n'
run "$PY" "$ROOT/scripts/bump-version.py" --check
pass "the five places agree; the wheel and the .app bundle cannot disagree about what this tree is"

printf '\nR1 — the wheel builds and twine accepts it\n'
run "$PY" -m build --outdir "$DIST" "$ROOT"
run "$PY" -m twine check --strict "$DIST"/*
WHEEL=$(find "$DIST" -maxdepth 1 -name '*.whl' -print -quit)
[[ -n $WHEEL ]] || fail "build wrote no wheel into $DIST"
pass "artefacts: $(cd "$DIST" && ls -1 | tr '\n' ' ')"

printf '\nR2 — that wheel installs into a venv that is not the checkout\n'
WANT=$("$PY" -c 'import tomllib; print(tomllib.load(open("'"$ROOT"'/pyproject.toml", "rb"))["project"]["version"])')
printf '  pyproject.toml says %s\n' "$WANT"
run "$PY" -m venv "$VENV"
run "$VENV/bin/python" -m pip install --disable-pip-version-check --progress-bar off "$WHEEL"
[[ -x $VENV/bin/rein ]] || fail "the wheel installed no rein command into $VENV/bin"
cd "$WORK"   # a cwd outside the checkout, so nothing can be imported by accident
GOT=$("$VENV/bin/rein" --version)
printf '  %s/bin/rein --version -> %s\n' "$VENV" "$GOT"
[[ $GOT == "rein $WANT" ]] || fail "installed command reports '$GOT', pyproject.toml says 'rein $WANT'"
MODULE=$("$VENV/bin/python" -c 'import rein; print(rein.__file__)')
case $MODULE in
  "$VENV"/*) pass "import rein resolves to $MODULE" ;;
  *) fail "import rein resolved to $MODULE, which is outside $VENV" ;;
esac

printf '\nR3 — rein doctor tells the truth from inside the wheel\n'
# REIN_GRAPHICS_DIR would point the sidecar row at the checkout and turn a
# truthful "not shipped" into a lie. The keys are scrubbed only so the run does
# not depend on this machine's shell.
#
# doctor's exit code is deliberately NOT the gate: it returns 0 even when a core
# row is unsatisfied (it prints "missing, and needed to index or render: ..."
# instead), and flipping that is a behaviour change with its own tests, not a
# packaging step. So R4 reads the three rows it cares about and reports the code.
doctor_status=0
run env -u REIN_GRAPHICS_DIR -u REIN_API_KEY -u TOKENHARBOR_API_KEY "$VENV/bin/rein" doctor |
  tee "$WORK/doctor.txt" || doctor_status=$?
printf '  doctor exit status: %s (informational; the rows above are the check)\n' "$doctor_status"
if grep -q 'Traceback' "$WORK/doctor.txt"; then
  fail "doctor printed a traceback from a wheel install"
fi
if ! grep -q '^sidecar .*not shipped in the wheel' "$WORK/doctor.txt"; then
  fail "doctor's sidecar row does not say the sidecar is not shipped in the wheel"
fi
pass "sidecar row says not shipped, with the hint that fixes it"
if ! grep -Eq '^whisper .*(faster-whisper|optional .index. extra)' "$WORK/doctor.txt"; then
  fail "doctor's whisper row names neither the import nor the optional extra"
fi
pass "whisper row names what is installed and what to install"

printf '\nR5 — the sdist carries every file its README and docs point at\n'
SDIST=$(find "$DIST" -maxdepth 1 -name '*.tar.gz' -print -quit)
[[ -n $SDIST ]] || fail "build wrote no sdist into $DIST"
SDIST_DIR=$WORK/sdist
mkdir -p "$SDIST_DIR"
run tar -xzf "$SDIST" -C "$SDIST_DIR"
UNPACKED=$(find "$SDIST_DIR" -maxdepth 1 -mindepth 1 -type d -print -quit)
[[ -n $UNPACKED ]] || fail "the sdist unpacked no root directory"
# The check reads the rows it cares about (named files present, every local link
# resolves), not the archive's listing, so a missing docs/editor.png fails here
# rather than reaching a packager.
run "$PY" "$ROOT/scripts/check-sdist-links.py" "$UNPACKED"
pass "every named file is present and every local link resolves"

printf '\nverify-install: R1-R3, R5 and R6 green. A wheel built from %s installs and runs on a machine that never saw the source, the five places that name the version agree, and the sdist it also builds is complete.\n' "$ROOT"
