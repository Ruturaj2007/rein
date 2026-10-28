from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from .models import Project


class ProjectFileError(Exception):
    pass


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
