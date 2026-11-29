"""The version check has to name the right target when the tree has drifted.

`bump-version.py --check` prints a `next:` line naming the version to write. A
plain string sort put 0.9.0 above 0.13.1, so a tree drifted one major-minor too
far back was told to downgrade four files to 0.9.0 -- the hint made the damage
worse. These tests pin the numeric ordering (queue 30).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "bump-version.py"

# path -> the line holding the version, as it appears in the real file
LAYOUT = {
    "pyproject.toml": 'version = "0.13.1"',
    "src/rein/__init__.py": '_FALLBACK_VERSION = "0.13.1"',
    "app/package.json": '  "version": "0.13.1"',
    "app/src-tauri/tauri.conf.json": '  "version": "0.13.1"',
    "app/src-tauri/Cargo.toml": 'version = "0.13.1"',
}


def build_tree(tmp_path: Path, drifted: str | None = None) -> Path:
    for rel, line in LAYOUT.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        value = drifted if (drifted is not None and rel == drifted) else "0.13.1"
        path.write_text(line.replace("0.13.1", value, 1) + "\n", encoding="utf-8")
    scripts = tmp_path / "scripts"
    scripts.mkdir(exist_ok=True)
    shutil.copy2(SCRIPT, scripts / "bump-version.py")
    return tmp_path / "scripts" / "bump-version.py"


def run(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        cwd=script.parent.parent,
    )


def test_agrees_with_itself_on_a_clean_tree(tmp_path):
    script = build_tree(tmp_path)
    result = run(script, "--check")
    assert result.returncode == 0, result.stdout + result.stderr


def test_hint_names_the_newer_version_not_the_string_max(tmp_path):
    # 0.9.0 > "0.13.1" under a plain sort; the hint must still say 0.13.1.
    script = build_tree(tmp_path, drifted="pyproject.toml")
    (tmp_path / "pyproject.toml").write_text('version = "0.9.0"\n', encoding="utf-8")

    result = run(script, "--check")

    assert result.returncode == 1
    assert "0.9.0" in result.stderr and "0.13.1" in result.stderr
    hint = [line for line in result.stderr.splitlines() if line.startswith("next:")]
    assert hint, result.stderr
    assert "bump-version.py 0.13.1" in hint[0], hint[0]
