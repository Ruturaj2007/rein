"""Receiving uploads: multipart/form-data, streamed straight to disk.

The editor runs in a browser and a browser cannot hand the server a path — both
the drag-and-drop zone and the file picker produce a `File` the page has to send.
So the server takes a multipart body and streams each part to a file as it
arrives, never holding a whole video in memory.

Only the parts of multipart that a browser actually sends are supported: one
boundary, `Content-Disposition` with an optional filename, and no nested parts.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Iterable

CHUNK = 64 * 1024
# a long interview, not a film: catching a runaway upload early is kinder than
# filling the disk
MAX_UPLOAD_BYTES = 8 * 1024 * 1024 * 1024
MAX_HEADER_BYTES = 64 * 1024

MEDIA_SUFFIXES = frozenset(
    {
        ".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mpg", ".mpeg",
        ".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aiff",
    }
)

# what a filename is allowed to look like once it reaches the disk: letters,
# digits, dot, dash, underscore, space and brackets, because camera and export
# tools put brackets in names and nothing here is passed through a shell
_UNSAFE = re.compile(r"[^A-Za-z0-9._ ()\[\]-]")
_BOUNDARY = re.compile(r'boundary=(?:"([^"]+)"|([^;]+))')


class UploadError(Exception):
    def __init__(self, code: str, message: str, hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint


def boundary_of(content_type: str) -> str:
    """The boundary out of a multipart Content-Type."""
    if "multipart/form-data" not in content_type.lower():
        raise UploadError(
            "NOT_MULTIPART",
            "uploads have to be sent as multipart/form-data",
            "the editor sends a FormData body; a plain fetch body is not enough",
        )
    match = _BOUNDARY.search(content_type)
    if match is None:
        raise UploadError("NO_BOUNDARY", "the upload has no multipart boundary")
    boundary = (match.group(1) or match.group(2)).strip()
    if not boundary:
        raise UploadError("NO_BOUNDARY", "the upload has an empty multipart boundary")
    return boundary


def safe_name(raw: str) -> str:
    """A filename from a part header, made safe to write to disk."""
    name = Path(raw.replace("\\", "/").replace("\x00", "")).name
    name = _UNSAFE.sub("_", name).strip(" .")
    if not name:
        return "upload"
    # keep the extension readable: a very long name loses its middle, not its end
    if len(name) > 120:
        stem, dot, suffix = name.rpartition(".")
        name = (stem[: 120 - len(suffix) - 1] + dot + suffix) if dot else name[:120]
    return name


def is_media_name(name: str) -> bool:
    return Path(name).suffix.lower() in MEDIA_SUFFIXES


def _unique(directory: Path, name: str) -> Path:
    target = directory / name
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    number = 2
    while True:
        candidate = directory / f"{stem}-{number}{suffix}"
        if not candidate.exists():
            return candidate
        number += 1


def _filename_from_headers(raw: str) -> str | None:
    for line in raw.splitlines():
        if not line.lower().startswith("content-disposition:"):
            continue
        for pattern in (r'filename\*=(?:UTF-8\'\')?"?([^";]+)', r'filename="([^"]*)"', r"filename=([^;]+)"):
            match = re.search(pattern, line, re.IGNORECASE)
            if match:
                from urllib.parse import unquote

                return unquote(match.group(1).strip())
    return None


def receive(
    stream,
    *,
    content_length: int | None,
    content_type: str,
    dest_dir: Path,
    chunk: int = CHUNK,
    max_bytes: int = MAX_UPLOAD_BYTES,
    name_filter: Callable[[str], bool] = is_media_name,
) -> dict:
    """Stream a multipart body into ``dest_dir``, one file per media part.

    Returns ``{"saved": [Path, ...], "skipped": [name, ...]}``. Files that are
    not media by name are read and discarded rather than written, so a stray
    screenshot in a drop does not land in the project's assets.
    """
    boundary = boundary_of(content_type)
    if content_length is not None and content_length > max_bytes:
        raise UploadError(
            "TOO_LARGE",
            f"{content_length} bytes is past the {max_bytes // (1024**3)} GB upload limit",
            "import it from the command line instead: rein add <project> <file>",
        )
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    delimiter = b"--" + boundary.encode("utf-8")
    separator = b"\r\n" + delimiter

    saved: list[Path] = []
    skipped: list[str] = []
    handle = None
    buffer = b""
    read = 0
    state = "preamble"

    def fill() -> bool:
        """Read one more chunk into the buffer. False at the end of the body."""
        nonlocal buffer, read
        want = chunk
        if content_length is not None:
            remaining = content_length - read
            if remaining <= 0:
                return False
            want = min(chunk, remaining)
        block = stream.read(want)
        if not block:
            return False
        read += len(block)
        buffer += block
        if read > max_bytes:
            raise UploadError(
                "TOO_LARGE",
                f"the upload passed the {max_bytes // (1024**3)} GB limit",
                "import it from the command line instead: rein add <project> <file>",
            )
        return True

    def close_part() -> None:
        nonlocal handle
        if handle is not None:
            handle.close()
            handle = None

    while True:
        if state == "preamble":
            index = buffer.find(delimiter)
            if index < 0:
                # No boundary yet, so this is preamble junk — but a delimiter
                # can straddle two reads, so keep a window big enough to hold
                # one, and only then read more. (Trimming after a read would
                # discard a boundary that had just arrived.)
                if len(buffer) > len(delimiter):
                    buffer = buffer[-(len(delimiter) + 8) :]
                if not fill():
                    break
                continue
            buffer = buffer[index + len(delimiter) :]
            state = "headers"
            continue

        if state == "headers":
            if buffer[:2] == b"--":
                break  # the closing delimiter: no more parts
            index = buffer.find(b"\r\n\r\n")
            if index < 0:
                if len(buffer) > MAX_HEADER_BYTES:
                    raise UploadError("BAD_PART", "a part header is unreasonably long")
                if not fill():
                    break
                continue
            raw = buffer[:index].decode("utf-8", "replace")
            buffer = buffer[index + 4 :]
            name = _filename_from_headers(raw)
            if name is not None and name_filter(name):
                target = _unique(dest, safe_name(name))
                handle = target.open("wb")
                saved.append(target)
            else:
                if name is not None:
                    skipped.append(name)
                handle = None
            state = "body"
            continue

        # body: everything up to the next separator belongs to this part
        index = buffer.find(separator)
        if index >= 0:
            if handle is not None:
                handle.write(buffer[:index])
            close_part()
            buffer = buffer[index + len(separator) :]
            state = "headers"
            continue
        if len(buffer) > len(separator):
            # Hold back a tail that could be the start of a separator crossing a
            # read boundary. This happens whether or not the part is wanted, so
            # a skipped file cannot grow the buffer without bound.
            if handle is not None:
                handle.write(buffer[: -len(separator)])
            buffer = buffer[-len(separator) :]
        if not fill():
            if handle is not None:
                handle.write(buffer)
            close_part()
            break

    if not saved and skipped:
        raise UploadError(
            "NO_MEDIA",
            f"nothing to import: {', '.join(sorted(set(skipped))[:3])} is not video or sound",
            "rein takes moving pictures and audio; stills are not supported yet",
        )
    return {"saved": saved, "skipped": skipped}


def cleanup(paths: Iterable[Path]) -> None:
    """Remove uploads that were refused after they landed."""
    for path in paths:
        try:
            Path(path).unlink()
        except OSError:
            pass
