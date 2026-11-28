"""The command line itself: every verb is wired, and the ones that shell out run.

`rein demo` shipped broken for three releases — `_run` was called three times and
defined nowhere, so the verb raised NameError the moment anyone used it. No test
executed it, so nothing noticed until CI ran it. These tests exist so that a verb
nobody calls in anger is still called by something.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pytest

import rein.cli as cli
from rein.project import load_project


def parser() -> argparse.ArgumentParser:
    """The real parser, captured without running anything."""
    captured: dict = {}
    original = cli.argparse.ArgumentParser.parse_args

    def spy(self, *args, **kwargs):
        captured["parser"] = self
        return original(self, ["validate", "x.json"])

    cli.argparse.ArgumentParser.parse_args = spy
    try:
        cli.main([])
    finally:
        cli.argparse.ArgumentParser.parse_args = original
    return captured["parser"]


def subparsers(root: argparse.ArgumentParser) -> dict:
    for action in root._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    raise AssertionError("no subcommands on the parser")


def flags_of(sub: argparse.ArgumentParser) -> set[str]:
    return {option for action in sub._actions for option in action.option_strings}


def handler_of(sub: argparse.ArgumentParser):
    """`set_defaults(func=...)` lands in `_defaults`, not on the parser."""
    return sub._defaults.get("func")


def test_every_verb_is_wired_to_a_handler():
    verbs = subparsers(parser())
    assert len(verbs) >= 20
    unwired = sorted(name for name, sub in verbs.items() if handler_of(sub) is None)
    assert unwired == []


def test_the_front_door_verbs_are_there():
    verbs = subparsers(parser())
    assert {"new", "add", "first-cut", "doctor", "preview", "render", "index"} <= set(verbs)
    # the app is the surface, so the flag is about the older page, not the app
    preview = flags_of(verbs["preview"])
    assert "--classic" in preview and "--app" not in preview
    assert "--reference" in flags_of(verbs["new"])
    assert "--no-clip" in flags_of(verbs["add"])
    assert "--force" in flags_of(verbs["first-cut"])


def test_demo_asks_ffmpeg_for_its_assets_and_writes_the_project(tmp_path, monkeypatch):
    """The wiring, without ffmpeg: that wiring is what raised NameError.

    The bytes here are not media, so the project it writes does not validate and
    the verb exits 1 — which is beside the point. The real thing runs in CI's
    smoke step and by hand; this is the regression test for `_run` existing.
    """
    commands: list[list[str]] = []

    def fake_run(command: list[str]) -> None:
        commands.append(command)
        Path(command[-1]).write_bytes(b"not really media")

    monkeypatch.setattr(cli, "_run", fake_run)
    cli.cmd_demo(argparse.Namespace(dir=tmp_path / "demo"))

    assert [Path(command[-1]).name for command in commands] == [
        "clip_a.mp4",
        "clip_b.mp4",
        "music.wav",
    ]
    assert all(command[0] == "ffmpeg" for command in commands)

    project_path = tmp_path / "demo" / "project.json"
    assert project_path.exists()
    project = load_project(project_path)
    assert [track.id for track in project.tracks] == ["v1", "a1"]
    assert [clip.media for track in project.tracks for clip in track.clips] == ["a", "b", "music"]


def test_demo_reports_an_ffmpeg_failure(tmp_path, monkeypatch, capsys):
    def broken(command: list[str]) -> None:
        raise RuntimeError("ffmpeg is not on PATH")

    monkeypatch.setattr(cli, "_run", broken)
    assert cli.cmd_demo(argparse.Namespace(dir=tmp_path / "demo")) == 1
    assert "asset generation failed" in capsys.readouterr().err


def test_run_raises_with_the_stderr_tail(monkeypatch):
    class Done:
        returncode = 1
        stderr = "line one\nline two\n"

    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: Done())
    with pytest.raises(RuntimeError) as caught:
        cli._run(["ffmpeg", "-i", "x"])
    assert "ffmpeg failed (exit 1)" in str(caught.value)
    assert "line two" in str(caught.value)


def test_run_is_quiet_when_the_command_works(monkeypatch):
    class Done:
        returncode = 0
        stderr = ""

    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: Done())
    assert cli._run(["ffmpeg", "-version"]) is None


def test_doctor_survives_no_project_at_all(capsys):
    # whatever this machine has, doctor prints a row per tool and exits 0
    assert cli.cmd_doctor(argparse.Namespace(project=None)) == 0
    printed = capsys.readouterr().out
    for row in ("python", "ffmpeg", "ffprobe", "node", "chrome", "whisper", "agent key"):
        assert row in printed


def test_doctor_says_what_it_cannot_see(capsys, monkeypatch):
    # a wheel install has no Node sidecar: doctor must name that, not crash, and
    # not present it as merely unconfigured when it is not shipped at all
    monkeypatch.setattr(cli, "graphics_project", lambda: Path("/nonexistent/graphics"))
    assert cli.cmd_doctor(argparse.Namespace(project=None)) == 0
    printed = capsys.readouterr().out
    assert "sidecar" in printed
    assert "not shipped in the wheel" in printed
    assert "rein can index and render without: sidecar" in printed


def test_doctor_never_claims_render_works_without_ffmpeg(capsys, monkeypatch):
    # ffmpeg and ffprobe stop index and render; the summary must say so, not list
    # them among the things rein can do without
    real_which = cli.shutil.which
    monkeypatch.setattr(
        cli.shutil, "which",
        lambda name: None if name in ("ffmpeg", "ffprobe") else real_which(name),
    )
    assert cli.cmd_doctor(argparse.Namespace(project=None)) == 0
    printed = capsys.readouterr().out
    assert "needed to index or render: ffmpeg, ffprobe" in printed
    assert "render without: ffmpeg" not in printed


def test_doctor_reports_a_missing_whisper_library(capsys, monkeypatch):
    # faster-whisper is what `rein index` imports; a cached model without the
    # library still cannot index, and doctor must say exactly that
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    assert cli.cmd_doctor(argparse.Namespace(project=None)) == 0
    printed = capsys.readouterr().out
    assert "faster-whisper not installed" in printed
    assert "needed to index or render: whisper" in printed


def test_validate_and_inspect_from_the_cli(tmp_path, capsys):
    project_path = tmp_path / "project.json"
    project_path.write_text(
        json.dumps({"name": "x", "fps": 30, "width": 16, "height": 16, "tracks": []}),
        encoding="utf-8",
    )
    assert cli.cmd_validate(argparse.Namespace(project=str(project_path))) == 0
    assert "OK" in capsys.readouterr().out
    # no clips yet: the warning says so, and does not stop the project loading
    assert cli.cmd_inspect(argparse.Namespace(project=str(project_path))) == 0
    assert "x" in capsys.readouterr().out


def test_validate_reports_a_broken_project(tmp_path, capsys):
    project_path = tmp_path / "project.json"
    project_path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(cli.ProjectFileError):
        cli.cmd_validate(argparse.Namespace(project=str(project_path)))


def _one_clip_project(tmp_path: Path) -> Path:
    """A project that loads and resolves without ffmpeg, so a probe can be faked."""
    (tmp_path / "take.mp4").write_bytes(b"")
    project_path = tmp_path / "project.json"
    project_path.write_text(
        json.dumps(
            {
                "name": "x",
                "fps": 30,
                "width": 16,
                "height": 16,
                "media": [{"id": "a", "path": "take.mp4", "kind": "video"}],
                "tracks": [
                    {
                        "id": "v1",
                        "kind": "video",
                        "clips": [
                            {
                                "kind": "video",
                                "id": "c1",
                                "media": "a",
                                "source_in": "0s",
                                "source_out": "1s",
                                "timeline_start": "0s",
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return project_path


def test_a_missing_ffmpeg_is_a_named_first_run_failure(tmp_path, monkeypatch, capsys):
    # A machine without ffmpeg is the most common first run: every read of a
    # media file shells out to ffprobe. It used to raise the subprocess traceback
    # ("FileNotFoundError: [Errno 2] ... : 'ffprobe'"); it must name the tool.
    project = _one_clip_project(tmp_path)

    def no_ffprobe(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "ffprobe")

    monkeypatch.setattr("rein.media.subprocess.run", no_ffprobe)
    assert cli.main(["validate", str(project)]) == 1
    err = capsys.readouterr().err
    assert "TOOL_MISSING: ffprobe is not on PATH" in err
    assert "install ffmpeg" in err


def test_an_unrelated_missing_file_is_not_called_a_missing_tool(tmp_path, monkeypatch):
    # Only the tools rein shells out to are "missing"; a FileNotFoundError about
    # anything else must keep its traceback rather than be mislabelled.
    project = _one_clip_project(tmp_path)

    def other_missing(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "something-else")

    monkeypatch.setattr("rein.media.subprocess.run", other_missing)
    with pytest.raises(FileNotFoundError):
        cli.main(["validate", str(project)])


def test_a_path_that_is_not_a_project_says_so(tmp_path, capsys):
    # The other beginner favourite: a typo'd path. It printed a bare sentence
    # with no code and no next step.
    missing = tmp_path / "nope.json"
    assert cli.main(["validate", str(missing)]) == 2
    err = capsys.readouterr().err
    assert "NOT_A_PROJECT:" in err
    assert "rein new" in err
