from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from .models import Project


class ProjectFileError(Exception):
    """A path that is not a usable rein project.

    ``code`` and ``hint`` follow the CLI's house rule for a first-run failure: a
    stable code a test can assert, and one sentence saying what to do next. They
    are class defaults, so the call sites that only pass a message (the preview
    workspace, the session, the MCP tools) keep working unchanged.
    """

    code = "NOT_A_PROJECT"
    hint = (
        "check the path you passed; `rein new <folder>` creates a project, and "
        "`rein doctor` shows what this machine can do"
    )

    def __init__(self, message: str, code: str | None = None, hint: str | None = None):
        if code is not None:
            self.code = code
        if hint is not None:
            self.hint = hint
        super().__init__(message)


def load_project(path: Path) -> Project:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProjectFileError(f"project file not found: {path}") from None
    except json.JSONDecodeError as exc:
        raise ProjectFileError(f"invalid JSON in {path.name}: {exc}") from None
    try:
        return Project.model_validate(data)
    except ValidationError as exc:
        lines = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error["loc"])
            lines.append(f"  {location}: {error['msg']}")
        raise ProjectFileError("invalid project:\n" + "\n".join(lines)) from None
