# rein

A harness for LLM video editing. The LLM decides *what* to edit; rein owns *how* — deterministic timing, validated timelines, frame-accurate rendering, and a queryable map of the media.

v0.2 scope: one video track, one music track, anchor-based timing, FFmpeg render, and the index pipeline (transcript, sentences, silences, shots, chapters, frame cache) with six agent-facing query tools. No LLM in the loop yet — this is the deterministic core a model will drive next.

## Install

```
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Requires `ffmpeg` and `ffprobe` on PATH. Media paths in a project file are relative to the project file.

`rein index` downloads the whisper model on first use (`small.en`, about 460 MB) into the Hugging Face cache. Override with `REIN_WHISPER_MODEL` (for example `base` or `medium`). The eval-gate tests also need macOS `say`.

## Try it

```
.venv/bin/rein demo
```

Creates `rein-demo/` with synthetic assets, `project.json`, and `out.mp4`.

## Commands

```
rein validate <project.json>
rein inspect  <project.json>
rein index    <project.json> [--force] [--no-captions]
rein digest   <project.json>
rein render   <project.json> [-o out.mp4] [--proxy]
rein demo     [--dir rein-demo]
```

## Index

`rein index` builds `.rein/index.sqlite` next to the project: word-timestamped transcript, sentences, silences, shots, chapters, and a 2 fps JPEG frame cache. Unchanged media is skipped by sha256.

```
$ rein index project.json
a: probing
a: extracting audio
a: transcribing 1284.2s
a: detecting silences
a: detecting shots
a: caching frames
indexed a: 1284.2s  3421 words  31 shots  9 silences  6 chapters  2568 frames
index: .rein/index.sqlite  (94.2s)
```

`rein digest` prints the bounded overview an agent starts from. The query tools in `rein.tools` — `get_overview`, `search_transcript`, `get_context`, `get_shots`, `get_silences`, `view_frames` — are plain Python today and become the MCP surface next. Design, addresses, budgets, and the ten-check evaluation gate: [docs/index.md](docs/index.md).

A filmstrip assembled by `view_frames` around a scene cut in the test fixture:

![Filmstrip: five frames of one scene, then three of the next](docs/index-filmstrip.png)

## Project format

```json
{
  "name": "demo",
  "fps": 30,
  "width": 1920,
  "height": 1080,
  "media": [
    {"id": "a", "path": "assets/a.mp4", "kind": "video"},
    {"id": "track", "path": "assets/music.wav", "kind": "audio"}
  ],
  "markers": [{"name": "drop", "at": "12.5s"}],
  "tracks": [
    {
      "id": "v1", "kind": "video",
      "clips": [
        {"kind": "video", "id": "c1", "media": "a",
         "source_in": "media.start", "source_out": "2.5s",
         "timeline_start": "0s"}
      ]
    },
    {
      "id": "a1", "kind": "audio",
      "clips": [
        {"kind": "audio", "id": "music", "media": "track",
         "timeline_start": "0s", "gain_db": -18, "fade_in": 1, "fade_out": 1}
      ]
    }
  ]
}
```

### Anchors

| Form | Meaning |
|---|---|
| `"1.5s"`, `"1m30s"`, `"00:01:23.400"`, `"90f"` | absolute time |
| `"media.start"`, `"media.end"` | source media bounds |
| `"marker:drop"` | named marker |
| `"clip:c1.end"` | another clip's timeline position |
| `"auto"` | right after the previous clip on the track |
| `+0.5s`, `-2f`, `+100ms` suffix | offset |

All timeline math is integer frames at the project fps. Validator errors carry stable codes (`TRACK_OVERLAP`, `SOURCE_OUT_OF_BOUNDS`, ...) and hints so that an agent can self-correct later.

## Roadmap

- ~~index pipeline: transcript, shots, silences, chapters, frames~~ (v0.2)
- agent loop + MCP tool surface, op log, proxy preview server
- beat-grid edits for music-led formats
- procedural animation via Remotion
- macOS app shell
