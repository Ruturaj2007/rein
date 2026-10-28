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


def test_trim_head_moves_source_and_start_together(toolbox, project_path):
    result = toolbox.call(
        "trim_head",
        {"track": "v1", "clip_id": "c1", "source_in": "0.2s", "timeline_start": "0.2s"},
    )
    assert result["ok"], result
    clip = read(project_path)["tracks"][0]["clips"][0]
    assert clip["source_in"] == "0.2s"
    assert clip["timeline_start"] == "0.2s"
    resolved = result["timeline"]["tracks"][0]["clips"][0]
    assert resolved["start"] == 0.2
    assert resolved["end"] == 1.0


def test_trim_requires_a_bound(toolbox):
    result = toolbox.call("trim_clip", {"track": "v1", "clip_id": "c1"})
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"


def test_set_audio(toolbox, project_path):
    result = toolbox.call("set_audio", {"track": "a1", "clip_id": "m1", "gain_db": -8})
    assert result["ok"], result
    clip = read(project_path)["tracks"][1]["clips"][0]
    assert clip["gain_db"] == -8


def test_set_audio_rejects_fades(toolbox):
    result = toolbox.call("set_audio", {"track": "a1", "clip_id": "m1", "fade_out": 1})
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"


def test_set_fade_works_on_both_kinds(toolbox, project_path):
    assert toolbox.call(
        "set_fade", {"track": "v1", "clip_id": "c1", "fade_out": 0.5}
    )["ok"]
    assert toolbox.call(
        "set_fade", {"track": "a1", "clip_id": "m1", "fade_in": 0.5, "fade_out": 0.25}
    )["ok"]
    data = read(project_path)
    assert data["tracks"][0]["clips"][0]["fade_out"] == 0.5
    clip = data["tracks"][1]["clips"][0]
    assert (clip["fade_in"], clip["fade_out"]) == (0.5, 0.25)


def test_set_fade_needs_a_field(toolbox):
    result = toolbox.call("set_fade", {"track": "v1", "clip_id": "c1"})
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"


def test_negative_fade_is_refused(toolbox, project_path):
    result = toolbox.call("set_fade", {"track": "v1", "clip_id": "c1", "fade_in": -1})
    assert not result["ok"]
    assert result["error"]["code"] in {"BAD_ARGS", "SCHEMA"}
    assert read(project_path)["tracks"][0]["clips"][0].get("fade_in", 0) == 0


def _join_b(toolbox, start: float = 1.0) -> dict:
    result = toolbox.call(
        "add_clip",
        {
            "track": "v1",
            "media": "b",
            "source_in": 0.2,
            "source_out": 1.0,
            "timeline_start": start,
        },
    )
    assert result["ok"], result
    return result


def test_set_transition_blends_a_butt_join(toolbox, project_path):
    _join_b(toolbox)
    result = toolbox.call(
        "set_transition", {"track": "v1", "clip_id": "c2", "transition_in": 0.4}
    )
    assert result["ok"], result
    clip = read(project_path)["tracks"][0]["clips"][1]
    assert (clip["transition_in"], clip["transition_kind"]) == (0.4, "dissolve")
    snapshot = {
        c["id"]: c for t in result["timeline"]["tracks"] for c in t["clips"]
    }
    assert snapshot["c2"]["transition_in"] == 0.4
    assert snapshot["c2"]["transition_kind"] == "dissolve"
    # the blend sits on the cut; it does not stretch the timeline
    assert result["timeline"]["duration"] == 1.8


def test_set_transition_kind_and_clear(toolbox, project_path):
    _join_b(toolbox)
    assert toolbox.call(
        "set_transition", {"track": "v1", "clip_id": "c2", "transition_kind": "wipe"}
    )["ok"]
    clip = read(project_path)["tracks"][0]["clips"][1]
    assert clip["transition_kind"] == "wipe"

    assert toolbox.call(
        "set_transition", {"track": "v1", "clip_id": "c2", "transition_in": 0.4}
    )["ok"]
    result = toolbox.call(
        "set_transition", {"track": "v1", "clip_id": "c2", "transition_in": 0}
    )
    assert result["ok"], result
    assert read(project_path)["tracks"][0]["clips"][1]["transition_in"] == 0.0


def test_set_transition_refuses_a_gap(toolbox):
    _join_b(toolbox, start=1.5)
    result = toolbox.call(
        "set_transition", {"track": "v1", "clip_id": "c2", "transition_in": 0.4}
    )
    assert not result["ok"]
    assert result["error"]["code"] == "TRANSITION_NOT_JOINED"
    assert result["error"]["hint"]


def test_set_transition_arguments(toolbox, project_path):
    _join_b(toolbox)
    for args in (
        {"track": "v1", "clip_id": "c2"},
        {"track": "v1", "clip_id": "c2", "transition_kind": "starwipe"},
        {"track": "a1", "clip_id": "m1", "transition_in": 0.4},
    ):
        result = toolbox.call("set_transition", args)
        assert not result["ok"], args
        assert result["error"]["code"] == "BAD_ARGS"
    clip = read(project_path)["tracks"][0]["clips"][1]
    assert clip.get("transition_in", 0) == 0


def test_set_duck_needs_an_indexed_voice(toolbox, project_path):
    result = toolbox.call("set_duck", {"track": "a1", "clip_id": "m1", "duck_db": -12})
    assert not result["ok"]
    assert result["error"]["code"] == "NO_SPEECH_TO_DUCK"
    assert "rein index" in result["error"]["hint"]
    assert read(project_path)["tracks"][1]["clips"][0]["duck_db"] == 0.0


def test_set_duck_arguments(toolbox, project_path):
    assert toolbox.call("set_duck", {"track": "a1", "clip_id": "m1", "duck_pad": 0.5})["ok"]
    assert read(project_path)["tracks"][1]["clips"][0]["duck_pad"] == 0.5

    for args in (
        {"track": "a1", "clip_id": "m1"},
        {"track": "v1", "clip_id": "c1", "duck_db": -12},
        {"track": "a1", "clip_id": "m1", "duck_db": 3},
    ):
        result = toolbox.call("set_duck", args)
        assert not result["ok"], args
        assert result["error"]["code"] == "BAD_ARGS"


def test_add_clip_keeps_duck_on_audio_only(toolbox, project_path):
    result = toolbox.call(
        "add_clip",
        {"track": "a1", "media": "m", "source_out": "2s", "duck_db": -18, "duck_pad": 0.4},
    )
    assert result["ok"], result
    clip = read(project_path)["tracks"][1]["clips"][-1]
    assert (clip["duck_db"], clip["duck_pad"]) == (-18, 0.4)

    result = toolbox.call(
        "add_clip", {"track": "v1", "media": "a", "source_out": "1s", "duck_db": -18}
    )
    assert result["ok"], result
    assert "duck_db" not in read(project_path)["tracks"][0]["clips"][-1]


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


def test_comments_via_tools(toolbox):
    result = toolbox.call("add_comment", {"at": 0.25, "text": "cut tighter"})
    assert result["ok"], result
    notes = toolbox.call("get_comments")["comments"]
    assert [note["id"] for note in notes] == ["n1"]
    assert notes[0]["author"] == "agent"

    assert toolbox.call("resolve_comment", {"id": "n1"})["ok"]
    assert toolbox.call("get_comments")["comments"] == []
    assert len(toolbox.call("get_comments", {"include_resolved": True})["comments"]) == 1

    missing = toolbox.call("resolve_comment", {"id": "nope"})
    assert not missing["ok"]
    assert missing["error"]["code"] == "NO_COMMENT"


def test_read_only_toolbox_refuses_comment_edits(project_path):
    read_only = ToolBox(project_path, None, probe_fn=fake_probe)
    result = read_only.call("add_comment", {"at": 0.5, "text": "x"})
    assert not result["ok"]
    assert result["error"]["code"] == "READ_ONLY"
    assert read_only.call("get_comments")["ok"]


def test_schemas_cover_handlers(toolbox):
    names = {schema["name"] for schema in tool_schemas(include_edits=True)}
    assert names == set(toolbox.handlers())
    assert {tool["function"]["name"] for tool in openai_tools()} == names | {"finish"}
    assert all(tool["type"] == "function" for tool in openai_tools())


@pytest.fixture
def overlay_path(tmp_path):
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    data = make_project().model_dump(mode="json")
    data["tracks"].insert(1, {"id": "v2", "kind": "video", "clips": []})
    path = tmp_path / "project.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


@pytest.fixture
def overlay_toolbox(overlay_path):
    return ToolBox(
        overlay_path,
        EditSession(overlay_path, author="agent", probe_fn=fake_probe),
        probe_fn=fake_probe,
    )


def _overlay_clip(toolbox, **layout) -> dict:
    result = toolbox.call(
        "add_clip",
        {
            "track": "v2",
            "media": "b",
            "source_out": "0.5s",
            "timeline_start": "0.2s",
            **layout,
        },
    )
    assert result["ok"], result
    return result


def test_add_clip_places_an_overlay_with_layout(overlay_toolbox, overlay_path):
    result = _overlay_clip(
        overlay_toolbox, x=40, y=16, scale=0.5, opacity=0.75
    )
    clip = read(overlay_path)["tracks"][1]["clips"][0]
    assert (clip["x"], clip["y"]) == (40, 16)
    assert (clip["scale"], clip["opacity"]) == (0.5, 0.75)
    entry = result["timeline"]["tracks"][1]["clips"][0]
    assert (entry["x"], entry["y"], entry["scale"], entry["opacity"]) == (40, 16, 0.5, 0.75)


def test_add_clip_ignores_layout_for_audio(toolbox, project_path):
    result = toolbox.call(
        "add_clip",
        {"track": "a1", "media": "m", "source_out": "1s", "timeline_start": "1s", "x": 10},
    )
    assert result["ok"], result
    audio = read(project_path)["tracks"][1]["clips"][1]
    assert "x" not in audio


def test_set_layout_moves_and_fades_an_overlay(overlay_toolbox, overlay_path):
    _overlay_clip(overlay_toolbox)
    result = overlay_toolbox.call(
        "set_layout",
        {"track": "v2", "clip_id": "c2", "x": 24, "y": 8, "scale": 0.25, "opacity": 0.5},
    )
    assert result["ok"], result
    clip = read(overlay_path)["tracks"][1]["clips"][0]
    assert (clip["x"], clip["y"], clip["scale"], clip["opacity"]) == (24, 8, 0.25, 0.5)


def test_set_layout_arguments(overlay_toolbox, overlay_path):
    _overlay_clip(overlay_toolbox)

    result = overlay_toolbox.call("set_layout", {"track": "v2", "clip_id": "c2"})
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"

    result = overlay_toolbox.call(
        "set_layout", {"track": "v1", "clip_id": "c1", "x": 10}
    )
    assert not result["ok"]
    assert result["error"]["code"] == "LAYOUT_ON_BASE"

    for bad in ({"scale": 0}, {"scale": 5}, {"opacity": 2}, {"x": 1.5}):
        result = overlay_toolbox.call(
            "set_layout", {"track": "v2", "clip_id": "c2", **bad}
        )
        assert not result["ok"], bad
        assert result["error"]["code"] == "BAD_ARGS", bad
    clip = read(overlay_path)["tracks"][1]["clips"][0]
    assert clip.get("x", 0) == 0 and clip.get("scale", 1.0) == 1.0
