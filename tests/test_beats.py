import json
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from rein.indexer import connect, db_path, detect_beats
from rein.tools import ToolError, get_beats


def click_audio(bpm: float, duration_s: float = 4.0, sample_rate: int = 16000):
    samples = np.zeros(int(duration_s * sample_rate), dtype=np.float32)
    interval = int(round(60 * sample_rate / bpm))
    for start in range(0, len(samples) - 200, interval):
        samples[start : start + 200] = np.linspace(0, 1, 200, dtype=np.float32)
    return samples


def test_detect_beats_recovers_click_tempo():
    bpm, beat_ms, _strength = detect_beats(click_audio(120), 16000)
    assert 115 <= bpm <= 125
    assert len(beat_ms) >= 6
    assert max(np.diff(beat_ms)) - min(np.diff(beat_ms)) <= 80


def test_get_beats_and_digest(tmp_path):
    project = tmp_path / "project.json"
    project.write_text(
        json.dumps(
            {
                "name": "beat test",
                "fps": 10,
                "width": 160,
                "height": 90,
                "media": [{"id": "a", "path": "a.wav", "kind": "audio"}],
                "tracks": [],
            }
        )
    )
    (tmp_path / "a.wav").write_bytes(b"\0")
    conn = connect(db_path(tmp_path))
    conn.execute(
        "INSERT INTO media(id,path,sha256,duration_ms,has_audio,indexed_at) "
        "VALUES('a','a.wav','deadbeef',4000,1,'2026-10-28T00:00:00Z')"
    )
    conn.execute("INSERT INTO beat_grid(media_id,bpm,strength) VALUES('a',120,0.7)")
    conn.executemany(
        "INSERT INTO beats(media_id,idx,time_ms) VALUES('a',?,?)",
        [(0, 0), (1, 500), (2, 1000)],
    )
    conn.commit()
    conn.close()

    payload = get_beats(project, media="a")
    assert payload["grids"]["a"]["bpm"] == 120
    assert payload["results"][1]["address"] == "beat:a:1.start"
    assert payload["results"][1]["time_s"] == 0.5

    with pytest.raises(ToolError) as info:
        get_beats(project, media="missing")
    assert info.value.code == "UNKNOWN_MEDIA"


def test_v1_index_migrates_and_keeps_data(tmp_path):
    db = db_path(tmp_path)
    conn = connect(db)
    conn.execute("INSERT INTO media(id,path,sha256,duration_ms,has_audio,indexed_at) "
                 "VALUES('a','a.wav','old',1000,1,'2026-10-28T00:00:00Z')")
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version','1')")
    conn.commit()
    conn.close()

    migrated = connect(db)
    try:
        assert int(migrated.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()["value"]) == 2
        assert migrated.execute("SELECT 1 FROM beats LIMIT 1").fetchone() is None
        assert migrated.execute("SELECT 1 FROM beat_grid LIMIT 1").fetchone() is None
        assert migrated.execute("SELECT COUNT(*) n FROM media").fetchone()["n"] == 1
    finally:
        migrated.close()
