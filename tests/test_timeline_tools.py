import json
from pathlib import Path

import pytest

from rein.media import MediaProbe
from rein.models import Project
from rein.session import EditSession
from rein.timeline_tools import ToolBox, openai_tools, tool_schemas

PROBES = {
    "a.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "b.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "m.wav": MediaProbe(duration=8.0, has_video=False, has_audio=True),
}


def fake_probe(path: Path) -> MediaProbe:
    return PROBES[Path(path).name]


def make_project() -> Project:
    return Project.model_validate(
        {
            "name": "tools test",
            "fps": 10,
            "width": 160,
            "height": 90,
            "media": [
                {"id": "a", "path": "a.mp4", "kind": "video"},
                {"id": "b", "path": "b.mp4", "kind": "video"},
                {"id": "m", "path": "m.wav", "kind": "audio"},
            ],
            "markers": [{"name": "mid", "at": "1s"}],
            "tracks": [
                {
                    "id": "v1",
                    "kind": "video",
                    "clips": [
                        {
                            "kind": "video",
                            "id": "c1",
                            "media": "a",
                            "source_out": "1s",
                            "timeline_start": "0s",
                        }
                    ],
                },
                {
                    "id": "a1",
                    "kind": "audio",
                    "clips": [
                        {
                            "kind": "audio",
                            "id": "m1",
                            "media": "m",
                            "source_out": "1s",
                            "timeline_start": "0s",
                            "gain_db": -18,
                        }
                    ],
                },
            ],
        }
    )


@pytest.fixture
def project_path(tmp_path):
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    path = tmp_path / "project.json"
    path.write_text(json.dumps(make_project().model_dump(mode="json"), indent=2))
    return path


@pytest.fixture
def toolbox(project_path):
    return ToolBox(
        project_path,
        EditSession(project_path, author="agent", probe_fn=fake_probe),
        probe_fn=fake_probe,
    )


def read(project_path: Path) -> dict:
    return json.loads(project_path.read_text())


def test_add_clip_generates_id_and_extends_timeline(toolbox, project_path):
    result = toolbox.call(
        "add_clip",
        {"track": "v1", "media": "b", "source_out": 0.5, "timeline_start": 1.0},
    )
    assert result["ok"], result
    clips = {c["id"]: c for t in result["timeline"]["tracks"] for c in t["clips"]}
    assert "c2" in clips
    assert clips["c2"]["start"] == 1.0
    assert clips["c2"]["end"] == 1.5
    assert result["timeline"]["duration"] == 1.5

    clip = read(project_path)["tracks"][0]["clips"][1]
    assert clip["source_out"] == "0.5s"
    assert clip["timeline_start"] == "1.0s"


def test_add_audio_clip_sets_gain_and_fades(toolbox, project_path):
    result = toolbox.call(
        "add_clip",
        {
            "track": "a1",
            "media": "m",
            "source_out": "2s",
            "timeline_start": "1s",
            "gain_db": -20,
            "fade_in": 0.5,
            "fade_out": 0.5,
        },
    )
    assert result["ok"], result
    audio = [
        c
        for t in read(project_path)["tracks"]
        if t["id"] == "a1"
        for c in t["clips"]
        if c["id"] == "c2"
    ][0]
    assert audio["kind"] == "audio"
    assert audio["gain_db"] == -20
    assert audio["fade_in"] == 0.5


def test_add_clip_unknown_media(toolbox):
    result = toolbox.call("add_clip", {"track": "v1", "media": "zzz"})
    assert not result["ok"]
    assert result["error"]["code"] == "NO_MEDIA"
    assert "a" in result["error"]["hint"]


def test_add_audio_clip_on_video_track_is_refused(toolbox):
    result = toolbox.call("add_clip", {"track": "v1", "media": "m"})
    assert not result["ok"]
    assert result["error"]["code"] == "TRACK_KIND_MISMATCH"


def test_trim_move_remove(toolbox, project_path):
    assert toolbox.call(
        "trim_clip", {"track": "v1", "clip_id": "c1", "source_out": "0.5s"}
    )["ok"]
    clip = read(project_path)["tracks"][0]["clips"][0]
    assert clip["source_out"] == "0.5s"

    assert toolbox.call(
        "move_clip", {"track": "v1", "clip_id": "c1", "timeline_start": "0.2s"}
    )["ok"]
    assert read(project_path)["tracks"][0]["clips"][0]["timeline_start"] == "0.2s"

    assert toolbox.call(
        "add_clip",
        {"track": "v1", "media": "b", "source_out": "0.5s", "timeline_start": "1s"},
    )["ok"]
    assert toolbox.call("remove_clip", {"track": "v1", "clip_id": "c1"})["ok"]
    assert [c["id"] for c in read(project_path)["tracks"][0]["clips"]] == ["c2"]


def test_trim_requires_a_bound(toolbox):
    result = toolbox.call("trim_clip", {"track": "v1", "clip_id": "c1"})
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"


def test_set_audio(toolbox, project_path):
    result = toolbox.call(
        "set_audio", {"track": "a1", "clip_id": "m1", "gain_db": -8, "fade_out": 1}
    )
    assert result["ok"], result
    clip = read(project_path)["tracks"][1]["clips"][0]
    assert clip["gain_db"] == -8
    assert clip["fade_out"] == 1.0


def test_markers_upsert_and_remove(toolbox, project_path):
    assert toolbox.call("set_marker", {"name": "hook", "at": "0.5s"})["ok"]
    assert read(project_path)["markers"] == [
        {"name": "mid", "at": "1s"},
        {"name": "hook", "at": "0.5s"},
    ]

    assert toolbox.call("set_marker", {"name": "hook", "at": "0.8s"})["ok"]
    markers = {m["name"]: m["at"] for m in read(project_path)["markers"]}
    assert markers == {"mid": "1s", "hook": "0.8s"}

    assert toolbox.call("remove_marker", {"name": "hook"})["ok"]
    assert [m["name"] for m in read(project_path)["markers"]] == ["mid"]


def test_remove_unknown_marker(toolbox):
    result = toolbox.call("remove_marker", {"name": "nope"})
    assert not result["ok"]
    assert result["error"]["code"] == "NO_MARKER"


def test_unknown_tool_lists_available(toolbox):
    result = toolbox.call("explode", {})
    assert not result["ok"]
    assert result["error"]["code"] == "UNKNOWN_TOOL"
    assert "add_clip" in result["available"]


def test_bad_arguments(toolbox):
    result = toolbox.call("move_clip", {"track": "v1"})
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"


def test_read_only_toolbox_refuses_edits(project_path):
    read_only = ToolBox(project_path, None, probe_fn=fake_probe)
    result = read_only.call("add_clip", {"track": "v1", "media": "a"})
    assert not result["ok"]
    assert result["error"]["code"] == "READ_ONLY"

    timeline = read_only.call("get_timeline")
    assert timeline["ok"]
    assert timeline["timeline"]["duration"] == 1.0
    assert timeline["timeline"]["markers"] == {"mid": 1.0}


def test_schemas_cover_handlers(toolbox):
    names = {schema["name"] for schema in tool_schemas(include_edits=True)}
    assert names == set(toolbox.handlers())
    assert {tool["function"]["name"] for tool in openai_tools()} == names | {"finish"}
    assert all(tool["type"] == "function" for tool in openai_tools())
