"""`rein look`: the sampling plan, the span finder and the loudness parse.

The frame scan and the contact sheet itself shell out to ffmpeg, so they are
checked by running the command on generated footage, not here. What is tested
here is every decision this module makes about what it saw.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rein.look import (
    BLACK_LUMA,
    FROZEN_MAD,
    WHITE_LUMA,
    FrameStat,
    LookError,
    find_spans,
    parse_loudnorm,
    frame_step,
    plan_sheet,
    sample_frames,
)
from rein.models import Project
from rein.media import MediaProbe
from rein.validator import validate

FPS = 10

PROJECT = {
    "name": "look-test",
    "fps": FPS,
    "width": 320,
    "height": 180,
    "media": [
        {"id": "a", "path": "a.mp4", "kind": "video"},
        {"id": "b", "path": "b.mp4", "kind": "video"},
        {"id": "m", "path": "m.wav", "kind": "audio"},
    ],
    "tracks": [
        {
            "id": "v1",
            "kind": "video",
            "clips": [
                {
                    "kind": "video",
                    "id": "c1",
                    "media": "a",
                    "source_in": "1s",
                    "source_out": "3s",
                    "timeline_start": "0s",
                },
                {
                    "kind": "video",
                    "id": "c2",
                    "media": "b",
                    "source_out": "2s",
                    "timeline_start": "3s",
                },
            ],
        },
        {
            "id": "a1",
            "kind": "audio",
            "clips": [
                {"kind": "audio", "id": "m1", "media": "m", "timeline_start": "0s"}
            ],
        },
    ],
}


def fake_probe(path: Path) -> MediaProbe:
    return MediaProbe(
        duration=10.0,
        has_video=path.suffix in (".mp4", ".mov"),
        has_audio=True,
        width=320,
        height=180,
        fps=float(FPS),
    )


def resolve(project: dict, tmp_path: Path):
    # the validator checks that every media file is on disk before it probes it,
    # so the fake corpus needs files even though nothing reads them
    for media in project.get("media", []):
        path = tmp_path / media["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
    report = validate(Project(**project), tmp_path, probe_fn=fake_probe)
    assert report.ok, [i.code for i in report.errors]
    assert report.resolved is not None
    return report.resolved


# ------------------------------------------------------------------ sampling


def test_sample_frames_are_evenly_spaced_and_inside_the_film():
    frames = sample_frames(300, 12)
    assert len(frames) == 12
    assert frames == sorted(frames)
    assert all(0 <= frame < 300 for frame in frames)
    gaps = [b - a for a, b in zip(frames, frames[1:])]
    assert max(gaps) - min(gaps) <= 1


def test_sample_frames_never_return_the_frame_past_the_end():
    # one frame long: the only sample is frame 0, never the film's duration
    assert sample_frames(1, 4) == [0, 0, 0, 0]


def test_sample_frames_of_nothing():
    assert sample_frames(0, 12) == []
    assert sample_frames(100, 0) == []


# ------------------------------------------------------------------ the plan


def test_plan_maps_a_timeline_frame_to_its_source_seconds(tmp_path):
    timeline = resolve(PROJECT, tmp_path)
    step = frame_step(timeline, 12)
    assert step.clip is not None and step.clip.clip_id == "c1"
    # c1 starts at source 1.0s; 12 frames at 10fps into it is 1.2s more
    assert step.source_seconds == pytest.approx(2.2)
    # and the sheet's frames come from the even sampling of the film
    steps = plan_sheet(timeline, 4)
    assert [step.frame for step in steps] == sample_frames(timeline.duration, 4)
    assert all(step.clip is not None for step in steps)


def test_plan_takes_speed_into_account(tmp_path):
    project = json.loads(json.dumps(PROJECT))
    project["tracks"][0]["clips"][0]["speed"] = 2.0
    project["tracks"][0]["clips"][0]["source_out"] = "9s"
    # the clip is now 4s long, so the second one starts after it
    project["tracks"][0]["clips"][1]["timeline_start"] = "auto"
    timeline = resolve(project, tmp_path)
    step = frame_step(timeline, 12)
    assert step.clip is not None
    # 12 timeline frames at 2x read 24 source frames: 1.0s in, then 2.4s
    assert step.source_seconds == pytest.approx(3.4)


def test_plan_marks_a_gap_in_the_bed_as_no_picture(tmp_path):
    project = json.loads(json.dumps(PROJECT))
    project["tracks"][0]["clips"][1]["timeline_start"] = "5s"
    timeline = resolve(project, tmp_path)
    # c1 ends at 2s, c2 starts at 5s: frame 25 is in the hole
    step = frame_step(timeline, 25)
    assert step.clip is None
    assert step.layers == 0


def test_plan_counts_what_sits_above_the_bed(tmp_path):
    project = json.loads(json.dumps(PROJECT))
    project["tracks"].append(
        {
            "id": "v2",
            "kind": "video",
            "clips": [
                {
                    "kind": "video",
                    "id": "over",
                    "media": "b",
                    "source_out": "1s",
                    "timeline_start": "0s",
                    "x": 40,
                    "y": 20,
                    "scale": 0.3,
                }
            ],
        }
    )
    project["tracks"].append(
        {
            "id": "g1",
            "kind": "graphics",
            "clips": [
                {
                    "kind": "graphic",
                    "id": "title",
                    "composition": "title",
                    "props": {"text": "hello"},
                    "timeline_start": "0s",
                    "duration": 2.0,
                }
            ],
        }
    )
    timeline = resolve(project, tmp_path)
    # overlay covers 0-1s (frames 0-10), graphic covers 0-2s (frames 0-20)
    assert frame_step(timeline, 5).layers == 2
    assert frame_step(timeline, 15).layers == 1
    assert frame_step(timeline, 30).layers == 0


def test_plan_refuses_a_project_with_no_picture(tmp_path):
    project = {
        "name": "sound-only",
        "fps": FPS,
        "width": 320,
        "height": 180,
        "media": [{"id": "m", "path": "m.wav", "kind": "audio"}],
        "tracks": [
            {
                "id": "a1",
                "kind": "audio",
                "clips": [{"kind": "audio", "id": "m1", "media": "m"}],
            }
        ],
    }
    timeline = resolve(project, tmp_path)
    with pytest.raises(LookError) as excinfo:
        plan_sheet(timeline, 12)
    assert "no picture" in str(excinfo.value)
    assert excinfo.value.hint


# ------------------------------------------------------------------ spans


def stats(frames: int, mean: float = 120.0, change: float = 8.0) -> list[FrameStat]:
    return [
        FrameStat(index=index, mean=mean, change=0.0 if index == 0 else change)
        for index in range(frames)
    ]


def codes(issues) -> list[str]:
    return [issue.code for issue in issues]


def test_black_span_is_reported_once_with_its_length():
    issues = find_spans(stats(30, mean=BLACK_LUMA - 4), fps=30)
    assert codes(issues) == ["BLACK_SPAN"]
    assert issues[0].severity == "warning"
    assert "1.00s of black" in issues[0].message


def test_a_white_flash_is_a_warning_not_an_error():
    issues = find_spans(stats(30, mean=WHITE_LUMA + 10), fps=30)
    assert "WHITE_FLASH" in codes(issues)
    assert all(issue.severity == "warning" for issue in issues if issue.code == "WHITE_FLASH")


def test_a_frozen_stretch_is_a_warning_and_a_long_one_is_an_error():
    short = find_spans(stats(60, change=FROZEN_MAD - 0.1), fps=30)
    assert codes(short) == ["FROZEN_SPAN"]
    assert short[0].severity == "warning"

    long = find_spans(stats(200, change=FROZEN_MAD - 0.1), fps=30)
    assert codes(long) == ["FROZEN_SPAN"]
    assert long[0].severity == "error"


def test_a_frozen_black_span_is_not_reported_twice():
    issues = find_spans(stats(60, mean=2.0, change=0.0), fps=30)
    assert codes(issues) == ["BLACK_SPAN"]


def test_a_moving_picture_reports_nothing():
    assert find_spans(stats(90, mean=120.0, change=9.0), fps=30) == []


def test_no_frames_no_findings():
    assert find_spans([], fps=30) == []


# ------------------------------------------------------------------ loudness


def test_parse_loudnorm_reads_the_json_ffmpeg_prints():
    stderr = """\
[Parsed_loudnorm_0 @ 0x7f] 
{
\t"input_i" : "-16.31",
\t"input_tp" : "-1.42",
\t"input_lra" : "7.20",
\t"input_thresh" : "-26.53",
\t"output_i" : "-9.00",
\t"normalization_type" : "dynamic"
}
"""
    measured = parse_loudnorm(stderr)
    assert measured["input_i"] == pytest.approx(-16.31)
    assert measured["input_tp"] == pytest.approx(-1.42)
    assert measured["input_lra"] == pytest.approx(7.20)


def test_parse_loudnorm_without_json_is_empty():
    assert parse_loudnorm("ffmpeg: no audio stream") == {}
    assert parse_loudnorm("{not json}") == {}