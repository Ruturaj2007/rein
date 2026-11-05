"""The workspace the editor serves.

`rein preview` used to mean "serve this project"; it now means "serve a
workspace", which may have **no project open**. That is what makes a start screen
possible: the app can boot with nothing open, show what you had open last, and
create or open a project from there.

The workspace owns three things the server needs across requests:

* the optional open project (a `PreviewState`, built by a factory so this module
  does not have to import the one that imports it),
* the recent list, in ``~/.rein/recent.json``,
* one background job — indexing — because a Whisper pass takes minutes and the
  page has to be able to watch it without the request hanging.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .create import (
    MUSIC_GAIN_DB,
    CreateError,
    add_files,
    create_project,
    rebuild_first_cut,
)
from .indexer import IndexBuildError, index_project
from .media import MediaError, MediaProbe
from .media import probe as default_probe
from .project import ProjectFileError, load_project
from .session import EditSession

RECENT_LIMIT = 12
DEFAULT_DIR_NAME = "rein"


class WorkspaceError(Exception):
    def __init__(self, code: str, message: str, hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint

    def payload(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.hint:
            error["hint"] = self.hint
        return {"ok": False, "error": error}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _whole(
    value: Any, *, default: int, low: int, high: int, field: str, even: bool = False
) -> int:
    """A whole number out of a request, refused with a reason rather than a 500."""
    if value is None or value == "":
        number = default
    else:
        try:
            number = int(value)
        except (TypeError, ValueError):
            raise WorkspaceError("BAD_ARGS", f"{field} has to be a whole number") from None
    if not low <= number <= high:
        raise WorkspaceError("BAD_ARGS", f"{field} has to be between {low} and {high}")
    if even and number % 2:
        raise WorkspaceError(
            "BAD_ARGS", f"{field} has to be even, because H.264 cannot encode an odd one"
        )
    return number


class Library:
    """The projects you had open, most recent first."""

    def __init__(self, home: Path | None = None):
        self.home = Path(home) if home is not None else Path.home()
        self.path = self.home / ".rein" / "recent.json"

    def read(self) -> list[dict[str, Any]]:
        """The recent list, newest first, with whether each one is still there."""
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        entries = raw.get("projects") if isinstance(raw, dict) else None
        if not isinstance(entries, list):
            return []
        out: list[dict[str, Any]] = []
        for entry in entries[:RECENT_LIMIT]:
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                continue
            path = Path(entry["path"]).expanduser()
            item = {
                "path": str(path),
                "name": entry.get("name") or path.parent.name,
                "opened": entry.get("opened"),
                "exists": path.exists(),
            }
            if item["exists"]:
                try:
                    project = load_project(path)
                except ProjectFileError:
                    item["exists"] = False
                else:
                    item["name"] = project.name or item["name"]
                    item["fps"] = project.fps
                    item["clips"] = sum(len(track.clips) for track in project.tracks)
            out.append(item)
        return out

    def remember(self, project_path: Path) -> None:
        path = Path(project_path).resolve()
        entries = [entry for entry in self.read() if Path(entry["path"]) != path]
        entries.insert(
            0,
            {"path": str(path), "name": path.parent.name, "opened": _now()},
        )
        self._write(entries[:RECENT_LIMIT])

    def forget(self, project_path: Path) -> None:
        path = Path(project_path).resolve()
        self._write(
            [entry for entry in self.read() if Path(entry["path"]) != path]
        )

    def _write(self, entries: list[dict[str, Any]]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            trimmed = [{k: v for k, v in entry.items() if k in ("path", "name", "opened")} for entry in entries]
            self.path.write_text(
                json.dumps({"projects": trimmed}, indent=2) + "\n", encoding="utf-8"
            )
        except OSError:
            # an unwritable home directory should not stop the editor serving
            pass


class Job:
    """One background task with a tail of progress lines, for the page to poll."""

    TAIL = 80

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.name: str | None = None
        self.running = False
        self.done = False
        self.error: str | None = None
        self.lines: list[str] = []
        self.started: str | None = None
        self.finished: str | None = None
        self.result: dict[str, Any] | None = None

    def start(self, name: str, target: Callable[[Callable[[str], None]], Any]) -> bool:
        """Run ``target(emit)`` on a thread. False if one is already running."""
        with self._lock:
            if self.running:
                return False
            self.name = name
            self.running = True
            self.done = False
            self.error = None
            self.lines = []
            self.started = _now()
            self.finished = None
            self.result = None
        threading.Thread(target=self._run, args=(target,), daemon=True).start()
        return True

    def _run(self, target: Callable[[Callable[[str], None]], Any]) -> None:
        try:
            result = target(self.line)
        except (
            MediaError,
            IndexBuildError,
            CreateError,
            ProjectFileError,
            WorkspaceError,
            OSError,
        ) as exc:
            with self._lock:
                self.error = f"{type(exc).__name__}: {exc}"
        except Exception as exc:  # keep the server alive; surface the failure
            with self._lock:
                self.error = f"{type(exc).__name__}: {exc}"
        else:
            with self._lock:
                self.result = result if isinstance(result, dict) else None
        finally:
            with self._lock:
                self.running = False
                self.done = True
                self.finished = _now()

    def line(self, message: str) -> None:
        with self._lock:
            self.lines.append(str(message))
            if len(self.lines) > self.TAIL:
                del self.lines[: -self.TAIL]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "name": self.name,
                "running": self.running,
                "done": self.done,
                "error": self.error,
                "lines": list(self.lines),
                "started": self.started,
                "finished": self.finished,
                "result": self.result,
            }


class Workspace:
    def __init__(
        self,
        project_path: str | Path | None = None,
        *,
        preview_factory: Callable[[Path], Any],
        probe_fn: Callable[[Path], MediaProbe] = default_probe,
        library: Library | None = None,
        default_dir: Path | None = None,
    ):
        self.preview_factory = preview_factory
        self.probe_fn = probe_fn
        self.library = library if library is not None else Library()
        self.default_dir = Path(default_dir) if default_dir is not None else Path.home() / "Documents" / DEFAULT_DIR_NAME
        self.job = Job()
        self.preview: Any = None
        self.project_path: Path | None = None
        self.error: dict[str, Any] | None = None
        if project_path is not None:
            try:
                self.open_project(project_path)
            except WorkspaceError as exc:
                # a bad path on the command line still serves: the page says so
                self.error = exc.payload()["error"]

    # -- state -------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self.preview is not None

    # The open project's own state, so the request handlers can ask the
    # workspace rather than reaching through it everywhere. Only meaningful
    # while a project is open; the routes guard on that.
    @property
    def output(self) -> Path | None:
        return self.preview.output if self.preview is not None else None

    @property
    def base_dir(self) -> Path | None:
        return self.preview.base_dir if self.preview is not None else None

    @property
    def agent(self) -> Any:
        return self.preview.agent if self.preview is not None else None

    def snapshot(self) -> dict[str, Any]:
        workspace = {
            "open": self.is_open,
            "recents": self.library.read(),
            "default_dir": str(self.default_dir),
            "job": self.job.snapshot(),
            "error": self.error,
        }
        if self.preview is None:
            return {"ok": False, "project": None, "workspace": workspace}
        payload = self.preview.snapshot()
        payload["workspace"] = workspace
        return payload

    # -- projects ----------------------------------------------------------

    def _project_file(self, path: str | Path) -> Path:
        candidate = Path(path).expanduser()
        return candidate / "project.json" if candidate.is_dir() else candidate

    def open_project(self, path: str | Path) -> dict[str, Any]:
        project_path = self._project_file(path)
        if not project_path.exists():
            raise WorkspaceError(
                "PROJECT_NOT_FOUND",
                f"there is no project at {project_path}",
                "a project is a folder with a project.json in it",
            )
        try:
            load_project(project_path)
        except ProjectFileError as exc:
            raise WorkspaceError("PROJECT_UNREADABLE", str(exc)) from None
        self.preview = self.preview_factory(project_path)
        self.project_path = project_path
        self.error = None
        self.library.remember(project_path)
        return {
            "ok": True,
            "project": str(project_path.resolve()),
            "recents": self.library.read(),
        }

    def close_project(self) -> dict[str, Any]:
        self.preview = None
        self.project_path = None
        return {"ok": True, "project": None, "recents": self.library.read()}

    def create(
        self,
        *,
        directory: str | Path,
        name: str,
        fps: int | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> dict[str, Any]:
        """A new project folder under ``directory``, open and ready to import."""
        parent = Path(directory).expanduser()
        if not name.strip():
            raise WorkspaceError("NO_NAME", "the project needs a name")
        folder = parent / name.strip()
        try:
            project_path, summary = create_project(
                folder,
                name=name.strip(),
                fps=_whole(fps, default=30, low=1, high=120, field="fps"),
                width=_whole(width, default=1920, low=16, high=7680, field="width", even=True),
                height=_whole(height, default=1080, low=16, high=7680, field="height", even=True),
                first_cut=False,
                probe_fn=self.probe_fn,
            )
        except CreateError as exc:
            raise WorkspaceError(exc.code, exc.message, exc.hint) from None
        opened = self.open_project(project_path)
        opened["created"] = str(project_path)
        opened["summary"] = summary
        return opened

    def _require_project(self) -> Path:
        if self.project_path is None:
            raise WorkspaceError(
                "NO_PROJECT",
                "no project is open",
                "create one, or open a folder that has a project.json in it",
            )
        return self.project_path

    def import_files(self, paths: list[Path]) -> dict[str, Any]:
        """Bring uploaded files into the open project, one atomic edit each."""
        project_path = self._require_project()
        session = EditSession(project_path, author="human", probe_fn=self.probe_fn)
        try:
            result = add_files(
                project_path,
                paths,
                copy_files=False,  # they were uploaded straight into assets/
                session=session,
            )
        except CreateError as exc:
            raise WorkspaceError(exc.code, exc.message, exc.hint) from None
        return result

    def first_cut(self, gain_db: float = MUSIC_GAIN_DB) -> dict[str, Any]:
        project_path = self._require_project()
        session = EditSession(project_path, author="human", probe_fn=self.probe_fn)
        result = rebuild_first_cut(project_path, gain_db=gain_db, session=session)
        if not result["ok"]:
            error = result["error"]
            raise WorkspaceError(error["code"], error["message"], error.get("hint"))
        return result

    def start_index(self, force: bool = False) -> dict[str, Any]:
        project_path = self._require_project()

        def target(emit: Callable[[str], None]) -> dict[str, Any]:
            return index_project(project_path, force=force, progress=emit)

        started = self.job.start("index", target)
        if not started:
            raise WorkspaceError(
                "JOB_RUNNING",
                f"a {self.job.name} is already running",
                "wait for it to finish",
            )
        return {"ok": True, "job": self.job.snapshot()}
