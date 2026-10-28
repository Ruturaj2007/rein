# rein

A harness for LLM video editing. The LLM decides *what* to edit; rein owns *how* — deterministic timing, validated timelines, frame-accurate rendering, and an auditable edit history.

v0.3 turns the engine into an editor: an agent loop over the timeline, word- and shot-accurate cut points from the media index, an append-only op log with undo, a live localhost preview, and an MCP server so any MCP client can drive it.

## Install

```
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Requires `ffmpeg` and `ffprobe` on PATH. Media paths in a project file are relative to the project file. `rein index` downloads a Whisper model (`small.en`, about 460 MB) on first use; override with `REIN_WHISPER_MODEL`. The eval-gate tests also need macOS `say`.

For the agent, set a TokenHarbor key in the environment or in a gitignored `.env`:

```
TOKENHARBOR_API_KEY=thk_...
# optional
REIN_MODEL=deepseek-v4.1-flash
TOKENHARBOR_BASE_URL=https://tokenharbor.ai/v1
```

`.env.example` lists the same variables. The key is read from the environment or `.env` only; it is never written to the project or logged.

Design notes: [docs/harness.md](docs/harness.md) covers the edit path, op log, agent loop, preview, and MCP; [docs/index.md](docs/index.md) covers the media index.

## Try it

```
.venv/bin/rein demo                                  # synthetic assets + render
.venv/bin/rein index rein-demo/project.json          # transcript/shots for the agent
.venv/bin/rein preview rein-demo/project.json        # live proxy preview
.venv/bin/rein agent rein-demo/project.json "tighten the opener and end on the bars" --auto
```

## Commands

```
rein validate <project.json>
rein inspect  <project.json>
rein index    <project.json> [--force] [--no-captions]
rein digest   <project.json>
rein agent    <project.json> <instruction...> [--auto] [--model M] [--max-steps N] [--render]
rein preview  <project.json> [--host H] [--port P] [--no-browser]
rein mcp      <project.json> [--read-only]
rein undo     <project.json>
rein log      <project.json> [-n N]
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

`rein digest` prints the bounded overview an agent starts from. Design, addresses, budgets, and the evaluation gate: [docs/index.md](docs/index.md).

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
| `"word:a:342.start"`, `"word:a:342.end"` | a word's bounds in indexed media (source only) |
| `"shot:a:12.start"`, `"shot:a:12.end"` | a shot's bounds in indexed media (source only) |
| `"marker:drop"` | named marker |
| `"clip:c1.end"` | another clip's timeline position |
| `"auto"` | right after the previous clip on the track |
| `+0.5s`, `-2f`, `+100ms` suffix | offset |

Source anchors require `rein index` first. All timeline math is integer frames at the project fps. Validator errors carry stable codes (`TRACK_OVERLAP`, `SOURCE_OUT_OF_BOUNDS`, `ANCHOR_NO_INDEX`, ...) and hints so the agent can self-correct.

## Editing loop

`rein agent` runs an OpenAI-compatible model (`deepseek-v4.1-flash` on TokenHarbor by default) against the timeline tools:

- **Read:** `get_timeline`, `get_digest`, `search_transcript`, `get_context`, `get_shots`, `get_silences`, `view_frames`
- **Edit:** `add_clip`, `trim_clip`, `move_clip`, `remove_clip`, `set_audio`, `set_marker`, `remove_marker`, `undo`
- **Finish:** `finish`

The system prompt forbids invented timestamps and requires reading the material first. Cut points come from word and shot addresses; the model proposes, rein resolves.

Every edit is validated before `project.json` is touched. If an edit fails, nothing is written and the model gets the issue code and hint. With approval on (default in a terminal), each edit is shown before it applies: `y`es, `n`o, `a`ll, `q`uit. `--auto` applies everything; a non-interactive session must pass `--auto`.

```
$ rein agent edit/project.json "cut the pricing answer to its two best sentences"
[1] get_timeline {} -> ok
[2] search_transcript {"query": "pricing"} -> ok
[3] add_clip {"track":"v1","media":"interview","source_in":"word:interview:142.start","source_out":"word:interview:190.end","timeline_start":"0s"} -> ok
[4] finish {"summary":"..."} -> ok
```

## Edit history

`.rein/ops.jsonl` is an append-only log. Each record holds `seq`, timestamp, author (`agent`/`human`), the op, its arguments, and its inverse:

```json
{"seq": 4, "ts": "...", "author": "agent", "op": "trim_clip",
 "args": {"track": "v1", "clip_id": "c1", "source_out": "1s"},
 "inverse": {"op": "trim_clip", "args": {"track": "v1", "clip_id": "c1",
             "source_in": "media.start", "source_out": "2.5s"}}}
```

`rein undo` applies the last record's inverse and appends that as a new record — undo is itself an edit, so history stays linear and attributable. `rein log` shows recent edits.

## Preview

`rein preview` serves a read-only dashboard on `127.0.0.1:8765` (override with `--host/--port`). It shows the resolved timeline, markers, validation issues, recent edits, and a 360p proxy video. When `project.json` changes — from the agent, the CLI, or you — the server re-renders in the background and the page swaps in the new cut. The preview is a viewer in v0.3; direct editing from the page is the next step.

![Preview dashboard: proxy video, readiness badge, timeline table, markers, and recent edits](docs/preview.png)

## MCP

`rein mcp <project.json>` exposes the same tools over MCP stdio (minimal JSON-RPC, no SDK). Example client config:

```json
{
  "mcpServers": {
    "rein": {
      "command": "/absolute/path/to/.venv/bin/rein",
      "args": ["mcp", "/absolute/path/to/project.json"]
    }
  }
}
```

`--read-only` hides the edit tools. MCP edits are authored `agent` and go through validation and the op log exactly like the built-in loop.

## Generated files

```
.rein/index.sqlite     transcript, shots, silences, chapters, FTS (gitignored)
.rein/ops.jsonl        append-only edit history
.rein/preview/         proxy render + poster
```

## Roadmap

- [x] v1 — timeline schema, resolver, validator, FFmpeg renderer, CLI
- [x] v0.2 — media index: transcript, shots, silences, chapters, filmstrips
- [x] v0.3 — source anchors, op log + undo, agent loop, live preview, MCP
- [ ] v0.4 — shared editing surface: human edits in the preview, change attribution, comments
- [ ] beat grid + beat-synced cuts; Remotion composition layer for procedural animation
- [ ] captions, speed changes, transitions, multi-track video
- [ ] macOS app shell (Tauri + React embedding Remotion Player)

Known gaps: v0.3 supports one video track and one music track; the preview does not edit; index quality on messy real-world audio is only tested on synthetic speech so far; the agent loop has been verified against a scripted client, not yet a live model call from this repo.
