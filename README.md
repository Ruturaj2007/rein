# rein

A harness for LLM video editing. The LLM decides *what* to edit; rein owns *how* — deterministic timing, validated timelines, and frame-accurate rendering.

v1 scope: one video track, one music track, anchor-based timing, FFmpeg render. No LLM in the loop yet — this is the deterministic core a model will later drive through tools.

## Install

```
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Requires `ffmpeg` and `ffprobe` on PATH. Media paths in a project file are relative to the project file.

## Try it

```
.venv/bin/rein demo
```

Creates `rein-demo/` with synthetic assets, `project.json`, and `out.mp4`.

## Commands

```
rein validate <project.json>
rein inspect  <project.json>
rein render   <project.json> [-o out.mp4] [--proxy]
rein demo     [--dir rein-demo]
```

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

- index pipeline: transcript, shot list, loudness
- agent loop + MCP tool surface
- beat-grid edits for music-led formats
- procedural animation via Remotion
- proxy preview server
- macOS app shell
