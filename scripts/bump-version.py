#!/usr/bin/env python3
"""Set the version in every place that names it, so a release is one command.

    python3 scripts/bump-version.py 0.13.0

Four files carry the version and they have to agree: the distribution's metadata
(`pyproject.toml`), the fallback in `src/rein/__init__.py` that is only used when
rein runs from a checkout without being installed, the packaged app
(`app/package.json`), the Tauri bundle (`app/src-tauri/tauri.conf.json`) and the
crate that builds it (`app/src-tauri/Cargo.toml` — miss that one and the .app is
stamped with an old version while its DMG is named after the new tag).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def replace(path: Path, pattern: str, replacement: str) -> bool:
    text = path.read_text(encoding="utf-8")
    updated, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if count != 1:
        return False
    path.write_text(updated, encoding="utf-8")
    return True


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not SEMVER.match(argv[1]):
        print(__doc__.strip().splitlines()[0])
        print(f"usage: {Path(argv[0]).name} MAJOR.MINOR.PATCH", file=sys.stderr)
        return 2
    version = argv[1]

    targets = [
        (ROOT / "pyproject.toml", r'^version = "[^"]+"', f'version = "{version}"'),
        (ROOT / "src/rein/__init__.py", r'^_FALLBACK_VERSION = "[^"]+"',
         f'_FALLBACK_VERSION = "{version}"'),
        (ROOT / "app/package.json", r'^  "version": "[^"]+"', f'  "version": "{version}"'),
        (
            ROOT / "app/src-tauri/tauri.conf.json",
            r'^  "version": "[^"]+"',
            f'  "version": "{version}"',
        ),
        # the crate that makes the .app: without this the bundle is stamped with
        # whatever Cargo.toml last said while its DMG is named after the new tag
        (ROOT / "app/src-tauri/Cargo.toml", r'^version = "[^"]+"', f'version = "{version}"'),
    ]

    missing = []
    for path, pattern, replacement in targets:
        if not replace(path, pattern, replacement):
            missing.append(path.relative_to(ROOT))
    for path in missing:
        print(f"  could not set the version in {path}", file=sys.stderr)
    if missing:
        return 1

    for path, _, _ in targets:
        print(f"  {path.relative_to(ROOT)}")
    print(f"version: {version}")
    print("next: update CHANGELOG.md, then build (python -m build) and tag.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
