from pathlib import Path

import pytest

from rein.indexer import SCHEMA_VERSION, connect, db_path
from rein.media import MediaProbe
from rein.models import Marker, Project
from rein.resolver import ResolveError, resolve
from rein.source_index import SourceIndex
from rein.validator import validate

PATHS = {"a": Path("/tmp/a.mp4"), "b": Path("/tmp/b.mp4")}
PROBES = {
    "a": MediaProbe(duration=3.0, has_video=True, has_audio=True),
    "b": MediaProbe(duration=3.0, has_video=True, has_audio=True),
}

WORD_TIMES = [(0, 400), (400, 900), (900, 1500), (1500, 2100), (2100, 2600)]
SHOT_TIMES = [(0, 1000), (1000, 2000)]
BEAT_TIMES = [0, 500, 1000, 1500]


def build_index(base_dir: Path, schema_version: int = SCHEMA_VERSION) -> None:
    conn = connect(db_path(base_dir))
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
        (str(schema_version),),
    )
    conn.execute(
        "INSERT INTO media(id, path, sha256, duration_ms, has_audio, indexed_at) "
        "VALUES('a', 'a.mp4', 'deadbeef', 3000, 1, '2026-10-28T00:00:00Z')"
    )
    for idx, (start, end) in enumerate(WORD_TIMES):
        conn.execute(
            "INSERT INTO words(media_id, idx, start_ms, end_ms, text, norm) "
            "VALUES('a', ?, ?, ?, ?, ?)",
            (idx, start, end, f"w{idx}", f"w{idx}"),
        )
    for idx, (start, end) in enumerate(SHOT_TIMES):
        conn.execute(
            "INSERT INTO shots(media_id, idx, start_ms, end_ms) VALUES('a', ?, ?, ?)",
            (idx, start, end),
        )
    conn.execute("INSERT INTO beat_grid(media_id,bpm,strength) VALUES('a',120,0.8)")
    for idx, time in enumerate(BEAT_TIMES):
        conn.execute(
            "INSERT INTO beats(media_id,idx,time_ms) VALUES('a', ?, ?)",
            (idx, time),
        )
    conn.commit()
    conn.close()


def make_project(
    source_in="media.start", source_out="media.end", media="a"
) -> Project:
    return Project.model_validate(
        {
            "fps": 10,
            "width": 160,
            "height": 90,
            "media": [
                {"id": "a", "path": "a.mp4", "kind": "video"},
                {"id": "b", "path": "b.mp4", "kind": "video"},
            ],
            "tracks": [
                {
                    "id": "v1",
                    "kind": "video",
                    "clips": [
                        {
                            "kind": "video",
                            "id": "c1",
                            "media": media,
                            "source_in": source_in,
                            "source_out": source_out,
                            "timeline_start": "0s",
                        }
                    ],
                }
            ],
        }
    )


def run(project: Project, base_dir: Path):
    index = SourceIndex.open(base_dir)
    try:
        return resolve(project, PATHS, PROBES, source_index=index)
    finally:
        if index is not None:
            index.close()


@pytest.fixture
def indexed_dir(tmp_path):
    build_index(tmp_path)
    return tmp_path


def test_word_anchor_sets_source_bounds(indexed_dir):
    timeline = run(make_project("word:a:1.start", "word:a:3.end"), indexed_dir)
    clip = timeline.tracks["v1"][0]
    assert (clip.source_in, clip.source_out) == (4, 21)
    assert clip.duration == 17


def test_shot_anchor_with_offset(indexed_dir):
    timeline = run(make_project("shot:a:1.start+0.2s", "media.end"), indexed_dir)
    clip = timeline.tracks["v1"][0]
    assert (clip.source_in, clip.source_out) == (12, 30)


def test_beat_anchor_sets_source_bounds(indexed_dir):
    timeline = run(make_project("beat:a:1.start", "beat:a:3.end"), indexed_dir)
    clip = timeline.tracks["v1"][0]
    assert (clip.source_in, clip.source_out) == (5, 15)
    assert clip.duration == 10


def test_source_anchor_must_address_clip_media(indexed_dir):
    project = make_project("word:other:1.start", "media.end")
    with pytest.raises(ResolveError) as info:
        run(project, indexed_dir)
    assert info.value.code == "SOURCE_ANCHOR_MEDIA"


def test_source_anchor_rejected_as_timeline_position(indexed_dir):
    project = make_project()
    project.tracks[0].clips[0].timeline_start = "word:a:1.start"
    with pytest.raises(ResolveError) as info:
        run(project, indexed_dir)
    assert info.value.code == "SOURCE_ANCHOR_POSITION"


def test_missing_index(indexed_dir):
    project = make_project("word:a:1.start", "media.end")
    with pytest.raises(ResolveError) as info:
        resolve(project, PATHS, PROBES, source_index=None)
    assert info.value.code == "ANCHOR_NO_INDEX"
    assert "rein index" in (info.value.hint or "")


def test_unknown_word_address(indexed_dir):
    project = make_project("word:a:99.start", "media.end")
    with pytest.raises(ResolveError) as info:
        run(project, indexed_dir)
    assert info.value.code == "UNKNOWN_SOURCE_ADDRESS"


def test_media_missing_from_index(indexed_dir):
    project = make_project("shot:b:0.start", "media.end", media="b")
    with pytest.raises(ResolveError) as info:
        run(project, indexed_dir)
    assert info.value.code == "INDEX_NO_MEDIA"


def test_stale_index(tmp_path):
    build_index(tmp_path, schema_version=SCHEMA_VERSION + 1)
    project = make_project("word:a:1.start", "media.end")
    with pytest.raises(ResolveError) as info:
        run(project, tmp_path)
    assert info.value.code == "INDEX_STALE"


def test_marker_cannot_use_source_anchor(indexed_dir):
    project = make_project()
    project.markers = [Marker(name="m", at="word:a:1.start")]
    with pytest.raises(ResolveError) as info:
        run(project, indexed_dir)
    assert info.value.code == "MARKER_REF"


def fake_probe(path: Path) -> MediaProbe:
    return PROBES[path.stem]


def write_media(base_dir: Path) -> None:
    for name in ("a.mp4", "b.mp4"):
        (base_dir / name).write_bytes(b"\0")


def test_validator_resolves_word_anchor(indexed_dir):
    project = make_project("word:a:1.start", "word:a:3.end")
    write_media(indexed_dir)
    report = validate(project, indexed_dir, probe_fn=fake_probe)
    assert report.ok, [i.message for i in report.issues]
    assert report.resolved is not None
    assert report.resolved.duration == 17


def test_validator_reports_missing_index(tmp_path):
    project = make_project("word:a:1.start", "media.end")
    write_media(tmp_path)
    report = validate(project, tmp_path, probe_fn=fake_probe)
    assert any(i.code == "ANCHOR_NO_INDEX" for i in report.errors)
