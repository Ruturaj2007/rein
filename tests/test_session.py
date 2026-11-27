import json
from pathlib import Path

import pytest

from rein.media import MediaProbe
from rein.models import Project
from rein.session import EditSession, log_path, read_log
from rein.timecode import parse_seconds

PROBES = {
    "a.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "b.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "m.wav": MediaProbe(duration=8.0, has_video=False, has_audio=True),
}


def fake_probe(path: Path) -> MediaProbe:
    return PROBES[path.name]


def make_project() -> Project:
    return Project.model_validate(
        {
            "name": "edit test",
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
                        },
                        {
                            "kind": "video",
                            "id": "c2",
                            "media": "b",
                            "source_out": "1s",
                            "timeline_start": "1s",
                        },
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
    path.write_text(
        json.dumps(make_project().model_dump(mode="json"), indent=2), encoding="utf-8"
    )
    return path


@pytest.fixture
def session(project_path):
    return EditSession(project_path, author="agent", probe_fn=fake_probe)


NEW_CLIP = {
    "kind": "video",
    "id": "c3",
    "media": "a",
    "source_in": "0s",
    "source_out": "0.5s",
    "timeline_start": "2s",
}


def clip_ids(path: Path):
    data = json.loads(path.read_text())
    return [clip["id"] for track in data["tracks"] for clip in track["clips"]]


def test_add_clip_persists_and_logs(session, project_path):
    result = session.apply("add_clip", {"track": "v1", "clip": NEW_CLIP})
    assert result["ok"], result
    assert result["seq"] == 1
    assert result["timeline"]["duration"] == 2.5
    assert "c3" in clip_ids(project_path)

    records = read_log(project_path)
    assert len(records) == 1
    assert records[0]["op"] == "add_clip"
    assert records[0]["author"] == "agent"
    assert records[0]["inverse"] == {
        "op": "remove_clip",
        "args": {"track": "v1", "clip_id": "c3"},
    }


def test_add_clip_with_negative_index_appends(session, project_path):
    result = session.apply("add_clip", {"track": "v1", "clip": NEW_CLIP, "index": -1})
    assert result["ok"], result
    assert clip_ids(project_path)[:3] == ["c1", "c2", "c3"]


def test_invalid_edit_is_refused_and_nothing_is_written(session, project_path):
    before = project_path.read_text()
    clip = dict(NEW_CLIP, source_out="9s")
    result = session.apply("add_clip", {"track": "v1", "clip": clip})
    assert not result["ok"]
    assert result["error"]["code"] == "SOURCE_OUT_OF_BOUNDS"
    assert result["errors"]
    assert project_path.read_text() == before
    assert read_log(project_path) == []


def test_undo_restores_previous_state(session, project_path):
    session.apply("remove_clip", {"track": "v1", "clip_id": "c1"})
    assert clip_ids(project_path) == ["c2", "m1"]

    result = session.undo(author="human")
    assert result["ok"], result
    assert clip_ids(project_path) == ["c1", "c2", "m1"]
    records = read_log(project_path)
    assert [r["op"] for r in records] == ["remove_clip", "add_clip"]
    assert records[-1]["author"] == "human"


def test_undo_with_empty_log(session):
    result = session.undo()
    assert not result["ok"]
    assert result["error"]["code"] == "NOTHING_TO_UNDO"


def test_set_audio_and_undo(session, project_path):
    result = session.apply("set_audio", {"track": "a1", "clip_id": "m1", "gain_db": -6})
    assert result["ok"]
    data = json.loads(project_path.read_text())
    assert data["tracks"][1]["clips"][0]["gain_db"] == -6

    session.undo()
    data = json.loads(project_path.read_text())
    assert data["tracks"][1]["clips"][0]["gain_db"] == -18


def test_set_fade_and_undo(session, project_path):
    result = session.apply(
        "set_fade", {"track": "v1", "clip_id": "c1", "fade_in": 0.25, "fade_out": 0.5}
    )
    assert result["ok"], result
    clip = json.loads(project_path.read_text())["tracks"][0]["clips"][0]
    assert (clip["fade_in"], clip["fade_out"]) == (0.25, 0.5)

    result = session.undo()
    assert result["ok"], result
    clip = json.loads(project_path.read_text())["tracks"][0]["clips"][0]
    assert (clip["fade_in"], clip["fade_out"]) == (0.0, 0.0)


def test_set_transition_and_undo(tmp_path):
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    data = make_project().model_dump(mode="json")
    data["tracks"][0]["clips"][1]["source_in"] = "0.2s"
    path = tmp_path / "project.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    session = EditSession(path, author="agent", probe_fn=fake_probe)

    result = session.apply(
        "set_transition",
        {"track": "v1", "clip_id": "c2", "transition_in": 0.4, "transition_kind": "wipe"},
    )
    assert result["ok"], result
    clip = json.loads(path.read_text())["tracks"][0]["clips"][1]
    assert (clip["transition_in"], clip["transition_kind"]) == (0.4, "wipe")

    result = session.undo()
    assert result["ok"], result
    clip = json.loads(path.read_text())["tracks"][0]["clips"][1]
    assert (clip["transition_in"], clip["transition_kind"]) == (0.0, "dissolve")


def test_a_transition_without_a_head_handle_is_refused(session, project_path):
    before = project_path.read_text()
    result = session.apply(
        "set_transition", {"track": "v1", "clip_id": "c2", "transition_in": 0.4}
    )
    assert not result["ok"]
    # c2 starts at 1s against c1's end, but it has no media before its in point
    assert result["error"]["code"] == "TRANSITION_NO_HANDLE"
    assert project_path.read_text() == before
    assert read_log(project_path) == []


def test_set_layout_moves_an_overlay_and_undoes(tmp_path):
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    data = make_project().model_dump(mode="json")
    data["tracks"].insert(
        1,
        {
            "id": "v2",
            "kind": "video",
            "clips": [
                {
                    "kind": "video",
                    "id": "o1",
                    "media": "b",
                    "source_out": "1s",
                    "timeline_start": "0.2s",
                }
            ],
        },
    )
    path = tmp_path / "project.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    session = EditSession(path, author="agent", probe_fn=fake_probe)

    result = session.apply(
        "set_layout",
        {"track": "v2", "clip_id": "o1", "x": 32, "y": 18, "scale": 0.5, "opacity": 0.6},
    )
    assert result["ok"], result
    clip = json.loads(path.read_text())["tracks"][1]["clips"][0]
    assert (clip["x"], clip["y"], clip["scale"], clip["opacity"]) == (32, 18, 0.5, 0.6)
    entry = result["timeline"]["tracks"][1]["clips"][0]
    assert (entry["x"], entry["y"], entry["scale"], entry["opacity"]) == (32, 18, 0.5, 0.6)

    result = session.undo()
    assert result["ok"], result
    clip = json.loads(path.read_text())["tracks"][1]["clips"][0]
    assert (clip["x"], clip["y"], clip["scale"], clip["opacity"]) == (0, 0, 1.0, 1.0)


def test_set_layout_on_the_bed_is_refused(session, project_path):
    before = project_path.read_text()
    result = session.apply("set_layout", {"track": "v1", "clip_id": "c1", "x": 40})
    assert not result["ok"]
    assert result["error"]["code"] == "LAYOUT_ON_BASE"
    assert project_path.read_text() == before
    assert read_log(project_path) == []


def test_set_duck_and_undo(session, project_path):
    result = session.apply(
        "set_duck", {"track": "a1", "clip_id": "m1", "duck_db": -12, "duck_pad": 0.4}
    )
    assert result["ok"], result
    clip = json.loads(project_path.read_text())["tracks"][1]["clips"][0]
    assert (clip["duck_db"], clip["duck_pad"]) == (-12, 0.4)

    result = session.apply("set_duck", {"track": "v1", "clip_id": "c1", "duck_db": -12})
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"

    result = session.undo()
    assert result["ok"], result
    clip = json.loads(project_path.read_text())["tracks"][1]["clips"][0]
    assert (clip["duck_db"], clip["duck_pad"]) == (0.0, 0.25)


def test_trim_head_moves_start_and_in_point_together(session, project_path):
    result = session.apply(
        "trim_head",
        {
            "track": "v1",
            "clip_id": "c2",
            "source_in": "0.2s",
            "timeline_start": "1.2s",
        },
    )
    assert result["ok"], result
    data = json.loads(project_path.read_text())
    clip = data["tracks"][0]["clips"][1]
    assert clip["source_in"] == "0.2s"
    assert clip["timeline_start"] == "1.2s"
    assert result["timeline"]["tracks"][0]["clips"][1]["start"] == 1.2

    session.undo()
    data = json.loads(project_path.read_text())
    clip = data["tracks"][0]["clips"][1]
    assert clip.get("source_in", "media.start") == "media.start"
    assert clip["timeline_start"] == "1s"


def test_set_speed_changes_timeline_duration_and_undoes(session, project_path):
    assert session.timeline()["timeline"]["tracks"][0]["clips"][1]["end"] == 2.0
    result = session.apply("set_speed", {"track": "v1", "clip_id": "c2", "speed": 2})
    assert result["ok"], result
    clip = result["timeline"]["tracks"][0]["clips"][1]
    assert clip["speed"] == 2
    assert clip["end"] == 1.5
    assert json.loads(project_path.read_text())["tracks"][0]["clips"][1]["speed"] == 2

    result = session.undo()
    assert result["ok"], result
    assert result["timeline"]["tracks"][0]["clips"][1]["end"] == 2.0
    assert json.loads(project_path.read_text())["tracks"][0]["clips"][1]["speed"] == 1


def test_overlap_is_refused(session):
    result = session.apply(
        "move_clip", {"track": "v1", "clip_id": "c2", "timeline_start": "0.5s"}
    )
    assert not result["ok"]
    assert result["error"]["code"] == "TRACK_OVERLAP"


def test_declined_edit_is_not_applied(project_path):
    declined = EditSession(
        project_path,
        author="agent",
        probe_fn=fake_probe,
        approve=lambda op, args: False,
    )
    before = project_path.read_text()
    result = declined.apply("add_clip", {"track": "v1", "clip": NEW_CLIP})
    assert not result["ok"]
    assert result["error"]["code"] == "DECLINED"
    assert project_path.read_text() == before
    assert read_log(project_path) == []


def test_unknown_clip_is_refused_with_hint(session):
    result = session.apply(
        "move_clip", {"track": "v1", "clip_id": "nope", "timeline_start": "0s"}
    )
    assert not result["ok"]
    assert result["error"]["code"] == "NO_CLIP"
    assert result["error"]["hint"]


def test_sessions_see_each_others_edits(project_path):
    first = EditSession(project_path, author="human", probe_fn=fake_probe)
    second = EditSession(project_path, author="agent", probe_fn=fake_probe)
    assert first.apply("add_clip", {"track": "v1", "clip": NEW_CLIP})["ok"]
    assert second.apply("move_clip", {"track": "v1", "clip_id": "c3", "timeline_start": "3s"})["ok"]

    records = read_log(project_path)
    assert len(records) == 2
    timeline = second.timeline()
    assert timeline["ok"]
    c3 = next(
        clip
        for track in timeline["timeline"]["tracks"]
        for clip in track["clips"]
        if clip["id"] == "c3"
    )
    assert c3["start"] == 3.0
    assert parse_seconds("3s") == c3["start"]


def test_concurrent_sessions_do_not_reuse_sequence_numbers(project_path):
    from concurrent.futures import ThreadPoolExecutor

    def add(index: int) -> dict:
        session = EditSession(project_path, author="human", probe_fn=fake_probe)
        clip = {
            "kind": "video",
            "id": f"x{index}",
            "media": "a",
            "source_out": "0.2s",
            "timeline_start": f"{2 + index * 0.2}s",
        }
        return session.apply("add_clip", {"track": "v1", "clip": clip})

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(add, range(8)))

    assert all(result["ok"] for result in results), results
    records = read_log(project_path)
    assert len(records) == 8
    assert sorted(record["seq"] for record in records) == list(range(1, 9))
    ids = clip_ids(project_path)
    assert len(set(ids)) == len(ids) == 11  # c1, c2, m1 + eight new clips


def test_log_path_lives_under_rein_dir(project_path, tmp_path):
    assert log_path(project_path) == tmp_path / ".rein" / "ops.jsonl"


def test_a_note_describes_the_edit_and_survives_undo(session, project_path):
    clip = dict(NEW_CLIP, id="c4", timeline_start="2s")
    result = session.apply(
        "add_clip", {"track": "v1", "clip": clip}, note="added the outro"
    )
    assert result["ok"], result
    assert read_log(project_path)[-1]["note"] == "added the outro"

    assert session.undo()["ok"]
    assert read_log(project_path)[-1]["note"] == "undid added the outro"


def test_ops_without_a_note_stay_quiet(session, project_path):
    assert session.apply("set_speed", {"track": "v1", "clip_id": "c1", "speed": 2})["ok"]
    assert "note" not in read_log(project_path)[-1]
