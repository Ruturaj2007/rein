"""Look at the film: a contact sheet of the cut, one moment, or a check of a render.

Nothing in here decides anything about the project. `look` only observes, and it
observes the same resolved timeline the renderer uses, so a frame on the sheet is
the frame that source frame becomes in the cut.

Two questions this answers, and the reason it exists at all:

* *Does the cut look like I think it does?* — a contact sheet of evenly spaced
  moments across the timeline, sampled from the base video track's own media.
  Overlays and graphics are composited only in the render, so the sheet says how
  many sit on top of each moment rather than pretending to show them.
* *Is the file I just produced actually a film?* — `look --file out.mp4` reads
  the rendered file frame by frame and reports what no unit test can: black
  spans, white flashes, frozen stretches, a missing audio track, a render that is
  a frame off the timeline, and a mix that is too hot or silent.

The frame scan is one decode pass at 64x36 grey, so per-frame luma and the change
from the previous frame come out of the same bytes. That is enough for every
thing above; it is not trying to be a scopes panel.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from .resolver import ResolvedClip, ResolvedTimeline
from .timecode import format_time, frames_to_seconds, parse_seconds, seconds_to_frames
from .validator import Issue

# A frame whose mean luma is under this is black (16/255 is below broadcast
# black after a fade, and above the noise floor of a crushed source).
BLACK_LUMA = 16.0
# Above this it is white: a flash, not a bright shot.
WHITE_LUMA = 235.0
# Mean absolute difference, in luma levels, under which consecutive frames are
# the same picture. 0.35 survives compression noise on a static shot.
FROZEN_MAD = 0.35
# The scan is deliberately small: luma averages do not need detail, and this
# makes a ten-minute render a few seconds of work.
SCAN_W, SCAN_H = 64, 36

SHEET_TILE_WIDTH = 480
SHEET_BACKGROUND = (11, 11, 12)
SHEET_TEXT = (232, 232, 232)
SHEET_DIM = (150, 150, 155)

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}


class LookError(RuntimeError):
    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


# ---------------------------------------------------------------- sheet


@dataclass
class SheetStep:
    """One frame of the contact sheet: where in the film, and where it came from."""

    frame: int
    clip: ResolvedClip | None
    source_seconds: float
    layers: int = 0


def sample_frames(duration: int, count: int) -> list[int]:
    """Evenly spaced moments across the film, never on the last frame.

    Midpoints of equal slices, so the first and last frames of the film are not
    sampled twice at the edges and cuts do not fall on a boundary.
    """
    if duration <= 0 or count <= 0:
        return []
    return [
        min(duration - 1, int((index + 0.5) * duration / count)) for index in range(count)
    ]


def _bed(timeline: ResolvedTimeline) -> ResolvedClip | None:
    track_ids = timeline.video_track_ids or (
        [timeline.video_track_id] if timeline.video_track_id else []
    )
    for track_id in track_ids:
        clips = timeline.tracks.get(track_id) or []
        if clips:
            return clips[0]
    return None


def _clip_covering(clips: Sequence[ResolvedClip], frame: int) -> ResolvedClip | None:
    for clip in clips:
        if clip.timeline_start <= frame < clip.timeline_end:
            return clip
    return None


def frame_step(timeline: ResolvedTimeline, frame: int) -> SheetStep:
    """Which clip shows one timeline frame, and at which second of its media."""
    bed = _bed(timeline)
    if bed is None:
        raise LookError(
            "this project has no picture on a video track",
            "add footage with `rein add <project.json> <file>` and lay it with `rein first-cut`",
        )
    clip = _clip_covering(timeline.tracks.get(bed.track_id, []), frame)
    if clip is None:
        # a gap in the bed is black in the render, and black on the sheet
        return SheetStep(frame=frame, clip=None, source_seconds=0.0, layers=0)
    offset = (frame - clip.timeline_start) * clip.speed
    source = frames_to_seconds(clip.source_in, timeline.fps) + offset / timeline.fps
    layers = sum(
        1
        for track_id, clips in timeline.tracks.items()
        if track_id != bed.track_id
        for overlay in clips
        if overlay.kind in ("video", "graphic")
        and overlay.timeline_start <= frame < overlay.timeline_end
    )
    return SheetStep(frame=frame, clip=clip, source_seconds=source, layers=layers)


def plan_sheet(timeline: ResolvedTimeline, count: int) -> list[SheetStep]:
    """What to sample. Pure: no files are touched."""
    if _bed(timeline) is None:
        raise LookError(
            "this project has no picture on a video track",
            "add footage with `rein add <project.json> <file>` and lay it with `rein first-cut`",
        )
    return [frame_step(timeline, frame) for frame in sample_frames(timeline.duration, count)]


def _grab(
    media: Path, source_seconds: float, width: int, output: Path
) -> None:
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-ss",
        f"{max(0.0, source_seconds):.3f}",
        "-i",
        str(media),
        "-frames:v",
        "1",
        "-vf",
        f"scale={width}:-2",
        "-pix_fmt",
        "rgb24",
        str(output),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not output.exists():
        raise LookError(
            f"could not read a frame from {media.name}: {result.stderr.strip()[:300]}",
            "check the file plays with `ffplay` and that it is not corrupt",
        )


def _black_tile(width: int, height: int, output: Path) -> None:
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=black:s={width}x{height}:d=1",
        "-frames:v",
        "1",
        "-pix_fmt",
        "rgb24",
        str(output),
    ]
    subprocess.run(cmd, capture_output=True, text=True, check=False)


def _font(size: int):
    from PIL import ImageFont

    for name in (
        "/System/Library/Fonts/SFNSMono.ttf",
        "/System/Library/Fonts/Supplemental/Andale Mono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ):
        if Path(name).exists():
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
    return ImageFont.load_default()


def write_sheet(
    steps: Sequence[SheetStep],
    timeline: ResolvedTimeline,
    output: Path,
    columns: int = 4,
    rows: int = 3,
    caption: str | None = None,
    from_file: Path | None = None,
) -> Path:
    """Tile the sampled frames into one PNG, each captioned with its moment.

    With `from_file`, the tiles come from that file at the timeline's own
    seconds — the composited picture, overlays and graphics included, which is
    the only honest way to show them.
    """
    from PIL import Image, ImageDraw

    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    rows = max(1, rows)
    columns = max(1, columns)
    count = max(1, len(steps))

    work = Path(tempfile.mkdtemp(prefix="rein-look-"))
    tiles: list[Path] = []
    try:
        for index, step in enumerate(steps):
            tile = work / f"tile-{index:03d}.png"
            if from_file is not None:
                _grab(
                    from_file,
                    frames_to_seconds(step.frame, timeline.fps),
                    SHEET_TILE_WIDTH,
                    tile,
                )
            elif step.clip is None:
                _black_tile(SHEET_TILE_WIDTH, SHEET_TILE_WIDTH * 9 // 16, tile)
            else:
                _grab(step.clip.media_path, step.source_seconds, SHEET_TILE_WIDTH, tile)
            tiles.append(tile)

        images = [Image.open(tile).convert("RGB") for tile in tiles]
        tile_h = max(image.height for image in images)
        cell_w = SHEET_TILE_WIDTH
        pad = 14
        label_h = 30
        header_h = 46 if caption else 8
        cell_h = tile_h + label_h

        width = columns * cell_w + pad * (columns + 1)
        height = header_h + rows * cell_h + pad * rows + (pad if caption else 0)
        sheet = Image.new("RGB", (width, height), SHEET_BACKGROUND)
        draw = ImageDraw.Draw(sheet)
        title_font = _font(20)
        label_font = _font(15)

        if caption:
            draw.text((pad, 12), caption, font=title_font, fill=SHEET_TEXT)

        for index, (image, step) in enumerate(zip(images, steps)):
            row, column = divmod(index, columns)
            if row >= rows:
                break
            x = pad + column * (cell_w + pad)
            y = header_h + row * (cell_h + pad)
            sheet.paste(image, (x, y + (tile_h - image.height) // 2))
            label = format_time(step.frame, timeline.fps)
            if step.clip is None:
                label += "   no picture"
            else:
                label += f"   {step.clip.clip_id}"
                if step.layers:
                    label += f"  +{step.layers} above"
            draw.text((x + 2, y + tile_h + 6), label, font=label_font, fill=SHEET_DIM)

        sheet.save(output)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return output


def one_frame(
    timeline: ResolvedTimeline, frame: int, output: Path
) -> Path:
    """A single moment, at the project's width, from the track that shows it."""
    bed = _bed(timeline)
    if bed is None:
        raise LookError("this project has no picture on a video track")
    clips = timeline.tracks.get(bed.track_id, [])
    clip = _clip_covering(clips, frame)
    if clip is None:
        raise LookError(
            f"nothing is on the base track at {format_time(frame, timeline.fps)}",
            "the render would be black there; `rein inspect` shows the gaps",
        )
    offset = (frame - clip.timeline_start) * clip.speed
    source = frames_to_seconds(clip.source_in, timeline.fps) + offset / timeline.fps
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    _grab(clip.media_path, source, timeline.width, output)
    return output


# ---------------------------------------------------------------- render check


@dataclass
class RenderFacts:
    path: Path
    duration: float
    fps: float
    width: int | None
    height: int | None
    vcodec: str | None
    acodec: str | None
    sample_rate: int | None
    channels: int | None
    frames: int | None

    @property
    def has_video(self) -> bool:
        return self.vcodec is not None

    @property
    def has_audio(self) -> bool:
        return self.acodec is not None


def _rate(text: str | None) -> float:
    if not text:
        return 0.0
    if "/" in text:
        numerator, denominator = text.split("/", 1)
        return float(numerator) / float(denominator) if float(denominator) else 0.0
    return float(text)


def render_facts(path: Path) -> RenderFacts:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise LookError(
            f"ffprobe could not read {path.name}: {result.stderr.strip()[:300]}",
            "check the file exists and is a media file",
        )
    data = json.loads(result.stdout)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(data.get("format", {}).get("duration") or 0.0)
    frames = None
    if video and video.get("nb_frames"):
        try:
            frames = int(video["nb_frames"])
        except (TypeError, ValueError):
            frames = None
    return RenderFacts(
        path=path,
        duration=duration,
        fps=_rate((video or {}).get("avg_frame_rate") or (video or {}).get("r_frame_rate")),
        width=int(video["width"]) if video and video.get("width") else None,
        height=int(video["height"]) if video and video.get("height") else None,
        vcodec=(video or {}).get("codec_name"),
        acodec=(audio or {}).get("codec_name"),
        sample_rate=int(audio["sample_rate"]) if audio and audio.get("sample_rate") else None,
        channels=audio.get("channels") if audio else None,
        frames=frames,
    )


@dataclass
class FrameStat:
    index: int
    mean: float
    change: float  # mean absolute difference from the previous frame


def scan_frames(path: Path, pixels: bytes | None = None) -> list[FrameStat]:
    """One grey decode pass: per-frame mean luma, and how much it moved."""
    size = SCAN_W * SCAN_H
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(path),
        "-an",
        "-vf",
        f"scale={SCAN_W}:{SCAN_H}:flags=fast_bilinear,format=gray",
        "-f",
        "rawvideo",
        "-",
    ]
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stats: list[FrameStat] = []
    previous: bytes | None = None
    index = 0
    try:
        assert process.stdout is not None
        while True:
            frame = process.stdout.read(size)
            if len(frame) < size:
                break
            total = sum(frame)
            mean = total / size
            change = 0.0
            if previous is not None:
                change = sum(abs(a - b) for a, b in zip(frame, previous)) / size
            stats.append(FrameStat(index=index, mean=mean, change=change))
            previous = frame
            index += 1
    finally:
        process.stdout.close() if process.stdout else None
        _stderr = process.stderr.read().decode("utf-8", "replace") if process.stderr else ""
        process.wait()
    if process.returncode not in (0, None) and not stats:
        raise LookError(
            f"ffmpeg could not decode {path.name}: {_stderr.strip()[:300]}",
            "check the file plays with `ffplay`",
        )
    return stats


def _runs(
    stats: Sequence[FrameStat], predicate, minimum: int
) -> list[tuple[int, int]]:
    """Contiguous runs of frames matching the predicate, as [start, end] indices."""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for stat in stats:
        if predicate(stat):
            if start is None:
                start = stat.index
        elif start is not None:
            if stat.index - start >= minimum:
                runs.append((start, stat.index - 1))
            start = None
    if start is not None and len(stats) - start >= minimum:
        runs.append((start, len(stats) - 1))
    return runs


def find_spans(stats: Sequence[FrameStat], fps: float) -> list[Issue]:
    """Black spans, white flashes and frozen stretches, as issues with a moment."""
    issues: list[Issue] = []
    fps = fps or 30.0

    def at(frame: int) -> str:
        return format_time(frame, int(round(fps)) or 30)

    if not stats:
        return issues

    for start, end in _runs(stats, lambda s: s.mean <= BLACK_LUMA, max(2, int(fps * 0.25))):
        length = (end - start + 1) / fps
        issues.append(
            Issue(
                "BLACK_SPAN",
                at(start),
                f"{length:.2f}s of black from {at(start)} to {at(end + 1)}",
                "a dip to black is an edit; a black hole is usually a gap in the bed track",
                severity="warning",
            )
        )

    for start, end in _runs(stats, lambda s: s.mean >= WHITE_LUMA, 1):
        length = (end - start + 1) / fps
        issues.append(
            Issue(
                "WHITE_FLASH",
                at(start),
                f"{length * 1000:.0f}ms at {at(start)} is white to the point of a flash",
                "usually an overlay or graphic that is not there yet, or a transition "
                "with no handle frames",
                severity="warning",
            )
        )

    frozen_min = max(2, int(fps * 1.0))
    for start, end in _runs(stats, lambda s: s.change <= FROZEN_MAD and s.index > 0, frozen_min):
        length = (end - start + 1) / fps
        if all(s.mean <= BLACK_LUMA for s in stats[start : end + 1]):
            continue  # already reported as a black span
        issues.append(
            Issue(
                "FROZEN_SPAN",
                at(start),
                f"{length:.2f}s with no visible change from {at(start)} to {at(end + 1)}",
                "expected for a still or a held graphic; a surprise otherwise, since "
                "the renderer should be moving",
                severity="error" if length >= 5.0 else "warning",
            )
        )
    return issues


def parse_loudnorm(stderr: str) -> dict[str, float]:
    """The JSON `loudnorm` prints at the end of its pass, or an empty dict."""
    start = stderr.rfind("{")
    end = stderr.rfind("}")
    if start == -1 or end <= start:
        return {}
    try:
        data = json.loads(stderr[start : end + 1])
    except json.JSONDecodeError:
        return {}
    out: dict[str, float] = {}
    for key in ("input_i", "input_tp", "input_lra", "input_thresh"):
        try:
            out[key] = float(data[key])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def measure_loudness(path: Path) -> dict[str, float]:
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-v",
        "info",
        "-nostats",
        "-i",
        str(path),
        "-vn",
        "-af",
        "loudnorm=print_format=json",
        "-f",
        "null",
        "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return parse_loudnorm(result.stderr)


def check_render(
    path: Path,
    *,
    timeline: ResolvedTimeline | None = None,
    project_has_audio: bool | None = None,
    loudness: bool = True,
) -> tuple[RenderFacts, list[FrameStat], list[Issue], dict[str, float]]:
    """Everything `look --file` knows about a rendered file, without printing."""
    path = Path(path).resolve()
    if not path.exists():
        raise LookError(f"no such file: {path}", "render first, with `rein render`")
    facts = render_facts(path)
    issues: list[Issue] = []

    if not facts.has_video:
        raise LookError(
            f"{path.name} has no video stream",
            "that file is audio only; `rein render` writes an mp4 with both",
        )
    if facts.duration <= 0:
        issues.append(Issue("EMPTY_RENDER", path.name, "the file has no duration"))

    if timeline is not None:
        expected = frames_to_seconds(timeline.duration, timeline.fps)
        drift = facts.duration - expected
        if abs(drift) > 1.5 / timeline.fps:
            issues.append(
                Issue(
                    "DURATION_DRIFT",
                    path.name,
                    f"the file is {facts.duration:.3f}s, the timeline is {expected:.3f}s "
                    f"({drift:+.3f}s)",
                    "a render must be exactly the timeline's length; a whole frame off "
                    "means the cut and the file disagree",
                )
            )
        if facts.fps and abs(facts.fps - timeline.fps) > 0.01:
            issues.append(
                Issue(
                    "FPS_MISMATCH",
                    path.name,
                    f"the file is {facts.fps:.3f}fps, the project is {timeline.fps}fps",
                )
            )
        if (facts.width, facts.height) != (timeline.width, timeline.height):
            issues.append(
                Issue(
                    "SIZE_MISMATCH",
                    path.name,
                    f"the file is {facts.width}x{facts.height}, "
                    f"the project is {timeline.width}x{timeline.height}",
                    "a proxy render is 360p by design; check with --proxy in mind",
                    severity="warning",
                )
            )
    if project_has_audio and not facts.has_audio:
        issues.append(
            Issue(
                "MISSING_AUDIO",
                path.name,
                "the project has audio tracks but the file has no audio stream",
                "the mix was dropped; check `rein render --captions` and the ffmpeg line",
            )
        )

    stats = scan_frames(path)
    issues.extend(find_spans(stats, facts.fps or 30.0))

    if stats and facts.duration > 0:
        black = sum(1 for s in stats if s.mean <= BLACK_LUMA) / len(stats)
        if black > 0.5:
            issues.append(
                Issue(
                    "MOSTLY_BLACK",
                    path.name,
                    f"{black * 100:.0f}% of the frames are black",
                    "the bed track is probably empty for most of the timeline",
                )
            )

    measured: dict[str, float] = {}
    if loudness and facts.has_audio:
        measured = measure_loudness(path)
        if measured:
            integrated = measured.get("input_i", 0.0)
            peak = measured.get("input_tp", 0.0)
            if integrated <= -70:
                issues.append(
                    Issue(
                        "SILENT_MIX",
                        path.name,
                        "the audio track is silent (below -70 LUFS)",
                        "check the audio clips' gain_db and that the music was not muted",
                        severity="warning",
                    )
                )
            elif integrated > -9:
                issues.append(
                    Issue(
                        "MIX_HOT",
                        path.name,
                        f"the mix is {integrated:.1f} LUFS integrated",
                        "delivery is around -14 LUFS; the loudness is in the clips' gain_db",
                        severity="warning",
                    )
                )
            elif integrated < -30:
                issues.append(
                    Issue(
                        "MIX_QUIET",
                        path.name,
                        f"the mix is {integrated:.1f} LUFS integrated",
                        "raise the audio clips' gain_db",
                        severity="warning",
                    )
                )
            if peak > -1.0:
                issues.append(
                    Issue(
                        "TRUE_PEAK",
                        path.name,
                        f"true peak is {peak:.1f} dBTP, over the -1 dBTP delivery limit",
                        "lower the loudest clip's gain_db; the renderer limits at 0.95, "
                        "which is not the same thing",
                        severity="warning",
                    )
                )
    return facts, stats, issues, measured


def describe_facts(facts: RenderFacts, measured: dict[str, float]) -> str:
    size = f"{facts.width}x{facts.height}" if facts.width else "no picture"
    audio = (
        f"{facts.acodec} {facts.sample_rate}Hz {facts.channels}ch"
        if facts.has_audio
        else "no audio"
    )
    line = (
        f"{facts.path.name}: {size} @ {facts.fps:.3f}fps, "
        f"{facts.duration:.3f}s ({facts.frames or 0} frames), "
        f"{facts.vcodec}, {audio}"
    )
    if measured:
        line += (
            f"\n  loudness {measured.get('input_i', 0):.1f} LUFS integrated, "
            f"true peak {measured.get('input_tp', 0):.1f} dBTP, "
            f"range {measured.get('input_lra', 0):.1f} LU"
        )
    return line