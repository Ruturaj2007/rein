"""Localhost preview: watch the timeline and a proxy render update live.

Read-only. The page polls /api/state; when project.json changes the server
re-renders a 360p proxy in the background and swaps it in. Human edits still
go through the CLI or the agent in v0.3 — the next milestone makes this page
the shared editing surface.
"""

from __future__ import annotations

import json
import os
import socketserver
import subprocess
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from .media import MediaProbe, probe as default_probe
from .project import ProjectFileError, load_project
from .render import RenderError, render
from .session import SessionError, read_log
from .validator import Report, validate
from .view import issues_payload, timeline_payload

DEFAULT_PORT = 8765


class PreviewState:
    def __init__(
        self,
        project_path: Path,
        *,
        probe_fn: Callable[[Path], MediaProbe] = default_probe,
    ):
        self.project_path = Path(project_path)
        self.base_dir = self.project_path.parent
        self.probe_fn = probe_fn
        self.output = self.base_dir / ".rein" / "preview" / "preview.mp4"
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

    # -- internals ---------------------------------------------------------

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
        if self._report is None or not self._report.ok or self._report.resolved is None:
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
            render(report.resolved, temp, proxy=True)
            os.replace(temp, self.output)
            self._extract_poster()
            with self._lock:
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
        elif rendering:
            status = "rendering"
        elif ok and not ready:
            status = "rendering"
        elif error and not ready:
            status = "error"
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
            ops = [
                {
                    "seq": record.get("seq"),
                    "ts": record.get("ts"),
                    "author": record.get("author"),
                    "op": record.get("op"),
                    "args": record.get("args"),
                }
                for record in read_log(self.project_path)[-10:][::-1]
            ]
        except SessionError as exc:
            ops = []
            warnings.append({"code": "LOG_UNREADABLE", "path": ".rein/ops.jsonl", "message": str(exc)})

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
            "issues": {"errors": errors, "warnings": warnings},
            "preview": preview,
            "ops": ops,
        }


# -- HTTP -------------------------------------------------------------------


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def make_handler(state: PreviewState):
    class Handler(BaseHTTPRequestHandler):
        server_version = "rein-preview"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _serve_video(self) -> None:
            path = state.output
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

        def do_GET(self) -> None:  # noqa: N802
            route = urllib.parse.urlparse(self.path).path
            if route == "/":
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif route == "/api/state":
                self._send(200, _json_bytes(state.snapshot()), "application/json")
            elif route == "/preview.mp4":
                self._serve_video()
            elif route == "/poster.jpg":
                try:
                    body = state.output.with_name("poster.jpg").read_bytes()
                except OSError:
                    self.send_error(404)
                else:
                    self._send(200, body, "image/jpeg")
            else:
                self.send_error(404)

        def do_HEAD(self) -> None:  # noqa: N802
            if urllib.parse.urlparse(self.path).path == "/preview.mp4":
                try:
                    size = state.output.stat().st_size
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
    project_path: Path, host: str = "127.0.0.1", port: int = DEFAULT_PORT
) -> tuple[ThreadingHTTPServer, PreviewState]:
    state = PreviewState(project_path)
    server = _PreviewHTTPServer((host, port), make_handler(state))
    return server, state


def serve(
    project_path: Path,
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
) -> None:
    server, _state = create_server(project_path, host, port)
    bound_host, bound_port = server.server_address[:2]
    url = f"http://{bound_host}:{bound_port}/"
    print(f"preview: {url}", flush=True)
    print(f"project: {Path(project_path).resolve()}", flush=True)
    print("watching for changes; Ctrl-C to stop", flush=True)
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()


__all__ = ["PreviewState", "create_server", "serve"]


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>rein preview</title>
<style>
  :root {
    --bg: #0e0f11; --panel: #16181c; --line: #24272e; --text: #e8e8ea;
    --muted: #8b909a; --accent: #7cc4ff; --error: #ff7a7a; --warn: #f2c46d;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--text);
    font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  }
  header {
    display: flex; align-items: baseline; justify-content: space-between;
    gap: 16px; padding: 18px 24px; border-bottom: 1px solid var(--line);
  }
  h1 { font-size: 16px; margin: 0; font-weight: 600; }
  .muted { color: var(--muted); font-size: 12px; }
  #badge {
    font-size: 11px; text-transform: uppercase; letter-spacing: .08em;
    padding: 4px 10px; border: 1px solid var(--line); border-radius: 999px;
    color: var(--muted);
  }
  #badge.ready { color: #8ee6a8; border-color: #2c4c36; }
  #badge.rendering { color: var(--warn); border-color: #4c422c; }
  #badge.error, #badge.invalid { color: var(--error); border-color: #4c2c2c; }
  main {
    display: grid; grid-template-columns: minmax(0, 1fr) 380px;
    gap: 24px; padding: 24px; align-items: start;
  }
  @media (max-width: 900px) { main { grid-template-columns: 1fr; } }
  .player { background: #000; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
  video { display: block; width: 100%; aspect-ratio: 16 / 9; background: #000; }
  .statusline { padding: 10px 14px; border-top: 1px solid var(--line); font-size: 12px; color: var(--muted); }
  aside section { margin-bottom: 24px; }
  h2 {
    font-size: 11px; text-transform: uppercase; letter-spacing: .1em;
    color: var(--muted); margin: 0 0 10px; font-weight: 600;
  }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th { text-align: left; color: var(--muted); font-weight: 500; padding: 4px 6px; border-bottom: 1px solid var(--line); }
  td { padding: 5px 6px; border-bottom: 1px solid #1b1e23; white-space: nowrap; }
  td.num { font-variant-numeric: tabular-nums; text-align: right; }
  .track { color: var(--accent); }
  .audio { color: #c7a6ff; }
  .issuelist { list-style: none; margin: 12px 0 0; padding: 0; }
  .issuelist li { border-left: 2px solid var(--error); padding: 6px 10px; margin-bottom: 6px; background: var(--panel); font-size: 12.5px; }
  .issuelist li.warn { border-left-color: var(--warn); }
  .issuelist code { color: var(--muted); font-size: 11px; }
  .issuelist .hint { color: var(--muted); font-size: 12px; }
  .op { padding: 7px 10px; background: var(--panel); border-radius: 6px; margin-bottom: 6px; font-size: 12px; }
  .op .who { color: var(--accent); }
  .op .who.human { color: #8ee6a8; }
  .op pre { margin: 4px 0 0; color: var(--muted); font-size: 11px; white-space: pre-wrap; word-break: break-all; }
  .markers { margin-top: 10px; font-size: 12px; color: var(--muted); }
</style>
</head>
<body>
<header>
  <div>
    <h1 id="name">rein</h1>
    <div class="muted" id="meta"></div>
  </div>
  <span id="badge">loading</span>
</header>
<main>
  <section>
    <div class="player">
      <video id="video" controls muted loop playsinline></video>
      <div class="statusline" id="status">—</div>
    </div>
    <ul class="issuelist" id="issues"></ul>
  </section>
  <aside>
    <section>
      <h2>Timeline</h2>
      <div id="timeline" class="muted">no timeline yet</div>
    </section>
    <section>
      <h2>Recent edits</h2>
      <div id="ops" class="muted">no edits recorded</div>
    </section>
  </aside>
</main>
<script>
let videoUrl = null;
let posterUrl = null;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function fmt(value) {
  return Number(value).toFixed(3) + "s";
}

function renderIssues(s) {
  const list = document.getElementById("issues");
  list.replaceChildren();
  const all = [
    ...s.issues.errors.map(i => ({...i, severity: "error"})),
    ...s.issues.warnings.map(i => ({...i, severity: "warning"})),
  ];
  for (const issue of all) {
    const li = el("li", issue.severity === "warning" ? "warn" : "");
    li.append(el("code", null, issue.code + "  "), el("span", null, issue.message));
    if (issue.path) li.append(el("div", "hint", issue.path + (issue.hint ? " — " + issue.hint : "")));
    else if (issue.hint) li.append(el("div", "hint", issue.hint));
    list.append(li);
  }
}

function renderTimeline(s) {
  const host = document.getElementById("timeline");
  host.replaceChildren();
  if (!s.timeline) { host.className = "muted"; host.textContent = "no timeline"; return; }
  host.className = "";
  const table = el("table");
  const head = el("tr");
  head.append(el("th", null, "track"), el("th", null, "clip"), el("th", null, "in"),
              el("th", null, "out"), el("th", null, "media"));
  table.append(head);
  for (const track of s.timeline.tracks) {
    for (const clip of track.clips) {
      const row = el("tr");
      row.append(
        el("td", track.kind === "audio" ? "audio" : "track", track.id),
        el("td", null, clip.id),
        el("td", "num", fmt(clip.start)),
        el("td", "num", fmt(clip.end)),
        el("td", null, clip.media),
      );
      table.append(row);
    }
  }
  host.append(table);
  const markers = Object.entries(s.timeline.markers || {});
  if (markers.length) {
    const line = el("div", "markers", "markers: " + markers.map(([n, t]) => n + "@" + fmt(t)).join("  "));
    host.append(line);
  }
}

function renderOps(s) {
  const host = document.getElementById("ops");
  host.replaceChildren();
  if (!s.ops.length) { host.className = "muted"; host.textContent = "no edits recorded"; return; }
  host.className = "";
  for (const op of s.ops) {
    const box = el("div", "op");
    const head = el("div");
    head.append(
      el("span", "who" + (op.author === "human" ? " human" : ""), op.author || "?"),
      el("span", null, "  #" + op.seq + "  " + op.op),
    );
    box.append(head, el("pre", null, JSON.stringify(op.args)));
    host.append(box);
  }
}

function renderPreview(s) {
  const badge = document.getElementById("badge");
  const status = document.getElementById("status");
  const preview = s.preview;
  badge.className = preview.status;
  badge.textContent = preview.status;
  let text = "";
  if (preview.status === "rendering") text = "rendering a fresh proxy…";
  else if (preview.status === "ready") text = "proxy render is current";
  else if (preview.status === "error") text = "render failed: " + preview.error;
  else if (preview.status === "invalid") text = "project has validation errors";
  if (preview.stale && preview.status !== "ready") text += " (showing the previous render)";
  status.textContent = text;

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
  document.getElementById("name").textContent = s.project.name || "rein";
  const bits = [];
  if (s.project.fps) bits.push(s.project.fps + " fps");
  if (s.project.width) bits.push(s.project.width + "×" + s.project.height);
  if (s.project.duration !== undefined) bits.push(fmt(s.project.duration));
  document.getElementById("meta").textContent =
    (bits.length ? bits.join("  ·  ") + "  ·  " : "") + s.project.path;
  renderPreview(s);
  renderIssues(s);
  renderTimeline(s);
  renderOps(s);
}

async function tick() {
  try {
    const response = await fetch("/api/state", {cache: "no-store"});
    render(await response.json());
  } catch (error) {
    document.getElementById("badge").className = "error";
    document.getElementById("badge").textContent = "offline";
  }
  setTimeout(tick, 1500);
}

tick();
</script>
</body>
</html>
"""
