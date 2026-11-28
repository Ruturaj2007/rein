# rein

**A harness for LLM video editing.** The model decides *what* to edit; rein owns
*how* — deterministic timing, validated timelines, frame-accurate rendering, and
an edit history you can audit and step back through.

Most agent video tools generate pixels and hope. rein edits a timeline: the agent
proposes named, validated operations, every one carries its exact inverse and an
author, and undo is an edit like any other. A human and an agent drive the same
ops through the same validation, so nothing is ever silently lost.

![The start screen: a new project, the projects you had open last, and a folder to open](docs/start-screen.png)

![The editor: a 360p proxy, the timeline with a clip selected, and the inspector](docs/editor.png)

Both are screenshots of the running app, not renders.

```sh
pip install "rein-video[index]"   # the command is still `rein`; [index] adds transcription

rein new my-film --media take-a.mp4 take-b.mp4 music.wav
rein index my-film/project.json
rein preview my-film/project.json --app
```

Or take one file with no Python on the machine at all — no interpreter, no pip,
no virtualenv:

```sh
./scripts/build-launcher.sh     # -> dist/rein, ~31 MB, carries its own CPython
dist/rein --version             # first run unpacks a runtime, ~1.6 s; then 0.18 s
```

The launcher is Rust (`launcher/`); it unpacks the bundled runtime into
`~/Library/Caches/rein/<version>/runtime` on first use and execs it after that.

Or start in the app and never touch the command line:

```sh
rein preview                    # no project: the app opens on the start screen
```

Drop footage, get a first cut with the music under it, then argue with it — by
hand in the editor, or by asking:

```sh
rein agent my-film/project.json "tighten the opener, drop a lower third on the
introduction, and duck the music whenever she talks"
```

## Why it is built this way

- **Deterministic.** All timeline maths happens in integer frames at the project's
  fps. Seconds exist only at the edges, where a human types them.
- **The model selects, the harness computes.** Tool arguments are *anchors* —
  `word:…`, `shot:…`, `beat:…`, `marker:drop+0.5s` — names from the media index,
  never a timestamp the model invented. It never sees a pixel and never guesses a
  cut point.
- **Validate before write.** Every edit is applied to a copy, schema-checked and
  fully validated. If anything refuses, `project.json` is untouched.
- **The log is the history.** `project.json` is current state; `.rein/ops.jsonl` is
  append-only. Each record carries the forward op, its exact inverse, the author
  and a sequence number. Undo applies the inverse and appends *that* as a new
  record, so history stays linear and attributable.
- **The index is a map, not a dump.** No tool returns a whole transcript or shot
  list. Anchors are addressable, answers are bounded, and a reference the
  validator cannot find is refused.

`docs/design.md` has the full design; `docs/protocol.md` is the project file, the
op grammar and the log as a contract; `docs/index.md` has the index schema.

## Install

```sh
pip install rein-video
rein preview                    # the editor: start screen, import, timeline
```

`rein index` — and with it transcript anchors, captions, `tighten` and the
digest's transcript search — needs the transcription extra:

```sh
pip install "rein-video[index]"
```

Everything else (projects, imports, cuts, edits, render, preview, the editor)
works without it, and `rein index` on a base install fails with that exact
command rather than an ImportError.

On macOS there is also an app: `Rein_<version>_<arch>.app.zip` (or the `.dmg`)
on the [releases page](https://github.com/Ruturaj2007/rein/releases). It is a
window around the same local server, so `pip install rein-video` first; it is
unsigned, so the first launch is right-click → Open. `REIN_BIN`, a project's own
`.venv`, or `PATH` decides which `rein` it runs.

or from source:

```sh
git clone https://github.com/Ruturaj2007/rein && cd rein
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

You need `ffmpeg` and `ffprobe` on `PATH`. Then ask what else this machine has:

```sh
rein doctor
```

`rein index` downloads a Whisper model on first use (about 460 MB; override with
`REIN_WHISPER_MODEL`). Procedural titles and lower thirds need Node 18+ and
Chrome, plus `cd graphics && npm install` once. A project with no graphics clips
needs neither.

The graphics lane is a Node project of its own, so **a `pip install` has no
sidecar** and `rein doctor` says so. To use titles from a wheel install, clone the
repository, run `npm install` in its `graphics/` folder, and point
`REIN_GRAPHICS_DIR` at it. Everything else — projects, import, cuts, the timeline,
the index, the render, the editor — is in the wheel.

## A project is a folder

```sh
my-film/
  project.json      # fps, canvas, media, and the tracks of clips
  assets/           # footage, copied in by `rein add` unless you pass --reference
  .rein/            # ops.jsonl, index.sqlite, frames, preview, graphics cache
```

`rein new` copies footage into `assets/`, so a project is a folder you can move or
hand to someone. Paths in `project.json` are relative to it.

## Commands

| | |
|---|---|
| `rein new DIR` | create a project, with footage if you have it (`--media`, `--fps`, `--size`) |
| `rein add PROJECT FILES…` | bring footage in: one atomic, undoable edit per file |
| `rein first-cut PROJECT` | lay everything imported end to end on the bed, audio underneath |
| `rein doctor` | what this machine has, and what each missing piece is for |
| `rein validate` / `inspect` | problems, and the resolved timeline in frames |
| `rein look PROJECT` | a contact sheet of the cut; `--file out.mp4` checks the render instead |
| `rein index PROJECT` | transcript, sentences, silences, shots, chapters, beats, frames |
| `rein digest PROJECT` | the bounded overview an agent starts from |
| `rein preview [PROJECT]` | the editor on localhost: a project, or the start screen (`--app` forces the React one) |
| `rein agent PROJECT "…"` | edit the timeline in plain language (`--auto`, `--render`) |
| `rein mcp PROJECT` | serve the timeline tools over MCP stdio (`--read-only`) |
| `rein tighten PROJECT --track v1` | cut indexed pauses (`--what silences\|fillers\|both`) |
| `rein transition` / `place` / `graphic` | dissolves and wipes, overlays, titles |
| `rein render PROJECT` | the MP4 (`--proxy` for 360p, `--captions`) |
| `rein captions PROJECT` | the transcript as SRT |
| `rein undo` / `log` | step back one edit; read the history |
| `rein manual` | the manual an agent reads: verbs, ops, anchors, what a refusal means |
| `rein demo` | synthetic footage, a project and a render, for a first look |

## For agents

`rein manual` prints the whole contract an agent needs in one file — the verbs,
the ops, the anchor grammar and what each refusal code means — so a coding agent
that can run a command can drive a project without reading the source.

`rein mcp <project>` serves the timeline over MCP stdio: read tools (timeline,
digest, transcript search, shots, silences, beats, frames, compositions, notes)
and edit tools (`add_clip`, `trim_clip`, `move_clip`, `set_speed`, `set_fade`,
`set_transition`, `set_layout`, `set_duck`, `add_graphic`, `cut_silences`,
`cut_fillers`, `add_comment`, `set_marker`, `undo`). Every edit tool takes anchors,
and every edit is validated, attributed and reversible.

For the built-in loop, point it at any OpenAI-compatible provider:

```sh
REIN_API_KEY=…                   # read from the environment or a gitignored .env
REIN_BASE_URL=https://api.openai.com/v1
REIN_MODEL=gpt-4o-mini
```

Without `REIN_BASE_URL` it uses TokenHarbor (`https://tokenharbor.ai/v1`) with
`deepseek-v4.1-flash`. `TOKENHARBOR_API_KEY` and `TOKENHARBOR_BASE_URL` still
work as aliases of the two `REIN_*` values, and `rein agent --base-url` overrides
the URL for one run.

## The editor

`rein preview` with no project opens the **start screen**: make a project (name,
folder, canvas, frame rate), reopen one of the projects you had open last, or type
a folder path. A new project goes straight to the **import step** — drag footage
onto the page and it is uploaded into `assets/`, added to the timeline as one
undoable edit per file, with a report of what landed and what was skipped, and a
button to index it (transcript, shots, silences, beats) with the progress lines
as they arrive.

`rein preview <project>` skips all of that and opens that project's editor
directly — which is what the Tauri shell does. Either way the editor renders a
360p proxy of the current cut and serves the surface beside it: drag clips, trim
edges, edit fields, read the notes, run the agent and approve it edit by edit —
every human edit goes through the same ops, validation and log as the agent's.
The React app at `/app/` also has a Tauri macOS shell (`app/src-tauri`, built
with `npm run tauri build`).

`docs/ux-mockup.html` is the interface direction: a start screen with recent
projects, import with index progress, edits proposed on the timeline at the frame
they touch, an op-log view, and a command palette generated from the tool schemas.

## What it does not do yet

At most one audio track and one graphics lane; overlays are rectangles with no
masks, corner radii or blend modes, and layout values are static per clip; two
built-in compositions; captions are a soft subtitle track rather than styled
overlays, because the local ffmpeg has no libass; ducking is a hard knee on
sentence spans with no release curve; transitions need unused handle frames on
both sides of the cut; a tighten or a filler cut leaves a jump cut at every
splice; word timings are only accurate to about 50 ms; beat detection is tuned on
music and yields a weak grid on speech only; index quality on messy real-world
audio is untested; stills are not supported; the Tauri bundle is unsigned.
`docs/design.md` has the full list, with reasons.

## Licence and contributing

MIT — see [`LICENSE`](LICENSE). Issues and pull requests are welcome; read
[`CONTRIBUTING.md`](CONTRIBUTING.md) first, and [`CHANGELOG.md`](CHANGELOG.md) for
what changed when. Found something exploitable? [`SECURITY.md`](SECURITY.md) says
where to send it.
