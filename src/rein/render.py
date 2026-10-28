from __future__ import annotations

import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .duck import clip_windows
from .resolver import ResolvedClip, ResolvedTimeline
from .timecode import frames_to_seconds, seconds_to_frames

_XFADE = {"dissolve": "fade", "wipe": "wipeleft"}


@dataclass
class _Portion:
    """One stream to fold: a clip or a black gap, with its rendered length."""

    v: str
    a: str
    duration: int
    transition: int = 0
    kind: str = "dissolve"


def _fold(portions: list[_Portion], parts: list[str], fps: int) -> None:
    """Join portions left to right, blending the cuts that carry a transition."""
    if not portions:
        return
    current = portions[0]
    for index in range(1, len(portions)):
        nxt = portions[index]
        last = index == len(portions) - 1
        v_out = "vcat" if last else f"vx{index}"
        a_out = "acat" if last else f"ax{index}"
        if nxt.transition:
            seconds = frames_to_seconds(nxt.transition, fps)
            # xfade runs the incoming stream under the outgoing one for
            # `duration`, starting at `offset` on the accumulated stream;
            # a transition centred on the cut starts half before it
            offset = frames_to_seconds(current.duration - nxt.transition, fps)
            parts.append(
                f"[{current.v}][{nxt.v}]xfade=transition={_XFADE[nxt.kind]}:"
                f"duration={seconds:.6f}:offset={offset:.6f}[{v_out}]"
            )
            parts.append(
                f"[{current.a}][{nxt.a}]acrossfade=d={seconds:.6f}:"
                f"c1=tri:c2=tri[{a_out}]"
            )
            current = _Portion(
                v_out, a_out, current.duration + nxt.duration - nxt.transition
            )
        else:
            parts.append(f"[{current.v}][{nxt.v}]concat=n=2:v=1:a=0[{v_out}]")
            parts.append(f"[{current.a}][{nxt.a}]concat=n=2:v=0:a=1[{a_out}]")
            current = _Portion(v_out, a_out, current.duration + nxt.duration)
    if len(portions) == 1:
        parts.append(f"[{current.v}]null[vcat]")
        parts.append(f"[{current.a}]anull[acat]")


class RenderError(RuntimeError):
    pass


def _atempo(speed: float) -> str:
    """Express one speed as a chain ffmpeg's atempo accepts."""
    if speed == 1.0:
        return ""
    factors: list[float] = []
    value = speed
    while value > 2.0:
        factors.append(2.0)
        value /= 2.0
    while value < 0.5:
        factors.append(0.5)
        value /= 0.5
    factors.append(value)
    return "".join(f",atempo={factor:.6f}" for factor in factors)


def _fade_video(clip: ResolvedClip, duration: float) -> str:
    """Dip this clip in and out from black, inside its own timeline span."""
    chain = ""
    if clip.fade_in > 0:
        chain += f",fade=t=in:st=0:d={clip.fade_in:.3f}"
    if clip.fade_out > 0:
        start = max(0.0, duration - clip.fade_out)
        chain += f",fade=t=out:st={start:.3f}:d={clip.fade_out:.3f}"
    return chain


def _fade_audio(clip: ResolvedClip, duration: float) -> str:
    """The matching audio ramp, so a dip to black is also a dip to silence."""
    chain = ""
    if clip.fade_in > 0:
        chain += f",afade=t=in:st=0:d={clip.fade_in:.3f}"
    if clip.fade_out > 0:
        start = max(0.0, duration - clip.fade_out)
        chain += f",afade=t=out:st={start:.3f}:d={clip.fade_out:.3f}"
    return chain


def _duck(clip: ResolvedClip, fps: int, speech: Sequence[tuple[float, float]]) -> str:
    """One gated volume filter that pulls the music down while somebody talks."""
    if clip.duck_db >= 0 or not speech:
        return ""
    start = frames_to_seconds(clip.timeline_start, fps)
    end = frames_to_seconds(clip.timeline_end, fps)
    windows = clip_windows(speech, clip.duck_pad, start, end)
    if not windows:
        return ""
    expr = "+".join(f"between(t,{lo:.3f},{hi:.3f})" for lo, hi in windows)
    return f",volume={clip.duck_db:.2f}dB:enable='{expr}'"


def build_command(
    timeline: ResolvedTimeline,
    output: Path,
    proxy: bool = False,
    subtitles: Path | None = None,
    speech: Sequence[tuple[float, float]] = (),
) -> list[str]:
    if timeline.video_track_id is None:
        raise RenderError("timeline has no video track")
    video_clips = timeline.tracks[timeline.video_track_id]
    if not video_clips:
        raise RenderError("timeline has no video clips")

    fps = timeline.fps
    width, height = timeline.width, timeline.height
    sr = timeline.sample_rate
    total = frames_to_seconds(timeline.duration, fps)
    audio_clips = [c for tid in timeline.audio_track_ids for c in timeline.tracks[tid]]

    input_paths: dict[str, Path] = {}
    for clip in video_clips + audio_clips:
        input_paths.setdefault(clip.media_id, clip.media_path)
    input_index = {mid: i for i, mid in enumerate(input_paths)}

    video_use: dict[str, int] = {}
    audio_use: dict[str, int] = {}
    for clip in video_clips:
        video_use[clip.media_id] = video_use.get(clip.media_id, 0) + 1
        if timeline.probes[clip.media_id].has_audio:
            audio_use[clip.media_id] = audio_use.get(clip.media_id, 0) + 1
    for clip in audio_clips:
        audio_use[clip.media_id] = audio_use.get(clip.media_id, 0) + 1

    parts: list[str] = []
    video_pool: dict[str, list[str]] = {}
    audio_pool: dict[str, list[str]] = {}
    for media_id, count in video_use.items():
        idx = input_index[media_id]
        if count == 1:
            video_pool[media_id] = [f"{idx}:v"]
        else:
            labels = [f"sv{idx}_{k}" for k in range(count)]
            parts.append(f"[{idx}:v]split={count}" + "".join(f"[{label}]" for label in labels))
            video_pool[media_id] = labels
    for media_id, count in audio_use.items():
        idx = input_index[media_id]
        if count == 1:
            audio_pool[media_id] = [f"{idx}:a"]
        else:
            labels = [f"sa{idx}_{k}" for k in range(count)]
            parts.append(f"[{idx}:a]asplit={count}" + "".join(f"[{label}]" for label in labels))
            audio_pool[media_id] = labels

    # a transition hands its two halves to the clips on either side of the
    # cut: the incoming clip starts half a blend early, the outgoing one
    # plays half a blend past its out point
    heads: list[int] = []
    tails: list[int] = []
    for index, clip in enumerate(video_clips):
        heads.append(clip.transition_in // 2 if index else 0)
        following = video_clips[index + 1] if index + 1 < len(video_clips) else None
        d = following.transition_in if following is not None else 0
        tails.append(d - d // 2 if d else 0)

    portions: list[_Portion] = []
    n = 0
    cursor = 0
    for index, clip in enumerate(video_clips):
        if clip.timeline_start > cursor:
            gap_frames = clip.timeline_start - cursor
            gap_s = frames_to_seconds(gap_frames, fps)
            gv, ga = f"gv{n}", f"ga{n}"
            parts.append(
                f"color=c=black:s={width}x{height}:r={fps}:d={gap_s:.6f},"
                f"setsar=1,settb=AVTB,format=yuv420p[{gv}]"
            )
            parts.append(
                f"anullsrc=r={sr}:cl=stereo,atrim=duration={gap_s:.6f},"
                f"aformat=sample_rates={sr}:channel_layouts=stereo[{ga}]"
            )
            portions.append(_Portion(gv, ga, gap_frames))
            n += 1

        head, tail = heads[index], tails[index]
        media_frames = seconds_to_frames(
            timeline.probes[clip.media_id].duration, fps
        )
        src_in = clip.source_in - math.ceil(head * clip.speed) if head else clip.source_in
        src_out = (
            clip.source_out + math.ceil(tail * clip.speed) if tail else clip.source_out
        )
        src_in, src_out = max(0, src_in), min(media_frames, src_out)
        in_s = frames_to_seconds(src_in, fps)
        out_s = frames_to_seconds(src_out, fps)
        dur_frames = int(round((src_out - src_in) / clip.speed))
        dur_s = frames_to_seconds(dur_frames, fps)
        vlabel, alabel = f"v{n}", f"a{n}"
        speed = clip.speed

        v_src = video_pool[clip.media_id].pop(0)
        parts.append(
            f"[{v_src}]trim=start={in_s:.6f}:end={out_s:.6f},"
            f"setpts=(PTS-STARTPTS)/{speed:.6f},"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},"
            f"settb=AVTB,format=yuv420p{_fade_video(clip, dur_s)}[{vlabel}]"
        )
        fades = _fade_audio(clip, dur_s)
        if timeline.probes[clip.media_id].has_audio:
            a_src = audio_pool[clip.media_id].pop(0)
            parts.append(
                f"[{a_src}]atrim=start={in_s:.6f}:end={out_s:.6f},asetpts=PTS-STARTPTS"
                f"{_atempo(speed)},"
                f"aresample={sr},aformat=sample_rates={sr}:channel_layouts=stereo{fades}[{alabel}]"
            )
        else:
            parts.append(
                f"anullsrc=r={sr}:cl=stereo,atrim=duration={dur_s:.6f},"
                f"aformat=sample_rates={sr}:channel_layouts=stereo{fades}[{alabel}]"
            )
        portions.append(
            _Portion(
                vlabel,
                alabel,
                dur_frames,
                transition=clip.transition_in,
                kind=clip.transition_kind,
            )
        )
        cursor = clip.timeline_end
        n += 1

    _fold(portions, parts, fps)

    music_labels: list[str] = []
    for i, clip in enumerate(audio_clips):
        a_src = audio_pool[clip.media_id].pop(0)
        in_s = frames_to_seconds(clip.source_in, fps)
        out_s = frames_to_seconds(clip.source_out, fps)
        dur_s = frames_to_seconds(clip.duration, fps)
        label = f"m{i}"
        chain = (
            f"[{a_src}]atrim=start={in_s:.6f}:end={out_s:.6f},asetpts=PTS-STARTPTS"
            f"{_atempo(clip.speed)},"
            f"aresample={sr},aformat=sample_rates={sr}:channel_layouts=stereo,"
            f"volume={clip.gain_db:.2f}dB"
            f"{_fade_audio(clip, dur_s)}"
            f"{_duck(clip, fps, speech)}"
        )
        if clip.timeline_start > 0:
            delay_ms = round(frames_to_seconds(clip.timeline_start, fps) * 1000)
            chain += f",adelay=delays={delay_ms}:all=1"
        parts.append(chain + f"[{label}]")
        music_labels.append(label)

    if music_labels:
        mix_src = "[acat]" + "".join(f"[{label}]" for label in music_labels)
        parts.append(
            f"{mix_src}amix=inputs={1 + len(music_labels)}:duration=first:"
            f"dropout_transition=0:normalize=0,alimiter=limit=0.95[aout]"
        )
    else:
        parts.append("[acat]anull[aout]")

    v_out = "vcat"
    if proxy:
        parts.append("[vcat]scale=-2:360:flags=fast_bilinear,format=yuv420p[vout]")
        v_out = "vout"

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for path in input_paths.values():
        cmd += ["-i", str(path)]
    subtitle_index = None
    if subtitles is not None:
        subtitle_index = len(input_paths)
        cmd += ["-i", str(subtitles)]
    cmd += [
        "-filter_complex", ";".join(parts),
        "-map", f"[{v_out}]",
        "-map", "[aout]",
    ]
    if subtitle_index is not None:
        cmd += ["-map", f"{subtitle_index}:0", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
    cmd += [
        "-c:v", "libx264",
        "-preset", "veryfast" if proxy else "medium",
        "-crf", "28" if proxy else "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", str(sr),
        "-movflags", "+faststart",
        "-t", f"{total:.6f}",
        "-r", str(fps),
        str(output),
    ]
    return cmd


def render(
    timeline: ResolvedTimeline,
    output: Path,
    proxy: bool = False,
    subtitles: Path | None = None,
    speech: Sequence[tuple[float, float]] = (),
) -> Path:
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_command(timeline, output, proxy, subtitles=subtitles, speech=speech)
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        tail = "\n".join(result.stderr.strip().splitlines()[-30:])
        raise RenderError(f"ffmpeg failed (exit {result.returncode}):\n{tail}")
    if not output.exists() or output.stat().st_size == 0:
        raise RenderError("ffmpeg finished but output is missing or empty")
    return output
