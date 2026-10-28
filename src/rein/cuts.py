"""Tightening: what survives inside a clip once the pauses go.

`get_silences` tells an editor where the dead air is, but cutting it by hand is
one trim per pause and a dozen undo steps to get wrong. The same maths in one
call: indexed pauses become the spans to keep, each span becomes a sub-clip with
plain source bounds, so the result is an ordinary timeline that validates,
renders and undoes as a single edit.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Sequence

from .duck import merge

# Below this a kept span is a click, not a word.
MIN_KEEP_FRAMES = 2


def min_keep_frames(speed: float) -> int:
    """Shortest source span that still leaves one timeline frame at ``speed``."""
    return max(MIN_KEEP_FRAMES, int(speed / 2) + 1)


def speech_segments(
    source_in: int,
    source_out: int,
    pauses: Sequence[tuple[int, int]],
    *,
    min_gap: int,
    pad: int,
    min_keep: int,
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Split ``source_in``..``source_out`` into (kept, dropped) frames.

    Only pauses at least ``min_gap`` frames long are candidates; ``pad`` frames
    of each pause stay on screen so a cut never lands on a live syllable. A pause
    that runs off either end of the clip simply trims that end.
    """
    candidates: list[tuple[int, int]] = []
    for start, end in pauses:
        if end - start < min_gap:
            continue
        low = max(source_in, start - pad)
        high = min(source_out, end + pad)
        if high > low:
            candidates.append((low, high))
    if not candidates:
        return [(source_in, source_out)], []

    kept: list[tuple[int, int]] = []
    dropped: list[tuple[int, int]] = []
    cursor = source_in
    for low, high in merge(candidates):
        if low > cursor:
            kept.append((cursor, low))
        dropped.append((low, high))
        cursor = high
    if cursor < source_out:
        kept.append((cursor, source_out))

    survivors: list[tuple[int, int]] = []
    for start, end in kept:
        if end - start >= min_keep:
            survivors.append((start, end))
        else:
            dropped.append((start, end))
    return survivors, merge(dropped)


def pause_map(
    project_path: str | Path, media_ids: Iterable[str], min_gap_s: float
) -> dict[str, list[tuple[int, int]]]:
    """Indexed pauses per media, in milliseconds. Raises if nothing is indexed."""
    from .tools import _open

    min_ms = max(1, int(round(float(min_gap_s) * 1000)))
    with _open(project_path) as (_project, conn, _base):
        return {
            media: [
                (row["start_ms"], row["end_ms"])
                for row in conn.execute(
                    "SELECT start_ms, end_ms FROM silences "
                    "WHERE media_id = ? AND end_ms - start_ms >= ? ORDER BY start_ms",
                    (media, min_ms),
                )
            ]
            for media in media_ids
        }


def filler_map(
    project_path: str | Path, media_ids: Iterable[str]
) -> dict[str, list[tuple[int, int, str]]]:
    """Indexed filler words per media as (start_ms, end_ms, word).

    The index already flags these (`is_filler`), so a filler cut is the same
    span maths as a pause cut with a different list of things to drop.

    The word is the normalised form, not the transcript token: ASR writes the
    same hesitation as "Um," or "um," and a cut report is a claim about the
    speech, so it should read the same way both times.
    """
    from .tools import _open

    with _open(project_path) as (_project, conn, _base):
        return {
            media: [
                (row["start_ms"], row["end_ms"], row["norm"] or row["text"])
                for row in conn.execute(
                    "SELECT start_ms, end_ms, text, norm FROM words "
                    "WHERE media_id = ? AND is_filler = 1 ORDER BY idx",
                    (media,),
                )
            ]
            for media in media_ids
        }
