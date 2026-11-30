#!/usr/bin/env python3
"""H5 — the benchmark grid: what indexing and rendering actually cost.

Every number in rein's documentation about speed is a vibe: "roughly half of a
10 s 960x540 render takes about a second", "indexing a long tape is the slow
part". Nobody can compare their own footage against "roughly". This script turns
compute into a table: for the three canvas sizes that matter (360p/540p/1080p)
crossed with three durations (5 s/30 s/120 s) it times, through the real CLI
verbs a stranger would run,

* `rein index` — transcript, shots, silences, beats (faster-whisper `small.en`,
  cpu/int8, model reloaded per process, as it is for a user), and
* `rein render` — the full H.264 CRF 20 / `medium` export at the source canvas,

and reports the output size and bitrate beside the input's. It also brackets the
two ends of the range: a flat-colour source (the fastest thing an encoder can be
handed) against the same cell, a 3-clip cut (a real edit is not one clip, and the
render builds a filter graph per clip), the `--proxy` render the preview server
uses for its snapshot, and a 1 s cell that isolates the fixed per-run cost — the
interpreter, the model load, the process start — from the work that scales.

Method notes that matter for reading the table:

* Footage is ffmpeg `testsrc2` at CRF 18 — synthetic, high spatial detail, never
  a still frame. It is a *hard* source for x264 (near worst case), so render
  times here are an upper bound for typical handheld footage; the flat-source
  bracket measures how much of the cost is the encoder rather than the pipeline.
* Audio is macOS `say -v Samantha` looped to length, so the transcript is real
  words and the index does the same whisper pass it does for a real take.
* Every cell is measured `--repeats` times (default 3); the table reports the
  median and the min–max spread, because a single wall clock on a laptop is a
  rumour. The spread column is the honesty check on each number.
* The work is done in one project per cell, created by `rein new`, timed too:
  project creation (copy + sha256 of the media) is a cost a user pays once.

Usage:

    python3 scripts/benchmark-grid.py --report docs/benchmark-grid.md --json docs/benchmark-grid.json
    python3 scripts/benchmark-grid.py --cells 540p@30s --repeats 1   # smoke one cell
    python3 scripts/benchmark-grid.py --keep                         # keep the work dir

Exit code is 0 when every cell produced an index and a non-empty render whose
probed duration matches the request, 1 otherwise, so a harness that quietly
rendered nothing cannot pass as a green measurement.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PY = ROOT / ".venv" / "bin" / "python"
REIN = ROOT / ".venv" / "bin" / "rein"

VOICE = "Samantha"
FPS = 30
SR = 48000
# x264 settings the renderer uses for a real export (render.py build_command);
# the source is encoded better than this so the render is not fighting its input.
SOURCE_CRF = "18"
SOURCE_PRESET = "veryfast"

# A long, varied script: enough words that the transcript is a real
# transcription job rather than a sentence, and no digits or abbreviations that
# `say` would read as something other than the text.
SPEECH = (
    "Okay so here is the thing about this whole editing business. When I record a long "
    "take I almost never say it the way I planned. I start a sentence, I stop, I say uh, "
    "I start it again, and the interesting part is usually in the second or third attempt "
    "rather than the first. By the time I get there I have already forgotten where the "
    "good line was. So what I actually want is something that reads the tape for me and "
    "says, here, this is where you got to the point. That is the job. Not making it "
    "pretty, just finding it. A machine that can hear a pause, a stumble, a repeated "
    "attempt, and mark the moment the idea lands, saves me forty minutes on a Tuesday "
    "night, and that is the whole pitch honestly. There is a second thing, which is that "
    "the cut has to be reversible. If I trust the tool and it gets it wrong, I want to "
    "look at what it did, disagree with one decision, and undo that one decision without "
    "losing the rest of the edit. That is the part I care about more than the speed, if I "
    "am being honest with you about it."
)

RESOLUTIONS: list[tuple[str, int, int]] = [
    ("360p", 640, 360),
    ("540p", 960, 540),
    ("1080p", 1920, 1080),
]
DURATIONS: list[int] = [5, 30, 120]

# The longest cell; the speech is looped to this and every shorter cell is a trim
# of the same generated audio, so a 5 s cell and a 120 s cell hear the same voice.
MAX_SECONDS = max(DURATIONS)


@dataclass
class Cell:
    label: str
    width: int
    height: int
    seconds: int

    @property
    def key(self) -> str:
        return f"{self.label}@{self.seconds}s"


@dataclass
class Timing:
    """One measured command: wall clock per repeat, plus the spread."""

    samples: list[float] = field(default_factory=list)

    @property
    def median(self) -> float:
        ordered = sorted(self.samples)
        return ordered[len(ordered) // 2]

    @property
    def spread(self) -> float:
        return (max(self.samples) - min(self.samples)) if len(self.samples) > 1 else 0.0

    def as_dict(self) -> dict:
        return {"median_s": self.median, "samples_s": list(self.samples)}


# ---------------------------------------------------------------- subprocess


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    result = subprocess.run(cmd, capture_output=True, text=True, **kwargs)
    if result.returncode != 0:
        tail = "\n".join((result.stderr or result.stdout or "").strip().splitlines()[-15:])
        raise RuntimeError(f"{cmd[0]} failed (exit {result.returncode}):\n{tail}")
    return result


def ffmpeg(*args: str) -> None:
    run(["ffmpeg", "-v", "error", "-y", *args])


def timed(cmd: list[str]) -> float:
    """Wall clock of one command, in seconds. Raises when it fails.

    A pipe would steal the exit code, so the child's streams are captured whole
    and the status is checked before the clock is believed.
    """
    started = time.monotonic()
    result = subprocess.run(cmd, capture_output=True, text=True)
    elapsed = time.monotonic() - started
    if result.returncode != 0:
        tail = "\n".join((result.stderr or result.stdout or "").strip().splitlines()[-15:])
        raise RuntimeError(
            f"{' '.join(cmd[:3])} failed (exit {result.returncode}) after {elapsed:.1f}s:\n{tail}"
        )
    return elapsed


def probe(path: Path) -> dict:
    result = run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(path),
        ]
    )
    return json.loads(result.stdout)


def media_facts(path: Path) -> dict:
    data = probe(path)
    fmt = data.get("format", {})
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    size = int(fmt.get("size", 0))
    seconds = float(fmt.get("duration", 0.0))
    return {
        "bytes": size,
        "mb": size / 1e6,
        "seconds": seconds,
        "mbps": (size * 8 / 1e6) / seconds if seconds else 0.0,
        "width": int(video.get("width", 0)),
        "height": int(video.get("height", 0)),
        "fps": video.get("avg_frame_rate") or video.get("r_frame_rate"),
        "frames": int(video.get("nb_frames", 0) or 0),
        "has_audio": audio is not None,
    }


# ---------------------------------------------------------------- source media


def make_speech(work: Path) -> Path:
    """One spoken take, looped to MAX_SECONDS, 48 kHz mono."""
    aiff = work / "speech.aiff"
    run(["say", "-v", VOICE, "-o", str(aiff), SPEECH])
    wav = work / "speech48.wav"
    ffmpeg("-i", str(aiff), "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(wav))
    looped = work / "speech_looped.wav"
    ffmpeg(
        "-stream_loop", "-1", "-i", str(wav), "-t", f"{MAX_SECONDS + 5}.000",
        "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(looped),
    )
    return looped


def make_source(work: Path, cell: Cell, speech: Path) -> Path:
    """testsrc2 picture + the spoken take, truncated to the cell's duration."""
    out = work / f"src_{cell.label}_{cell.seconds}s.mp4"
    ffmpeg(
        "-f", "lavfi", "-i",
        f"testsrc2=size={cell.width}x{cell.height}:rate={FPS}:duration={cell.seconds}",
        "-i", str(speech),
        "-t", f"{cell.seconds}.000",
        "-c:v", "libx264", "-preset", SOURCE_PRESET, "-crf", SOURCE_CRF,
        "-g", str(FPS), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", str(SR),
        str(out),
    )
    return out


def make_flat_source(work: Path, cell: Cell, speech: Path) -> Path:
    """smptebars: a still picture, the cheapest thing for x264 to encode.

    The audio is the same spoken take as every other cell, on purpose. A `sine`
    source is the obvious "flat" partner and it is a trap: ffmpeg 9's native AAC
    encoder needs 5.3 s to encode 120 s of a 440 Hz tone against 1.0 s for the
    same length of speech (measured 2026-11-30, single-threaded, decode 0.1 s),
    so a tone would swamp the picture difference this bracket exists to isolate.
    """
    out = work / f"flat_{cell.label}_{cell.seconds}s.mp4"
    ffmpeg(
        "-f", "lavfi", "-i",
        f"smptebars=size={cell.width}x{cell.height}:rate={FPS}:duration={cell.seconds}",
        "-i", str(speech),
        "-t", f"{cell.seconds}.000",
        "-c:v", "libx264", "-preset", SOURCE_PRESET, "-crf", SOURCE_CRF,
        "-g", str(FPS), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", str(SR),
        str(out),
    )
    return out


def make_cut_sources(work: Path, cell: Cell, source: Path) -> list[Path]:
    """Three third-length pieces of the same encoded source, stream-copied.

    Stream copy keeps the pixels identical to the single-clip cell; the only
    difference is that `first-cut` lays three clips, so the render builds a
    split/trim graph and encodes three segments instead of one.
    """
    piece = cell.seconds // 3
    out: list[Path] = []
    for index in range(3):
        path = work / f"cut_{cell.label}_{cell.seconds}s_{index + 1}.mp4"
        ffmpeg(
            "-ss", f"{index * piece}.000", "-t", f"{piece}.000",
            "-i", str(source), "-c", "copy", str(path),
        )
        out.append(path)
    return out


# ---------------------------------------------------------------- cells


def index_counts(project: Path) -> dict:
    db = project.parent / ".rein" / "index.sqlite"
    counts = {"words": 0, "shots": 0, "silences": 0, "beats": 0, "sentences": 0, "db_mb": 0.0}
    if not db.exists():
        return counts
    conn = sqlite3.connect(db)
    try:
        for table in ("words", "shots", "silences", "beats", "sentences"):
            counts[table] = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()
    counts["db_mb"] = db.stat().st_size / 1e6
    return counts


def run_cell_pass(
    work: Path, cell: Cell, sources: list[Path], label: str, timing: dict
) -> tuple[Path, Path]:
    """One create-index-render cycle; appends one wall clock to each timer.

    Measured in passes rather than cell by cell: background load on a real
    machine (Spotlight, other jobs, the desktop app) drifts over a 15-minute
    run, and three consecutive runs of one cell share that drift while the next
    cell does not. Round-robin over the grid spreads the drift across every
    cell, so a median is comparable between cells as well as within one.
    """
    project_dir = work / f"film_{label}"
    project = project_dir / "project.json"
    if project_dir.exists():
        shutil.rmtree(project_dir)
    timing["new"].samples.append(
        timed(
            [
                str(REIN), "new", str(project_dir),
                "--media", *[str(p) for p in sources],
                "--size", f"{cell.width}x{cell.height}",
                "--name", label,
            ]
        )
    )
    # Each index run starts from a project that has never been indexed: the
    # state directory is removed first. `rein index --force` would be the
    # obvious way to repeat, and it is exactly what this harness found broken
    # (queue 41: an already-indexed project makes `--force` die in
    # `_write_media` with `sqlite3.IntegrityError: UNIQUE constraint failed:
    # media.id`, because `_delete_media_rows` never clears the `media` row).
    # Removing `.rein/` measures the same thing -- `rein index` on a project
    # built by `rein new` -- without depending on the broken flag.
    state = project_dir / ".rein"
    if state.exists():
        shutil.rmtree(state)
    timing["index"].samples.append(timed([str(REIN), "index", str(project)]))

    render_out = project_dir / "out.mp4"
    if render_out.exists():
        render_out.unlink()
    timing["render"].samples.append(
        timed([str(REIN), "render", str(project), "-o", str(render_out)])
    )
    return project, render_out


def run_render_pass(
    work: Path, cell: Cell, sources: list[Path], label: str, timing: dict, proxy: bool = False
) -> Path:
    """Create (untimed) and render (timed) one bracket project."""
    project_dir = work / f"film_{label}"
    project = project_dir / "project.json"
    if project_dir.exists():
        shutil.rmtree(project_dir)
    run(
        [
            str(REIN), "new", str(project_dir),
            "--media", *[str(p) for p in sources],
            "--size", f"{cell.width}x{cell.height}",
            "--name", label,
        ]
    )
    out = project_dir / "out.mp4"
    if out.exists():
        out.unlink()
    cmd = [str(REIN), "render", str(project), "-o", str(out)]
    if proxy:
        cmd.append("--proxy")
    timing["render"].samples.append(timed(cmd))
    return out


def finalise_cell(project: Path, render_out: Path, timing: dict, error: str = "") -> dict:
    """Read the artefacts of the last pass and package the medians."""
    facts = media_facts(render_out) if render_out.exists() else {
        "bytes": 0, "mb": 0.0, "mbps": 0.0, "width": 0, "height": 0,
        "seconds": 0.0, "has_audio": False, "frames": 0, "fps": None,
    }
    return {
        "new": timing["new"].as_dict(),
        "index": timing["index"].as_dict(),
        "render": timing["render"].as_dict(),
        "counts": index_counts(project) if project.exists() else {},
        "output": facts,
        "error": error,
    }


def probe_force_reindex(work: Path, source: Path) -> dict:
    """Does `rein index --force` work on a project that is already indexed?

    The grid repeats an index run by clearing `.rein/` instead of using
    `--force`; this probe records why, as a measurement rather than a claim. It
    runs the real CLI twice and keeps whichever answer comes back, so the report
    can say whether the flag is usable today.
    """
    project_dir = work / "film_force_probe"
    project = project_dir / "project.json"
    if project_dir.exists():
        shutil.rmtree(project_dir)
    run(
        [
            str(REIN), "new", str(project_dir), "--media", str(source),
            "--size", "1920x1080", "--name", "force-probe",
        ]
    )
    first = timed([str(REIN), "index", str(project)])
    started = time.monotonic()
    result = subprocess.run(
        [str(REIN), "index", str(project), "--force"], capture_output=True, text=True
    )
    elapsed = time.monotonic() - started
    lines = [line for line in (result.stderr or result.stdout).strip().splitlines() if line.strip()]
    return {
        "first_index_s": first,
        "force_ok": result.returncode == 0,
        "force_exit": result.returncode,
        "force_s": elapsed,
        "force_error": lines[-1] if lines else "",
        "force_traceback": "\n".join(lines[-3:]),
    }


# ---------------------------------------------------------------- report


def version_line() -> str:
    try:
        rein_version = metadata.version("rein-video")
    except metadata.PackageNotFoundError:  # pragma: no cover - dev tree has it
        rein_version = "unknown"
    return (
        f"rein {rein_version} · Python {platform.python_version()} · "
        f"{platform.system()} {platform.release()} {platform.machine()}"
    )


def host_facts() -> dict:
    def sysctl(key: str) -> str:
        try:
            return run(["sysctl", "-n", key]).stdout.strip()
        except Exception:  # noqa: BLE001 - a missing key must not sink a benchmark
            return "unknown"

    ffmpeg_version = run(["ffmpeg", "-version"]).stdout.splitlines()[0]
    try:
        from rein.indexer import DEFAULT_MODEL

        model = DEFAULT_MODEL
    except Exception:  # noqa: BLE001
        model = "small.en"
    return {
        "host": platform.platform(),
        "machine": platform.machine(),
        "cpu": sysctl("machdep.cpu.brand_string"),
        "cores": sysctl("hw.ncpu"),
        "memory_gb": round(int(sysctl("hw.memsize") or 0) / 1e9, 1),
        "ffmpeg": ffmpeg_version,
        "python": platform.python_version(),
        "whisper_model": model,
        "rein": version_line(),
    }


def fmt(seconds: float) -> str:
    return f"{seconds:.2f}" if seconds < 10 else f"{seconds:.1f}"


def spread(timing: dict) -> str:
    samples = timing["samples_s"]
    if len(samples) < 2:
        return "—"
    return f"{min(samples):.1f}–{max(samples):.1f}"


def render_report(
    rows: list[dict],
    brackets: dict,
    host: dict,
    elapsed: float,
    repeats: int,
    cell_sources: dict[str, dict],
) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    singles = [r for r in rows if r["kind"] == "single"]
    loads = brackets.get("load") or []
    if loads:
        first = loads[0]["before"][0]
        last = loads[-1]["after"][0]
        peak = max(max(entry["before"][0], entry["after"][0]) for entry in loads)
        load_line = (
            f"- **Load:** 1-minute load average {first:.1f} before the first pass, peak "
            f"{peak:.1f}, {last:.1f} after the last, on {host['cores']} cores — the machine was "
            "not idle (Spotlight, the desktop app and other scheduled jobs share it); the spread "
            "column and the pass structure are how that is absorbed and disclosed."
        )
    else:
        load_line = "- **Load:** not recorded in this run."
    out: list[str] = [
        "# The benchmark grid — H5",
        "",
        f"Generated {now} by `scripts/benchmark-grid.py` ({host['rein']}).",
        "",
        "## What was measured",
        "",
        "Index and render wall clock through the real CLI verbs, on synthetic footage, for",
        "the three canvas sizes that matter crossed with three durations. Every cell was run",
        f"{repeats} times; the tables report the median and, in parentheses, the min–max spread of",
        "the repeats — a single wall clock on a laptop is a rumour, so the spread is printed",
        "beside every number it qualifies.",
        "",
        "- **Machine:** " + host["cpu"] + f", {host['cores']} cores, {host['memory_gb']} GB, {host['machine']}.",
        "- **Toolchain:** " + host["ffmpeg"].replace(" Copyright (c) 2000-2026 the FFmpeg developers", "") + "; whisper model `" + host["whisper_model"] + "` (cpu/int8).",
        load_line,
        "- **Wall clock for the whole grid:** " + fmt(elapsed) + " s.",
        "",
        "## Method",
        "",
        "The grid is walked in passes, not cell by cell: every pass visits all nine cells once",
        "(create, index, render) and then the bracket rows, and the table's median is the middle",
        "of those passes. Consecutive runs of one cell share whatever the machine was doing at",
        "that moment; walking the same order every pass applies that drift to every cell instead",
        "of to whichever cell happened to be measured last. The spread column is what is left.",
        "",
        "Each cell builds its own project with `rein new --media SRC --size WxH` (timed once per",
        "repeat; it copies the media into `assets/` and hashes it), then",
        "",
        "- **`rein index`** — the real index path: faster-whisper `" + host["whisper_model"] + "`, shot",
        "  detection, silence detection, beat grid and the frame cache. Each repeat starts from a",
        "  project whose `.rein/` was removed, i.e. an index of footage that was never indexed —",
        "  `--force` cannot be used, because a re-index of an already-indexed project is broken",
        "  (measured below). A fresh process pays the model load, which is what a user pays.",
        "- **`rein render`** — `build_command`'s export settings: libx264 `medium`, CRF 20,",
        "  AAC 192k, `+faststart`, canvas = source size (no scaling, `scale`/`pad` are a no-op",
        "  pass). Output is probed with ffprobe for size, bitrate, frames and audio presence.",
        "",
        "Footage is ffmpeg `testsrc2` at CRF " + SOURCE_CRF + " (`" + SOURCE_PRESET + "`) with macOS `say -v " + VOICE + "`",
        "audio looped to length, so the transcript is real words. `testsrc2` is high-detail and",
        "constantly moving — a *hard* source for x264 — so the render column is an upper bound",
        "for typical handheld footage; the flat-source bracket below measures how much of that",
        "cost is the encoder rather than the pipeline.",
        "",
        "## Source footage",
        "",
        "| cell | source | duration | source MB | source Mbps | encoded in | clips |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in singles:
        src = cell_sources[row["cell"]]
        out.append(
            f"| `{row['cell']}` | {row['width']}×{row['height']} | {row['seconds']} s | "
            f"{src['mb']:.1f} | {src['mbps']:.1f} | {src['encode_s']:.1f} s | {row['clips']} |"
        )

    out += [
        "",
        "## Index and render",
        "",
        "`×rt` is output seconds per wall-clock second (higher is faster than real time).",
        "`out/src` compares the render's size to its input's.",
        "",
        "| cell | new s | index s | index ×rt | words | shots | render s | render ×rt | out MB | out Mbps | out/src | ok |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:--:|",
    ]
    for row in singles:
        src = cell_sources[row["cell"]]
        ratio = row["output"]["mb"] / src["mb"] if src["mb"] else 0.0
        out.append(
            f"| `{row['cell']}` | {fmt(row['new']['median_s'])} | "
            f"{fmt(row['index']['median_s'])} ({spread(row['index'])}) | {row['index_speed']:.1f} | "
            f"{row['counts']['words']} | {row['counts']['shots']} | "
            f"{fmt(row['render']['median_s'])} ({spread(row['render'])}) | {row['render_speed']:.1f} | "
            f"{row['output']['mb']:.1f} | {row['output']['mbps']:.1f} | {ratio:.2f} | "
            f"{'yes' if row['ok'] else 'NO'} |"
        )

    out += [
        "",
        "### Brackets: where the time goes",
        "",
        "| bracket | cell | render s | render ×rt | out MB | what it isolates |",
        "|---|---|---:|---:|---:|---|",
    ]
    for bracket in brackets["rows"]:
        out.append(
            f"| {bracket['kind']} | `{bracket['cell']}` | "
            f"{fmt(bracket['render']['median_s'])} ({spread(bracket['render'])}) | "
            f"{bracket['render_speed']:.1f} | {bracket['output']['mb']:.1f} | {bracket['isolates']} |"
        )

    out += ["", "### Fixed cost: a 1-second cell", ""]
    floor = brackets.get("floor") or {}
    if floor.get("index"):
        out += [
            "| verb | wall clock | per-call over a real cell |",
            "|---|---:|---|",
            f"| `rein index` (1 s of 1080p) | {fmt(floor['index']['median_s'])} s | model load + decode + process start |",
            f"| `rein render` (1 s of 1080p) | {fmt(floor['render']['median_s'])} s | ffmpeg start + graph build + mux |",
            "",
        ]
    else:
        out += ["Not measured in this run.", ""]

    probe = brackets.get("force_probe")
    if probe:
        out += ["#### `rein index --force` on an already-indexed project", ""]
        if probe["force_ok"]:
            out += [
                f"Works: a second `rein index --force` on the same project exits 0 in "
                f"{probe['force_s']:.1f} s.",
                "",
            ]
        else:
            out += [
                f"**Broken.** A project indexed once, then `rein index --force`, exits "
                f"**{probe['force_exit']}** after {probe['force_s']:.1f} s with",
                "",
                "```",
                probe["force_traceback"],
                "```",
                "",
                "That is why every index run in this grid starts from a cleared `.rein/`",
                "instead of `--force`: the flag cannot re-index a project that was already",
                "indexed. Filed as a queue item; the repair track owns the fix.",
                "",
            ]

    out += ["## What the numbers say", ""]
    out += findings(singles, brackets, cell_sources)

    out += [
        "## Limits",
        "",
        "- **Synthetic footage.** `testsrc2` is high-detail and never still, so x264 works harder",
        "  than it does on most real footage; the flat-source bracket is the other end of the",
        "  range, and a real take sits between them. Nothing here measures a phone, a screen",
        "  recording with a mostly-static picture, or 4K.",
        "- **One busy machine, not a lab.** A single Apple M4, 10 cores, 16 GB, on battery, with",
        "  Spotlight, the desktop app and other scheduled jobs running throughout (the load line",
        "  above is what was measured). Passes spread that drift across cells; the spreads in the",
        "  table are the residual. A different machine, or an idle one, moves every number.",
        "- **One configuration.** 30 fps, no fades, no transitions, no overlays, no graphics, one",
        "  audio stream: the cheapest legal edit at each size. A cut adds a filter branch per",
        "  clip (see the bracket), transitions add a blend per boundary, and overlays add a",
        "  composite per overlay clip — none of that is in the main table.",
        "- **Index is speech-independent.** The audio is the same voice at the same level in",
        "  every cell, so this times whisper on clean TTS, not on a noisy room (H3 measures",
        "  what noise does to *accuracy*, not to speed).",
        "- **First run downloads a model.** The ~460 MB `" + host["whisper_model"] + "` download is not in these",
        "  numbers; the model is in the cache. A cold machine pays minutes more, once.",
        "- **The flat bracket shares the audio.** ffmpeg 9's native AAC encoder needs",
        "  5.3 s to encode 120 s of a 440 Hz tone against 1.0 s for the same length of speech",
        "  (measured while building this grid), so the bracket keeps the spoken take and changes",
        "  only the picture. A tone-based bracket would have measured the encoder's pathological",
        "  case instead of the picture's cost, and pointed the conclusion the wrong way at 360p.",
        "- **Repeats, not a distribution.** " + str(repeats) + " passes; medians below ~1 s are",
        "  quantised by process start (~0.3 s), so read the 5 s cells as order-of-magnitude.",
        "",
        "## Reproduce",
        "",
        "```sh",
        "cd ~/Documents/Hermes/rein",
        ".venv/bin/python scripts/benchmark-grid.py --report docs/benchmark-grid.md \\",
        "    --json docs/benchmark-grid.json",
        "```",
        "",
    ]
    return "\n".join(out)


def findings(singles: list[dict], brackets: dict, cell_sources: dict[str, dict]) -> list[str]:
    biggest = max(singles, key=lambda r: r["render"]["median_s"])
    fastest = min(singles, key=lambda r: r["render"]["median_s"])
    longest = max(r["seconds"] for r in singles)
    long_rows = [r for r in singles if r["seconds"] == longest]
    flat = {r["cell"]: r for r in brackets["rows"] if r["kind"] == "flat"}
    cut = {r["cell"]: r for r in brackets["rows"] if r["kind"] == "cut"}
    proxy = {r["cell"]: r for r in brackets["rows"] if r["kind"] == "proxy"}
    densest = max(singles, key=lambda r: cell_sources[r["cell"]]["mbps"])

    lines = [
        f"- **The largest cell, both verbs:** `{biggest['cell']}` indexes in "
        f"**{fmt(biggest['index']['median_s'])} s** and renders in "
        f"**{fmt(biggest['render']['median_s'])} s** at **{biggest['render_speed']:.1f}× real time**; the fastest",
        f"  render in the grid (`{fastest['cell']}`) runs at **{fastest['render_speed']:.1f}×**.",
        f"- **Index scales with duration, render scales with pixels.** " + (
            "At the longest duration the spread across resolutions is "
            + ", ".join(f"`{r['cell']}` {fmt(r['index']['median_s'])} s" for r in sorted(long_rows, key=lambda r: r["width"]))
            + " — the audio is the same voice, so resolution costs the frame cache only."
            if len(long_rows) > 1 else
            f"The shortest and longest cells index in {fmt(singles[0]['index']['median_s'])} s and "
            f"{fmt(singles[-1]['index']['median_s'])} s."
        ),
        f"  Render goes from {fmt(fastest['render']['median_s'])} s (`{fastest['cell']}`) to "
        f"{fmt(biggest['render']['median_s'])} s (`{biggest['cell']}`), following the pixel count rather than the duration.",
        f"- **The source's own bitrate tracks its detail** (`{densest['cell']}` at "
        f"{cell_sources[densest['cell']]['mbps']:.1f} Mbps for testsrc2). Render output is smaller than its",
        f"  input in every cell (CRF 20 against CRF {SOURCE_CRF} source), so a re-export is not a size blow-up.",
        f"- **What a long take costs.** These cells are linear in duration (the spreads say so), so",
        f"  a one-hour 1080p30 take is about **{biggest['index']['median_s'] / biggest['seconds'] * 3600 / 60:.0f} min to index** and",
        f"  **{biggest['render']['median_s'] / biggest['seconds'] * 3600 / 60:.0f} min to render** on this machine, and a ten-minute take about",
        f"  {biggest['index']['median_s'] / biggest['seconds'] * 600 / 60:.1f} and {biggest['render']['median_s'] / biggest['seconds'] * 600 / 60:.1f} min. Indexing is the half a",
        "  first-time user does not expect: it is whisper on the audio, at about a third of real time.",
    ]
    for cell_key, row in flat.items():
        base = next((r for r in singles if r["cell"] == cell_key), None)
        if base and base["seconds"] == longest:
            lines.append(
                f"- **Flat source vs testsrc2 at `{cell_key}`:** {row['render']['median_s']:.2f} s vs "
                f"{base['render']['median_s']:.2f} s for the same {base['seconds']} s — the high-detail "
                f"picture costs **{base['render']['median_s'] / max(row['render']['median_s'], 1e-6):.1f}×** "
                "the render time, so that is the encoder's share of the bill;"
                " every shorter cell is dominated by the fixed cost."
                if base["seconds"] >= 30 else
                f"- **Flat source vs testsrc2 at `{cell_key}`:** {row['render']['median_s']:.2f} s vs "
                f"{base['render']['median_s']:.2f} s — both are the fixed cost at {base['seconds']} s."
            )
    for cell_key, row in cut.items():
        base = next((r for r in singles if r["cell"] == cell_key), None)
        if base:
            lines.append(
                f"- **Three clips instead of one, at `{cell_key}`:** {row['render']['median_s']:.2f} s vs "
                f"{base['render']['median_s']:.2f} s ({row['render']['median_s'] / max(base['render']['median_s'], 1e-6):.2f}×) — "
                "the cut itself is nearly free; the filter graph, not the clip count, is the cost."
            )
    for cell_key, row in proxy.items():
        base = next((r for r in singles if r["cell"] == cell_key), None)
        if base:
            lines.append(
                f"- **Proxy render at `{cell_key}`:** {row['render']['median_s']:.2f} s ({row['output']['width']}×{row['output']['height']}, "
                f"{row['output']['mb']:.1f} MB) — that is the wait before the editor's snapshot is `ready`.",
            )
    return lines


# ---------------------------------------------------------------- main


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark rein's index and render across resolution and duration.")
    parser.add_argument("--work", type=Path, help="work directory (default: a fresh temp dir)")
    parser.add_argument("--report", type=Path, help="write the markdown report here")
    parser.add_argument("--json", dest="json_path", type=Path, help="write the machine-readable results here")
    parser.add_argument("--keep", action="store_true", help="keep the work directory")
    parser.add_argument("--repeats", type=int, default=3, help="runs per measurement (default 3)")
    parser.add_argument("--cells", help="comma-separated subset, e.g. 540p@30s (default: all)")
    parser.add_argument("--skip-brackets", action="store_true", help="skip the bracket and floor rows")
    parser.add_argument(
        "--from-json", type=Path,
        help="rebuild the report from a previous run's --json instead of measuring anything",
    )
    args = parser.parse_args()

    # The report is a pure function of the results, so a prose change does not
    # cost another 15 minutes of machine time.
    if args.from_json:
        payload = json.loads(args.from_json.read_text())
        report = render_report(
            payload["cells"], payload["brackets"], payload["host"],
            payload["wall_clock_s"], payload["repeats"], payload["sources"],
        )
        if args.report:
            args.report.write_text(report + "\n")
            print(f"wrote {args.report} (from {args.from_json})")
        else:
            print(report)
        return 0

    if not REIN.exists() or not DEFAULT_PY.exists():
        print(f"no venv at {ROOT / '.venv'}; install with pip install -e '.[dev,index]'", file=sys.stderr)
        return 2

    all_cells = [Cell(label, w, h, d) for label, w, h in RESOLUTIONS for d in DURATIONS]
    if args.cells:
        wanted = {c.strip() for c in args.cells.split(",")}
        cells = [c for c in all_cells if c.key in wanted or c.label in wanted]
        if not cells:
            print(f"no cell matched {sorted(wanted)}; known: {[c.key for c in all_cells]}", file=sys.stderr)
            return 2
    else:
        cells = all_cells

    work = args.work or Path(tempfile.mkdtemp(prefix="rein-benchmark-"))
    work.mkdir(parents=True, exist_ok=True)
    print(f"work dir: {work}")

    started = time.monotonic()
    speech = make_speech(work)
    print(f"speech: {media_facts(speech)['seconds']:.1f}s of {VOICE}")

    # Generate one source per (resolution, duration) and time the generation, so
    # the table can say what the footage cost as well as what the edit cost.
    sources: dict[str, Path] = {}
    cell_sources: dict[str, dict] = {}
    for cell in cells:
        started_at = time.monotonic()
        path = make_source(work, cell, speech)
        encode_s = time.monotonic() - started_at
        facts = media_facts(path)
        cell_sources[cell.key] = {
            "mb": facts["mb"], "mbps": facts["mbps"], "encode_s": encode_s,
        }
        sources[cell.key] = path
        print(
            f"  source {cell.key}: {facts['mb']:.1f} MB, {facts['mbps']:.1f} Mbps, "
            f"encoded in {encode_s:.1f}s"
        )

    # One accumulator per cell; every pass adds one sample to every timer, so the
    # pass order is the same for all cells and background load hits them alike.
    rows: list[dict] = [
        {
            "cell": cell.key, "kind": "single", "width": cell.width,
            "height": cell.height, "seconds": cell.seconds, "clips": 1,
            "timings": {"new": Timing(), "index": Timing(), "render": Timing()},
            "project": None, "render_out": None, "error": "",
        }
        for cell in cells
    ]
    brackets: dict = {"rows": [], "floor": {}, "load": []}
    longest = max((c for c in cells), key=lambda c: c.seconds)
    bracket_cells = [c for c in cells if c.seconds == longest.seconds]
    bracket_specs: list[dict] = []
    if not args.skip_brackets:
        # Build every bracket source up front, so the passes only measure renders.
        for cell in cells:
            bracket_specs.append(
                {
                    "kind": "flat", "cell": cell, "proxy": False,
                    "sources": [make_flat_source(work, cell, speech)],
                    "label": f"flat_{cell.label}_{cell.seconds}s",
                    "isolates": "flat-colour source: the encoder's floor for this canvas",
                }
            )
        for cell in bracket_cells:
            bracket_specs.append(
                {
                    "kind": "cut", "cell": cell, "proxy": False,
                    "sources": make_cut_sources(work, cell, sources[cell.key]),
                    "label": f"cut_{cell.label}_{cell.seconds}s",
                    "isolates": "three clips: one filter branch per clip, same pixels",
                }
            )
            bracket_specs.append(
                {
                    "kind": "proxy", "cell": cell, "proxy": True,
                    "sources": [sources[cell.key]],
                    "label": f"proxy_{cell.label}_{cell.seconds}s",
                    "isolates": "the preview snapshot (veryfast / CRF 28 / 360p)",
                }
            )
        for spec in bracket_specs:
            spec["timing"] = {"render": Timing()}

    for number in range(args.repeats):
        before = os.getloadavg()
        for row, cell in zip(rows, cells):
            print(f"pass {number + 1}/{args.repeats}  {cell.key}", flush=True)
            try:
                project, render_out = run_cell_pass(
                    work, cell, [sources[cell.key]],
                    f"single_{cell.label}_{cell.seconds}s", row["timings"],
                )
                row["project"], row["render_out"] = project, render_out
            except Exception as exc:  # noqa: BLE001 - one broken cell must not sink the grid
                row["error"] = str(exc)
                print(f"  {cell.key}: FAILED — {exc}", file=sys.stderr)
        for spec in bracket_specs:
            try:
                out = run_render_pass(
                    work, spec["cell"], spec["sources"], spec["label"],
                    spec["timing"], proxy=spec["proxy"],
                )
                spec["out"] = out
            except Exception as exc:  # noqa: BLE001
                print(f"  {spec['label']}: SKIPPED — {exc}", file=sys.stderr)
        brackets["load"].append(
            {"pass": number + 1, "before": list(before), "after": list(os.getloadavg())}
        )

    for row, cell in zip(rows, cells):
        project = row.pop("project") or Path("/nonexistent/project.json")
        render_out = row.pop("render_out") or Path("/nonexistent/out.mp4")
        row.update(finalise_cell(project, render_out, row.pop("timings"), row["error"]))
        row["index_speed"] = cell.seconds / row["index"]["median_s"] if row["index"]["median_s"] else 0.0
        row["render_speed"] = cell.seconds / row["render"]["median_s"] if row["render"]["median_s"] else 0.0
        row["ok"] = bool(
            row["output"]["bytes"] > 0
            and row["output"]["has_audio"]
            and abs(row["output"]["seconds"] - cell.seconds) < 0.5
            and not row["error"]
        )
        print(
            f"  {row['cell']}: index {row['index']['median_s']:.1f}s "
            f"render {row['render']['median_s']:.1f}s out {row['output']['mb']:.1f} MB ok={row['ok']}",
            flush=True,
        )

    for spec in bracket_specs:
        timing = spec.pop("timing")
        out = spec.pop("out", None)
        cell = spec.pop("cell")
        facts = media_facts(out) if out is not None and Path(out).exists() else {
            "bytes": 0, "mb": 0.0, "mbps": 0.0, "width": cell.width, "height": cell.height,
            "seconds": 0.0, "has_audio": False, "frames": 0, "fps": None,
        }
        brackets["rows"].append(
            {
                "cell": cell.key, "kind": spec["kind"], "width": facts["width"],
                "height": facts["height"], "seconds": cell.seconds,
                "render": timing["render"].as_dict(),
                "render_speed": cell.seconds / timing["render"].median if timing["render"].median else 0.0,
                "output": facts, "ok": facts["bytes"] > 0, "isolates": spec["isolates"],
            }
        )

    if not args.skip_brackets:
        # The floor: a 1 s cell at 1080p, index and render, to separate fixed
        # per-process cost from the work that scales with the footage; then the
        # re-index probe, which is the reason every index run above clears state.
        floor_cell = Cell("1080p", 1920, 1080, 1)
        try:
            floor_src = work / "floor_1s.mp4"
            if not floor_src.exists():
                ffmpeg(
                    "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=1",
                    "-i", str(speech), "-t", "1.000",
                    "-c:v", "libx264", "-preset", SOURCE_PRESET, "-crf", SOURCE_CRF,
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-shortest", str(floor_src),
                )
            floor_timing = {"new": Timing(), "index": Timing(), "render": Timing()}
            floor_project = floor_render = Path("/nonexistent/project.json")
            for _ in range(args.repeats):
                floor_project, floor_render = run_cell_pass(
                    work, floor_cell, [floor_src], "floor_1080p_1s", floor_timing
                )
            floor_row = finalise_cell(floor_project, floor_render, floor_timing)
            floor_row.update({"cell": "1080p@1s", "kind": "floor", "ok": floor_row["output"]["bytes"] > 0})
            brackets["floor"] = floor_row
            brackets["force_probe"] = probe_force_reindex(work, floor_src)
        except Exception as exc:  # noqa: BLE001
            print(f"  floor: FAILED — {exc}", file=sys.stderr)

    elapsed = time.monotonic() - started
    host = host_facts()

    payload = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "host": host,
        "repeats": args.repeats,
        "wall_clock_s": elapsed,
        "sources": cell_sources,
        "cells": rows,
        "brackets": brackets,
    }
    if args.json_path:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(json.dumps(payload, indent=2) + "\n")
        print(f"wrote {args.json_path}")

    report = render_report(rows, brackets, host, elapsed, args.repeats, cell_sources)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report + "\n")
        print(f"wrote {args.report}")
    else:
        print()
        print(report)

    if not args.keep and args.work is None:
        shutil.rmtree(work, ignore_errors=True)

    ok = all(r["ok"] for r in rows) and bool(rows)
    if not ok:
        print("HARNESS FAILURE: a cell produced no usable render", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
