# When rein refuses

Every refusal is a stable code. The CLI prints it as `[ERROR CODE] path: message`
from `rein validate` and `rein look`, and as `CODE: message` from everything else
(`rein new`, `add`, `render`, `transition`, `place`, `graphic`, `agent`). Under it
is a `hint:` line with the next command. Exit status is 1 for a refusal, 2 for a
usage error or a path that is not a project; **warnings never fail a command**.

Three commands settle most reports:

```sh
rein doctor                                  # python, ffmpeg, node, chrome, the graphics lane, whisper, the key
rein validate film/project.json              # is the document sound? fix every ERROR before rendering
rein look film/project.json --file film/cut.mp4   # is the file the document promised?
```

Always name `project.json` itself — the verbs that take a project want the file,
not the folder it is in.

## The machine

| Code | What it means | What to do |
|---|---|---|
| `TOOL_MISSING` | `ffmpeg` or `ffprobe` is not on `PATH`. Nothing about your footage. | Install ffmpeg (`brew install ffmpeg`), reopen the shell, `rein doctor`. |
| `NOT_A_PROJECT` | The path is not a project: missing, invalid JSON, or not a rein document. | `rein new <folder>` creates one; check the argument you typed. |
| `MODEL_UNAVAILABLE` | The whisper weights are not cached and could not be fetched — the first `rein index` downloads about 460 MB. | Check the network, or set `REIN_WHISPER_MODEL` to a cached model. |
| `no graphics lane` | The Remotion sidecar is a Node project and is **not in the wheel**. | Clone the repo, `npm install` in `graphics/`, set `REIN_GRAPHICS_DIR` to that folder. |
| `transcription needs the optional index extra` | `rein-video` was installed without the extra, so `rein index` and captions have no ASR. | `pip install "rein-video[index]"`. |

## The project document — `rein validate`

| Code | What it means | What to do |
|---|---|---|
| `PROJECT_FPS` | `fps` outside 1–120. | Set `fps` in `project.json`; real footage is 24–60. |
| `PROJECT_SIZE` | `width`/`height` not positive, or odd — H.264 cannot encode an odd dimension. | Use even sizes (`1920x1080`); see the `rein new` note below. |
| `PROJECT_SAMPLE_RATE` | `sample_rate` outside 8000–192000. | 48000 or 44100. |
| `MEDIA_MISSING` | A media path does not exist **relative to the project file**. | Keep `assets/` beside `project.json`; do not move one without the other. |
| `MEDIA_UNREADABLE` | ffprobe cannot open the file. | It is not media, or it is truncated; `ffprobe <file>` says which. |
| `MEDIA_KIND` | A file declared `"kind": "video"` has no video stream (or `audio` none). | Change `kind` in `project.media`, or use a file that has both. |
| `UNKNOWN_MEDIA` | A clip names a media id that is not in `project.media`. | Add the entry, or fix the clip's `media`. |
| `DUP_MEDIA_ID`, `DUP_TRACK_ID`, `DUP_CLIP_ID`, `DUP_MARKER` | Two things share an id. Media ids and clip ids are separate namespaces. | Rename one; `.rein/ops.jsonl` keeps referring to the old id. |
| `TRACK_KIND_MISMATCH` | An audio clip on a video track, or the like. | Clips match their track's `kind`. |
| `BASE_TRACK_EMPTY` | The first video track is the full-frame bed and has no clips. | Put the picture there; later video tracks are overlays. |
| `UNSUPPORTED_LAYOUT` | More than one audio track, or more than one graphics track. | One music track, one graphics lane. |
| `TRACK_OVERLAP` | Two clips on one track claim the same frames. | The hint prints the exact `timeline_start` that clears it. |
| `LAYOUT_ON_BASE` | `x`/`y`/`scale`/`opacity` on the base track, which nothing composites over. | Move the clip to a later video track. |
| `TRANSITION_NOT_JOINED` | `transition_in` on the first clip of a track, or on a clip that does not touch the one before it. | A transition belongs on the incoming half of a cut that meets exactly. |
| `TRANSITION_TOO_SHORT`, `TRANSITION_TOO_LONG` | Under two frames, or longer than the shorter of the two clips. | The hint prints the largest usable length. |
| `TRANSITION_NO_HANDLE` | The blend needs source frames past the out point (or before the in point) and the media ends there. | See "not bugs" below: trim first. |
| `TRANSITION_FADE_CONFLICT` | A dissolve and a dip to black on the same edge. | Keep one. |
| `TRANSITION_ON_OVERLAY` | `transition_in` on an overlay clip. | Overlays are composited one by one; transitions join base-track clips. |
| `FADE_TOO_LONG` | `fade_in + fade_out` is at least the clip's length. | Shorten the fades or the clip. |

Warnings — reported, exit 0, the render still runs: `EMPTY_TRACK`,
`NO_VIDEO_CLIPS`, `MEDIA_NO_AUDIO` (silence is inserted), `GAIN_POSITIVE` (a music
gain above 0 dB may clip), `MARKER_AFTER_END`.

```
[WARN GAIN_POSITIVE] tracks[a1].clips[m1]: gain +3.0 dB may clip
       hint: keep music under 0 dB
OK (1 warning)
```

## Creating and importing

| Code | What it means | What to do |
|---|---|---|
| `PROJECT_EXISTS` | `project.json` is already there. | `--force` overwrites it; `rein add` adds footage to it. |
| `NO_FILES` | `rein add` got no files. | Name at least one file. |
| `MEDIA_MISSING` | Nothing imported: the source file is not there. | Fix the path; the CLI prints `refused nope.mp4: MEDIA_MISSING: nope.mp4 does not exist`. |
| `MEDIA_NOT_A_FILE` | A folder was passed; folder import is not shipped. | Pass the files themselves. |
| `MEDIA_EMPTY` | The file has neither a video nor an audio stream. | Not media. |
| `NO_VIDEO_MEDIA` | Only audio was given, and the picture track would be empty. | Add a video file, or `--no-first-cut` and build the cut yourself. |
| `TOO_LARGE`, `NOT_MULTIPART`, `NO_BOUNDARY`, `BAD_PART`, `NO_MEDIA` | Editor uploads only: over the limit, not a multipart POST, no boundary, a malformed part, nothing importable. | Use the editor's import panel; `rein add` copies files directly and has no such limit. |

**`rein new` does not validate what it writes.** `--size 1920x1081` and
`--fps 0` both print `created` and exit 0; the next `rein validate` or `render`
refuses with `PROJECT_SIZE` / `PROJECT_FPS`. Run `rein validate` after creating,
or re-create with `--force` and a sane size.

## Editing a timeline

Both the CLI and `EditSession.apply()` return refusals instead of raising, so a
script that ignores the result prints success while nothing lands. Check `ok`.

| Code | What it means | What to do |
|---|---|---|
| `NO_TRACK`, `NO_CLIP`, `NO_MEDIA` | The id does not exist. | `rein inspect` lists tracks and clips; ids come from state, never guessed. |
| `TRACK_NOT_EMPTY` | Removing a track that still has clips. | Remove its clips first. |
| `DUP_CLIP_ID` | The id is taken on that track. | Pick another. |
| `BAD_ARGS` | Wrong shape or type: a graphic `--duration 0`, a field of the wrong type, a missing required field in an ops call. | The message names the field; the hint names the accepted forms. (`place --x 1.5` never reaches this: argparse refuses a fractional pixel with a usage error, exit 2.) |
| `SCHEMA` | The edit produced a document that fails the schema. | Usually a missing required field in an ops call. |
| `UNKNOWN_OP` | The op name is not one rein knows. | `rein manual` lists them. |
| `NOTHING_TO_UNDO` | Nothing in `.rein/ops.jsonl`. Creation is not an edit, so a fresh project has no undo. | — |
| `DECLINED`, `NO_APPROVAL` | The pending edit was declined, or nothing is waiting. | — |
| `READ_ONLY` | A read-only tool surface was asked to edit. `rein mcp --read-only` never reaches this code: it omits the edit tools, so a client sees JSON-RPC `-32602 unknown tool`. | Serve the surface read-write. |

Two placement facts that read like bugs: `place` only sets `x`/`y`/`scale`/
`opacity` on a clip **already on an overlay track**, and no CLI verb creates a
video track. Give the clip to `v2` with the editor or an `add_clip` edit first,
then `rein place ... --track v2 --clip <id>`.

## Anchors

| Code | What it means | What to do |
|---|---|---|
| `BAD_ANCHOR` | The string is not an anchor — including a negative time (`-1s`), whose message quotes `''`. The hint lists every form: `1.5s`, `00:00:12.250`, `90f`, `media.start`, `marker:name`, `clip:id.start`, `word:id:n.start`, `auto`. | Rewrite the anchor in a listed form. |
| `ANCHOR_NO_INDEX` | A `word:`/`shot:`/`beat:` anchor, and the project has no index. | `rein index film/project.json`. |
| `ANCHOR_NO_MEDIA`, `ANCHOR_AUTO` | A source anchor that names no media, or `auto` where it cannot resolve. | Source anchors address the clip's own media. |
| `SOURCE_ANCHOR_MEDIA` | `word:take-a:3.start` on a clip whose media is `take-b`. | Anchor the media the clip plays. |
| `SOURCE_ANCHOR_POSITION` | `word:a:12.end` before `.start`, or an anchor that resolves backwards. | Use `.start` then `.end`. |
| `CLIP_ANCHOR_SOURCE` | A `clip:id.start`/`.end` anchor used as `source_in`/`source_out`. A clip anchor is a *timeline* position; a source bound is a frame of the clip's own media, so the two are different clocks. | Keep `clip:` for `timeline_start`. Source bounds take `media.start`/`media.end`, seconds, or a `word:`/`shot:`/`beat:` anchor. |
| `UNKNOWN_MARKER` | `timeline_start: "marker:drop"` with no such marker. | Define it in `project.markers`. |
| `MARKER_REF` | A marker's own `at` points at another marker, a clip or media. | Markers are absolute time only (`"12.5s"`). |
| `SOURCE_OUT_OF_BOUNDS` | The source range runs past the media's duration. | `media.start`/`media.end`, or clamp. |
| `ZERO_DURATION` | `source_out` is not after `source_in`. | — |
| `TIMELINE_NEGATIVE` | A timeline position before zero. | — |
| `UNRESOLVABLE_ANCHORS` | A phrase or span matched more than one place, or nowhere. | Use the indexed id (`word:take-a:12.start`) instead of words. |
| `UNKNOWN_SOURCE_ADDRESS`, `INDEX_NO_MEDIA` | An address from a tool result that the index no longer has. | Re-run `rein index`. |

## The file — `rein look ... --file`

These judge the render, not the document. `[ERROR ...]` exits 1; `[WARN ...]`
exits 0. A render that exists and is non-empty can still be wrong in all of these.

| Code | Fails? | What it means | What to do |
|---|---|---|---|
| `DURATION_DRIFT` | yes | The file is not the timeline's length (±half a frame). | The cut and the file disagree: re-render; a proxy or a `-t` in your own ffmpeg does this. |
| `FPS_MISMATCH` | yes | The file's fps is not the project's. | Re-render without an external `-r`. |
| `MISSING_AUDIO` | yes | The project expects sound and the file has none. | A video clip carries its own audio, so no audio track does not mean silent. A `-an` anywhere is the bug. |
| `FROZEN_SPAN` | 5 s+ | No visible change for over a second. | Expected on a still or a held graphic (a warning under 5 s); a surprise otherwise. |
| `MOSTLY_BLACK` | yes | More than half the frames are black. | The bed track is empty for most of the timeline. |
| `WHITE_FLASH` | no | A frame at/near white. | An overlay or graphic not there yet, or a transition with no handle frames. |
| `BLACK_SPAN` | no | 0.25 s or more of black. | A gap in the bed track, or a deliberate dip. |
| `SILENT_MIX` | no | Below −70 LUFS. | Check `gain_db` and that the music was not muted. |
| `MIX_HOT` | no | Above −9 LUFS. | Delivery is around −14; the level lives in `gain_db`. |
| `MIX_QUIET` | no | Below −30 LUFS. | Raise `gain_db`. |
| `TRUE_PEAK` | no | Over −1 dBTP. | Lower the loudest clip; the renderer's 0.95 limiter is not the same limit. |
| `SIZE_MISMATCH` | no | The file's dimensions are not the project's. | Expected on `--proxy` (360p by design). |
| `EMPTY_RENDER` | yes | The file has no duration. | The encode wrote nothing usable; re-render. |

`rein look ... --file` on a path that is not there refuses with
`no such file: ... hint: render first, with rein render`; on an audio-only file,
`that file is audio only`.

## The index

| Code | What it means | What to do |
|---|---|---|
| `INDEX_MISSING` | `rein digest`, `tighten` or an anchor tool before any index. | `rein index film/project.json`. |
| `INDEX_STALE` | The index was built by a different schema version. | `rein index` rebuilds it (verified). |
| `INDEX_UNREADABLE`, `INDEX_CORRUPT` | The SQLite file cannot be read — usually a half-written index, or a file copied mid-build. | `rein index` does **not** repair this and dies inside SQLite: delete `.rein/index.sqlite` and re-index. Frames under `.rein/frames/` are reusable. |
| `BAD_ADDRESS` | A tool address that does not parse (`a:word:342`, `a:shot:12`). | Copy ids from tool output; do not build them by hand. |
| `OUT_OF_RANGE` | A word index past the end of that media. | The transcript changed; re-index and re-read. |
| `NO_FRAMES`, `UNKNOWN_MEDIA` | A filmstrip before the frame cache exists, or a media id not in the index. | `rein index`. |
| `MISSING_DEP` | A filmstrip was asked for and Pillow is not installed. | `pip install pillow` — it is a normal dependency, so this means a broken environment. |

## Graphics

`rein graphic film/project.json --list` prints the compositions and the props each accepts.

| Code | What it means | What to do |
|---|---|---|
| `UNKNOWN_COMPOSITION` | `--composition nope`. Built in: `title`, `lower-third`. | `rein graphic film/project.json --list`. |
| `GRAPHIC_PROP` | A prop the composition does not take (`unknown prop 'color' for title; accepted: text, subtitle, accent`), an empty text, a colour that is not `#rrggbb`, or a missing required prop. | Use the accepted list; colours are `#rrggbb`. |
| nothing rendered | The Remotion sidecar failed: no `node`/`npm`, or it exited 0 having written nothing. | `rein doctor` names the sidecar; fix the sidecar before blaming the timeline. |

## The agent

| Code | What it means | What to do |
|---|---|---|
| `NO_API_KEY` | `REIN_API_KEY` is not set. Exits 2. | Set `REIN_API_KEY` and, for a non-OpenAI provider, `REIN_BASE_URL`/`REIN_MODEL`. `TOKENHARBOR_API_KEY` still works as an alias. |
| `API_ERROR` | The provider refused: 401 bad key, 402 no balance, 404 no such model, 429 rate limit. | The body is kept for debugging; the hint names the setting (`REIN_API_KEY` or `REIN_MODEL`). |
| `API_UNREACHABLE` | No connection to `base_url`. | Check the URL and the network. |
| `API_BAD_RESPONSE` | The provider returned something that is not a chat completion. | Usually the base URL points at a non-API page. |
| `STEP_LIMIT` | The run hit `--max-steps` with work left. | Raise `--max-steps`, or narrow the prompt; nothing is lost, the edits so far are in the log. |
| `AGENT_BUSY`, `AGENT_FAILED` | A run is already in progress, or the run crashed. | Wait, or read the message. |

`rein agent` in a script stops with `stdin is not a terminal; pass --auto`; `--auto`
applies edits without a live approval step. Pointing `REIN_API_KEY` at a bogus
value against a local pool is the free way to see the 401 path.

## The editor

`NO_PROJECT` (409 on a project route with nothing open), `PROJECT_NOT_FOUND`,
`PROJECT_UNREADABLE`, `JOB_RUNNING` (an index or render is already going),
`EDIT_FAILED` (the edit raised), `COMMENTS_UNREADABLE`, `NO_COMMENT`,
`NO_NAME`, `NO_PATH`. Open a project from the start screen, or wait for the job.

## Refusals that are not bugs

- **`TRANSITION_NO_HANDLE` on freshly imported footage.** A first cut uses
  `media.start`/`media.end`, so the join sits exactly at the edge of both files
  and a dissolve has no frames to blend. Trim first — set `source_out` of the
  outgoing clip and `source_in` of the incoming one in `project.json` (or in the
  inspector) — then the dissolve lands: `take-b: dissolve 0.500s centred on the
  cut at 3.700s`.
- **`FROZEN_SPAN` on a still.** A held frame, a slide or a static graphic is
  frozen by definition; under five seconds it is a warning.
- **`SIZE_MISMATCH` on `--proxy`.** 360p is the point.
- **A project with no tracks validates `OK`.** `rein validate` checks the
  document it was given; it does not prove the file is a project. A stray JSON
  file with a `name` returns `OK (1 warning)`.

Design decisions behind these rules: [`design.md`](design.md). The ops, anchors
and log format: [`protocol.md`](protocol.md). What an agent may call: `rein manual`.
