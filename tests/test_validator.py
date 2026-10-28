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


def overlay_project() -> Project:
    project = make_project()
    project.tracks.append(
        Track.model_validate(
            {
                "id": "v2",
                "kind": "video",
                "clips": [
                    {
                        "kind": "video",
                        "id": "o1",
                        "media": "b",
                        "source_out": "1s",
                        "timeline_start": "0s",
                        "x": 24,
                        "y": 12,
                        "scale": 0.5,
                        "opacity": 0.8,
                    }
                ],
            }
        )
    )
    return project


def test_overlay_video_tracks_are_allowed(base_dir):
    report = validate(overlay_project(), base_dir, probe_fn=fake_probe)
    assert report.ok, [i.message for i in report.issues]
    resolved = report.resolved
    assert resolved.video_track_ids == ["v1", "v2"]
    overlay = resolved.tracks["v2"][0]
    assert (overlay.x, overlay.y) == (24, 12)
    assert overlay.scale == 0.5
    assert overlay.opacity == 0.8
    # an overlay shares time with the bed; that is the point of a layer
    assert overlay.timeline_start == 0 and overlay.duration == 10
    assert resolved.duration == 30


def test_a_later_video_track_cannot_overlap_itself(base_dir):
    project = overlay_project()
    overlay = next(track for track in project.tracks if track.id == "v2")
    second = overlay.clips[0].model_copy(update={"id": "o2", "timeline_start": "0.5s"})
    overlay.clips.append(second)
    report = validate(project, base_dir, probe_fn=fake_probe)
    assert any(i.code == "TRACK_OVERLAP" for i in report.errors)


def test_the_base_track_must_have_clips(base_dir):
    project = make_project()
    project.tracks.insert(
        0, Track.model_validate({"id": "v0", "kind": "video", "clips": []})
    )
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "BASE_TRACK_EMPTY")
    assert issue.path == "tracks[v0]"
    assert "base" in issue.message and issue.hint


def test_layout_on_the_base_track_is_refused(base_dir):
    project = make_project()
    project.tracks[0].clips[0].x = 40
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "LAYOUT_ON_BASE")
    assert issue.path == "tracks[v1].clips[c1]"
    assert "full-frame bed" in issue.message


def test_a_transition_on_an_overlay_is_refused(base_dir):
    project = overlay_project()
    next(track for track in project.tracks if track.id == "v2").clips[0].transition_in = 0.2
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "TRANSITION_ON_OVERLAY")
    assert issue.path == "tracks[v2].clips[o1]"


def test_layout_bounds_are_enforced_by_the_schema():
    base = make_project().tracks[0].clips[0].model_dump()
    assert VideoClip.model_validate({**base, "scale": 4, "x": -10}).x == -10
    for field, value in (("scale", 0), ("scale", 4.5), ("opacity", -0.1), ("opacity", 1.5)):
        with pytest.raises(ValidationError):
            VideoClip.model_validate({**base, field: value})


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


def transition_project() -> Project:
    """A butt-joined cut with half a blend of handle on both sides."""
    project = make_project()
    incoming = project.tracks[0].clips[1]
    incoming.timeline_start = "clip:c1.end"
    incoming.source_in = "0.2s"
    incoming.transition_in = 0.4
    return project


def test_a_centred_dissolve_on_a_butt_join_is_valid(base_dir):
    report = validate(transition_project(), base_dir, probe_fn=fake_probe)
    assert report.ok, [i.message for i in report.issues]
    assert report.resolved is not None
    incoming = report.resolved.tracks["v1"][1]
    assert incoming.transition_in == 4
    assert incoming.transition_kind == "dissolve"

    # the blend is centred on the cut; the timeline itself does not change
    plain = transition_project()
    plain.tracks[0].clips[1].transition_in = 0.0
    untouched = validate(plain, base_dir, probe_fn=fake_probe)
    assert report.resolved.duration == untouched.resolved.duration


def test_a_wipe_is_a_kind_not_a_duration(base_dir):
    project = transition_project()
    project.tracks[0].clips[1].transition_kind = "wipe"
    report = validate(project, base_dir, probe_fn=fake_probe)
    assert report.ok, [i.message for i in report.issues]
    assert report.resolved.tracks["v1"][1].transition_kind == "wipe"


def test_a_transition_needs_the_cut(base_dir):
    project = make_project()
    project.tracks[0].clips[1].transition_in = 0.4
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "TRANSITION_NOT_JOINED")
    assert issue.path == "tracks[v1].clips[c2]"
    assert "ends at" in issue.message and issue.hint


def test_a_transition_on_the_first_clip_is_refused(base_dir):
    project = make_project()
    project.tracks[0].clips[0].transition_in = 0.4
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "TRANSITION_NOT_JOINED")
    assert "starts the video track" in issue.message


def test_a_transition_longer_than_either_clip_is_refused(base_dir):
    project = transition_project()
    project.tracks[0].clips[1].transition_in = 1.2
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "TRANSITION_TOO_LONG")
    assert "no longer than either clip" in issue.hint


def test_a_transition_shorter_than_two_frames_is_refused(base_dir):
    project = transition_project()
    project.tracks[0].clips[1].transition_in = 0.05
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "TRANSITION_TOO_SHORT")
    assert "two frames" in issue.hint


def test_a_transition_needs_handle_after_the_outgoing_clip(base_dir):
    project = transition_project()
    project.tracks[0].clips[0].source_out = "2s"
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "TRANSITION_NO_HANDLE")
    assert "after" in issue.message and "trim the outgoing" in issue.hint


def test_a_transition_needs_handle_before_the_incoming_clip(base_dir):
    project = transition_project()
    project.tracks[0].clips[1].source_in = "0s"
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "TRANSITION_NO_HANDLE")
    assert "before" in issue.message and "trim the incoming" in issue.hint


def test_a_transition_and_a_fade_cannot_share_a_cut(base_dir):
    project = transition_project()
    project.tracks[0].clips[1].fade_in = 0.2
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "TRANSITION_FADE_CONFLICT")
    assert "'c2' fades in" in issue.message

    project = transition_project()
    project.tracks[0].clips[0].fade_out = 0.2
    report = validate(project, base_dir, probe_fn=fake_probe)
    issue = next(i for i in report.errors if i.code == "TRANSITION_FADE_CONFLICT")
    assert "'c1' fades out" in issue.message


def test_a_negative_transition_is_rejected_by_the_schema():
    clip = {**make_project().tracks[0].clips[0].model_dump(), "transition_in": -0.5}
    with pytest.raises(ValidationError):
        VideoClip.model_validate(clip)
