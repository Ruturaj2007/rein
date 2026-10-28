import array
import copy
import json
import math
import subprocess
from pathlib import Path

import pytest

from rein.models import Project
from rein.render import build_command, render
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


def _luma(video, at_s: float) -> float:
    """Mean luma of one frame, decoded as raw grayscale."""
    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", str(at_s), "-i", str(video),
            "-frames:v", "1", "-vf", "format=gray",
            "-f", "rawvideo", "-",
        ],
        capture_output=True,
        check=True,
    )
    pixels = result.stdout
    return sum(pixels) / len(pixels) if pixels else 0.0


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


def test_render_reuses_media_audio_across_clips(media_dir, tmp_path):
    data = copy.deepcopy(PROJECT)
    data["tracks"][0]["clips"] = [
        {
            "kind": "video",
            "id": "c1",
            "media": "a",
            "source_in": "0s",
            "source_out": "0.5s",
            "timeline_start": "0s",
        },
        {
            "kind": "video",
            "id": "c2",
            "media": "a",
            "source_in": "0.5s",
            "source_out": "1s",
            "timeline_start": "clip:c1.end",
        },
    ]
    project = Project.model_validate(data)
    report = validate(project, media_dir)
    assert report.ok, [i.message for i in report.issues]
    assert report.resolved is not None

    output = tmp_path / "reused.mp4"
    render(report.resolved, output)

    data = probe_output(output)
    assert float(data["format"]["duration"]) == pytest.approx(1.0, abs=0.2)
    assert {"video", "audio"} <= {s["codec_type"] for s in data["streams"]}


def test_proxy_render_is_smaller(media_dir, tmp_path):
    project = Project.model_validate(PROJECT)
    report = validate(project, media_dir)
    output = tmp_path / "proxy.mp4"
    render(report.resolved, output, proxy=True)

    data = probe_output(output)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    assert video["height"] == 360
    assert video["width"] == 640


def test_render_applies_clip_speed(media_dir, tmp_path):
    data = copy.deepcopy(PROJECT)
    data["tracks"][0]["clips"] = [
        {
            "kind": "video",
            "id": "c1",
            "media": "a",
            "source_out": "1s",
            "timeline_start": "0s",
            "speed": 2,
        }
    ]
    project = Project.model_validate(data)
    report = validate(project, media_dir)
    assert report.ok, [i.message for i in report.issues]
    assert report.resolved.tracks["v1"][0].duration == 5

    output = tmp_path / "fast.mp4"
    render(report.resolved, output)
    result = probe_output(output)
    video = next(s for s in result["streams"] if s["codec_type"] == "video")
    assert float(video["duration"]) == pytest.approx(0.5, abs=0.2)


def test_render_dips_to_black_between_clips(media_dir, tmp_path):
    data = copy.deepcopy(PROJECT)
    data["tracks"][0]["clips"][0]["fade_out"] = 0.5
    data["tracks"][0]["clips"][1]["fade_in"] = 0.5
    report = validate(Project.model_validate(data), media_dir)
    assert report.ok, [i.message for i in report.issues]

    output = tmp_path / "faded.mp4"
    render(report.resolved, output)

    graph = " ".join(build_command(report.resolved, output))
    assert "fade=t=out:st=0.500:d=0.500" in graph
    assert "fade=t=in:st=0:d=0.500" in graph
    assert "afade=t=out:st=0.500:d=0.500" in graph

    # c1 runs 0-1s and c2 1.8-2.8s; each half-second ramp ends fully black.
    assert _luma(output, 0.2) > 60
    assert _luma(output, 0.97) < 25
    assert _luma(output, 1.83) < 25
    assert _luma(output, 2.7) > 60


def _solid(directory, name: str, color: str) -> None:
    ffmpeg(
        "-f", "lavfi", "-i", f"color=c={color}:size=160x90:rate=10:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(directory / name),
    )


def _rgb(video, at_s: float) -> tuple[int, int, int]:
    """One frame's average colour, decoded as a single RGB pixel."""
    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", str(at_s), "-i", str(video),
            "-frames:v", "1", "-vf", "scale=1:1",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
        check=True,
    )
    return tuple(result.stdout[:3])


def _dissolve_project(kind: str = "dissolve") -> dict:
    return {
        "name": "dissolve",
        "fps": 10,
        "width": 160,
        "height": 90,
        "media": [
            {"id": "red", "path": "red.mp4", "kind": "video"},
            {"id": "blue", "path": "blue.mp4", "kind": "video"},
        ],
        "tracks": [
            {
                "id": "v1",
                "kind": "video",
                "clips": [
                    {
                        "kind": "video", "id": "c1", "media": "red",
                        "source_in": "0s", "source_out": "1.2s", "timeline_start": "0s",
                    },
                    {
                        "kind": "video", "id": "c2", "media": "blue",
                        "source_in": "0.4s", "source_out": "1.6s",
                        "timeline_start": "clip:c1.end",
                        "transition_in": 0.4, "transition_kind": kind,
                    },
                ],
            }
        ],
    }


def test_a_dissolve_blends_halfway_across_the_cut(tmp_path):
    _solid(tmp_path, "red.mp4", "red")
    _solid(tmp_path, "blue.mp4", "blue")
    report = validate(Project.model_validate(_dissolve_project()), tmp_path)
    assert report.ok, [i.message for i in report.issues]
    assert report.resolved.tracks["v1"][1].transition_in == 4

    output = tmp_path / "dissolve.mp4"
    graph = " ".join(build_command(report.resolved, output))
    # c1 renders 1.2s of picture plus 0.2s of handle; the 0.4s blend starts 1.0s in
    assert "xfade=transition=fade:duration=0.400000:offset=1.000000" in graph
    assert "acrossfade=d=0.400000" in graph

    render(report.resolved, output)
    duration = float(probe_output(output)["format"]["duration"])
    assert duration == pytest.approx(2.4, abs=0.2)

    before, middle, after = _rgb(output, 0.8), _rgb(output, 1.2), _rgb(output, 1.6)
    assert before[0] > 150 and before[2] < 80
    assert middle[0] > 60 and middle[2] > 60
    assert after[2] > 150 and after[0] < 80


def test_a_wipe_is_a_different_xfade_but_the_same_fold(tmp_path):
    _solid(tmp_path, "red.mp4", "red")
    _solid(tmp_path, "blue.mp4", "blue")
    report = validate(Project.model_validate(_dissolve_project("wipe")), tmp_path)
    assert report.ok, [i.message for i in report.issues]
    graph = " ".join(build_command(report.resolved, tmp_path / "out.mp4"))
    assert "xfade=transition=wipeleft:duration=0.400000:offset=1.000000" in graph


def _rms(video, at_s: float) -> float:
    """RMS of a short audio slice, decoded as raw 32-bit mono floats."""
    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", str(at_s), "-i", str(video),
            "-t", "0.04", "-ac", "1", "-ar", "48000", "-f", "f32le", "-",
        ],
        capture_output=True,
        check=True,
    )
    samples = array.array("f")
    samples.frombytes(result.stdout[: len(result.stdout) - len(result.stdout) % 4])
    if not samples:
        return 0.0
    return math.sqrt(sum(sample * sample for sample in samples) / len(samples))


DUCKED = {
    "name": "duck-test",
    "fps": 10,
    "width": 160,
    "height": 90,
    "media": [
        {"id": "b", "path": "b.mp4", "kind": "video"},
        {"id": "m", "path": "m.wav", "kind": "audio"},
    ],
    "tracks": [
        {
            "id": "v1",
            "kind": "video",
            "clips": [
                {"kind": "video", "id": "c1", "media": "b", "source_out": "1s", "timeline_start": "0s"}
            ],
        },
        {
            "id": "a1",
            "kind": "audio",
            "clips": [
                {
                    "kind": "audio", "id": "m1", "media": "m",
                    "gain_db": 0.0, "duck_db": -24, "duck_pad": 0.0,
                }
            ],
        },
    ],
}


def test_music_duck_is_a_gated_volume_filter(media_dir):
    report = validate(Project.model_validate(DUCKED), media_dir)
    assert report.ok, [i.message for i in report.issues]

    graph = " ".join(build_command(report.resolved, Path("out.mp4"), speech=[(2.0, 2.6)]))
    assert "volume=-24.00dB:enable='between(t,2.000,2.600)'" in graph
    # without an indexed voice the music simply stays where it is
    plain = " ".join(build_command(report.resolved, Path("out.mp4")))
    assert "enable='between" not in plain


def test_render_ducks_music_under_speech(tmp_path):
    """The timeline ends with the picture, so this needs a video as long as the music."""
    ffmpeg(
        "-f", "lavfi", "-i", "smptebars=size=160x90:rate=10:duration=4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an",
        str(tmp_path / "sil.mp4"),
    )
    ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=4",
        "-c:a", "pcm_s16le",
        str(tmp_path / "tone.wav"),
    )
    data = copy.deepcopy(DUCKED)
    data["media"] = [
        {"id": "b", "path": "sil.mp4", "kind": "video"},
        {"id": "m", "path": "tone.wav", "kind": "audio"},
    ]
    data["tracks"][0]["clips"][0]["source_out"] = "4s"
    report = validate(Project.model_validate(data), tmp_path)
    assert report.ok, [i.message for i in report.issues]

    output = tmp_path / "ducked.mp4"
    render(report.resolved, output, speech=[(2.0, 2.6)])

    # sil.mp4 carries no audio, so the mix is music alone at every sample point
    loud, quiet, after = _rms(output, 1.0), _rms(output, 2.3), _rms(output, 3.4)
    assert loud > 0 and quiet < loud / 4
    assert after > quiet * 4


def test_render_embeds_soft_subtitles(media_dir, tmp_path):
    project = Project.model_validate(PROJECT)
    report = validate(project, media_dir)
    subtitles = tmp_path / "captions.srt"
    subtitles.write_text(
        "1\n00:00:00,100 --> 00:00:00,900\nA useful caption.\n",
        encoding="utf-8",
    )
    output = tmp_path / "captioned.mp4"
    render(report.resolved, output, subtitles=subtitles)

    data = probe_output(output)
    subtitle = next(s for s in data["streams"] if s["codec_type"] == "subtitle")
    assert subtitle["codec_name"] == "mov_text"
    assert subtitle["tags"]["language"] == "eng"


def _pixel(video, at_s: float, x: int, y: int) -> tuple[int, int, int]:
    """The colour around one point of one frame, decoded as RGB."""
    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", str(at_s), "-i", str(video),
            "-frames:v", "1",
            # chroma is subsampled, so a 1x1 crop has no valid size; take 2x2
            "-vf", f"crop=2:2:{x}:{y},format=rgb24,scale=1:1",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
        check=True,
    )
    return tuple(result.stdout[:3])


def _overlay_project(
    *,
    opacity: float = 1.0,
    fade_in: float = 0.0,
    start: str = "0.5s",
    source_out: str = "1s",
) -> dict:
    return {
        "name": "overlay",
        "fps": 10,
        "width": 160,
        "height": 90,
        "media": [
            {"id": "red", "path": "red.mp4", "kind": "video"},
            {"id": "blue", "path": "blue.mp4", "kind": "video"},
        ],
        "tracks": [
            {
                "id": "v1",
                "kind": "video",
                "clips": [
                    {
                        "kind": "video", "id": "bed", "media": "red",
                        "source_out": "2s", "timeline_start": "0s",
                    }
                ],
            },
            {
                "id": "v2",
                "kind": "video",
                "clips": [
                    {
                        "kind": "video", "id": "pip", "media": "blue",
                        "source_out": source_out, "timeline_start": start,
                        "x": 96, "y": 54, "scale": 0.25,
                        "opacity": opacity, "fade_in": fade_in,
                    }
                ],
            },
        ],
    }


def test_an_overlay_lands_where_the_layout_puts_it(tmp_path):
    _solid(tmp_path, "red.mp4", "red")
    _solid(tmp_path, "blue.mp4", "blue")
    report = validate(Project.model_validate(_overlay_project()), tmp_path)
    assert report.ok, [i.message for i in report.issues]
    graph = " ".join(build_command(report.resolved, tmp_path / "out.mp4"))
    assert "overlay=x=96:y=54" in graph
    assert "enable='between(t,0.500000,1.500000)'" in graph
    assert "scale=40:-2" in graph

    output = tmp_path / "overlay.mp4"
    render(report.resolved, output)
    assert float(probe_output(output)["format"]["duration"]) == pytest.approx(2.0, abs=0.2)

    inside = _pixel(output, 1.0, 110, 64)
    assert inside[2] > 150 and inside[0] < 80
    # the bed shows before, after, and beside the overlay
    assert _pixel(output, 0.3, 110, 64)[0] > 150
    assert _pixel(output, 1.8, 110, 64)[0] > 150
    assert _pixel(output, 1.0, 20, 20)[0] > 150


def test_overlay_opacity_mixes_with_the_bed(tmp_path):
    _solid(tmp_path, "red.mp4", "red")
    _solid(tmp_path, "blue.mp4", "blue")
    report = validate(Project.model_validate(_overlay_project(opacity=0.5)), tmp_path)
    assert report.ok, [i.message for i in report.issues]
    output = tmp_path / "blend.mp4"
    render(report.resolved, output)

    red, green, blue = _pixel(output, 1.0, 110, 64)
    # half blue over red reads purple: both channels visible, neither dominant
    assert red > 90 and blue > 90
    assert abs(red - blue) < 60
    assert green < 90


def test_overlay_fade_opens_from_transparency_not_black(tmp_path):
    _solid(tmp_path, "red.mp4", "red")
    _solid(tmp_path, "blue.mp4", "blue")
    project = _overlay_project(fade_in=0.4)
    report = validate(Project.model_validate(project), tmp_path)
    assert report.ok, [i.message for i in report.issues]
    graph = " ".join(build_command(report.resolved, tmp_path / "out.mp4"))
    assert "fade=t=in:st=0:d=0.400:alpha=1" in graph

    output = tmp_path / "faded.mp4"
    render(report.resolved, output)
    # mid-fade the overlay is partly there: neither the pure bed nor solid blue,
    # and definitely not a black box over the picture
    red, green, blue = _pixel(output, 0.7, 110, 64)
    assert red > 60 and blue > 40
    assert not (red < 40 and blue < 40)


def _tone_video(directory, name: str, color: str, frequency: int) -> None:
    ffmpeg(
        "-f", "lavfi", "-i", f"color=c={color}:size=160x90:rate=10:duration=2",
        "-f", "lavfi", "-i",
        f"sine=frequency={frequency}:sample_rate=48000:duration=2",
        "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        str(directory / name),
    )


def _tone_magnitude(video, at_s: float, frequency: int) -> float:
    """Strength of one frequency in a 0.2s slice, by direct DFT."""
    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", str(at_s), "-i", str(video),
            "-t", "0.2", "-ac", "1", "-ar", "48000", "-f", "f32le", "-",
        ],
        capture_output=True,
        check=True,
    )
    samples = array.array("f")
    samples.frombytes(result.stdout[: len(result.stdout) - len(result.stdout) % 4])
    if not samples:
        return 0.0
    rate = 48000
    real = sum(value * math.cos(2 * math.pi * frequency * i / rate) for i, value in enumerate(samples))
    imag = sum(value * math.sin(2 * math.pi * frequency * i / rate) for i, value in enumerate(samples))
    return math.hypot(real, imag) / len(samples)


def test_overlay_audio_joins_the_mix_only_during_its_span(tmp_path):
    _tone_video(tmp_path, "red.mp4", "red", 440)
    _tone_video(tmp_path, "blue.mp4", "blue", 880)
    project = _overlay_project()
    project["media"][0]["kind"] = "video"
    project["media"][1]["kind"] = "video"
    report = validate(Project.model_validate(project), tmp_path)
    assert report.ok, [i.message for i in report.issues]
    output = tmp_path / "audio.mp4"
    render(report.resolved, output)

    bed = _tone_magnitude(output, 0.2, 440)
    assert bed > 0.05
    assert _tone_magnitude(output, 0.2, 880) < bed / 5

    during_bed = _tone_magnitude(output, 1.0, 440)
    during_overlay = _tone_magnitude(output, 1.0, 880)
    assert during_overlay > bed / 2
    assert during_bed > bed / 2

    assert _tone_magnitude(output, 1.8, 440) > bed / 2
    assert _tone_magnitude(output, 1.8, 880) < bed / 5
