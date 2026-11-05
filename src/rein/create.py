"""Create a project, bring footage into it, and lay a first cut.

This is the front door. `rein new` and `rein add` are the only paths that
bring a file into a project, and they existed nowhere before: the schema
could describe media, but nothing could put media in it.

Two speeds, on purpose:

* **Creation writes the project file directly.** There is no history before
  the project exists, so the scaffold is the initial state and `ops.jsonl`
  starts empty. Undo of a brand-new project is deleting its folder.
* **Everything after creation goes through the same validated ops the agent
  uses**, so importing footage later is logged, attributed and undoable
  exactly like an agent's edit.

Media is copied into the project's `assets/` folder by default: a project is
a folder you can move, hand to someone, or commit without it depending on
where your camera put the files. `--reference` keeps the file where it is.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from .media import MediaError, MediaProbe
from .media import probe as default_probe
from .models import Project
from .ops import apply_op
from .session import EditSession

ASSETS_DIR = "assets"
PROJECT_FILE = "project.json"
BED_TRACK = "v1"
MUSIC_TRACK = "a1"
# an audio-only clip on the one audio track v1 supports is a music bed, and a
# music bed dropped over speech at unity is the mistake everybody makes once
MUSIC_GAIN_DB = -18.0

_SLUG = re.compile(r"[^A-Za-z0-9]+")


class CreateError(Exception):
    def __init__(self, code: str, message: str, hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint


# -- ids -----------------------------------------------------------------


def slug(text: str) -> str:
    """An id that satisfies the project schema, derived from a filename."""
    cleaned = _SLUG.sub("-", text).strip("-.").lower()
    if not cleaned or not cleaned[0].isalnum():
        cleaned = f"m{cleaned}" if cleaned else "media"
    return cleaned[:40].strip("-.")


def unique_id(base: str, taken: set[str]) -> str:
    candidate = slug(base)
    if candidate not in taken:
        return candidate
    number = 2
    while f"{candidate}-{number}" in taken:
        number += 1
    return f"{candidate}-{number}"


# -- ingestion -----------------------------------------------------------


@dataclass
class Ingested:
    """One file on its way into a project: probed, named, not yet copied."""

    entry: dict[str, Any]
    source: Path
    probe: MediaProbe
    target: Path | None = None

    @property
    def kind(self) -> str:
        return self.entry["kind"]

    @property
    def media_id(self) -> str:
        return self.entry["id"]


def media_kind(info: MediaProbe, name: str) -> str:
    if info.has_video:
        return "video"
    if info.has_audio:
        return "audio"
    raise CreateError(
        "MEDIA_EMPTY",
        f"{name} has neither a video nor an audio stream",
        "rein edits moving pictures and sound; stills are not supported yet",
    )


def plan_ingest(
    files: Iterable[str | Path],
    project_dir: Path,
    taken: set[str],
    *,
    copy_files: bool = True,
    probe_fn: Callable[[Path], MediaProbe] = default_probe,
) -> list[Ingested]:
    """Probe every file and decide its id, kind and destination.

    Nothing is written here: the caller gets to refuse the whole import
    before a single byte lands on disk.
    """
    project_dir = Path(project_dir)
    taken = set(taken)
    claimed: set[Path] = set()
    planned: list[Ingested] = []
    for item in files:
        source = Path(item).expanduser()
        if not source.exists():
            raise CreateError("MEDIA_MISSING", f"{source} does not exist")
        if source.is_dir():
            raise CreateError(
                "MEDIA_NOT_A_FILE",
                f"{source} is a directory",
                "pass the files themselves for now; folder import is on the list",
            )
        try:
            info = probe_fn(source)
        except MediaError as exc:
            raise CreateError(
                "MEDIA_UNREADABLE",
                str(exc),
                "ffprobe has to be on PATH; `rein doctor` says what this machine has",
            ) from None
        kind = media_kind(info, source.name)
        media_id = unique_id(source.stem, taken)
        taken.add(media_id)
        entry = {"id": media_id, "path": "", "kind": kind}
        target: Path | None = None
        if copy_files:
            target = _free_asset_path(project_dir / ASSETS_DIR / source.name, source, claimed)
            claimed.add(target)
            entry["path"] = f"{ASSETS_DIR}/{target.name}"
        else:
            entry["path"] = os.path.relpath(source.resolve(), project_dir)
        planned.append(Ingested(entry=entry, source=source, probe=info, target=target))
    return planned


def _is_free(target: Path, source: Path, claimed: set[Path]) -> bool:
    if target in claimed:
        return False
    return not (target.exists() and target.resolve() != source.resolve())


def _free_asset_path(target: Path, source: Path, claimed: set[Path]) -> Path:
    """Never overwrite: a second take-a.mp4 becomes take-a-2.mp4.

    Names claimed by earlier files in the same import count as taken: nothing
    has been copied yet when the plan is made, so two files with the same name
    from two folders would otherwise both point at one path.
    """
    if _is_free(target, source, claimed):
        return target
    base = re.sub(r"-\d+$", "", target.stem)
    number = 2
    while True:
        candidate = target.with_name(f"{base}-{number}{target.suffix}")
        if _is_free(candidate, source, claimed):
            return candidate
        number += 1


def materialize(
    planned: Sequence[Ingested], project_dir: Path, *, copy_files: bool = True
) -> None:
    if not copy_files:
        return
    assets = Path(project_dir) / ASSETS_DIR
    assets.mkdir(parents=True, exist_ok=True)
    for item in planned:
        if item.target is None:
            continue
        if item.target.resolve() != item.source.resolve():
            shutil.copy2(item.source, item.target)
        # the project file stores a relative path under assets/, never the
        # absolute one, so the folder stays portable
        item.entry["path"] = f"{ASSETS_DIR}/{item.target.name}"


# -- the first cut -------------------------------------------------------


def _tracks(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return doc.setdefault("tracks", [])


def _track_id_of_kind(doc: dict[str, Any], kind: str) -> str | None:
    for track in doc.get("tracks", []):
        if track.get("kind") == kind:
            return track["id"]
    return None


def _clip_ids(doc: dict[str, Any]) -> set[str]:
    ids = {track["id"] for track in doc.get("tracks", [])}
    ids |= {clip["id"] for track in doc.get("tracks", []) for clip in track.get("clips", [])}
    return ids


def first_cut_ops(
    doc: dict[str, Any], *, gain_db: float = MUSIC_GAIN_DB
) -> list[tuple[str, dict[str, Any]]]:
    """Lay every video end to end on the bed, and every audio clip under it.

    Returns ops rather than mutating, because the same plan has to run two
    ways: applied straight to a scaffold at creation, and applied through the
    log for `rein first-cut` on a live project.
    """
    media = doc.get("media", [])
    video = [item for item in media if item.get("kind") == "video"]
    audio = [item for item in media if item.get("kind") == "audio"]
    if not video:
        raise CreateError(
            "NO_VIDEO_MEDIA",
            "there is no video to lay out",
            "the first video track is the picture, so it needs at least one video file; "
            "`rein add <project> <files...>`",
        )

    ops: list[tuple[str, dict[str, Any]]] = []
    bed = _track_id_of_kind(doc, "video")
    if bed is None:
        bed = BED_TRACK
        ops.append(("add_track", {"track": {"id": bed, "kind": "video", "clips": []}}))
    music = _track_id_of_kind(doc, "audio")
    # the lanes this plan rewrites lose their clips, so their ids come free
    # again: laying a first cut twice keeps `take-a` rather than `take-a-2`
    rewritten = {track for track in (bed, music) if track is not None}
    taken: set[str] = {track["id"] for track in doc.get("tracks", [])}
    taken |= {
        clip["id"]
        for track in doc.get("tracks", [])
        if track["id"] not in rewritten
        for clip in track.get("clips", [])
    }
    clips: list[dict[str, Any]] = []
    for entry in video:
        clip_id = unique_id(entry["id"], taken)
        taken.add(clip_id)
        clips.append(
            {
                "kind": "video",
                "id": clip_id,
                "media": entry["id"],
                "source_in": "media.start",
                "source_out": "media.end",
                # auto = after the clip before it on this track, so the bed
                # stays butt-joined however long each source turns out to be
                "timeline_start": "auto",
            }
        )
    ops.append(("replace_clips", {"track": bed, "clips": clips}))

    if audio:
        music = _track_id_of_kind(doc, "audio")
        if music is None:
            music = MUSIC_TRACK
            ops.append(("add_track", {"track": {"id": music, "kind": "audio", "clips": []}}))
        clips = []
        for entry in audio:
            clip_id = unique_id(entry["id"], taken)
            taken.add(clip_id)
            clips.append(
                {
                    "kind": "audio",
                    "id": clip_id,
                    "media": entry["id"],
                    "source_in": "media.start",
                    "source_out": "media.end",
                    "timeline_start": "auto",
                    "gain_db": gain_db,
                }
            )
        ops.append(("replace_clips", {"track": music, "clips": clips}))

    return ops


def apply_plan(doc: dict[str, Any], ops: Iterable[tuple[str, dict[str, Any]]]) -> list[str]:
    """Run a plan against a plain document (creation, no log)."""
    names = []
    for op, args in ops:
        apply_op(doc, op, args)
        names.append(op)
    return names


# -- creating ------------------------------------------------------------


def scaffold(
    name: str,
    *,
    fps: int = 30,
    width: int = 1920,
    height: int = 1080,
    sample_rate: int = 48000,
) -> dict[str, Any]:
    return {
        "name": name,
        "fps": fps,
        "width": width,
        "height": height,
        "sample_rate": sample_rate,
        "media": [],
        "markers": [],
        "tracks": [],
    }


def project_path_for(directory: str | Path) -> Path:
    """`rein new film` makes film/project.json; `rein new film.json` uses it."""
    path = Path(directory).expanduser()
    return path if path.suffix == ".json" else path / PROJECT_FILE


def create_project(
    directory: str | Path,
    *,
    name: str | None = None,
    fps: int = 30,
    width: int = 1920,
    height: int = 1080,
    sample_rate: int = 48000,
    files: Iterable[str | Path] = (),
    copy_files: bool = True,
    first_cut: bool = True,
    gain_db: float = MUSIC_GAIN_DB,
    probe_fn: Callable[[Path], MediaProbe] = default_probe,
    force: bool = False,
) -> tuple[Path, dict[str, Any]]:
    project_path = project_path_for(directory)
    project_dir = project_path.parent
    if project_path.exists() and not force:
        raise CreateError(
            "PROJECT_EXISTS",
            f"{project_path} already exists",
            "pass --force to overwrite it, or `rein add` to put footage in it",
        )
    project_dir.mkdir(parents=True, exist_ok=True)

    doc = scaffold(name or project_dir.name, fps=fps, width=width, height=height,
                   sample_rate=sample_rate)
    planned = plan_ingest(files, project_dir, set(), copy_files=copy_files, probe_fn=probe_fn)
    if first_cut and planned:
        video = [item for item in planned if item.kind == "video"]
        if not video:
            raise CreateError(
                "NO_VIDEO_MEDIA",
                "only audio was given, and the picture track cannot be empty",
                "add at least one video file, or --no-first-cut and build the cut yourself",
            )
    materialize(planned, project_dir, copy_files=copy_files)
    doc["media"] = [item.entry for item in planned]

    ops: list[str] = []
    clips = 0
    if first_cut and planned:
        plan = first_cut_ops(doc, gain_db=gain_db)
        clips = sum(len(args.get("clips", [])) for name, args in plan if name == "replace_clips")
        ops = apply_plan(doc, plan)
    try:
        Project.model_validate(doc)
    except Exception as exc:  # pragma: no cover - the schema is the guard rail
        raise CreateError("SCHEMA", f"the new project is invalid: {exc}") from None
    project_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return project_path, {
        "media": [item.entry for item in planned],
        "ops": ops,
        "clips": clips,
    }


# -- adding to a live project -------------------------------------------


def import_steps(
    doc: dict[str, Any], item: Ingested, *, clip: bool, gain_db: float
) -> list[tuple[str, dict[str, Any]]]:
    """The batch that brings one file in: the media, the lane if missing, the clip.

    Read against ``doc`` as it will be when this batch runs, so the id it
    picks for the clip cannot collide with one an earlier step just made.
    """
    steps: list[tuple[str, dict[str, Any]]] = [("add_media", {"media": item.entry})]
    if not clip:
        return steps

    kind = item.kind
    lane = _track_id_of_kind(doc, kind)
    if lane is None:
        lane = BED_TRACK if kind == "video" else MUSIC_TRACK
        steps.append(("add_track", {"track": {"id": lane, "kind": kind, "clips": []}}))

    # clip ids and media ids are separate namespaces, so a fresh clip can share
    # the name of the file it came from: `take-c` reads better in a log than
    # `take-c-2`, and the validator checks the two lists independently
    taken = _clip_ids(doc)
    body: dict[str, Any] = {
        "kind": kind,
        "id": unique_id(item.media_id, taken),
        "media": item.media_id,
        "source_in": "media.start",
        "source_out": "media.end",
        "timeline_start": "auto",
    }
    if kind == "audio":
        body["gain_db"] = gain_db
    steps.append(("add_clip", {"track": lane, "clip": body}))
    return steps


def add_files(
    project_path: str | Path,
    files: Iterable[str | Path],
    *,
    copy_files: bool = True,
    clip: bool = True,
    gain_db: float = MUSIC_GAIN_DB,
    author: str = "human",
    session: EditSession | None = None,
) -> dict[str, Any]:
    """Import files into an existing project, one atomic edit per file.

    The whole import is planned against a scratch copy first, so a file that
    would be refused costs nothing at all: no stray copy in assets/, no
    half-applied edit. Each file is then one log record, and one undo.
    """
    path = Path(project_path)
    session = session or EditSession(path, author=author)
    doc = session.project.model_dump(mode="json")
    # media ids are their own namespace: a clip may legitimately share the name
    # of the file it came from, so clip ids do not push the media id along
    taken = {entry["id"] for entry in doc.get("media", [])}
    planned: list[Ingested] = []
    refused: list[dict[str, Any]] = []
    for item in files:
        # one file at a time, so a dropped file that is not media (or is
        # unreadable) costs only itself: the rest of the drop still lands
        try:
            batch = plan_ingest(
                [item],
                path.parent,
                taken,
                copy_files=copy_files,
                probe_fn=session.probe_fn,
            )
        except CreateError as exc:
            error: dict[str, Any] = {"code": exc.code, "message": exc.message}
            if exc.hint:
                error["hint"] = exc.hint
            refused.append({"file": str(item), "error": error})
            continue
        planned.extend(batch)
        taken.update(entry.media_id for entry in batch)
    if not planned and not refused:
        raise CreateError("NO_FILES", "no files were given")
    if not planned:
        return {"added": [], "refused": refused, "project": str(path)}

    scratch = copy.deepcopy(doc)
    plans: list[tuple[Ingested, list[tuple[str, dict[str, Any]]]]] = []
    for item in planned:
        steps = import_steps(scratch, item, clip=clip, gain_db=gain_db)
        for name, args in steps:
            apply_op(scratch, name, args)
        plans.append((item, steps))
    materialize(planned, path.parent, copy_files=copy_files)

    added: list[dict[str, Any]] = []
    for item, steps in plans:
        result = session.apply_many(
            steps, note=f"imported {Path(item.entry['path']).name}"
        )
        if not result["ok"]:
            refused.append({"file": str(item.source), "error": result["error"]})
            continue
        added.append(
            {
                "id": item.media_id,
                "kind": item.kind,
                "path": item.entry["path"],
                "seq": result["seq"],
                "steps": [name for name, _ in steps],
                "clip_id": next(
                    (args["clip"]["id"] for name, args in steps if name == "add_clip"),
                    None,
                ),
                "track": next(
                    (args["track"] if isinstance(args["track"], str) else args["track"]["id"]
                     for name, args in reversed(steps) if name == "add_clip"),
                    None,
                ),
            }
        )

    return {"added": added, "refused": refused, "project": str(path)}


def rebuild_first_cut(
    project_path: str | Path,
    *,
    gain_db: float = MUSIC_GAIN_DB,
    author: str = "human",
    session: EditSession | None = None,
) -> dict[str, Any]:
    """Re-lay every media file end to end, as one atomic, undoable edit."""
    path = Path(project_path)
    session = session or EditSession(path, author=author)
    doc = session.project.model_dump(mode="json")
    ops = first_cut_ops(doc, gain_db=gain_db)
    placed = sum(len(args.get("clips", [])) for name, args in ops if name == "replace_clips")
    result = session.apply_many(
        ops, note=f"first cut: {placed} clip(s) laid end to end"
    )
    if not result["ok"]:
        return {"ok": False, "error": result["error"], "applied": []}
    return {
        "ok": True,
        "seq": result["seq"],
        "steps": [name for name, _ in ops],
        "clips": placed,
        "project": str(path),
    }


def occupied_tracks(doc: dict[str, Any]) -> list[str]:
    """Tracks that already hold clips — what a first cut would overwrite."""
    return [track["id"] for track in doc.get("tracks", []) if track.get("clips")]
