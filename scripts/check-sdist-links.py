#!/usr/bin/env python3
"""R5 of docs/release-checklist.md: an sdist must carry everything it points at.

Why this exists: `pip install rein-video` takes the *wheel*, but a packager
(Debian, Homebrew, a `python -m build` from source) unpacks the *sdist*. An
sdist whose README links `docs/editor.png` while the archive holds no PNG is a
README full of dead links, and `MANIFEST.in` is exactly where that happens: a
`recursive-include docs *.md` line ships the prose and silently drops every image
the prose shows. `twine check` does not look inside the archive, so nothing else
in the release pipeline would notice.

Usage: scripts/check-sdist-links.py <unpacked-sdist-root>
Exit status: 0 only if the checklist's named files are all present and every
local link in README.md and docs/*.md resolves relative to the file that carries
it. Remote links (`http`, `mailto`, site-absolute) and `#anchor`s are ignored.
"""

import re
import sys
from pathlib import Path

# The step names these; a link check alone would miss a file that nothing
# happens to link to yet.
REQUIRED = ["LICENSE", "README.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md"]

# Markdown image and link targets: ![alt](target) and [text](target).
LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def local_links(src: Path):
    text = src.read_text(encoding="utf-8", errors="replace")
    for raw in LINK.findall(text):
        target = raw.split("#", 1)[0].strip()
        if not target or target.startswith(("http://", "https://", "mailto:", "/")):
            continue
        yield target


def main(argv) -> int:
    root = Path(argv[1] if len(argv) > 1 else ".").resolve()
    if not (root / "README.md").is_file():
        print(f"not an unpacked sdist: no README.md under {root}", file=sys.stderr)
        return 2

    problems = []
    for name in REQUIRED:
        if not (root / name).exists():
            problems.append(f"required file missing: {name}")
    if not list((root / "docs").glob("*.md")):
        problems.append("required file missing: docs/*.md")

    sources = [root / "README.md", *sorted((root / "docs").glob("*.md"))]
    checked = 0
    for src in sources:
        for target in local_links(src):
            checked += 1
            if not (src.parent / target).exists():
                problems.append(f"{src.relative_to(root)}: dead link -> {target}")

    print(f"checked {checked} local links across {len(sources)} files under {root.name}")
    if problems:
        print(f"\nFAIL — {len(problems)} problem(s):")
        for p in problems:
            print(f"  {p}")
        return 1
    print("PASS — every named file is present and every local link resolves")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
