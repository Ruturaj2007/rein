#!/usr/bin/env python3
"""Measure a long-footage edit: the numbers behind rein's load-bearing claim.

The suite fakes media through `probe_fn`, so a green run coexists with an
unproven thesis. This script is the measurement half of the proof. Point it at a
project and it prints what the footage is, what indexing cost, what the op log
says about accepted / reversed / live edits, what the render cost, and whether
`look --file` accepts the artefact. Numbers a reader can check, not adjectives.

Refusals are the reason it exists. `.rein/ops.jsonl` records the edits that
landed and the undos that rolled them back; a proposal the validator refused
never reaches it, it dies in the caller. So the report reads an optional
attempts journal (`--attempts`, one JSON line per edit a driver tried) and
cross-checks it against the log. When the two disagree it says so and exits
non-zero — a disagreement means the journal or the log is lying, and both are
supposed to be the record.

    python3 scripts/long-footage-report.py FILM
    python3 scripts/long-footage-report.py FILM --reindex --attempts runs/a.jsonl
    python3 scripts/long-footage-report.py FILM --json --no-render
    python3 scripts/long-footage-report.py --prove     # synthetic film, checked counts

`--prove` builds its own 15-second film with ffmpeg, makes a known sequence of
edits (including two deliberate refusals and one undo), and exits non-zero if the
report's counts differ from the ones the sequence implies. That is the check
that the counting code is right; the camera can stay in the bag.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rein.media import probe  # noqa: E402
from rein.project import load_project  # noqa: E402
from rein.session import EditSession, log_path, read_log  # noqa: E402
from rein.validator import validate  # noqa: E402


# -- plumbing ---------------------------------------------------------------


def _cli(args: Sequence[Any], *, check: bool = False) -> subprocess.CompletedProcess:
    """Run the rein CLI through this interpreter, so the script never needs PATH."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(SRC), env.get("PYTHONPATH", "")) if part
    )
    proc = subprocess.run(
        [sys.executable, "-m", "rein.cli", *[str(arg) for arg in args]],
        capture_output=True,
        text=True,
        env=env,
    )
    if check and proc.returncode != 0:
        raise SystemExit(f"rein {' '.join(str(a) for a in args)} failed:\n{proc.stderr.strip()}")
    return proc


def _seconds(value: float) -> str:
    return f"{value:.3f}s"


def _realtime(media_s: float, wall_s: float) -> str:
    """How many seconds of material one second of work covers."""
    if wall_s <= 0 or media_s <= 0:
        return "n/a"
    return f"{media_s / wall_s:.2f}x realtime"


def _media_facts(project_path: Path) -> tuple[list[dict[str, Any]], float]:
    doc = load_project(project_path)
    rows: list[dict[str, Any]] = []
    total = 0.0
    for entry in doc.media:
        path = Path(entry.path)
        if not path.is_absolute():
            path = project_path.parent / path
        facts = probe(path)
        total += facts.duration
        rows.append(
            {
                "id": entry.id,
                "path": str(path),
                "kind": entry.kind,
                "duration_s": round(facts.duration, 3),
                "fps": round(facts.fps, 3) if facts.fps else None,
                "width": facts.width,
                "height": facts.height,
                "has_audio": facts.has_audio,
            }
        )
    return rows, total


def _edit_facts(project_path: Path, attempts: Path | None) -> dict[str, Any]:
    """Count edits from the log, and refusals from the journal when there is one.

    A record with `undoes` is an undo, not an edit: it names the seq it rolled
    back. The log is append-only, so `live` is accepted minus reversed and a
    project's history stays readable after any number of undos.
    """
    records = read_log(project_path)
    edits = [record for record in records if "undoes" not in record]
    reversed_ids = {record["undoes"] for record in records if "undoes" in record}
    reversed_edits = [record for record in edits if record["seq"] in reversed_ids]
    live = [record for record in edits if record["seq"] not in reversed_ids]
    steps = sum(
        len(record["args"].get("ops", [])) if record["op"] == "batch" else 1
        for record in edits
    )

    data: dict[str, Any] = {
        "log": str(log_path(project_path)),
        "log_exists": log_path(project_path).exists(),
        "records": len(records),
        "accepted": len(edits),
        "reversed": len(reversed_edits),
        "live": len(live),
        "steps": steps,
        "batch_records": sum(1 for record in edits if record["op"] == "batch"),
        "by_op": dict(sorted(Counter(record["op"] for record in edits).items())),
        "by_author": dict(sorted(Counter(record["author"] for record in edits).items())),
        "first_ts": records[0]["ts"] if records else None,
        "last_ts": records[-1]["ts"] if records else None,
        "proposed": None,
        "refused": None,
        "refused_by_code": {},
        "attempts": None,
        "mismatch": None,
    }

    if attempts is None:
        return data

    rows = _read_attempts(attempts)
    refused = [row for row in rows if not row.get("ok", False)]
    edit_attempts = [row for row in rows if row.get("kind", "edit") == "edit"]
    data["attempts"] = str(attempts)
    data["proposed"] = len(edit_attempts)
    data["refused"] = len(refused)
    data["refused_by_code"] = dict(
        sorted(Counter(row.get("code") or "UNKNOWN" for row in refused).items())
    )
    # The journal and the log are written by different code for the same event;
    # if they disagree one of them is wrong and the count cannot be trusted.
    journal_edits = [
        row
        for row in rows
        if row.get("kind", "edit") == "edit" and row.get("ok")
    ]
    if len(journal_edits) != len(edits):
        data["mismatch"] = (
            f"{len(journal_edits)} accepted edits in the journal, "
            f"{len(edits)} in the log"
        )
    return data


def _read_attempts(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{path} line {number} is not valid JSON: {exc}") from None
    return rows


def _index_facts(project_path: Path, *, reindex: bool) -> dict[str, Any]:
    """Time the index build. Imported late: the indexer is the optional extra."""
    started = time.monotonic()
    try:
        from rein.indexer import IndexBuildError, index_project

        summary = index_project(project_path, force=reindex)
    except Exception as exc:  # IndexBuildError, or a missing faster-whisper
        return {
            "status": "failed",
            "wall_s": round(time.monotonic() - started, 3),
            "error": f"{type(exc).__name__}: {exc}",
        }
    wall = time.monotonic() - started
    indexed = summary.get("indexed") or []
    return {
        "status": "built" if indexed else "cached",
        "wall_s": round(wall, 3),
        "db": str(summary.get("db")),
        "indexed": indexed,
        "skipped": summary.get("skipped") or [],
        "words": sum(item.get("words", 0) for item in indexed),
        "shots": sum(item.get("shots", 0) for item in indexed),
        "silences": sum(item.get("silences", 0) for item in indexed),
        "beats": sum(item.get("beats", 0) for item in indexed),
        "frames": sum(item.get("frames", 0) for item in indexed),
    }


def _look_verdict(project_path: Path, output: Path, *, wall_s: float | None = None) -> dict[str, Any]:
    """Ask `look --file` what the artefact actually is, and keep its answer."""
    look = _cli(["look", project_path, "--file", output, "--json"])
    payload: dict[str, Any] = {}
    try:
        payload = json.loads(look.stdout)
    except json.JSONDecodeError:
        pass
    facts = payload.get("facts") or {}
    issues = payload.get("issues") or []
    return {
        "ok": bool(payload.get("ok")) and look.returncode == 0 and bool(payload),
        "wall_s": round(wall_s, 3) if wall_s is not None else None,
        "path": str(output),
        "exit": look.returncode,
        "facts": facts,
        "loudness": payload.get("loudness"),
        "issues": issues,
        "errors": [issue for issue in issues if issue.get("severity") == "error"],
        "warnings": [issue for issue in issues if issue.get("severity") != "error"],
    }


def _render_facts(project_path: Path, output: Path) -> dict[str, Any]:
    """Render through the CLI, then ask `look --file` what the file actually is."""
    started = time.monotonic()
    proc = _cli(["render", project_path, "-o", output])
    wall = time.monotonic() - started
    if proc.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-5:]
        return {
            "ok": False,
            "wall_s": round(wall, 3),
            "path": str(output),
            "error": "render failed: " + " / ".join(tail),
        }
    return _look_verdict(project_path, output, wall_s=wall)


def collect(
    project: Path,
    *,
    attempts: Path | None = None,
    reindex: bool = False,
    do_index: bool = True,
    render_out: Path | None = None,
    do_render: bool = True,
    check: Path | None = None,
) -> dict[str, Any]:
    project = project.resolve()
    doc = load_project(project)
    report = validate(doc, project.parent)
    resolved = report.resolved

    data: dict[str, Any] = {
        "project": {
            "path": str(project),
            "name": doc.name,
            "fps": doc.fps,
            "width": doc.width,
            "height": doc.height,
            "ok": report.ok,
            "errors": [
                {"code": issue.code, "message": issue.message} for issue in report.errors
            ],
            "duration_s": None,
            "tracks": None,
            "clips": None,
        }
    }
    if resolved is not None:
        data["project"].update(
            {
                "duration_s": round(resolved.duration / resolved.fps, 3),
                "tracks": len(resolved.tracks),
                "clips": sum(len(clips) for clips in resolved.tracks.values()),
            }
        )

    media, footage = _media_facts(project)
    data["media"] = media
    data["footage_s"] = round(footage, 3)
    data["edits"] = _edit_facts(project, attempts)
    data["index"] = _index_facts(project, reindex=reindex) if do_index else {"status": "skipped"}

    if check is not None:
        # an existing artefact: verdict without a render, so a bad file can be
        # re-checked without re-encoding the thing that produced it
        data["render"] = _look_verdict(project, check.resolve())
    elif do_render:
        output = render_out or (project.parent / ".rein" / "report" / "out.mp4")
        output.parent.mkdir(parents=True, exist_ok=True)
        data["render"] = _render_facts(project, output.resolve())
    else:
        data["render"] = {"status": "skipped"}

    return data


# -- printing ---------------------------------------------------------------


def print_report(data: dict[str, Any], *, out=sys.stdout) -> int:
    project = data["project"]
    print("rein long-footage report", file=out)
    print(f"  project     {project['path']}", file=out)
    if project["duration_s"] is not None:
        print(
            f"  timeline    {_seconds(project['duration_s'])} @ {project['fps']}fps "
            f"{project['width']}x{project['height']}, "
            f"{project['clips']} clip(s) on {project['tracks']} track(s)",
            file=out,
        )
    else:
        print("  timeline    does not resolve:", file=out)
        for issue in project["errors"]:
            print(f"              {issue['code']}: {issue['message']}", file=out)

    footage = data["footage_s"]
    print(
        f"\n  footage     {len(data['media'])} file(s), {_seconds(footage)} "
        f"({footage / 60:.2f} min)",
        file=out,
    )
    for row in data["media"]:
        fps = f"{row['fps']:.1f}fps" if row["fps"] else "no fps"
        audio = "audio" if row["has_audio"] else "silent"
        print(
            f"              {row['id']:<12} {_seconds(row['duration_s'])}  {fps}  "
            f"{row['width']}x{row['height']}  {audio}",
            file=out,
        )

    index = data["index"]
    if index["status"] == "failed":
        print(f"\n  index       FAILED in {_seconds(index['wall_s'])}: {index['error']}", file=out)
    elif index["status"] == "built":
        print(
            f"\n  index       {_seconds(index['wall_s'])} for {_seconds(footage)} of footage "
            f"({_realtime(footage, index['wall_s'])})",
            file=out,
        )
        print(
            f"              {index['words']} words, {index['shots']} shots, "
            f"{index['silences']} silences, {index['beats']} beats, "
            f"{index['frames']} frames",
            file=out,
        )
        print(f"              db {index['db']}", file=out)
    elif index["status"] == "cached":
        print(
            f"\n  index       already built ({_seconds(index['wall_s'])} to confirm); "
            f"pass --reindex for the full-pass number",
            file=out,
        )
    else:
        print("\n  index       skipped", file=out)

    edits = data["edits"]
    line = (
        f"\n  edits       {edits['accepted']} accepted, {edits['reversed']} reversed, "
        f"{edits['live']} live"
    )
    if edits["refused"] is not None:
        line += f", {edits['refused']} refused of {edits['proposed']} proposed"
    print(line, file=out)
    print(
        f"              log {edits['log']}: {edits['records']} record(s), "
        f"{edits['steps']} step(s), {edits['batch_records']} batch(es)",
        file=out,
    )
    if edits["refused_by_code"]:
        codes = ", ".join(f"{code} {count}" for code, count in edits["refused_by_code"].items())
        print(f"              refused by code: {codes}", file=out)
    elif edits["refused"] is None:
        print(
            "              refused: not recorded (ops.jsonl keeps edits that landed; "
            "pass --attempts to count the ones that did not)",
            file=out,
        )
    if edits["by_op"]:
        ops = ", ".join(f"{op} {count}" for op, count in edits["by_op"].items())
        print(f"              by op: {ops}", file=out)
    if edits["by_author"]:
        authors = ", ".join(f"{who} {count}" for who, count in edits["by_author"].items())
        print(f"              by author: {authors}", file=out)

    render = data["render"]
    failed = False
    if render.get("status") == "skipped":
        print("\n  render      skipped", file=out)
    elif not render.get("ok") and "error" in render:
        print(f"\n  render      {render['error']}", file=out)
        failed = True
    else:
        facts = render["facts"]
        output_s = float(facts.get("duration") or 0.0)
        if render.get("wall_s") is None:
            print(f"\n  render      existing file {render['path']} (wall clock not measured)", file=out)
        else:
            print(
                f"\n  render      {_seconds(render['wall_s'])} for {_seconds(output_s)} of output "
                f"({_realtime(output_s, render['wall_s'])})",
                file=out,
            )
        print(
            f"              {facts.get('width')}x{facts.get('height')} "
            f"{float(facts.get('fps') or 0):.3f}fps {facts.get('frames')} frames "
            f"{facts.get('vcodec')}/{facts.get('acodec')}",
            file=out,
        )
        errors = render["errors"]
        warnings = render["warnings"]
        verdict = "clean" if render["ok"] else "FAIL"
        codes = ", ".join(issue["code"] for issue in errors)
        print(
            f"  verdict     {verdict}: {len(errors)} error(s), {len(warnings)} warning(s)"
            + (f" — {codes}" if codes else ""),
            file=out,
        )
        if warnings:
            detail = ", ".join(f"{issue['code']}: {issue['message']}" for issue in warnings)
            print(f"              {detail}", file=out)
        loudness = render.get("loudness") or {}
        if loudness:
            print(
                f"              mix {loudness.get('input_i', 0):.1f} LUFS integrated, "
                f"true peak {loudness.get('input_tp', 0):.1f} dBTP",
                file=out,
            )
        if not render["ok"]:
            for issue in errors:
                print(f"              {issue['code']}: {issue['message']}", file=out)
            failed = True

    if edits.get("mismatch"):
        print(f"\n  MISMATCH    {edits['mismatch']}", file=out)
        failed = True
    if not project["ok"]:
        failed = True
    return 1 if failed else 0


# -- the proof --------------------------------------------------------------


def _build_clip(path: Path, *, seconds: int, source: str, frequency: int, size: str) -> None:
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"{source}=size={size}:rate=30:duration={seconds}",
            "-f", "lavfi", "-i", f"sine=frequency={frequency}:sample_rate=48000:duration={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(f"ffmpeg failed building {path.name}:\n{proc.stderr.strip()}")


def _journal(path: Path, row: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _attempt(session: EditSession, journal: Path, op: str, args: dict[str, Any], **kw) -> dict:
    started = time.monotonic()
    result = session.apply(op, args, author="prover", **kw)
    _journal(
        journal,
        {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "kind": "edit",
            "op": op,
            "ok": bool(result.get("ok")),
            "code": (result.get("error") or {}).get("code"),
            "wall_s": round(time.monotonic() - started, 4),
        },
    )
    return result


def _undo(session: EditSession, journal: Path) -> dict:
    started = time.monotonic()
    result = session.undo(author="prover")
    _journal(
        journal,
        {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "kind": "undo",
            "op": "undo",
            "ok": bool(result.get("ok")),
            "code": (result.get("error") or {}).get("code"),
            "undoes": result.get("undoes"),
            "wall_s": round(time.monotonic() - started, 4),
        },
    )
    return result


def prove() -> int:
    """Build a synthetic film, make a known edit sequence, check the counts."""
    work = Path(tempfile.mkdtemp(prefix="rein-long-footage-"))
    sources = work / "sources"
    sources.mkdir()
    _build_clip(sources / "a.mp4", seconds=6, source="testsrc2", frequency=440, size="960x540")
    _build_clip(sources / "b.mp4", seconds=4, source="testsrc", frequency=550, size="960x540")
    _build_clip(sources / "c.mp4", seconds=5, source="testsrc2", frequency=660, size="960x540")

    film = work / "film"
    made = _cli(
        ["new", film, "--media", *(sources / name for name in ("a.mp4", "b.mp4", "c.mp4")),
         "--size", "960x540", "--fps", "30"]
    )
    if made.returncode != 0:
        raise SystemExit(f"rein new failed:\n{made.stderr.strip()}")
    project = film / "project.json"

    doc = load_project(project)
    clip_ids = [clip.id for clip in doc.tracks[0].clips]
    if len(clip_ids) != 3:
        raise SystemExit(f"the first cut laid {len(clip_ids)} clips, expected 3")
    a, b, c = clip_ids
    track = doc.tracks[0].id

    journal = work / "attempts.jsonl"
    session = EditSession(project, author="prover", approve=lambda op, args: op != "set_speed")
    sequence = [
        ("set_fade", {"track": track, "clip_id": a, "fade_in": 0.5}),
        ("set_fade", {"track": track, "clip_id": c, "fade_out": 0.5}),
        ("trim_clip", {"track": track, "clip_id": c, "source_out": "3s"}),
        # the approve callback above refuses every set_speed: a declined proposal
        ("set_speed", {"track": track, "clip_id": c, "speed": 2.0}),
        ("batch", {"ops": [
            {"op": "set_fade", "args": {"track": track, "clip_id": a, "fade_out": 0.6}},
            {"op": "set_fade", "args": {"track": track, "clip_id": b, "fade_in": 0.4}},
        ]}),
        # a clip that is not there: refused by the resolver before any write
        ("remove_clip", {"track": track, "clip_id": "take-missing"}),
        ("remove_clip", {"track": track, "clip_id": c}),
    ]
    for op, args in sequence:
        result = _attempt(session, journal, op, args)
        print(f"  {op:<12} {'ok' if result.get('ok') else (result.get('error') or {}).get('code')}")
    undone = _undo(session, journal)
    print(f"  {'undo':<12} {'ok' if undone.get('ok') else (undone.get('error') or {}).get('code')}")

    # 5 edits landed (one batch = one record), 1 undo reversed one of them, 2 of
    # the 7 proposals were refused, so the journal holds 7 edit attempts + 1 undo.
    expected = {
        "proposed": 7,
        "refused": 2,
        "accepted": 5,
        "reversed": 1,
        "live": 4,
        "records": 6,
        "steps": 6,
        "mismatch": None,
    }
    data = collect(project, attempts=journal, reindex=True)
    print()
    code = print_report(data)
    edits = data["edits"]
    actual = {key: edits[key] for key in expected}

    print("\n  prove       expected vs actual")
    bad = False
    for key, want in expected.items():
        got = actual[key]
        mark = "ok " if got == want else "BAD"
        if got != want:
            bad = True
        print(f"              {mark} {key:<10} expected {want!r}, got {got!r}")
    if not data["render"].get("ok"):
        bad = True
        print("              BAD render verdict is not clean")
    print(f"              artefact {work}")
    return 1 if bad or code != 0 else 0


# -- entry ------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Measure a long-footage edit: footage, index, edits, render, look verdict."
    )
    parser.add_argument("project", nargs="?", help="project directory or project.json")
    parser.add_argument("--attempts", metavar="JSONL",
                        help="journal of attempted edits, to count the refused ones")
    parser.add_argument("--reindex", action="store_true",
                        help="force a full index build — the number worth quoting")
    parser.add_argument("--no-index", action="store_true", help="skip indexing")
    parser.add_argument("--no-render", action="store_true", help="skip the render and its check")
    parser.add_argument("--out", help="where to write the render (default .rein/report/out.mp4)")
    parser.add_argument("--check", metavar="FILE",
                        help="check an existing render instead of making one")
    parser.add_argument("--json", action="store_true", help="print the measurements as JSON")
    parser.add_argument("--prove", action="store_true",
                        help="build a synthetic film and check the report's own counts")
    args = parser.parse_args(argv)

    if args.prove:
        return prove()
    if not args.project:
        parser.error("give a project, or --prove")

    target = Path(args.project)
    project = target if target.suffix == ".json" else target / "project.json"
    if not project.exists():
        raise SystemExit(f"no project at {project}")

    data = collect(
        project,
        attempts=Path(args.attempts) if args.attempts else None,
        reindex=args.reindex,
        do_index=not args.no_index,
        render_out=Path(args.out) if args.out else None,
        do_render=not args.no_render,
        check=Path(args.check) if args.check else None,
    )
    if args.json:
        print(json.dumps(data, indent=2))
        ok = data["project"]["ok"] and data["render"].get("ok", True) and not data["edits"]["mismatch"]
        return 0 if ok else 1
    return print_report(data)


if __name__ == "__main__":
    raise SystemExit(main())
