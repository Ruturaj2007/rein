from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__
from .agent import AgentError, OpenAIClient, UserAbort, run_agent
from .captions import build_cues, write_srt
from .create import (
    MUSIC_GAIN_DB,
    CreateError,
    add_files,
    create_project,
    occupied_tracks,
    rebuild_first_cut,
)
from .duck import build_windows
from .graphics import GraphicError, graphics_project
from .indexer import IndexBuildError, index_project
from .look import (
    LookError,
    VIDEO_SUFFIXES,
    check_render,
    describe_facts,
    one_frame,
    plan_sheet,
    sample_frames,
    write_sheet,
)
from .media import MediaError
from .preview import serve as serve_preview
from .project import ProjectFileError, load_project
from .render import RenderError, render
from .session import EditSession, SessionError, read_log
from .timeline_tools import ToolBox
from .timecode import format_time, parse_seconds, seconds_to_frames
from .tools import ToolError, get_overview
from .validator import Report, validate

DEMO_PROJECT = """{
  "name": "rein demo",
  "fps": 30,
  "width": 640,
  "height": 360,
  "media": [
    {"id": "a", "path": "assets/clip_a.mp4", "kind": "video"},
    {"id": "b", "path": "assets/clip_b.mp4", "kind": "video"},
    {"id": "music", "path": "assets/music.wav", "kind": "audio"}
  ],
  "markers": [{"name": "drop", "at": "3s"}],
  "tracks": [
    {
      "id": "v1",
      "kind": "video",
      "clips": [
        {"kind": "video", "id": "c1", "media": "a", "source_in": "media.start", "source_out": "2.5s", "timeline_start": "0s"},
        {"kind": "video", "id": "c2", "media": "b", "source_in": "0s", "source_out": "1.5s", "timeline_start": "marker:drop+0.5s"}
      ]
    },
    {
      "id": "a1",
      "kind": "audio",
      "clips": [
        {"kind": "audio", "id": "m1", "media": "music", "source_out": "5s", "timeline_start": "0s", "gain_db": -18, "fade_in": 1, "fade_out": 1}
      ]
    }
  ]
}
"""


# The external programs rein shells out to for the picture. A FileNotFoundError
# naming one of these means "not installed", not "a file is missing", and the CLI
# must say the former rather than print a traceback. node/npm already carry a
# GraphicError hint of their own, so only the ffmpeg pair is listed here.
_EXTERNAL_TOOLS = frozenset({"ffmpeg", "ffprobe"})


def _print_report(report: Report) -> None:
    for issue in report.issues:
        label = "ERROR" if issue.severity == "error" else "WARN"
        print(f"[{label} {issue.code}] {issue.path}: {issue.message}")
        if issue.hint:
            print(f"       hint: {issue.hint}")
    if report.ok:
        count = len(report.warnings)
        print(f"OK ({count} warning{'s' if count != 1 else ''})" if count else "OK")


def _load(path_str: str) -> tuple:
    path = Path(path_str)
    return load_project(path), path.parent


def _print_look_report(issues) -> int:
    """The same shape `rein validate` prints, for findings about a file."""
    report = Report(issues=list(issues))
    _print_report(report)
    return 0 if report.ok else 1


def _look_payload(facts, stats, issues, measured, timeline) -> dict:
    return {
        "file": str(facts.path),
        "facts": {
            "duration": round(facts.duration, 4),
            "fps": facts.fps,
            "width": facts.width,
            "height": facts.height,
            "vcodec": facts.vcodec,
            "acodec": facts.acodec,
            "sample_rate": facts.sample_rate,
            "channels": facts.channels,
            "frames": facts.frames or len(stats),
        },
        "timeline": (
            {
                "duration": round(timeline.duration / timeline.fps, 4),
                "fps": timeline.fps,
                "width": timeline.width,
                "height": timeline.height,
            }
            if timeline is not None
            else None
        ),
        "loudness": measured or None,
        "issues": [
            {
                "code": issue.code,
                "severity": issue.severity,
                "at": issue.path,
                "message": issue.message,
                "hint": issue.hint,
            }
            for issue in issues
        ],
        "ok": not any(issue.severity == "error" for issue in issues),
    }


def cmd_validate(args) -> int:
    project, base_dir = _load(args.project)
    report = validate(project, base_dir)
    _print_report(report)
    return 0 if report.ok else 1


def _clip_fx(clip) -> str:
    """What a clip does beyond where it sits: speed, fades, and audio levels."""
    parts = []
    if clip.speed != 1.0:
        parts.append(f"speed {clip.speed:g}x")
    if clip.fade_in:
        parts.append(f"fade in {clip.fade_in:g}s")
    if clip.fade_out:
        parts.append(f"fade out {clip.fade_out:g}s")
    if clip.kind == "audio":
        parts.append(f"gain {clip.gain_db:+.1f} dB")
        if clip.duck_db:
            parts.append(f"duck {clip.duck_db:+.1f} dB (pad {clip.duck_pad:g}s)")
    return f"  {'  '.join(parts)}" if parts else ""


def cmd_inspect(args) -> int:
    project, base_dir = _load(args.project)
    report = validate(project, base_dir)
    if not report.ok or report.resolved is None:
        _print_report(report)
        return 1
    timeline = report.resolved
    print(
        f"project: {project.name}  {timeline.width}x{timeline.height} @ {timeline.fps}fps  "
        f"duration {format_time(timeline.duration, timeline.fps)}"
    )
    print()
    print(f"{'track':<8} {'clip':<10} {'kind':<6} {'start':>9} {'end':>9} {'dur':>9}  media")
    for track in project.tracks:
        for clip in timeline.tracks[track.id]:
            media = clip.composition if clip.kind == "graphic" else clip.media_id
            source = (
                f"  props {json.dumps(clip.props, ensure_ascii=False)}"
                if clip.kind == "graphic"
                else (
                    f" (source {format_time(clip.source_in, timeline.fps)}"
                    f"-{format_time(clip.source_out, timeline.fps)}){_clip_fx(clip)}"
                )
            )
            print(
                f"{track.id:<8} {clip.clip_id:<10} {clip.kind:<6} "
                f"{format_time(clip.timeline_start, timeline.fps):>9} "
                f"{format_time(clip.timeline_end, timeline.fps):>9} "
                f"{format_time(clip.duration, timeline.fps):>9}  "
                f"{media}{source}"
            )
    if timeline.markers:
        print()
        for name, frame in timeline.markers.items():
            print(f"marker {name}: {format_time(frame, timeline.fps)}")
    for issue in report.warnings:
        print(f"[WARN {issue.code}] {issue.path}: {issue.message}")
    return 0


def _duck_windows(project_path: str, report) -> list[tuple[float, float]]:
    """Speech windows for the render, if any clip asked for ducking."""
    if not any(
        clip.duck_db < 0
        for clips in report.resolved.tracks.values()
        for clip in clips
    ):
        return []
    windows = build_windows(project_path)
    if windows:
        print(f"ducking: {len(windows)} speech windows from the transcript")
    else:
        print(
            "ducking requested but no transcript was found; "
            "run `rein index` so the music knows when to step back",
            file=sys.stderr,
        )
    return windows


def cmd_render(args) -> int:
    project, base_dir = _load(args.project)
    report = validate(project, base_dir)
    if not report.ok or report.resolved is None:
        _print_report(report)
        return 1
    for issue in report.warnings:
        print(f"[WARN {issue.code}] {issue.path}: {issue.message}")
    output = Path(args.output) if args.output else Path(args.project).with_suffix(".mp4")
    subtitles = None
    if args.captions:
        try:
            cues = build_cues(args.project)
        except ToolError as exc:
            print(f"captions failed: {exc.code}: {exc.message}", file=sys.stderr)
            return 1
        if cues:
            subtitles = write_srt(cues, Path(args.project).parent / ".rein" / "captions.srt")
            print(f"captions: {len(cues)} cues -> {subtitles}")
        else:
            print("captions: no transcript cues found; rendering without subtitles")
    try:
        path = render(
            report.resolved,
            output,
            proxy=args.proxy,
            subtitles=subtitles,
            speech=_duck_windows(args.project, report),
        )
    except RenderError as exc:
        print(f"render failed: {exc}", file=sys.stderr)
        return 1
    print(f"rendered {path}")
    return 0


def cmd_captions(args) -> int:
    try:
        cues = build_cues(args.project)
    except ToolError as exc:
        print(f"captions failed: {exc.code}: {exc.message}", file=sys.stderr)
        return 1
    output = (
        Path(args.output)
        if args.output
        else Path(args.project).parent / ".rein" / "captions.srt"
    )
    write_srt(cues, output)
    print(f"{len(cues)} cues -> {output}")
    return 0


def _look_moment(literal: str, fps: int) -> int:
    """`4.5s`, `00:00:12.250` or `135f`, as a timeline frame."""
    text = literal.strip()
    if text.lower().endswith("f") and text[:-1].isdigit():
        return int(text[:-1])
    return seconds_to_frames(parse_seconds(text), fps)


def _look_failed(issues) -> bool:
    return any(issue.severity == "error" for issue in issues)


def cmd_look(args) -> int:
    target = Path(args.target)
    checking_media = target.suffix.lower() in VIDEO_SUFFIXES

    if checking_media and args.file:
        print("look: give a project or a media file, not a project and --file too", file=sys.stderr)
        return 2

    # a media file on its own: what is in this take, before it is cut
    if checking_media:
        facts, stats, issues, measured = check_render(
            target, loudness=not args.no_loudness
        )
        if args.json:
            print(json.dumps(_look_payload(facts, stats, issues, measured, None), indent=2))
            return 1 if _look_failed(issues) else 0
        print(describe_facts(facts, measured))
        print(f"  {len(stats)} frames scanned")
        return _print_look_report(issues)

    project, base_dir = _load(args.target)

    # a render against the project it came from
    if args.file:
        report = validate(project, base_dir)
        if report.resolved is None:
            _print_report(report)
            print("look: that project does not resolve, so there is nothing to compare")
            return 1
        timeline = report.resolved
        # the render should carry sound whenever anything in the project has it,
        # not only when there is a dedicated audio track: a video clip's own
        # audio is part of the mix
        expects_audio = bool(timeline.audio_track_ids) or any(
            probe.has_audio for probe in timeline.probes.values()
        )
        facts, stats, issues, measured = check_render(
            Path(args.file),
            timeline=timeline,
            project_has_audio=expects_audio,
            loudness=not args.no_loudness,
        )
        if args.json:
            print(json.dumps(_look_payload(facts, stats, issues, measured, timeline), indent=2))
            return 1 if _look_failed(issues) else 0
        print(describe_facts(facts, measured))
        print(
            f"  the timeline is {format_time(timeline.duration, timeline.fps)} "
            f"at {timeline.width}x{timeline.height} @ {timeline.fps}fps"
        )
        print(f"  {len(stats)} frames scanned")
        return _print_look_report(issues)

    # the cut itself: one moment, or a sheet of them
    report = validate(project, base_dir)
    if not report.ok or report.resolved is None:
        _print_report(report)
        return 1
    timeline = report.resolved

    try:
        if args.at:
            frame = _look_moment(args.at, timeline.fps)
            if frame < 0 or frame >= max(1, timeline.duration):
                print(
                    f"look: {args.at} is outside the film "
                    f"(0 to {format_time(max(0, timeline.duration - 1), timeline.fps)})",
                    file=sys.stderr,
                )
                return 2
            output = (
                Path(args.output)
                if args.output
                else base_dir / f"frame-{frame:06d}.png"
            )
            path = one_frame(timeline, frame, output)
            if args.json:
                print(
                    json.dumps(
                        {
                            "file": str(path),
                            "frame": frame,
                            "at": format_time(frame, timeline.fps),
                        },
                        indent=2,
                    )
                )
            else:
                print(f"{path}  ({format_time(frame, timeline.fps)})")
            return 0

        count = max(1, args.columns) * max(1, args.rows)
        steps = plan_sheet(timeline, count)
        output = Path(args.output) if args.output else base_dir / "sheet.png"
        layers = sum(step.layers for step in steps)
        caption = (
            f"{project.name}   {timeline.width}x{timeline.height} @ {timeline.fps}fps   "
            f"{format_time(timeline.duration, timeline.fps)}"
        )
        path = write_sheet(
            steps,
            timeline,
            output,
            columns=args.columns,
            rows=args.rows,
            caption=caption,
            from_file=Path(args.source) if args.source else None,
        )
    except LookError as exc:
        print(f"look: {exc}", file=sys.stderr)
        if exc.hint:
            print(f"  hint: {exc.hint}", file=sys.stderr)
        return 1

    if args.json:
        print(
            json.dumps(
                {
                    "file": str(path),
                    "frames": [step.frame for step in steps],
                    "from": str(args.source) if args.source else "source media",
                },
                indent=2,
            )
        )
        return 0
    print(f"{path}  ({len(steps)} frames of {format_time(timeline.duration, timeline.fps)})")
    if args.source:
        print(f"  sampled from {args.source}: the composited picture")
    else:
        print("  sampled from the base track's own media")
        if layers:
            print(
                f"  {layers} moment{'s' if layers != 1 else ''} have overlays or graphics "
                "above them; those are composited only in the render, so `--source out.mp4` "
                "shows them"
            )
    return 0


def cmd_manual(args) -> int:
    path = Path(__file__).with_name("agent_manual.md")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        print(f"manual: {path} is missing from this install", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"path": str(path), "text": text}, indent=2))
    else:
        print(text)
    return 0


def cmd_index(args) -> int:
    try:
        summary = index_project(
            args.project,
            force=args.force,
            progress=lambda message: print(message, flush=True),
        )
    except (IndexBuildError, MediaError) as exc:
        code = getattr(exc, "code", None)
        if code:
            print(f"index failed: {code}: {getattr(exc, 'message', exc)}", file=sys.stderr)
        else:
            print(f"index failed: {exc}", file=sys.stderr)
        hint = getattr(exc, "hint", None)
        if hint:
            print(f"  hint: {hint}", file=sys.stderr)
        return 1
    for entry in summary["indexed"]:
        print(
            f"indexed {entry['id']}: {entry['duration_s']}s  "
            f"{entry['words']} words  {entry['shots']} shots  "
            f"{entry['silences']} silences  {entry['chapters']} chapters  "
            f"{entry['beats']} beats  {entry['frames']} frames"
        )
    if summary["skipped"]:
        print(f"cached: {', '.join(summary['skipped'])}")
    print(f"index: {summary['db']}  ({summary['elapsed_s']}s)")
    return 0


def cmd_digest(args) -> int:
    try:
        digest = get_overview(args.project)
    except ToolError as exc:
        print(f"digest failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(digest, indent=2, ensure_ascii=False))
    return 0


def _print_timeline_payload(timeline: dict | None) -> None:
    if not timeline:
        return
    print(
        f"timeline: {timeline['duration']:.3f}s @ {timeline['fps']}fps, "
        f"{len(timeline['tracks'])} tracks"
    )
    for track in timeline["tracks"]:
        for clip in track["clips"]:
            extra = ""
            if clip.get("fade_in"):
                extra += f"  fade in {clip['fade_in']:g}s"
            if clip.get("fade_out"):
                extra += f"  fade out {clip['fade_out']:g}s"
            if track["kind"] == "audio":
                extra += f"  gain {clip['gain_db']:+.1f} dB"
                if clip.get("duck_db"):
                    extra += f"  duck {clip['duck_db']:+.1f} dB (pad {clip['duck_pad']:g}s)"
            if clip.get("kind") == "graphic":
                props = json.dumps(clip.get("props") or {}, ensure_ascii=False)
                print(
                    f"  {track['id']:<6} {clip['id']:<6} "
                    f"{clip['start']:>7.3f}-{clip['end']:<7.3f}s  "
                    f"{clip['media']} {props}{extra}"
                )
                continue
            print(
                f"  {track['id']:<6} {clip['id']:<6} "
                f"{clip['start']:>7.3f}-{clip['end']:<7.3f}s  "
                f"{clip['media']} (source {clip['source_in']:.3f}-{clip['source_out']:.3f}){extra}"
            )
    if timeline["markers"]:
        markers = ", ".join(f"{name}@{at:.3f}s" for name, at in timeline["markers"].items())
        print(f"  markers: {markers}")


def _make_approval():
    state = {"all": False}

    def approve(op: str, args: dict) -> bool:
        if state["all"]:
            return True
        print()
        print(f"agent edit: {op}")
        print("  " + json.dumps(args, ensure_ascii=False))
        while True:
            try:
                answer = input("apply? [y]es / [n]o / [a]ll / [q]uit: ").strip().lower()
            except EOFError:
                raise UserAbort() from None
            if answer in {"y", "yes", ""}:
                return True
            if answer in {"n", "no"}:
                return False
            if answer in {"a", "all"}:
                state["all"] = True
                return True
            if answer in {"q", "quit"}:
                raise UserAbort() from None
            print("please answer y, n, a, or q")

    return approve


def cmd_agent(args) -> int:
    path = Path(args.project)
    prompt = " ".join(args.prompt).strip()
    if not args.auto and not sys.stdin.isatty():
        print(
            "stdin is not a terminal; pass --auto to apply edits without approval",
            file=sys.stderr,
        )
        return 2
    try:
        client = OpenAIClient.from_env(
            path.parent, model=args.model, base_url=args.base_url
        )
    except AgentError as exc:
        print(f"agent failed: {exc.code}: {exc.message}", file=sys.stderr)
        if exc.hint:
            print(f"hint: {exc.hint}", file=sys.stderr)
        return 2

    def on_event(event: dict) -> None:
        status = "ok" if event["ok"] else f"error {event['error']}"
        print(
            f"[{event['step']}] {event['tool']} "
            f"{json.dumps(event['args'], ensure_ascii=False)} -> {status}",
            flush=True,
        )

    try:
        result = run_agent(
            path,
            prompt,
            client=client,
            approve=None if args.auto else _make_approval(),
            max_steps=args.max_steps,
            on_event=on_event,
        )
    except UserAbort:
        print("\naborted; edits already applied are saved and undoable with `rein undo`")
        return 130
    except AgentError as exc:
        print(f"agent failed: {exc.code}: {exc.message}", file=sys.stderr)
        if exc.hint:
            print(f"hint: {exc.hint}", file=sys.stderr)
        return 1

    if not result["ok"]:
        error = result["error"]
        print(f"\n{error['code']}: {error['message']}", file=sys.stderr)
        if error.get("hint"):
            print(f"hint: {error['hint']}", file=sys.stderr)
        return 1

    print()
    print(result["summary"])
    print()
    _print_timeline_payload(result["timeline"])

    if args.render:
        project, base_dir = _load(args.project)
        report = validate(project, base_dir)
        if not report.ok or report.resolved is None:
            _print_report(report)
            return 1
        output = Path(args.output) if args.output else path.with_suffix(".mp4")
        try:
            rendered = render(
                report.resolved, output, speech=_duck_windows(args.project, report)
            )
        except RenderError as exc:
            print(f"render failed: {exc}", file=sys.stderr)
            return 1
        print(f"rendered {rendered}")
    return 0


def cmd_mcp(args) -> int:
    from .mcp_server import run_stdio

    run_stdio(Path(args.project), read_only=args.read_only)
    return 0


def cmd_preview(args) -> int:
    serve_preview(
        args.project,
        host=args.host,
        port=args.port,
        open_browser=not args.no_browser,
        classic=args.classic,
    )
    return 0


def cmd_undo(args) -> int:
    path = Path(args.project)
    records = read_log(path)
    if not records:
        print("nothing to undo", file=sys.stderr)
        return 1
    session = EditSession(path, author="human")
    result = session.undo(author="human")
    if not result["ok"]:
        error = result["error"]
        print(f"undo failed: {error['code']}: {error['message']}", file=sys.stderr)
        if error.get("hint"):
            print(f"  hint: {error['hint']}", file=sys.stderr)
        return 1
    rolled_back = next(
        (item for item in records if item["seq"] == result.get("undoes")), records[-1]
    )
    detail = rolled_back.get("note") or json.dumps(rolled_back["args"], ensure_ascii=False)
    print(f"undid #{rolled_back['seq']} {rolled_back['op']} ({rolled_back['author']}) {detail}")
    timeline = result["timeline"]
    clips = sum(len(track["clips"]) for track in timeline["tracks"])
    print(f"timeline: {clips} clips, duration {timeline['duration']:.3f}s")
    return 0


def cmd_log(args) -> int:
    records = read_log(Path(args.project))
    if not records:
        print("no edits recorded")
        return 0
    shown = records[-args.limit :]
    for record in shown:
        detail = record.get("note") or json.dumps(record["args"], ensure_ascii=False)
        print(f"#{record['seq']}  {record['ts']}  {record['author']:<5}  {record['op']} {detail}")
    if len(records) > len(shown):
        print(f"... {len(records) - len(shown)} earlier edits")
    return 0


def _report_tighten(result: dict) -> int:
    """Print one tighten pass: per-clip detail, the note, and the new timeline."""
    if not result["ok"]:
        error = result["error"]
        print(f"tighten failed: {error['code']}: {error['message']}", file=sys.stderr)
        if error.get("hint"):
            print(f"  hint: {error['hint']}", file=sys.stderr)
        return 1
    cut = result["cut"]
    for item in cut["clips"]:
        spans = " ".join(f"{start:.3f}-{end:.3f}s" for start, end in item["removed"])
        words = f" words {' '.join(item['words'])}" if item.get("words") else ""
        print(
            f"{item['clip_id']}: {item['segments']} segments left, "
            f"cut {item['seconds_removed']:.3f}s from [{spans}]{words}"
        )
    print(result.get("note") or "nothing cut")
    if "timeline" in result:
        timeline = result["timeline"]
        clips = sum(len(track["clips"]) for track in timeline["tracks"])
        print(f"timeline: {clips} clips, duration {timeline['duration']:.3f}s")
    return 0


def cmd_tighten(args) -> int:
    path = Path(args.project)
    session = EditSession(path, author="human")
    toolbox = ToolBox(path, session, probe_fn=session.probe_fn)
    if args.what == "both" and args.clip:
        # the pauses pass renames the tail of the clip into sub-clips, so the id is gone
        print(
            "tighten failed: BAD_ARGS: --clip names one clip, but --what both rewrites it first",
            file=sys.stderr,
        )
        print(
            "  hint: tighten a whole track with --what both, or one clip with silences/fillers",
            file=sys.stderr,
        )
        return 1
    passes = []
    if args.what in ("silences", "both"):
        passes.append(
            (
                "cut_silences",
                {
                    "track": args.track,
                    "clip_id": args.clip,
                    "min_gap": args.min_gap,
                    "pad": args.pad,
                },
            )
        )
    if args.what in ("fillers", "both"):
        passes.append(
            ("cut_fillers", {"track": args.track, "clip_id": args.clip, "pad": args.filler_pad})
        )
    status = 0
    for name, call_args in passes:
        status |= _report_tighten(toolbox.call(name, call_args))
    return status


def cmd_transition(args) -> int:
    path = Path(args.project)
    session = EditSession(path, author="human")
    toolbox = ToolBox(path, session, probe_fn=session.probe_fn)
    result = toolbox.call(
        "set_transition",
        {
            "track": args.track,
            "clip_id": args.clip,
            "transition_in": args.seconds,
            "transition_kind": args.kind,
        },
    )
    if not result.get("ok"):
        error = result.get("error") or {}
        print(
            f"transition failed: {error.get('code', 'ERROR')}: {error.get('message', '')}",
            file=sys.stderr,
        )
        if error.get("hint"):
            print(f"  hint: {error['hint']}", file=sys.stderr)
        return 1
    timeline = result["timeline"]
    clip = next(
        (
            item
            for track in timeline["tracks"]
            if track["id"] == args.track
            for item in track["clips"]
            if item["id"] == args.clip
        ),
        None,
    )
    seconds = (clip or {}).get("transition_in") or 0
    if seconds:
        print(
            f"{args.clip}: {clip['transition_kind']} {seconds:.3f}s centred on the cut "
            f"at {clip['start']:.3f}s"
        )
    else:
        print(f"{args.clip}: transition cleared")
    print(f"timeline: {timeline['duration']:.3f}s")
    return 0


def cmd_place(args) -> int:
    path = Path(args.project)
    session = EditSession(path, author="human")
    toolbox = ToolBox(path, session, probe_fn=session.probe_fn)
    call: dict = {"track": args.track, "clip_id": args.clip}
    for key in ("x", "y", "scale", "opacity"):
        value = getattr(args, key)
        if value is not None:
            call[key] = value
    result = toolbox.call("set_layout", call)
    if not result.get("ok"):
        error = result.get("error") or {}
        print(
            f"place failed: {error.get('code', 'ERROR')}: {error.get('message', '')}",
            file=sys.stderr,
        )
        if error.get("hint"):
            print(f"  hint: {error['hint']}", file=sys.stderr)
        return 1
    timeline = result["timeline"]
    clip = next(
        (
            item
            for track in timeline["tracks"]
            if track["id"] == args.track
            for item in track["clips"]
            if item["id"] == args.clip
        ),
        None,
    )
    if clip is None:
        print(f"{args.clip}: placed", file=sys.stderr)
        return 0
    print(
        f"{args.clip}: at {clip.get('x', 0)},{clip.get('y', 0)}  \u00b7  "
        f"{clip.get('scale', 1.0) * 100:.0f}% wide  \u00b7  "
        f"{clip.get('opacity', 1.0) * 100:.0f}% opaque"
    )
    print(f"canvas: {timeline.get('width', '?')}x{timeline.get('height', '?')}")
    return 0


def _print_compositions(compositions: list[dict]) -> None:
    for item in compositions:
        print(f"{item['id']:<12} {item['label']}")
        print(f"             {item['description']}")
        for name, rule in item["props"].items():
            requirement = "required" if rule.get("required") else f"default {rule.get('default')!r}"
            kind = rule["type"]
            if kind == "enum":
                kind = " | ".join(rule["values"])
            print(f"             {name:<10} {kind:<16} {requirement}")
        print()


def _graphic_result(result: dict, *, composition: str, clip_id: str | None = None) -> int:
    if not result.get("ok"):
        error = result.get("error") or {}
        print(
            f"graphic failed: {error.get('code', 'ERROR')}: {error.get('message', '')}",
            file=sys.stderr,
        )
        if error.get("hint"):
            print(f"  hint: {error['hint']}", file=sys.stderr)
        return 1
    timeline = result["timeline"]
    found = next(
        (
            (track, clip)
            for track in timeline["tracks"]
            if track["kind"] == "graphics"
            for clip in track["clips"]
            if clip["id"] == clip_id
        ),
        None,
    )
    if found is None:
        print(f"graphic {composition}: saved")
        return 0
    track, clip = found
    props = json.dumps(clip.get("props") or {}, ensure_ascii=False)
    print(
        f"{track['id']}/{clip['id']}: {clip['media']}  "
        f"{clip['start']:.3f}-{clip['end']:.3f}s ({clip['duration']:.3f}s)  {props}"
    )
    print(f"canvas: {timeline.get('width', '?')}x{timeline.get('height', '?')}")
    return 0


def cmd_graphic(args) -> int:
    path = Path(args.project)
    session = EditSession(path, author="human")
    toolbox = ToolBox(path, session, probe_fn=session.probe_fn)

    if args.list:
        result = toolbox.call("list_compositions")
        if not result.get("ok"):
            error = result.get("error") or {}
            print(f"graphic failed: {error.get('code', 'ERROR')}: {error.get('message', '')}", file=sys.stderr)
            return 1
        _print_compositions(result["compositions"])
        return 0

    props = None
    if args.props is not None:
        try:
            props = json.loads(args.props)
        except json.JSONDecodeError as exc:
            print(f"graphic failed: BAD_ARGS: --props is not valid JSON: {exc}", file=sys.stderr)
            return 2
        if not isinstance(props, dict):
            print("graphic failed: BAD_ARGS: --props must be a JSON object", file=sys.stderr)
            return 2

    if args.clip:
        if not args.track:
            print("graphic failed: BAD_ARGS: --clip needs --track", file=sys.stderr)
            return 1
        call: dict = {"track": args.track, "clip_id": args.clip}
        if args.composition:
            call["composition"] = args.composition
        if props is not None:
            call["props"] = props
        if args.duration is not None:
            call["duration"] = args.duration
        if len(call) == 2:
            print(
                "graphic failed: BAD_ARGS: pass --composition, --props or --duration to edit",
                file=sys.stderr,
            )
            return 1
        result = toolbox.call("set_graphic", call)
        return _graphic_result(
            result, composition=args.composition or "graphic", clip_id=args.clip
        )

    if not args.composition:
        print(
            "graphic failed: BAD_ARGS: name a composition, or run `rein graphic PROJECT --list`",
            file=sys.stderr,
        )
        return 1
    call = {
        "composition": args.composition,
        "props": props if props is not None else {},
        "duration": args.duration if args.duration is not None else 3.0,
    }
    for key in ("track",):
        value = getattr(args, key)
        if value is not None:
            call[key] = value
    if args.at:
        call["timeline_start"] = args.at
    for key in ("fade_in", "fade_out", "x", "y", "scale", "opacity"):
        value = getattr(args, key)
        if value is not None:
            call[key] = value
    result = toolbox.call("add_graphic", call)
    # clips are appended to the lane, so the new one is the last on it
    clip_id = None
    if result.get("ok"):
        clips = [
            clip
            for track in result["timeline"]["tracks"]
            if track["kind"] == "graphics"
            for clip in track["clips"]
        ]
        if clips:
            clip_id = clips[-1]["id"]
    return _graphic_result(result, composition=args.composition, clip_id=clip_id)



    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"command failed: {' '.join(cmd)}\n{result.stderr[-2000:]}")


def _run(command: list[str]) -> None:
    """Run a command, raising RuntimeError with its stderr tail when it fails.

    `rein demo` builds its own synthetic footage with ffmpeg; this is the one
    place the CLI shells out on its own behalf.
    """
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        tail = "\n".join((result.stderr or "").strip().splitlines()[-20:])
        raise RuntimeError(f"{command[0]} failed (exit {result.returncode}):\n{tail}")


def cmd_demo(args) -> int:
    out_dir: Path = args.dir
    assets = out_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    clip_a = assets / "clip_a.mp4"
    clip_b = assets / "clip_b.mp4"
    music = assets / "music.wav"

    try:
        if not clip_a.exists():
            _run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=3",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-shortest", str(clip_a),
            ])
        if not clip_b.exists():
            _run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "smptebars=size=640x360:rate=30:duration=2",
                "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-shortest", str(clip_b),
            ])
        if not music.exists():
            _run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=8",
                "-c:a", "pcm_s16le", str(music),
            ])
    except RuntimeError as exc:
        print(f"asset generation failed: {exc}", file=sys.stderr)
        return 1

    project_path = out_dir / "project.json"
    project_path.write_text(DEMO_PROJECT, encoding="utf-8")
    print(f"demo project: {project_path}")

    project, base_dir = _load(str(project_path))
    report = validate(project, base_dir)
    if not report.ok or report.resolved is None:
        _print_report(report)
        return 1
    output = out_dir / "out.mp4"
    try:
        path = render(report.resolved, output)
    except RenderError as exc:
        print(f"render failed: {exc}", file=sys.stderr)
        return 1
    print(f"rendered {path}")
    return 0


def _size(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)\s*[x×]\s*(\d+)", text.strip())
    if not match:
        raise argparse.ArgumentTypeError("canvas is WxH, e.g. 1920x1080")
    return int(match.group(1)), int(match.group(2))


def _fail(exc: CreateError) -> int:
    print(f"{exc.code}: {exc.message}", file=sys.stderr)
    if exc.hint:
        print(f"  hint: {exc.hint}", file=sys.stderr)
    return 1


def cmd_new(args) -> int:
    width, height = args.size
    try:
        path, summary = create_project(
            args.directory,
            name=args.name,
            fps=args.fps,
            width=width,
            height=height,
            sample_rate=args.sample_rate,
            files=args.media or [],
            copy_files=not args.reference,
            first_cut=not args.no_first_cut,
            gain_db=args.gain_db,
            force=args.force,
        )
    except CreateError as exc:
        return _fail(exc)

    print(f"created {path}")
    for item in summary["media"]:
        print(f"  imported {item['id']} ({item['kind']})  {item['path']}")
    if summary["ops"]:
        print(f"  first cut: {summary['clips']} clip(s) laid end to end (creation is not an edit, so no undo)")
    else:
        print("  no footage yet: `rein add <project> <files...>` then `rein first-cut <project>`")
    print()
    print("next:")
    print(f"  rein index   {path}   transcript, shots, silences, beats")
    print(f"  rein preview {path}   the editor, with the agent beside you")
    print(f"  rein render  {path}   write the picture out")
    if args.index and summary["media"]:
        return cmd_index(argparse.Namespace(project=str(path), force=False))
    return 0


def cmd_add(args) -> int:
    try:
        result = add_files(
            args.project,
            args.media,
            copy_files=not args.reference,
            clip=not args.no_clip,
            gain_db=args.gain_db,
        )
    except CreateError as exc:
        return _fail(exc)

    for item in result["added"]:
        print(f"imported {item['id']} ({item['kind']})  {item['path']}")
        if item.get("clip_id"):
            print(f"  placed clip {item['clip_id']!r} on {item['track']}")
        print(f"  #{item['seq']} {' + '.join(item['steps'])}")
    for item in result["refused"]:
        error = item["error"]
        print(f"refused {item['file']}: {error['code']}: {error['message']}", file=sys.stderr)
        if error.get("hint"):
            print(f"  hint: {error['hint']}", file=sys.stderr)
    if not result["added"]:
        return 1
    if args.index:
        return cmd_index(argparse.Namespace(project=args.project, force=False))
    return 0


def cmd_first_cut(args) -> int:
    path = Path(args.project)
    project, base_dir = _load(args.project)
    report = validate(project, base_dir)
    if not report.ok:
        print("this project has errors to fix first:", file=sys.stderr)
        _print_report(report)
        return 1

    occupied = occupied_tracks(project.model_dump(mode="json"))
    if occupied and not args.force:
        print(
            f"a first cut replaces every clip on {', '.join(occupied)}; "
            "add --force if that is what you want",
            file=sys.stderr,
        )
        print("  it is one undoable edit: `rein undo` brings your cut back", file=sys.stderr)
        return 1

    result = rebuild_first_cut(path, gain_db=args.gain_db)
    if not result["ok"]:
        error = result["error"]
        print(f"first cut failed: {error['code']}: {error['message']}", file=sys.stderr)
        if error.get("hint"):
            print(f"  hint: {error['hint']}", file=sys.stderr)
        return 1
    print(f"  #{result['seq']} {' + '.join(result['steps'])}")
    print(f"laid {result['clips']} clip(s) end to end, as one edit — `rein undo` takes them back")
    return 0


def cmd_doctor(args) -> int:
    """What this machine has, and what is missing for what.

    A wheel install cannot ship the Node sidecar, so doctor has to be able to
    say what it cannot see rather than crash over it. Each row also records
    whether the core verbs (index and render) need it, so the closing line stays
    true whether or not something is missing.
    """

    def tool(command: str, *flags: str) -> tuple[str, str]:
        found = shutil.which(command)
        if not found:
            return "missing", ""
        try:
            done = subprocess.run(
                [command, *flags], capture_output=True, text=True, timeout=20
            )
        except (OSError, subprocess.SubprocessError):
            return found, ""
        first = ((done.stdout or done.stderr or "").strip().splitlines() or [""])[0]
        return found, first[:60]

    # name, value, state, kind, ok. "core" is required by index and render,
    # "lane" only by the graphics lane, "info" is configuration. The summary
    # reads `ok`, not the state string: "ok (no model cached yet)" is not the
    # same as the row being satisfied.
    rows: list[tuple[str, str, str, str, bool]] = []

    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    python_ok = sys.version_info >= (3, 11)
    rows.append(("python", version,
                 "ok" if python_ok else "too old (rein needs 3.11+)", "core", python_ok))
    for name, flags, why in (
        ("ffmpeg", ("-version",), "render"),
        ("ffprobe", ("-version",), "read media"),
    ):
        found, version_line = tool(name, *flags)
        ok = found != "missing"
        rows.append((name, found if not ok else f"{found}  {version_line}",
                     "ok" if ok else f"missing ({why} needs it)", "core", ok))
    node, node_line = tool("node", "--version")
    node_ok = node != "missing"
    rows.append(("node", node_line or node,
                 "ok" if node_ok else "missing (only graphics titles need it)", "lane", node_ok))
    chrome = next(
        (
            path
            for path in (
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium",
                shutil.which("google-chrome") or "",
                shutil.which("chromium") or "",
            )
            if path and Path(path).exists()
        ),
        None,
    )
    rows.append(("chrome", chrome or "missing",
                 "ok" if chrome else "missing (only graphics titles need it)", "lane", bool(chrome)))

    sidecar = graphics_project()
    have_sidecar = (sidecar / "package.json").exists()
    have_remotion = (sidecar / "node_modules" / ".bin" / "remotion").exists()
    if not have_sidecar:
        # expected in a wheel: the sidecar is a Node project, built from source
        rows.append((
            "sidecar",
            "not shipped in the wheel",
            "clone the repository, npm install in its graphics/ folder, set REIN_GRAPHICS_DIR",
            "lane",
            False,
        ))
    else:
        rows.append((
            "sidecar",
            str(sidecar),
            "ok" if have_remotion else "run: cd there and npm install",
            "lane",
            have_remotion,
        ))

    # The library and the model are two different things: `rein index` imports
    # faster-whisper, and downloads a model only when the cache has none. Report
    # the import, not the presence of some unrelated whisper download.
    try:
        import faster_whisper
    except Exception:  # a broken install must not take doctor down with it
        have_lib, lib = False, ""
    else:
        have_lib, lib = True, getattr(faster_whisper, "__version__", "installed")
    models = Path.home() / ".cache" / "huggingface" / "hub"
    local = sorted(
        entry.name.replace("models--", "").replace("--", "/")
        for entry in models.glob("models--*faster-whisper*")
    ) if models.exists() else []
    if not have_lib:
        rows.append((
            "whisper",
            "faster-whisper not installed (optional `index` extra)",
            'missing (index needs it: pip install "rein-video[index]")',
            "core",
            False,
        ))
    else:
        value = f"faster-whisper {lib}"
        value += ("  " + ", ".join(local)) if local else "  (first `rein index` downloads about 460 MB)"
        rows.append(("whisper", value, "ok", "core", True))

    key_names = ("REIN_API_KEY", "TOKENHARBOR_API_KEY")
    key = next((os.environ.get(name) for name in key_names if os.environ.get(name)), "")
    env_file = Path(args.project).parent / ".env" if args.project else Path(".env")
    if not key and env_file.exists():
        lines = env_file.read_text(encoding="utf-8").splitlines()
        key = next(
            (
                line.split("=", 1)[1].strip()
                for line in lines
                if line.split("=", 1)[0].strip() in key_names
            ),
            "",
        )
    rows.append(
        (
            "agent key",
            "set" if key else "not set",
            "ok" if key else "`rein agent` needs REIN_API_KEY (any OpenAI-compatible provider)",
            "info",
            bool(key),
        )
    )

    width = max(len(name) for name, *_ in rows)
    for name, value, state, _, _ in rows:
        print(f"{name:<{width}}  {value:<70}  {state}")
    print()
    core_missing = [name for name, _, _, kind, ok in rows if kind == "core" and not ok]
    lane_missing = [name for name, _, _, kind, ok in rows if kind == "lane" and not ok]
    if core_missing:
        print(f"missing, and needed to index or render: {', '.join(core_missing)}")
    if lane_missing:
        print(f"rein can index and render without: {', '.join(lane_missing)}")
    if not core_missing and not lane_missing:
        print("this machine can do everything rein does")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rein", description="A harness for LLM video editing"
    )
    parser.add_argument("--version", action="version", version=f"rein {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("new", help="create a project, with footage if you have it")
    p.add_argument("directory", help="folder to create, or a path ending in .json")
    p.add_argument("--name", help="project name (default: the folder name)")
    p.add_argument("--media", nargs="+", metavar="FILE", help="footage to import and lay out")
    p.add_argument("--fps", type=int, default=30, help="timeline frame rate (default 30)")
    p.add_argument("--size", type=_size, default=(1920, 1080), metavar="WxH",
                   help="canvas, e.g. 1920x1080 or 1080x1920 (default 1920x1080)")
    p.add_argument("--sample-rate", type=int, default=48000, dest="sample_rate")
    p.add_argument("--gain-db", type=float, default=MUSIC_GAIN_DB, dest="gain_db",
                   help=f"level for imported audio clips (default {MUSIC_GAIN_DB:g} dB)")
    p.add_argument("--reference", action="store_true",
                   help="point at the files where they are instead of copying them in")
    p.add_argument("--no-first-cut", action="store_true", dest="no_first_cut",
                   help="import the footage but lay no clips")
    p.add_argument("--index", action="store_true", help="index the footage straight away")
    p.add_argument("--force", action="store_true", help="overwrite an existing project file")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("add", help="bring footage into a project")
    p.add_argument("project")
    p.add_argument("media", nargs="+", metavar="FILE")
    p.add_argument("--gain-db", type=float, default=MUSIC_GAIN_DB, dest="gain_db",
                   help=f"level for imported audio clips (default {MUSIC_GAIN_DB:g} dB)")
    p.add_argument("--reference", action="store_true",
                   help="point at the files where they are instead of copying them in")
    p.add_argument("--no-clip", action="store_true", dest="no_clip",
                   help="import the files without placing clips")
    p.add_argument("--index", action="store_true", help="index the new files straight away")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("first-cut", help="lay every imported file end to end, as one edit")
    p.add_argument("project")
    p.add_argument("--gain-db", type=float, default=MUSIC_GAIN_DB, dest="gain_db",
                   help=f"level for audio clips (default {MUSIC_GAIN_DB:g} dB)")
    p.add_argument("--force", action="store_true",
                   help="replace the clips already on the tracks")
    p.set_defaults(func=cmd_first_cut)

    p = sub.add_parser("doctor", help="what this machine has, and what is missing")
    p.add_argument("project", nargs="?", help="optional project, to find its .env")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("validate", help="validate a project file")
    p.add_argument("project")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("inspect", help="print the resolved timeline")
    p.add_argument("project")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser(
        "look",
        help="look at the film: a contact sheet, one moment, or a check of the render",
    )
    p.add_argument("target", help="a project file, or a video file to inspect on its own")
    p.add_argument(
        "at", nargs="?", help="write one moment out as a PNG: 4.5s, 00:00:12.250 or 135f"
    )
    p.add_argument(
        "--file", help="check this rendered file against the project (facts, spans, loudness)"
    )
    p.add_argument(
        "--source",
        help="sample the sheet from this file — a render, so overlays and graphics show",
    )
    p.add_argument("-c", "--columns", type=int, default=4, help="sheet columns (default 4)")
    p.add_argument("-r", "--rows", type=int, default=3, help="sheet rows (default 3)")
    p.add_argument("-o", "--output", help="where to write the PNG")
    p.add_argument(
        "--no-loudness",
        action="store_true",
        help="skip the loudness pass (it decodes the whole audio stream)",
    )
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_look)

    p = sub.add_parser("index", help="build the media index (transcript, shots, silences, beats, frames)")
    p.add_argument("project")
    p.add_argument("--force", action="store_true", help="re-index media even when unchanged")
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("digest", help="print the overview digest")
    p.add_argument("project")
    p.set_defaults(func=cmd_digest)

    p = sub.add_parser("agent", help="edit the timeline with an LLM agent")
    p.add_argument("project")
    p.add_argument("prompt", nargs="+", help="what to edit, in plain language")
    p.add_argument("--auto", action="store_true", help="apply edits without asking")
    p.add_argument("--model", help="model id (default: deepseek-v4.1-flash)")
    p.add_argument(
        "--base-url",
        help="OpenAI-compatible base URL (default: $REIN_BASE_URL, then TokenHarbor)",
    )
    p.add_argument("--max-steps", type=int, default=24)
    p.add_argument("--render", action="store_true", help="render the result when done")
    p.add_argument("-o", "--output", help="render output path")
    p.set_defaults(func=cmd_agent)

    p = sub.add_parser("mcp", help="serve the timeline tools over MCP (stdio)")
    p.add_argument("project")
    p.add_argument("--read-only", action="store_true", help="expose only the read tools")
    p.set_defaults(func=cmd_mcp)

    p = sub.add_parser("preview", help="serve the editor: a project, or the start screen")
    p.add_argument("project", nargs="?", help="project to open (omit for the start screen)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true", help="do not open a browser")
    p.add_argument(
        "--classic",
        action="store_true",
        help="serve the older server-rendered dashboard at / instead of the app",
    )
    p.set_defaults(func=cmd_preview)

    p = sub.add_parser("undo", help="undo the last edit")
    p.add_argument("project")
    p.set_defaults(func=cmd_undo)

    p = sub.add_parser("log", help="show recent edits")
    p.add_argument("project")
    p.add_argument("-n", "--limit", type=int, default=10)
    p.set_defaults(func=cmd_log)

    p = sub.add_parser("tighten", help="cut indexed pauses or filler words out of a clip or track")
    p.add_argument("project")
    p.add_argument("--track", required=True, help="track to tighten, e.g. v1")
    p.add_argument("--clip", help="only this clip (default: every clip on the track)")
    p.add_argument(
        "--what",
        choices=("silences", "fillers", "both"),
        default="silences",
        help="what to cut out (default: silences)",
    )
    p.add_argument("--min-gap", type=float, default=0.4, help="shortest pause to cut, in seconds")
    p.add_argument("--pad", type=float, default=0.1, help="seconds kept on each side of a pause")
    p.add_argument(
        "--filler-pad",
        type=float,
        default=0.0,
        help="seconds cut on each side of a filler word (default 0, timings are ~50ms)",
    )
    p.set_defaults(func=cmd_tighten)

    p = sub.add_parser("transition", help="blend a clip's head into the clip before it")
    p.add_argument("project")
    p.add_argument("--track", required=True, help="video track id, e.g. v1")
    p.add_argument("--clip", required=True, help="the incoming clip on that cut")
    p.add_argument(
        "--seconds", type=float, required=True, help="blend length; 0 clears it"
    )
    p.add_argument(
        "--kind",
        choices=("dissolve", "wipe"),
        default="dissolve",
        help="dissolve fades the pictures; wipe sweeps left (default: dissolve)",
    )
    p.set_defaults(func=cmd_transition)

    p = sub.add_parser("place", help="place, resize or fade a clip on an overlay track")
    p.add_argument("project")
    p.add_argument("--track", required=True, help="overlay video track id, e.g. v2")
    p.add_argument("--clip", required=True, help="clip on that track")
    p.add_argument("--x", type=int, help="pixels from the canvas left edge")
    p.add_argument("--y", type=int, help="pixels from the canvas top edge")
    p.add_argument("--scale", type=float, help="width as a fraction of the canvas, e.g. 0.3")
    p.add_argument("--opacity", type=float, help="0 invisible, 1 solid")
    p.set_defaults(func=cmd_place)

    p = sub.add_parser("graphic", help="add or edit a procedural title or lower third")
    p.add_argument("project")
    p.add_argument("--list", action="store_true", help="list built-in compositions and props")
    p.add_argument("--composition", help="composition id, e.g. title or lower-third")
    p.add_argument("--props", help="props as a JSON object, e.g. '{\"text\": \"One take\"}'")
    p.add_argument("--track", help="graphics track id (default: the existing lane)")
    p.add_argument("--clip", help="edit this graphic clip instead of adding one")
    p.add_argument("--at", help="timeline anchor for a new graphic (default: auto)")
    p.add_argument("--duration", type=float, help="seconds on screen (default 3)")
    p.add_argument("--fade-in", type=float, dest="fade_in", help="seconds")
    p.add_argument("--fade-out", type=float, dest="fade_out", help="seconds")
    p.add_argument("--x", type=int, help="pixels from the canvas left edge")
    p.add_argument("--y", type=int, help="pixels from the canvas top edge")
    p.add_argument("--scale", type=float, help="width as a fraction of the canvas")
    p.add_argument("--opacity", type=float, help="0 invisible, 1 solid")
    p.set_defaults(func=cmd_graphic)

    p = sub.add_parser("render", help="render a project to mp4")
    p.add_argument("project")
    p.add_argument("-o", "--output")
    p.add_argument("--proxy", action="store_true", help="fast 360p preview render")
    p.add_argument(
        "--captions", action="store_true", help="embed transcript captions as a soft subtitle track"
    )
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("captions", help="export transcript captions as SRT")
    p.add_argument("project")
    p.add_argument("-o", "--output")
    p.set_defaults(func=cmd_captions)

    p = sub.add_parser("demo", help="generate synthetic assets and render a demo edit")
    p.add_argument("--dir", type=Path, default=Path("rein-demo"))
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser(
        "manual",
        help="print the agent manual: everything a coding agent needs to drive rein",
    )
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_manual)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        # rein shells out to ffmpeg/ffprobe for every render and every read of a
        # media file. On a machine without them that is a first-run failure, so
        # name the missing tool rather than let subprocess raise a traceback.
        program = exc.filename
        if program not in _EXTERNAL_TOOLS:
            raise
        print(f"TOOL_MISSING: {program} is not on PATH", file=sys.stderr)
        print(
            "  hint: rein needs ffmpeg and ffprobe for every render and every read of a "
            "media file; install ffmpeg and put it on your PATH — `rein doctor` lists "
            "what this machine has",
            file=sys.stderr,
        )
        return 1
    except ProjectFileError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        if exc.hint:
            print(f"  hint: {exc.hint}", file=sys.stderr)
        return 2
    except SessionError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except LookError as exc:
        print(f"look: {exc}", file=sys.stderr)
        if exc.hint:
            print(f"  hint: {exc.hint}", file=sys.stderr)
        return 1
    except GraphicError as exc:
        # the graphics lane is the one thing that may simply not exist in a
        # wheel install, so its refusal is the one a user is most likely to see
        print(f"graphics: {exc}", file=sys.stderr)
        if exc.hint:
            print(f"  hint: {exc.hint}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
