"""Render procedural compositions with Remotion, once per content hash.

The project stays the source of truth: a graphic clip carries a composition
id and props, never a path to pixels. The first render of a given
(composition, props, duration, fps, size) writes a transparent WebM under
``.rein/graphics``; every later render reuses it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .compositions import COMPOSITIONS, render_payload
from .media import MediaError, probe
from .resolver import ResolvedTimeline


class GraphicError(RuntimeError):
    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


def graphics_project() -> Path:
    """Locate the Remotion sidecar (``graphics/`` in a source checkout)."""
    override = os.environ.get("REIN_GRAPHICS_DIR")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[2] / "graphics"


def _remotion(root: Path) -> Path:
    binary = root / "node_modules" / ".bin" / "remotion"
    if not binary.exists():
        raise GraphicError(
            "the Remotion sidecar is not installed",
            f"run: cd {root} && npm install",
        )
    return binary


def _browser() -> str | None:
    """Prefer a real Chrome: Remotion's headless shell is opaque on some macOS."""
    override = os.environ.get("REIN_BROWSER")
    if override:
        return override
    if sys.platform == "darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ]
        for candidate in candidates:
            if Path(candidate).exists():
                return candidate
        return None
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _render(
    root: Path,
    payload: dict,
    composition: str,
    duration_frames: int,
    output: Path,
) -> None:
    spec = COMPOSITIONS[composition]
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [
        str(_remotion(root)),
        "render",
        str(root / "src" / "index.ts"),
        spec["remotion"],
        str(output),
        f"--props={json.dumps(payload, sort_keys=True)}",
        f"--frames=0-{duration_frames - 1}",
        f"--width={payload['width']}",
        f"--height={payload['height']}",
        f"--fps={payload['fps']}",
        "--codec=vp9",
        "--pixel-format=yuva420p",
        "--image-format=png",
        "--muted",
        "--log=error",
    ]
    browser = _browser()
    if browser:
        command.append(f"--browser-executable={browser}")
    try:
        result = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=900,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        output.unlink(missing_ok=True)
        raise GraphicError(f"could not run Remotion: {exc}") from None
    if result.returncode != 0:
        output.unlink(missing_ok=True)
        tail = "\n".join((result.stderr or result.stdout).strip().splitlines()[-20:])
        raise GraphicError(
            f"Remotion failed for {composition} (exit {result.returncode}):\n{tail}",
            f"run: cd {root} && npm install",
        )
    if not output.exists() or output.stat().st_size == 0:
        output.unlink(missing_ok=True)
        raise GraphicError(f"Remotion finished but wrote no file for {composition}")


def materialize_graphics(timeline: ResolvedTimeline) -> None:
    """Ensure every graphic clip has pixels and a probe on the timeline."""
    clips = [
        clip
        for track_id in timeline.graphic_track_ids
        for clip in timeline.tracks[track_id]
    ]
    if not clips:
        return
    root = graphics_project()
    _remotion(root)
    for clip in clips:
        if clip.composition is None:
            raise GraphicError(f"graphic clip {clip.clip_id!r} has no composition")
        path = clip.media_path
        if not path.exists() or path.stat().st_size == 0:
            payload = render_payload(
                clip.composition,
                clip.props,
                duration_frames=clip.duration,
                fps=timeline.fps,
                width=timeline.width,
                height=timeline.height,
            )
            _render(root, payload, clip.composition, clip.duration, path)
        try:
            info = probe(path)
        except MediaError as exc:
            raise GraphicError(f"rendered graphic is unreadable: {exc}") from None
        if not info.has_video:
            raise GraphicError(f"rendered graphic {path.name} has no video stream")
        timeline.probes[clip.media_id] = info
