"""Transcription is the optional `index` extra, so its absence must be survivable.

`tests/test_index.py` is the real-Whisper gate and skips itself when the extra is
missing — which is exactly the install these tests are about. So they live apart
from it and stand in for the absent extra with ``sys.modules[...] = None``, the
one way to make ``import faster_whisper`` fail in a venv that has it.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import rein
from rein import cli
from rein.indexer import IndexBuildError, _get_model

# Imported in a cold interpreter with the extra blocked: proving this in-process
# proves nothing, because by then every module may already be in sys.modules.
COLD_IMPORT = """
import importlib, pathlib, sys
sys.modules["faster_whisper"] = None
import rein
package = pathlib.Path(rein.__file__).parent
names = [f"rein.{p.stem}" for p in sorted(package.glob("*.py")) if p.stem != "__init__"]
for name in names:
    importlib.import_module(name)
print(len(names))
"""


def _without_extra(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "faster_whisper", None)


def _project(tmp_path: Path) -> Path:
    path = tmp_path / "project.json"
    path.write_text(
        json.dumps({"name": "x", "fps": 30, "width": 16, "height": 16, "tracks": []})
    )
    return path


def test_whisper_is_an_extra_and_not_a_dependency():
    # The packaging contract, not the message: a base wheel must not drag in
    # CTranslate2 and a 460 MB model for verbs that never transcribe.
    meta = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    assert not [dep for dep in meta["dependencies"] if "faster-whisper" in dep]
    assert any("faster-whisper" in dep for dep in meta["optional-dependencies"]["index"])


def test_every_module_imports_without_the_index_extra():
    done = subprocess.run(
        [sys.executable, "-c", COLD_IMPORT], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    assert int(done.stdout.strip().splitlines()[-1]) >= 15


def test_non_index_verbs_run_without_the_index_extra(tmp_path, monkeypatch, capsys):
    project = _project(tmp_path)
    _without_extra(monkeypatch)

    assert cli.cmd_doctor(argparse.Namespace(project=None)) == 0
    assert cli.cmd_validate(argparse.Namespace(project=str(project))) == 0
    assert cli.cmd_inspect(argparse.Namespace(project=str(project))) == 0
    assert cli.cmd_log(argparse.Namespace(project=str(project), limit=5)) == 0

    printed = capsys.readouterr().out
    assert "faster-whisper not installed (optional `index` extra)" in printed
    assert 'pip install "rein-video[index]"' in printed


def test_transcription_names_the_exact_install_line(monkeypatch):
    _without_extra(monkeypatch)
    with pytest.raises(IndexBuildError) as caught:
        _get_model()
    message = str(caught.value)
    assert 'pip install "rein-video[index]"' in message
    assert 'pip install -e ".[index]"' in message