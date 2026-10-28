from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import __version__
from .indexer import IndexBuildError, index_project
from .media import MediaError
from .project import ProjectFileError, load_project
from .render import RenderError, render
from .timecode import format_time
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


def cmd_validate(args) -> int:
    project, base_dir = _load(args.project)
    report = validate(project, base_dir)
    _print_report(report)
    return 0 if report.ok else 1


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
            print(
                f"{track.id:<8} {clip.clip_id:<10} {clip.kind:<6} "
                f"{format_time(clip.timeline_start, timeline.fps):>9} "
                f"{format_time(clip.timeline_end, timeline.fps):>9} "
                f"{format_time(clip.duration, timeline.fps):>9}  "
                f"{clip.media_id} (source {format_time(clip.source_in, timeline.fps)}"
                f"-{format_time(clip.source_out, timeline.fps)})"
            )
    if timeline.markers:
        print()
        for name, frame in timeline.markers.items():
            print(f"marker {name}: {format_time(frame, timeline.fps)}")
    for issue in report.warnings:
        print(f"[WARN {issue.code}] {issue.path}: {issue.message}")
    return 0


def cmd_render(args) -> int:
    project, base_dir = _load(args.project)
    report = validate(project, base_dir)
    if not report.ok or report.resolved is None:
        _print_report(report)
        return 1
    for issue in report.warnings:
        print(f"[WARN {issue.code}] {issue.path}: {issue.message}")
    output = Path(args.output) if args.output else Path(args.project).with_suffix(".mp4")
    try:
        path = render(report.resolved, output, proxy=args.proxy)
    except RenderError as exc:
        print(f"render failed: {exc}", file=sys.stderr)
        return 1
    print(f"rendered {path}")
    return 0


def cmd_index(args) -> int:
    try:
        summary = index_project(
            args.project,
            force=args.force,
            captions=not args.no_captions,
            progress=lambda message: print(message, flush=True),
        )
    except (IndexBuildError, MediaError) as exc:
        print(f"index failed: {exc}", file=sys.stderr)
        return 1
    for entry in summary["indexed"]:
        print(
            f"indexed {entry['id']}: {entry['duration_s']}s  "
            f"{entry['words']} words  {entry['shots']} shots  "
            f"{entry['silences']} silences  {entry['chapters']} chapters  "
            f"{entry['frames']} frames"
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


def _run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"command failed: {' '.join(cmd)}\n{result.stderr[-2000:]}")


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rein", description="A harness for LLM video editing"
    )
    parser.add_argument("--version", action="version", version=f"rein {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="validate a project file")
    p.add_argument("project")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("inspect", help="print the resolved timeline")
    p.add_argument("project")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("index", help="build the media index (transcript, shots, silences, frames)")
    p.add_argument("project")
    p.add_argument("--force", action="store_true", help="re-index media even when unchanged")
    p.add_argument(
        "--no-captions",
        action="store_true",
        help="skip shot captions (captions are not implemented in v0.2)",
    )
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("digest", help="print the overview digest")
    p.add_argument("project")
    p.set_defaults(func=cmd_digest)

    p = sub.add_parser("render", help="render a project to mp4")
    p.add_argument("project")
    p.add_argument("-o", "--output")
    p.add_argument("--proxy", action="store_true", help="fast 360p preview render")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("demo", help="generate synthetic assets and render a demo edit")
    p.add_argument("--dir", type=Path, default=Path("rein-demo"))
    p.set_defaults(func=cmd_demo)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ProjectFileError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
