from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from .indexer import SCHEMA_VERSION, db_path

_SOURCE_ANCHOR = re.compile(
    r"^(word|shot|beat):([A-Za-z0-9][A-Za-z0-9_.-]*):(\d+)\.(start|end)$"
)


class SourceIndexLookupError(Exception):
    def __init__(self, code: str, message: str, hint: str | None = None):
        self.code = code
        self.message = message
        self.hint = hint
        super().__init__(message)


def match_source_anchor(expr: str) -> tuple[str, str, int, str] | None:
    match = _SOURCE_ANCHOR.match(expr.strip())
    if match is None:
        return None
    return match.group(1), match.group(2), int(match.group(3)), match.group(4)


class SourceIndex:
    """Read-only lookups of word and shot times from the project index."""

    def __init__(
        self,
        conn: sqlite3.Connection | None,
        error: SourceIndexLookupError | None = None,
    ):
        self._conn = conn
        self._error = error

    @classmethod
    def open(cls, project_dir: Path) -> SourceIndex | None:
        db = db_path(project_dir)
        if not db.exists():
            return None
        try:
            conn = sqlite3.connect(db)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            row = conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
            if row is None or int(row["value"]) != SCHEMA_VERSION:
                conn.close()
                return cls(
                    None,
                    SourceIndexLookupError(
                        "INDEX_STALE",
                        "the media index was built with a different schema version",
                        "run `rein index <project.json>` to rebuild it",
                    ),
                )
            return cls(conn)
        except sqlite3.Error as exc:
            return cls(
                None,
                SourceIndexLookupError(
                    "INDEX_UNREADABLE",
                    f"could not read the media index: {exc}",
                    "run `rein index <project.json>` to rebuild it",
                ),
            )

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def seconds(self, media: str, kind: str, idx: int, edge: str) -> float:
        if self._error is not None:
            raise self._error
        assert self._conn is not None
        if kind == "beat":
            row = self._conn.execute(
                "SELECT time_ms AS start_ms, time_ms AS end_ms FROM beats "
                "WHERE media_id = ? AND idx = ?",
                (media, idx),
            ).fetchone()
        else:
            table = "words" if kind == "word" else "shots"
            row = self._conn.execute(
                f"SELECT start_ms, end_ms FROM {table} WHERE media_id = ? AND idx = ?",
                (media, idx),
            ).fetchone()
        if row is None:
            known = self._conn.execute(
                "SELECT 1 FROM media WHERE id = ?", (media,)
            ).fetchone()
            if known is None:
                raise SourceIndexLookupError(
                    "INDEX_NO_MEDIA",
                    f"media '{media}' is not in the index",
                    "run `rein index <project.json>` after adding the media",
                )
            raise SourceIndexLookupError(
                "UNKNOWN_SOURCE_ADDRESS",
                f"{kind} {idx} does not exist in media '{media}'",
                "use an address emitted by the index tools, or re-run `rein index`",
            )
        return (row["start_ms"] if edge == "start" else row["end_ms"]) / 1000.0
