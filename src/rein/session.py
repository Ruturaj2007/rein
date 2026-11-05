"""Edit session: validated ops, an append-only log, and undo.

The project file is the rendered state; the op log is the history. Every
mutation goes through `EditSession.apply`, which validates before writing,
records the op and its inverse, and refuses to touch the file on failure.
Undo is just applying the inverse of the last record — the log stays
append-only and every state is attributable.
"""

from __future__ import annotations

import copy
import fcntl
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from pydantic import ValidationError

from .media import MediaProbe, probe as default_probe
from .models import Project
from .ops import OpError, apply_op, build_inverse
from .project import ProjectFileError, load_project
from .validator import validate
from .view import issues_payload, timeline_payload

LOG_NAME = "ops.jsonl"
Approve = Callable[[str, dict[str, Any]], bool]


class SessionError(Exception):
    pass


def log_path(project_path: Path) -> Path:
    return project_path.parent / ".rein" / LOG_NAME


@contextmanager
def _write_lock(project_path: Path) -> Iterator[None]:
    """Serialize the read-validate-write transaction across processes.

    The preview server, the agent loop, and the CLI can all write. Without a
    lock two writers can read the same log length and append the same seq.
    """
    path = log_path(project_path).with_name("ops.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def read_log(project_path: Path) -> list[dict[str, Any]]:
    path = log_path(project_path)
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise SessionError(f"{path.name} line {number} is not valid JSON: {exc}") from None
    return records


def _save(project: Project, path: Path) -> None:
    data = project.model_dump(mode="json")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _append(project_path: Path, record: dict[str, Any]) -> None:
    path = log_path(project_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _refusal(code: str, message: str, hint: str | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if hint:
        error["hint"] = hint
    return {"ok": False, "error": error}


class EditSession:
    def __init__(
        self,
        project_path: Path,
        *,
        author: str = "human",
        probe_fn: Callable[[Path], MediaProbe] = default_probe,
        approve: Approve | None = None,
    ):
        self.project_path = Path(project_path)
        self.base_dir = self.project_path.parent
        self.author = author
        self.probe_fn = probe_fn
        self.approve = approve
        self.project = load_project(self.project_path)
        self.seq = len(read_log(self.project_path))

    # -- edits -------------------------------------------------------------

    def apply(
        self,
        op: str,
        args: dict[str, Any],
        *,
        author: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        with _write_lock(self.project_path):
            return self._apply(op, args, author=author, note=note)

    def apply_many(
        self,
        steps: list[tuple[str, dict[str, Any]]],
        *,
        author: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Apply a plan atomically: one validated final state, one record, one undo.

        Single ops validate after every change, which means any project state
        that is only valid once a *set* of edits has landed — importing the
        first clip into an empty project, laying a first cut — cannot be
        reached one op at a time. A batch is the same guarantee applied to the
        final state: the copy is validated once, and if anything refuses,
        nothing was written.
        """
        if not steps:
            return _refusal("BAD_ARGS", "nothing to apply")
        ops = [{"op": name, "args": args} for name, args in steps]
        return self.apply("batch", {"ops": ops}, author=author, note=note)

    def _apply(
        self,
        op: str,
        args: dict[str, Any],
        *,
        author: str | None = None,
        note: str | None = None,
        undoes: int | None = None,
    ) -> dict[str, Any]:
        # Re-read first so edits made by another author (or program) between
        # calls are never silently overwritten.
        try:
            self.project = load_project(self.project_path)
            self.seq = len(read_log(self.project_path))
        except ProjectFileError as exc:
            return _refusal("PROJECT_UNREADABLE", str(exc))
        except SessionError as exc:
            return _refusal("LOG_UNREADABLE", str(exc))
        doc = self.project.model_dump(mode="json")

        try:
            inverse = build_inverse(doc, op, args)
        except OpError as exc:
            return _refusal(exc.code, exc.message, exc.hint)

        new_doc = copy.deepcopy(doc)
        try:
            apply_op(new_doc, op, args)
        except OpError as exc:
            return _refusal(exc.code, exc.message, exc.hint)

        try:
            project = Project.model_validate(new_doc)
        except ValidationError as exc:
            details = "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                for error in exc.errors()
            )
            return _refusal("SCHEMA", f"edited project is invalid: {details}")

        report = validate(project, self.base_dir, probe_fn=self.probe_fn)
        if not report.ok or report.resolved is None:
            refusal = _refusal(
                report.errors[0].code,
                report.errors[0].message,
                report.errors[0].hint,
            )
            refusal["errors"] = issues_payload(report.errors)
            return refusal

        if self.approve is not None and not self.approve(op, args):
            return _refusal("DECLINED", "the user declined this edit")

        self.project = project
        self.seq += 1
        _save(project, self.project_path)
        record = {
            "seq": self.seq,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "author": author or self.author,
            "op": op,
            "args": args,
            "inverse": inverse,
        }
        if note:
            record["note"] = note
        if undoes is not None:
            # an undo names the edit it rolled back, so the next undo steps further
            # back instead of re-applying this one
            record["undoes"] = undoes
        _append(self.project_path, record)
        return {
            "ok": True,
            "seq": self.seq,
            "timeline": timeline_payload(project, report.resolved),
            "warnings": issues_payload(report.warnings),
        }

    def undo(self, *, author: str | None = None) -> dict[str, Any]:
        with _write_lock(self.project_path):
            records = read_log(self.project_path)
            undone = {record["undoes"] for record in records if "undoes" in record}
            live = [
                record
                for record in records
                if "undoes" not in record and record["seq"] not in undone
            ]
            if not live:
                return _refusal(
                    "NOTHING_TO_UNDO",
                    "every edit in the log is already undone",
                    "the log is append-only: make a new edit, or step forward by hand",
                )
            last = live[-1]
            inverse = last["inverse"]
            note = f"undid {last['note']}" if last.get("note") else None
            result = self._apply(
                inverse["op"],
                inverse["args"],
                author=author or self.author,
                note=note,
                undoes=last["seq"],
            )
            if result.get("ok"):
                # the page and `rein undo` both say what they just rolled back
                result["undoes"] = last["seq"]
            return result

    # -- reading -----------------------------------------------------------

    def timeline(self) -> dict[str, Any]:
        try:
            project = load_project(self.project_path)
        except ProjectFileError as exc:
            return _refusal("PROJECT_UNREADABLE", str(exc))
        report = validate(project, self.base_dir, probe_fn=self.probe_fn)
        if not report.ok or report.resolved is None:
            return {"ok": False, "errors": issues_payload(report.errors)}
        return {
            "ok": True,
            "timeline": timeline_payload(project, report.resolved),
            "warnings": issues_payload(report.warnings),
        }
