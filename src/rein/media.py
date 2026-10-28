from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path


class MediaError(RuntimeError):
    pass


@dataclass
class MediaProbe:
    duration: float
    has_video: bool
    has_audio: bool
    width: int | None = None
    height: int | None = None
    fps: float | None = None


def probe(path: Path) -> MediaProbe:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise MediaError(f"ffprobe failed for {path.name}: {result.stderr.strip()[:400]}")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise MediaError(f"ffprobe returned invalid JSON for {path.name}") from exc

    streams = data.get("streams", [])
    duration = 0.0
    fmt_duration = data.get("format", {}).get("duration")
    if fmt_duration is not None:
        duration = float(fmt_duration)
    if duration <= 0:
        for stream in streams:
            if stream.get("duration"):
                duration = max(duration, float(stream["duration"]))
    if duration <= 0:
        raise MediaError(f"could not determine duration of {path.name}")

    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    width = int(video["width"]) if video and video.get("width") else None
    height = int(video["height"]) if video and video.get("height") else None
    fps = None
    rate = (video or {}).get("avg_frame_rate") or (video or {}).get("r_frame_rate")
    if rate and "/" in rate:
        numerator, denominator = rate.split("/", 1)
        if float(denominator):
            fps = round(float(numerator) / float(denominator), 6)

    return MediaProbe(
        duration=duration,
        has_video=video is not None,
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
        width=width,
        height=height,
        fps=fps,
    )
