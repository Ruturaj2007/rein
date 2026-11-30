"""Localhost preview: watch the timeline and a proxy render update live.

The page polls /api/state; when project.json changes the server re-renders a
360p proxy in the background and swaps it in. Human edits from the page post
to /api/edit and /api/undo, which apply through the same validated EditSession
as the CLI and the agent, authored `human`.
"""

from __future__ import annotations

import json
import os
import socketserver
import sqlite3
import subprocess
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from .agent_run import AgentRun
from .comments import CommentError, add_comment, read_comments, set_resolved
from .compositions import COMPOSITIONS
from .create import ASSETS_DIR, MUSIC_GAIN_DB
from .duck import build_windows
from .indexer import SCHEMA_VERSION, db_path
from .media import MediaProbe, probe as default_probe
from .project import ProjectFileError, load_project
from .render import RenderError, render
from .session import EditSession, SessionError, read_log
from .timeline_tools import ToolBox
from .upload import UploadError, cleanup as cleanup_uploads, receive as receive_uploads
from .validator import Report, validate
from .view import issues_payload, timeline_payload
from .workspace import Workspace, WorkspaceError

DEFAULT_PORT = 8765

# The only names a browser may use to reach this server. Comparing Origin to
# Host proves nothing under DNS rebinding: the attacker's page resolves its own
# hostname to 127.0.0.1, so both headers carry that same attacker-chosen name.
# What defeats it is refusing every name the attacker can own.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _host_allowed(value: str) -> bool:
    """True when a Host header names the loopback interface, port or not."""
    if not value:
        return False
    try:
        parsed = urllib.parse.urlsplit("//" + value)
        parsed.port  # a non-numeric or out-of-range port raises here
    except ValueError:
        return False
    if "@" in parsed.netloc or parsed.path or parsed.query or parsed.fragment:
        return False
    hostname = parsed.hostname
    return hostname is not None and hostname.lower() in _LOOPBACK_HOSTS


_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".ico": "image/x-icon",
}


def app_dist() -> Path | None:
    """Where the built React app lives, if it has been built.

    ``npm run build`` in ``app/`` writes into the package, so an installed
    rein serves the app without a separate copy; REIN_APP_DIST overrides it
    for development and tests.
    """
    here = Path(__file__).resolve()
    candidates = []
    override = os.environ.get("REIN_APP_DIST")
    if override:
        candidates.append(Path(override))
    candidates.extend(
        [
            here.parent / "app_dist",
            here.parents[2] / "app" / "dist",
        ]
    )
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate.resolve()
    return None


APP_NOT_BUILT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>rein app</title>
<style>
 body { margin: 0; min-height: 100vh; display: grid; place-items: center;
        background: #0a0a0b; color: #ececee;
        font: 13px/1.6 -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif; }
 .card { max-width: 480px; padding: 32px 36px; border: 1px solid rgba(255,255,255,.07);
         border-radius: 14px; background: #0f0f11; }
 h1 { font-size: 15px; font-weight: 500; margin: 0 0 10px; letter-spacing: -.01em; }
 p { color: #a2a2a8; margin: 0 0 14px; }
 code { display: block; padding: 10px 12px; border-radius: 8px; margin: 0 0 10px;
        background: rgba(255,255,255,.035); color: #e2d6bd;
        font: 11.5px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace; }
 a { color: #b8c6ba; text-decoration: none; border-bottom: 1px solid rgba(169,194,173,.3); }
</style></head><body><div class="card">
<h1>The app has not been built yet</h1>
<p>Build the React surface once, then reload this page. The classic preview
keeps working at <a href="/">/</a>.</p>
<code>cd app && npm install && npm run build</code>
<p>In the repository root. Requires Node 20+. The build lands in
<code style="display:inline;padding:0;background:none;color:#a2a2a8">src/rein/app_dist/</code>
and needs no dev server at runtime.</p>
</div></body></html>"""


class PreviewState:
    def __init__(
        self,
        project_path: Path,
        *,
        probe_fn: Callable[[Path], MediaProbe] = default_probe,
        namespace: str | None = None,
    ):
        self.project_path = Path(project_path)
        self.base_dir = self.project_path.parent
        self.probe_fn = probe_fn
        # The proxy is one file per project, so a second server streaming the
        # same project would rewrite the file the first is serving. Each server
        # carries a namespace — the port it actually bound — so its snapshot is
        # its own. An empty namespace keeps the pre-namespace single path.
        self.namespace = str(namespace) if namespace else ""
        self._lock = threading.Lock()
        self._snapshot_lock = threading.Lock()
        self._validated_signature: tuple[int, int] | None = None
        self._project = None
        self._report: Report | None = None
        self._load_error: str | None = None
        self._render_signature: tuple[int, int] | None = None
        self._ready_signature: tuple[int, int] | None = None
        self._failed_signature: tuple[int, int] | None = None
        self._token = 0
        self._error: str | None = None
        self._speech: list[tuple[float, float]] = []
        self.agent = AgentRun(self.project_path, probe_fn=probe_fn)

    # -- paths -------------------------------------------------------------

    @property
    def snapshot_dir(self) -> Path:
        """This server's snapshot directory, keyed by the port it bound.

        Two servers on one project write to different directories, so neither
        overwrites the file the other is streaming.
        """
        root = self.base_dir / ".rein" / "preview"
        return root / self.namespace if self.namespace else root

    @property
    def output(self) -> Path:
        return self.snapshot_dir / "preview.mp4"

    # -- internals ---------------------------------------------------------

    def _renderable(self) -> bool:
        """Is there a picture to render, or is the project still empty?"""
        report = self._report
        if report is None or not report.ok or report.resolved is None:
            return False
        return any(
            report.resolved.tracks.get(track_id)
            for track_id in report.resolved.video_track_ids
        )

    def _current_signature(self) -> tuple[int, int] | None:
        try:
            stat = self.project_path.stat()
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def _revalidate(self, signature: tuple[int, int] | None) -> None:
        if signature == self._validated_signature:
            return
        self._validated_signature = signature
        self._load_error = None
        self._project = None
        self._report = None
        if signature is None:
            self._load_error = f"project file not found: {self.project_path}"
            return
        try:
            project = load_project(self.project_path)
        except ProjectFileError as exc:
            self._load_error = str(exc)
            return
        self._project = project
        self._report = validate(project, self.base_dir, probe_fn=self.probe_fn)

    def _ensure_render(self, signature: tuple[int, int] | None) -> None:
        if signature is None:
            return
        if not self._renderable():
            # nothing is placed yet: leave the empty state alone rather than
            # failing a render of a film with no picture
            return
        with self._lock:
            if signature in (
                self._ready_signature,
                self._render_signature,
                self._failed_signature,
            ):
                return
            self._render_signature = signature
            self._failed_signature = None
            self._error = None
        threading.Thread(target=self._build, args=(signature,), daemon=True).start()

    def _build(self, signature: tuple[int, int]) -> None:
        try:
            project = load_project(self.project_path)
            report = validate(project, self.base_dir, probe_fn=self.probe_fn)
            if not report.ok or report.resolved is None:
                issue = report.errors[0]
                raise RenderError(f"{issue.code}: {issue.message}")
            self.output.parent.mkdir(parents=True, exist_ok=True)
            temp = self.output.with_name("preview.tmp.mp4")
            speech = (
                build_windows(self.project_path)
                if any(
                    clip.duck_db < 0
                    for clips in report.resolved.tracks.values()
                    for clip in clips
                )
                else []
            )
            render(report.resolved, temp, proxy=True, speech=speech)
            os.replace(temp, self.output)
            self._extract_poster()
            with self._lock:
                self._speech = speech
                self._ready_signature = signature
                self._token += 1
        except (RenderError, ProjectFileError, OSError) as exc:
            with self._lock:
                self._error = str(exc)
                self._failed_signature = signature
        except Exception as exc:  # keep the server alive; surface the failure
            with self._lock:
                self._error = f"{type(exc).__name__}: {exc}"
                self._failed_signature = signature
        finally:
            with self._lock:
                self._render_signature = None

    def _beat_grids(self) -> dict[str, dict[str, Any]]:
        db = db_path(self.base_dir)
        if not db.exists():
            return {}
        try:
            conn = sqlite3.connect(db)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
        except sqlite3.Error:
            return {}
        try:
            version = conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
            if version is None or int(version["value"]) != SCHEMA_VERSION:
                return {}
            grids = {
                row["media_id"]: {
                    "bpm": float(row["bpm"]),
                    "strength": float(row["strength"]),
                    "times": [],
                }
                for row in conn.execute(
                    "SELECT media_id, bpm, strength FROM beat_grid"
                )
            }
            for row in conn.execute(
                "SELECT media_id, time_ms FROM beats ORDER BY media_id, idx"
            ):
                grids.get(row["media_id"], {}).setdefault("times", []).append(
                    row["time_ms"] / 1000.0
                )
            return grids
        except (sqlite3.Error, TypeError, ValueError):
            return {}
        finally:
            conn.close()

    def _extract_poster(self) -> None:
        poster = self.output.with_name("poster.jpg")
        temp = poster.with_name("poster.tmp.jpg")
        try:
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-ss", "0.2", "-i", str(self.output),
                    "-frames:v", "1", "-q:v", "4", str(temp),
                ],
                check=True,
                capture_output=True,
            )
            os.replace(temp, poster)
        except (OSError, subprocess.CalledProcessError):
            temp.unlink(missing_ok=True)

    # -- public ------------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        with self._snapshot_lock:
            return self._snapshot()

    def _snapshot(self) -> dict[str, Any]:
        signature = self._current_signature()
        self._revalidate(signature)
        self._ensure_render(signature)

        with self._lock:
            rendering = self._render_signature is not None
            ready = self._ready_signature == signature
            token = self._token
            error = self._error
            has_video = self._ready_signature is not None and self.output.exists()
            has_poster = has_video and self.output.with_name("poster.jpg").exists()

        project = self._project
        report = self._report
        ok = self._load_error is None and report is not None and report.ok
        timeline = (
            timeline_payload(project, report.resolved)
            if ok and project is not None and report is not None and report.resolved is not None
            else None
        )

        if self._load_error is not None:
            status = "invalid"
        elif report is not None and not report.ok:
            status = "invalid"
        elif error and not ready:
            status = "error"
        elif rendering:
            status = "rendering"
        elif ok and not ready:
            # a valid project with nothing placed yet is idle, not "rendering
            # forever": there is no render coming
            status = "rendering" if self._renderable() else "idle"
        elif ready:
            status = "ready"
        else:
            status = "idle"

        preview: dict[str, Any] = {
            "status": status,
            "url": f"/preview.mp4?v={token}" if has_video else None,
            "poster": f"/poster.jpg?v={token}" if has_poster else None,
            "stale": bool(has_video and not ready),
            "error": error,
        }

        errors = issues_payload(report.errors) if report is not None else []
        warnings = issues_payload(report.warnings) if report is not None else []
        if self._load_error is not None:
            errors.insert(0, {"code": "PROJECT_UNREADABLE", "path": str(self.project_path), "message": self._load_error})

        try:
            log = read_log(self.project_path)
            # An undo does not delete its record, it names it: a record is rolled back
            # when some later record's "undoes" points at its seq.
            rolled_back = {record["undoes"] for record in log if "undoes" in record}
            can_undo = any(
                "undoes" not in record and record.get("seq") not in rolled_back
                for record in log
            )
            ops = [
                {
                    "seq": record.get("seq"),
                    "ts": record.get("ts"),
                    "author": record.get("author"),
                    "op": record.get("op"),
                    "args": record.get("args"),
                    "note": record.get("note"),
                    "undoes": record.get("undoes"),
                    "rolled_back": record.get("seq") in rolled_back,
                }
                for record in log[-10:][::-1]
            ]
        except SessionError as exc:
            ops = []
            warnings.append({"code": "LOG_UNREADABLE", "path": ".rein/ops.jsonl", "message": str(exc)})

        try:
            comments = read_comments(self.project_path)
        except CommentError as exc:
            comments = []
            warnings.append({"code": exc.code, "path": ".rein/comments.json", "message": exc.message})

        project_info: dict[str, Any] = {"path": str(self.project_path.resolve())}
        if project is not None:
            project_info.update(
                {
                    "name": project.name,
                    "fps": project.fps,
                    "width": project.width,
                    "height": project.height,
                }
            )
        if timeline is not None:
            project_info["duration"] = timeline["duration"]

        return {
            "ok": ok,
            "project": project_info,
            "timeline": timeline,
            "compositions": [
                {
                    "id": name,
                    "label": spec["label"],
                    "description": spec["description"],
                    "props": spec["props"],
                }
                for name, spec in COMPOSITIONS.items()
            ],
            "beats": self._beat_grids() if timeline else {},
            "speech": [list(window) for window in self._speech],
            "issues": {"errors": errors, "warnings": warnings},
            "preview": preview,
            "ops": ops,
            "can_undo": can_undo,
            "comments": comments,
            "agent": self.agent.snapshot(),
        }


# -- HTTP -------------------------------------------------------------------


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def make_handler(state: Workspace, *, classic: bool = False):
    """Routes over a workspace, which may have no project open.

    Every route that needs a project asks for one through `_project` first, so a
    request that arrives before anything is open gets a 409 naming the reason
    instead of an exception. The React app at `/app/` is the surface; `/` sends
    you there unless `--classic` asks for the older page.
    """

    class Handler(BaseHTTPRequestHandler):
        server_version = "rein-preview"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def _redirect(self, location: str) -> None:
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _project(self) -> Any:
            """The open project, or None after answering 409."""
            if state.preview is None:
                self._send(
                    409,
                    _json_bytes(
                        {
                            "ok": False,
                            "error": {
                                "code": "NO_PROJECT",
                                "message": "no project is open",
                                "hint": "create one from the start screen, or `rein new`",
                            },
                        }
                    ),
                    "application/json",
                )
                return None
            return state.preview

        def _workspace_action(self, action: Callable[[dict[str, Any]], Any], ok: int = 200) -> None:
            """Run a workspace action against a guarded JSON payload."""
            payload = self._guarded_payload()
            if payload is None:
                return
            try:
                result = action(payload)
            except WorkspaceError as exc:
                self._send(409, _json_bytes(exc.payload()), "application/json")
                return
            self._send(ok, _json_bytes(result), "application/json")

        def _send(self, status: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def _serve_app(self, route: str) -> None:
            dist = app_dist()
            if dist is None:
                self._send(
                    503,
                    APP_NOT_BUILT.encode("utf-8"),
                    "text/html; charset=utf-8",
                )
                return
            relative = route[len("/app/") :] or "index.html"
            if ".." in Path(relative).parts:
                self.send_error(404)
                return
            target = (dist / relative).resolve()
            try:
                target.relative_to(dist)
            except ValueError:
                self.send_error(404)
                return
            if target.is_dir():
                target = target / "index.html"
            try:
                body = target.read_bytes()
            except OSError:
                # a client-side route that is not a file falls back to the
                # shell; assets should 404 rather than return HTML
                if "." in Path(relative).name:
                    self.send_error(404)
                    return
                target = dist / "index.html"
                try:
                    body = target.read_bytes()
                except OSError:
                    self.send_error(404)
                    return
            content_type = _CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
            cache = (
                "public, max-age=31536000, immutable"
                if relative.startswith("assets/")
                else "no-store"
            )
            self._send(200, body, content_type, cache)

        def _serve_video(self) -> None:
            project = self._project()
            if project is None:
                return
            path = project.output
            try:
                size = path.stat().st_size
                handle = path.open("rb")
            except OSError:
                self.send_error(404, "no preview rendered yet")
                return
            with handle:
                start, end = 0, size - 1
                status = 200
                header = self.headers.get("Range")
                if header and header.startswith("bytes="):
                    spec = header[6:].split(",")[0].strip()
                    first, _, last = spec.partition("-")
                    try:
                        if first:
                            start = int(first)
                            end = int(last) if last else size - 1
                        else:
                            start = max(0, size - int(last))
                        end = min(end, size - 1)
                        start = max(0, start)
                    except ValueError:
                        start, end = 0, size - 1
                    else:
                        if start > end:
                            self.send_response(416)
                            self.send_header("Content-Range", f"bytes */{size}")
                            self.end_headers()
                            return
                        status = 206

                length = end - start + 1
                self.send_response(status)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def _read_json(self) -> Any:
            raw_length = self.headers.get("Content-Length", "")
            try:
                length = int(raw_length)
            except ValueError:
                raise ValueError("invalid Content-Length") from None
            if length <= 0:
                raise ValueError("missing request body")
            if length > 1_000_000:
                raise ValueError("request body is too large")
            try:
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ValueError("request body is not valid JSON") from None

        def _cross_origin(self) -> bool:
            host = self.headers.get("Host", "")
            if not _host_allowed(host):
                return True
            origin = self.headers.get("Origin")
            if not origin:
                return False
            return urllib.parse.urlparse(origin).netloc != host

        def _guarded_payload(self) -> dict[str, Any] | None:
            if self._cross_origin():
                self.send_error(403, "cross-origin requests are not allowed")
                return None
            content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if content_type != "application/json":
                self.send_error(415, "requests must be sent as application/json")
                return None
            try:
                payload = self._read_json()
            except ValueError as exc:
                self.send_error(400, str(exc))
                return None
            if not isinstance(payload, dict):
                self.send_error(400, "the request body must be a JSON object")
                return None
            return payload

        def _handle_edit(self, route: str) -> None:
            payload = self._guarded_payload()
            if payload is None:
                return
            project = self._project()
            if project is None:
                return
            try:
                session = EditSession(project.project_path, author="human", probe_fn=state.probe_fn)
                if route == "/api/undo":
                    result = session.undo()
                else:
                    op = payload.get("op")
                    args = payload.get("args", {})
                    if not isinstance(op, str) or not isinstance(args, dict):
                        self.send_error(400, "op must be a string and args a JSON object")
                        return
                    result = session.apply(op, args)
            except (ProjectFileError, SessionError) as exc:
                result = {"ok": False, "error": {"code": "EDIT_FAILED", "message": str(exc)}}
            status = 200 if result.get("ok") else 409
            self._send(status, _json_bytes(result), "application/json")

        def _handle_cut(self) -> None:
            """One click on the timeline: tighten a clip, or a whole track."""
            payload = self._guarded_payload()
            if payload is None:
                return
            what = payload.get("what", "silences")
            if what not in ("silences", "fillers"):
                self.send_error(400, "what must be 'silences' or 'fillers'")
                return
            args: dict[str, Any] = {}
            for key in ("track", "clip_id", "min_gap", "pad"):
                if key in payload:
                    args[key] = payload[key]
            if not isinstance(args.get("track"), str):
                self.send_error(400, "track must be a string")
                return
            if "clip_id" in args and args["clip_id"] is not None and not isinstance(
                args["clip_id"], str
            ):
                self.send_error(400, "clip_id must be a string or null")
                return
            if what == "fillers":
                args.pop("min_gap", None)
            project = self._project()
            if project is None:
                return
            try:
                session = EditSession(project.project_path, author="human", probe_fn=state.probe_fn)
                tool = "cut_fillers" if what == "fillers" else "cut_silences"
                result = ToolBox(project.project_path, session).call(tool, args)
            except (ProjectFileError, SessionError) as exc:
                result = {"ok": False, "error": {"code": "CUT_FAILED", "message": str(exc)}}
            status = 200 if result.get("ok") else 409
            self._send(status, _json_bytes(result), "application/json")

        def _handle_agent_start(self) -> None:
            payload = self._guarded_payload()
            if payload is None:
                return
            project = self._project()
            if project is None:
                return
            model = payload.get("model")
            if model is not None and not isinstance(model, str):
                self.send_error(400, "model must be a string")
                return
            result = project.agent.start(payload.get("prompt"), model)
            status = 200 if result.get("ok") else 409
            self._send(status, _json_bytes(result), "application/json")

        def _handle_agent_decision(self) -> None:
            payload = self._guarded_payload()
            if payload is None:
                return
            project = self._project()
            if project is None:
                return
            decision = payload.get("decision")
            if not isinstance(decision, str):
                self.send_error(400, "decision must be a string")
                return
            result = project.agent.decide(decision)
            status = 200 if result.get("ok") else 409
            self._send(status, _json_bytes(result), "application/json")

        def _handle_comment(self, resolve: bool) -> None:
            payload = self._guarded_payload()
            if payload is None:
                return
            project = self._project()
            if project is None:
                return
            try:
                if resolve:
                    comment = set_resolved(
                        project.project_path,
                        str(payload.get("id") or ""),
                        bool(payload.get("resolved", True)),
                        author="human",
                    )
                else:
                    comment = add_comment(
                        project.project_path,
                        payload.get("at"),
                        payload.get("text"),
                        author="human",
                    )
            except CommentError as exc:
                result = {"ok": False, "error": {"code": exc.code, "message": exc.message}}
                self._send(409, _json_bytes(result), "application/json")
                return
            self._send(200, _json_bytes({"ok": True, "comment": comment}), "application/json")

        # -- the front door -------------------------------------------------

        def _handle_project_new(self) -> None:
            def action(payload: dict[str, Any]) -> dict[str, Any]:
                return state.create(
                    directory=payload.get("directory") or state.default_dir,
                    name=str(payload.get("name") or ""),
                    fps=payload.get("fps"),
                    width=payload.get("width"),
                    height=payload.get("height"),
                )

            self._workspace_action(action)

        def _handle_project_open(self) -> None:
            def action(payload: dict[str, Any]) -> dict[str, Any]:
                path = payload.get("path")
                if not isinstance(path, str) or not path.strip():
                    raise WorkspaceError("NO_PATH", "opening a project needs a path")
                return state.open_project(path)

            self._workspace_action(action)

        def _handle_project_close(self) -> None:
            self._workspace_action(lambda _payload: state.close_project())

        def _handle_import(self) -> None:
            """Files dropped on the page: written into assets/, then logged in.

            The browser cannot hand over a path, so the body *is* the files. They
            land in ``assets/`` first and are then registered through the same
            atomic import the CLI uses — media and clip in one undoable edit.
            """
            if self._cross_origin():
                self.send_error(403, "cross-origin requests are not allowed")
                return
            project = self._project()
            if project is None:
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            try:
                received = receive_uploads(
                    self.rfile,
                    content_length=length,
                    content_type=self.headers.get("Content-Type", ""),
                    dest_dir=project.base_dir / ASSETS_DIR,
                )
            except UploadError as exc:
                body: dict[str, Any] = {
                    "ok": False,
                    "error": {"code": exc.code, "message": exc.message},
                }
                if exc.hint:
                    body["error"]["hint"] = exc.hint
                status = 413 if exc.code == "TOO_LARGE" else 400
                self._send(status, _json_bytes(body), "application/json")
                return

            saved: list[Path] = received["saved"]
            try:
                result = state.import_files(saved)
            except WorkspaceError as exc:
                cleanup_uploads(saved)
                self._send(409, _json_bytes(exc.payload()), "application/json")
                return
            # a file the harness refused does not belong in assets/
            kept = {
                (project.base_dir / item["path"]).resolve() for item in result["added"]
            }
            cleanup_uploads(path for path in saved if path.resolve() not in kept)
            result["skipped"] = received["skipped"]
            result["ok"] = True
            self._send(200, _json_bytes(result), "application/json")

        def _handle_index(self) -> None:
            self._workspace_action(
                lambda payload: state.start_index(force=bool(payload.get("force")))
            )

        def _handle_first_cut(self) -> None:
            def action(payload: dict[str, Any]) -> dict[str, Any]:
                gain = payload.get("gain_db", MUSIC_GAIN_DB)
                try:
                    gain_db = float(gain)
                except (TypeError, ValueError):
                    raise WorkspaceError(
                        "BAD_ARGS", "gain_db has to be a number of decibels"
                    ) from None
                return {"ok": True, **state.first_cut(gain_db=gain_db)}

            self._workspace_action(action)

        def do_POST(self) -> None:  # noqa: N802
            route = urllib.parse.urlparse(self.path).path
            if route in ("/api/edit", "/api/undo"):
                self._handle_edit(route)
            elif route == "/api/cut":
                self._handle_cut()
            elif route == "/api/agent":
                self._handle_agent_start()
            elif route == "/api/agent/decision":
                self._handle_agent_decision()
            elif route == "/api/comment":
                self._handle_comment(resolve=False)
            elif route == "/api/comment/resolve":
                self._handle_comment(resolve=True)
            elif route == "/api/project/new":
                self._handle_project_new()
            elif route == "/api/project/open":
                self._handle_project_open()
            elif route == "/api/project/close":
                self._handle_project_close()
            elif route == "/api/import":
                self._handle_import()
            elif route == "/api/index":
                self._handle_index()
            elif route == "/api/first-cut":
                self._handle_first_cut()
            else:
                self.send_error(404)

        def do_GET(self) -> None:  # noqa: N802
            route = urllib.parse.urlparse(self.path).path
            if route == "/":
                if classic:
                    self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
                else:
                    # the app is the surface; / is the address people type
                    self._redirect("/app/")
            elif route == "/app":
                self._redirect("/app/")
            elif route.startswith("/app/"):
                self._serve_app(route)
            elif route == "/api/state":
                self._send(200, _json_bytes(state.snapshot()), "application/json")
            elif route == "/preview.mp4":
                self._serve_video()
            elif route == "/poster.jpg":
                project = self._project()
                if project is None:
                    return
                try:
                    body = project.output.with_name("poster.jpg").read_bytes()
                except OSError:
                    self.send_error(404)
                else:
                    self._send(200, body, "image/jpeg")
            else:
                self.send_error(404)

        def do_HEAD(self) -> None:  # noqa: N802
            if urllib.parse.urlparse(self.path).path == "/preview.mp4":
                project = self._project()
                if project is None:
                    return
                try:
                    size = project.output.stat().st_size
                except OSError:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(size))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
            else:
                self.send_error(404)

    return Handler


class _PreviewHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self) -> None:
        # Skip HTTPServer's socket.getfqdn(): reverse DNS can block for many
        # seconds on macOS with flaky resolvers, delaying every startup.
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = port


def create_server(
    project_path: str | Path | None = None,
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    *,
    probe_fn: Callable[[Path], MediaProbe] = default_probe,
    library: Any = None,
    classic: bool = False,
) -> tuple[ThreadingHTTPServer, Workspace]:
    """Serve a workspace. With no project, the app starts on the start screen."""
    # The proxy is one file per project, so two servers on one project must not
    # share it. The port is only known after the socket binds, and the workspace
    # may open its project before that, so the namespace is patched in once the
    # real port exists: the factory reads it for later opens, and a preview the
    # workspace already created is updated in place.
    namespace = {"port": str(port)}

    def preview_factory(path: Path) -> PreviewState:
        return PreviewState(path, probe_fn=probe_fn, namespace=namespace["port"])

    workspace = Workspace(
        project_path,
        preview_factory=preview_factory,
        probe_fn=probe_fn,
        library=library,
    )
    server = _PreviewHTTPServer((host, port), make_handler(workspace, classic=classic))
    namespace["port"] = str(server.server_address[1])
    if workspace.preview is not None:
        workspace.preview.namespace = namespace["port"]
    return server, workspace


def serve(
    project_path: str | Path | None = None,
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
    classic: bool = False,
) -> None:
    server, workspace = create_server(project_path, host, port, classic=classic)
    bound_host, bound_port = server.server_address[:2]
    url = f"http://{bound_host}:{bound_port}/"
    print(f"preview: {url}", flush=True)
    if workspace.project_path is not None:
        print(f"project: {workspace.project_path.resolve()}", flush=True)
    else:
        print("project: none yet — the app opens on the start screen", flush=True)
    if classic:
        print("page:    the classic dashboard (--classic); the app is at /app/", flush=True)
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()


__all__ = ["PreviewState", "Workspace", "create_server", "serve"]


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>rein preview</title>
<style>
  :root {
    --bg: #0a0a0b;
    --surface: #0f0f11;
    --line: rgba(255, 255, 255, .065);
    --line-soft: rgba(255, 255, 255, .04);
    --text: #ececee;
    --text-dim: #a2a2a8;
    --text-faint: #6b6b73;
    --ready: #a9c2ad;
    --warn: #cfb78f;
    --error: #cf9a9a;
    --radius: 14px;
  }
  * { box-sizing: border-box; }
  html { color-scheme: dark; }
  body {
    margin: 0;
    background:
      radial-gradient(1100px 480px at 50% -240px, rgba(255, 255, 255, .035), transparent 70%),
      var(--bg);
    color: var(--text);
    font: 13px/1.55 -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  ::selection { background: rgba(255, 255, 255, .14); }
  .shell { max-width: 1240px; margin: 0 auto; padding: 0 40px 48px; }

  .topbar {
    display: flex; align-items: center; justify-content: space-between;
    height: 68px; border-bottom: 1px solid var(--line);
  }
  .brand {
    display: flex; align-items: center; gap: 10px;
    font-size: 11px; letter-spacing: .18em; text-transform: uppercase;
    color: var(--text-faint);
  }
  .brand .mark { width: 6px; height: 6px; border-radius: 1px; background: var(--text-dim); }
  .brand b { color: var(--text); font-weight: 500; letter-spacing: .24em; }
  .brand em { font-style: normal; }
  .topbar-actions { display: flex; align-items: center; gap: 16px; }
  .app-link {
    color: var(--text-faint); text-decoration: none; font-size: 10.5px;
    letter-spacing: .04em; padding-bottom: 1px;
    border-bottom: 1px solid transparent; transition: color .15s ease, border-color .15s ease;
  }
  .app-link:hover { color: var(--text-dim); border-color: var(--line); }

  .badge {
    display: inline-flex; flex: none; align-items: center; gap: 8px;
    padding: 5px 11px 5px 10px; border-radius: 999px;
    border: 1px solid var(--line); background: rgba(255, 255, 255, .025);
    color: var(--text-dim); font-size: 10.5px; letter-spacing: .03em;
  }
  .badge .dot { width: 5px; height: 5px; border-radius: 50%; background: var(--text-faint); }
  .badge.ready { color: #b8c6ba; border-color: rgba(169, 194, 173, .16); background: rgba(169, 194, 173, .045); }
  .badge.ready .dot { background: var(--ready); }
  .badge.rendering { color: #c6b79f; border-color: rgba(207, 183, 143, .14); background: rgba(207, 183, 143, .04); }
  .badge.rendering .dot { background: var(--warn); animation: breathe 1.8s ease-in-out infinite; }
  .badge.error, .badge.invalid { color: #c7a1a1; border-color: rgba(207, 154, 154, .16); background: rgba(207, 154, 154, .04); }
  .badge.error .dot, .badge.invalid .dot { background: var(--error); }
  @keyframes breathe { 0%, 100% { opacity: 1; } 50% { opacity: .35; } }
  @media (prefers-reduced-motion: reduce) { .badge.rendering .dot { animation: none; } }

  main {
    display: grid; grid-template-columns: minmax(0, 1fr) 400px;
    gap: 44px; align-items: start; padding: 34px 0 0;
  }
  main > * { min-width: 0; }
  .intro { margin-bottom: 24px; }
  h1 {
    margin: 0 0 8px; font-size: 27px; line-height: 1.15;
    font-weight: 500; letter-spacing: -.02em;
  }
  .meta { color: var(--text-faint); font-size: 11.5px; font-variant-numeric: tabular-nums; }

  .player {
    border: 1px solid var(--line); border-radius: var(--radius);
    overflow: hidden; background: #000;
    box-shadow: 0 1px 0 rgba(255, 255, 255, .03) inset, 0 30px 80px rgba(0, 0, 0, .32);
  }
  video { display: block; width: 100%; aspect-ratio: 16 / 9; background: #000; }
  .under {
    display: flex; align-items: baseline; justify-content: space-between;
    gap: 16px; margin-top: 12px; padding: 0 2px;
    color: var(--text-faint); font-size: 11px;
  }
  #status { color: var(--text-dim); }
  #status.error { color: var(--error); }
  .quality { letter-spacing: .04em; white-space: nowrap; }

  .issues { list-style: none; margin: 22px 0 0; padding: 0; display: grid; gap: 9px; }
  .issues[hidden] { display: none; }
  .issues li {
    border-left: 1px solid rgba(207, 154, 154, .45);
    padding: 1px 0 1px 12px; color: var(--text-dim); font-size: 11.5px;
  }
  .issues li.warn { border-left-color: rgba(207, 183, 143, .4); }
  .issues .code {
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 9.5px; letter-spacing: .05em; color: var(--text-faint);
    text-transform: uppercase; margin-right: 8px;
  }
  .issues .hint { margin-top: 2px; color: var(--text-faint); font-size: 11px; }

  .rail { display: flex; flex-direction: column; gap: 36px; }
  .block { min-width: 0; }
  .label-row {
    display: flex; align-items: baseline; justify-content: space-between;
    gap: 12px; margin-bottom: 14px;
  }
  h2 {
    margin: 0; font-size: 9.5px; font-weight: 600;
    text-transform: uppercase; letter-spacing: .16em; color: var(--text-faint);
  }
  .hint { color: var(--text-faint); font-size: 10px; font-variant-numeric: tabular-nums; }

  .ruler {
    position: relative; height: 17px; margin-left: 38px;
    border-bottom: 1px solid var(--line);
  }
  .ruler span {
    position: absolute; top: 0; transform: translateX(-50%);
    font-size: 9.5px; color: var(--text-faint); font-variant-numeric: tabular-nums;
  }
  .ruler span.first { transform: none; }
  .ruler span.last { transform: translateX(-100%); }

  .track-row {
    display: grid; grid-template-columns: 28px minmax(0, 1fr);
    gap: 10px; align-items: center; margin-top: 8px;
  }
  .track-label {
    font-size: 9.5px; color: var(--text-faint); text-transform: uppercase;
    letter-spacing: .08em; font-variant-numeric: tabular-nums;
  }
  .lane {
    position: relative; height: 26px; overflow: hidden;
    border-radius: 5px; background: rgba(255, 255, 255, .022);
  }
  .clip {
    position: absolute; top: 3px; bottom: 3px;
    display: flex; align-items: center; padding: 0 7px;
    overflow: hidden; white-space: nowrap;
    border-radius: 3px; border: 1px solid rgba(255, 255, 255, .08);
    background: rgba(255, 255, 255, .07);
    color: #d6d6da; font-size: 10px; letter-spacing: .01em;
    transition: background .15s ease, border-color .15s ease;
    cursor: grab; touch-action: none; user-select: none;
  }
  .clip.audio {
    background: rgba(255, 255, 255, .035);
    border-color: rgba(255, 255, 255, .05);
    color: var(--text-dim);
  }
  .clip.overlay {
    background: rgba(203, 213, 225, .05);
    border-color: rgba(203, 213, 225, .13);
  }
  /* graphics are text and motion, not footage: a warmer, quieter tint */
  .clip.graphic {
    background: rgba(232, 195, 122, .055);
    border-color: rgba(232, 195, 122, .17);
    color: #e2d6bd;
  }
  .clip.graphic.sel {
    background: rgba(232, 195, 122, .12);
    border-color: rgba(232, 195, 122, .42);
    color: #f0e6d2;
  }
  .clip:hover { background: rgba(255, 255, 255, .11); border-color: rgba(255, 255, 255, .14); }
  .clip.sel {
    border-color: rgba(169, 194, 173, .45);
    background: rgba(169, 194, 173, .12);
    color: #e6ece7;
  }
  .clip.dragging { cursor: grabbing; }
  .clip .edge {
    position: absolute; top: 0; bottom: 0; width: 7px; cursor: col-resize;
  }
  .clip .edge.l { left: 0; }
  .clip .edge.r { right: 0; }
  .beat {
    position: absolute; top: 0; bottom: 0; width: 1px; z-index: 1;
    background: rgba(169, 194, 173, .28); pointer-events: none;
  }

  .fade {
    position: absolute; top: 0; bottom: 0; z-index: 2; pointer-events: none;
  }
  .fade.in  { left: 0;  background: linear-gradient(90deg, rgba(0,0,0,.8), rgba(0,0,0,0)); }
  .fade.out { right: 0; background: linear-gradient(90deg, rgba(0,0,0,0), rgba(0,0,0,.8)); }

  .trans {
    position: absolute; top: 0; bottom: 0; z-index: 2; pointer-events: none;
    background: repeating-linear-gradient(
      135deg, rgba(169, 194, 173, .22) 0 1px, rgba(169, 194, 173, 0) 1px 5px
    );
  }
  .trans.in  { left: 0;  border-right: 1px solid rgba(169, 194, 173, .26); }
  .trans.out { right: 0; border-left: 1px solid rgba(169, 194, 173, .26); }

  .duck {
    position: absolute; top: 0; bottom: 0; z-index: 2; pointer-events: none;
    background: rgba(0, 0, 0, .34);
    border-left: 1px solid rgba(169, 194, 173, .22);
    border-right: 1px solid rgba(169, 194, 173, .22);
  }

  .markers { display: flex; flex-wrap: wrap; gap: 6px; margin: 12px 0 0 38px; }
  .markers[hidden] { display: none; }
  .marker {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 3px 8px; border-radius: 999px; border: 1px solid var(--line);
    font-size: 10px; color: var(--text-dim);
  }
  .marker::before { content: ""; width: 4px; height: 4px; border-radius: 50%; background: var(--text-faint); }
  .marker .time { color: var(--text-faint); font-variant-numeric: tabular-nums; }

  table.clips { width: 100%; border-collapse: collapse; margin-top: 20px; }
  .clips thead th {
    padding: 0 0 8px; text-align: left;
    font-size: 9px; font-weight: 600; letter-spacing: .12em; text-transform: uppercase;
    color: var(--text-faint); border-bottom: 1px solid var(--line);
  }
  .clips thead th.num { text-align: right; }
  .clips tbody td {
    padding: 7px 0; border-bottom: 1px solid var(--line-soft);
    color: var(--text-dim); font-size: 11.5px; font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .clips tbody tr:last-child td { border-bottom: 0; }
  .clips tbody tr { cursor: pointer; }
  .clips tbody tr.sel td { color: var(--text); }
  .clips tbody tr.sel td:first-child { box-shadow: inset 2px 0 0 var(--ready); }
  .clip-name { color: var(--text); }
  .track-tag {
    margin-left: 7px; font-size: 8.5px; letter-spacing: .08em;
    text-transform: uppercase; color: var(--text-faint);
  }
  .clips td.num { text-align: right; padding-left: 14px; }
  .clips thead th:last-child, .clips td.media { padding-left: 20px; }
  .clips td.media { color: var(--text-faint); }

  .history { list-style: none; margin: 0; padding: 0; }
  .history li { padding: 11px 0; border-top: 1px solid var(--line-soft); }
  .history li:first-child { border-top: 0; padding-top: 0; }
  .history .what { font-size: 12px; line-height: 1.5; color: var(--text-dim); }
  .history .what b { color: var(--text); font-weight: 500; }
  .history .detail { margin-top: 2px; font-size: 10.5px; color: var(--text-faint); font-variant-numeric: tabular-nums; }
  .history .opmeta {
    margin-top: 3px; font-size: 9px; letter-spacing: .06em;
    text-transform: uppercase; color: var(--text-faint);
  }
  .history .opmeta .sep { margin: 0 6px; opacity: .5; }
  /* a rolled-back edit stays in the log; it just stops speaking as loudly */
  .history li.rolled .what { color: var(--text-faint); text-decoration: line-through; text-decoration-color: var(--line); }
  .history li.rolled .detail, .history li.rolled .opmeta { opacity: .55; }
  .history .empty { color: var(--text-faint); font-size: 11.5px; }

  .tools { display: flex; align-items: center; gap: 10px; }
  button.ghost {
    border: 1px solid var(--line); background: transparent; color: var(--text-dim);
    padding: 5px 9px; border-radius: 6px;
    font: 9.5px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    letter-spacing: .08em; text-transform: uppercase; cursor: pointer;
    transition: color .15s ease, border-color .15s ease;
  }
  button.ghost:hover { color: var(--text); border-color: rgba(255, 255, 255, .16); }
  button.ghost:disabled { opacity: .35; cursor: default; }
  button.ghost:disabled:hover { color: var(--text-dim); border-color: var(--line); }

  .inspector-head { display: flex; align-items: baseline; gap: 8px; margin: 0 0 14px; }
  .inspector-head b { font-size: 13px; font-weight: 500; color: var(--text); }
  .fields { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 12px; }
  .field { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
  .field.wide { grid-column: 1 / -1; }
  .field label {
    font-size: 9px; letter-spacing: .12em; text-transform: uppercase; color: var(--text-faint);
  }
  .field input {
    width: 100%; padding: 6px 8px; border-radius: 6px;
    border: 1px solid var(--line); background: rgba(255, 255, 255, .025);
    color: var(--text); font: 11.5px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace;
    font-variant-numeric: tabular-nums;
  }
  .field input:focus {
    outline: none; border-color: rgba(255, 255, 255, .2); background: rgba(255, 255, 255, .045);
  }
  .field select {
    width: 100%; padding: 6px 8px; border-radius: 6px;
    border: 1px solid var(--line); background: rgba(255, 255, 255, .025);
    color: var(--text); font: 11.5px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace;
    appearance: none; cursor: pointer;
  }
  .field select:focus {
    outline: none; border-color: rgba(255, 255, 255, .2); background: rgba(255, 255, 255, .045);
  }

  .flash {
    position: fixed; right: 24px; bottom: 22px; max-width: 380px;
    padding: 9px 12px; border-radius: 8px;
    border: 1px solid rgba(207, 154, 154, .22); background: rgba(26, 17, 17, .94);
    color: var(--error); font-size: 11px; line-height: 1.45;
    box-shadow: 0 18px 50px rgba(0, 0, 0, .4);
  }
  .flash[hidden] { display: none; }

  textarea#agentPrompt {
    width: 100%; min-height: 66px; resize: vertical; box-sizing: border-box;
    padding: 9px 10px; border-radius: 8px; border: 1px solid var(--line);
    background: rgba(255, 255, 255, .025); color: var(--text);
    font: 12px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  }
  textarea#agentPrompt::placeholder { color: var(--text-faint); }
  textarea#agentPrompt:focus {
    outline: none; border-color: rgba(255, 255, 255, .2); background: rgba(255, 255, 255, .04);
  }
  .agent-controls { display: flex; align-items: center; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
  button.primary {
    border: 1px solid rgba(169, 194, 173, .38); background: rgba(169, 194, 173, .11);
    color: #dfe8e0; padding: 6px 11px; border-radius: 6px;
    font: 9.5px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    letter-spacing: .08em; text-transform: uppercase; cursor: pointer;
    transition: background .15s ease, border-color .15s ease;
  }
  button.primary:hover { background: rgba(169, 194, 173, .18); border-color: rgba(169, 194, 173, .55); }
  button.primary:disabled { opacity: .35; cursor: default; }
  .agent-events {
    list-style: none; margin: 14px 0 0; padding: 0;
    max-height: 190px; overflow-y: auto;
  }
  .agent-events[hidden] { display: none; }
  .agent-events li {
    display: flex; align-items: baseline; gap: 8px;
    padding: 5px 0; border-top: 1px solid var(--line-soft);
    font-size: 10.5px; line-height: 1.4;
  }
  .agent-events li:first-child { border-top: 0; }
  .agent-events .step {
    width: 16px; flex: none; text-align: right;
    color: var(--text-faint); font-variant-numeric: tabular-nums;
  }
  .agent-events .tool {
    flex: none; color: var(--text);
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 10px;
  }
  .agent-events .args {
    min-width: 0; color: var(--text-faint); overflow: hidden;
    text-overflow: ellipsis; white-space: nowrap;
  }
  .agent-events li.bad .tool { color: var(--error); }
  .approval {
    margin-top: 14px; padding: 12px 13px; border-radius: 9px;
    border: 1px solid rgba(207, 183, 143, .24); background: rgba(207, 183, 143, .05);
  }
  .approval[hidden] { display: none; }
  .approval .kicker {
    font-size: 9px; letter-spacing: .13em; text-transform: uppercase; color: var(--warn);
  }
  .approval .what { margin-top: 6px; font-size: 12px; color: var(--text); }
  .approval .what b { font-weight: 500; }
  .approval .detail {
    margin-top: 4px; font-size: 10px; color: var(--text-faint);
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    overflow-wrap: anywhere;
  }
  .agent-note { margin-top: 13px; font-size: 12px; line-height: 1.55; color: var(--text-dim); }
  .agent-note[hidden] { display: none; }
  .agent-note.error { color: var(--error); }
  .agent-note .code {
    display: block; margin-bottom: 2px; font-size: 9.5px; letter-spacing: .05em;
    text-transform: uppercase; color: var(--text-faint);
  }
  textarea#noteText {
    width: 100%; min-height: 44px; resize: vertical; box-sizing: border-box;
    padding: 8px 10px; border-radius: 8px; border: 1px solid var(--line);
    background: rgba(255, 255, 255, .025); color: var(--text);
    font: 11.5px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  }
  textarea#noteText::placeholder { color: var(--text-faint); }
  textarea#noteText:focus {
    outline: none; border-color: rgba(255, 255, 255, .2); background: rgba(255, 255, 255, .04);
  }
  .notes { list-style: none; margin: 14px 0 0; padding: 0; max-height: 230px; overflow-y: auto; }
  .notes li { padding: 9px 0; border-top: 1px solid var(--line-soft); }
  .notes li:first-child { border-top: 0; padding-top: 0; }
  .notes .empty { color: var(--text-faint); font-size: 11.5px; }
  .notes .when {
    border: 0; background: none; padding: 0; cursor: pointer;
    color: var(--text-faint); font: 10px ui-monospace, SFMono-Regular, Menlo, monospace;
    font-variant-numeric: tabular-nums; border-bottom: 1px dotted rgba(255, 255, 255, .18);
  }
  .notes .when:hover { color: var(--text); }
  .notes .body { margin-top: 4px; font-size: 11.5px; line-height: 1.5; color: var(--text-dim); }
  .notes li.resolved .body { color: var(--text-faint); opacity: .65; }
  .notes .meta {
    display: flex; align-items: center; gap: 10px; margin-top: 4px;
    font-size: 9px; letter-spacing: .06em; text-transform: uppercase; color: var(--text-faint);
  }
  .notes .meta button.link {
    border: 0; background: none; padding: 0; cursor: pointer;
    color: var(--text-faint); font: 9px/1 -apple-system, BlinkMacSystemFont, sans-serif;
    letter-spacing: .06em; text-transform: uppercase;
  }
  .notes .meta button.link:hover { color: var(--text); }

  footer {
    display: flex; align-items: baseline; justify-content: space-between;
    gap: 20px; margin-top: 48px; padding-top: 16px;
    border-top: 1px solid var(--line);
    color: var(--text-faint); font-size: 10px; letter-spacing: .03em;
  }
  .path {
    max-width: 60%; overflow: hidden; text-overflow: ellipsis;
    white-space: nowrap; direction: ltr;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 9.5px;
  }

  @media (max-width: 980px) {
    .shell { padding: 0 22px 40px; }
    .topbar { height: 58px; }
    main { grid-template-columns: 1fr; gap: 34px; padding-top: 28px; }
    .rail { border-top: 1px solid var(--line); padding-top: 30px; }
    h1 { font-size: 23px; }
    .issues { margin-top: 18px; }
  }
  @media (max-width: 520px) {
    .under { flex-direction: column; gap: 3px; }
    footer { flex-direction: column; gap: 6px; }
    .path { max-width: 100%; text-align: left; }
  }
</style>
</head>
<body>
<div class="shell">
  <header class="topbar">
    <div class="brand"><span class="mark"></span><b>rein</b><em>preview</em></div>
    <span class="topbar-actions">
      <a class="app-link" href="/app/">Open app</a>
      <span id="badge" class="badge"><i class="dot"></i><span id="badgeText">Loading</span></span>
    </span>
  </header>

  <main>
    <section class="stage">
      <div class="intro">
        <h1 id="name">rein</h1>
        <div class="meta" id="meta"></div>
      </div>
      <div class="player">
        <video id="video" controls muted loop playsinline></video>
      </div>
      <div class="under">
        <span id="status">Waiting for the first render</span>
        <span class="quality">360p proxy</span>
      </div>
      <ul class="issues" id="issues" hidden></ul>
    </section>

    <aside class="rail">
      <section class="block" id="agentBlock">
        <div class="label-row"><h2>Agent</h2><span class="hint" id="agentMeta"></span></div>
        <textarea id="agentPrompt" rows="3" placeholder="Tell rein what to edit. It reads the transcript and timeline, then proposes edits you can approve."></textarea>
        <div class="agent-controls">
          <button class="primary" id="agentRun" type="button">Run agent</button>
          <button class="ghost" id="agentStop" type="button" hidden>Stop</button>
          <span class="hint" id="agentStatus"></span>
        </div>
        <ol class="agent-events" id="agentEvents" hidden></ol>
        <div class="approval" id="approval" hidden>
          <div class="kicker">Review edit</div>
          <div class="what" id="approvalWhat"></div>
          <div class="detail" id="approvalDetail"></div>
          <div class="agent-controls">
            <button class="primary" type="button" data-decision="y">Apply</button>
            <button class="ghost" type="button" data-decision="n">Decline</button>
            <button class="ghost" type="button" data-decision="a">Apply all</button>
            <button class="ghost" type="button" data-decision="stop">Stop</button>
          </div>
        </div>
        <div class="agent-note" id="agentNote" hidden></div>
      </section>
      <section class="block">
        <div class="label-row">
          <h2>Timeline</h2>
          <span class="tools">
            <span class="hint" id="duration"></span>
            <button class="ghost" id="tightenBtn" type="button"
                    title="Cut the indexed pauses out of the selected clip, or out of the whole picture track">
              Cut pauses
            </button>
            <button class="ghost" id="fillerBtn" type="button"
                    title="Cut the indexed filler words (uh, um) out of the selected clip, or out of the whole picture track">
              Cut fillers
            </button>
          </span>
        </div>
        <div class="timeline">
          <div class="ruler" id="ruler"></div>
          <div id="tracks"></div>
          <div class="markers" id="markers" hidden></div>
        </div>
        <table class="clips" id="clips"></table>
      </section>
      <section class="block" id="inspector" hidden>
        <div class="label-row">
          <h2>Inspector</h2>
          <button class="ghost" id="removeBtn" type="button">Remove</button>
        </div>
        <div class="inspector-head">
          <b id="inspName"></b>
          <span class="track-tag" id="inspTrack"></span>
          <span class="hint" id="inspMedia"></span>
        </div>
        <div class="fields" id="fields"></div>
      </section>
      <section class="block">
        <div class="label-row"><h2>Notes</h2><span class="hint" id="notesCount"></span></div>
        <textarea id="noteText" rows="2" placeholder="Review note at the current playhead"></textarea>
        <div class="agent-controls">
          <button class="ghost" id="noteAdd" type="button">Add note</button>
          <span class="hint">visible to the agent</span>
        </div>
        <ol class="notes" id="notes"></ol>
      </section>
      <section class="block">
        <div class="label-row">
          <h2>History</h2>
          <span class="tools">
            <span class="hint" id="historyCount"></span>
            <button class="ghost" id="undoBtn" type="button" disabled>Undo</button>
          </span>
        </div>
        <ol class="history" id="ops"></ol>
      </section>
    </aside>
  </main>

  <footer>
    <span>rein preview &middot; localhost &middot; every edit is logged</span>
    <span class="path" id="path"></span>
  </footer>
  <div class="flash" id="flash" hidden></div>
</div>
<script>
let videoUrl = null;
let posterUrl = null;
let lastRendered = null;
let latest = null;
let selected = null;
let drag = null;
const params = new URLSearchParams(location.search);
let pendingSelection = params.get("clip")
  ? {clip: params.get("clip"), track: params.get("track")}
  : null;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function fmt(value) {
  return Number(value).toFixed(3) + "s";
}

function fmtAnchor(value) {
  if (typeof value === "number") return fmt(value);
  return value === undefined || value === null ? "" : String(value);
}

function graphicSummary(clip) {
  const props = clip.props || {};
  return props.text || props.name || clip.media;
}

function clipId(args) {
  return args.clip_id || (args.clip && args.clip.id) || "clip";
}

function describe(op) {
  const a = op.args || {};
  if (op.op === "trim_clip") {
    const parts = [];
    if (a.source_in !== undefined) parts.push("in " + fmtAnchor(a.source_in));
    if (a.source_out !== undefined) parts.push("out " + fmtAnchor(a.source_out));
    return {verb: "Trimmed", subject: clipId(a), detail: parts.join("  \u00b7  ")};
  }
  if (op.op === "add_clip") {
    const clip = a.clip || {};
    const parts = [];
    if (a.track) parts.push("on " + a.track);
    if (clip.timeline_start !== undefined) parts.push("at " + fmtAnchor(clip.timeline_start));
    if (clip.media) parts.push("media " + clip.media);
    return {verb: "Added", subject: clip.id || "clip", detail: parts.join("  \u00b7  ")};
  }
  if (op.op === "add_graphic") {
    const clip = a.clip || {};
    const parts = [];
    if (a.track) parts.push("on " + a.track);
    if (clip.composition) parts.push(clip.composition);
    if (clip.timeline_start !== undefined) parts.push("at " + fmtAnchor(clip.timeline_start));
    return {verb: "Added", subject: clip.id || "graphic", detail: parts.join("  \u00b7  ")};
  }
  if (op.op === "set_graphic") {
    const parts = [];
    if (a.composition) parts.push(a.composition);
    if (a.props) parts.push("props");
    if (a.duration !== undefined) parts.push(a.duration + "s");
    return {verb: "Rewrote", subject: clipId(a), detail: parts.join("  \u00b7  ")};
  }
  if (op.op === "set_layout") {
    const parts = [];
    for (const key of ["x", "y", "scale", "opacity"]) {
      if (a[key] !== undefined) parts.push(key + " " + a[key]);
    }
    return {verb: "Placed", subject: clipId(a), detail: parts.join("  \u00b7  ")};
  }
  if (op.op === "trim_head") {
    const parts = [];
    if (a.source_in !== undefined) parts.push("in " + fmtAnchor(a.source_in));
    if (a.timeline_start !== undefined) parts.push("start " + fmtAnchor(a.timeline_start));
    return {verb: "Trimmed head of", subject: clipId(a), detail: parts.join("  \u00b7  ")};
  }
  if (op.op === "move_clip") {
    return {verb: "Moved", subject: clipId(a), detail: "to " + fmtAnchor(a.timeline_start)};
  }
  if (op.op === "remove_clip") {
    return {verb: "Removed", subject: clipId(a), detail: a.track ? "from " + a.track : ""};
  }
  if (op.op === "set_speed") {
    return {verb: "Sped", subject: clipId(a), detail: a.speed + "x"};
  }
  if (op.op === "set_audio") {
    return {verb: "Adjusted", subject: clipId(a), detail: "gain " + a.gain_db + " dB"};
  }
  if (op.op === "set_fade") {
    const parts = [];
    if (a.fade_in !== undefined) parts.push("in " + a.fade_in + "s");
    if (a.fade_out !== undefined) parts.push("out " + a.fade_out + "s");
    return {verb: "Faded", subject: clipId(a), detail: parts.join("  \u00b7  ")};
  }
  if (op.op === "set_transition") {
    const kind = a.transition_kind || "dissolve";
    const seconds = a.transition_in;
    if (seconds === 0) return {verb: "Cleared transition on", subject: clipId(a), detail: ""};
    return {
      verb: "Blended",
      subject: clipId(a),
      detail: kind + (seconds === undefined ? "" : " " + seconds + "s"),
    };
  }
  if (op.op === "set_duck") {
    const parts = [];
    if (a.duck_db !== undefined) parts.push(a.duck_db + " dB under speech");
    if (a.duck_pad !== undefined) parts.push("pad " + a.duck_pad + "s");
    return {verb: "Ducked", subject: clipId(a), detail: parts.join("  \u00b7  ")};
  }
  if (op.op === "replace_clips") {
    const count = (a.clips || []).length;
    const noun = count === 1 ? "clip" : "clips";
    return {verb: "Rewrote", subject: a.track || "track", detail: count + " " + noun};
  }
  if (op.op === "set_markers") {
    const markers = (a.markers || []).map(m => (m.name || "marker") + " @ " + fmtAnchor(m.at));
    return {verb: "Set", subject: "markers", detail: markers.join("  \u00b7  ")};
  }
  return {verb: "Applied", subject: op.op || "edit", detail: ""};
}

function opTime(ts) {
  if (!ts) return "";
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) return String(ts).slice(11, 16);
  return date.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
}

function renderIssues(s) {
  const list = document.getElementById("issues");
  list.replaceChildren();
  const all = [
    ...s.issues.errors.map(i => ({...i, severity: "error"})),
    ...s.issues.warnings.map(i => ({...i, severity: "warning"})),
  ];
  list.hidden = all.length === 0;
  for (const issue of all) {
    const li = el("li", issue.severity === "warning" ? "warn" : "");
    li.append(el("code", "code", issue.code), el("span", null, issue.message));
    if (issue.path) li.append(el("div", "hint", issue.path + (issue.hint ? " \u2014 " + issue.hint : "")));
    else if (issue.hint) li.append(el("div", "hint", issue.hint));
    list.append(li);
  }
}

function renderTimeline(s) {
  const ruler = document.getElementById("ruler");
  const tracks = document.getElementById("tracks");
  const markersHost = document.getElementById("markers");
  const table = document.getElementById("clips");
  const durationLabel = document.getElementById("duration");
  ruler.replaceChildren();
  tracks.replaceChildren();
  markersHost.replaceChildren();
  table.replaceChildren();

  if (!s.timeline) {
    durationLabel.textContent = "";
    table.hidden = true;
    return;
  }
  table.hidden = false;
  const blockAt = new Map();
  const duration = s.timeline.duration || 0;
  let clipCount = 0;
  for (const track of s.timeline.tracks) clipCount += track.clips.length;
  durationLabel.textContent = fmt(duration) + "  \u00b7  " + clipCount + " clips";

  [0, 0.5, 1].forEach((fraction, index) => {
    const tick = el("span", index === 0 ? "first" : index === 2 ? "last" : "", fmt(duration * fraction));
    tick.style.left = (fraction * 100) + "%";
    ruler.append(tick);
  });

  const baseVideo = s.timeline.tracks.find((entry) => entry.kind === "video");
  for (const track of s.timeline.tracks) {
    const overlay = track.kind === "video" && baseVideo && track.id !== baseVideo.id;
    const isGraphic = track.kind === "graphics";
    const row = el("div", "track-row");
    row.append(el("div", "track-label", track.id));
    const lane = el("div", "lane");
    for (const clip of track.clips) {
      const left = duration ? (clip.start / duration) * 100 : 0;
      const width = duration ? ((clip.end - clip.start) / duration) * 100 : 0;
      const chosen = selected && selected.track === track.id && selected.clip === clip.id;
      const label = isGraphic ? clip.id + "  \u00b7  " + graphicSummary(clip) : clip.id;
      const block = el("div", "clip" + (track.kind === "audio" ? " audio" : "") + (overlay ? " overlay" : "") + (isGraphic ? " graphic" : "") + (chosen ? " sel" : ""), label);
      block.style.left = left + "%";
      block.style.width = width + "%";
      if (isGraphic) {
        block.title = clip.id + "  \u00b7  " + fmt(clip.start) + "\u2013" + fmt(clip.end) + "  \u00b7  " + clip.media + "  \u00b7  " + JSON.stringify(clip.props || {});
      } else {
        block.title = clip.id + "  \u00b7  " + fmt(clip.start) + "\u2013" + fmt(clip.end) + "  \u00b7  media " + clip.media + ((clip.speed || 1) === 1 ? "" : "  \u00b7  " + Number(clip.speed).toFixed(2) + "x");
      }
      if (overlay) {
        block.title += "  \u00b7  at " + Math.round(clip.x || 0) + "," + Math.round(clip.y || 0) + "  \u00b7  " + Math.round((clip.scale ?? 1) * 100) + "%  \u00b7  " + Math.round((clip.opacity ?? 1) * 100) + "% opaque";
      }
      if (Number(clip.transition_in || 0) > 0) {
        block.title += "  \u00b7  " + (clip.transition_kind || "dissolve") + " " + Number(clip.transition_in).toFixed(2) + "s in";
      }
      block.dataset.track = track.id;
      block.dataset.clip = clip.id;
      blockAt.set(track.id + ":" + clip.id, block);
      if (!isGraphic) block.append(el("span", "edge l"), el("span", "edge r"));
      const visible = Math.max(.0001, clip.end - clip.start);
      for (const [key, side] of [["fade_in", "in"], ["fade_out", "out"]]) {
        const seconds = Number(clip[key] || 0);
        if (seconds <= 0) continue;
        const ramp = el("span", "fade " + side);
        ramp.style.width = Math.min(100, (seconds / visible) * 100) + "%";
        ramp.title = "fade " + side + " " + seconds.toFixed(3) + "s";
        block.append(ramp);
      }
      const ducked = Number(clip.duck_db || 0);
      if (ducked < 0) {
        const pad = Number(clip.duck_pad || 0);
        for (const window of s.speech || []) {
          const lo = Math.max(clip.start, window[0] - pad);
          const hi = Math.min(clip.end, window[1] + pad);
          if (hi - lo <= 0) continue;
          const band = el("span", "duck");
          band.style.left = (((lo - clip.start) / visible) * 100) + "%";
          band.style.width = (((hi - lo) / visible) * 100) + "%";
          band.title = "ducked " + ducked.toFixed(1) + " dB  \u00b7  " + fmt(lo) + "\u2013" + fmt(hi);
          block.append(band);
        }
      }
      const grid = (s.beats || {})[clip.media];
      if (grid && grid.times) {
        const span = Math.max(.0001, clip.end - clip.start);
        for (const beat of grid.times) {
          if (beat < clip.source_in || beat >= clip.source_out) continue;
          const tick = el("span", "beat");
          tick.style.left = (((beat - clip.source_in) / (clip.speed || 1)) / span * 100) + "%";
          tick.title = "beat " + Math.round(grid.bpm) + " bpm \u00b7 source " + fmt(beat);
          block.append(tick);
        }
      }
      block.addEventListener("pointerdown", (event) => beginDrag(event, track, clip, lane));
      lane.append(block);
    }
    row.append(lane);
    tracks.append(row);
  }

  // a transition is centred on the cut, so half of it belongs to each block
  for (const track of s.timeline.tracks) {
    for (let index = 1; index < track.clips.length; index += 1) {
      const clip = track.clips[index];
      const seconds = Number(clip.transition_in || 0);
      if (!seconds) continue;
      for (const [owner, side] of [[track.clips[index - 1], "out"], [clip, "in"]]) {
        const block = blockAt.get(track.id + ":" + owner.id);
        if (!block) continue;
        const span = Math.max(.0001, owner.end - owner.start);
        const band = el("span", "trans " + side);
        band.style.width = Math.min(100, (seconds / 2 / span) * 100) + "%";
        band.title = (clip.transition_kind || "dissolve") + " " + seconds.toFixed(3) + "s  \u00b7  cut at " + fmt(clip.start);
        block.append(band);
      }
    }
  }

  const markers = Object.entries(s.timeline.markers || {});
  markersHost.hidden = markers.length === 0;
  for (const [name, at] of markers) {
    const chip = el("span", "marker");
    chip.append(el("span", null, name), el("span", "time", fmt(at)));
    markersHost.append(chip);
  }

  const thead = el("thead");
  const head = el("tr");
  ["Clip", "Start", "End", "Speed", "Media"].forEach((label, index) => {
    head.append(el("th", index > 0 && index < 4 ? "num" : "", label));
  });
  thead.append(head);
  table.append(thead);

  const tbody = el("tbody");
  for (const track of s.timeline.tracks) {
    for (const clip of track.clips) {
      const row = el("tr");
      const name = el("td");
      name.append(el("span", "clip-name", clip.id), el("span", "track-tag", track.id));
      row.append(
        name,
        el("td", "num", fmt(clip.start)),
        el("td", "num", fmt(clip.end)),
        el("td", "num", clip.kind === "graphic" ? "\u2014" : (Number(clip.speed || 1).toFixed(2) + "x")),
        el("td", "media", clip.kind === "graphic" ? clip.media + "  \u00b7  " + graphicSummary(clip) : clip.media),
      );
      if (selected && selected.track === track.id && selected.clip === clip.id) {
        row.className = "sel";
      }
      row.dataset.track = track.id;
      row.dataset.clip = clip.id;
      row.addEventListener("click", () => select(track.id, clip.id));
      tbody.append(row);
    }
  }
  table.append(tbody);
}

function compactArgs(args) {
  const text = JSON.stringify(args || {});
  return text.length > 96 ? text.slice(0, 93) + "\u2026" : text;
}

function renderAgent(s) {
  const a = s.agent || {status: "idle", events: []};
  const running = a.status === "running" || a.status === "waiting";
  const run = document.getElementById("agentRun");
  run.disabled = running;
  run.textContent = running ? "Running" : "Run agent";
  document.getElementById("agentStop").hidden = !running;
  document.getElementById("agentMeta").textContent = a.model || "";
  const labels = {
    running: "Working",
    waiting: "Waiting for your approval",
    done: "Done",
    error: "Failed",
    stopped: "Stopped",
  };
  document.getElementById("agentStatus").textContent = labels[a.status] || "";

  const events = document.getElementById("agentEvents");
  const list = a.events || [];
  events.hidden = list.length === 0;
  events.replaceChildren();
  for (const event of list) {
    const item = el("li", event.ok ? "" : "bad");
    item.append(
      el("span", "step", event.step ?? ""),
      el("span", "tool", event.tool || ""),
      el("span", "args", compactArgs(event.args)),
    );
    item.title = JSON.stringify(event.args || {});
    events.append(item);
  }
  events.scrollTop = events.scrollHeight;

  const approval = document.getElementById("approval");
  approval.hidden = !a.pending;
  if (a.pending) {
    const described = describe({op: a.pending.op, args: a.pending.args || {}});
    const what = document.getElementById("approvalWhat");
    what.replaceChildren(
      document.createTextNode(described.verb + " "),
      el("b", null, described.subject),
    );
    if (described.detail) what.append(document.createTextNode("  \u00b7  " + described.detail));
    document.getElementById("approvalDetail").textContent = compactArgs(a.pending.args);
  }

  const note = document.getElementById("agentNote");
  if (a.error) {
    note.hidden = false;
    note.className = "agent-note error";
    note.replaceChildren(
      el("span", "code", a.error.code || "error"),
      document.createTextNode(a.error.message || ""),
    );
    if (a.error.hint) note.append(el("div", "hint", a.error.hint));
  } else if (a.summary) {
    note.hidden = false;
    note.className = "agent-note";
    note.textContent = a.summary;
  } else {
    note.hidden = true;
    note.textContent = "";
  }
}

function renderNotes(s) {
  const host = document.getElementById("notes");
  const notes = s.comments || [];
  const open = notes.filter((note) => !note.resolved).length;
  document.getElementById("notesCount").textContent = open
    ? open + " open"
    : notes.length ? notes.length + " resolved" : "";
  host.replaceChildren();
  if (!notes.length) {
    host.append(el("li", "empty", "No review notes"));
    return;
  }
  for (const note of [...notes].sort((a, b) => a.at - b.at)) {
    const item = el("li", note.resolved ? "resolved" : "");
    const when = el("button", "when", fmt(note.at));
    when.title = "Seek to this time";
    when.addEventListener("click", () => {
      const video = document.getElementById("video");
      video.currentTime = note.at;
    });
    item.append(when, el("div", "body", note.text));
    const meta = el("div", "meta");
    meta.append(el("span", null, note.author || "human"));
    const toggle = el("button", "link", note.resolved ? "Reopen" : "Resolve");
    toggle.addEventListener("click", () => {
      postJson("/api/comment/resolve", {id: note.id, resolved: !note.resolved})
        .then(() => fetchState().catch(() => {}));
    });
    meta.append(toggle);
    item.append(meta);
    host.append(item);
  }
}

function renderOps(s) {
  const host = document.getElementById("ops");
  host.replaceChildren();
  document.getElementById("undoBtn").disabled = s.can_undo === false;
  document.getElementById("historyCount").textContent = s.ops.length
    ? s.ops.length + (s.ops.length === 1 ? " entry" : " entries")
    : "";
  if (!s.ops.length) {
    host.append(el("li", "empty", "No edits recorded"));
    return;
  }
  for (const op of s.ops) {
    const li = el("li");
    if (op.rolled_back) li.className = "rolled";
    const described = describe(op);
    const what = el("div", "what");
    if (op.note) {
      what.append(document.createTextNode(op.note[0].toUpperCase() + op.note.slice(1)));
    } else {
      what.append(document.createTextNode(described.verb + " "), el("b", null, described.subject));
    }
    li.append(what);
    if (!op.note && described.detail) li.append(el("div", "detail", described.detail));
    const meta = el("div", "opmeta");
    meta.append(el("span", null, op.author || "system"));
    meta.append(el("span", "sep", "\u00b7"), el("span", null, "#" + (op.seq ?? "?")), el("span", "sep", "\u00b7"), el("span", null, opTime(op.ts)));
    if (op.rolled_back) {
      meta.append(el("span", "sep", "\u00b7"), el("span", null, "reverted"));
    } else if (op.undoes != null) {
      meta.append(el("span", "sep", "\u00b7"), el("span", null, "reverts #" + op.undoes));
    }
    li.append(meta);
    li.title = JSON.stringify(op.args || {});
    host.append(li);
  }
}

function renderPreview(s) {
  const preview = s.preview;
  const badge = document.getElementById("badge");
  const badgeText = document.getElementById("badgeText");
  const status = document.getElementById("status");
  const labels = {ready: "Ready", rendering: "Rendering", error: "Error", invalid: "Invalid", idle: "Idle"};
  badge.className = "badge " + preview.status;
  badgeText.textContent = labels[preview.status] || preview.status;

  let text;
  if (preview.status === "rendering") {
    text = preview.stale ? "Refreshing \u00b7 showing the previous render" : "Rendering a fresh proxy";
  } else if (preview.status === "ready") {
    text = "Up to date";
  } else if (preview.status === "error") {
    const first = (preview.error || "").split(String.fromCharCode(10))[0];
    text = "Render failed" + (first ? " \u2014 " + first : "");
  } else if (preview.status === "invalid") {
    text = "Timeline has errors";
  } else {
    text = "Waiting for the first render";
  }
  status.textContent = text;
  status.title = preview.error || "";
  status.classList.toggle("error", preview.status === "error" || preview.status === "invalid");

  const video = document.getElementById("video");
  if (preview.poster && preview.poster !== posterUrl) {
    posterUrl = preview.poster;
    video.poster = preview.poster;
  }
  if (preview.url && preview.url !== videoUrl) {
    videoUrl = preview.url;
    video.src = preview.url;
    video.play().catch(() => {});
  }
}

function render(s) {
  latest = s;
  document.getElementById("name").textContent = s.project.name || "rein";
  const bits = [];
  if (s.project.fps) bits.push(s.project.fps + " fps");
  if (s.project.width) bits.push(s.project.width + " \u00d7 " + s.project.height);
  if (s.project.duration !== undefined) bits.push(fmt(s.project.duration));
  if (s.timeline) {
    const tracks = s.timeline.tracks.length;
    bits.push(tracks + (tracks === 1 ? " track" : " tracks"));
  }
  document.getElementById("meta").textContent = bits.join("   \u00b7   ");
  const path = document.getElementById("path");
  path.textContent = s.project.path || "";
  path.title = s.project.path || "";
  renderPreview(s);
  renderIssues(s);
  renderTimeline(s);
  renderOps(s);
  renderAgent(s);
  renderNotes(s);
  renderInspector();
  if (pendingSelection && s.timeline) {
    const wanted = pendingSelection;
    pendingSelection = null;
    for (const track of s.timeline.tracks) {
      if (wanted.track && track.id !== wanted.track) continue;
      if (track.clips.some((clip) => clip.id === wanted.clip)) {
        select(track.id, wanted.clip);
        break;
      }
    }
  }
}

function frames(seconds, fps) {
  return Math.max(0, Math.round(seconds * fps)) + "f";
}

let flashTimer = null;
function flash(message) {
  const node = document.getElementById("flash");
  clearTimeout(flashTimer);
  if (!message) {
    node.hidden = true;
    node.textContent = "";
    return;
  }
  node.textContent = message;
  node.hidden = false;
  flashTimer = setTimeout(() => { node.hidden = true; }, 6000);
}

async function postEdit(path, payload) {
  let result;
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    });
    result = await response.json();
  } catch (error) {
    flash("edit failed \u00b7 " + error.message);
    lastRendered = null;
    return false;
  }
  lastRendered = null;
  if (!result.ok) {
    const issue = result.error || {};
    const code = issue.code || "refused";
    flash(code + (issue.message ? " \u00b7 " + issue.message : ""));
    return false;
  }
  flash(null);
  return true;
}

function select(trackId, clipId) {
  selected = {track: trackId, clip: clipId};
  syncSelection();
  renderInspector();
}

function syncSelection() {
  const match = (node) => !!selected && node.dataset.track === selected.track && node.dataset.clip === selected.clip;
  for (const bar of document.querySelectorAll(".lane .clip")) {
    bar.classList.toggle("sel", match(bar));
  }
  for (const row of document.querySelectorAll(".clips tbody tr")) {
    row.classList.toggle("sel", match(row));
  }
}

function addField(host, label, value, step, commit, decimals = 3) {
  const field = el("div", "field");
  field.append(el("label", null, label));
  const input = el("input");
  input.type = "number";
  input.step = "any";
  input.value = Number(value).toFixed(decimals);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") input.blur();
  });
  input.addEventListener("change", () => {
    const next = Number(input.value);
    if (!Number.isFinite(next) || Math.abs(next - Number(value)) < step / 2) {
      input.value = Number(value).toFixed(decimals);
      return;
    }
    commit(next).then((ok) => {
      if (!ok) input.value = Number(value).toFixed(decimals);
    });
  });
  field.append(input);
  host.append(field);
}

function addChoice(host, label, value, options, commit) {
  const field = el("div", "field");
  field.append(el("label", null, label));
  const select = el("select");
  for (const option of options) {
    const node = el("option", null, option);
    node.value = option;
    if (option === value) node.selected = true;
    select.append(node);
  }
  select.addEventListener("change", () => commit(select.value));
  field.append(select);
  host.append(field);
}

function propLabel(name) {
  return name.replace(/[-_]/g, " ").replace(/^./, (char) => char.toUpperCase());
}

function addTextField(host, label, value, commit, wide = false, placeholder = "") {
  const field = el("div", "field" + (wide ? " wide" : ""));
  field.append(el("label", null, label));
  const input = el("input");
  input.type = "text";
  input.value = value === undefined || value === null ? "" : String(value);
  if (placeholder) input.placeholder = placeholder;
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") input.blur();
  });
  input.addEventListener("change", () => {
    const next = input.value.trim();
    if (next === (value === undefined || value === null ? "" : String(value))) {
      input.value = next;
      return;
    }
    commit(next).then((ok) => {
      if (!ok) input.value = value === undefined || value === null ? "" : String(value);
    });
  });
  field.append(input);
  host.append(field);
}

function renderInspector() {
  const block = document.getElementById("inspector");
  const fields = document.getElementById("fields");
  if (!latest || !latest.timeline || !selected) {
    block.hidden = true;
    return;
  }
  const track = latest.timeline.tracks.find((entry) => entry.id === selected.track);
  const clip = track && track.clips.find((entry) => entry.id === selected.clip);
  if (!clip) {
    selected = null;
    block.hidden = true;
    return;
  }
  const baseVideo = latest.timeline.tracks.find((entry) => entry.kind === "video");
  const isOverlay = track.kind === "video" && baseVideo && track.id !== baseVideo.id;
  const isGraphic = clip.kind === "graphic";
  block.hidden = false;
  document.getElementById("inspName").textContent = clip.id;
  document.getElementById("inspTrack").textContent = track.id;
  document.getElementById("inspMedia").textContent = clip.media;

  const fps = latest.timeline.fps || 30;
  const step = 1 / fps;
  const speed = Number(clip.speed || 1);
  fields.replaceChildren();
  const edit = (body) => postEdit("/api/edit", body).then((ok) => {
    fetchState().catch(() => {});
    return ok;
  });
  const fade = (key, value) => edit({
    op: "set_fade",
    args: {track: track.id, clip_id: clip.id, [key]: value},
  });
  const layout = (key, value) => edit({
    op: "set_layout",
    args: {track: track.id, clip_id: clip.id, [key]: value},
  });

  if (isGraphic) {
    addField(fields, "Start", clip.start, step, (value) =>
      edit({
        op: "move_clip",
        args: {track: track.id, clip_id: clip.id, timeline_start: frames(value, fps)},
      })
    );
    addField(fields, "Duration", clip.duration ?? 3, step, (value) =>
      edit({
        op: "set_graphic",
        args: {
          track: track.id,
          clip_id: clip.id,
          duration: Math.max(step, Math.min(60, value)),
        },
      })
    );
    const composition = (latest.compositions || []).find((entry) => entry.id === clip.media);
    if (composition) {
      for (const [name, rule] of Object.entries(composition.props || {})) {
        const current = (clip.props || {})[name] ?? rule.default ?? "";
        const commit = (next) => edit({
          op: "set_graphic",
          args: {
            track: track.id,
            clip_id: clip.id,
            props: {...(clip.props || {}), [name]: next},
          },
        });
        if (rule.type === "enum") {
          addChoice(fields, propLabel(name), current, rule.values, commit);
        } else {
          addTextField(
            fields,
            propLabel(name),
            current,
            commit,
            (rule.max_length || 0) > 40,
            rule.type === "color" ? "#rrggbb" : "",
          );
        }
      }
    }
  } else {
    addField(fields, "In", clip.source_in, step, (value) => {
      const shift = (value - clip.source_in) / speed;
      return edit({
        op: "trim_head",
        args: {
          track: track.id,
          clip_id: clip.id,
          source_in: frames(value, fps),
          timeline_start: frames(clip.start + shift, fps),
        },
      });
    });
    addField(fields, "Out", clip.source_out, step, (value) =>
      edit({
        op: "trim_clip",
        args: {track: track.id, clip_id: clip.id, source_out: frames(value, fps)},
      })
    );
    addField(fields, "Start", clip.start, step, (value) =>
      edit({
        op: "move_clip",
        args: {track: track.id, clip_id: clip.id, timeline_start: frames(value, fps)},
      })
    );
    addField(fields, "Speed", speed, .05, (value) =>
      edit({
        op: "set_speed",
        args: {track: track.id, clip_id: clip.id, speed: Math.max(.25, Math.min(8, value))},
      })
    , 2);
    if (track.kind === "audio") {
      addField(fields, "Gain dB", clip.gain_db ?? 0, 1, (value) =>
        edit({
          op: "set_audio",
          args: {track: track.id, clip_id: clip.id, gain_db: value},
        })
      , 1);
      const duck = (key, value) => edit({
        op: "set_duck",
        args: {track: track.id, clip_id: clip.id, [key]: value},
      });
      addField(fields, "Duck dB", clip.duck_db ?? 0, 1, (value) =>
        duck("duck_db", Math.max(-40, Math.min(0, value)))
      , 1);
      addField(fields, "Duck pad", clip.duck_pad ?? 0, .05, (value) =>
        duck("duck_pad", Math.max(0, Math.min(2, value)))
      );
    }
  }
  addField(fields, "Fade in", clip.fade_in ?? 0, step, (value) => fade("fade_in", value));
  addField(fields, "Fade out", clip.fade_out ?? 0, step, (value) => fade("fade_out", value));
  if (isGraphic || isOverlay) {
    addField(fields, "X", clip.x ?? 0, 1, (value) =>
      layout("x", Math.round(value))
    , 0);
    addField(fields, "Y", clip.y ?? 0, 1, (value) =>
      layout("y", Math.round(value))
    , 0);
    addField(fields, "Scale", clip.scale ?? 1, .05, (value) =>
      layout("scale", Math.max(.01, Math.min(4, value)))
    , 2);
    addField(fields, "Opacity", clip.opacity ?? 1, .05, (value) =>
      layout("opacity", Math.max(0, Math.min(1, value)))
    , 2);
  } else if (track.kind === "video") {
    const transition = (key, value) => edit({
      op: "set_transition",
      args: {track: track.id, clip_id: clip.id, [key]: value},
    });
    addField(fields, "Transition", clip.transition_in ?? 0, step, (value) =>
      transition("transition_in", Math.max(0, value))
    );
    addChoice(fields, "Blend", clip.transition_kind || "dissolve", ["dissolve", "wipe"], (value) =>
      transition("transition_kind", value)
    );
  }
}

function beginDrag(event, track, clip, lane) {
  if (event.button !== 0) return;
  event.preventDefault();
  select(track.id, clip.id);
  const bar = event.currentTarget;
  const laneRect = lane.getBoundingClientRect();
  if (!latest || !latest.timeline || !laneRect.width) return;
  const duration = latest.timeline.duration || 0;
  if (!duration) return;
  const fps = latest.timeline.fps || 30;
  const startX = event.clientX;
  const barRect = bar.getBoundingClientRect();
  const mode = track.kind === "graphics"
    ? "body"
    : startX - barRect.left < 8 ? "head" : barRect.right - startX < 8 ? "tail" : "body";
  const speed = Number(clip.speed || 1);
  const origin = {
    start: clip.start, end: clip.end, media: clip.media,
    source_in: clip.source_in, source_out: clip.source_out, speed,
  };
  const state = {moved: false, delta: 0};
  bar.classList.add("dragging");
  try {
    bar.setPointerCapture(event.pointerId);
  } catch (error) {
    bar.classList.remove("dragging");
    return;
  }
  drag = state;
  const pxToSec = duration / laneRect.width;

  const onMove = (moveEvent) => {
    const deltaFrames = Math.round((moveEvent.clientX - startX) * pxToSec * fps);
    let delta = deltaFrames / fps;
    const span = origin.end - origin.start;
    if (mode === "body") {
      delta = Math.max(delta, -origin.start);
      bar.style.left = ((origin.start + delta) / duration * 100) + "%";
    } else if (mode === "head") {
      const sourceLimit = Math.min(origin.source_in, origin.start * origin.speed);
      delta = Math.min(Math.max(delta, -sourceLimit), span - 1 / fps);
      bar.style.left = ((origin.start + delta) / duration * 100) + "%";
      bar.style.width = ((span - delta) / duration * 100) + "%";
    } else {
      delta = Math.max(delta, -(span - 1 / fps));
      bar.style.width = ((span + delta) / duration * 100) + "%";
    }
    state.delta = delta;
    state.moved = Math.abs(moveEvent.clientX - startX) > 2;
  };

  const finish = () => {
    bar.removeEventListener("pointermove", onMove);
    bar.removeEventListener("pointerup", finish);
    bar.removeEventListener("pointercancel", finish);
    bar.removeEventListener("lostpointercapture", finish);
    bar.classList.remove("dragging");
    drag = null;
    if (!state.moved || Math.abs(state.delta) < 1 / fps / 2) return;
    const delta = state.delta;
    let edit;
    if (mode === "body") {
      edit = {op: "move_clip", args: {
        track: track.id, clip_id: clip.id,
        timeline_start: frames(origin.start + delta, fps),
      }};
    } else if (mode === "head") {
      edit = {op: "trim_head", args: {
        track: track.id, clip_id: clip.id,
        source_in: frames(origin.source_in + delta * origin.speed, fps),
        timeline_start: frames(origin.start + delta, fps),
      }};
    } else {
      edit = {op: "trim_clip", args: {
        track: track.id, clip_id: clip.id,
        source_out: frames(origin.source_out + delta * origin.speed, fps),
      }};
    }
    postEdit("/api/edit", edit).then(() => fetchState().catch(() => {}));
  };

  bar.addEventListener("pointermove", onMove);
  bar.addEventListener("pointerup", finish);
  bar.addEventListener("pointercancel", finish);
  bar.addEventListener("lostpointercapture", finish);
}

async function fetchState() {
  if (drag && !document.querySelector(".clip.dragging")) drag = null;
  const response = await fetch("/api/state", {cache: "no-store"});
  const snapshot = await response.json();
  const fingerprint = JSON.stringify(snapshot);
  if (fingerprint !== lastRendered && !drag) {
    lastRendered = fingerprint;
    render(snapshot);
  }
}

async function tick() {
  try {
    await fetchState();
  } catch (error) {
    document.getElementById("badge").className = "badge error";
    document.getElementById("badgeText").textContent = "Offline";
    const status = document.getElementById("status");
    status.textContent = "Preview server not responding";
    status.classList.add("error");
  }
  setTimeout(tick, 1500);
}

function pictureTrack() {
  const tracks = (latest && latest.timeline && latest.timeline.tracks) || [];
  const pick = tracks.find(t => t.kind === "video") || tracks[0];
  return pick && pick.clips && pick.clips.length ? pick.id : null;
}

document.getElementById("undoBtn").addEventListener("click", () => {
  postEdit("/api/undo", {}).then(() => fetchState().catch(() => {}));
});

document.getElementById("removeBtn").addEventListener("click", () => {
  if (!selected) return;
  const target = selected;
  postEdit("/api/edit", {op: "remove_clip", args: {track: target.track, clip_id: target.clip}})
    .then((ok) => {
      if (ok) selected = null;
      fetchState().catch(() => {});
    });
});

function cutTighten(button, what) {
  const body = selected
    ? {track: selected.track, clip_id: selected.clip, what: what}
    : {track: pictureTrack(), what: what};
  if (!body.track) {
    flash("nothing to tighten \u00b7 the timeline has no clips");
    return;
  }
  button.disabled = true;
  postJson("/api/cut", body).then((result) => {
    button.disabled = false;
    if (result.ok) {
      const cut = result.cut || {};
      flash(result.note || ("cut " + cut.seconds_removed + " s on " + cut.track));
    } else {
      const issue = result.error || {};
      flash((issue.code || "refused") + (issue.message ? " \u00b7 " + issue.message : ""));
    }
    lastRendered = null;
    fetchState().catch(() => {});
  });
}

document.getElementById("tightenBtn").addEventListener("click", (event) => {
  cutTighten(event.currentTarget, "silences");
});

document.getElementById("fillerBtn").addEventListener("click", (event) => {
  cutTighten(event.currentTarget, "fillers");
});

async function postJson(path, payload) {
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    });
    return await response.json();
  } catch (error) {
    flash("agent request failed \u00b7 " + error.message);
    return {ok: false};
  }
}

document.getElementById("agentRun").addEventListener("click", async () => {
  const prompt = document.getElementById("agentPrompt").value.trim();
  if (!prompt) {
    flash("enter a prompt for the agent first");
    return;
  }
  const result = await postJson("/api/agent", {prompt});
  if (!result.ok) {
    const issue = result.error || {};
    flash((issue.code || "agent") + (issue.message ? " \u00b7 " + issue.message : ""));
  }
  fetchState().catch(() => {});
});

document.getElementById("agentStop").addEventListener("click", () => {
  postJson("/api/agent/decision", {decision: "stop"}).then(() => fetchState().catch(() => {}));
});

for (const button of document.querySelectorAll("#approval [data-decision]")) {
  button.addEventListener("click", () => {
    postJson("/api/agent/decision", {decision: button.dataset.decision})
      .then(() => fetchState().catch(() => {}));
  });
}

document.getElementById("noteAdd").addEventListener("click", async () => {
  const box = document.getElementById("noteText");
  const text = box.value.trim();
  if (!text) {
    flash("write a note first");
    return;
  }
  const video = document.getElementById("video");
  const result = await postJson("/api/comment", {
    at: Number.isFinite(video.currentTime) ? video.currentTime : 0,
    text,
  });
  if (result.ok) box.value = "";
  else {
    const issue = result.error || {};
    flash((issue.code || "note") + (issue.message ? " \u00b7 " + issue.message : ""));
  }
  fetchState().catch(() => {});
});

tick();
</script>
</body>
</html>
"""
