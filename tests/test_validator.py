from pathlib import Path

import pytest
from pydantic import ValidationError

from rein.media import MediaProbe
from rein.models import AudioClip, Project, Track, VideoClip
from rein.validator import validate

PROBES = {
    "a.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "b.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "m.wav": MediaProbe(duration=8.0, has_video=False, has_audio=True),
}


def fake_probe(path: Path) -> MediaProbe:
    return PROBES[path.name]


@pytest.fixture
def base_dir(tmp_path):
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    return tmp_path


def make_project() -> Project:
    return Project.model_validate(
        {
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
                            "timeline_start": "2s",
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
                            "timeline_start": "0s",
                            "gain_db": -18,
                        }
                    ],
                },
            ],
        }
    )


def test_valid_project(base_dir):
    report = validate(make_project(), base_dir, probe_fn=fake_probe)
    assert report.ok, [i.message for i in report.issues]
    assert report.resolved is not None
    assert report.resolved.duration == 30


def test_overlap_is_reported(base_dir):
    project = make_project()
    project.tracks[0].clips[1].timeline_start = "0.5s"
    report = validate(project, base_dir, probe_fn=fake_probe)
    assert not report.ok
    assert any(i.code == "TRACK_OVERLAP" for i in report.errors)
    overlap_issue = next(i for i in report.errors if i.code == "TRACK_OVERLAP")
    assert overlap_issue.hint


def test_missing_media(base_dir):
    project = make_project()
    project.media[0].path = "nope.mp4"
    report = validate(project, base_dir, probe_fn=fake_probe)
    assert any(i.code == "MEDIA_MISSING" for i in report.errors)


def test_unknown_media(base_dir):
    project = make_project()
    project.tracks[0].clips[0].media = "zzz"
    report = validate(project, base_dir, probe_fn=fake_probe)
    assert any(i.code == "UNKNOWN_MEDIA" for i in report.errors)


def test_two_video_tracks_rejected(base_dir):
    project = make_project()
    project.tracks.append(Track.model_validate({"id": "v2", "kind": "video", "clips": []}))
    report = validate(project, base_dir, probe_fn=fake_probe)
    assert any(i.code == "UNSUPPORTED_LAYOUT" for i in report.errors)


def test_duplicate_clip_ids(base_dir):
    project = make_project()
    project.tracks[0].clips[1].id = "c1"
    report = validate(project, base_dir, probe_fn=fake_probe)
    assert any(i.code == "DUP_CLIP_ID" for i in report.errors)


def test_track_kind_mismatch(base_dir):
    project = Project.model_validate(
        {
            "fps": 10,
            "width": 160,
            "height": 90,
            "media": [{"id": "a", "path": "a.mp4", "kind": "video"}],
            "tracks": [
                {
                    "id": "a1",
                    "kind": "audio",
                    "clips": [
                        {"kind": "video", "id": "c1", "media": "a", "timeline_start": "0s"}
                    ],
                }
            ],
        }
    )
    report = validate(project, base_dir, probe_fn=fake_probe)
    assert any(i.code == "TRACK_KIND_MISMATCH" for i in report.errors)


def test_anchor_errors_surface_as_issues(base_dir):
    project = make_project()
    project.tracks[0].clips[0].timeline_start = "marker:nope"
    report = validate(project, base_dir, probe_fn=fake_probe)
    assert any(i.code == "UNKNOWN_MARKER" for i in report.errors)


def test_fades_inside_the_clip_pass(base_dir):
    project = make_project()
    clip = project.tracks[0].clips[0]
    clip.fade_in, clip.fade_out = 0.4, 0.4
    report = validate(project, base_dir, probe_fn=fake_probe)
    assert report.ok, [i.message for i in report.issues]


def test_fades_longer_than_the_clip_are_reported(base_dir):
    project = make_project()
    clip = project.tracks[0].clips[0]
    clip.fade_in, clip.fade_out = 0.6, 0.6
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "FADE_TOO_LONG")
    assert issue.path == "tracks[v1].clips[c1]"
    assert issue.hint


def test_negative_fade_is_rejected_by_the_schema():
    clip = {**make_project().tracks[0].clips[0].model_dump(), "fade_in": -0.5}
    with pytest.raises(ValidationError):
        VideoClip.model_validate(clip)


def test_duck_bounds_are_enforced_by_the_schema():
    audio = {**make_project().tracks[1].clips[0].model_dump()}
    audio["duck_db"] = -18
    assert AudioClip.model_validate(audio).duck_db == -18

    for field, value in (("duck_db", -60), ("duck_db", 2), ("duck_pad", -0.1), ("duck_pad", 9)):
        bad = {**audio, field: value}
        with pytest.raises(ValidationError):
            AudioClip.model_validate(bad)


def test_duck_is_an_audio_concern():
    clip = {**make_project().tracks[0].clips[0].model_dump(), "duck_db": -12}
    with pytest.raises(ValidationError):
        VideoClip.model_validate(clip)
