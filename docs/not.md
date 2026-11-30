# What rein is not

rein is a harness: the model decides *what* to cut, rein owns *how*. That
sentence is the whole product, and it is easier to judge if you know what it
rules out. Four things people assume it is, then the limits worth knowing before
you install. For install and a first cut, read the [`../README.md`](../README.md).

## Not a non-linear editor

There are no keyframes, no masks, no blend modes, no colour correction, no speed
ramps, and transitions are dissolves and wipes only. Placement is four numbers
per clip — `x`, `y`, `scale`, `opacity` (`rein place --help`) — not a curve; speed
is one value from 0.25 to 8 per clip. There is one music track, and overlays are
rectangles over rectangles.

That is a deliberate trade. A NLE is a surface for browsing a timeline with your
eyes; rein is a document you can validate, diff and undo. It wins on exactness
and reversibility and loses on finishing — colour, motion, titles with
expressive layout still happen in another tool.

## Not text-to-video

No part of rein generates pixels from a prompt. `rein agent` asks a model for
timeline ops, and the model's answer is JSON that the validator accepts or
refuses; titles and lower thirds are Remotion compositions with editable props,
rendered from code. You need footage. The promise is that an edit is
frame-accurate and reversible, not that a video appears.

## Not a Descript replacement

Descript's trick is editing video by editing a transcript. rein's index does
write a transcript, and it uses word anchors to cut on — `rein tighten` removes
pauses and filler words — but there is no document where deleting a sentence
deletes the frames. Captions are an export (`rein captions -o talk.srt`) or a
soft `mov_text` track in the render, not a styled overlay: the local ffmpeg has
no libass.

## Not a hosted service

Everything lives on your disk: `project.json`, `assets/`, `.rein/ops.jsonl`,
`.rein/index.db`. `rein preview --no-browser` listens on `127.0.0.1` only — a run
on port 8905 shows `TCP 127.0.0.1:8905 (LISTEN)`, never `0.0.0.0`. There is no
account, no upload, no sync and no telemetry. The single outbound request in the
code is the agent's call to its LLM provider, and only when you run `rein agent`.

## The limits worth knowing before you install

- **No motion in the edit document.** Layout is static per clip; animation lives
  inside a Remotion graphic component, not in the EDL. A slow push-in on a shot
  is not an op.
- **No loudness normalisation.** The mix applies each clip's `gain_db` and a
  limiter at 0.95, then stops. `rein look --file` measures and warns —
  `MIX_QUIET`, `MIX_HOT`, `TRUE_PEAK` — and its only advice is to change
  `gain_db`. A quiet render stays quiet: 4 s of sine at `volume=0.02` rendered to
  `-55.8 LUFS` and `look` said `MIX_QUIET`.
- **No Windows app.** The Tauri bundle targets are `app` and `dmg` (macOS), and
  CI tests Linux and macOS. The Python CLI may work elsewhere; nobody has
  verified it.

Smaller ones, all in [the design document's known gaps](design.md#roadmap):
transitions need unused frames on both sides of a join, so a clip trimmed flush
to its media cannot dissolve; the index is only tested on synthetic speech; the
agent loop is proven on short narrated fixtures, not long real footage; the app
bundle is unsigned.

## Check it yourself

The claims above are one command each:

```sh
rein --help | head -20      # the verbs: no grade, mask, keyframe or speed-ramp verb
rein render --help          # -o, --proxy, --captions; no loudness flag
rein place --help           # x, y, scale, opacity, and nothing animated
```

If one of these gestures at a feature you were hoping for, the honest next read
is [`quickstart.md`](quickstart.md) for what it does well, and
[`troubleshooting.md`](troubleshooting.md) for where it refuses.
