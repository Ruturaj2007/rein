"""Review notes attached to timeline times.

Comments are coordination, not edits: they live beside the timeline in
`.rein/comments.json`, carry an author and a timeline position, and are
resolved rather than deleted. Both the human in the preview and the agent can
read and write them, so direction and review stay in one place.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .session import _write_lock

COMMENTS_NAME = "comments.json"


class CommentError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def comments_path(project_path: Path) -> Path:
    return Path(project_path).parent / ".rein" / COMMENTS_NAME


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load(project_path: Path) -> list[dict[str, Any]]:
    path = comments_path(project_path)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CommentError("COMMENTS_UNREADABLE", f"could not read {path.name}: {exc}") from None
    comments = data.get("comments") if isinstance(data, dict) else None
    if not isinstance(comments, list):
        raise CommentError("COMMENTS_UNREADABLE", f"{path.name} has no comments list")
    return comments


def _save(project_path: Path, comments: list[dict[str, Any]]) -> None:
    path = comments_path(project_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps({"comments": comments}, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def read_comments(project_path: Path, include_resolved: bool = True) -> list[dict[str, Any]]:
    comments = _load(Path(project_path))
    if not include_resolved:
        comments = [comment for comment in comments if not comment.get("resolved")]
    return comments


def add_comment(
    project_path: Path, at: float, text: str, author: str = "human"
) -> dict[str, Any]:
    try:
        at_value = round(float(at), 3)
    except (TypeError, ValueError):
        raise CommentError("BAD_ARGS", "comment time must be a number of seconds") from None
    if at_value < 0:
        raise CommentError("BAD_ARGS", "comment time cannot be negative")
    text = str(text or "").strip()
    if not text:
        raise CommentError("BAD_ARGS", "comment text is empty")
    if len(text) > 2000:
        raise CommentError("BAD_ARGS", "comment is longer than 2000 characters")
    author = str(author or "human").strip() or "human"

    project_path = Path(project_path)
    with _write_lock(project_path):
        comments = _load(project_path)
        used = {
            int(comment["id"][1:])
            for comment in comments
            if isinstance(comment.get("id"), str) and comment["id"][1:].isdigit()
        }
        number = 1
        while number in used:
            number += 1
        comment = {
            "id": f"n{number}",
            "at": at_value,
            "text": text,
            "author": author,
            "created": _now(),
            "resolved": False,
            "resolved_by": None,
            "resolved_at": None,
        }
        comments.append(comment)
        _save(project_path, comments)
    return comment


def set_resolved(
    project_path: Path, comment_id: str, resolved: bool = True, author: str = "human"
) -> dict[str, Any]:
    project_path = Path(project_path)
    with _write_lock(project_path):
        comments = _load(project_path)
        comment = next(
            (entry for entry in comments if entry.get("id") == comment_id), None
        )
        if comment is None:
            available = ", ".join(entry["id"] for entry in comments) or "none"
            raise CommentError(
                "NO_COMMENT", f"no comment '{comment_id}' (available: {available})"
            )
        comment["resolved"] = bool(resolved)
        comment["resolved_by"] = str(author) if resolved else None
        comment["resolved_at"] = _now() if resolved else None
        _save(project_path, comments)
    return comment
