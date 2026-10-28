"""Agent runs hosted by the preview server.

The page starts a run, watches its tool calls, and approves or declines each
validated edit. The run uses the same `run_agent` loop and `EditSession` as the
CLI, so edits are authored `agent`, logged, and undoable exactly like terminal
runs; this module only adds a thread, an observable snapshot, and a blocking
approval gate.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable

from .agent import AgentError, OpenAIClient, UserAbort, run_agent
from .media import MediaProbe, probe as default_probe

DECISIONS = ("y", "n", "a", "stop")


class AgentRun:
    def __init__(
        self,
        project_path: Path,
        *,
        probe_fn: Callable[[Path], MediaProbe] = default_probe,
        runner: Callable[..., dict[str, Any]] = run_agent,
    ):
        self.project_path = Path(project_path)
        self.probe_fn = probe_fn
        self._runner = runner
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._reset()

    def _reset(self) -> None:
        self._status = "idle"
        self._prompt = ""
        self._model = None
        self._events: list[dict[str, Any]] = []
        self._pending: dict[str, Any] | None = None
        self._decision: str | None = None
        self._auto = False
        self._stop = False
        self._summary: str | None = None
        self._error: dict[str, Any] | None = None
        self._started: float | None = None
        self._finished: float | None = None

    # -- state -------------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": self._status,
                "prompt": self._prompt,
                "model": self._model,
                "events": list(self._events[-60:]),
                "pending": self._pending,
                "summary": self._summary,
                "error": self._error,
                "started": self._started,
                "finished": self._finished,
                "auto": self._auto,
            }

    def busy(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    # -- control -----------------------------------------------------------

    def start(self, prompt: str, model: str | None = None) -> dict[str, Any]:
        prompt = str(prompt or "").strip()
        if not prompt:
            return _refused("BAD_ARGS", "prompt is empty")
        if len(prompt) > 4000:
            return _refused("BAD_ARGS", "prompt is longer than 4000 characters")
        model = str(model).strip() if model else None
        if model and len(model) > 200:
            return _refused("BAD_ARGS", "model id is too long")

        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return _refused("AGENT_BUSY", "an agent run is already in progress")
            self._reset()
            self._status = "running"
            self._prompt = prompt
            self._started = time.time()
            self._thread = threading.Thread(
                target=self._run, args=(prompt, model), daemon=True
            )
            self._thread.start()
        return {"ok": True, "agent": self.snapshot()}

    def decide(self, decision: str) -> dict[str, Any]:
        if decision not in DECISIONS:
            return _refused("BAD_ARGS", "decision must be y, n, a, or stop")
        with self._lock:
            if decision == "stop":
                self._stop = True
                if self._pending is not None:
                    self._decision = "stop"
                    self._wake.set()
                return {"ok": True, "agent": self._snapshot_locked()}
            if self._pending is None or self._status != "waiting":
                return _refused("NO_APPROVAL", "there is no edit waiting for a decision")
            self._decision = decision
        self._wake.set()
        return {"ok": True, "agent": self.snapshot()}

    # -- run ---------------------------------------------------------------

    def _run(self, prompt: str, model: str | None) -> None:
        try:
            client = OpenAIClient.from_env(self.project_path.parent, model=model)
            with self._lock:
                self._model = client.model
            result = self._runner(
                self.project_path,
                prompt,
                client=client,
                approve=self._approve,
                author="agent",
                on_event=self._on_event,
                probe_fn=self.probe_fn,
            )
        except UserAbort:
            with self._lock:
                self._status = "stopped"
                self._summary = "Stopped. Edits already applied are saved and undoable."
        except AgentError as exc:
            with self._lock:
                self._status = "error"
                self._error = {"code": exc.code, "message": exc.message, "hint": exc.hint}
        except Exception as exc:  # keep the server alive; surface the failure
            with self._lock:
                self._status = "error"
                self._error = {"code": "AGENT_FAILED", "message": f"{type(exc).__name__}: {exc}"}
        else:
            with self._lock:
                if result.get("ok"):
                    self._status = "done"
                    self._summary = result.get("summary") or "Finished without a summary."
                else:
                    self._status = "error"
                    self._error = result.get("error") or {
                        "code": "AGENT_FAILED",
                        "message": "the agent stopped without finishing",
                    }
        finally:
            with self._lock:
                self._pending = None
                self._decision = None
                self._finished = time.time()

    def _on_event(self, event: dict[str, Any]) -> None:
        with self._lock:
            self._events.append(
                {
                    "step": event.get("step"),
                    "tool": event.get("tool"),
                    "args": event.get("args") or {},
                    "ok": bool(event.get("ok", True)),
                    "error": event.get("error"),
                }
            )

    def _approve(self, op: str, args: dict[str, Any]) -> bool:
        with self._lock:
            if self._stop:
                raise UserAbort
            if self._auto:
                return True
            self._pending = {"op": op, "args": args}
            self._decision = None
            self._status = "waiting"
            self._wake.clear()
        self._wake.wait()
        with self._lock:
            decision = self._decision or "n"
            self._decision = None
            self._pending = None
            self._status = "running"
            if decision == "stop" or self._stop:
                raise UserAbort
            if decision == "a":
                self._auto = True
            return decision in ("y", "a")

    def _snapshot_locked(self) -> dict[str, Any]:
        # Caller already holds self._lock; mirror snapshot() without relocking.
        return {
            "status": self._status,
            "prompt": self._prompt,
            "model": self._model,
            "events": list(self._events[-60:]),
            "pending": self._pending,
            "summary": self._summary,
            "error": self._error,
            "started": self._started,
            "finished": self._finished,
            "auto": self._auto,
        }


def _refused(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message}}
