from pathlib import Path

import pytest

from rein.media import MediaProbe
from rein.models import Project
from rein.resolver import ResolveError, resolve

PATHS = {
    "a": Path("/tmp/a.mp4"),
    "b": Path("/tmp/b.mp4"),
    "music": Path("/tmp/music.wav"),
}
PROBES = {
    "a": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "b": MediaProbe(duration=2.0, has_video=True, has_audio=False),
    "music": MediaProbe(duration=8.0, has_video=False, has_audio=True),
}


def make_project() -> Project:
    return Project.model_validate(
        {
            "fps": 10,
            "width": 320,
            "height": 180,
            "media": [
                {"id": "a", "path": "a.mp4", "kind": "video"},
                {"id": "b", "path": "b.mp4", "kind": "video"},
                {"id": "music", "path": "music.wav", "kind": "audio"},
            ],
            "markers": [{"name": "drop", "at": "1s"}],
            "tracks": [
                {
                    "id": "v1",
                    "kind": "video",
                    "clips": [
                        {
                            "kind": "video",
                            "id": "c1",
                            "media": "a",
                            "source_out": "2s",
                            "timeline_start": "0s",
                        },
                        {
                            "kind": "video",
                            "id": "c2",
                            "media": "b",
                            "source_out": "1s",
                            "timeline_start": "auto",
                        },
                        {
                            "kind": "video",
                            "id": "c3",
                            "media": "a",
                            "source_in": "0s",
                            "source_out": "0.5s",
                            "timeline_start": "marker:drop+3s",
                        },
                    ],
                },
                {
                    "id": "a1",
                    "kind": "audio",
                    "clips": [
                        {"kind": "audio", "id": "m1", "media": "music", "timeline_start": "0s"}
                    ],
                },
            ],
        }
    )


def test_auto_markers_and_duration():
    timeline = resolve(make_project(), PATHS, PROBES)
    clips = {c.clip_id: c for c in timeline.tracks["v1"]}
    assert (clips["c1"].timeline_start, clips["c1"].duration) == (0, 20)
    assert (clips["c2"].timeline_start, clips["c2"].duration) == (20, 10)
    assert timeline.markers["drop"] == 10
    assert (clips["c3"].timeline_start, clips["c3"].duration) == (40, 5)
    assert timeline.duration == 45


def test_media_end_uses_media_duration():
    timeline = resolve(make_project(), PATHS, PROBES)
    music = timeline.tracks["a1"][0]
    assert music.duration == 80


def test_forward_clip_reference():
    project = Project.model_validate(
        {
            "fps": 10,
            "width": 320,
            "height": 180,
            "media": [{"id": "a", "path": "a.mp4", "kind": "video"}],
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
                            "timeline_start": "clip:c2.end",
                        },
                        {
                            "kind": "video",
                            "id": "c2",
                            "media": "a",
                            "source_out": "1s",
                            "timeline_start": "0s",
                        },
                    ],
                }
            ],
        }
    )
    timeline = resolve(project, {"a": PATHS["a"]}, {"a": PROBES["a"]})
    clips = {c.clip_id: c for c in timeline.tracks["v1"]}
    assert clips["c1"].timeline_start == 10
    assert clips["c2"].timeline_start == 0


def test_cycle_is_reported():
    project = Project.model_validate(
        {
            "fps": 10,
            "width": 320,
            "height": 180,
            "media": [{"id": "a", "path": "a.mp4", "kind": "video"}],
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
                            "timeline_start": "clip:c2.end",
                        },
                        {
                            "kind": "video",
                            "id": "c2",
                            "media": "a",
                            "source_out": "1s",
                            "timeline_start": "clip:c1.end",
                        },
                    ],
                }
            ],
        }
    )
    with pytest.raises(ResolveError) as info:
        resolve(project, {"a": PATHS["a"]}, {"a": PROBES["a"]})
    assert info.value.code == "UNRESOLVABLE_ANCHORS"


def test_source_out_of_bounds():
    project = make_project()
    project.tracks[0].clips[0].source_out = "3s"
    with pytest.raises(ResolveError) as info:
        resolve(project, PATHS, PROBES)
    assert info.value.code == "SOURCE_OUT_OF_BOUNDS"


def test_zero_duration():
    project = make_project()
    project.tracks[0].clips[0].source_out = "0s"
    with pytest.raises(ResolveError) as info:
        resolve(project, PATHS, PROBES)
    assert info.value.code == "ZERO_DURATION"


def test_unknown_marker():
    project = make_project()
    project.tracks[0].clips[0].timeline_start = "marker:nope"
    with pytest.raises(ResolveError) as info:
        resolve(project, PATHS, PROBES)
    assert info.value.code == "UNKNOWN_MARKER"
