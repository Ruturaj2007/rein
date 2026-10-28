"""Cutting dead air: indexed pauses become one undoable tighten."""

import json
from pathlib import Path

import pytest

from rein.cuts import min_keep_frames
from rein.cuts import pause_map
from rein.cuts import speech_segments
from rein.indexer import SCHEMA_VERSION, connect, db_path
from rein.media import MediaProbe
from rein.session import EditSession, read_log
from rein.timeline_tools import ToolBox

PROBES = {
    "a.mp4": MediaProbe(duration=4.0, has_video=True, has_audio=True),
    "m.wav": MediaProbe(duration=8.0, has_video=False, has_audio=True),
}


def fake_probe(path: Path) -> MediaProbe:
    return PROBES[Path(path).name]


def project_dict(clips: list[dict]) -> dict:
    return {
        "name": "tighten",
        "fps": 10,
        "width": 160,
        "height": 90,
        "media": [
            {"id": "a", "path": "a.mp4", "kind": "video"},
            {"id": "m", "path": "m.wav", "kind": "audio"},
        ],
        "tracks": [
            {"id": "v1", "kind": "video", "clips": clips},
            {
                "id": "a1",
                "kind": "audio",
                "clips": [
                    {"kind": "audio", "id": "m1", "media": "m", "source_out": "4s", "gain_db": -18}
                ],
            },
        ],
    }


def seed_index(base: Path, pauses: list[tuple[int, int]], media: str = "a") -> None:
    """Write just enough of an index for the silences table to be readable."""
    conn = connect(db_path(base))
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    conn.execute(
        "INSERT OR REPLACE INTO media(id, path, sha256, duration_ms, has_audio, indexed_at) "
        "VALUES(?, ?, 'deadbeef', 4000, 1, '2026-10-28T00:00:00Z')",
        (media, f"{media}.mp4"),
    )
    conn.executemany(
        "INSERT INTO silences(media_id, start_ms, end_ms) VALUES(?, ?, ?)",
        [(media, start, end) for start, end in pauses],
    )
    conn.commit()
    conn.close()


@pytest.fixture
def env(tmp_path):
    """One 4s talking-head clip, three indexed pauses, and a music bed."""
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    path = tmp_path / "project.json"
    data = project_dict(
        [
            {
                "kind": "video",
                "id": "c1",
                "media": "a",
                "source_in": "0s",
                "source_out": "4s",
                "timeline_start": "0s",
                "fade_in": 0.3,
                "fade_out": 0.3,
            }
        ]
    )
    path.write_text(json.dumps(data, indent=2))
    seed_index(tmp_path, [(300, 900), (1600, 2200), (3500, 3900)])
    return path


def box_for(path: Path) -> ToolBox:
    return ToolBox(path, EditSession(path, author="agent", probe_fn=fake_probe), probe_fn=fake_probe)


def read(path: Path) -> dict:
    return json.loads(path.read_text())


def clips_of(path: Path, track: str) -> list[dict]:
    return [item for item in read(path)["tracks"] if item["id"] == track][0]["clips"]


# -- the maths ---------------------------------------------------------------


def test_pauses_become_cuts_with_breathing_room():
    kept, dropped = speech_segments(0, 100, [(20, 40), (60, 75)], min_gap=10, pad=3, min_keep=2)
    assert kept == [(0, 17), (43, 57), (78, 100)]
    assert dropped == [(17, 43), (57, 78)]


def test_pauses_shorter_than_min_gap_are_left_alone():
    kept, dropped = speech_segments(0, 100, [(20, 30)], min_gap=15, pad=2, min_keep=2)
    assert (kept, dropped) == ([(0, 100)], [])


def test_a_pause_at_either_end_trims_that_end():
    assert speech_segments(10, 50, [(0, 20)], min_gap=5, pad=2, min_keep=1) == (
        [(22, 50)],
        [(10, 22)],
    )


def test_two_pauses_one_breath_apart_fuse():
    kept, dropped = speech_segments(0, 100, [(30, 45), (50, 65)], min_gap=5, pad=8, min_keep=2)
    assert kept == [(0, 22), (73, 100)]
    assert dropped == [(22, 73)]


def test_a_snippet_shorter_than_min_keep_is_cut_too():
    kept, dropped = speech_segments(0, 20, [(4, 8), (10, 14)], min_gap=4, pad=0, min_keep=3)
    assert kept == [(0, 4), (14, 20)]
    assert dropped == [(4, 14)]


def test_everything_pause_keeps_nothing():
    assert speech_segments(0, 20, [(0, 20)], min_gap=5, pad=0, min_keep=2) == ([], [(0, 20)])


def test_speed_needs_more_source_room_for_one_frame():
    assert min_keep_frames(1.0) == 2
    assert min_keep_frames(4.0) == 3
    assert min_keep_frames(8.0) == 5
    assert min_keep_frames(0.25) == 2


def test_pause_map_filters_by_gap(env):
    assert pause_map(env, ["a"], 0.4) == {"a": [(300, 900), (1600, 2200), (3500, 3900)]}
    assert pause_map(env, ["a"], 0.7) == {"a": []}


# -- the tool ----------------------------------------------------------------


def test_cut_silences_splits_one_clip_into_speech(env):
    result = box_for(env).call("cut_silences", {"track": "v1", "clip_id": "c1"})
    assert result["ok"], result
    assert result["cut"]["seconds_removed"] == 2.2
    assert result["cut"]["clips"][0]["segments"] == 3

    clips = clips_of(env, "v1")
    assert [(clip["id"], clip["source_in"], clip["source_out"]) for clip in clips] == [
        ("c1", "0s", "0.200s"),
        ("c1s1", "1.000s", "1.500s"),
        ("c1s2", "2.300s", "3.400s"),
    ]
    # packed with 'auto', so only the speech is left on the timeline
    assert [clip["timeline_start"] for clip in clips] == ["0s", "auto", "auto"]
    assert result["timeline"]["tracks"][0]["clips"][2]["end"] == pytest.approx(1.8)


def test_fades_stay_on_the_outer_edges_and_fit_their_span(env):
    result = box_for(env).call("cut_silences", {"track": "v1", "clip_id": "c1"})
    assert result["ok"], result
    # the 0.3s fade in cannot survive a 0.2s sub-clip; the last span is long enough for it
    fades = [(clip["fade_in"], clip["fade_out"]) for clip in clips_of(env, "v1")]
    assert fades == [(0.1, 0.0), (0.0, 0.0), (0.0, 0.3)]


def test_a_transition_stays_on_the_head_that_was_cut(tmp_path):
    """A cut inside the clip must not replicate the blend onto every new join."""
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    path = tmp_path / "project.json"
    path.write_text(
        json.dumps(
            project_dict(
                [
                    {
                        "kind": "video", "id": "c1", "media": "a",
                        "source_in": "0s", "source_out": "1s", "timeline_start": "0s",
                    },
                    {
                        "kind": "video", "id": "c2", "media": "a",
                        "source_in": "1s", "source_out": "3s", "timeline_start": "1s",
                        "transition_in": 0.4,
                    },
                ]
            )
        )
    )
    seed_index(tmp_path, [(2000, 2200)])
    result = box_for(path).cut_silences("v1", "c2", min_gap=0.1, pad=0.1)
    assert result["ok"], result
    clips = clips_of(path, "v1")
    assert [c["id"] for c in clips] == ["c1", "c2", "c2s1"]
    assert clips[1]["transition_in"] == 0.4
    assert clips[2].get("transition_in", 0) == 0


def test_layout_survives_every_sub_clip_of_an_overlay(tmp_path):
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    data = project_dict(
        [
            {
                "kind": "video", "id": "c1", "media": "a",
                "source_in": "0s", "source_out": "4s", "timeline_start": "0s",
            }
        ]
    )
    data["tracks"].insert(
        1,
        {
            "id": "v2",
            "kind": "video",
            "clips": [
                {
                    "kind": "video", "id": "o1", "media": "a",
                    "source_in": "0s", "source_out": "4s", "timeline_start": "0s",
                    "x": 20, "y": 10, "scale": 0.4, "opacity": 0.7,
                }
            ],
        },
    )
    path = tmp_path / "project.json"
    path.write_text(json.dumps(data, indent=2))
    seed_index(tmp_path, [(300, 900)])

    result = box_for(path).cut_silences("v2", "o1", min_gap=0.1, pad=0.1)
    assert result["ok"], result
    pieces = clips_of(path, "v2")
    assert [piece["id"] for piece in pieces] == ["o1", "o1s1"]
    for piece in pieces:
        assert (piece["x"], piece["y"], piece["scale"], piece["opacity"]) == (
            20, 10, 0.4, 0.7,
        )


def test_cut_silences_tightens_a_whole_track_and_leaves_music_alone(env):
    data = json.loads(env.read_text())
    data["tracks"][0]["clips"].append(
        {"kind": "video", "id": "c2", "media": "a", "source_out": "1s", "timeline_start": "auto"}
    )
    env.write_text(json.dumps(data, indent=2))

    result = box_for(env).call("cut_silences", {"track": "v1"})
    assert result["ok"], result
    assert [item["clip_id"] for item in result["cut"]["clips"]] == ["c1", "c2"]
    # c2 only reaches the first pause, so it tightens into itself rather than splitting
    assert [clip["id"] for clip in clips_of(env, "v1")] == ["c1", "c1s1", "c1s2", "c2"]
    assert clips_of(env, "v1")[3]["source_out"] == "0.200s"
    assert len(clips_of(env, "a1")) == 1


def test_sub_clip_ids_never_collide(env):
    data = json.loads(env.read_text())
    data["tracks"][0]["clips"][0]["id"] = "c1s1"
    env.write_text(json.dumps(data, indent=2))

    result = box_for(env).call("cut_silences", {"track": "v1", "clip_id": "c1s1"})
    assert result["ok"], result
    assert [clip["id"] for clip in clips_of(env, "v1")] == ["c1s1", "c1s1s1", "c1s1s2"]


def test_undo_restores_the_single_long_clip(env):
    box = box_for(env)
    assert box.call("cut_silences", {"track": "v1", "clip_id": "c1"})["ok"]
    assert box.call("undo", {})["ok"]

    clips = clips_of(env, "v1")
    assert len(clips) == 1
    assert (clips[0]["source_in"], clips[0]["source_out"]) == ("0s", "4s")
    assert (clips[0]["fade_in"], clips[0]["fade_out"]) == (0.3, 0.3)


def test_bounds_that_never_moved_keep_their_anchor(tmp_path):
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    path = tmp_path / "project.json"
    path.write_text(
        json.dumps(
            project_dict(
                [
                    {
                        "kind": "video",
                        "id": "c1",
                        "media": "a",
                        "source_in": "media.start",
                        "source_out": "media.end",
                    }
                ]
            ),
            indent=2,
        )
    )
    seed_index(tmp_path, [(300, 900)])

    result = box_for(path).call("cut_silences", {"track": "v1", "clip_id": "c1"})
    assert result["ok"], result
    assert [(clip["source_in"], clip["source_out"]) for clip in clips_of(path, "v1")] == [
        ("media.start", "0.200s"),
        ("1.000s", "media.end"),
    ]


def test_the_history_records_what_was_cut(env):
    result = box_for(env).call("cut_silences", {"track": "v1", "clip_id": "c1"})
    assert result["ok"], result
    record = read_log(env)[-1]
    assert record["op"] == "replace_clips"
    assert record["note"] == "cut 2.2 s of dead air from 1 clip on v1"


def test_nothing_long_enough_is_reported_not_written(env):
    result = box_for(env).call("cut_silences", {"track": "v1", "clip_id": "c1", "min_gap": 5})
    assert result["ok"]
    assert result["cut"]["clips"] == []
    assert "no indexed pause" in result["note"]
    assert len(clips_of(env, "v1")) == 1
    assert read_log(env) == []


def test_without_an_index_the_tool_says_so(tmp_path):
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    path = tmp_path / "project.json"
    path.write_text(
        json.dumps(project_dict([{"kind": "video", "id": "c1", "media": "a"}]), indent=2)
    )
    result = box_for(path).call("cut_silences", {"track": "v1", "clip_id": "c1"})
    assert not result["ok"]
    assert result["error"]["code"] == "INDEX_MISSING"
    assert "rein index" in result["error"]["hint"]


def test_bad_arguments(env):
    box = box_for(env)
    refusals = {
        "min_gap must be above zero": {"track": "v1", "min_gap": 0},
        "min_gap cannot be negative": {"track": "v1", "min_gap": -1},
        "pad cannot be negative": {"track": "v1", "pad": -0.1},
        "unknown track": {"track": "nope"},
        "unknown clip": {"track": "v1", "clip_id": "nope"},
    }
    for reason, args in refusals.items():
        result = box.call("cut_silences", args)
        assert not result["ok"], reason
        assert result["error"]["code"] in {"BAD_ARGS", "NO_TRACK", "NO_CLIP"}, reason


def test_a_clip_that_is_all_pause_disappears(env):
    data = json.loads(env.read_text())
    data["tracks"][0]["clips"].append(
        {
            "kind": "video",
            "id": "c2",
            "media": "a",
            "source_in": "3.5s",
            "source_out": "4s",
            "timeline_start": "auto",
        }
    )
    env.write_text(json.dumps(data, indent=2))

    result = box_for(env).call("cut_silences", {"track": "v1"})
    assert result["ok"], result
    by_id = {item["clip_id"]: item for item in result["cut"]["clips"]}
    assert by_id["c2"]["segments"] == 0
    assert by_id["c2"]["seconds_removed"] == 0.5
    assert [clip["id"] for clip in clips_of(env, "v1")] == ["c1", "c1s1", "c1s2"]


# -- the human command ------------------------------------------------------


@pytest.fixture
def cli(env, monkeypatch):
    """`rein tighten` with the fake probe, so no ffprobe is needed."""
    from rein import cli as cli_module

    monkeypatch.setattr(
        cli_module, "EditSession", lambda path, **kwargs: EditSession(path, probe_fn=fake_probe)
    )
    monkeypatch.setattr(
        cli_module,
        "ToolBox",
        lambda path, session, **kwargs: ToolBox(path, session, probe_fn=fake_probe),
    )
    return cli_module


def test_tighten_command_reports_the_cut_and_the_note(cli, env, capsys):
    assert cli.main(["tighten", str(env), "--track", "v1"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("c1: 3 segments left, cut 2.200s from")
    assert out[1] == "cut 2.2 s of dead air from 1 clip on v1"
    assert out[2] == "timeline: 4 clips, duration 1.800s"
    assert [clip["id"] for clip in clips_of(env, "v1")] == ["c1", "c1s1", "c1s2"]
    assert read_log(env)[-1]["note"] == "cut 2.2 s of dead air from 1 clip on v1"


def test_tighten_command_passes_its_thresholds(cli, env, capsys):
    assert cli.main(["tighten", str(env), "--track", "v1", "--min-gap", "0.7"]) == 0
    assert "nothing cut" in capsys.readouterr().out

    assert cli.main(["tighten", str(env), "--track", "v1", "--min-gap", "0.5", "--pad", "0"]) == 0
    assert "cut 1.2 s of dead air from 1 clip on v1" in capsys.readouterr().out


def test_tighten_command_undoes_as_one_edit(cli, env, capsys):
    cli.main(["tighten", str(env), "--track", "v1"])
    capsys.readouterr()
    assert cli.main(["undo", str(env)]) == 0
    out = capsys.readouterr().out
    assert "replace_clips (human) cut 2.2 s of dead air from 1 clip on v1" in out
    assert [(clip["source_in"], clip["source_out"]) for clip in clips_of(env, "v1")] == [
        ("0s", "4s")
    ]


def test_tighten_command_prints_a_refusal_and_fails(cli, env, capsys):
    assert cli.main(["tighten", str(env), "--track", "nope"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "NO_TRACK" in captured.err


# -- filler words -----------------------------------------------------------


def seed_words(base: Path, words: list[tuple[int, int, str]], media: str = "a") -> None:
    """Flag spoken words in the index the way the transcriber would."""
    from rein.indexer import normalize_word

    conn = connect(db_path(base))
    conn.executemany(
        "INSERT INTO words(media_id, idx, start_ms, end_ms, text, norm, is_filler) "
        "VALUES(?, ?, ?, ?, ?, ?, 1)",
        [
            (media, index, start, end, text, normalize_word(text))
            for index, (start, end, text) in enumerate(words)
        ],
    )
    conn.commit()
    conn.close()


def test_fillers_become_cuts_and_one_edit(env):
    seed_words(env.parent, [(500, 700, "uh"), (2000, 2300, "um")])
    result = box_for(env).call("cut_fillers", {"track": "v1"})
    assert result["ok"], result
    assert result["cut"]["seconds_removed"] == 0.5
    assert [(clip["id"], clip["source_in"], clip["source_out"]) for clip in clips_of(env, "v1")] == [
        ("c1", "0s", "0.500s"),
        ("c1s1", "0.700s", "2.000s"),
        ("c1s2", "2.300s", "4s"),
    ]
    assert result["timeline"]["duration"] == 3.5
    note = read_log(env)[-1]["note"]
    assert note == 'cut 0.5 s of filler words from 1 clip on v1 ("uh", "um")'


def test_a_filler_cut_says_which_words_went(env):
    seed_words(env.parent, [(500, 700, "uh"), (2000, 2300, "erm")])
    result = box_for(env).call("cut_fillers", {"track": "v1"})
    assert result["ok"], result
    assert sorted(result["cut"]["clips"][0]["words"]) == ["erm", "uh"]


def test_a_filler_word_is_cut_outwards_never_in_half(env):
    """Frame rounding must not leave a fragment of the word in the render.

    At 10 fps a word spanning 560-640 ms rounds to the same frame at both ends,
    so nearest-rounding either cuts nothing or leaves the onset audible.
    """
    seed_words(env.parent, [(560, 640, "uh")])
    result = box_for(env).call("cut_fillers", {"track": "v1"})
    assert result["ok"], result
    assert result["cut"]["seconds_removed"] == 0.2
    assert [(clip["source_in"], clip["source_out"]) for clip in clips_of(env, "v1")] == [
        ("0s", "0.500s"),
        ("0.700s", "4s"),
    ]


def test_the_note_names_the_word_rather_than_the_transcript_token(env):
    seed_words(env.parent, [(500, 700, "Um,")])
    result = box_for(env).call("cut_fillers", {"track": "v1"})
    assert result["ok"], result
    assert result["cut"]["clips"][0]["words"] == ["um"]
    assert read_log(env)[-1]["note"] == 'cut 0.2 s of filler words from 1 clip on v1 ("um")'


def test_a_pad_wider_than_word_timing_is_refused(env):
    seed_words(env.parent, [(500, 700, "uh")])
    result = box_for(env).call("cut_fillers", {"track": "v1", "pad": 0.5})
    assert not result["ok"]
    assert result["error"]["code"] == "BAD_ARGS"
    assert "50 ms" in result["error"]["hint"]


def test_no_flagged_fillers_is_reported_not_edited(env):
    result = box_for(env).call("cut_fillers", {"track": "v1"})
    assert result["ok"], result
    assert result["cut"]["clips"] == []
    assert "no filler word is flagged" in result["note"]
    assert read_log(env) == []


def test_pauses_then_fillers_are_two_undoable_edits(env):
    seed_words(env.parent, [(1000, 1200, "uh")])
    box = box_for(env)
    first = box.call("cut_silences", {"track": "v1"})
    assert first["ok"], first
    second = box.call("cut_fillers", {"track": "v1"})
    assert second["ok"], second

    notes = [record["note"] for record in read_log(env)]
    assert notes[0] == "cut 2.2 s of dead air from 1 clip on v1"
    assert notes[1].startswith("cut 0.2 s of filler words from ")
    assert notes[1].endswith('on v1 ("uh")')
    assert second["timeline"]["duration"] < first["timeline"]["duration"]

    box.call("undo")
    box.call("undo")
    assert [(clip["source_in"], clip["source_out"]) for clip in clips_of(env, "v1")] == [
        ("0s", "4s")
    ]


# -- the human command, both kinds ------------------------------------------


def test_tighten_command_cuts_fillers_with_what(cli, env, capsys):
    seed_words(env.parent, [(1000, 1200, "uh")])
    assert cli.main(["tighten", str(env), "--track", "v1", "--what", "fillers"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "c1: 2 segments left, cut 0.200s from [1.000-1.200s] words uh"
    assert out[1] == 'cut 0.2 s of filler words from 1 clip on v1 ("uh")'
    assert read_log(env)[-1]["op"] == "replace_clips"


def test_tighten_command_both_runs_pauses_then_fillers(cli, env, capsys):
    seed_words(env.parent, [(1000, 1200, "uh")])
    assert cli.main(["tighten", str(env), "--track", "v1", "--what", "both"]) == 0
    out = capsys.readouterr().out
    assert "cut 2.2 s of dead air from 1 clip on v1" in out
    assert 'cut 0.2 s of filler words from ' in out
    records = read_log(env)
    assert [record["note"].split(" s of ")[1].split(" from")[0] for record in records] == [
        "dead air",
        "filler words",
    ]

    assert cli.main(["undo", str(env)]) == 0
    assert cli.main(["undo", str(env)]) == 0
    assert [(clip["source_in"], clip["source_out"]) for clip in clips_of(env, "v1")] == [
        ("0s", "4s")
    ]


def test_tighten_command_refuses_a_clip_with_what_both(cli, env, capsys):
    seed_words(env.parent, [(1000, 1200, "uh")])
    assert cli.main(["tighten", str(env), "--track", "v1", "--clip", "c1", "--what", "both"]) == 1
    err = capsys.readouterr().err
    assert "BAD_ARGS" in err
    assert "--what both" in err
    assert read_log(env) == []


def test_tighten_command_names_the_fillers_it_looked_for(cli, env, capsys):
    assert cli.main(["tighten", str(env), "--track", "v1", "--what", "fillers"]) == 0
    assert "no filler word is flagged" in capsys.readouterr().out


def test_place_command_reports_position_and_canvas(cli, env, capsys):
    data = json.loads(env.read_text())
    data["tracks"].insert(
        1,
        {
            "id": "v2",
            "kind": "video",
            "clips": [
                {
                    "kind": "video", "id": "o1", "media": "a",
                    "source_out": "0.5s", "timeline_start": "0s",
                }
            ],
        },
    )
    env.write_text(json.dumps(data))

    assert (
        cli.main(
            [
                "place", str(env), "--track", "v2", "--clip", "o1",
                "--x", "24", "--y", "8", "--scale", "0.25", "--opacity", "0.5",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "o1: at 24,8  \u00b7  25% wide  \u00b7  50% opaque"
    assert out[1] == "canvas: 160x90"
    overlay = clips_of(env, "v2")[0]
    assert (overlay["x"], overlay["y"], overlay["scale"], overlay["opacity"]) == (
        24, 8, 0.25, 0.5,
    )


def test_place_command_refuses_the_bed(cli, env, capsys):
    assert cli.main(["place", str(env), "--track", "v1", "--clip", "c1", "--x", "10"]) == 1
    assert "LAYOUT_ON_BASE" in capsys.readouterr().err
