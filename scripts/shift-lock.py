#!/usr/bin/env python3
"""The night shift's mutual-exclusion lock.

One writer at a time, because two agents editing one repository corrupt it in
ways a test suite cannot see. The lock is a file created with O_EXCL; a lock
older than STALE (90 minutes) is taken over, because a crashed run must not be
able to stop the night, and a catch-up burst after a slept-through night must
not become four concurrent edits.

    python3 scripts/shift-lock.py acquire    # exit 0 acquired, 9 held by another
    python3 scripts/shift-lock.py release
    python3 scripts/shift-lock.py status     # exit 0 free, 9 held

The lock lives outside the repo on purpose: it must never appear in `git status`
and it must survive a `git clean`.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

STALE_SECONDS = 90 * 60
LOCK = Path.home() / ".hermes" / "state" / "rein-shift.lock"


def _age() -> float:
    try:
        return time.time() - LOCK.stat().st_mtime
    except FileNotFoundError:
        return float("inf")


def acquire() -> int:
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            age = _age()
            if age < STALE_SECONDS:
                print(f"LOCKED: another shift run started {int(age / 60)} min ago")
                return 9
            # a crashed run left it behind; take it over
            print(f"stale lock ({int(age / 60)} min old), taking it over")
            LOCK.unlink(missing_ok=True)
            continue
        with os.fdopen(fd, "w") as handle:
            handle.write(f"{os.getpid()} {int(time.time())}\n")
        print("lock acquired")
        return 0
    print("LOCKED: could not acquire the shift lock")
    return 9


def release() -> int:
    try:
        LOCK.unlink()
        print("lock released")
    except FileNotFoundError:
        print("no lock to release")
    return 0


def status() -> int:
    age = _age()
    if age == float("inf"):
        print("free")
        return 0
    print(f"held, {int(age / 60)} min old, stale={age >= STALE_SECONDS}")
    return 9


def main(argv: list[str]) -> int:
    action = argv[1] if len(argv) > 1 else "status"
    if action == "acquire":
        return acquire()
    if action == "release":
        return release()
    if action == "status":
        return status()
    print(f"unknown action {action!r}: use acquire, release or status", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
