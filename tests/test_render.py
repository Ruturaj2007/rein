import json
import subprocess

import pytest

from rein.models import Project
from rein.render import render
from rein.validator import validate

PROJECT = {
    "name": "render-test",
    "fps": 10,
    "width": 160,
    "height": 90,
    "media": [
        {"id": "a", "path": "a.mp4", "kind": "video"},
        {"id": "b", "path": "b.mp4", "kind": "video"},
        {"id": "m", "path": "m.wav", "kind": "audio"},
    ],
    "markers": [{"name": "mid", "at": "1.5s"}],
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
                    "timeline_start": "marker:mid+0.3s",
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
                    "fade_in": 0.2,
                    "fade_out": 0.2,
                }
            ],
        },
    ],
}


def ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture(scope="module")
def media_dir(tmp_path_factory):
    directory = tmp_path_factory.mktemp("media")
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10:duration=1",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        str(directory / "a.mp4"),
    )
    ffmpeg(
        "-f", "lavfi", "-i", "smptebars=size=160x90:rate=10:duration=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(directory / "b.mp4"),
    )
    ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=4",
        "-c:a", "pcm_s16le",
        str(directory / "m.wav"),
    )
    return directory


def probe_output(path) -> dict:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def test_render_produces_valid_mp4(media_dir, tmp_path):
    project = Project.model_validate(PROJECT)
    report = validate(project, media_dir)
    assert report.ok, [i.message for i in report.issues]
    assert report.resolved is not None

    output = tmp_path / "out.mp4"
    render(report.resolved, output)

    assert output.exists()
    assert output.stat().st_size > 0

    data = probe_output(output)
    duration = float(data["format"]["duration"])
    # c1: 0-1s, 0.8s gap, c2: 1.8-2.8s
    assert duration == pytest.approx(2.8, abs=0.2)

    streams = {s["codec_type"] for s in data["streams"]}
    assert {"video", "audio"} <= streams

    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (160, 90)


def test_proxy_render_is_smaller(media_dir, tmp_path):
    project = Project.model_validate(PROJECT)
    report = validate(project, media_dir)
    output = tmp_path / "proxy.mp4"
    render(report.resolved, output, proxy=True)

    data = probe_output(output)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    assert video["height"] == 360
    assert video["width"] == 640
