"""Duck windows: transcript speech mapped to timeline time, ready for the mixer."""

import json
import subprocess

from rein.duck import build_windows, clip_windows, merge, speech_from_sentences
from rein.indexer import SCHEMA_VERSION, connect, db_path


def timeline(*clips):
    return {"tracks": [{"id": "v1", "kind": "video", "clips": list(clips)}]}


def test_sentences_map_through_speed_and_merge_across_clips():
    windows = speech_from_sentences(
        timeline(
            {
                "id": "c1",
                "media": "a",
                "start": 0.0,
                "source_in": 1.0,
                "source_out": 3.0,
                "speed": 1.0,
            },
            {
                "id": "c2",
                "media": "a",
                "start": 2.0,
                "source_in": 5.0,
                "source_out": 6.0,
                "speed": 2.0,
            },
        ),
        {
            "a": [
                {"start_s": 0.0, "end_s": 0.5},
                {"start_s": 1.2, "end_s": 1.8},
                {"start_s": 2.4, "end_s": 3.6},
                {"start_s": 5.2, "end_s": 5.6},
            ]
        },
    )
    # 1.2-1.8 -> 0.2-0.8, clipped 2.4-3.0 -> 1.4-2.0, 2x clip: 0.4s of source in 0.2s of timeline
    assert windows == [(0.2, 0.8), (1.4, 2.0), (2.1, 2.3)]


def test_music_tracks_never_create_speech():
    payload = {
        "tracks": [
            {"id": "v1", "kind": "video", "clips": []},
            {
                "id": "a1",
                "kind": "audio",
                "clips": [
                    {"media": "voice", "start": 0.0, "source_in": 0.0, "source_out": 1.0}
                ],
            },
        ]
    }
    assert speech_from_sentences(payload, {"voice": [{"start_s": 0.1, "end_s": 0.5}]}) == []


def test_padding_holes_and_clip_local_time():
    assert merge([(0.0, 1.0), (1.05, 2.0), (4.0, 5.0)], tolerance=0.1) == [(0.0, 2.0), (4.0, 5.0)]

    windows = [(1.0, 1.6), (2.2, 2.8)]
    assert clip_windows(windows, 0.25, 0.0, 4.0) == [(0.75, 1.85), (1.95, 3.05)]
    # inside a clip that starts at 2s, times are relative to that clip
    assert clip_windows(windows, 0.25, 2.0, 2.5) == [(0.0, 0.5)]
    assert clip_windows([], 0.25, 0.0, 4.0) == []
    assert clip_windows(windows, 0.0, 3.0, 4.0) == []


def ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args],
        check=True,
        capture_output=True,
    )


def test_build_windows_reads_a_seeded_index(tmp_path):
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an",
        str(tmp_path / "a.mp4"),
    )
    (tmp_path / "project.json").write_text(
        json.dumps(
            {
                "name": "duck windows",
                "fps": 10,
                "width": 160,
                "height": 90,
                "media": [{"id": "a", "path": "a.mp4", "kind": "video"}],
                "tracks": [
                    {
                        "id": "v1",
                        "kind": "video",
                        "clips": [
                            {
                                "kind": "video",
                                "id": "c1",
                                "media": "a",
                                "source_in": "0.5s",
                                "source_out": "2s",
                                "timeline_start": "1s",
                            }
                        ],
                    }
                ],
            }
        )
    )
    conn = connect(db_path(tmp_path))
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    conn.execute(
        "INSERT INTO media(id, path, sha256, duration_ms, has_audio, indexed_at) "
        "VALUES('a', 'a.mp4', 'deadbeef', 2000, 0, '2026-10-28T00:00:00Z')"
    )
    conn.executemany(
        "INSERT INTO sentences(media_id, start_word, end_word, start_ms, end_ms, text) "
        "VALUES('a', 0, 1, ?, ?, ?)",
        [(0, 400, "before the cut"), (600, 1200, "inside"), (1900, 2400, "after")],
    )
    conn.commit()
    conn.close()

    # source 0.6-1.2 lands at timeline 1.1-1.7; the tail sentence is clipped to its last 0.1s
    assert build_windows(tmp_path / "project.json") == [(1.1, 1.7), (2.4, 2.5)]


def test_build_windows_without_an_index(tmp_path):
    (tmp_path / "project.json").write_text("{}")
    assert build_windows(tmp_path / "project.json") == []
