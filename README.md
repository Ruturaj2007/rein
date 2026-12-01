# rein

**An agent edits a video timeline; rein owns the timing.** You name what to cut —
a word, a shot, a beat — and rein applies it as frame-accurate, validated,
reversible edits, then renders the MP4 with FFmpeg.

![The editor: a 360p proxy of the cut, the timeline with a clip selected, and the inspector](docs/editor.png)

## Install

Python 3.11 or newer, and `ffmpeg`/`ffprobe` on `PATH`. macOS's own
`/usr/bin/python3` is 3.9, and its old pip fails this install with a misleading
"setup.py not found" — use a Homebrew or python.org interpreter:

```sh
pip install "rein-video[index]"
rein doctor              # each row is a tool, an optional piece, or a gap
rein demo                # synthetic clips, an edit and a render, no network
```

`[index]` brings faster-whisper, which `rein index` and captions need; everything
else works without it. One lane is deliberately not in the wheel: titles and lower
thirds render through a Remotion sidecar, a Node project inside the repository.
`rein graphic` records the clip and `rein render` then refuses with a hint — to
render it, clone the repo, run `npm install` in its `graphics/` folder and set
`REIN_GRAPHICS_DIR` to that folder (or install from the source).

**`rein-video` is not on PyPI yet** (and this repository is
private), so today line 1 is the built wheel — `python -m build && pip install
dist/*.whl` (append `[index]` for the extra's dependencies) — and it becomes
`pip install "rein-video[index]"` the day it publishes; [R9](docs/release-checklist.md)
proves the other two lines verbatim from that wheel.
Developing rein itself is a different path: clone, then `python3 -m venv .venv &&
.venv/bin/pip install -e ".[dev]"`.

## Cut something

`rein demo` above writes `rein-demo/project.json` and `rein-demo/out.mp4` —
synthetic clips, an edit and a render, in about a second. Your own files: the
first cut is laid end to end, one undoable import per file, and the render is
checked against the picture it wrote, not the exit code:

```sh
rein new film --media take-a.mp4 take-b.mp4 --size 1920x1080
rein render film/project.json -o film/cut.mp4
rein look film/project.json --file film/cut.mp4     # OK, or what is wrong
```

## Cut by name

`rein index` (about realtime) writes the transcript, shots, silences and beats.
Every name it writes is an anchor — `word:question two`, `shot:3`, `beat:12`,
`marker:drop+0.5s` — so an agent cuts by anchor and never by a timestamp it
guessed:

```sh
rein index film/project.json
rein preview film/project.json     # the editor on localhost, agent beside it
```

What it is not, and the limits: [`docs/not.md`](docs/not.md). Design: [`docs/design.md`](docs/design.md).
Worked edits: [`docs/quickstart.md`](docs/quickstart.md). Editor tour: [`docs/editor-tour.md`](docs/editor-tour.md).
Every refusal code and its fix: [`docs/troubleshooting.md`](docs/troubleshooting.md).
Format and ops: [`docs/protocol.md`](docs/protocol.md); an agent's contract: `rein manual`.
