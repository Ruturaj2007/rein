# rein protocol 0.1 (draft)

The contract between a project and anything that edits it: the files, the anchor
grammar, the ops and their inverses, and what the log guarantees. Written so a
second implementation — an editor, a bridge, a different agent runtime — can be
compatible without reading `rein/ops.py`.

Key words follow RFC 2119. This is version 0.1: fields may be added, and their
absence must keep meaning what it means here.

## 1. The project is three files

```
film/
  project.json      current state: fps, canvas, media, tracks of clips
  assets/           the media, or paths pointing at it (--reference)
  .rein/ops.jsonl   append-only history: one JSON object per line
  .rein/index.db    transcript, words, shots, silences, beats, chapters, frames
```

`project.json` is state, never history. `ops.jsonl` is history, never state. A
reader needs only `project.json` to draw the film; a writer must not change it
without appending to the log.

## 2. Time is integer frames

All times inside a resolved timeline are integer frame counts at the project's
`fps`. Seconds appear only in literals a person types (`"1.5s"`,
`"00:00:12.250"`, `"90f"`) and are rounded on the way in. Anything that must be
frame-exact — a cut, a fade length, a transition, a graphic's duration — is
stored as a literal but resolved to frames before it is used, and a write is
refused if the result would land between frames.

A project's `fps`, `width`, `height` and `sample_rate` are part of its identity:
changing the frame rate is not an edit, it is a different film.

## 3. Anchors

An anchor is a *name* for a position, resolved by the harness. An agent submits
anchors, never arithmetic it did itself.

| Form | Resolves to |
|---|---|
| `"1.5s"`, `"1m30s"`, `"00:01:23.400"`, `"91f"` | an absolute time |
| `"media.start"`, `"media.end"` | a source file's bounds |
| `"word:<media>:<n>.start"` `.end` | a word's bounds in indexed media |
| `"shot:<media>:<n>.start"` `.end` | a detected shot |
| `"beat:<media>:<n>.start"` `.end` | a beat of the tempo grid |
| `"marker:<name>"` | a named marker |
| `"clip:<id>.start"` `.end` | another clip's timeline position |
| `"auto"` | immediately after the previous clip on the track |
| any of the above + `"+0.5s"`, `"-2f"`, `"+100ms"` | an offset |

Source anchors (`word:`, `shot:`, `beat:`) address *media*, so they are valid only
as a clip's `source_in` / `source_out`. A source anchor in `timeline_start` is
refused with `SOURCE_ANCHOR_POSITION`. Conversely, `clip:<id>` names a *timeline*
position, so a `clip:` anchor used as a `source_in` / `source_out` is refused with
`CLIP_ANCHOR_SOURCE` rather than read as a source frame. An anchor the index
cannot resolve is refused with `ANCHOR_NO_INDEX` — never rounded to somewhere
nearby.

## 4. The clip

A clip sits on a track of one kind: `video`, `audio` or `graphics`. The first
video track is the base bed (the picture); later video tracks are overlays
composited above it.

| Field | On | Meaning |
|---|---|---|
| `id` | all | unique per namespace: media ids and clip ids are separate |
| `media` | video, audio | the media id it reads |
| `source_in` / `source_out` | video, audio | which part of the media plays (anchors) |
| `timeline_start` | all | where it starts on the film (anchor or `auto`) |
| `speed` | video, audio | 0.25–8.0; timeline duration is source duration ÷ speed |
| `gain_db` | audio | linear gain in dB; the mix is summed |
| `fade_in` / `fade_out` | all | seconds of ramp inside the clip's own span |
| `duck_db` / `duck_pad` | audio | how far to step back under speech, from the transcript |
| `transition_in` / `transition_kind` | video | a blend centred on the cut at this clip's head |
| `x`, `y`, `scale`, `opacity` | video on overlays, graphics | placement in canvas pixels |
| `composition`, `props`, `duration` | graphics | a procedural animation, not pixels |

A track's clips must not overlap. `auto` is how a clip joins the one before it
without arithmetic.

## 5. Ops

An op is `{"op": "<name>", "args": {...}}`. Ops are pure mutations of the
document; the session is what validates and records them.

| Op | args | Inverse |
|---|---|---|
| `add_media` | `media` | `remove_media {id}` |
| `remove_media` | `id` | `add_media {media}` |
| `add_track` | `track`, `index?` | `remove_track {id}` |
| `remove_track` | `id` (empty only) | `add_track {track, index}` |
| `add_clip` | `track`, `clip`, `index?` | `remove_clip {track, clip}` |
| `add_graphic` | `track`, `clip`, `index?` | `remove_clip {track, clip}` |
| `remove_clip` | `track`, `clip` | `add_clip` with the removed clip |
| `move_clip` | `clip`, `timeline_start` | `move_clip` to the old start |
| `trim_clip` | `clip`, `source_in`, `source_out` | `trim_clip` to the old bounds |
| `trim_head` | `clip`, `source_in`, `timeline_start` | the old bounds and start |
| `set_speed` | `clip`, `speed` | `set_speed` to the old value |
| `set_audio` | `clip`, `gain_db` | the old gain |
| `set_fade` | `clip`, `fade_in`, `fade_out` | the old ramps |
| `set_duck` | `clip`, `duck_db`, `duck_pad` | the old duck |
| `set_transition` | `clip`, `transition_in`, `transition_kind` | the old blend |
| `set_layout` | `clip`, `x`, `y`, `scale`, `opacity` | the old layout |
| `set_graphic` | `clip`, `composition`, `props`, `duration` | the old graphic |
| `set_markers` | `markers` | the old marker set |
| `replace_clips` | `track`, `clips` | the old clip list for that track |
| `batch` | `ops: [{op, args}]` | `batch` of every inverse, reversed |

**The inverse rule is absolute.** Every op has an inverse that restores the exact
prior state of every field it touched, computed from the document *before* the op
is applied. An op without one is not an op; it is a bug that will surface as an
undo that loses work.

`batch` exists because validation happens per op *and* per state: a change that is
only valid once a set of edits has landed (the first clip on an empty project, a
first cut) is unreachable one op at a time. A batch is validated once, logged
once, undone once, and cannot nest.

## 6. The session: validate before write

```
propose op  →  apply to a copy  →  schema + full validation  →  all clear?
                                        ├── no:  project.json untouched, the op is refused with a code
                                        └── yes: write project.json atomically, append the log record
```

A refusal carries a stable `code`, the JSON `path` it concerns, a message and a
hint. Codes are part of this protocol; messages are not. Refusals are not
warnings and never half-apply.

The validator may also emit warnings — states that are legal and worth knowing
(`NO_VIDEO_CLIPS`: an empty picture is a working state, not an error).

## 7. The log

One JSON object per line, append-only, `seq` increasing from 1:

```json
{"seq": 7, "ts": "2026-11-06T11:02:03+00:00", "author": "agent",
 "op": {"op": "set_speed", "args": {"clip": "c1", "speed": 1.5}},
 "inverse": {"op": "set_speed", "args": {"clip": "c1", "speed": 1.0}},
 "note": "speed up the opener"}
```

- `author` is who asked (`agent`, `human`, `cli`), never inferred later.
- `note` is the sentence the edit would be described by; `undid <note>` when it
  is an undo.
- An undo record applies the named seq's `inverse` and carries `undoes: <seq>`.
  Undo is therefore an edit: linear, attributable, and itself undoable.
- The log is the only place history lives. Rebuilding a state means replaying it;
  a reader that only wants the film reads `project.json`.

Writers take a lock (`flock` on `.rein/ops.lock`) around read–validate–write–append,
so two processes cannot both append `seq` 8.

## 8. What a renderer must honour

A renderer reads the *resolved* timeline, not the project file: anchors resolved,
`auto` resolved, speeds and fades turned into frames. It must honour, in this
order of concern:

1. the base bed for the whole timeline, black where the bed has a gap;
2. overlays composited above it with `x`/`y`/`scale`/`opacity`;
3. graphics above those, rendered from `composition` + `props`, cached by content;
4. transitions blending the tail of the previous clip with the head of this one,
   inside handle frames that both clips actually have;
5. the audio sum of every audible clip, with gain, fades and ducking applied;
6. a file whose length is the timeline's length, exactly, at the project's fps
   and canvas.

Any deviation from 6 is a bug in the renderer, not in the project, and
`rein look --file` reports it.

## 9. Versioning

This document is 0.1 and describes rein 0.14. Fields may be added; none may
change meaning. An op name is forever: if its arguments must change, a new op
name is added and the old one keeps its old behaviour.