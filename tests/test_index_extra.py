"""Transcription is the optional `index` extra, so its absence must be survivable.

`tests/test_index.py` is the real-Whisper gate and skips itself when the extra is
missing — which is exactly the install these tests are about. So they live apart
from it and stand in for the absent extra with ``sys.modules[...] = None``, the
one way to make ``import faster_whisper`` fail in a venv that has it.

The same ``sys.modules`` trick stands in for a model that will not load, so the
first-run failure paths are exercised without a network or a 460 MB download.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tomllib
import types
from pathlib import Path

import pytest

import rein
from rein import cli
from rein.indexer import IndexBuildError, _get_model, model_is_cached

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


def test_a_model_that_will_not_load_is_actionable(monkeypatch):
    # Offline, or with an empty cache, the first `rein index` fails deep inside
    # faster-whisper with a traceback that names no rein concept. It must come
    # back as a code plus a sentence instead.
    class Unavailable:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("Cannot find an appropriate cached snapshot folder")

    stub = types.ModuleType("faster_whisper")
    setattr(stub, "WhisperModel", Unavailable)
    monkeypatch.setitem(sys.modules, "faster_whisper", stub)
    monkeypatch.setattr("rein.indexer._MODEL_CACHE", {})

    with pytest.raises(IndexBuildError) as caught:
        _get_model()
    assert caught.value.code == "MODEL_UNAVAILABLE"
    assert "460 MB" in caught.value.hint
    assert "REIN_WHISPER_MODEL" in caught.value.hint


def test_the_cli_prints_the_model_code_not_a_traceback(monkeypatch, capsys):
    # What the user sees: the code and the hint, on stderr, exit 1.
    def boom(project, force=False, progress=None):
        raise IndexBuildError(
            "could not load the whisper model 'small.en': offline",
            code="MODEL_UNAVAILABLE",
            hint="check the network",
        )

    monkeypatch.setattr(cli, "index_project", boom)
    assert cli.cmd_index(argparse.Namespace(project="x.json", force=False)) == 1
    err = capsys.readouterr().err
    assert "index failed: MODEL_UNAVAILABLE:" in err
    assert "hint: check the network" in err


def test_a_first_index_can_tell_it_is_about_to_download(monkeypatch, tmp_path):
    # The 460 MB download prints nothing for minutes and reads as a hang; this is
    # the signal the CLI warns on. False when the hub has no matching snapshot...
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    monkeypatch.setenv("REIN_WHISPER_MODEL", "small.en")
    assert model_is_cached() is False
    # ...true once huggingface has stored it under its org--name directory.
    (tmp_path / "hf" / "hub" / "models--Systran--faster-whisper-small.en").mkdir(parents=True)
    assert model_is_cached() is True


def test_a_local_model_path_is_never_called_a_download(monkeypatch, tmp_path):
    local = tmp_path / "my-model"
    local.mkdir()
    monkeypatch.setenv("REIN_WHISPER_MODEL", str(local))
    assert model_is_cached() is True