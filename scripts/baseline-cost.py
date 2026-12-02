#!/usr/bin/env python3
"""P6 — the cost baseline: seconds of work per minute of footage.

Why this exists
---------------
The load-bearing claim is that an agent can cut a *long* recording. Until now
every number in the repo came from a 15 s or 60 s film, so "fast" and "slow" had
nothing to be fast or slow against, and `docs/index.md` carried a budget ("1 h
video < 6 min") that had never been measured. This script measures the two costs
that scale with footage — index and render — on a known synthetic film, and
reduces both to seconds per minute, which is the only form in which a longer
recording is an arithmetic claim instead of a hope.

What it measures
----------------
One synthetic film per duration (default 60, 180 and 360 s): a macOS `say`
speech bed looped under a moving `testsrc2` picture, muxed at 960x540/30. The
speech matters — whisper's cost on a sine tone is not whisper's cost on speech,
and a tone also makes it hallucinate words that are not there. For each film:

  rein index --force   the whole pipeline: probe, audio decode, whisper
                       `small.en`, silencedetect, scene detect, the 2 fps frame
                       cache, the beat grid, FTS
  rein index           the same project again, unchanged: the cache path
  rein render          EDL -> FFmpeg encode of the whole film
  rein look --file     the artefact's verdict

Gates (exit 1 when one fails): every build reports `built`, transcribed the
speech (words > 0 — the check is skipped for `--audio tone`, whose numbers are
not comparable) and populated the frame cache at 2 x duration; index
wall-clock grows with duration (>= 1.5x from the shortest to the longest film —
a flat line means the cache answered instead of the pipeline); the unchanged
re-index reports `cached` and costs under half the build; every render probes at
the requested duration and `look --file` passes with no errors.

`--self-test` feeds fabricated good and bad rows through the same gate functions
and exits 0 only when every gate rejects its bad case. A check that has never
fired is not known to work.

Usage
-----
  .venv/bin/python scripts/baseline-cost.py                 # 60/180/360 s
  .venv/bin/python scripts/baseline-cost.py --durations 60 120
  .venv/bin/python scripts/baseline-cost.py --audio tone     # no macOS `say`
  .venv/bin/python scripts/baseline-cost.py --gate-index-s-per-min 90
  .venv/bin/python scripts/baseline-cost.py --self-test
  .venv/bin/python scripts/baseline-cost.py --report docs/baseline-cost.json

Work dir: `~/.cache/rein-baseline` — wiped at the start of every run, kept
after it (the films are the artefact, and an EXIT trap that removes them is how
`smoke-e2e.sh` lost theirs once).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

try:  # the index extra, or a bare wheel: the report must not lie about the model
    from rein.indexer import DEFAULT_MODEL as _WHISPER_DEFAULT
except Exception:  # pragma: no cover - only on an install without the extra
    _WHISPER_DEFAULT = "small.en"

MODEL = os.environ.get("REIN_WHISPER_MODEL") or _WHISPER_DEFAULT
# Overridable so a second model's sweep does not wipe the first model's films.
# expanduser: the shell does not expand `~` inside a VAR=value assignment.
WORK = Path(
    os.path.expanduser(
        os.environ.get("REIN_BASELINE_DIR") or "~/.cache/rein-baseline"
    )
)
SIZE = "960x540"
FPS = 30

SPEECH = """\
Before we start, a word about the shape of the cut. A long recording arrives as
one unbroken block, and the work is deciding which seconds survive. The order of
the material matters more than the polish of each piece, because a viewer
forgives a rough transition long before they forgive a sentence that arrives in
the wrong place.

Every edit in this film is one we can name, and every one of them can be taken
back. That is the difference between a tool you can trust and a tool you have to
watch. When a rejected edit is refused with a reason, the reason is part of the
record, so a mistake becomes a fact about the project instead of a mystery about
the software.

Here is the part that is easy to forget. The machine does not know which two
minutes carry the argument, and it does not need to. It knows where the pauses
are, where the shots change, and where the words lie on the timeline, and from
that map it can offer a cut. You keep the judgement, and the map keeps the cost.
"""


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
        raise SystemExit(
            f"rein {' '.join(str(a) for a in args)} failed:\n{(proc.stderr or proc.stdout).strip()}"
        )
    return proc


def _ffmpeg(args: Sequence[str], what: str) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(f"ffmpeg failed building {what}:\n{proc.stderr.strip()}")


def _probe(path: Path) -> dict[str, Any]:
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(f"ffprobe failed on {path}:\n{proc.stderr.strip()}")
    payload = json.loads(proc.stdout)
    video = next((s for s in payload["streams"] if s.get("codec_type") == "video"), {})
    audio = next((s for s in payload["streams"] if s.get("codec_type") == "audio"), {})
    num, _, den = (video.get("avg_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den) if float(den or 0) else 0.0
    return {
        "duration_s": round(float(payload["format"].get("duration") or 0.0), 3),
        "width": video.get("width"),
        "height": video.get("height"),
        "fps": round(fps, 3),
        "frames": int(video.get("nb_frames") or 0) or None,
        "vcodec": video.get("codec_name"),
        "acodec": audio.get("codec_name"),
        "bytes": int(payload["format"].get("size") or 0),
    }


def _host() -> dict[str, Any]:
    cpu = subprocess.run(
        ["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True
    ).stdout.strip()
    ffmpeg = subprocess.run(
        ["ffmpeg", "-version"], capture_output=True, text=True
    ).stdout.splitlines()[0:1]
    return {
        "machine": platform.machine(),
        "cpu": cpu or platform.processor(),
        "os": platform.platform(),
        "ffmpeg": ffmpeg[0] if ffmpeg else None,
        "python": platform.python_version(),
    }


# -- footage ----------------------------------------------------------------


def _speech_bed(path: Path) -> Path:
    """One AIFF of the script read aloud; looped later, so its length is free."""
    text = path.with_suffix(".txt")
    text.write_text(SPEECH, encoding="utf-8")
    for voice in ("-v Samantha", "-v Alex"):
        args = ["say", *voice.split(), "-r", "175", "-f", str(text), "-o", str(path)]
        proc = subprocess.run(args, capture_output=True, text=True)
        if proc.returncode == 0 and path.exists() and path.stat().st_size:
            return path
    proc = subprocess.run(
        ["say", "-r", "175", "-f", str(text), "-o", str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0 or not path.exists():
        raise SystemExit(f"`say` could not build the speech bed:\n{proc.stderr.strip()}")
    return path


def _build_film(path: Path, *, seconds: int, bed: Path, audio: str) -> Path:
    """A film of exactly `seconds`: moving picture + looped speech (or a tone)."""
    if audio == "speech":
        audio_in = ["-stream_loop", "-1", "-i", str(bed)]
        audio_map = ["-c:a", "aac", "-b:a", "96k"]
    else:
        audio_in = ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000"]
        audio_map = ["-c:a", "aac", "-b:a", "96k"]
    _ffmpeg(
        [
            *audio_in,
            "-f", "lavfi", "-i", f"testsrc2=size={SIZE}:rate={FPS}",
            "-map", "0:a", "-map", "1:v",
            "-t", str(seconds),
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            *audio_map,
            str(path),
        ],
        path.name,
    )
    facts = _probe(path)
    # the footage is the control: a source that is not the length asked for
    # would make every per-minute number silently wrong
    if abs(facts["duration_s"] - seconds) > 0.1:
        raise SystemExit(f"{path.name} is {facts['duration_s']}s, expected {seconds}s")
    return path


# -- measuring --------------------------------------------------------------

_INDEXED = re.compile(
    r"^indexed (?P<id>\S+): (?P<duration>[\d.]+)s\s+"
    r"(?P<words>\d+) words\s+(?P<shots>\d+) shots\s+"
    r"(?P<silences>\d+) silences\s+(?P<chapters>\d+) chapters\s+"
    r"(?P<beats>\d+) beats\s+(?P<frames>\d+) frames$"
)
_ELAPSED = re.compile(r"^index: (?P<db>.+)\s+\((?P<elapsed>[\d.]+)s\)$")
_CACHED = re.compile(r"^cached: (?P<ids>.+)$")


def _parse_index(stdout: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "status": "built" if re.search(r"^indexed ", stdout, re.M) else "cached",
        "rows": [], "elapsed_s": None, "cached_ids": None, "db": None,
    }
    for line in stdout.splitlines():
        if match := _INDEXED.match(line):
            out["rows"].append({k: (float(v) if k == "duration" else int(v))
                                for k, v in match.groupdict().items() if k != "id"})
        elif match := _ELAPSED.match(line):
            out["elapsed_s"] = float(match.group("elapsed"))
            out["db"] = match.group("db").strip()
        elif match := _CACHED.match(line):
            out["cached_ids"] = match.group("ids").strip()
    return out


def _look(project: Path, output: Path) -> dict[str, Any]:
    proc = _cli(["look", project, "--file", output, "--json"])
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        payload = {}
    issues = payload.get("issues") or []
    return {
        "ok": bool(payload.get("ok")) and proc.returncode == 0,
        "exit": proc.returncode,
        "errors": [i for i in issues if i.get("severity") == "error"],
        "warnings": [i for i in issues if i.get("severity") != "error"],
        "loudness": payload.get("loudness"),
        "facts": payload.get("facts") or {},
    }


def measure(seconds: int, *, bed: Path, audio: str) -> dict[str, Any]:
    film = WORK / f"film-{seconds}s"
    film.mkdir(parents=True, exist_ok=True)
    source = _build_film(film / "source.mp4", seconds=seconds, bed=bed, audio=audio)

    project = film / "project.json"
    made = _cli(["new", film, "--media", source, "--size", SIZE, "--fps", FPS])
    if made.returncode != 0:
        raise SystemExit(f"rein new failed for {seconds}s:\n{(made.stderr or made.stdout).strip()}")

    started = time.monotonic()
    forced = _cli(["index", project, "--force"])
    index_wall = time.monotonic() - started
    if forced.returncode != 0:
        raise SystemExit(f"rein index --force failed for {seconds}s:\n{(forced.stderr or forced.stdout).strip()}")
    index = _parse_index(forced.stdout)

    started = time.monotonic()
    again = _cli(["index", project])
    cached_wall = time.monotonic() - started
    if again.returncode != 0:
        raise SystemExit(f"rein index (cached) failed for {seconds}s:\n{(again.stderr or again.stdout).strip()}")
    cached = _parse_index(again.stdout)

    output = film / "out.mp4"
    started = time.monotonic()
    rendered = _cli(["render", project, "-o", output])
    render_wall = time.monotonic() - started
    if rendered.returncode != 0 or not output.exists() or not output.stat().st_size:
        tail = (rendered.stderr or rendered.stdout or "").strip().splitlines()[-5:]
        raise SystemExit(f"rein render failed for {seconds}s:\n" + "\n".join(tail))

    facts = _probe(output)
    row: dict[str, Any] = {
        "duration_s": seconds,
        "audio": audio,
        "source": {"path": str(source), "bytes": source.stat().st_size,
                   "probe": _probe(source)},
        "index": {
            "wall_s": round(index_wall, 3),
            "status": index["status"],
            "internal_s": index["elapsed_s"],
            "words": sum(r["words"] for r in index["rows"]),
            "shots": sum(r["shots"] for r in index["rows"]),
            "silences": sum(r["silences"] for r in index["rows"]),
            "chapters": sum(r["chapters"] for r in index["rows"]),
            "beats": sum(r["beats"] for r in index["rows"]),
            "frames": sum(r["frames"] for r in index["rows"]),
        },
        "reindex": {
            "wall_s": round(cached_wall, 3),
            "status": cached["status"],
            "cached_ids": cached["cached_ids"],
        },
        "render": {
            "wall_s": round(render_wall, 3),
            "path": str(output),
            "bytes": output.stat().st_size,
            "probe": facts,
            "look": _look(project, output),
        },
    }
    row["index_s_per_min"] = round(row["index"]["wall_s"] / (seconds / 60), 3)
    row["render_s_per_min"] = round(
        row["render"]["wall_s"] / (max(facts["duration_s"], 0.001) / 60), 3
    )
    return row


# -- gates ------------------------------------------------------------------


def gate_row(row: dict[str, Any]) -> list[str]:
    """Everything that must be true of one measurement to be about the pipeline."""
    out: list[str] = []
    seconds = row["duration_s"]
    index = row["index"]

    if index.get("status") != "built":
        out.append(f"{seconds}s: index status {index.get('status')!r}, expected 'built' (a cached run proves nothing)")
    if row.get("audio", "speech") == "speech" and not index.get("words"):
        out.append(f"{seconds}s: 0 words — whisper did not transcribe the speech bed")
    want_frames = 2 * seconds
    if abs(int(index.get("frames") or 0) - want_frames) > 2:
        out.append(f"{seconds}s: {index.get('frames')} cached frames, expected {want_frames} at 2 fps")
    if not index.get("wall_s"):
        out.append(f"{seconds}s: index wall clock is zero")

    reindex = row["reindex"]
    if reindex.get("status") != "cached":
        out.append(f"{seconds}s: second index run re-indexed ({reindex.get('status')!r}); the sha256 cache did not answer")
    if not reindex.get("cached_ids"):
        out.append(f"{seconds}s: second index run printed no `cached:` line")
    elif reindex["wall_s"] >= index["wall_s"] / 2:
        out.append(
            f"{seconds}s: unchanged re-index cost {reindex['wall_s']}s against a "
            f"{index['wall_s']}s build — not the cache path"
        )

    render = row["render"]
    probe = render["probe"]
    if abs(probe["duration_s"] - seconds) > 0.2:
        out.append(f"{seconds}s: render probes {probe['duration_s']}s, expected {seconds}s")
    if probe["width"] != 960 or probe["height"] != 540:
        out.append(f"{seconds}s: render is {probe['width']}x{probe['height']}, expected 960x540")
    if not probe.get("acodec"):
        out.append(f"{seconds}s: render has no audio stream")
    look = render["look"]
    if not look.get("ok"):
        codes = ", ".join(issue.get("code", "?") for issue in look.get("errors") or [])
        out.append(f"{seconds}s: `look --file` refused the artefact (exit {look.get('exit')}) {codes}".strip())
    return out


def gate_scaling(rows: list[dict[str, Any]]) -> list[str]:
    """A baseline needs a slope: if cost does not grow with footage, nothing ran."""
    if len(rows) < 2:
        return []
    fastest = min(rows, key=lambda r: r["duration_s"])
    slowest = max(rows, key=lambda r: r["duration_s"])
    ratio = slowest["index"]["wall_s"] / max(fastest["index"]["wall_s"], 1e-6)
    if ratio < 1.5:
        return [
            f"index time barely moved between {fastest['duration_s']}s and "
            f"{slowest['duration_s']}s of footage ({ratio:.2f}x) — the pipeline did not run"
        ]
    return []


def gate_ceiling(rows: list[dict[str, Any]], ceiling: float) -> list[str]:
    return [
        f"{row['duration_s']}s: {row['index_s_per_min']:.1f}s of index per minute "
        f"of footage exceeds the {ceiling:g}s ceiling"
        for row in rows
        if row["index_s_per_min"] > ceiling
    ]


# -- self-test --------------------------------------------------------------


def _good_row(seconds: int = 60) -> dict[str, Any]:
    return {
        "duration_s": seconds,
        "audio": "speech",
        "index": {"wall_s": 20.0, "status": "built", "words": 140, "frames": 2 * seconds,
                  "shots": 3, "silences": 2, "chapters": 1, "beats": 100},
        "reindex": {"wall_s": 0.4, "status": "cached", "cached_ids": "take"},
        "render": {
            "wall_s": 3.0, "probe": {"duration_s": float(seconds), "width": 960,
                                     "height": 540, "acodec": "aac"},
            "look": {"ok": True, "exit": 0, "errors": [], "warnings": []},
        },
        "index_s_per_min": 20.0,
        "render_s_per_min": 3.0,
    }


def self_test() -> int:
    """Every gate must reject its bad case, or the gates are decoration."""
    good = _good_row()
    cases: list[tuple[str, Any]] = []

    def bad(fn):
        row = json.loads(json.dumps(good))
        fn(row)
        return row

    cases.append(("index not built", bad(lambda r: r["index"].update(status="cached"))))
    cases.append(("no words", bad(lambda r: r["index"].update(words=0))))
    cases.append(("frame cache short", bad(lambda r: r["index"].update(frames=20))))
    cases.append(("re-index rebuilt", bad(lambda r: r["reindex"].update(status="built"))))
    cases.append(("re-index not cached", bad(lambda r: r["reindex"].update(wall_s=19.0))))
    cases.append(("render truncated", bad(lambda r: r["render"]["probe"].update(duration_s=30.0))))
    cases.append(("render silent", bad(lambda r: r["render"]["probe"].update(acodec=None))))
    cases.append(("look refused", bad(lambda r: r["render"]["look"].update(ok=False, exit=1,
                                                                          errors=[{"code": "FROZEN_SPAN"}]))))

    failed = False
    if gate_row(good):
        print("  BAD good row was refused:", gate_row(good))
        failed = True
    for name, row in cases:
        problems = gate_row(row)
        mark = "ok " if problems else "BAD"
        if not problems:
            failed = True
        print(f"  {mark} {name:<22} {problems[0] if problems else 'NOT CAUGHT'}")

    flat = [_good_row(60), dict(_good_row(360), index={"wall_s": 21.0})]
    problems = gate_scaling(flat)
    print(f"  {'ok ' if problems else 'BAD'} {'flat index curve':<22} {problems[0] if problems else 'NOT CAUGHT'}")
    failed = failed or not problems

    slow = [dict(good, index_s_per_min=120.0)]
    problems = gate_ceiling(slow, 90.0)
    print(f"  {'ok ' if problems else 'BAD'} {'ceiling':<22} {problems[0] if problems else 'NOT CAUGHT'}")
    failed = failed or not problems

    print("self-test:", "FAILED" if failed else "every gate fires")
    return 1 if failed else 0


# -- reporting --------------------------------------------------------------


def _print_table(rows: list[dict[str, Any]]) -> None:
    print()
    print("  footage   source   index          per min   re-index   render         per min   verdict")
    for row in rows:
        index = row["index"]
        render = row["render"]
        rt_index = row["duration_s"] / max(index["wall_s"], 1e-6)
        out_s = render["probe"]["duration_s"] or 0.0
        rt_render = out_s / max(render["wall_s"], 1e-6)
        verdict = "clean" if render["look"]["ok"] else "FAIL"
        print(
            f"  {row['duration_s']:>4}s    "
            f"{row['source']['bytes'] / 1e6:>5.1f}M "
            f"{index['wall_s']:>7.2f}s ({rt_index:>5.1f}x) "
            f"{row['index_s_per_min']:>8.1f}s "
            f"{row['reindex']['wall_s']:>6.2f}s "
            f"{render['wall_s']:>7.2f}s ({rt_render:>5.1f}x) "
            f"{row['render_s_per_min']:>8.1f}s "
            f"{verdict}"
        )
    longest = max(rows, key=lambda r: r["duration_s"])
    per_min = sorted(round(row["index_s_per_min"], 1) for row in rows)
    render_min = sorted(round(row["render_s_per_min"], 1) for row in rows)
    print(
        f"\n  index  {per_min[0]:.1f}-{per_min[-1]:.1f}s per minute of footage "
        f"({longest['duration_s']}s film: {longest['index']['wall_s']:.1f}s of work)"
    )
    print(f"  render {render_min[0]:.1f}-{render_min[-1]:.1f}s per minute of output")
    # The longest film carries the least fixed overhead (interpreter start, model
    # load), so its per-minute figure is the one to extrapolate from.
    print(
        f"  a 60-minute recording at that rate: index "
        f"{longest['index_s_per_min'] * 60 / 60:.1f} min, render "
        f"{longest['render_s_per_min'] * 60 / 60:.1f} min"
    )
    print(f"  model  {MODEL}; artefacts under {WORK}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Measure index and render cost per minute of footage on a synthetic film."
    )
    parser.add_argument("--durations", type=int, nargs="+", default=[60, 180, 360],
                        help="footage lengths in seconds (default 60 180 360)")
    parser.add_argument("--audio", choices=("speech", "tone"), default="speech",
                        help="speech bed (macOS `say`) or a 440 Hz tone")
    parser.add_argument("--gate-index-s-per-min", type=float, default=None,
                        help="fail when index costs more than this per minute of footage")
    parser.add_argument("--report", metavar="PATH", help="write the measurements as JSON")
    parser.add_argument("--self-test", action="store_true",
                        help="prove every gate rejects a bad row, then exit")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    durations = sorted(set(args.durations))
    if not durations or min(durations) < 5:
        parser.error("--durations wants lengths in seconds, at least 5")

    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True, exist_ok=True)
    bed = _speech_bed(WORK / "bed.aiff") if args.audio == "speech" else WORK / "bed.aiff"
    print(f"work {WORK}, source {SIZE}@{FPS}, audio {args.audio}, whisper {MODEL}")

    rows: list[dict[str, Any]] = []
    for seconds in durations:
        print(f"  {seconds}s: building, indexing, rendering …", flush=True)
        rows.append(measure(seconds, bed=bed, audio=args.audio))

    _print_table(rows)

    problems: list[str] = []
    for row in rows:
        problems.extend(gate_row(row))
    problems.extend(gate_scaling(rows))
    if args.gate_index_s_per_min is not None:
        problems.extend(gate_ceiling(rows, args.gate_index_s_per_min))

    report = {
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "work_dir": str(WORK),
        "host": _host(),
        "source": {"video": f"testsrc2 {SIZE}@{FPS} libx264", "audio": args.audio,
                   "whisper_model": MODEL},
        "rows": rows,
        "gates": {"passed": not problems, "problems": problems},
    }
    if args.report:
        target = Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"  report {target}")

    if problems:
        print("\n  GATES FAILED")
        for problem in problems:
            print(f"    {problem}")
        return 1
    print("  gates: every check held")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())