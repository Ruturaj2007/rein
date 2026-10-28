from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .indexer import SCHEMA_VERSION, db_path, frames_dir
from .project import load_project
from .validator import validate

_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9']*")
_ADDRESS_RE = re.compile(
    r"^(?P<media>[A-Za-z0-9][A-Za-z0-9_.-]*):(?P<kind>word|shot|ch|sil):(?P<idx>\d+)$"
)
_CACHE_FPS = 2


class ToolError(RuntimeError):
    def __init__(self, code: str, message: str, hint: str | None = None):
        self.code = code
        self.message = message
        self.hint = hint
        text = message if hint is None else f"{message} (hint: {hint})"
        super().__init__(text)


def _s(ms: int) -> float:
    return round(ms / 1000, 3)


@contextmanager
def _open(project_path: str | Path) -> Iterator[tuple]:
    project_path = Path(project_path)
    project = load_project(project_path)
    db = db_path(project_path.parent)
    if not db.exists():
        raise ToolError(
            "INDEX_MISSING",
            "index not built",
            f"run `rein index {project_path.name}` first",
        )
    try:
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        row = conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()
        version = int(row["value"]) if row is not None else None
        if version != SCHEMA_VERSION:
            raise ToolError(
                "INDEX_STALE",
                "index was built with a different schema version",
                f"run `rein index {project_path.name}` to rebuild",
            )
    except sqlite3.Error as exc:
        raise ToolError("INDEX_CORRUPT", f"could not read the index: {exc}") from exc
    try:
        yield project, conn, project_path.parent
    finally:
        conn.close()


def _media_ids(conn: sqlite3.Connection) -> list[str]:
    return [row["id"] for row in conn.execute("SELECT id FROM media ORDER BY id")]


def _require_media(conn: sqlite3.Connection, media: str) -> None:
    row = conn.execute("SELECT 1 FROM media WHERE id = ?", (media,)).fetchone()
    if row is None:
        available = _media_ids(conn)
        raise ToolError(
            "UNKNOWN_MEDIA",
            f"no media '{media}' in the index",
            f"available: {', '.join(available) or 'none (index is empty)'}",
        )


def parse_address(address: str) -> tuple[str, str, int]:
    match = _ADDRESS_RE.fullmatch(address.strip())
    if match is None:
        raise ToolError(
            "BAD_ADDRESS",
            f"'{address}' is not a valid address",
            "use a:word:12, a:shot:3, a:ch:0, or a:sil:12400",
        )
    return match.group("media"), match.group("kind"), int(match.group("idx"))


def _bounded_text(text: str, max_words: int = 40) -> str:
    words = text.split()
    if len(words) <= max_words:
        return text
    return " ".join(words[:max_words]) + " …"


def get_overview(project_path: str | Path) -> dict:
    """Digest: what the project is made of and where its natural seams are."""
    with _open(project_path) as (project, conn, base):
        notes: list[str] = []
        duration_s = None
        report = validate(project, base)
        if report.ok and report.resolved is not None:
            duration_s = round(report.resolved.duration / report.resolved.fps, 3)
        else:
            notes.append("project timeline does not resolve; durations come from media")

        media_entries = []
        for media in project.media:
            row = conn.execute("SELECT * FROM media WHERE id = ?", (media.id,)).fetchone()
            if row is None:
                notes.append(f"media '{media.id}' is not indexed; rerun `rein index`")
                continue
            words = conn.execute(
                "SELECT COUNT(*) AS n FROM words WHERE media_id = ?", (media.id,)
            ).fetchone()["n"]
            fillers = conn.execute(
                "SELECT COUNT(*) AS n FROM words WHERE media_id = ? AND is_filler = 1",
                (media.id,),
            ).fetchone()["n"]
            silences = conn.execute(
                "SELECT COUNT(*) AS n FROM silences "
                "WHERE media_id = ? AND end_ms - start_ms >= 2000",
                (media.id,),
            ).fetchone()["n"]
            shots = conn.execute(
                "SELECT COUNT(*) AS n FROM shots WHERE media_id = ?", (media.id,)
            ).fetchone()["n"]
            beats = conn.execute(
                "SELECT COUNT(*) AS n FROM beats WHERE media_id = ?", (media.id,)
            ).fetchone()["n"]
            beat_grid = conn.execute(
                "SELECT bpm, strength FROM beat_grid WHERE media_id = ?", (media.id,)
            ).fetchone()
            chapters = [
                {
                    "id": f"{media.id}:ch:{row['idx']}",
                    "span_s": [_s(row["start_ms"]), _s(row["end_ms"])],
                    "title": row["title"],
                }
                for row in conn.execute(
                    "SELECT idx, start_ms, end_ms, title FROM chapters "
                    "WHERE media_id = ? ORDER BY idx LIMIT 21",
                    (media.id,),
                )
            ]
            if len(chapters) > 20:
                chapters = chapters[:20]
                notes.append(f"media '{media.id}' chapters truncated to 20")
            speakers = [
                row["speaker"]
                for row in conn.execute(
                    "SELECT DISTINCT speaker FROM words "
                    "WHERE media_id = ? AND speaker IS NOT NULL",
                    (media.id,),
                )
            ]
            media_entries.append(
                {
                    "id": media.id,
                    "kind": media.kind,
                    "duration_s": _s(row["duration_ms"]),
                    "words": words,
                    "fillers": fillers,
                    "silences_over_2s": silences,
                    "shots": shots,
                    "beats": beats,
                    "bpm": None if beat_grid is None else round(float(beat_grid["bpm"]), 2),
                    "speakers": speakers,
                    "chapters": chapters,
                }
            )

        if not media_entries:
            notes.append("index is empty; run `rein index`")

        notes.append(f"{len(media_entries)} media file{'s' if len(media_entries) != 1 else ''}")
        if duration_s is None and media_entries:
            duration_s = max(entry["duration_s"] for entry in media_entries)

        return {
            "project": {
                "name": project.name,
                "fps": project.fps,
                "duration_s": duration_s,
            },
            "media": media_entries,
            "notes": notes,
        }


def _tokenize(query: str) -> list[str]:
    terms = []
    for raw in _TOKEN_RE.findall(query):
        term = raw.lower().strip("'")
        if term and term not in terms:
            terms.append(term)
    return terms


def _fts_query(terms: list[str], operator: str) -> str:
    quoted = [f'"{term}"' for term in terms]
    return f" {operator} ".join(quoted)


def _word_matches(term: str, norm: str) -> bool:
    if norm == term:
        return True
    if len(term) >= 4 and len(norm) >= 4:
        return norm.startswith(term) or term.startswith(norm)
    return False


def _locate(terms: list[str], words: list[sqlite3.Row]) -> tuple[int, int] | None:
    norms = [word["norm"] for word in words]
    for position in range(len(words)):
        if not _word_matches(terms[0], norms[position]):
            continue
        cursor = position + 1
        matched_last = position
        complete = True
        for term in terms[1:]:
            found = None
            for probe_at in range(cursor, len(words)):
                if _word_matches(term, norms[probe_at]):
                    found = probe_at
                    break
            if found is None:
                complete = False
                break
            matched_last = found
            cursor = found + 1
        if complete:
            return position, matched_last
    for position, norm in enumerate(norms):
        if _word_matches(terms[0], norm):
            return position, position
    return None


def search_transcript(
    project_path: str | Path,
    query: str,
    media: str | None = None,
    limit: int = 8,
) -> dict:
    """Find sentences matching all query terms; return word-level hits."""
    terms = _tokenize(query)
    if not terms:
        raise ToolError("BAD_ARGS", "query has no searchable words")
    limit = max(1, min(int(limit), 50))
    with _open(project_path) as (_project, conn, _base):
        if media is not None:
            _require_media(conn, media)

        def run(operator: str) -> list[sqlite3.Row]:
            sql = (
                "SELECT f.sent_id AS sent_id, f.media_id AS media_id, s.start_word, s.end_word, "
                "s.start_ms, s.end_ms, s.text, bm25(transcript_fts) AS score "
                "FROM transcript_fts f JOIN sentences s ON s.id = f.sent_id "
                "WHERE transcript_fts MATCH ?"
            )
            params: list[object] = [_fts_query(terms, operator)]
            if media is not None:
                sql += " AND f.media_id = ?"
                params.append(media)
            sql += " ORDER BY score, s.media_id, s.start_ms LIMIT ?"
            params.append(limit + 1)
            return list(conn.execute(sql, params))

        mode = "all"
        rows = run("AND")
        hint = None
        if not rows and len(terms) > 1:
            mode = "any"
            rows = run("OR")
            hint = "no sentence matched every term; results match any term"
        truncated = len(rows) > limit
        rows = rows[:limit]

        results = []
        for row in rows:
            words = list(
                conn.execute(
                    "SELECT idx, start_ms, end_ms, text, norm FROM words "
                    "WHERE media_id = ? AND idx BETWEEN ? AND ? ORDER BY idx",
                    (row["media_id"], row["start_word"], row["end_word"]),
                )
            )
            located = _locate(terms, words)
            if located is None or not words:
                hit_start = row["start_word"]
                hit_end = row["end_word"]
                span = [_s(row["start_ms"]), _s(row["end_ms"])]
            else:
                first, last = located
                hit_start = words[first]["idx"]
                hit_end = words[last]["idx"]
                span = [_s(words[first]["start_ms"]), _s(words[last]["end_ms"])]
                window_start = max(0, first - 8)
                window_end = min(len(words), last + 9)
                snippet_words = [word["text"] for word in words[window_start:window_end]]
                if window_end - window_start > 25:
                    snippet_words = snippet_words[:25]
                    window_end = window_start + 25
                snippet = " ".join(snippet_words)
                if window_start > 0:
                    snippet = "… " + snippet
                if window_end < len(words):
                    snippet = snippet + " …"
            if located is None or not words:
                snippet = _bounded_text(row["text"], 25)
            results.append(
                {
                    "id": f"{row['media_id']}:word:{hit_start}",
                    "span_s": span,
                    "text": snippet,
                    "sentence": _bounded_text(row["text"]),
                    "speaker": None,
                }
            )

        payload = {
            "query": query,
            "mode": mode,
            "results": results,
            "truncated": truncated,
        }
        if truncated:
            payload["hint"] = "raise limit or add terms to narrow the search"
        elif hint:
            payload["hint"] = hint
        elif not results:
            payload["hint"] = "no match; try fewer or different words"
        return payload


def get_context(
    project_path: str | Path,
    id: str,
    before: int = 3,
    after: int = 3,
) -> dict:
    """Zoom around a word address: neighbors, sentence, containing shot."""
    media, kind, index = parse_address(id)
    if kind != "word":
        raise ToolError(
            "BAD_ADDRESS",
            f"get_context expects a word address, got '{kind}'",
            "use get_shots for shot addresses, get_silences for silences",
        )
    before = max(0, min(int(before), 50))
    after = max(0, min(int(after), 50))
    with _open(project_path) as (_project, conn, _base):
        _require_media(conn, media)
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM words WHERE media_id = ?", (media,)
        ).fetchone()["n"]
        if not 0 <= index < count:
            hint = f"valid range for '{media}' is 0..{count - 1}" if count else "media has no transcript"
            raise ToolError("OUT_OF_RANGE", f"word {index} does not exist in '{media}'", hint)

        word = conn.execute(
            "SELECT idx, start_ms, end_ms, text FROM words WHERE media_id = ? AND idx = ?",
            (media, index),
        ).fetchone()
        window = [
            row
            for row in conn.execute(
                "SELECT idx, start_ms, end_ms, text FROM words "
                "WHERE media_id = ? AND idx BETWEEN ? AND ? ORDER BY idx",
                (media, max(0, index - before), min(count - 1, index + after)),
            )
        ]
        sentence = conn.execute(
            "SELECT id, start_ms, end_ms, text FROM sentences "
            "WHERE media_id = ? AND start_word <= ? AND end_word >= ?",
            (media, index, index),
        ).fetchone()
        shot = conn.execute(
            "SELECT idx, start_ms, end_ms FROM shots "
            "WHERE media_id = ? AND start_ms <= ? AND end_ms > ? "
            "ORDER BY idx LIMIT 1",
            (media, word["start_ms"], word["start_ms"]),
        ).fetchone()

        return {
            "address": id,
            "media": media,
            "word": {
                "id": f"{media}:word:{word['idx']}",
                "text": word["text"],
                "span_s": [_s(word["start_ms"]), _s(word["end_ms"])],
            },
            "words": [
                {
                    "id": f"{media}:word:{row['idx']}",
                    "text": row["text"],
                    "span_s": [_s(row["start_ms"]), _s(row["end_ms"])],
                }
                for row in window
            ],
            "sentence": None
            if sentence is None
            else {
                "span_s": [_s(sentence["start_ms"]), _s(sentence["end_ms"])],
                "text": _bounded_text(sentence["text"]),
            },
            "shot": None
            if shot is None
            else {
                "id": f"{media}:shot:{shot['idx']}",
                "span_s": [_s(shot["start_ms"]), _s(shot["end_ms"])],
            },
        }


def get_shots(
    project_path: str | Path,
    media: str | None = None,
    start_s: float | None = None,
    end_s: float | None = None,
    limit: int = 30,
) -> dict:
    """List shots, optionally overlapping a time range."""
    limit = max(1, min(int(limit), 200))
    start_ms = int(round(float(start_s) * 1000)) if start_s is not None else None
    end_ms = int(round(float(end_s) * 1000)) if end_s is not None else None
    if start_ms is not None and end_ms is not None and start_ms >= end_ms:
        raise ToolError("BAD_ARGS", "start_s must be before end_s")
    with _open(project_path) as (_project, conn, _base):
        if media is not None:
            _require_media(conn, media)
        sql = "SELECT media_id, idx, start_ms, end_ms, caption FROM shots WHERE 1=1"
        params: list[object] = []
        if media is not None:
            sql += " AND media_id = ?"
            params.append(media)
        if start_ms is not None:
            sql += " AND end_ms > ?"
            params.append(start_ms)
        if end_ms is not None:
            sql += " AND start_ms < ?"
            params.append(end_ms)
        sql += " ORDER BY media_id, idx LIMIT ?"
        params.append(limit + 1)
        rows = list(conn.execute(sql, params))
        truncated = len(rows) > limit
        results = [
            {
                "id": f"{row['media_id']}:shot:{row['idx']}",
                "span_s": [_s(row["start_ms"]), _s(row["end_ms"])],
                "duration_s": _s(row["end_ms"] - row["start_ms"]),
                "caption": row["caption"],
            }
            for row in rows[:limit]
        ]
        payload: dict = {"results": results, "truncated": truncated}
        if truncated:
            payload["hint"] = "narrow with media, start_s/end_s, or raise limit"
        return payload


def get_silences(
    project_path: str | Path,
    media: str | None = None,
    min_s: float = 0.7,
    limit: int = 20,
) -> dict:
    """List silences, longest first."""
    limit = max(1, min(int(limit), 100))
    min_ms = max(0, int(round(float(min_s) * 1000)))
    with _open(project_path) as (_project, conn, _base):
        if media is not None:
            _require_media(conn, media)
        sql = (
            "SELECT media_id, start_ms, end_ms FROM silences "
            "WHERE end_ms - start_ms >= ?"
        )
        params: list[object] = [min_ms]
        if media is not None:
            sql += " AND media_id = ?"
            params.append(media)
        sql += " ORDER BY (end_ms - start_ms) DESC, media_id, start_ms LIMIT ?"
        params.append(limit + 1)
        rows = list(conn.execute(sql, params))
        truncated = len(rows) > limit
        results = [
            {
                "id": f"{row['media_id']}:sil:{row['start_ms']}",
                "span_s": [_s(row["start_ms"]), _s(row["end_ms"])],
                "duration_s": _s(row["end_ms"] - row["start_ms"]),
            }
            for row in rows[:limit]
        ]
        payload: dict = {"results": results, "truncated": truncated}
        if truncated:
            payload["hint"] = "raise limit or lower min_s"
        return payload


def get_beats(
    project_path: str | Path,
    media: str | None = None,
    start_s: float | None = None,
    end_s: float | None = None,
    limit: int = 60,
) -> dict:
    """List a source media's beat grid. Beat addresses are valid source cut points."""
    limit = max(1, min(int(limit), 200))
    start_ms = int(round(float(start_s) * 1000)) if start_s is not None else None
    end_ms = int(round(float(end_s) * 1000)) if end_s is not None else None
    if start_ms is not None and end_ms is not None and start_ms >= end_ms:
        raise ToolError("BAD_ARGS", "start_s must be before end_s")
    with _open(project_path) as (_project, conn, _base):
        if media is not None:
            _require_media(conn, media)
        sql = (
            "SELECT b.media_id, b.idx, b.time_ms, g.bpm, g.strength FROM beats b "
            "JOIN beat_grid g ON g.media_id = b.media_id WHERE 1=1"
        )
        params: list[object] = []
        if media is not None:
            sql += " AND b.media_id = ?"
            params.append(media)
        if start_ms is not None:
            sql += " AND b.time_ms >= ?"
            params.append(start_ms)
        if end_ms is not None:
            sql += " AND b.time_ms <= ?"
            params.append(end_ms)
        sql += " ORDER BY b.media_id, b.idx LIMIT ?"
        params.append(limit + 1)
        rows = list(conn.execute(sql, params))
        truncated = len(rows) > limit
        rows = rows[:limit]
        grids = {}
        for row in rows:
            grids[row["media_id"]] = {
                "bpm": row["bpm"],
                "strength": row["strength"],
                "beat_s": round(60 / row["bpm"], 3) if row["bpm"] else None,
            }
        results = [
            {
                "id": f"{row['media_id']}:beat:{row['idx']}",
                "address": f"beat:{row['media_id']}:{row['idx']}.start",
                "time_s": _s(row["time_ms"]),
                "media": row["media_id"],
            }
            for row in rows
        ]
        payload: dict = {"results": results, "truncated": truncated}
        if grids:
            payload["grids"] = grids
        if truncated:
            payload["hint"] = "narrow with media/start_s/end_s or raise limit"
        elif not results:
            payload["hint"] = "re-run `rein index --force` to detect beat grids"
        return payload


def view_frames(
    project_path: str | Path,
    media: str,
    at_s: float,
    count: int = 4,
) -> dict:
    """Assemble a filmstrip from the 2 fps frame cache around a timestamp."""
    count = max(1, min(int(count), 8))
    with _open(project_path) as (_project, conn, base):
        _require_media(conn, media)
        directory = frames_dir(base, media)
        files = sorted(directory.glob("f_*.jpg"))
        if not files:
            raise ToolError(
                "NO_FRAMES",
                f"no frames cached for '{media}'",
                "the media may be audio-only; re-run `rein index`",
            )
        center = int(round(float(at_s) * _CACHE_FPS))
        start = max(0, min(center - count // 2, len(files) - count))
        chosen = files[start : start + count]
        try:
            from PIL import Image
        except ImportError as exc:
            raise ToolError(
                "MISSING_DEP",
                "Pillow is required for filmstrips",
                "pip install pillow",
            ) from exc

        tile_height = 180
        gap = 4
        images = []
        for path in chosen:
            image = Image.open(path).convert("RGB")
            width = max(1, int(round(image.width * tile_height / image.height)))
            images.append(image.resize((width, tile_height), Image.Resampling.LANCZOS))
        total_width = sum(image.width for image in images) + gap * (len(images) - 1)
        strip = Image.new("RGB", (total_width, tile_height), (18, 18, 18))
        x = 0
        for image in images:
            strip.paste(image, (x, 0))
            x += image.width + gap

        out_dir = base / ".rein" / "filmstrips"
        out_dir.mkdir(parents=True, exist_ok=True)
        first_time_ms = int(round(start / _CACHE_FPS * 1000))
        out = out_dir / f"{media}_{first_time_ms:09d}_{len(images)}f.png"
        strip.save(out)

        frames = []
        for path in chosen:
            index = int(path.stem[2:]) - 1
            frames.append(
                {"time_s": round(index / _CACHE_FPS, 3), "file": str(path)}
            )
        times = [frame["time_s"] for frame in frames]
        return {
            "media": media,
            "path": str(out.resolve()),
            "span_s": [min(times), max(times)],
            "frames": frames,
        }


__all__ = [
    "ToolError",
    "parse_address",
    "get_overview",
    "search_transcript",
    "get_context",
    "get_shots",
    "get_silences",
    "get_beats",
    "view_frames",
]
