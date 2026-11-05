import json
import subprocess
from pathlib import Path

import pytest

from rein import cli
from rein.graphics import (
    GraphicError,
    _render,
    materialize_graphics,
    sidecar_root,
)
from rein.compositions import (
    COMPOSITIONS,
    CompositionError,
    graphic_key,
    normalize_props,
    render_payload,
)
from rein.media import MediaProbe, probe
from rein.models import Project
from rein.preview import PreviewState
from rein.render import build_command, render
from rein.resolver import ResolveError, resolve
from rein.session import EditSession, read_log
from rein.timeline_tools import ToolBox, openai_tools, tool_schemas
from rein.validator import validate

PROBES = {
    "a.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "b.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "m.wav": MediaProbe(duration=8.0, has_video=False, has_audio=True),
}
PATHS = {name.rsplit(".", 1)[0]: Path("/media") / name for name in PROBES}
RESOLVE_PROBES = {name.rsplit(".", 1)[0]: info for name, info in PROBES.items()}


def fake_probe(path: Path) -> MediaProbe:
    return PROBES[Path(path).name]


def graphic_clip(**overrides) -> dict:
    clip = {
        "kind": "graphic",
        "id": "t1",
        "composition": "title",
        "props": {"text": "Hello"},
        "timeline_start": "0.5s",
        "duration": 2.0,
    }
    clip.update(overrides)
    return clip


def make_project(graphics: list[dict] | None = None) -> Project:
    tracks: list[dict] = [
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
        }
    ]
    if graphics is not None:
        tracks.append({"id": "g1", "kind": "graphics", "clips": graphics})
    tracks.append(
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
        }
    )
    return Project.model_validate(
        {
            "name": "graphics test",
            "fps": 10,
            "width": 160,
            "height": 90,
            "media": [
                {"id": "a", "path": "a.mp4", "kind": "video"},
                {"id": "b", "path": "b.mp4", "kind": "video"},
                {"id": "m", "path": "m.wav", "kind": "audio"},
            ],
            "tracks": tracks,
        }
    )


def write_project(tmp_path: Path, graphics: list[dict] | None = None) -> Path:
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    path = tmp_path / "project.json"
    path.write_text(
        json.dumps(make_project(graphics).model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def project_path(tmp_path):
    return write_project(tmp_path)


@pytest.fixture
def graphics_path(tmp_path):
    return write_project(tmp_path, [graphic_clip()])


@pytest.fixture
def session(project_path):
    return EditSession(project_path, author="agent", probe_fn=fake_probe)


@pytest.fixture
def graphics_session(graphics_path):
    return EditSession(graphics_path, author="agent", probe_fn=fake_probe)


@pytest.fixture
def toolbox(project_path):
    return ToolBox(
        project_path,
        EditSession(project_path, author="agent", probe_fn=fake_probe),
        probe_fn=fake_probe,
    )


@pytest.fixture
def graphics_toolbox(graphics_path):
    return ToolBox(
        graphics_path,
        EditSession(graphics_path, author="agent", probe_fn=fake_probe),
        probe_fn=fake_probe,
    )


# -- compositions -----------------------------------------------------------


def test_normalize_title_fills_defaults_and_trims_text():
    assert normalize_props(
        "title", {"text": "  One take  ", "accent": "#E8C37A"}
    ) == {"text": "One take", "subtitle": "", "accent": "#e8c37a"}


def test_normalize_lower_third_fills_defaults():
    assert normalize_props("lower-third", {"name": "Ada"}) == {
        "name": "Ada",
        "role": "",
        "accent": "#e8c37a",
        "side": "left",
    }


@pytest.mark.parametrize(
    ("composition", "props", "code", "fragment"),
    [
        ("nope", {"text": "x"}, "UNKNOWN_COMPOSITION", "built in"),
        ("title", {"text": "x", "txt": "x"}, "GRAPHIC_PROP", "unknown prop"),
        ("title", {}, "GRAPHIC_PROP", "needs text"),
        ("title", {"text": "   "}, "GRAPHIC_PROP", "must not be empty"),
        ("title", {"text": "x" * 121}, "GRAPHIC_PROP", "longer than 120"),
        ("title", {"text": "x", "accent": "red"}, "GRAPHIC_PROP", "#rrggbb"),
        ("lower-third", {"name": "Ada", "side": "centre"}, "GRAPHIC_PROP", "left, right"),
        ("title", ["text"], "GRAPHIC_PROP", "props must be an object"),
    ],
)
def test_bad_compositions_and_props_are_refused(composition, props, code, fragment):
    with pytest.raises(CompositionError) as info:
        normalize_props(composition, props)
    assert info.value.code == code
    assert fragment in info.value.message


def test_graphic_key_is_canonical():
    render_inputs = {"duration_frames": 20, "fps": 10, "width": 160, "height": 90}
    first = graphic_key(
        "title", {"text": "Hello", "accent": "#E8C37A"}, **render_inputs
    )
    second = graphic_key(
        "title", {"accent": "#e8c37a", "text": " Hello "}, **render_inputs
    )
    assert first == second
    assert len(first) == 64


def test_graphic_key_changes_with_every_render_input():
    base = {"duration_frames": 20, "fps": 10, "width": 160, "height": 90}
    key = graphic_key("title", {"text": "Hello"}, **base)
    for override in (
        {"duration_frames": 21},
        {"fps": 12},
        {"width": 320},
        {"height": 180},
    ):
        assert graphic_key("title", {"text": "Hello"}, **{**base, **override}) != key
    assert graphic_key("title", {"text": "Other"}, **base) != key
    assert graphic_key("lower-third", {"name": "Hello"}, **base) != key


def test_render_payload_carries_canonical_props():
    payload = render_payload(
        "title",
        {"text": "  Hi  "},
        duration_frames=15,
        fps=10,
        width=160,
        height=90,
    )
    assert payload == {
        "version": 1,
        "composition": "title",
        "durationInFrames": 15,
        "fps": 10,
        "width": 160,
        "height": 90,
        "props": {"text": "Hi", "subtitle": "", "accent": "#e8c37a"},
    }


# -- resolver and validator -------------------------------------------------


def test_resolver_gives_a_graphic_a_content_addressed_asset(tmp_path):
    timeline = resolve(
        make_project([graphic_clip()]), PATHS, RESOLVE_PROBES, base_dir=tmp_path
    )
    clip = timeline.tracks["g1"][0]
    key = graphic_key(
        "title", {"text": "Hello"}, duration_frames=20, fps=10, width=160, height=90
    )
    assert clip.kind == "graphic"
    assert (clip.timeline_start, clip.duration) == (5, 20)
    assert (clip.source_in, clip.source_out, clip.speed) == (0, 20, 1.0)
    assert clip.composition == "title"
    assert clip.props == {"text": "Hello"}
    assert clip.media_id == f"graphic:{key[:12]}"
    assert clip.media_path == tmp_path / ".rein" / "graphics" / f"{key}.webm"
    assert timeline.graphic_track_ids == ["g1"]
    assert timeline.duration == 25


def test_a_graphic_can_extend_the_timeline_past_the_bed(tmp_path):
    timeline = resolve(
        make_project([graphic_clip(timeline_start="1s", duration=4)]),
        PATHS,
        RESOLVE_PROBES,
        base_dir=tmp_path,
    )
    assert timeline.duration == 50
    assert timeline.tracks["g1"][0].timeline_end == 50


def test_resolver_refuses_unknown_composition(tmp_path):
    project = make_project([graphic_clip(composition="nope")])
    with pytest.raises(ResolveError) as info:
        resolve(project, PATHS, RESOLVE_PROBES, base_dir=tmp_path)
    assert info.value.code == "UNKNOWN_COMPOSITION"
    assert "built in" in info.value.message


def test_resolver_refuses_missing_required_props(tmp_path):
    project = make_project([graphic_clip(props={"subtitle": "x"})])
    with pytest.raises(ResolveError) as info:
        resolve(project, PATHS, RESOLVE_PROBES, base_dir=tmp_path)
    assert info.value.code == "GRAPHIC_PROP"
    assert "needs text" in info.value.message


def test_resolver_refuses_a_sub_frame_graphic(tmp_path):
    project = make_project([graphic_clip(duration=0.05)])
    with pytest.raises(ResolveError) as info:
        resolve(project, PATHS, RESOLVE_PROBES, base_dir=tmp_path)
    assert info.value.code == "ZERO_DURATION"
    assert "one timeline frame" in info.value.message


def test_validate_accepts_graphics(tmp_path):
    path = write_project(tmp_path, [graphic_clip()])
    report = validate(
        Project.model_validate(json.loads(path.read_text())),
        tmp_path,
        probe_fn=fake_probe,
    )
    assert report.ok, report.issues
    assert report.resolved is not None
    assert report.resolved.tracks["g1"][0].composition == "title"


def test_validate_reports_bad_graphic_props(tmp_path):
    path = write_project(tmp_path, [graphic_clip(props={"txt": "x"})])
    report = validate(
        Project.model_validate(json.loads(path.read_text())),
        tmp_path,
        probe_fn=fake_probe,
    )
    assert not report.ok
    assert report.errors[0].code == "GRAPHIC_PROP"
    assert report.errors[0].path == "tracks[g1].clips[t1]"


def test_validate_reports_a_graphic_on_a_video_track(tmp_path):
    project = make_project()
    data = project.model_dump(mode="json")
    data["tracks"][0]["clips"].append(graphic_clip())
    report = validate(Project.model_validate(data), tmp_path, probe_fn=fake_probe)
    assert not report.ok
    assert "TRACK_KIND_MISMATCH" in {issue.code for issue in report.errors}


def test_validate_reports_a_video_clip_on_the_graphics_lane(tmp_path):
    project = make_project()
    data = project.model_dump(mode="json")
    data["tracks"].insert(
        1,
        {
            "id": "g1",
            "kind": "graphics",
            "clips": [
                {
                    "kind": "video",
                    "id": "x1",
                    "media": "a",
                    "source_out": "1s",
                    "timeline_start": "0s",
                }
            ],
        },
    )
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    report = validate(Project.model_validate(data), tmp_path, probe_fn=fake_probe)
    assert not report.ok
    assert "TRACK_KIND_MISMATCH" in {issue.code for issue in report.errors}


def test_validate_allows_only_one_graphics_track(tmp_path):
    path = write_project(tmp_path, [graphic_clip()])
    data = json.loads(path.read_text())
    data["tracks"].insert(2, {"id": "g2", "kind": "graphics", "clips": []})
    report = validate(Project.model_validate(data), tmp_path, probe_fn=fake_probe)
    assert not report.ok
    assert "UNSUPPORTED_LAYOUT" in {issue.code for issue in report.errors}
    assert any("one graphics track" in issue.message for issue in report.errors)


# -- ops and undo -----------------------------------------------------------


def test_add_graphic_creates_the_lane_logs_and_undoes(session, project_path):
    result = session.apply(
        "add_graphic", {"track": "graphics", "clip": graphic_clip(id="g1")}
    )
    assert result["ok"], result
    assert result["seq"] == 1
    tracks = json.loads(project_path.read_text())["tracks"]
    assert [track["id"] for track in tracks] == ["v1", "graphics", "a1"]
    assert tracks[1]["kind"] == "graphics"
    assert tracks[1]["clips"][0]["composition"] == "title"

    entry = result["timeline"]["tracks"][1]["clips"][0]
    assert entry["media"] == "title"
    assert entry["props"] == {"text": "Hello"}
    assert (entry["start"], entry["end"], entry["duration"]) == (0.5, 2.5, 2.0)
    assert result["timeline"]["duration"] == 2.5

    record = read_log(project_path)[0]
    assert record["op"] == "add_graphic"
    assert record["inverse"] == {
        "op": "remove_clip",
        "args": {"track": "graphics", "clip_id": "g1"},
    }

    undo = session.undo()
    assert undo["ok"], undo
    lanes = [
        track
        for track in json.loads(project_path.read_text())["tracks"]
        if track["kind"] == "graphics"
    ]
    assert len(lanes) == 1
    assert lanes[0]["clips"] == []


def test_add_graphic_on_a_video_track_is_refused(session, project_path):
    before = project_path.read_text()
    result = session.apply(
        "add_graphic", {"track": "v1", "clip": graphic_clip(id="g1")}
    )
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"
    assert "graphics" in result["error"]["hint"]
    assert project_path.read_text() == before
    assert read_log(project_path) == []


def test_add_graphic_needs_a_graphic_clip(session, project_path):
    before = project_path.read_text()
    clip = {
        "kind": "video",
        "id": "x1",
        "media": "a",
        "source_out": "1s",
        "timeline_start": "0s",
    }
    result = session.apply("add_graphic", {"track": "graphics", "clip": clip})
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"
    assert project_path.read_text() == before
    assert read_log(project_path) == []


def test_duplicate_graphic_id_is_refused(graphics_session, graphics_path):
    before = graphics_path.read_text()
    result = graphics_session.apply(
        "add_graphic",
        {"track": "g1", "clip": graphic_clip(id="t1", props={"text": "Again"})},
    )
    assert not result["ok"]
    assert result["error"]["code"] == "DUP_CLIP_ID"
    assert graphics_path.read_text() == before


def test_set_graphic_replaces_props_and_duration_and_undoes(
    graphics_session, graphics_path
):
    result = graphics_session.apply(
        "set_graphic",
        {
            "track": "g1",
            "clip_id": "t1",
            "props": {"text": "Updated", "subtitle": "a note", "accent": "#112233"},
            "duration": 1.5,
        },
    )
    assert result["ok"], result
    clip = json.loads(graphics_path.read_text())["tracks"][1]["clips"][0]
    assert clip["props"] == {
        "text": "Updated",
        "subtitle": "a note",
        "accent": "#112233",
    }
    assert clip["duration"] == 1.5
    entry = result["timeline"]["tracks"][1]["clips"][0]
    assert (entry["start"], entry["end"]) == (0.5, 2.0)

    undo = graphics_session.undo()
    assert undo["ok"], undo
    clip = json.loads(graphics_path.read_text())["tracks"][1]["clips"][0]
    assert clip["props"] == {"text": "Hello"}
    assert clip["duration"] == 2.0


def test_set_graphic_refuses_unknown_props(graphics_session, graphics_path):
    before = graphics_path.read_text()
    result = graphics_session.apply(
        "set_graphic",
        {"track": "g1", "clip_id": "t1", "props": {"text": "x", "txt": "y"}},
    )
    assert not result["ok"]
    assert result["error"]["code"] == "GRAPHIC_PROP"
    assert graphics_path.read_text() == before
    assert read_log(graphics_path) == []


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("trim_clip", {"source_in": "0.2s"}),
        ("trim_head", {"source_in": "0.2s", "timeline_start": "0.6s"}),
        ("set_speed", {"speed": 2}),
    ],
)
def test_graphics_cannot_be_trimmed_or_speed_changed(
    graphics_session, graphics_path, op, args
):
    before = graphics_path.read_text()
    result = graphics_session.apply(op, {"track": "g1", "clip_id": "t1", **args})
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"
    assert "set_graphic duration" in result["error"]["hint"]
    assert graphics_path.read_text() == before
    assert read_log(graphics_path) == []


def test_set_layout_moves_a_graphic_and_undoes(graphics_session, graphics_path):
    result = graphics_session.apply(
        "set_layout",
        {
            "track": "g1",
            "clip_id": "t1",
            "x": 12,
            "y": 8,
            "scale": 0.5,
            "opacity": 0.7,
        },
    )
    assert result["ok"], result
    clip = json.loads(graphics_path.read_text())["tracks"][1]["clips"][0]
    assert (clip["x"], clip["y"], clip["scale"], clip["opacity"]) == (12, 8, 0.5, 0.7)
    entry = result["timeline"]["tracks"][1]["clips"][0]
    assert (entry["x"], entry["y"], entry["scale"], entry["opacity"]) == (
        12,
        8,
        0.5,
        0.7,
    )

    undo = graphics_session.undo()
    assert undo["ok"], undo
    clip = json.loads(graphics_path.read_text())["tracks"][1]["clips"][0]
    assert (clip["x"], clip["y"], clip["scale"], clip["opacity"]) == (0, 0, 1.0, 1.0)


def test_set_fade_works_on_a_graphic(graphics_session, graphics_path):
    result = graphics_session.apply(
        "set_fade",
        {"track": "g1", "clip_id": "t1", "fade_in": 0.2, "fade_out": 0.3},
    )
    assert result["ok"], result
    clip = json.loads(graphics_path.read_text())["tracks"][1]["clips"][0]
    assert (clip["fade_in"], clip["fade_out"]) == (0.2, 0.3)
    undo = graphics_session.undo()
    assert undo["ok"], undo
    clip = json.loads(graphics_path.read_text())["tracks"][1]["clips"][0]
    assert (clip["fade_in"], clip["fade_out"]) == (0.0, 0.0)


def test_move_clip_repositions_a_graphic(graphics_session, graphics_path):
    result = graphics_session.apply(
        "move_clip", {"track": "g1", "clip_id": "t1", "timeline_start": "1s"}
    )
    assert result["ok"], result
    entry = result["timeline"]["tracks"][1]["clips"][0]
    assert (entry["start"], entry["end"]) == (1.0, 3.0)
    assert result["timeline"]["duration"] == 3.0

    undo = graphics_session.undo()
    assert undo["ok"], undo
    entry = undo["timeline"]["tracks"][1]["clips"][0]
    assert (entry["start"], entry["end"]) == (0.5, 2.5)


# -- tools ------------------------------------------------------------------


def test_list_compositions_has_rules(toolbox):
    result = toolbox.call("list_compositions", {})
    assert result["ok"], result
    entries = {entry["id"]: entry for entry in result["compositions"]}
    assert list(entries) == list(COMPOSITIONS)
    assert entries["title"]["props"]["text"]["required"] is True
    assert entries["lower-third"]["props"]["side"]["values"] == ["left", "right"]


def test_add_graphic_canonicalizes_and_autopacks(toolbox, project_path):
    result = toolbox.call(
        "add_graphic",
        {
            "composition": "title",
            "props": {"text": "  One take  ", "accent": "#E8C37A"},
            "fade_in": 0.2,
            "x": 16,
            "opacity": 0.8,
            "duration": 2,
        },
    )
    assert result["ok"], result
    tracks = json.loads(project_path.read_text())["tracks"]
    assert [track["id"] for track in tracks] == ["v1", "graphics", "a1"]
    assert tracks[1]["kind"] == "graphics"
    clip = tracks[1]["clips"][0]
    assert clip["props"] == {
        "text": "One take",
        "subtitle": "",
        "accent": "#e8c37a",
    }
    assert (clip["fade_in"], clip["x"], clip["opacity"]) == (0.2, 16, 0.8)

    entry = result["timeline"]["tracks"][1]["clips"][0]
    assert entry["id"] == "c2"
    assert entry["media"] == "title"
    assert (entry["start"], entry["end"]) == (0.0, 2.0)
    assert read_log(project_path)[-1]["note"] == "add title graphic"

    again = toolbox.call(
        "add_graphic",
        {"composition": "lower-third", "props": {"name": "Ada"}, "duration": 1},
    )
    assert again["ok"], again
    lane = again["timeline"]["tracks"][1]["clips"]
    assert [(clip["id"], clip["start"], clip["end"]) for clip in lane] == [
        ("c2", 0.0, 2.0),
        ("c3", 2.0, 3.0),
    ]
    assert again["timeline"]["duration"] == 3.0


def test_add_graphic_refuses_bad_input(toolbox, project_path):
    before = project_path.read_text()
    cases = [
        ({"composition": "nope"}, "UNKNOWN_COMPOSITION"),
        ({"composition": "title", "props": {}}, "GRAPHIC_PROP"),
        ({"composition": "title", "props": {"text": "x"}, "duration": 0}, "BAD_ARGS"),
        ({"composition": "", "props": {}}, "BAD_ARGS"),
        ({"composition": "title", "props": ["text"]}, "GRAPHIC_PROP"),
    ]
    for args, code in cases:
        result = toolbox.call("add_graphic", args)
        assert not result["ok"], args
        assert result["error"]["code"] == code, args
    assert project_path.read_text() == before
    assert read_log(project_path) == []


def test_set_graphic_tool_edits_and_reports_errors(graphics_toolbox, graphics_path):
    result = graphics_toolbox.call(
        "set_graphic",
        {
            "track": "g1",
            "clip_id": "t1",
            "props": {"text": "Changed"},
            "duration": 1.0,
        },
    )
    assert result["ok"], result
    clip = json.loads(graphics_path.read_text())["tracks"][1]["clips"][0]
    assert clip["props"] == {"text": "Changed"}
    assert clip["duration"] == 1.0
    entry = result["timeline"]["tracks"][1]["clips"][0]
    assert (entry["start"], entry["end"]) == (0.5, 1.5)

    before = graphics_path.read_text()
    bad = graphics_toolbox.call(
        "set_graphic",
        {"track": "g1", "clip_id": "t1", "props": {"text": "x", "txt": "y"}},
    )
    assert not bad["ok"]
    assert bad["error"]["code"] == "GRAPHIC_PROP"
    wrong_kind = graphics_toolbox.call(
        "set_graphic", {"track": "v1", "clip_id": "c1", "composition": "title"}
    )
    assert not wrong_kind["ok"]
    assert wrong_kind["error"]["code"] == "BAD_ARGS"
    empty = graphics_toolbox.call("set_graphic", {"track": "g1", "clip_id": "t1"})
    assert not empty["ok"]
    assert empty["error"]["code"] == "BAD_ARGS"
    assert graphics_path.read_text() == before


def test_graphic_tools_are_advertised():
    read_only = {schema["name"] for schema in tool_schemas(include_edits=False)}
    assert "list_compositions" in read_only
    assert "add_graphic" not in read_only
    assert "set_graphic" not in read_only

    schemas = {schema["name"]: schema for schema in tool_schemas()}
    assert {"list_compositions", "add_graphic", "set_graphic"} <= set(schemas)
    assert schemas["add_graphic"]["parameters"]["required"] == ["composition"]
    assert schemas["set_graphic"]["parameters"]["required"] == ["track", "clip_id"]

    names = {entry["function"]["name"] for entry in openai_tools()}
    assert {"list_compositions", "add_graphic", "set_graphic"} <= names


# -- CLI --------------------------------------------------------------------


def _fake_cli_probes(monkeypatch):
    monkeypatch.setattr(
        cli,
        "EditSession",
        lambda *args, **kwargs: EditSession(*args, probe_fn=fake_probe, **kwargs),
    )


def test_cli_lists_compositions(project_path, monkeypatch, capsys):
    _fake_cli_probes(monkeypatch)
    assert cli.main(["graphic", str(project_path), "--list"]) == 0
    output = capsys.readouterr().out
    for fragment in ("title", "lower-third", "text", "side", "required"):
        assert fragment in output


def test_cli_adds_and_edits_a_graphic(project_path, monkeypatch, capsys):
    _fake_cli_probes(monkeypatch)
    code = cli.main(
        [
            "graphic",
            str(project_path),
            "--composition",
            "title",
            "--props",
            '{"text": "Hello"}',
            "--at",
            "0.5s",
            "--duration",
            "2",
            "--fade-in",
            "0.2",
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "graphics/c2: title" in output
    assert "0.500-2.500s" in output
    assert '"text": "Hello"' in output

    data = json.loads(project_path.read_text())
    lane = next(track for track in data["tracks"] if track["kind"] == "graphics")
    assert lane["id"] == "graphics"
    assert lane["clips"][0]["props"]["text"] == "Hello"
    assert lane["clips"][0]["props"]["subtitle"] == ""
    assert lane["clips"][0]["fade_in"] == 0.2

    code = cli.main(
        [
            "graphic",
            str(project_path),
            "--track",
            "graphics",
            "--clip",
            "c2",
            "--props",
            '{"text": "Again"}',
            "--duration",
            "1",
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "Again" in output
    assert "(1.000s)" in output

    assert (
        cli.main(
            [
                "graphic",
                str(project_path),
                "--composition",
                "title",
                "--props",
                '{"txt": "x"}',
            ]
        )
        == 1
    )
    assert "GRAPHIC_PROP" in capsys.readouterr().err


# -- preview ----------------------------------------------------------------


def test_preview_snapshot_exposes_compositions_and_graphics(tmp_path):
    path = write_project(tmp_path, [graphic_clip()])
    state = PreviewState(path, probe_fn=fake_probe)
    state._ensure_render = lambda signature: None
    snapshot = state.snapshot()
    assert snapshot["ok"]
    assert [entry["id"] for entry in snapshot["compositions"]] == [
        "title",
        "lower-third",
    ]
    assert snapshot["compositions"][0]["props"]["text"]["required"] is True

    lane = next(
        track for track in snapshot["timeline"]["tracks"] if track["kind"] == "graphics"
    )
    clip = lane["clips"][0]
    assert clip["media"] == "title"
    assert clip["props"] == {"text": "Hello"}
    assert (clip["start"], clip["end"], clip["duration"]) == (0.5, 2.5, 2.0)


# -- renderer ---------------------------------------------------------------


def ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args],
        check=True,
        capture_output=True,
    )


def rgb_frame(video: Path, at_s: float) -> bytes:
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            str(at_s),
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            "format=rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    return result.stdout


def center_pixel(frame: bytes) -> tuple[int, int, int]:
    offset = (45 * 160 + 80) * 3
    return tuple(frame[offset : offset + 3])


def test_render_composites_a_transparent_graphic(tmp_path, monkeypatch):
    asset = tmp_path / "base.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", "color=c=blue:s=160x90:r=10:d=1",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        str(asset),
    )
    project = Project.model_validate(
        {
            "name": "graphic render",
            "fps": 10,
            "width": 160,
            "height": 90,
            "media": [{"id": "a", "path": "base.mp4", "kind": "video"}],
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
                    "id": "g1",
                    "kind": "graphics",
                    "clips": [
                        {
                            "kind": "graphic",
                            "id": "t1",
                            "composition": "title",
                            "props": {"text": "Hello"},
                            "timeline_start": "0.2s",
                            "duration": 0.5,
                        }
                    ],
                },
            ],
        }
    )
    timeline = resolve(
        project,
        {"a": asset},
        {"a": probe(asset)},
        base_dir=tmp_path,
    )
    cache = timeline.tracks["g1"][0].media_path
    cache.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(
        "-f", "lavfi", "-i", "color=c=red@0.5:s=160x90:r=10:d=0.5,format=rgba",
        "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0",
        "-b:v", "0", "-crf", "32",
        str(cache),
    )

    command = build_command(timeline, tmp_path / "out.mp4")
    index = command.index(str(cache))
    assert command[index - 3 : index] == ["-c:v", "libvpx-vp9", "-i"]
    filters = command[command.index("-filter_complex") + 1]
    assert "format=rgba" in filters
    assert "colorchannelmixer=aa=1.000" in filters
    assert "enable='between(t,0.200000,0.700000)'" in filters

    # the cache is warm: the renderer must not need a Remotion install to run
    monkeypatch.setattr("rein.graphics._remotion", lambda root: root)
    output = render(timeline, tmp_path / "out.mp4")
    assert output.exists() and output.stat().st_size > 0
    info = probe(output)
    assert info.has_video and info.has_audio

    bed = center_pixel(rgb_frame(output, 0.1))
    over = center_pixel(rgb_frame(output, 0.4))
    assert bed != over
    red, _green, blue = over
    # red at half alpha over blue leaves both channels visible; an opaque or
    # missing overlay would show as one channel alone
    assert red > 40 and blue > 40


# --- where the sidecar is, and what a wheel install gets -------------------


def test_sidecar_root_finds_the_checkout(monkeypatch):
    """In this repo the sidecar is next to the source, package.json and all."""
    monkeypatch.delenv("REIN_GRAPHICS_DIR", raising=False)
    root = sidecar_root()
    assert (root / "package.json").exists()
    assert root.name == "graphics"


def test_sidecar_root_honours_the_override(tmp_path, monkeypatch):
    monkeypatch.setenv("REIN_GRAPHICS_DIR", str(tmp_path))
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    assert sidecar_root() == tmp_path.resolve()


def test_a_wheel_install_says_the_graphics_lane_is_not_in_it(monkeypatch):
    """What a wheel install would hit: no sidecar, and no npm hint about a path
    inside site-packages."""
    monkeypatch.delenv("REIN_GRAPHICS_DIR", raising=False)
    monkeypatch.setattr("rein.graphics.graphics_project", lambda: Path("/nowhere/graphics"))
    with pytest.raises(GraphicError) as caught:
        sidecar_root()
    assert "no graphics lane" in str(caught.value)
    hint = caught.value.hint
    assert "REIN_GRAPHICS_DIR" in hint          # where the fix lives
    assert "/nowhere/graphics" in hint          # and where it looked
    assert "cd /nowhere/graphics && npm install" not in hint


def test_a_wrong_override_is_named(tmp_path, monkeypatch):
    monkeypatch.setenv("REIN_GRAPHICS_DIR", str(tmp_path / "not-here"))
    with pytest.raises(GraphicError) as caught:
        sidecar_root()
    assert "REIN_GRAPHICS_DIR points at" in str(caught.value)
    assert "not-here" in str(caught.value)


def test_the_renderer_refuses_before_it_shells_out(tmp_path, monkeypatch):
    """A cold graphic and no sidecar: the refusal is about the install, and
    nothing is executed."""
    asset = tmp_path / "base.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", "color=c=blue:s=160x90:r=10:d=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(asset),
    )
    project = Project.model_validate(
        {
            "name": "cold graphic",
            "fps": 10,
            "width": 160,
            "height": 90,
            "media": [{"id": "a", "path": "base.mp4", "kind": "video"}],
            "tracks": [
                {
                    "id": "v1",
                    "kind": "video",
                    "clips": [
                        {"kind": "video", "id": "c1", "media": "a", "source_out": "1s", "timeline_start": "0s"}
                    ],
                },
                {
                    "id": "g1",
                    "kind": "graphics",
                    "clips": [
                        {
                            "kind": "graphic",
                            "id": "t1",
                            "composition": "title",
                            "props": {"text": "Hello"},
                            "timeline_start": "0.2s",
                            "duration": 0.5,
                        }
                    ],
                },
            ],
        }
    )
    timeline = resolve(project, {"a": asset}, {"a": probe(asset)}, base_dir=tmp_path)

    monkeypatch.delenv("REIN_GRAPHICS_DIR", raising=False)
    monkeypatch.setattr("rein.graphics.graphics_project", lambda: tmp_path / "no-sidecar")

    with pytest.raises(GraphicError) as caught:
        materialize_graphics(timeline)
    assert "no graphics lane" in str(caught.value)


def test_remotion_exiting_zero_without_a_file_says_why(tmp_path, monkeypatch):
    """Remotion exits 0 on a TypeError from its own option parsing. The output is
    captured, so the failure has to carry it — otherwise the user gets a mystery
    and no way to find out."""
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "node_modules" / ".bin").mkdir(parents=True)
    (tmp_path / "node_modules" / ".bin" / "remotion").write_text("#!/bin/sh", encoding="utf-8")

    class Done:
        returncode = 0
        stdout = "Rendered 60/60\nTypeError: The out name is wrong but --codec=vp9 was passed.\n"
        stderr = ""

    monkeypatch.setattr("rein.graphics.subprocess.run", lambda *a, **k: Done())
    monkeypatch.delenv("REIN_BROWSER", raising=False)
    monkeypatch.delenv("REIN_GRAPHICS_DIR", raising=False)

    payload = render_payload("title", {"text": "x"}, duration_frames=60, fps=30, width=640, height=360)
    with pytest.raises(GraphicError) as caught:
        _render(tmp_path, payload, "title", 60, tmp_path / "out.webm")
    message = str(caught.value)
    assert "exited 0 but wrote no file" in message
    assert "TypeError: The out name is wrong" in message  # the reason survives
    assert "REIN_BROWSER" in caught.value.hint


def test_a_remotion_failure_carries_its_output(tmp_path, monkeypatch):
    binary = tmp_path / "node_modules" / ".bin" / "remotion"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh", encoding="utf-8")

    class Done:
        returncode = 2
        stdout = ""
        stderr = "Error: could not find a browser\n"

    monkeypatch.setattr("rein.graphics.subprocess.run", lambda *a, **k: Done())
    payload = render_payload("title", {"text": "x"}, duration_frames=10, fps=30, width=640, height=360)
    with pytest.raises(GraphicError) as caught:
        _render(tmp_path, payload, "title", 10, tmp_path / "out.webm")
    assert "exit 2" in str(caught.value)
    assert "could not find a browser" in str(caught.value)


def test_render_shells_out_once_and_only_on_the_sidecar(tmp_path, monkeypatch):
    """The command rein builds is the one documented: vp9, yuva, webm out."""
    (tmp_path / "node_modules" / ".bin").mkdir(parents=True)
    binary = tmp_path / "node_modules" / ".bin" / "remotion"
    binary.write_text("#!/bin/sh", encoding="utf-8")
    seen: list[list[str]] = []
    output_path = tmp_path / "g.webm"

    class Done:
        returncode = 0
        stdout = ""
        stderr = ""

        def __init__(self) -> None:
            output_path.write_bytes(b"webm")

    def spy(command, **kwargs):
        seen.append(list(command))
        return Done()

    monkeypatch.setattr("rein.graphics.subprocess.run", spy)
    monkeypatch.delenv("REIN_BROWSER", raising=False)
    payload = render_payload("title", {"text": "x"}, duration_frames=60, fps=30, width=640, height=360)
    _render(tmp_path, payload, "title", 60, output_path)

    assert len(seen) == 1
    command = seen[0]
    assert command[0] == str(binary)
    assert command[1] == "render"
    assert command[3] == "ReinTitle"          # the Remotion composition id
    assert command[4] == str(output_path)
    assert "--codec=vp9" in command
    assert "--pixel-format=yuva420p" in command
    assert "--frames=0-59" in command


def test_a_relative_project_path_still_gives_absolute_media_paths(tmp_path, monkeypatch):
    """`rein render film/project.json` passes a relative base dir. A graphic's
    cache path then has to be absolute anyway: the sidecar runs with its own cwd,
    so a relative path wrote the file somewhere else and the render failed with
    "wrote no file" after a complete, successful encode."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "film" / "assets").mkdir(parents=True)
    (tmp_path / "film" / "assets" / "a.mp4").write_bytes(b"x")
    project = Project.model_validate(
        {
            "name": "relative",
            "fps": 30,
            "width": 640,
            "height": 360,
            "media": [{"id": "a", "path": "assets/a.mp4", "kind": "video"}],
            "tracks": [
                {
                    "id": "v1",
                    "kind": "video",
                    "clips": [{"kind": "video", "id": "c1", "media": "a", "source_out": "1s", "timeline_start": "0s"}],
                },
                {
                    "id": "g1",
                    "kind": "graphics",
                    "clips": [
                        {
                            "kind": "graphic",
                            "id": "t1",
                            "composition": "title",
                            "props": {"text": "x"},
                            "timeline_start": "0s",
                            "duration": 1,
                        }
                    ],
                },
            ],
        }
    )

    def fake_probe(path: Path) -> MediaProbe:
        return MediaProbe(duration=2.0, has_video=True, has_audio=True)

    report = validate(project, Path("film"), probe_fn=fake_probe)
    resolved = report.resolved

    video_path = resolved.tracks["v1"][0].media_path
    graphic_path = resolved.tracks["g1"][0].media_path
    assert video_path == (tmp_path / "film" / "assets" / "a.mp4")
    assert graphic_path.is_absolute()
    assert graphic_path.parent == tmp_path / "film" / ".rein" / "graphics"
