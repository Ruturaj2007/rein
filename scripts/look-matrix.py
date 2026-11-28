#!/usr/bin/env python3
"""H2 — the `look` code matrix: plant one defect per artefact code, watch it fire.

`rein look --file` is the only thing in rein that looks at the rendered bytes. Its
checks are the product's last line of defence, and until this script existed none
of them had been watched failing against a real encoded file — the unit tests
feed `find_spans` hand-made `FrameStat` lists, which proves the arithmetic and not
the decode.

For every `Issue("CODE", …)` in `src/rein/look.py` this plants the defect with
ffmpeg, runs the real CLI (`rein look P --json --file X`), and records three
things per code:

* **caught** — does the planted defect fire it?
* **in the file** — is the defect actually there? Each planted file is scanned
  and described in the terms the check itself uses, so "not caught" can never be
  blamed on a plant that silently did nothing.
* **clean silent** — is the code quiet on a clean render of the same project?

Two more sections make it a measurement rather than a demo:

* **Threshold margins** — spans and levels planted just under the limit, plus a
  sweep that reports the exact frame count at which each span check flips.
* **Blind spots** — legitimate footage of the shape the checks dislike: a dark
  night shot, a static tripod shot. A check that cannot tell those from a defect
  will cry wolf on a real film, and saying so with numbers is the point.

Usage:

    python scripts/look-matrix.py                     # scratch dir, prints a table
    python scripts/look-matrix.py --report docs/look-matrix.md
    python scripts/look-matrix.py --keep              # keep the work dir

Exit code is 0 when every planted defect was caught, every near-miss stayed
silent, and the clean render was silent — 1 otherwise, so the numbers cannot rot
silently. Blind spots are reported, never counted as failures: they are the
product's behaviour on ordinary footage, not a broken check.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
LOOK = ROOT / "src" / "rein" / "look.py"
DEFAULT_REIN = ROOT / ".venv" / "bin" / "rein"

# 4 s at 960x540: long enough for every span minimum (1 s freeze, 0.25 s black),
# short enough that a full matrix is under a minute.
DURATION = 4.0
FPS = 30
WIDTH, HEIGHT = 960, 540
# Pink noise at 0.8 measures ~-17 LUFS on this encoder, which sits between the
# quiet (-30) and hot (-9) limits: a clean render must trigger neither.
NOISE_AMPLITUDE = "0.8"

ENCODE = ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p"]


@dataclass
class Case:
    code: str
    plant: str
    expect: bool | None  # True must fire, False must not, None = reported only
    build: Callable[["Env"], Path]


@dataclass
class Env:
    work: Path
    rein: Path
    project: Path
    clean: Path
    poster: Path
    fps: int = FPS
    duration: float = DURATION

    def out(self, name: str) -> Path:
        return self.work / name


def run(cmd: list[str], capture: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(cmd, capture_output=capture, text=True)
    if result.returncode != 0:
        stderr = (result.stderr or "")[-1500:] if capture else ""
        raise RuntimeError(f"{cmd[0]} failed ({result.returncode}): {stderr}")
    return result


def ffmpeg(*args: str) -> None:
    run(["ffmpeg", "-v", "error", "-y", *args])


# ---------------------------------------------------------------- plants


def _black(env: Env, name: str, start: float, length: float) -> Path:
    """A full-frame black span from `start` for `length` seconds."""
    out = env.out(f"{name}.mp4")
    ffmpeg(
        "-i", str(env.clean),
        "-vf",
        "drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:"
        f"enable='gte(t,{start})*lt(t,{start + length:.4f})'",
        *ENCODE, "-c:a", "copy", str(out),
    )
    return out


def _hold(env: Env, name: str, frames: int) -> Path:
    """`frames` copies of one frame spliced in at 2.0 s, the rest of the cut moving.

    Built by concat rather than a filter so the held length is an exact frame
    count: the whole point is to find the frame at which the check flips.
    """
    held = env.out(f"{name}-held.png")
    head = env.out(f"{name}-head.mp4")
    tail = env.out(f"{name}-tail.mp4")
    still = env.out(f"{name}-still.mp4")
    listing = env.out(f"{name}.txt")
    audio = env.out(f"{name}-audio.m4a")
    out = env.out(f"{name}.mp4")
    ffmpeg("-i", str(env.clean), "-ss", "2.5", "-frames:v", "1", str(held))
    ffmpeg("-i", str(env.clean), "-t", "2.0", *ENCODE, "-an", str(head))
    ffmpeg("-ss", "2.0", "-i", str(env.clean), "-t", f"{env.duration - 2.0}", *ENCODE, "-an", str(tail))
    ffmpeg("-loop", "1", "-framerate", str(env.fps), "-i", str(held),
           "-t", f"{frames / env.fps:.4f}", *ENCODE, "-an", str(still))
    listing.write_text("\n".join(f"file '{p.name}'" for p in (head, still, tail)) + "\n")
    ffmpeg("-i", str(env.clean), "-vn", "-c:a", "copy", str(audio))
    ffmpeg(
        "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(audio),
        "-map", "0:v", "-map", "1:a", *ENCODE, "-c:a", "aac", "-shortest", str(out),
    )
    return out


def plant_black(env: Env) -> Path:
    """0.5 s of full-frame black mid-film — a gap the renderer should not make."""
    return _black(env, "black_span", 1.5, 0.5)


def plant_white(env: Env) -> Path:
    """Three frames of pure white — the flash a missing overlay leaves behind."""
    out = env.out("white_flash.mp4")
    ffmpeg(
        "-i", str(env.clean),
        "-vf", "drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='gte(t,2.0)*lt(t,2.1)'",
        *ENCODE, "-c:a", "copy", str(out),
    )
    return out


def plant_frozen(env: Env) -> Path:
    """The whole picture held on one frame for 4 s with the audio still running."""
    out = env.out("frozen_span.mp4")
    ffmpeg(
        "-loop", "1", "-framerate", str(FPS), "-i", str(env.poster),
        "-i", str(env.clean),
        "-map", "0:v", "-map", "1:a", "-t", f"{DURATION}",
        *ENCODE, "-c:a", "copy", str(out),
    )
    return out


def plant_empty(env: Env) -> Path:
    """A still: a file with a video stream and no duration at all."""
    return env.poster


def plant_drift(env: Env) -> Path:
    """Torn off half a second early — the cut and the file disagree."""
    out = env.out("duration_drift.mp4")
    ffmpeg("-i", str(env.clean), "-t", f"{DURATION - 0.5:.3f}", "-c", "copy", str(out))
    return out


def plant_fps(env: Env) -> Path:
    """Re-timed to 25 fps, the picture now out of step with the timeline."""
    out = env.out("fps_mismatch.mp4")
    ffmpeg("-i", str(env.clean), "-vf", "fps=25", *ENCODE, "-c:a", "copy", str(out))
    return out


def plant_size(env: Env) -> Path:
    """A proxy-sized file handed in where the project asked for 960x540."""
    out = env.out("size_mismatch.mp4")
    ffmpeg("-i", str(env.clean), "-vf", "scale=640:360", *ENCODE, "-c:a", "copy", str(out))
    return out


def plant_no_audio(env: Env) -> Path:
    """The mix dropped, picture intact."""
    out = env.out("missing_audio.mp4")
    ffmpeg("-i", str(env.clean), "-an", "-c:v", "copy", str(out))
    return out


def plant_mostly_black(env: Env) -> Path:
    """Most of the film black: the bed track never got laid."""
    return _black(env, "mostly_black", 0.0, 2.6)


def plant_silent(env: Env) -> Path:
    """Digital silence where the mix should be."""
    out = env.out("silent_mix.mp4")
    ffmpeg(
        "-i", str(env.clean), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-map", "0:v", "-map", "1:a", "-t", f"{DURATION}",
        "-c:v", "copy", "-c:a", "aac", "-shortest", str(out),
    )
    return out


def plant_hot(env: Env) -> Path:
    """+24 dB on the mix: a master nobody listened to."""
    out = env.out("mix_hot.mp4")
    ffmpeg("-i", str(env.clean), "-af", "volume=24dB", "-c:v", "copy", "-c:a", "aac", str(out))
    return out


def plant_quiet(env: Env) -> Path:
    """-20 dB: the music was muted but the stream is still there."""
    out = env.out("mix_quiet.mp4")
    ffmpeg("-i", str(env.clean), "-af", "volume=-20dB", "-c:v", "copy", "-c:a", "aac", str(out))
    return out


def plant_true_peak(env: Env) -> Path:
    """A 50 ms burst at full scale over a sane bed: a transient the LUFS number hides.

    ffmpeg's `sine` is generated at 1/8 scale (-18 dBFS), so the burst needs +17 dB
    to sit near 0 dBFS *before* the bed is summed on top of it; without that the
    "loud" plant measures -13 dBTP and proves nothing. The burst is short on
    purpose: integrated loudness gates blocks of 400 ms, so a 50 ms over leaves the
    LUFS reading intact while smashing the true peak — the exact defect the check
    exists for, and why a peak check is not the same thing as a loudness check.
    """
    out = env.out("true_peak.mp4")
    ffmpeg(
        "-i", str(env.clean),
        "-f", "lavfi", "-i", "sine=frequency=1000:duration=0.05,volume=17dB",
        "-filter_complex",
        "[0:a]volume=-10dB[bed];"
        "[1:a]pan=stereo|c0=c0|c1=c0,adelay=2000|2000[click];"
        "[bed][click]amix=inputs=2:normalize=0:duration=first[a]",
        "-map", "0:v", "-map", "[a]", "-t", f"{DURATION}",
        "-c:v", "copy", "-c:a", "aac", str(out),
    )
    return out


# near-misses: correct picture, deliberately under the threshold
def near_short_black(env: Env) -> Path:
    """A dip shorter than the 0.25 s minimum — a cut to black, not a black hole."""
    return _black(env, "near_short_black", 1.0, 5 / env.fps)


def near_short_freeze(env: Env) -> Path:
    """The picture held 0.6 s — long enough to see, below the 1 s freeze minimum."""
    return _hold(env, "near_short_freeze", int(round(0.6 * FPS)))


def near_bright(env: Env) -> Path:
    """A very bright frame (mean 224) that is not a flash (limit 235)."""
    out = env.out("near_bright.mp4")
    ffmpeg(
        "-i", str(env.clean),
        "-vf", "drawbox=x=0:y=0:w=iw:h=ih:color=#E0E0E0:t=fill:enable='gte(t,2.0)*lt(t,2.2)'",
        *ENCODE, "-c:a", "copy", str(out),
    )
    return out


def near_warm(env: Env) -> Path:
    """+6 dB: about -11 LUFS, under the -9 hot limit."""
    out = env.out("near_warm.mp4")
    ffmpeg("-i", str(env.clean), "-af", "volume=6dB", "-c:v", "copy", "-c:a", "aac", str(out))
    return out


def near_quiet_side(env: Env) -> Path:
    """-11 dB: about -28 LUFS, above the -30 quiet limit."""
    out = env.out("near_quiet_side.mp4")
    ffmpeg("-i", str(env.clean), "-af", "volume=-11dB", "-c:v", "copy", "-c:a", "aac", str(out))
    return out


# legitimate footage of the shape the checks dislike
def legit_dark(env: Env) -> Path:
    """A night interior: uniform picture at luma 12, which is footage, not a hole."""
    out = env.out("legit_dark.mp4")
    ffmpeg(
        "-f", "lavfi", "-i", f"color=c=0x0C0C0C:s={WIDTH}x{HEIGHT}:r={FPS}:d={DURATION}",
        "-i", str(env.clean), "-map", "0:v", "-map", "1:a", *ENCODE, "-c:a", "copy",
        "-t", f"{DURATION}", str(out),
    )
    return out


def legit_static(env: Env) -> Path:
    """An interview on a tripod: one frame, no movement, 4 s — perfectly ordinary."""
    out = env.out("legit_static.mp4")
    ffmpeg(
        "-loop", "1", "-framerate", str(FPS), "-i", str(env.poster),
        "-i", str(env.clean), "-map", "0:v", "-map", "1:a",
        "-t", f"{DURATION}", *ENCODE, "-c:a", "copy", str(out),
    )
    return out


DEFECTS = [
    Case("BLACK_SPAN", "0.5 s of full-frame black at 1.5 s (`drawbox t=fill`)", True, plant_black),
    Case("WHITE_FLASH", "3 frames of white at 2.0 s (`drawbox t=fill` white)", True, plant_white),
    Case("FROZEN_SPAN", "one frame held for the whole 4 s, audio from the clean render", True, plant_frozen),
    Case("EMPTY_RENDER", "a single-frame PNG; ffprobe reads it as a video of no duration", True, plant_empty),
    Case("DURATION_DRIFT", "torn off at 3.5 s (`-t 3.5 -c copy`)", True, plant_drift),
    Case("FPS_MISMATCH", "re-timed to 25 fps (`-vf fps=25`)", True, plant_fps),
    Case("SIZE_MISMATCH", "scaled to 640x360 against a 960x540 project", True, plant_size),
    Case("MISSING_AUDIO", "audio dropped (`-an`), picture copied", True, plant_no_audio),
    Case("MOSTLY_BLACK", "black from 0 to 2.6 s — 65% of the frames", True, plant_mostly_black),
    Case("SILENT_MIX", "`anullsrc` replacing the mix", True, plant_silent),
    Case("MIX_HOT", "`volume=24dB` on the mix", True, plant_hot),
    Case("MIX_QUIET", "`volume=-20dB` on the mix", True, plant_quiet),
    Case("TRUE_PEAK", "a -10 dB bed plus a 50 ms burst at ~0 dBFS at 2 s", True, plant_true_peak),
]

NEAR_MISSES = [
    Case("BLACK_SPAN", "a black dip under the 0.25 s minimum (5 frames asked for)", False, near_short_black),
    Case("FROZEN_SPAN", "the picture held 0.6 s, under the 1 s minimum", False, near_short_freeze),
    Case("WHITE_FLASH", "a mean-224 frame at 2.0 s, under the 235 limit", False, near_bright),
    Case("MIX_HOT", "+6 dB (about -11 LUFS), under the -9 limit", False, near_warm),
    Case("MIX_QUIET", "-11 dB (about -28 LUFS), above the -30 limit", False, near_quiet_side),
]

BLIND_SPOTS = [
    Case("BLACK_SPAN", "a night interior at luma 12 for the whole film", None, legit_dark),
    Case("FROZEN_SPAN", "an interview on a tripod: one frame, 4 s", None, legit_static),
]


# ---------------------------------------------------------------- harness


def build_project(env: Env) -> Path:
    project_dir = env.project.parent
    if project_dir.exists():
        shutil.rmtree(project_dir)  # a rerun into the same --work dir starts clean
    project_dir.mkdir(parents=True)
    take = project_dir / "base.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", f"testsrc2=size={WIDTH}x{HEIGHT}:rate={env.fps}:duration={env.duration}",
        "-f", "lavfi", "-i",
        f"anoisesrc=color=pink:duration={env.duration}:amplitude={NOISE_AMPLITUDE}:seed=42",
        *ENCODE, "-c:a", "aac", "-t", f"{env.duration}", "-shortest", str(take),
    )
    run([str(env.rein), "new", str(project_dir), "--media", str(take),
         "--size", f"{WIDTH}x{HEIGHT}", "--fps", str(env.fps)])
    run([str(env.rein), "render", str(env.project), "-o", str(env.clean)])
    ffmpeg("-i", str(env.clean), "-ss", "3", "-frames:v", "1", str(env.poster))
    return env.project


def look(env: Env, path: Path) -> tuple[dict, int]:
    result = subprocess.run(
        [str(env.rein), "look", str(env.project), "--file", str(path), "--json"],
        capture_output=True, text=True,
    )
    payload = json.loads(result.stdout) if result.stdout.strip() else {}
    return payload, result.returncode


def describe_plant(payload: dict, stats: list, code: str, fps: int, duration: float = DURATION) -> str:
    """What is actually in the planted file, in the terms the checks measure.

    Built from the scan and not from the ffmpeg command that made it, so a plant
    that silently did nothing shows up as "nothing" instead of as a missed code.
    """
    from rein.look import BLACK_LUMA, FROZEN_MAD, WHITE_LUMA

    facts = payload.get("facts") or {}
    if not facts:
        return "unreadable"
    parts: list[str] = []
    measured_duration = facts.get("duration")
    if measured_duration is not None and abs(measured_duration - duration) > 0.05:
        parts.append(f"{measured_duration:.3f}s vs {duration:.3f}s")
    if facts.get("fps") and abs(facts["fps"] - fps) > 0.01:
        parts.append(f"{facts['fps']:.3f}fps")
    if (facts.get("width"), facts.get("height")) != (WIDTH, HEIGHT):
        parts.append(f"{facts.get('width')}x{facts.get('height')}")
    if not facts.get("acodec"):
        parts.append("no audio")
    black = sum(1 for s in stats if s.mean <= BLACK_LUMA)
    white = sum(1 for s in stats if s.mean >= WHITE_LUMA)
    frozen = sum(1 for s in stats if s.index > 0 and s.change <= FROZEN_MAD)
    if black:
        parts.append(f"{black} black frames")
    if white:
        parts.append(f"{white} white frames")
    if code == "WHITE_FLASH" and stats:
        # the near-miss row is defined by a luma that is high but under the limit,
        # so report the brightest frame's mean and not a frame count
        parts.append(f"brightest frame mean {max(s.mean for s in stats):.0f}")
    if frozen:
        parts.append(f"{frozen} unchanged frames")
    if "MIX" in code or code == "TRUE_PEAK":
        measured = payload.get("loudness") or {}
        if "input_i" in measured:
            parts.append(f"{measured['input_i']:.1f} LUFS")
        if "input_tp" in measured:
            parts.append(f"{measured['input_tp']:.1f} dBTP")
    if not parts:
        parts.append(f"{len(stats)} clean frames")
    return ", ".join(parts)


def measure(env: Env, case: Case) -> dict:
    from rein.look import scan_frames

    path = case.build(env)
    started = time.monotonic()
    payload, code = look(env, path)
    elapsed = time.monotonic() - started
    issues = payload.get("issues") or []
    codes = [issue["code"] for issue in issues]
    fired = case.code in codes
    passed = None if case.expect is None else (fired == case.expect)
    try:
        stats = scan_frames(Path(path))
    except Exception:  # noqa: BLE001 - a file the scanner cannot read is itself a finding
        stats = []
    return {
        "case": case,
        "codes": codes,
        "fired": fired,
        "pass": passed,
        "exit": code,
        "loudness": payload.get("loudness") or {},
        "plant": describe_plant(payload, stats, case.code, env.fps, env.duration),
        "seconds": elapsed,
    }


def sweep(env: Env) -> list[dict]:
    """Where does each span check flip? Frame counts either side of the constant."""
    from rein.look import BLACK_LUMA, FROZEN_MAD, scan_frames

    rows: list[dict] = []
    for frames in (6, 7, 8, 9, 15):
        path = _black(env, f"sweep_black_{frames}", 1.0, frames / FPS)
        payload, _ = look(env, path)
        stats = scan_frames(path)
        rows.append({
            "check": "BLACK_SPAN",
            "planted": f"{frames} frames ({frames / FPS:.3f} s)",
            "measured": sum(1 for s in stats if s.mean <= BLACK_LUMA),
            "fired": "BLACK_SPAN" in [i["code"] for i in payload.get("issues") or []],
        })
    for frames in (24, 29, 30, 31, 45):
        path = _hold(env, f"sweep_hold_{frames}", frames)
        payload, _ = look(env, path)
        stats = scan_frames(path)
        rows.append({
            "check": "FROZEN_SPAN",
            "planted": f"{frames} frames ({frames / FPS:.3f} s)",
            "measured": sum(1 for s in stats if s.index > 0 and s.change <= FROZEN_MAD),
            "fired": "FROZEN_SPAN" in [i["code"] for i in payload.get("issues") or []],
        })
    return rows


def cross_fps(env: Env, frame_rates: tuple[int, ...] = (24, 60)) -> list[dict]:
    """The same two spans on timelines at other frame rates.

    Every span minimum is derived from fps (`int(fps*0.25)`, `int(fps*1.0)`), so a
    check that counted frames instead of seconds would pass at 30 and fail here.
    """
    from rein.look import BLACK_LUMA, FROZEN_MAD, scan_frames

    rows: list[dict] = []
    for fps in frame_rates:
        alt = Env(
            work=env.work, rein=env.rein,
            project=env.work / f"film-fps{fps}" / "project.json",
            clean=env.work / f"film-fps{fps}" / "clean.mp4",
            poster=env.work / f"poster-fps{fps}.png", fps=fps,
        )
        build_project(alt)
        black_path = _black(alt, f"x_black_{fps}", 1.5, 0.5)
        black_payload, _ = look(alt, black_path)
        black_stats = scan_frames(black_path)
        hold_path = _hold(alt, f"x_hold_{fps}", int(round(1.25 * fps)))
        hold_payload, _ = look(alt, hold_path)
        hold_stats = scan_frames(hold_path)
        rows.append({
            "fps": fps,
            "black_min": max(2, int(fps * 0.25)),
            "black_frames": sum(1 for s in black_stats if s.mean <= BLACK_LUMA),
            "black_fired": "BLACK_SPAN" in [i["code"] for i in black_payload.get("issues") or []],
            "frozen_min": max(2, int(fps * 1.0)),
            "hold_frames": sum(1 for s in hold_stats if s.index > 0 and s.change <= FROZEN_MAD),
            "hold_fired": "FROZEN_SPAN" in [i["code"] for i in hold_payload.get("issues") or []],
        })
    return rows


def static_long(env: Env, seconds: float = 6.0) -> dict:
    """A locked-off shot longer than `FROZEN_SPAN`'s 5 s error threshold.

    The 4 s blind-spot case is a warning; from 5 s the check escalates to an error,
    which makes `look --file` exit non-zero on a perfectly ordinary long take.
    Measured on its own project so the timeline comparison is honest.
    """
    alt = Env(
        work=env.work, rein=env.rein,
        project=env.work / f"film-{seconds:g}s" / "project.json",
        clean=env.work / f"film-{seconds:g}s" / "clean.mp4",
        poster=env.work / f"poster-{seconds:g}s.png", duration=seconds,
    )
    build_project(alt)
    out = env.work / f"legit_static_{seconds:g}s.mp4"
    ffmpeg(
        "-loop", "1", "-framerate", str(alt.fps), "-i", str(alt.poster),
        "-i", str(alt.clean), "-map", "0:v", "-map", "1:a",
        "-t", f"{seconds}", *ENCODE, "-c:a", "copy", str(out),
    )
    payload, code = look(alt, out)
    issues = payload.get("issues") or []
    frozen = [issue for issue in issues if issue["code"] == "FROZEN_SPAN"]
    return {
        "seconds": seconds,
        "codes": [issue["code"] for issue in issues],
        "severity": frozen[0]["severity"] if frozen else "—",
        "message": frozen[0]["message"] if frozen else "",
        "exit": code,
    }


def covered_codes() -> set[str]:
    """Every code `look.py` can emit, read out of the source rather than a list."""
    return set(re.findall(r'Issue\(\s*"([A-Z][A-Z0-9_]+)"', LOOK.read_text()))


def version_line(rein: Path) -> str:
    try:
        version = run([str(rein), "--version"]).stdout.strip()
    except Exception:  # noqa: BLE001 - a missing version must not sink the run
        version = "unknown"
    host = run(["uname", "-sm"]).stdout.strip()
    return f"{version or 'unknown'} · Python {sys.version.split()[0]} · {host}"


def other_codes(row: dict) -> str:
    extras = [code for code in row["codes"] if code != row["case"].code]
    return ", ".join(sorted(set(extras))) or "—"


def table(rows: list[dict], baseline: dict) -> list[str]:
    lines = [
        "| code | how it was planted | in the file, as measured | caught | exit | other codes | clean silent |",
        "|---|---|---|:--:|:--:|---|:--:|",
    ]
    for row in rows:
        case = row["case"]
        mark = "yes" if row["fired"] else "**no**"
        clean = "yes" if case.code not in baseline["codes"] else "**no**"
        lines.append(
            f"| `{case.code}` | {case.plant} | {row['plant']} | {mark} | {row['exit']} | "
            f"{other_codes(row)} | {clean} |"
        )
    return lines


def near_table(rows: list[dict]) -> list[str]:
    lines = [
        "| code | planted, deliberately under the limit | in the file, as measured | fired | verdict |",
        "|---|---|---|:--:|---|",
    ]
    for row in rows:
        case = row["case"]
        verdict = "held" if not row["fired"] else "**fired on a near-miss**"
        lines.append(
            f"| `{case.code}` | {case.plant} | {row['plant']} | "
            f"{'yes' if row['fired'] else 'no'} | {verdict} |"
        )
    return lines


def sweep_table(rows: list[dict]) -> list[str]:
    lines = ["| check | planted | counted in the file | fired |", "|---|---|---|:--:|"]
    for row in rows:
        lines.append(
            f"| `{row['check']}` | {row['planted']} | {row['measured']} frames | "
            f"{'yes' if row['fired'] else 'no'} |"
        )
    return lines


def fps_table(rows: list[dict]) -> list[str]:
    lines = [
        "| project fps | black minimum | 0.5 s black: counted / fired | freeze minimum | 1.25 s hold: counted / fired |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['fps']} | {row['black_min']} frames | {row['black_frames']} / "
            f"{'yes' if row['black_fired'] else '**no**'} | {row['frozen_min']} frames | "
            f"{row['hold_frames']} / {'yes' if row['hold_fired'] else '**no**'} |"
        )
    return lines


def blind_table(rows: list[dict]) -> list[str]:
    lines = [
        "| footage | `look`'s codes | exit code | in the file, as measured |",
        "|---|---|:--:|---|",
    ]
    for row in rows:
        codes = ", ".join(f"`{code}`" for code in sorted(set(row["codes"]))) or "nothing"
        lines.append(
            f"| {row['case'].plant} | {codes} | {row['exit']} | {row['plant']} |"
        )
    return lines


FINDINGS_MARKER = "## Findings"


def preserved_findings(report: Path) -> str:
    """Keep the hand-written findings section across reruns of the generator."""
    if not report.exists():
        return ""
    text = report.read_text()
    index = text.find(FINDINGS_MARKER)
    return text[index:] if index != -1 else ""


def render_report(
    rein: Path,
    rows: list[dict],
    near: list[dict],
    blind: list[dict],
    sweep_rows: list[dict],
    fps_rows: list[dict],
    static_row: dict,
    baseline: dict,
    discovered: set[str],
    elapsed: float,
    findings: str,
) -> str:
    matrix_codes = {row["case"].code for row in rows}
    missed = sorted(discovered - matrix_codes)
    caught = sum(1 for row in rows if row["fired"])
    silent = sum(1 for row in rows if row["case"].code not in baseline["codes"])
    near_held = sum(1 for row in near if not row["fired"])
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out = [
        "# The `look` code matrix — H2",
        "",
        f"Generated {now} by `scripts/look-matrix.py` ({version_line(rein)}).",
        "",
        "## What was measured",
        "",
        "`rein look --file` is the only code in rein that reads the rendered bytes. Each",
        "artefact check is a claim that a defect of a particular shape cannot leave the",
        "building. This measures the claim from both sides: every defect is planted with",
        "ffmpeg and the real CLI is run against it, and the same code is checked to stay",
        "silent on a clean render of the same project. Each planted file is also *scanned*",
        "and described in the terms the checks use, so a missed code can never be blamed on",
        "a plant that silently did nothing.",
        "",
        "## Method",
        "",
        f"- One 4 s project at 30fps for the matrix: `testsrc2` moving pattern + pink noise,",
        f"  {WIDTH}x{HEIGHT}, made with `rein new` and rendered with `rein render`. Two more",
        "  projects (24fps, 60fps) carry the frame-rate cross-check, and a 6 s one carries the",
        "  long-static case; each is built and rendered the same way.",
        "- Every planted file starts from that clean render and changes exactly one thing",
        "  (a `drawbox` span, a `-t`, an `-an`, an `-af`, a re-time), so a code that fires is",
        "  firing on the defect and not on a different picture.",
        "- The check itself is the CLI: `rein look <project> --file <planted> --json`, whose",
        "  `issues[].code` is parsed. That covers argument plumbing and timeline comparison,",
        "  not only `check_render`.",
        "- Coverage is discovered from the source: every `Issue(\"CODE\", …)` in",
        "  `src/rein/look.py` must appear in the matrix.",
        "- The \"in the file\" column comes from scanning the planted file after the fact, so",
        "  it states the defect's measured size (frames, LUFS, dBTP, duration), not its",
        "  intent.",
        "",
        "## Results",
        "",
        f"Clean render first: **{len(baseline['codes'])} issue(s)**, "
        f"{baseline['loudness'].get('input_i', float('nan')):.1f} LUFS integrated, "
        f"{baseline['loudness'].get('input_tp', float('nan')):.1f} dBTP. "
        f"Codes in `look.py`: **{len(discovered)}**, in the matrix: **{len(matrix_codes)}**, "
        f"uncovered: **{', '.join(missed) or 'none'}**.",
        "",
        *table(rows, baseline),
        "",
        f"**{caught}/{len(rows)} planted defects caught; {silent}/{len(rows)} codes silent on "
        f"the clean render.**",
        "",
        "## Threshold margins",
        "",
        "The same codes, probed from the safe side of their limit. A checker that fires on",
        "these is a checker that fires on anything.",
        "",
        *near_table(near),
        "",
        f"**{near_held}/{len(near)} near-misses stayed silent.**",
        "",
        "## Where each span check flips",
        "",
        "The same defect at several sizes, to turn \"0.25 s minimum\" into counted frames.",
        f"`BLACK_SPAN` uses `max(2, int(fps*0.25))` and `FROZEN_SPAN` uses `max(2, int(fps*1.0))`; at",
        f"{FPS}fps that is {max(2, int(FPS * 0.25))} and {max(2, int(FPS * 1.0))} frames.",
        "",
        *sweep_table(sweep_rows),
        "",
        "The freeze sweep runs a frame high on purpose: `FROZEN_SPAN` counts frames whose change",
        "from the previous frame is under the frozen threshold, and the *first* frame of a hold",
        "differs from the moving frame before it by definition — so N held frames produce N-1",
        "counted frames. The check needs 30 unchanged frames, which is a 31-frame hold (1.03 s).",
        "",
        "## The same spans at other frame rates",
        "",
        "Both minimums are derived from fps, so a check that counted frames instead of seconds",
        "would pass at 30 and fail here. Each row is a separate project and render, not a",
        "re-interpretation of the 30fps file.",
        "",
        *fps_table(fps_rows),
        "",
        "## Blind spots: legitimate footage the span checks cannot tell from a defect",
        "",
        "This is the false-positive side that matters. A dark shot and a static shot are",
        "ordinary footage; the span checks are shape-based and luma-based, so they report",
        "them. Reported, not counted as failures — but it is why `look`'s span warnings need",
        "reading, not obeying.",
        "",
        *blind_table(blind),
        "",
        "### The same blind spot past the error threshold",
        "",
        "`FROZEN_SPAN` is a warning for a span under 5 s and an **error** from 5 s",
        "(`look.py:504`), and an error makes `look --file` exit non-zero. A locked-off",
        "shot longer than five seconds is not a defect; it is an interview.",
        "",
        f"| footage | what `look` said | exit |",
        "|---|---|:--:|",
        f"| a {static_row['seconds']:g} s locked-off shot, its own project and render | "
        f"`FROZEN_SPAN` ({static_row['severity']}): \"{static_row['message']}\" | {static_row['exit']} |",
        "",
        "## Limits",
        "",
        "- Synthetic footage from ffmpeg: one codec path (H.264/AAC in MP4), one resolution,",
        "  one frame rate, one loudness profile. A defect in a proxy render, an HDR source or",
        "  a 60p timeline is not in this table.",
        "- The defects are the shapes the checks were written for. A defect that artfully",
        "  avoids the shape (a black frame lifted to luma 17, a freeze with a one-frame",
        "  twitch) is not tested, and would not fire — by construction, not by accident.",
        "- Thresholds are measured through ffmpeg's own encoder on this machine; `-crf` and",
        "  AAC noise shift luma and loudness slightly, which is why the near-misses sit a few",
        "  units inside the limit rather than on it, and why the sweep's counted frame can be",
        "  one above or below the number asked for.",
        "- Each case is one file, not a distribution: this says a defect *can* be caught, not",
        "  the rate at which a random defect is caught.",
        "- The blind spots are two shapes, not a corpus: they show *that* shape-based checks",
        "  misfire on quiet footage, not how often a real film trips them.",
        f"- Wall clock for the whole matrix: {elapsed:.1f} s.",
        "",
    ]
    if findings.strip():
        out += [findings.strip(), ""]
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description="Plant one defect per `look` code and check it fires.")
    parser.add_argument("--work", type=Path, help="work directory (default: a fresh temp dir)")
    parser.add_argument("--rein", type=Path, default=DEFAULT_REIN, help="the rein entry point to drive")
    parser.add_argument("--report", type=Path, help="write the markdown report here")
    parser.add_argument("--keep", action="store_true", help="keep the work directory")
    args = parser.parse_args()

    if not Path(args.rein).exists():
        print(f"no rein at {args.rein}; install the venv (pip install -e .[dev])", file=sys.stderr)
        return 2
    sys.path.insert(0, str(ROOT / "src"))

    work = args.work or Path(tempfile.mkdtemp(prefix="rein-look-matrix-"))
    work.mkdir(parents=True, exist_ok=True)
    env = Env(work=work, rein=Path(args.rein), project=work / "film" / "project.json",
              clean=work / "film" / "clean.mp4", poster=work / "poster.png")
    started = time.monotonic()
    try:
        env.project = build_project(env)
        baseline_payload, baseline_exit = look(env, env.clean)
        baseline = {
            "codes": [i["code"] for i in baseline_payload.get("issues") or []],
            "loudness": baseline_payload.get("loudness") or {},
        }
        print(f"clean render: {len(baseline['codes'])} issue(s), exit {baseline_exit}")
        if baseline["codes"]:
            print(f"  NOTE the baseline is not silent: {baseline['codes']}")

        rows = [measure(env, case) for case in DEFECTS]
        near = [measure(env, case) for case in NEAR_MISSES]
        blind = [measure(env, case) for case in BLIND_SPOTS]
        sweep_rows = sweep(env)
        fps_rows = cross_fps(env)
        static_row = static_long(env)
    finally:
        elapsed = time.monotonic() - started

    discovered = covered_codes()
    matrix_codes = {case.code for case in DEFECTS}
    missed = sorted(discovered - matrix_codes)

    body = render_report(
        env.rein, rows, near, blind, sweep_rows, fps_rows, static_row, baseline, discovered, elapsed,
        preserved_findings(args.report) if args.report else "",
    )
    print()
    print(body)

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(body)
        print(f"\nwrote {args.report}")
    if not args.keep and args.work is None:
        shutil.rmtree(work, ignore_errors=True)

    failed = [row for row in rows if row["pass"] is False]
    bad_near = [row for row in near if row["fired"]]
    if missed:
        print(f"UNCOVERED CODES: {missed}", file=sys.stderr)
    if failed:
        print(f"MISSED: {[row['case'].code for row in failed]}", file=sys.stderr)
    if bad_near:
        print(f"FALSE FIRES: {[row['case'].code for row in bad_near]}", file=sys.stderr)
    if baseline["codes"]:
        print(f"BASELINE NOT SILENT: {baseline['codes']}", file=sys.stderr)
    return 0 if not (failed or bad_near or missed or baseline["codes"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
