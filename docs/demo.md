# The sixty-second demo

`scripts/demo-capture.sh` screen-records the served editor making a real cut:
three synthetic 20-second takes, five edits, one refused edit, one undo, the op
log, then the render it produced played back. Every beat posts through the same
HTTP API the React app uses and asserts what landed in `project.json` before the
recording moves on — so a re-shoot after a regression fails inside the script
instead of shipping a video of last month's behaviour.

Nothing in it calls a model. The footage is `ffmpeg lavfi`, the edits are posted
directly, and there is no API key or transcription involved. That is deliberate:
the capture has to be reproducible on any machine with `ffmpeg`, `agent-browser`
and the checkout's `.venv`, and the sentence it illustrates — *every edit
refused, attributed or reversed* — is a property of the harness the model sits
on, not of the model.

A video without numbers is marketing, so this page carries the measurements:
the capture's own, and the long-footage report run against the same project.

## Artefacts

Measured 2026-11-30 with `ffprobe` on the files the 2026-11-29 run left behind.

| file | measured |
|---|---|
| `~/.cache/rein-demo/demo.mp4` | the capture: **1600x900, 30/1 fps, 2014 frames, 67.133s**, 17,951,216 B, h264 + aac, mix **−32.1 LUFS** |
| `~/.cache/rein-demo/contact-sheet.png` | twelve moments, **1950x988**, fixed 4x3 grid, timestamped |
| `~/.cache/rein-demo/film/out.mp4` | the cut the demo renders: **960x540, 30 fps, 1740 frames, 58.000s**, h264/aac, **−21.8 LUFS**, true peak −15.4 dBTP |
| `~/.cache/rein-demo/film/.rein/ops.jsonl` | 6 records: 5 landed edits, the 6th reverses one of them |

![twelve moments from the capture](demo-contact-sheet.jpg)

`docs/demo-contact-sheet.jpg` is a 1400px copy of the sheet (155,559 B) so the
page has a picture; the full-size PNG stays in the cache.

The capture is **not committed**: at 17.9 MB it would outweigh the source. Run
the script to get it. `docs/demo.mp4` is a different artefact — the 5.0s
640x360 clip `rein demo` writes — and stays where it is.

## What the sixty seconds show

| # | on screen | what the script asserts before moving on |
|---|---|---|
| 1 | title card: *“The model decides what to cut. rein owns how: integer frames, validated ops, an append-only log.”* | — |
| 2 | the editor, a 1:00.0 timeline of three takes, playhead parked at 8s and playing | `expect-duration 60.0` |
| 3 | *“Anchored fades — 0.8s in on the first take, 0.5s out on the last.”* | `set_fade` on `take-a` and `take-c`; `expect-clip` reads both back off `/api/state` |
| 4 | *“Two trims, addressed by source time. The cut is 0:58.0 now.”* | `trim_clip take-a source_out=19s`, `take-b source_in=1s`; `expect-duration 58.0` |
| 5 | *“A 0.4s dissolve across the cut, using the handles the trims left.”* | `set_transition take-b transition_in=0.4 dissolve`; read back at 0.4 |
| 6 | *“Undo: one click reverts it. The log keeps both records.”* | a real click on the Undo button; `transition_in` back to 0.0, duration still 58.0 |
| 7 | *“And a request it refuses — NO_CLIP. project.json stays byte-identical.”* | `set_fade take-9` refused with `NO_CLIP`, and the file's sha256 is unchanged across the attempt |
| 8 | *“Same ops, same validator, one log: sequence, author, arguments.”* — the History tab | `expect-log 6`; the render starts behind the log |
| 9 | *“rein render: N s for the 0:58.0 cut, and look --file finds no errors.”* | the artefact exists and is non-empty, `look --file --json` reports no `error`-severity issue |
| 10 | the finished file playing in the recorded tab | the `<video>` is 960x540 and not paused |
| 11 | end card: footage, cut, render wall-clock, mix, the refusal, the log counts | numbers are the ones this run measured, not literals in the script |

The captions are one absolutely-positioned `div` the script writes into the page.
They are not a product feature and nothing in `app/src` knows they exist.

Sheet tiles are sampled at fixed *fractions* of the capture (0.03 … 0.97), not at
absolute seconds, so a re-shoot whose beats run slightly long still lands on
them rather than drifting off.

## Exact commands

From a clean checkout (`.venv` created with `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`):

```sh
cd ~/Documents/Hermes/rein
scripts/demo-capture.sh
```

Requirements: `ffmpeg` and `agent-browser` on `PATH`, a free port (default
8908). Everything else is in the repo. Knobs, all optional:

```sh
REIN_DEMO_DIR=$PWD/../demo-out scripts/demo-capture.sh   # build elsewhere (not wiped)
REIN_DEMO_PORT=8918 scripts/demo-capture.sh              # serve on another port
REIN_DEMO_AUDIO=0 scripts/demo-capture.sh                # skip the quiet bed
```

The script serves the editor itself (`rein preview --no-browser --port 8908`),
drives it with `agent-browser --session rein-demo`, and restores
`~/.rein/recent.json` on exit — the user's start screen must read exactly as it
did before the run. It exits 0 only if every beat landed as asserted, the capture
is a real 1600x900 30 fps take between 50 and 75 seconds, the bed measures
−40…−20 LUFS, `look --file` accepts the render, and the sheet exists. The work
dir is kept either way.

To re-measure without re-shooting:

```sh
.venv/bin/python scripts/long-footage-report.py ~/.cache/rein-demo/film
.venv/bin/rein look ~/.cache/rein-demo/film/project.json --file ~/.cache/rein-demo/film/out.mp4
ffprobe -v error -show_entries format=duration -show_entries stream=width,height,nb_frames -of default=noprint_wrappers=1 ~/.cache/rein-demo/demo.mp4
```

The report must be run with `.venv/bin/python`: it shells out to
`sys.executable`, so a system `python3` reports the index step as a missing
`[index]` extra that the venv actually has (queue 39).

## The numbers

**The demo's own project** (`~/.cache/rein-demo/film`, 3 x 20s takes, 58.0s cut),
report run 2026-11-30:

| metric | measured |
|---|---|
| footage | 3 files, 60.000s, 960x540 @ 30 fps, each with audio |
| index | **21.142s for 60.000s of footage (2.84x realtime)** — 2 words, 3 shots, 0 silences, 101 beats |
| edits | **5 accepted, 1 reversed, 4 live**, 6 log records, all authored `human` |
| refused | 1 (`NO_CLIP`) — asserted by sha256 during the capture; `ops.jsonl` cannot count refusals (`--attempts` is the journal that can) |
| render | **8.710s for 58.000s of output (6.66x realtime)**, 1740 frames, h264/aac |
| `look --file` | **OK, 0 errors, 4 warnings**; −21.8 LUFS, true peak −15.4 dBTP |

The capture's end card carries the numbers of the run that shot it — render
**9.02s** — while today's re-measure of the same project gives 8.710s. Both are
stated rather than reconciled: a re-render on the same machine is not
byte-identical, and a demo that implies otherwise is the kind of polish that
turns into a lie.

**P1's own film** (`scripts/long-footage-report.py --prove`, 15s / 3 clips,
2026-11-27), for scale:

| metric | measured |
|---|---|
| proposals | 7 → 5 accepted, 1 reversed, 4 live, **2 refused** (DECLINED, NO_CLIP) |
| index | 7.7–12.7s for 15s of footage (1.2–2.0x realtime) |
| render | 1.3–1.6s for a 13s cut (8–10x realtime) |
| `look --file` | clean, −22.1 LUFS |

The two sets agree on shape and differ on rate because the demo indexes 60s of
near-silent tones and transcription cost carries a large fixed component — the
model load, the 16 kHz extraction, the FTS write — so the same work spread over
four times the footage reads as a better multiple. The systematic per-minute
baseline is P6's job, not this page's.

## What the four warnings are

`look --file` reports four `BLACK_SPAN` warnings on the cut: 0.77s, 0.30s, 0.23s
around 48s, and 8.53s from 49.467s to 58.000s. That is take-c: the `life`
cellular-automaton source is mostly black with sparse bright cells. Frames pulled
at 50s, 53s and 57s measure mean luma 13.9, 12.6 and 11.8 with a max of 255 — the
picture is present and dark, not missing. The checker is right to warn; the cause
is the synthetic source, not the renderer. It is also why the demo's own capture
trips `look` (`MOSTLY_BLACK`): it is a screenshot of a dark editor.

## What this does not show

- **The agent loop.** No model is called. The demo proves the edit path —
  validation, refusal, log, undo, render — not that a model can drive it.
- **Long real footage.** The footage is 60 seconds of generated pattern. The
  load-bearing claim needs a real recording; that is B3 and it is a human
  dependency (`PROGRESS.md`).
- **Speed under load.** 2.84x realtime for indexing and 6.66x for rendering are
  this Mac, this codec, this size. A different resolution moves both.