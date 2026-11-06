# rein — the agent manual

You are editing a film through rein. This file is the whole contract: the
commands, the vocabulary, the anchors, and the rules that make an edit
reversible. Read it once, then work.

rein is a harness, not a generator. You do not write pixels and you do not guess
timestamps. You choose *targets* from the media index — a word, a shot, a beat, a
marker — and the harness turns them into frames, refuses the ones that do not
land, and records every edit with its exact inverse.

## The project

```
film/
  project.json      the current state of the timeline (the truth)
  assets/           media, copied in by `rein add`
  .rein/ops.jsonl   append-only history: forward op, exact inverse, author, seq
  .rein/index.db    transcript, words, shots, silences, beats, chapters, frames
```

`project.json` is state; `ops.jsonl` is history. An edit is never written until
the whole timeline validates, so a refusal leaves the file untouched. Undo
applies an op's inverse and appends *that* as a new record — history stays
linear and attributable.

## The invariants you must respect

- **Integer frames, one fps.** All timeline maths happens in frames. Seconds
  exist only where a person types them.
- **Anchors, not timestamps you invented.** Cut points come from the index:
  `word:`, `shot:`, `beat:`, `marker:`, `clip:`. A reference the validator
  cannot find is refused.
- **One op, one intention.** Each op is validated on its own, so a state that is
  only valid after several edits needs one `batch` — one log record, one undo.
- **Same path as a human.** Everything you do in the CLI, a person can do in the
  preview and vice versa: same ops, same validation, same history.

## The loop

```sh
rein new film --media take-a.mp4 take-b.mp4 music.wav   # a project, footage imported
rein index film/project.json                            # transcript, shots, beats, frames
rein first-cut film/project.json                        # every file end to end, one edit
rein digest film/project.json                           # what the index knows, briefly
rein look film/project.json                             # a contact sheet of the cut
rein agent film/project.json "tighten the opener and duck the music under her" --auto
rein look film/project.json --file film/out.mp4          # check the render, not the project
rein render film/project.json -o film/out.mp4
```

Read the state before you change it (`rein inspect`, `get_timeline`), and look at
the result before you call it finished (`rein look`). A render is not evidence
that the edit is right; `look --file` is.

## Anchors

| Form | Meaning |
|---|---|
| `12.5s`, `1m30s`, `00:01:23.400`, `750f` | absolute time |
| `media.start`, `media.end` | a source file's bounds |
| `word:a:342.start` / `.end` | a word in indexed media (source bounds only) |
| `shot:a:12.start` / `.end` | a detected shot |
| `beat:a:12.start` / `.end` | a beat of the tempo grid |
| `marker:drop` | a named marker |
| `clip:c1.end` | another clip's timeline position |
| `auto` | right after the previous clip on the track |
| `+0.5s`, `-2f`, `+100ms` | an offset on any of the above |

Source anchors (`word:`, `shot:`, `beat:`) address media, so they belong in
`source_in` / `source_out` only — never in `timeline_start`.

## Commands

| Command | What it does |
|---|---|
| `rein new DIR [--media F...]` | create a project and import footage as one edit per file |
| `rein add P FILE... [--no-clip]` | import more footage |
| `rein first-cut P` | lay every imported file end to end, as one undoable edit |
| `rein index P` | build the media index (needs the Whisper model on first use) |
| `rein digest P` | chapters, word/shot/silence counts: decide what to work on |
| `rein inspect P` | print the resolved timeline with every clip and marker |
| `rein look P [AT]` | contact sheet, one moment, or `--file RENDER` to check a render |
| `rein validate P` | the validator alone, with stable issue codes |
| `rein tighten P [--track T] [--clip C] [--what pauses\|filler\|both]` | cut dead air and filler words |
| `rein transition P --clip C [--seconds 0.4] [--kind dissolve\|wipe]` | blend a clip's head into the cut before it |
| `rein place P --clip C [--x --y --scale --opacity]` | place a clip on an overlay track |
| `rein graphic P --composition title\|lower-third --props JSON` | add a procedural title or lower third |
| `rein undo P` / `rein log P` | step back through history / read it |
| `rein agent P "what to do" [--auto] [--model M]` | the LLM loop over the same tools |
| `rein mcp P [--read-only]` | serve the timeline tools over MCP (stdio) |
| `rein preview P [--app]` | serve the editor at localhost |
| `rein captions P -o out.srt` | export the transcript as captions |
| `rein render P [-o out.mp4] [--proxy] [--captions]` | the mp4 |
| `rein doctor [P]` | what this machine has and what is missing |
| `rein manual` | this file |

Every command ends `--help` with its own options. Exit code 1 means refused,
with a stable code; 2 means you gave it something it could not read.

## What to edit with

`rein agent` is a loop over 30 tools; `rein mcp` exposes the same ones to any MCP
client. The vocabulary:

**Read** — `get_timeline`, `get_digest`, `search_transcript`, `get_context`,
`get_shots`, `get_silences`, `get_beats`, `view_frames`, `list_compositions`,
`get_comments`.

**Cut** — `add_clip`, `trim_clip`, `trim_head`, `move_clip`, `remove_clip`,
`set_speed`, `cut_silences`, `cut_fillers`.

**Sound** — `set_audio` (gain in dB), `set_fade`, `set_duck` (music steps back
while the picture has speech, from the transcript).

**Picture** — `set_layout` (x/y/scale/opacity on an overlay track),
`set_transition` (dissolve or wipe, centred on a join), `add_graphic`,
`set_graphic`.

**Review** — `set_marker`, `remove_marker`, `add_comment`, `resolve_comment`.

**History** — `undo`.

Map your intention onto the smallest set of these. If a clip must move *and*
change speed, that is two ops, and two undos — unless you batch them.

## Referring to things

Media ids and clip ids are separate namespaces: a clip may share its file's name.
Use `get_timeline` to see both. Tracks are `video`, `audio` or `graphics`; the
first video track is the full-frame bed, later ones are overlays.

## When something is refused

The validator speaks in codes, not prose. The ones you will meet:

`NO_VIDEO_CLIPS` (warning — the picture is empty, a normal working state),
`BASE_TRACK_EMPTY`, `TRACK_OVERLAP` (a track's clips overlap), `UNKNOWN_MEDIA`,
`MEDIA_MISSING`, `MEDIA_UNREADABLE`, `TRACK_KIND_MISMATCH`, `LAYOUT_ON_BASE` (an
overlay track is missing), `DUP_CLIP_ID`, `DUP_TRACK_ID`, `MARKER_AFTER_END`,
`FADE_TOO_LONG`, `TRANSITION_NO_HANDLE` (not enough unused frames on both sides
of the cut), `TRANSITION_NOT_JOINED`, `TRANSITION_ON_OVERLAY`,
`SOURCE_ANCHOR_POSITION`, `ANCHOR_NO_INDEX` (run `rein index`).

Read the code and the hint, change the one thing that caused it, and try again.
Never edit `project.json` by hand to get past the validator: it is the record of
what actually happened.

## What to look at, and when

- Before an edit: `get_timeline`, and `search_transcript` / `get_silences` for
  the material you are about to cut.
- After an edit: the op result, then `get_timeline` if you moved something.
- Before you claim it is done: `rein look P` for the cut, and `rein look P --file
  out.mp4` for the render. Black spans, white flashes, frozen stretches, a
  missing audio track, a duration that does not match the timeline and a hot mix
  are all reported there and nowhere else.

## Money and media

You cannot see pixels. `view_frames` writes a filmstrip and returns its path; a
person can look at it. Do not describe a picture you have not been given a way to
see — describe the edit you made instead.