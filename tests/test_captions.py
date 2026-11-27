from rein.captions import cues_from_sentences, to_srt, write_srt, write_vtt


def timeline():
    return {
        "tracks": [
            {
                "id": "v1",
                "kind": "video",
                "clips": [
                    {
                        "id": "c1",
                        "media": "interview",
                        "start": 2.0,
                        "end": 4.0,
                        "source_in": 1.0,
                        "source_out": 3.0,
                    }
                ],
            }
        ]
    }


def test_cues_map_source_time_into_timeline_time():
    sentences = {
        "interview": [
            {"start_s": 0.0, "end_s": 0.5, "text": "before the cut"},
            {"start_s": 0.8, "end_s": 1.6, "text": "clipped at the head"},
            {"start_s": 1.8, "end_s": 2.4, "text": "inside the clip"},
            {"start_s": 2.5, "end_s": 3.5, "text": "clipped at the tail"},
            {"start_s": 2.95, "end_s": 3.0, "text": "too short"},
        ]
    }
    cues = cues_from_sentences(timeline(), sentences)
    assert cues == [
        {"start": 2.0, "end": 2.6, "text": "clipped at the head"},
        {"start": 2.8, "end": 3.4, "text": "inside the clip"},
        {"start": 3.5, "end": 4.0, "text": "clipped at the tail"},
    ]


def test_audio_tracks_do_not_duplicate_cues():
    doc = timeline()
    doc["tracks"].append(
        {
            "id": "a1",
            "kind": "audio",
            "clips": [
                {
                    "id": "c1a",
                    "kind": "audio",
                    "media": "interview",
                    "start": 2.0,
                    "end": 4.0,
                    "source_in": 1.0,
                    "source_out": 3.0,
                }
            ],
        }
    )
    sentences = {"interview": [{"start_s": 1.8, "end_s": 2.4, "text": "inside the clip"}]}
    assert cues_from_sentences(doc, sentences) == [
        {"start": 2.8, "end": 3.4, "text": "inside the clip"}
    ]


def test_write_vtt_keeps_commas_in_caption_text(tmp_path):
    cues = [{"start": 1.0, "end": 2.0, "text": "hello, world\nyes, really"}]
    path = write_vtt(cues, tmp_path / "captions.vtt")
    assert path.read_text() == (
        "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.000\nhello, world\nyes, really\n"
    )


def test_srt_and_vtt_exports(tmp_path):
    cues = [
        {
            "start": 1.25,
            "end": 65.5,
            "text": "a caption with enough words to wrap onto a second display line",
        }
    ]
    srt = to_srt(cues)
    assert srt.startswith("1\n00:00:01,250 --> 00:01:05,500\n")

    wrapped = cues_from_sentences(timeline(), {
        "interview": [{"start_s": 1.0, "end_s": 2.0, "text": cues[0]["text"]}]
    })
    assert len(wrapped[0]["text"].splitlines()) == 2

    srt_path = write_srt(wrapped, tmp_path / "captions.srt")
    vtt_path = write_vtt(wrapped, tmp_path / "captions.vtt")
    assert srt_path.read_text().startswith("1\n00:00:02,000")
    assert vtt_path.read_text().startswith("WEBVTT\n\n1\n00:00:02.000")
