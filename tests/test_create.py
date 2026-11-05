"""The front door: creating a project and bringing footage into it."""

import json
from pathlib import Path

import pytest

from rein.create import (
    CreateError,
    add_files,
    create_project,
    first_cut_ops,
    occupied_tracks,
    plan_ingest,
    rebuild_first_cut,
    slug,
    unique_id,
)
from rein.media import MediaProbe
from rein.media import MediaError
from rein.project import load_project
from rein.session import EditSession, log_path, read_log
from rein.validator import validate


def fake_probe(path: Path) -> MediaProbe:
    """Video for pictures, audio for sound: enough to exercise the import."""
    if path.suffix.lower() in (".wav", ".mp3", ".m4a"):
        return MediaProbe(duration=8.0, has_video=False, has_audio=True)
    if path.suffix.lower() in (".mp4", ".mov"):
        return MediaProbe(duration=2.0, has_video=True, has_audio=True)
    raise MediaError(f"ffprobe failed for {path.name}: not media")


def touch(path: Path, body: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


def source_files(tmp_path: Path) -> tuple[Path, Path, Path]:
    incoming = tmp_path / "incoming"
    return (
        touch(incoming / "take-a.mp4"),
        touch(incoming / "take-b.mp4"),
        touch(incoming / "music.wav"),
    )


def make_project(tmp_path: Path, name: str = "film", **kwargs):
    a, b, m = source_files(tmp_path)
    return create_project(tmp_path / name, files=[a, b, m], probe_fn=fake_probe, **kwargs)


# -- ids -----------------------------------------------------------------


def test_slug_always_satisfies_the_schema():
    assert slug("Take A (final).MP4") == "take-a-final-mp4"
    assert slug("_private take") == "private-take"
    assert slug("日本語") == "media"
    assert slug("!!!-") == "media"
    # every generated id has to pass the project schema's id rule
    for raw in ("Take A", "_x", "!!!", "9 lives", "a" * 90):
        assert slug(raw)[0].isalnum()


def test_unique_id_counts_up():
    assert unique_id("take-a", set()) == "take-a"
    assert unique_id("take-a", {"take-a"}) == "take-a-2"
    assert unique_id("take-a", {"take-a", "take-a-2"}) == "take-a-3"


# -- creating ------------------------------------------------------------


def test_new_lays_every_file_end_to_end(tmp_path):
    path, summary = make_project(tmp_path)
    assert path == tmp_path / "film" / "project.json"
    assert path.exists()
    assert [item["kind"] for item in summary["media"]] == ["video", "video", "audio"]

    project = load_project(path)
    report = validate(project, path.parent, probe_fn=fake_probe)
    assert report.ok, [issue.message for issue in report.errors]

    # two 2s pictures butt-joined, and the music underneath
    clips = report.resolved.tracks["v1"]
    assert [clip.clip_id for clip in clips] == ["take-a", "take-b"]
    assert (clips[0].timeline_start, clips[0].timeline_end) == (0, 60)  # 30 fps
    assert (clips[1].timeline_start, clips[1].timeline_end) == (60, 120)
    assert report.resolved.tracks["a1"][0].gain_db == -18.0


def test_new_copies_media_into_the_project(tmp_path):
    path, summary = make_project(tmp_path)
    assert (path.parent / "assets" / "take-a.mp4").exists()
    assert (path.parent / "assets" / "music.wav").exists()
    assert [item["path"] for item in summary["media"]] == [
        "assets/take-a.mp4",
        "assets/take-b.mp4",
        "assets/music.wav",
    ]
    # the project is portable: nothing in it points at the incoming folder
    assert str(tmp_path / "incoming") not in path.read_text(encoding="utf-8")


def test_new_references_when_asked(tmp_path):
    a, _, _ = source_files(tmp_path)
    path, summary = create_project(
        tmp_path / "linked", files=[a], probe_fn=fake_probe, copy_files=False
    )
    assert not (path.parent / "assets").exists()
    assert summary["media"][0]["path"] == "../incoming/take-a.mp4"


def test_new_has_no_history_before_it_existed(tmp_path):
    path, _ = make_project(tmp_path)
    assert not log_path(path).exists()
    assert read_log(path) == []


def test_new_without_footage_is_an_empty_scaffold(tmp_path):
    path, summary = create_project(tmp_path / "empty", probe_fn=fake_probe)
    assert summary["media"] == [] and summary["ops"] == []
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["media"] == [] and doc["tracks"] == []


def test_new_refuses_to_clobber(tmp_path):
    make_project(tmp_path)
    with pytest.raises(CreateError) as caught:
        make_project(tmp_path)
    assert caught.value.code == "PROJECT_EXISTS"
    assert "--force" in caught.value.hint


def test_new_accepts_a_json_path(tmp_path):
    a, _, _ = source_files(tmp_path)
    path, _ = create_project(tmp_path / "one.json", files=[a], probe_fn=fake_probe)
    assert path == tmp_path / "one.json" and path.exists()


def test_audio_only_is_refused_before_anything_is_written(tmp_path):
    _, _, music = source_files(tmp_path)
    with pytest.raises(CreateError) as caught:
        create_project(tmp_path / "music-only", files=[music], probe_fn=fake_probe)
    assert caught.value.code == "NO_VIDEO_MEDIA"
    # nothing was copied and no half-made project was left behind
    assert not (tmp_path / "music-only" / "assets").exists()
    assert not (tmp_path / "music-only" / "project.json").exists()


def test_audio_only_is_allowed_without_a_first_cut(tmp_path):
    _, _, music = source_files(tmp_path)
    path, summary = create_project(
        tmp_path / "music-only", files=[music], probe_fn=fake_probe, first_cut=False
    )
    assert summary["ops"] == []
    assert load_project(path).media[0].kind == "audio"


def test_missing_and_unreadable_files(tmp_path):
    with pytest.raises(CreateError) as caught:
        create_project(tmp_path / "f", files=[tmp_path / "nope.mp4"], probe_fn=fake_probe)
    assert caught.value.code == "MEDIA_MISSING"

    with pytest.raises(CreateError) as caught:
        plan_ingest(
            [touch(tmp_path / "notes.txt")],
            tmp_path,
            set(),
            probe_fn=fake_probe,
        )
    assert caught.value.code == "MEDIA_UNREADABLE"

    folder = tmp_path / "holiday"
    folder.mkdir()
    with pytest.raises(CreateError) as caught:
        plan_ingest([folder], tmp_path, set(), probe_fn=fake_probe)
    assert caught.value.code == "MEDIA_NOT_A_FILE"


def test_two_files_with_the_same_name_both_survive(tmp_path):
    one = touch(tmp_path / "day1" / "take-a.mp4")
    two = touch(tmp_path / "day2" / "take-a.mp4")
    path, summary = create_project(tmp_path / "twins", files=[one, two], probe_fn=fake_probe)
    assert [item["id"] for item in summary["media"]] == ["take-a", "take-a-2"]
    assert (path.parent / "assets" / "take-a.mp4").exists()
    assert (path.parent / "assets" / "take-a-2.mp4").exists()
    assert validate(load_project(path), path.parent, probe_fn=fake_probe).ok


# -- adding to a live project --------------------------------------------


def test_add_logs_the_import_and_can_be_undone(tmp_path):
    path, _ = make_project(tmp_path)
    extra = touch(tmp_path / "incoming" / "take-c.mp4")

    result = add_files(path, [extra], session=EditSession(path, probe_fn=fake_probe))
    assert [item["id"] for item in result["added"]] == ["take-c"]
    assert result["added"][0]["clip_id"] == "take-c"
    assert result["added"][0]["steps"] == ["add_media", "add_clip"]

    # one file is one atomic edit: one record, one undo
    records = read_log(path)
    assert [record["op"] for record in records] == ["batch"]
    assert all(record["author"] == "human" for record in records)
    assert [step["op"] for step in records[0]["args"]["ops"]] == ["add_media", "add_clip"]

    session = EditSession(path, probe_fn=fake_probe)
    assert session.undo()["ok"]
    project = load_project(path)
    assert [item.id for item in project.media] == ["take-a", "take-b", "music"]
    report = validate(project, path.parent, probe_fn=fake_probe)
    assert [clip.clip_id for clip in report.resolved.tracks["v1"]] == ["take-a", "take-b"]

    # creation is not an edit: the scaffold and the cut made with it were never
    # logged, so the import is the only thing undo can reach
    exhausted = session.undo()
    assert exhausted["ok"] is False
    assert exhausted["error"]["code"] == "NOTHING_TO_UNDO"


def test_add_appends_after_what_is_already_there(tmp_path):
    path, _ = make_project(tmp_path)
    extra = touch(tmp_path / "incoming" / "take-c.mp4")
    add_files(path, [extra], session=EditSession(path, probe_fn=fake_probe))

    report = validate(load_project(path), path.parent, probe_fn=fake_probe)
    assert report.ok
    clips = report.resolved.tracks["v1"]
    assert [clip.clip_id for clip in clips] == ["take-a", "take-b", "take-c"]
    assert clips[2].timeline_start == clips[1].timeline_end


def test_add_without_placement_leaves_only_media(tmp_path):
    path, _ = make_project(tmp_path)
    extra = touch(tmp_path / "incoming" / "take-c.mp4")
    result = add_files(
        path, [extra], clip=False, session=EditSession(path, probe_fn=fake_probe)
    )
    assert result["added"][0]["clip_id"] is None
    assert result["added"][0]["steps"] == ["add_media"]
    assert [record["op"] for record in read_log(path)] == ["batch"]
    assert "take-c" in [item.id for item in load_project(path).media]


def test_add_creates_the_lane_a_project_has_not_got(tmp_path):
    a, _, _ = source_files(tmp_path)
    path, _ = create_project(tmp_path / "video-only", files=[a], probe_fn=fake_probe)
    assert [track.id for track in load_project(path).tracks] == ["v1"]

    music = touch(tmp_path / "incoming" / "bed.wav")
    result = add_files(path, [music], session=EditSession(path, probe_fn=fake_probe))
    assert result["added"][0]["track"] == "a1"
    assert result["added"][0]["steps"] == ["add_media", "add_track", "add_clip"]
    assert [track.id for track in load_project(path).tracks] == ["v1", "a1"]
    assert validate(load_project(path), path.parent, probe_fn=fake_probe).ok


def test_add_refuses_an_empty_list(tmp_path):
    path, _ = make_project(tmp_path)
    with pytest.raises(CreateError) as caught:
        add_files(path, [], session=EditSession(path, probe_fn=fake_probe))
    assert caught.value.code == "NO_FILES"


# -- the first cut on a live project -------------------------------------


def test_first_cut_is_one_undoable_edit(tmp_path):
    a, b, m = source_files(tmp_path)
    path, _ = create_project(
        tmp_path / "later", files=[a, b, m], probe_fn=fake_probe, first_cut=False
    )
    assert occupied_tracks(load_project(path).model_dump(mode="json")) == []

    # an empty project is not a valid project, so the whole cut has to land in
    # one edit: media imported but nothing placed fails NO_VIDEO_CLIPS
    session = EditSession(path, probe_fn=fake_probe)
    result = rebuild_first_cut(path, session=session)
    assert result["ok"], result.get("error")
    assert result["steps"] == ["add_track", "replace_clips", "add_track", "replace_clips"]
    assert result["clips"] == 3

    report = validate(load_project(path), path.parent, probe_fn=fake_probe)
    assert report.ok
    assert [clip.clip_id for clip in report.resolved.tracks["v1"]] == ["take-a", "take-b"]

    assert [record["op"] for record in read_log(path)] == ["batch"]
    assert session.undo()["ok"]
    assert load_project(path).tracks == []


def test_first_cut_plan_needs_video(tmp_path):
    _, _, music = source_files(tmp_path)
    doc = {
        "media": [{"id": "music", "path": "assets/music.wav", "kind": "audio"}],
        "tracks": [],
    }
    with pytest.raises(CreateError) as caught:
        first_cut_ops(doc, gain_db=-18.0)
    assert caught.value.code == "NO_VIDEO_MEDIA"
    assert "rein add" in caught.value.hint


def test_first_cut_reuses_the_lanes_it_finds(tmp_path):
    path, _ = make_project(tmp_path)
    doc = load_project(path).model_dump(mode="json")
    assert occupied_tracks(doc) == ["v1", "a1"]
    ops = first_cut_ops(doc)
    # both lanes exist, so the plan only replaces clips
    assert [op for op, _ in ops] == ["replace_clips", "replace_clips"]
    assert [args["track"] for _, args in ops] == ["v1", "a1"]


def test_first_cut_frees_the_ids_it_rewrites(tmp_path):
    """Laying the cut twice keeps `take-a`, not `take-a-2`."""
    path, _ = make_project(tmp_path)
    session = EditSession(path, probe_fn=fake_probe)
    assert rebuild_first_cut(path, session=session)["ok"]
    report = validate(load_project(path), path.parent, probe_fn=fake_probe)
    assert [clip.clip_id for clip in report.resolved.tracks["v1"]] == ["take-a", "take-b"]
    assert [clip.clip_id for clip in report.resolved.tracks["a1"]] == ["music"]


def test_a_clip_may_share_its_name_with_the_media(tmp_path):
    path, _ = make_project(tmp_path)
    extra = touch(tmp_path / "incoming" / "take-c.mp4")
    result = add_files(path, [extra], session=EditSession(path, probe_fn=fake_probe))
    item = result["added"][0]
    # the media is take-c, the asset on disk is take-c.mp4, and the clip on the
    # timeline is take-c: media ids and clip ids do not push each other along
    assert item["id"] == "take-c"
    assert item["path"] == "assets/take-c.mp4"
    assert item["clip_id"] == "take-c"
