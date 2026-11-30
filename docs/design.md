# rein

> This is the design document, and it used to be the README. For install, the
> quickstart and the command list, read [`../README.md`](../README.md); for the
> project file and the op grammar as a contract anyone can implement, read
> [`protocol.md`](protocol.md); for the interface direction,
> [`ux-mockup.html`](ux-mockup.html). Everything below is how it works and why.

A harness for LLM video editing. The LLM decides *what* to edit; rein owns *how* — deterministic timing, validated timelines, frame-accurate rendering, and an auditable edit history.

v0.3 turns the engine into an editor: an agent loop over the timeline, word- and shot-accurate cut points from the media index, an append-only op log with undo, a live localhost preview, and an MCP server so any MCP client can drive it. v0.4 makes the preview a shared editing surface: drag clips, trim edges, and edit fields in the page, with every human edit validated, attributed, logged, and undoable exactly like the agent's. v0.5 adds the rest of the editorial vocabulary — transcript captions, per-clip speed, a beat grid with `beat:` cut anchors, review notes the agent can read, and an agent you can run from the preview page and approve edit by edit. v0.6 is the mix: fades that dip to black inside a cut, and music that steps back on its own whenever somebody talks. v0.7 is the rough cut: dead air disappears as one undoable edit per track, and v0.8 finishes the job with the filler words the transcript already knows about. v0.9 makes the cut itself editable: cross-dissolves and wipes centred on a join, rendered from handle frames so the timeline keeps its length. v0.10 stacks layers: the first video track is the full-frame bed, every later one is an overlay you can place, resize and fade over it, composited in FFmpeg. v0.11 adds graphics as model state: titles and lower thirds are Remotion compositions with editable props, rendered once per content hash into transparent video and composited above every layer. v0.12 brings the editor out of the browser tab: a React app served by the same preview server, a live Remotion Player for graphic clips, and a Tauri macOS shell that owns the server lifecycle.

## Install

```
pip install rein-video
```

or from a checkout:

```
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Requires `ffmpeg` and `ffprobe` on PATH. Media paths in a project file are relative to the project file. Transcription is the `index` extra (`pip install "rein-video[index]"`): `rein index` needs it, edits, render and preview do not. `rein index` downloads a Whisper model (`small.en`, about 460 MB) on first use; override with `REIN_WHISPER_MODEL`. The eval-gate tests also need macOS `say`.

Procedural graphics need Node 18+ and a Chrome/Chromium install, and the sidecar's dependencies installed once:

```
cd graphics && npm install
```

Remotion renders the first appearance of each title or lower third; every later render of the same composition, props, duration, fps and canvas is served from the content-addressed cache. A project with no graphics clips needs neither Node nor Chrome.

The editor app is a React + Vite frontend in `app/`. The preview server serves its build at `/app/`, same origin as the API and the proxy video, so there is no CORS layer. The build is committed under `src/rein/app_dist/`; to rebuild after changing `app/src`:

```
cd app && npm install && npm run build
```

The macOS shell in `app/src-tauri` wraps that page in a Tauri window:

```
cd app && npm run tauri build     # Rein.app + DMG under app/src-tauri/target/release/bundle
```

Building the shell needs Rust (`rustup`), once. Launch the built app from Finder or with `open -a Rein`, then choose a `project.json` with **File → Open Project…** (⌘O). The shell spawns `rein preview <project> --port <port> --no-browser`, waits for the socket, and stops the server when the window closes; the project you opened and the CLI it used are remembered, so the next launch reopens it. To switch projects, press ⌘O again. On the first launch macOS asks whether Rein may access your files — the project usually lives in Documents — so choose Allow; the window shows an opening card until the server is ready.

The app finds the `rein` command through `REIN_BIN`, the chosen project's own virtualenv, the CLI it remembered last time, `PATH`, or your login shell; a project inside a checkout therefore keeps using that working tree. A Finder launch has a minimal `PATH`, so the shell adds `~/.local/bin`, `/opt/homebrew/bin` and `/usr/local/bin` for the server and its ffmpeg/node children. Server output goes to `~/Library/Application Support/com.rein.editor/server.log`. `REIN_PROJECT` still auto-opens a project when the executable is launched directly, and `REIN_PORT` overrides the port:

```
REIN_PROJECT=/path/to/project.json /Applications/Rein.app/Contents/MacOS/rein-app
```

`npm run tauri dev` opens the shell against a preview server you started yourself on port 8765.

For the agent, set a TokenHarbor key in the environment or in a gitignored `.env`:

```
TOKENHARBOR_API_KEY=thk_...
# optional
REIN_MODEL=deepseek-v4.1-flash
TOKENHARBOR_BASE_URL=https://tokenharbor.ai/v1
```

`.env.example` lists the same variables. The key is read from the environment or `.env` only; it is never written to the project or logged.

Design notes: [docs/harness.md](harness.md) covers the edit path, op log, agent loop, captions, speed, beats, preview and MCP; [docs/index.md](index.md) covers the media index.

## Try it

```
.venv/bin/rein demo                                  # synthetic assets + render
.venv/bin/rein index rein-demo/project.json          # transcript/shots/beats for the agent
.venv/bin/rein preview rein-demo/project.json        # live proxy, agent and notes
.venv/bin/rein preview rein-demo/project.json --app  # React editor with live graphic preview
.venv/bin/rein agent rein-demo/project.json "tighten the opener and end on the bars" --auto
.venv/bin/rein render rein-demo/project.json --captions -o captioned.mp4
```

## Commands

```
rein validate <project.json>
rein inspect  <project.json>
rein look     <project.json> [AT] [--file RENDER] [--source RENDER] [--columns N] [--rows N] [--json]
rein manual   [--json]
rein index    <project.json> [--force]
rein digest   <project.json>
rein agent    <project.json> <instruction...> [--auto] [--model M] [--max-steps N] [--render]
rein preview  <project.json> [--host H] [--port P] [--no-browser] [--app]
rein mcp      <project.json> [--read-only]
rein undo     <project.json>
rein log      <project.json> [-n N]
rein tighten  <project.json> --track v1 [--clip ID] [--what silences|fillers|both] [--min-gap 0.4] [--pad 0.1] [--filler-pad 0]
rein transition <project.json> --track v1 --clip ID --seconds 0.6 [--kind dissolve|wipe]
rein place   <project.json> --track v2 --clip ID [--x 960] [--y 540] [--scale 0.3] [--opacity 0.9]
rein graphic <project.json> --list | --composition title [--props JSON] [--at 0.5s] [--duration 3] [--fade-in S] [--fade-out S] [--x PX] [--y PX] [--scale F] [--opacity F]
rein graphic <project.json> --track graphics --clip ID [--composition C] [--props JSON] [--duration S]
rein render   <project.json> [-o out.mp4] [--proxy] [--captions]
rein captions <project.json> [-o cues.srt]
rein demo     [--dir rein-demo]
```

## Index

`rein index` builds `.rein/index.sqlite` next to the project: word-timestamped transcript, sentences, silences, shots, chapters, and a 2 fps JPEG frame cache. Unchanged media is skipped by sha256.

```
$ rein index project.json
a: probing
a: extracting audio
a: transcribing 1284.2s
a: detecting beats
a: detecting silences
a: detecting shots
a: caching frames
indexed a: 1284.2s  3421 words  31 shots  9 silences  6 chapters  2670 beats  2568 frames
index: .rein/index.sqlite  (94.2s)
```

`rein digest` prints the bounded overview an agent starts from. Design, addresses, budgets, and the evaluation gate: [docs/index.md](index.md).

A filmstrip assembled by `view_frames` around a scene cut in the test fixture:

![Filmstrip: five frames of one scene, then three of the next](index-filmstrip.png)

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
         "timeline_start": "0s", "speed": 1.0, "fade_out": 0.5}
      ]
    },
    {
      "id": "v2", "kind": "video",
      "clips": [
        {"kind": "video", "id": "inset", "media": "a",
         "source_in": "2s", "source_out": "3s", "timeline_start": "4s",
         "x": 1312, "y": 72, "scale": 0.25, "opacity": 0.9}
      ]
    },
    {
      "id": "graphics", "kind": "graphics",
      "clips": [
        {"kind": "graphic", "id": "title", "composition": "title",
         "props": {"text": "One take", "subtitle": "a deterministic edit"},
         "timeline_start": "0.5s", "duration": 2.4, "fade_in": 0.3, "fade_out": 0.4}
      ]
    },
    {
      "id": "a1", "kind": "audio",
      "clips": [
        {"kind": "audio", "id": "music", "media": "track",
         "timeline_start": "0s", "gain_db": -18, "fade_in": 1, "fade_out": 1,
         "duck_db": -12}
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
| `"beat:a:12.start"`, `"beat:a:12.end"` | a beat of the media's tempo grid (source only) |
| `"marker:drop"` | named marker |
| `"clip:c1.end"` | another clip's timeline position |
| `"auto"` | right after the previous clip on the track |
| `+0.5s`, `-2f`, `+100ms` suffix | offset |

Source anchors require `rein index` first. All timeline math is integer frames at the project fps. Validator errors carry stable codes (`TRACK_OVERLAP`, `SOURCE_OUT_OF_BOUNDS`, `ANCHOR_NO_INDEX`, ...) and hints so the agent can self-correct.

### Speed

Each clip takes `speed` from 0.25 to 8. Source bounds stay in media time and the timeline duration becomes `source duration / speed`, so `set_speed` never moves a cut point in the footage — only how long it occupies the timeline. Rendering uses `setpts` for video and chained `atempo` filters for audio (ffmpeg accepts 0.5–2.0 per filter, so 4x becomes two 2.0 stages). Caption cues are divided by the same factor, so a 2x clip's subtitles stay in sync.

### Fades

`fade_in` and `fade_out` are seconds, measured on the timeline, and both video and audio clips carry them:

```
$ rein agent project.json "dip to black between the two shots" --auto
[3] set_fade {"track":"v1","clip_id":"c1","fade_out":0.5} -> ok
[4] set_fade {"track":"v1","clip_id":"c2","fade_in":0.5} -> ok
```

A fade lives inside its own clip, so it never moves a cut or makes two clips overlap — the `TRACK_OVERLAP` invariant is untouched and a dip to black is two adjacent clips each ramping to their own edge. Video uses `fade=t=in/out`, audio the matching `afade` over the same span, and the validator refuses a fade that is longer than the clip (`FADE_TOO_LONG`, with the clip's own duration in the hint).

The inspector edits both fields, and the timeline draws the ramp on the clip bar, so a dip is visible before it is rendered.

### Transitions

A clip can declare a blend on its incoming cut: `transition_in` in seconds and `transition_kind` as `dissolve` or `wipe`. The cut must be exact — the incoming clip starts where the outgoing one ends — and both sides must have unused media to lend, because the blend is centred on the cut and takes half its length from each side:

```
$ rein transition project.json --track v1 --clip c2 --seconds 0.6 --kind dissolve
c2: dissolve 0.600s centred on the cut at 2.500s
timeline: 4.000s

$ rein render project.json -o dissolve.mp4
rendered dissolve.mp4
```

The render is still 4.000 s — exactly as long as the hard-cut version. The incoming clip starts 0.3 s early in its source, the outgoing clip plays 0.3 s past its out point, and `xfade` blends them across the join; their sound is joined with `acrossfade`. A frame-by-frame comparison of the two renders confines the difference to the 0.6 s around the cut — deepest exactly at 2.5 s, gone by 2.8 s — while the picture outside that window matches the hard cut.

The validator refuses a transition that cannot be drawn instead of quietly dropping the field: `TRANSITION_NOT_JOINED` (a gap, or a blend on the very first clip), `TRANSITION_TOO_LONG` (longer than either clip), `TRANSITION_TOO_SHORT` (under two frames), `TRANSITION_NO_HANDLE` (a clip trimmed flush to its media, with a hint naming which one), and `TRANSITION_FADE_CONFLICT` (a fade and a blend on the same edge). The inspector's Transition and Blend fields and the `set_transition` tool post the same validated op, and the timeline hatches both halves of the join so the blend is visible before it is rendered.

### Layers

The first video track is the full-frame bed. Every later video track is an overlay drawn over it in track order, for exactly the span of each clip it holds. A clip on an overlay track carries its own layout:

| Field | Meaning |
|---|---|
| `x`, `y` | top-left corner in canvas pixels; negative values are allowed, so a clip can hang off the edge |
| `scale` | the clip's width as a fraction of the canvas width (`1` is full width; max `4`) |
| `opacity` | `0` invisible to `1` solid; blends the overlay with the layers beneath |

```
$ rein place project.json --track v2 --clip inset --x 960 --y 72 --scale 0.25 --opacity 0.9
inset: at 960,72  ·  25% wide  ·  90% opaque
canvas: 1920x1080
```

The overlay is trimmed and speed-changed like any clip, fitted to its width (height follows the picture's aspect), given `opacity` as alpha, and stamped at `x,y`. Its audio is delayed to the same timeline position and mixed with the bed and the music, so a picture-in-picture with sound stays in sync and goes quiet with it. Fades on an overlay ramp alpha, so the layer appears out of and dissolves into the bed rather than darkening the picture. The bed and the mix are padded to the project duration, so an overlay that outlasts the bed still renders over black.

The validator keeps the layer model honest: `BASE_TRACK_EMPTY` (the first video track needs a clip), `LAYOUT_ON_BASE` (the full-frame bed has nothing to composite over), and `TRANSITION_ON_OVERLAY` (transitions join clips on the bed; overlays are stamped one by one, not blended with what came before). Clips on one track still may not overlap each other, while different layers may share any part of the timeline. The `set_layout` tool and the inspector's X/Y/Scale/Opacity fields post the same op, and `rein place` is its command line.

### Graphics

A title or lower third is not footage: it is a Remotion composition plus props, stored as a `graphic` clip on a `graphics` track. The project never names a file of pixels — the composition id and the props are the source, so the text stays editable after it has been rendered.

| Composition | Props |
|---|---|
| `title` | `text` (required, ≤120), `subtitle`, `accent` (`#rrggbb`) |
| `lower-third` | `name` (required, ≤80), `role`, `accent`, `side` (`left` or `right`) |

`rein graphic --list` prints the same table with defaults. Adding one creates the lane on first use and lays it above the picture:

```
$ rein graphic project.json --composition title --props '{"text": "One take", "subtitle": "a deterministic edit"}' --at 0.5s --duration 2.4 --fade-in 0.3
graphics/c1: title  0.500-2.900s (2.400s)  {"text": "One take", "subtitle": "a deterministic edit", "accent": "#e8c37a"}
canvas: 1920x1080
```

Props are validated and canonicalised before they enter the project: unknown keys and missing required text are refused with `GRAPHIC_PROP`, and an unknown composition is `UNKNOWN_COMPOSITION` with the built-in list in the hint. The first appearance of a given `(composition, props, duration, fps, canvas)` runs the sidecar once and writes a transparent VP9 WebM under `.rein/graphics/<sha256>.webm`; every later render of those pixels is a cache hit, and changing one word of text produces a new hash and re-renders only that clip. Remotion needs Node, Chrome and `npm install` once in `graphics/`; rendering a project without graphics never starts Node.

The FFmpeg pass decodes graphic inputs with `libvpx-vp9` — the native decoder would drop the alpha channel and paint every transparent pixel black — then scales, fades alpha rather than black, applies `opacity`, and stamps the clip over every video layer for exactly its timeline span. Graphics carry no audio, sit above all video overlays, and cannot be trimmed or speed-changed because they have no source range: `set_graphic` changes the composition, props or on-screen duration, `move_clip` moves it, `set_fade` ramps it, and `set_layout` gives it x/y/scale/opacity. A project may hold one graphics track (`UNSUPPORTED_LAYOUT` otherwise), and a graphic on a video track (or a video on the graphics lane) is `TRACK_KIND_MISMATCH`. Undoing the first graphic leaves the empty lane in place, because the lane is a track, not part of the clip.

In the preview, graphics lane clips carry a warm tint, their bar shows the composition and a property summary, and the inspector edits each composition prop as a labelled field (enum props become a picker), plus duration, fades and layout. Dragging a graphic body moves it; there are no trim handles, because there is nothing to trim.

### Ducking

A music bed declares how far it gives way, and the transcript says when:

```
$ rein agent project.json "the music bed fights the voice" --auto
[4] set_duck {"track":"a1","clip_id":"mus1","duck_db":-12,"duck_pad":0.25} -> ok

$ rein render project.json -o mixed.mp4
ducking: 1 speech windows from the transcript
rendered mixed.mp4
```

`duck_db` is the dB the bed gives up while someone talks; `duck_pad` is the seconds of breathing room around each span so the level never pumps between two words. The spans are not stored anywhere: they are the indexed sentences of the video clips, mapped through each clip's source bounds and speed, so a trim, a move or a 2x speed-up retimes the duck with no further edits. One `volume=...:enable='between(t,...)'` filter does the work, so the command still shows exactly where the music steps back. Ask for a duck before `rein index` and the tool refuses with `NO_SPEECH_TO_DUCK` rather than promising silence you will not get.

### Dead air

Indexed pauses are cuts waiting to happen. `rein tighten` — and the `cut_silences` tool the agent calls — drops every pause longer than `--min-gap` out of one clip or a whole track, keeping `--pad` seconds of breathing room on each side:

```
$ rein tighten project.json --track v1
c1: 10 segments left, cut 6.900s from [0.600-1.300s 1.800-2.500s ... 11.400-12.000s]
cut 6.9 s of dead air from 1 clip on v1
timeline: 11 clips, duration 5.100s
```

Each pause becomes a cut and each surviving span a sub-clip that carries the parent's media, speed and fades, with every fade clamped to the span it now lives in. A bound that never moved keeps its anchor, so `"media.start"` survives a tighten that only trims the tail; a clip whose whole span is pause simply disappears. Every splice sits inside a pause by construction — the default pad keeps a tenth of a second of that quiet on both sides — so a cut never lands in the middle of a word and needs no de-click ramp.

The whole thing is written as one `replace_clips` op — the track's clip list swapped in a single validated edit — so a tighten that turns one clip into ten is still one entry in the history and one `rein undo`:

```
$ rein log project.json -n 1
#9  2026-10-28T16:06:53+00:00  human  replace_clips cut 6.9 s of dead air from 1 clip on v1

$ rein undo project.json
undid #9 replace_clips (human) cut 6.9 s of dead air from 1 clip on v1
timeline: 2 clips, duration 12.000s
```

Records may carry a `note`: one line describing the edit in words. `rein log`, `rein undo` and the preview's History feed show it instead of an argument blob, and an undo notes what it undid.

Pauses come from the index, so without one the command refuses with `INDEX_MISSING` rather than quietly doing nothing — and when the index holds nothing long enough, it says so and writes no edit:

```
$ rein tighten project.json --track v1
nothing cut: no indexed pause of at least 0.4s falls inside track 'v1' — see `get_silences`, or lower min_gap
```

### Filler words

The other half of a rough cut is the "uh"s and "um"s, and the index already flags them: `rein index` marks each transcript word whose normalised form is a hesitation (`uh`, `um`, `er`, `ah`, `hmm`, and their spellings — ASR writes the same sound four ways), and `rein digest` counts them per media file. `--what fillers` cuts those spans instead of the pauses, and reports which words went, because a filler cut is an editorial claim rather than a mechanical one:

```
$ rein tighten project.json --track v1 --what both
nothing cut: no indexed pause of at least 0.4s falls inside track 'v1' — see `get_silences`, or lower min_gap
c1: 4 segments left, cut 1.000s from [0.600-1.000s 2.500-2.700s 5.300-5.700s] words ah um
cut 1 s of filler words from 1 clip on v1 ("ah", "um")
timeline: 5 clips, duration 7.100s

$ rein undo project.json
undid #1 replace_clips (human) cut 1 s of filler words from 1 clip on v1 ("ah", "um")
timeline: 2 clips, duration 8.100s
```

A filler span is rounded outwards to whole frames — down at the start, up at the end — because rounding to the nearest frame can leave a third of the word's onset in the render, and a half-heard "um" is worse than one frame of extra air. `--what both` runs the pauses pass then the fillers pass as two separate undoable edits; naming one `--clip` with `--what both` is refused, since the first pass rewrites that clip's id.

That run was a real one: `say`-narrated footage with three planted hesitations, tightened, rendered, and re-indexed. The render's index holds **0** filler words and the transcript reads `so the release is done honestly it just worked we shipped the whole project on friday`.

*Cut pauses* and *Cut fillers* in the preview toolbar do the same for the selected clip, or for the whole picture track when nothing is selected. History shows every record the log holds, including undos: an edit that has been rolled back is dimmed and struck through, its line ending in `reverted`, and the undo record beside it names what it reverts, so the log reads as a reviewable history rather than a list of live edits.

### Beats

`rein index` fits a tempo to every media file and stores the grid, which gives rhythm cut points the agent can name:

```
$ rein digest project.json | jq '.media[0] | {beats, bpm}'
{
  "beats": 2670,
  "bpm": 128.71
}

$ rein agent project.json "cut between the two shots on the beat" --auto
[3] trim_head {"track":"v1","clip_id":"c2","source_in":"beat:a:388.start", ...} -> ok
```

`get_beats` returns the grid with its tempo, beat length and confidence; `beat:a:388.start` resolves to that beat's frame. The preview draws the grid as hairline ticks inside each clip, so a rhythm cut is visible before it is rendered.

### Captions

`rein captions` writes SRT cues from the indexed sentences; `rein render --captions` muxes the same cues as a soft `mov_text` subtitle track, and VTT/JSON are one function away in `captions.py`. Cues are clipped to each clip's source range and remapped to timeline time, so a trimmed or sped-up clip still gets exactly the words it shows.

```
$ rein captions project.json
2 cues -> .rein/captions.srt
$ rein render project.json --captions -o captioned.mp4
captions: 2 cues -> .rein/captions.srt
```

## Editing loop

`rein agent` runs an OpenAI-compatible model (`deepseek-v4.1-flash` on TokenHarbor by default) against the timeline tools:

- **Read:** `get_timeline`, `get_digest`, `search_transcript`, `get_context`, `get_shots`, `get_silences`, `get_beats`, `get_comments`, `view_frames`, `list_compositions`
- **Edit:** `add_clip`, `trim_clip`, `trim_head`, `move_clip`, `remove_clip`, `set_speed`, `set_audio`, `set_fade`, `set_duck`, `set_transition`, `set_layout`, `add_graphic`, `set_graphic`, `cut_silences`, `cut_fillers`, `set_marker`, `remove_marker`, `add_comment`, `resolve_comment`, `undo`
- **Finish:** `finish`

The system prompt forbids invented timestamps and requires reading the material first. Cut points come from word, shot and beat addresses; the model proposes, rein resolves.

TokenHarbor's free tier works with a zero balance: `REIN_MODEL=deepseek-v4.1-flash:free` or `--model deepseek-v4.1-flash:free`.

Every edit is validated before `project.json` is touched. If an edit fails, nothing is written and the model gets the issue code and hint. With approval on (default in a terminal), each edit is shown before it applies: `y`es, `n`o, `a`ll, `q`uit. `--auto` applies everything; a non-interactive session must pass `--auto`.

```
$ rein agent edit/project.json "cut the pricing answer to its two best sentences"
[1] get_timeline {} -> ok
[2] search_transcript {"query": "pricing"} -> ok
[3] add_clip {"track":"v1","media":"interview","source_in":"word:interview:142.start","source_out":"word:interview:190.end","timeline_start":"0s"} -> ok
[4] finish {"summary":"..."} -> ok
```

## Edit history

`.rein/ops.jsonl` is an append-only log. Each record holds `seq`, timestamp, author (`agent`/`human`), the op, its arguments, its inverse, and — when the edit was big enough to need a sentence — a `note`:

```json
{"seq": 4, "ts": "...", "author": "agent", "op": "trim_clip",
 "args": {"track": "v1", "clip_id": "c1", "source_out": "1s"},
 "inverse": {"op": "trim_clip", "args": {"track": "v1", "clip_id": "c1",
             "source_in": "media.start", "source_out": "2.5s"}}}
```

```json
{"seq": 9, "ts": "...", "author": "human", "op": "replace_clips",
 "args": {"track": "v1", "clips": ["..."]},
 "inverse": {"op": "replace_clips", "args": {"track": "v1", "clips": ["..."]}},
 "note": "cut 6.9 s of dead air from 1 clip on v1"}
```

`rein undo` steps back: it applies the inverse of the newest edit that is still live and appends that as a new record naming the sequence it rolled back, so two undos in a row go two edits into the past instead of replaying the first one. Undo is itself an edit, so history stays linear and attributable. A note carries over as `undid <note>`, so the log reads as sentences rather than argument dumps. `rein log` shows recent edits. Review notes are not ops: `.rein/comments.json` is a separate, human-curated file, so resolving a note never appears in undo history.

## Looking at it

Validation is about the document. `rein look` is about the file.

```
rein look film/project.json                 # a contact sheet of the cut
rein look film/project.json 12.5s           # one moment, full width
rein look film/project.json --file out.mp4  # check the render against the project
rein look out.mp4                           # check a take before it is cut
rein look film/project.json --source out.mp4  # the sheet from the composited render
```

The sheet samples evenly spaced moments across the timeline and draws each one
from the base track's own media, captioning it with its timecode and clip id. It
does not composite: overlays and graphics exist only in the render, so the sheet
counts them per moment instead of pretending to show them, and `--source` points
the same sheet at a render when the composited picture is what you want to see.

The render check reads the file rather than the timeline, and is the only thing
in rein that does. One decode pass at 64x36 grey yields every frame's mean luma
and how much it changed from the one before, which is enough to report black
spans, white flashes, frozen stretches and a mostly-black film; `ffprobe` gives
the stream facts, and one `loudnorm` pass gives integrated loudness, true peak
and range. Against a project it also checks the three things that silently drift:
duration (a whole frame off is an error), frame rate, and a soundtrack that the
project has and the file does not.

Findings are `Issue`s with the same shape and the same stable codes the validator
uses, so `look` prints like `validate` and exits 1 when an error was found.

The reason this exists is that every QC bug this project has had was invisible to
the unit tests: the graphics lane failing *after* a successful encode, a render
written to the wrong directory, a stale `app_dist`. Those are artifact facts.
`look --file` is where they get caught, and it is the first thing to run before
telling anyone a render is done.

## Preview

`rein preview` serves a dashboard on `127.0.0.1:8765` (override with `--host/--port`). It shows the resolved timeline, markers, validation issues, recent edits, and a 360p proxy video. When `project.json` changes — from the agent, the CLI, or the page itself — the server re-renders in the background and the page swaps in the new cut.

The same server also serves the React editor at `/app/` (`--app` opens it directly). It is the focused editing surface: a proxy player with scrubbing, a ruler-aligned timeline with drag-to-move and edge trims, an inspector whose fields map one-to-one onto ops, and an Activity rail for the agent, review notes and the op history. Selecting a graphic clip renders that composition live in a Remotion `Player` inside the inspector, so prop edits preview before anything is rendered. Every action still posts to the same `/api/edit`, `/api/undo`, `/api/cut`, `/api/agent` and `/api/comment` routes, and a refused edit surfaces its issue code without touching the project. The classic dashboard stays at `/` for a one-file, no-build surface.

The page is also an editor. Click a clip (timeline or table) to open the inspector, drag a clip body to move it, drag an edge to trim it; use the inspector for exact in/out/start values, speed, audio gain, fade in/out, a transition on the incoming cut of a bed clip, X/Y/Scale/Opacity on an overlay clip, and, on a music clip, duck depth and padding. Selecting a graphic opens its composition props as labelled fields — enum props as a picker, colours as hex — together with duration, fades and layout; its bar carries a warm tint and a text summary, and dragging its body moves it without trim handles. Fade ramps, transition hatches and the shaded duck windows draw on the clip bars, and overlay and graphics lanes are tinted so layers read apart from the bed. There is a Remove button for the selected clip, *Cut pauses* and *Cut fillers* buttons that tighten the selected clip — or the whole picture track when nothing is selected — through `/api/cut`, and an Undo button for the last edit, disabled once everything in the log is undone. Edits post as JSON to `/api/edit`, `/api/cut` and `/api/undo` and go through the same validated `EditSession` as every other author, recorded as `human` in the op log. Refused edits leave the project untouched and surface the issue code and message in the page. History keeps every record, dimming and striking through the ones a later undo rolled back. The server only accepts same-origin JSON requests.

Two more panels live on the same surface:

- **Agent.** Type an instruction and press *Run agent*; the loop runs in a thread on the server and each proposed edit waits in the panel for `Apply`, `Decline` or `Apply all`. Decisions post to `/api/agent/decision`. The run is the same `AgentRun` the CLI uses, so its edits land in the op log authored `agent`.
- **Notes.** A review note is pinned to the current playhead and stored in `.rein/comments.json`. Notes are readable by the agent through `get_comments` and writable through `add_comment` / `resolve_comment`, so "fix what I flagged at 12s" works from either side. Resolving is a state change, not a delete — the note stays as history.

![Preview dashboard: proxy video, readiness badge, mini-timeline with beat ticks and a duck band, clip table, inspector with speed, gain and duck fields, agent and notes panels](preview.png)

## The workspace, and the front door in the app

`rein preview` used to mean "serve this project". It now means "serve a
workspace", and the workspace may have **no project open** — which is what makes a
start screen possible. `rein preview` with no argument serves the app at `/app/`
with nothing open; `rein preview <project>` opens that project directly (the Tauri
shell does this, because it also needs a project to find the CLI).

A `Workspace` owns three things that outlive a request:

- the optional open project (a `PreviewState`, built through a factory so
  `workspace.py` does not have to import the module that imports it),
- the recent projects, in `~/.rein/recent.json` — this is what the app's "Recent"
  list means, and it is a list of project *folders*, each stat'ed so the UI can
  say "moved or deleted" rather than silently dropping it,
- one background job. Indexing takes minutes; the request that starts it must not
  hang, so the job runs on a thread and keeps a bounded tail of progress lines
  that the ordinary `/api/state` poll carries. There is no second endpoint to
  poll and the page needs no streaming.

Routes, all of them same-origin guarded:

| route | what it does |
|---|---|
| `POST /api/project/new` | make the folder, then open it (no footage yet) |
| `POST /api/project/open` | open a project by path or by its folder |
| `POST /api/project/close` | back to the start screen |
| `POST /api/import` | multipart, streamed to disk, then imported |
| `POST /api/index` | start the indexing job |
| `POST /api/first-cut` | re-lay everything end to end, one edit |

Every route that needs a project asks for one first, so a request that arrives
before anything is open gets a 409 naming the reason instead of an exception.

**Uploads.** A browser cannot hand the server a path: both the drop zone and the
file picker produce a `File` the page has to send. So the body *is* the files, and
`upload.py` streams multipart straight into `assets/` — a video is never held in
memory. Parts whose filename is not media are read and discarded rather than
written, so a screenshot in a drop does not land in the project. What is left is
then registered through `create.add_files(copy_files=False)`, which is the same
atomic import the CLI uses (the files are already where they belong, so nothing is
copied twice), and a file the harness refuses is deleted again: no orphan in
`assets/`.

**The app's three surfaces.** With no project the app is the start screen; with a
project it is the import step (nothing placed yet) or the editor. The surface is
derived rather than remembered — `view ?? (hasClips ? "edit" : "import")` — except
that a create or an open deliberately pins the surface it wants, and the path
change that follows must not overrule it. Chasing that down is what `keepView` in
`App.tsx` is for: without it, creating a project and then dropping footage jumps
you into the editor before you can read the import report.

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

`--read-only` hides the edit tools. MCP edits are authored `agent` and go through validation and the op log exactly like the built-in loop. A configured client and a runnable example: [`mcp.md`](mcp.md).

## Generated files

Everything under `.rein/` is gitignored; the directory is disposable except `ops.jsonl` and `comments.json`, which are the only record of how the edit was made.

```
.rein/index.sqlite     transcript, shots, silences, chapters, beats, FTS
.rein/frames/          2 fps JPEG cache per media
.rein/ops.jsonl        append-only edit history
.rein/comments.json    review notes, shared with the agent
.rein/captions.srt     cues from the last `rein captions` / `render --captions`
.rein/graphics/        content-addressed transparent WebM per graphic composition
.rein/preview/         proxy render + poster
```

## Creating a project

Until this was added there was no way to make a project or put a file in one: the
schema could describe media, `add_clip` expected a media id that already existed,
and the only project that came into being was `rein demo`'s synthetic one. A human
hand-wrote `project.json`; an agent could not ingest anything either.

`rein new`, `rein add` and `rein first-cut` are the front door. Two speeds, on
purpose:

- **Creation writes the project file directly.** There is no history before the
  project exists, so the scaffold is the initial state and `ops.jsonl` starts
  empty. Undo of a brand-new project is deleting its folder. The first cut that
  `rein new --media` lays is part of that scaffold, which is why `rein undo`
  on a fresh project says there is nothing to undo.
- **Everything after creation goes through ops**, so importing footage later is
  logged, attributed and reversible exactly like an agent's edit.

Footage is copied into the project's `assets/` folder unless `--reference` says
otherwise, so a project is a folder you can move, hand to someone, or commit
without depending on where the camera put the files. Imports are planned against a
scratch copy before anything is written: a file that would be refused costs
nothing at all — no stray copy in `assets/`, no half-applied edit.

Media ids and clip ids are separate namespaces, so a clip may share the name of the
file it came from (`take-a`), and the lanes a first cut rewrites give their clip
ids back.

One wart worth naming: undoing an import removes the media entry and its clip, but
leaves the copied file in `assets/`. An edit that deletes a file is not a timeline
edit, so the copy stays until something else decides what to do with it. A
`rein prune` (find assets no media entry points at, and offer to remove them) is
the honest fix, and it is not written yet.

## Batches

Single ops validate after every change, which means a project state that is only
valid once a *set* of edits has landed cannot be reached one op at a time:
importing the first file into an empty project, or laying a first cut, would be
refused at the intermediate step.

`batch` is the same guarantee applied to the final state. `EditSession.apply_many`
wraps a plan in one `batch` op, the copy is validated once, and the whole plan is
one log record and one undo. The forward steps are in the record in the order they
ran; the inverse is the inverses in reverse order, like rewinding a tape. A batch
cannot contain a batch.

The related rule change: `NO_VIDEO_CLIPS` is a warning, not an error. Media
imported with nothing placed yet is a normal working state, and undo has to be able
to walk back to an empty timeline. What needs protecting is the render, so
`build_command` refuses a timeline with no video track or no clips on the bed, and
the preview reports an empty project as `idle` rather than `rendering` forever.

## Roadmap

- [x] v1 — timeline schema, resolver, validator, FFmpeg renderer, CLI
- [x] v0.2 — media index: transcript, shots, silences, chapters, filmstrips
- [x] v0.3 — source anchors, op log + undo, agent loop, live preview, MCP
- [x] v0.4 — shared editing surface: human edits in the preview, change attribution
- [x] v0.5 — captions, per-clip speed, beat grid with `beat:` anchors, review notes, agent runs from the preview
- [x] v0.6 — clip fades (dip to black), music ducking driven by the transcript
- [x] v0.7 — dead-air tightening: `cut_silences` / `rein tighten`, one undoable `replace_clips` per track, edits described in words in the op log
- [x] v0.8 — filler words: `cut_fillers`, `--what both`, honest word-level reports, undo that steps back through history, History that shows reverted edits
- [x] v0.9 — transitions: cross-dissolves and wipes centred on a join, handle validation, `set_transition` in the tools, CLI, inspector and overlay
- [x] v0.10 — layers: stacked video tracks, per-clip x/y/scale/opacity, FFmpeg overlay compositing, overlay audio in the mix, `set_layout` / `rein place`
- [x] v0.11 — graphics: Remotion compositions as editable model state, transparent WebM cache, `add_graphic` / `set_graphic` / `rein graphic`, prop-aware inspector
- [x] v0.12 — app shell: React editor served same-origin at `/app/`, live Remotion Player in the inspector, Tauri macOS window with managed preview server
- [x] v0.13 — the front door: `rein new` / `rein add` / `rein first-cut`, `rein doctor`, `add_media` / `add_track` / `batch` ops, imports that are one atomic edit per file, and in the app a start screen, an import step with drag-and-drop and one-click indexing
- [x] v0.14 — looking: `rein look` (a contact sheet of the cut, one moment, and a render check that reports black spans, white flashes, frozen stretches, drift and loudness) and `rein manual`, the one file an agent reads

Known gaps: at most one audio (music) track, overlays are rectangle-in-rectangle pictures with no masks, corner radii or blend modes, and layout values are static per clip rather than animated over time; graphics ship with two compositions (`title`, `lower-third`), one graphics lane, and props that are static per clip — motion lives inside the Remotion component, not in the EDL — while the first render of each distinct graphic needs Node and Chrome; index quality on messy real-world audio is only tested on synthetic speech; captions are burned as a soft subtitle track rather than styled overlays, because the local ffmpeg has no libass; beat detection is tuned on synthetic clicks and music, and a speech-only file yields a weak grid (check `strength` before cutting on it); ducking is a hard knee on sentence spans — no sidechain look-ahead, no release curve, and a project with no indexed voice has nothing to duck under; transitions are two-way dissolves and wipes only, need unused frames on both sides of the cut, and cannot blend a clip trimmed flush to its media; tightening leaves a jump cut at every splice — which is what a tighten is for, and a smooth one needs a transition set afterwards — and a filler cut trusts word timings that are only accurate to about 50 ms, so an unusually long "um" can lose a frame of the next word; the agent loop is verified live against TokenHarbor's free `deepseek-v4.1-flash:free` tier on short narrated fixtures, not yet on long real footage; the app previews a composition in isolation in the inspector rather than compositing the full timeline in the browser — the proxy MP4 remains the truth for the cut — and the Tauri bundle is unsigned, so a downloaded build needs the usual macOS right-click-open, while changing `app/src` means rebuilding `src/rein/app_dist`.
