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


def test_log_path_lives_under_rein_dir(project_path, tmp_path):
    assert log_path(project_path) == tmp_path / ".rein" / "ops.jsonl"
