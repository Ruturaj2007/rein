#!/usr/bin/env python3
"""Set the version in every place that names it, or check that they already agree.

    python3 scripts/bump-version.py 0.13.0
    python3 scripts/bump-version.py --check

Five files carry the version and they have to agree: the distribution's metadata
(`pyproject.toml`), the fallback in `src/rein/__init__.py` that is only used when
rein runs from a checkout without being installed, the packaged app
(`app/package.json`), the Tauri bundle (`app/src-tauri/tauri.conf.json`) and the
crate that builds it (`app/src-tauri/Cargo.toml` — miss that one and the .app is
stamped with an old version while its DMG is named after the new tag).

`--check` exists because writing all five was the documented procedure and the
procedure was the only thing keeping them in step: version drift had already
happened once (0.13.1 tag, 0.14 code). It reads the five, compares them, exits 1
on any disagreement, and runs as part of `scripts/verify-install.sh`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")

# One table for both modes, so a place cannot be writable but unchecked (or the
# other way round). `pattern` both captures the version for --check and matches
# the whole line --write replaces, so the anchor cannot drift between the two.
TARGETS = [
    ("pyproject.toml", r'^version = "(?P<v>[^"]+)"', 'version = "{version}"'),
    ("src/rein/__init__.py", r'^_FALLBACK_VERSION = "(?P<v>[^"]+)"',
     '_FALLBACK_VERSION = "{version}"'),
    ("app/package.json", r'^  "version": "(?P<v>[^"]+)"', '  "version": "{version}"'),
    ("app/src-tauri/tauri.conf.json", r'^  "version": "(?P<v>[^"]+)"',
     '  "version": "{version}"'),
    # the crate that makes the .app: without this the bundle is stamped with
    # whatever Cargo.toml last said while its DMG is named after the new tag
    ("app/src-tauri/Cargo.toml", r'^version = "(?P<v>[^"]+)"', 'version = "{version}"'),
]


def replace(path: Path, pattern: str, replacement: str) -> bool:
    text = path.read_text(encoding="utf-8")
    updated, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if count != 1:
        return False
    path.write_text(updated, encoding="utf-8")
    return True


def read(path: Path, pattern: str) -> str | None:
    match = re.search(pattern, path.read_text(encoding="utf-8"), flags=re.MULTILINE)
    return match.group("v") if match else None


def _version_key(version: str) -> tuple[int, ...]:
    """Order versions as numbers, so 0.13.1 sorts above 0.9.0."""
    return tuple(int(part) for part in re.findall(r"\d+", version))


def write_all(version: str) -> int:
    missing = [
        rel
        for rel, pattern, template in TARGETS
        if not replace(ROOT / rel, pattern, template.format(version=version))
    ]
    for rel in missing:
        print(f"  could not set the version in {rel}", file=sys.stderr)
    if missing:
        return 1

    for rel, _, _ in TARGETS:
        print(f"  {rel}")
    print(f"version: {version}")
    print("next: update CHANGELOG.md, then build (python -m build) and tag.")
    return 0


def check_all() -> int:
    found = [(rel, read(ROOT / rel, pattern)) for rel, pattern, _ in TARGETS]
    width = max(len(rel) for rel, _ in found)
    for rel, value in found:
        print(f"  {rel:{width}}  {value if value is not None else '?   <- version line not found'}")

    # the table is the evidence; flush it so it prints before the verdict even
    # when stdout is a pipe and stderr is not
    sys.stdout.flush()

    unreadable = [rel for rel, value in found if value is None]
    if unreadable:
        print(
            "bump-version: FAILED: no version line in " + ", ".join(unreadable) + "\n"
            "next: the file was edited or moved; fix TARGETS in scripts/bump-version.py.",
            file=sys.stderr,
        )
        return 1

    # Sort numerically: a plain string sort puts 0.9.0 above 0.13.1, so the
    # "next:" hint below would tell you to downgrade four files.
    versions = sorted(
        {value for _, value in found if value is not None}, key=_version_key
    )
    if len(versions) > 1:
        groups = ", ".join(
            f"{value} ({', '.join(rel for rel, seen in found if seen == value)})"
            for value in versions
        )
        print(
            f"bump-version: FAILED: the places disagree: {groups}\n"
            "next: decide which version is intended, then "
            f"python3 scripts/bump-version.py {versions[-1]}",
            file=sys.stderr,
        )
        return 1

    print(f"version: {versions[0]} (all {len(found)} places agree)")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[1] == "--check":
        return check_all()
    if len(argv) != 2 or not SEMVER.match(argv[1]):
        print("usage: bump-version.py MAJOR.MINOR.PATCH | --check", file=sys.stderr)
        return 2
    return write_all(argv[1])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
