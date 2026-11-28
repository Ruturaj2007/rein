#!/usr/bin/env bash
# Build the single-file `rein` binary.
#
# It carries CPython 3.12 plus rein and its dependencies, compressed inside a
# Rust launcher. The result needs no Python, no pip, no venv and no network on
# the machine that runs it.
#
#   ./scripts/build-launcher.sh            # -> dist/rein
#   ./scripts/build-launcher.sh --keep     # leave the unpacked payload for inspection
#
# Pinned on purpose: the interpreter build date is part of the artifact's
# identity. Bumping it is a deliberate act, not whatever GitHub serves today.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${WORK:-$(mktemp -d "${TMPDIR:-/tmp}/rein-launcher.XXXXXX")}"
PY_TAG="20261124"
PY_VER="3.12.16"
ASSET="cpython-${PY_VER}+${PY_TAG}-aarch64-apple-darwin-install_only.tar.gz"
URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PY_TAG}/${ASSET}"
KEEP=0
[[ "${1:-}" == "--keep" ]] && KEEP=1

# Rust and uv are user-local installs; a non-interactive shell may not have them.
export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$PATH"
for tool in cargo uv curl zstd tar; do
  command -v "$tool" >/dev/null || { echo "missing required tool: $tool" >&2; exit 1; }
done
[[ -x "$REPO_ROOT/.venv/bin/python" ]] || {
  echo "missing $REPO_ROOT/.venv — run: uv venv && uv pip install -e \".[dev]\"" >&2; exit 1; }

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

say "1/5  wheel"
mkdir -p "$WORK/dist"
"$REPO_ROOT/.venv/bin/python" -m build --wheel --outdir "$WORK/dist" -q "$REPO_ROOT"
WHEEL="$(ls "$WORK"/dist/rein_video-*.whl | head -1)"

say "2/5  interpreter ($PY_VER, pinned $PY_TAG)"
curl -sSL -o "$WORK/py.tar.gz" "$URL"
mkdir -p "$WORK/payload"
tar xzf "$WORK/py.tar.gz" -C "$WORK/payload" --strip-components=1

say "3/5  dependencies into the payload"
uv pip install --python "$WORK/payload/bin/python3" --no-cache -q "$WHEEL"
"$WORK/payload/bin/python3" -c "import sys; sys.argv[0]='rein'; from rein.cli import main; sys.exit(main())" --version

say "4/5  compress"
tar -cf "$WORK/payload.tar" -C "$WORK/payload" .
zstd -19 -T0 -q -f "$WORK/payload.tar" -o "$REPO_ROOT/launcher/payload.tar.zst"
ls -lh "$REPO_ROOT/launcher/payload.tar.zst" | awk '{print "     payload:", $5}'

say "5/5  rust launcher"
( cd "$REPO_ROOT/launcher" && cargo build --release )
mkdir -p "$REPO_ROOT/dist"
cp "$REPO_ROOT/launcher/target/release/rein" "$REPO_ROOT/dist/rein"
ls -lh "$REPO_ROOT/dist/rein" | awk '{print "     binary:", $5}'

"$REPO_ROOT/dist/rein" --rein-info

if [[ $KEEP -eq 1 ]]; then
  echo; echo "payload kept at $WORK/payload"
else
  rm -rf "$WORK"
fi
