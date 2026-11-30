# The harness

rein exists because a language model should decide *what* the edit is, not compute *when* anything happens. The model reads a compact map of the media and proposes clip-level changes; rein resolves every anchor to integer frames, validates the whole timeline, writes it atomically, and renders it. The model never sees pixels and never writes a timestamp it made up.

This is the v0.11 design — the same edit path since v0.3, with speed, beats, captions, fades, ducking, cross-dissolves and wipes, layered overlays, procedural graphics, dead-air and filler tightening, and a preview-hosted agent on top. The index that feeds the model is described in [index.md](index.md).

## Layers

```
project.json ──► resolver ──► validator ──► renderer (FFmpeg)
     ▲              ▲             ▲            ▲
     │              └── .rein/index.sqlite      └── .rein/captions.srt
     │                  (word/shot/beat anchors)      (captions.py cues)
     │
     │                  graphics/ (Remotion) ──► .rein/graphics/<sha256>.webm
     │
  EditSession ◄── timeline tools ◄── agent loop (OpenAI-compatible)
     │                ▲                    ▲
     │                └── MCP stdio        └── AgentRun (thread in preview)
     ├── .rein/ops.jsonl (append-only history + inverses)
     ├── .rein/comments.json (review notes, readable and writable by the agent)
     └── preview server (localhost dashboard, editor, notes, agent approvals)
```

| Module | Responsibility |
|---|---|
| `models.py`, `project.py` | pydantic schema (including clip `speed`, fades, `duck_db`/`duck_pad`, `transition_in`/`transition_kind`, overlay `x`/`y`/`scale`/`opacity`, and graphic `composition`/`props`/`duration`) and project loading |
| `resolver.py`, `source_index.py` | anchors → integer frames, speed → timeline duration, transition seconds → frames, base/overlay/graphics track order, graphic content hash and cache path |
| `validator.py` | semantic checks, stable issue codes and hints; layer layout, base-track, transition-on-overlay, graphic prop and one-graphics-lane rules |
| `render.py` | EDL → FFmpeg filtergraph, `setpts`/`atempo` for speed, `fade`/`afade`, gated `volume` for ducking, `xfade`/`acrossfade` for transitions, `overlay`/`amix` for layers and graphics, `mov_text` subtitles |
| `compositions.py` | built-in Remotion composition registry, prop validation, render payload and content hash |
| `graphics.py` | Remotion sidecar invocation, transparent WebM cache, graphic probe backfill |
| `captions.py` | indexed sentences → cues in timeline time, SRT/VTT/JSON |
| `duck.py` | indexed sentences → speech windows in timeline time, padded and merged per music clip |
| `cuts.py` | indexed silences and filler words → kept/dropped source spans per clip, and the index rows behind them |
| `indexer.py` | transcript, sentences, silences, shots, chapters, beats, frames |
| `ops.py` | pure timeline mutations and their inverses |
| `session.py` | validate-before-write edits, op log, undo |
| `comments.py` | `.rein/comments.json` notes with resolve state |
| `tools.py`, `timeline_tools.py` | read tools and the tool surface for the model (reads + edits) |
| `agent.py` | chat-completions loop and prompt contract |
| `agent_run.py` | the same loop hosted in a thread, with queued approvals |
| `preview.py` | localhost dashboard: proxy render, beat overlay, editing UI, notes, agent |
| `mcp_server.py` | JSON-RPC tools over stdio |

## Invariants

1. **Integer frames.** All timeline math happens in frames at the project fps. Seconds exist only at the edges (parsing, rendering).
2. **The model selects, the harness computes.** Tool arguments are anchors — names from the index, not numbers the model invented.
3. **Validate before write.** An edit is applied to a copy, schema-checked, and fully validated. If anything fails, `project.json` is untouched.
4. **The log is the history.** `project.json` is current state; `.rein/ops.jsonl` is append-only. Every record carries the forward op, its exact inverse, author, sequence number, and optionally a one-line `note` that describes the edit for a human.
5. **Undo is an edit.** Undo applies the inverse of the newest record that is still live and appends that as a new record carrying `undoes: <seq>`, the record it rolled back. Nothing is rewritten; history stays linear and attributable, and pressing undo twice steps back two edits instead of toggling one.
6. **Approval after validation.** A human is asked only about edits that would actually succeed, so a decline always means a real editorial choice, not a typo.
7. **No silent overwrites.** Every apply re-reads `project.json` and the log first, so concurrent edits from another author are seen rather than clobbered.
8. **The model never retries a decline.** `DECLINED` is a decision, not an error to work around.
9. **Source time is media time.** `source_in`/`source_out` always address the footage; `speed` changes how long that range occupies the timeline, never where the cut lands. Captions, the preview's beat overlay and the inspector's in/out fields all divide or multiply by the same factor, so a 2x clip shows the same source range and the same words as its 1x version.
10. **A transition is centred on the cut.** `transition_in` on the incoming clip blends over `d` seconds: `d/2` before the cut and `d/2` after it, drawn from handle frames on both sides of the join. The cut stays exactly where the resolver put it and the timeline keeps its length — a transition changes what the frames at the join look like, never where the join is.
11. **Layers composite in track order.** The first video track is the full-frame bed; every later video track is stamped over it, clip by clip, in track order, for exactly each clip's timeline span. A clip's `x`/`y`/`scale`/`opacity` are its layout, not a cut: they never move a timeline boundary, and two layers may freely share time while clips within one track may not. Transitions belong to the bed, because an overlay is composited rather than joined to what precedes it.
12. **A graphic is a composition, not a file.** A graphic clip stores a composition id and props; the transparent WebM is a cache entry keyed by `sha256({version, composition, durationInFrames, fps, width, height, props})` with canonicalised props. The same graphic at the same duration, fps and canvas always maps to the same cache path, and a prop change is a new hash and a new render rather than an in-place edit of pixels. Graphics sit above every video layer, carry no audio, and have no source range to trim.

## Anchors

Anchors appear in `timeline_start`, `source_in`, and `source_out`.

| Form | Meaning | Where |
|---|---|---|
| `"1.5s"`, `"1m30s"`, `"00:01:23.400"`, `"90f"` | absolute time | anywhere |
| `"media.start"`, `"media.end"` | source media bounds | source bounds |
| `"marker:drop"` | named marker | timeline positions |
| `"clip:c1.end"` | another clip's timeline position | timeline positions |
| `"auto"` | right after the previous clip | timeline positions |
| `"word:a:342.start"`, `"word:a:342.end"` | word time from the index | source bounds only |
| `"shot:a:12.start"`, `"shot:a:12.end"` | shot boundary from the index | source bounds only |
| `"beat:a:12.start"`, `"beat:a:12.end"` | beat of the media's tempo grid | source bounds only |
| `+0.5s`, `-2f`, `+100ms` | offset suffix | any anchor |

Source anchors are media-qualified: `word:a:342.start` is only valid inside a clip whose `media` is `a`. Using one in a timeline position is `SOURCE_ANCHOR_POSITION`; a mismatch is `SOURCE_ANCHOR_MEDIA`; no index is `ANCHOR_NO_INDEX`; a missing address is `UNKNOWN_SOURCE_ADDRESS` or `INDEX_NO_MEDIA`. Markers reject all source anchors (`MARKER_REF`) because they are timeline objects.

## Edit path

```
tool call ─► ToolBox.call ─► EditSession.apply
                              ├─ load project + log (freshness)
                              ├─ build_inverse(doc, op, args)
                              ├─ apply_op(copy, op, args)
                              ├─ pydantic validate
                              ├─ validate timeline (probe media)
                              ├─ approve? (human, optional)
                              ├─ atomic replace project.json
                              └─ append {seq, ts, author, op, args, inverse, note?}
```

Ops are small and composable: `add_clip`, `remove_clip`, `trim_clip`, `trim_head`, `move_clip`, `set_speed`, `set_audio`, `set_fade`, `set_duck`, `set_transition`, `set_layout`, `set_markers`, `replace_clips`. `ops.py` knows nothing about files or people; `session.py` adds freshness, validation, approval, persistence, and attribution. Each inverse is computed from the document *before* the forward op runs, so undo restores the exact previous bounds — including a `set_speed` that changes every downstream duration.

`replace_clips` is the one op that rewrites a whole track at once, and the two tightening tools — `cut_silences` and `cut_fillers` — are its only callers so far: a tighten that splits one clip into ten sub-clips is a single record, a single approval and a single undo rather than ten of each. An empty clips list is valid (a clip that is nothing but pause disappears), and the inverse carries the list the track held before. Because a bulk edit's arguments are no longer a readable sentence, `EditSession.apply` takes a `note` — one line of prose that `rein log`, `rein undo` and the preview's History feed show instead of the argument blob. Notes are descriptive, never load-bearing: undo replays the inverse, and an undo of a noted edit records `undid <note>`.

Failure shape:

```json
{"ok": false,
 "error": {"code": "TRACK_OVERLAP", "message": "...", "hint": "..."},
 "errors": [{"code": "...", "path": "...", "message": "...", "hint": "..."}]}
```

`errors` is present for timeline validation and lists every issue, so the model can fix more than the first one. Session-level refusals use `PROJECT_UNREADABLE`, `LOG_UNREADABLE`, `SCHEMA`, `DECLINED`, `NOTHING_TO_UNDO`, `NO_TRACK`, `NO_CLIP`, `DUP_CLIP_ID`, `BAD_ARGS`.

## Tool surface

Reads (delegate to the index and timeline; no side effects):

| Tool | Returns |
|---|---|
| `get_timeline` | tracks, clips, resolved start/end, source bounds, speed, anchors, markers, duration |
| `get_digest` | chapters, beat counts and tempo, fillers and silence counts per media |
| `search_transcript` | word matches with addresses |
| `get_context` | sentence and neighbours around a word address |
| `get_shots` | shot spans and shot addresses |
| `get_silences` | silences, longest first — and the pause list `cut_silences` will act on |
| `get_beats` | beat grid: tempo, beat length, confidence, and up to `limit` beat addresses |
| `get_comments` | open and resolved review notes with the time they were pinned at |
| `view_frames` | filmstrip image path around a timestamp |
| `list_compositions` | built-in graphic compositions, their props, defaults and limits |

Edits (all go through `EditSession.apply`): `add_clip`, `trim_clip`, `trim_head`, `move_clip`, `remove_clip`, `set_speed`, `set_audio`, `set_fade`, `set_duck`, `set_transition`, `set_layout`, `add_graphic`, `set_graphic`, `cut_silences`, `cut_fillers`, `set_marker`, `remove_marker`, `undo`. Note tools (`add_comment`, `resolve_comment`) write `.rein/comments.json` instead of the op log — a note is review state, not a timeline mutation, so it must not appear in undo. `finish` ends the session.

`add_clip` also accepts `speed`, and every read tool that returns a clip returns its speed and fades, so the model can reason about duration changes before it proposes them. `set_audio` is gain-only and audio-only; `set_fade` sets `fade_in`/`fade_out` in seconds on any clip kind; `set_duck` sets `duck_db`/`duck_pad` on an audio clip and refuses up front when the project has no indexed speech to duck under (`NO_SPEECH_TO_DUCK`) — a silent promise is worse than an error, because the render would simply ignore the field.

`set_transition` sets `transition_in` (seconds) and/or `transition_kind` (`dissolve` or `wipe`) on the incoming clip of a butt-joined cut. Validation is deliberately strict, because a transition that cannot render is worse than none: the cut must be exact (`TRANSITION_NOT_JOINED`, including a transition on the first clip, which has nothing to blend from), the blend must be at least two frames and no longer than either clip (`TRANSITION_TOO_SHORT`, `TRANSITION_TOO_LONG`), neither edge may also carry a fade (`TRANSITION_FADE_CONFLICT` — two ramps on the same half-second are not a look), and both sides need unused frames: the outgoing clip must have room after its out point and the incoming clip before its in point (`TRANSITION_NO_HANDLE`, with a hint naming the clip to trim). Handles are `ceil(frames × speed)` source frames, the same arithmetic the renderer uses, so a validated transition always has frames to draw from. `transition_in: 0` removes the blend; undo restores the previous duration and kind.

`set_layout` sets any of `x`, `y` (canvas pixels, whole numbers — a fraction is refused rather than truncated), `scale` (width as a fraction of the canvas, `0 < scale ≤ 4`) and `opacity` (`0…1`) on a video clip. The validator decides where the field is meaningful: the first video track is the full-frame bed, so a laid-out clip there is `LAYOUT_ON_BASE`; a transition on a later track is `TRANSITION_ON_OVERLAY`; an empty first video track is `BASE_TRACK_EMPTY`. Layout is captured in the inverse like every other field, so undo restores the old corner, size and alpha, and tightening carries it onto every sub-clip because the split copies the clip document.

`list_compositions` is the registry the model reads before naming a graphic: `title` and `lower-third`, each with prop types, required flags, lengths, defaults and enum values. `add_graphic` normalises the props, generates the clip id and creates the `graphics` lane on first use, keeping it above the picture tracks; the lane is a track, so undoing the first graphic removes the clip and leaves the lane empty rather than deleting it. `set_graphic` replaces `props` as a whole object (the model is told to pass the full set) and can change `composition` or `duration`. Graphics have no `source_in`/`source_out`: `trim_clip`, `trim_head` and `set_speed` refuse them with a hint naming `set_graphic duration`. `set_layout` and `set_fade` work on a graphic like any other clip, and the inverse of every graphic op is a plain timeline inverse, so history stays uniform.

`cut_silences` is one of the two edits that read the index and write the timeline: it takes indexed pauses of at least `min_gap`, keeps `pad` seconds around each, and replaces the track's clips with the speech that survives. It takes a track and an optional `clip_id`, and returns the per-clip report (segments left, spans removed, seconds removed) plus the note that goes in the log. A track with no indexed pause long enough is not an error and not an edit: it returns `nothing cut: ...` with a hint to check `get_silences` or lower `min_gap`, and writes no record — reporting success for an edit that changed nothing would teach the model that tightening is idempotent in a way that costs nothing to check. A transition rides on the sub-clip that inherits the original head, clamped to that sub-clip's length; every generated sub-clip starts on a hard cut, because a splice inside a pause has nothing on the other side of it to blend from.

`cut_fillers` is its twin over the `words` rows the index already flagged (`is_filler`, a hesitation normalised to `uh`/`um`/`er`/`ah`/`hmm` and their spellings). Two details are deliberate. The span is rounded outwards to whole frames — floor at the start, ceil at the end — because nearest-rounding a 80 ms word at 10 fps can leave most of its onset in the render, and a half-heard "um" is worse than a frame of extra air. And the report names the *normalised* word rather than the transcript token, so a cut reads `("ah", "um")` whether ASR wrote `Um,` or `um`. Refusals mirror `cut_silences`: no flagged word, or nothing inside the kept ranges, is a `nothing cut: ...` note with no record. `pad` is capped at 0.25 s for fillers, with a hint explaining that word timings are only accurate to about 50 ms.

`rein tighten --what both` is the human CLI over both tools: pauses first, fillers second, as two records and therefore two undos. `--clip` with `--what both` is refused, because the pauses pass rewrites the clip's id before the fillers pass could look it up.

The same schemas feed OpenAI tool calling and MCP. `tool_schemas(include_edits=False)` is the read-only surface exposed by `rein mcp --read-only`.

## Agent loop

`rein agent project.json "prompt"` runs one session:

1. Build the system prompt: rules plus current timeline and index digest as JSON.
2. Send the user prompt with the tool schemas.
3. Execute each tool call through `ToolBox`; append the assistant message and one `tool` message per call with the JSON result.
4. Repeat until `finish`, a text-only reply, an error, or `max_steps`.

The system prompt states: never invent timestamps or ids; read before editing; prefer word/shot/beat anchors; one small edit per call; use error codes and hints to correct; remove dead air with one `cut_silences` instead of trimming pause by pause; remove hesitations with one `cut_fillers`; soften a hard cut with `set_transition` without first trimming both clips flush to their media ends; treat the first video track as the bed and place later tracks with `set_layout`; read `list_compositions` before adding a title or lower third, and keep its text as props rather than baking words into footage; do not retry declined edits; call `finish` with a summary.

`AgentRun` hosts the identical loop in a thread for the preview server. It forwards events (tool calls, results, refusals, errors) into a snapshot the page polls, and its approval callback blocks on a queue the page feeds through `/api/agent/decision` — `y` (apply), `n` (decline), `a` (apply all) or `stop`, the same vocabulary as the CLI prompt. A decision for nothing (`NO_APPROVAL`) and an unknown decision (`BAD_ARGS`) are refused without touching the run. Nothing about the loop is preview-specific: same tools, same session, same op log, same attribution.

Loop-level errors: `NO_API_KEY`, `API_UNREACHABLE`, `API_ERROR` (HTTP status and first 500 bytes), `API_BAD_RESPONSE`, `BAD_JSON` (tool arguments did not parse), `EMPTY_RESPONSE`, `STEP_LIMIT`.

Provider: any OpenAI-compatible chat-completions endpoint, configured with `REIN_API_KEY`, `REIN_BASE_URL` and `REIN_MODEL`. When `REIN_BASE_URL` is unset it defaults to TokenHarbor (`https://tokenharbor.ai/v1`) with `deepseek-v4.1-flash`; `TOKENHARBOR_API_KEY` and `TOKENHARBOR_BASE_URL` remain aliases, and `--base-url` overrides the URL for one CLI run. Credentials come only from the environment or a gitignored `.env`; the key is never logged, stored in the project, or sent anywhere except the configured base URL.

Approval modes in the CLI: `y` apply, `n` decline (becomes `DECLINED`), `a` apply all remaining, `q` end the session. `--auto` applies everything. Validation still runs in every mode.

## Rendering

One filtergraph per timeline, built deterministically so the same `project.json` always produces the same command. Video clips are trimmed with `trim`/`setpts`, audio with `atrim`/`asetpts`; per-track mixes use `amix`. Speed is applied in the same pass: `setpts=(PTS-STARTPTS)/speed` for the picture and a chain of `atempo` filters for sound, because ffmpeg accepts only 0.5–2.0 per `atempo` stage — 4x becomes two 2.0 stages, 0.25x becomes two 0.5 stages.

`--captions` adds the SRT written by `captions.py` as a second input and maps it to a `mov_text` stream tagged `eng`. Soft subtitles were chosen over burn-in because the local ffmpeg build has no libass, and because a subtitle stream stays editable — a caption fix never forces a re-render of the picture.

Fades are applied inside the clip's own span: `fade=t=in:st=0:d=…` and `fade=t=out:st=<duration-fade_out>:d=…` on the picture, with `afade` over the same seconds on its sound and on the music track. Because the ramp never reaches past the cut, a dip to black is two clips each fading to their own edge — no overlap, so the timeline invariant and the resolver stay untouched.

A cross-dissolve or wipe is the complement: it does need frames from outside the cut, so each neighbour lends a handle. The incoming clip starts `ceil(head × speed)` source frames early and the outgoing clip runs `ceil(tail × speed)` past its out point, where `head = d/2` and `tail = d − d/2` in timeline frames. The trimmed streams are joined with `xfade=transition=fade|wipeleft:duration=d:offset=<rendered outgoing duration − d>` — the offset is where the incoming stream begins, so the blend starts `d/2` before the cut and ends `d/2` after it — and their sound with `acrossfade=d=…:c1=tri:c2=tri`. Every video and gap chain gets `settb=AVTB` so xfade and concat agree on a timebase, and the joins are folded left to right into `[vcat]`/`[acat]`: ten hard cuts and one dissolve are one filtergraph, not a special case. The handles are consumed at render time, so the file is the same length as the timeline — a 0.6 s dissolve in a 4.000 s cut renders 4.000 s, with the picture changing only in the 0.6 s around the join.

Layers are a second pass over the same graph. The bed is built exactly as above, then each overlay clip is prepared on its own chain: trimmed to its source bounds, retimed by speed, scaled to an even width `round(width × scale / 2) × 2` (height follows the aspect), converted to `rgba` with `colorchannelmixer=aa=<opacity>`, and time-shifted to `timeline_start` with `setpts=PTS-STARTPTS+start/TB`. Each one is stamped with `overlay=x=…:y=…:eof_action=pass:enable='between(t,start,end)'`: `eof_action=pass` keeps the bed visible after the overlay's stream ends instead of holding its last frame, and `enable` confines it to its own span. Fades on an overlay use `fade=…:alpha=1`, so the layer ramps out of transparency rather than painting a black rectangle over the bed. The bed is padded with black and silence to the project duration before this pass, so an overlay may outlast it. Overlay audio is trimmed and retimed on the same clock, delayed with `adelay` to its start, and all sound — bed, overlays, music — is summed with `amix=normalize=0` into `alimiter=limit=0.95`.

Graphics are materialised before the filtergraph is built. `materialize_graphics` walks the graphics lane; for each clip whose cache file is missing or empty it writes a canonical payload (`version`, composition, `durationInFrames`, fps, width, height, normalised props) and runs `remotion render … --codec=vp9 --pixel-format=yuva420p --image-format=png --muted`, then probes the result and backfills `timeline.probes`. FFmpeg opens those inputs with `-c:v libvpx-vp9`: VP9 carries alpha in side data that only libvpx decodes, and the native decoder would paint every transparent pixel black. The graphic chain then looks like any overlay — trim, scale, `format=rgba`, `colorchannelmixer=aa=<opacity>`, alpha fades, time shift — but it is appended after every video overlay, so graphics are always the topmost layer, and no audio chain is built for them. A cache hit never starts Node: a render on a machine with a warm `.rein/graphics/` needs only FFmpeg. The cache identity is the payload hash, so changing one word of text or the clip's duration is a different file and leaves the old entry reusable by any project that still matches it.

Ducking is one more gated filter on the music chain: `volume=-12.00dB:enable='between(t,1.750,2.850)+…'`. The windows arrive as `(start, end)` pairs in timeline seconds, derived by `duck.py` from the indexed sentences of the video track and mapped through each clip's source bounds and speed, so they follow a trim, a move or a speed change without being restated anywhere in `project.json`. `duck.py` pads each span before clipping it to the music clip and converts to the clip's own clock, because the chain resets timestamps with `asetpts=PTS-STARTPTS` before `adelay`. A negative `duck_db` with no windows is simply not rendered — the level stays where the gain put it.

## Preview

`rein preview` is a stdlib `ThreadingHTTPServer` on localhost. The page polls `/api/state` at 1.5 s. The state carries the resolved timeline (with per-clip speed, fades, `transition_in`/`transition_kind`, overlay `x`/`y`/`scale`/`opacity`, graphic `composition`/`props`/`duration`, and `duck_db`/`duck_pad` on audio clips), the composition registry, errors, warnings, the last ten edits with their notes, the beat grids of indexed media, the speech windows the last proxy render ducked under, review notes, the agent run snapshot, and preview status. A record with a note headlines it in the History feed ("Cut 6.9 s of dead air from 1 clip on v1") and falls back to a generated phrase like "Rewrote v1 · 10 clips" when there is none.

A background renderer rebuilds a 360p proxy when the project signature `(mtime_ns, size)` changes. Renders go to a temp file and are moved into place, so readers never see a partial MP4. The route supports `Range`/206 for seeking, and a poster JPEG extracted at 0.2 s avoids a blank first paint. Status is one of `idle`, `rendering`, `ready`, `error`, `invalid`; invalid projects report validator issues instead of a video.

Preview renders are disposable: `.rein/preview/` can be deleted at any time. Each server writes its snapshot under `.rein/preview/<port>/`, keyed to the port it bound, so several editors may open one project at once — a second `rein preview` on another port, the Tauri window, or a leftover server — without overwriting each other's proxy.

The page is also an editing surface. Selecting a clip in the timeline or the table opens an inspector; dragging a clip moves it, dragging its edges trims it; the inspector carries exact in/out/start, speed, fades for either kind, gain on audio, a Transition length and Blend kind on a bed clip that post `set_transition`, and X/Y/Scale/Opacity on an overlay clip that post `set_layout`. Selecting a graphic replaces in/out/speed with the composition's own props as labelled fields — enums become a picker, long text spans the row, colours use a hex placeholder — plus Duration, which posts `set_graphic`; its bar shows the composition and a one-line prop summary, its lane is tinted warm, and there are no trim handles because a graphic has no source range. Edits post to `/api/edit` (and `/api/undo`) as JSON and apply through the same `EditSession` as the CLI and the agent, authored `human`, so they land in the op log, undo, and re-render exactly like agent edits. *Cut pauses* and *Cut fillers* beside the Timeline heading post the selected clip — or the whole picture track when nothing is selected — to `/api/cut` with `what: "silences" | "fillers"`, which runs the matching tool server-side and flashes its note; a track with nothing to cut flashes the refusal instead of editing. `/api/state` carries the log with a `rolled_back` flag per record (some later record's `undoes` points at it) and a `can_undo` flag for the whole log, so the History feed strikes through reverted edits and the Undo button disables only when every edit has been rolled back. The server rejects non-JSON bodies (`415`), cross-origin requests (`403`, Origin must match Host), malformed bodies (`400`), and refused edits (`409` with the validator issue) — a `FADE_TOO_LONG` refusal leaves the project byte-identical.

Because timeline and source time diverge once speed is not 1, the UI does the same arithmetic as the resolver. Head drags and In-field edits convert a source-time delta into a timeline delta by dividing by speed, and the timeline duration shown in the ruler is the resolved duration, not the source span. Beat grids are drawn as hairline ticks inside each clip at `(beat - source_in) / speed` — positions in source time mapped to the timeline they now occupy, so a tick landing on a clip edge is a real rhythm cut. Fades draw as a short brightness ramp on the edge they belong to, sized in timeline seconds, so the ramp length matches what the render will produce. A transition draws as a hatched band on both sides of the join — `d/2` on the outgoing clip's tail and `d/2` on the incoming clip's head — because the blend lives on both of them; the band is drawn from the resolved duration, not the requested one, so a clamped sub-clip cannot show a blend it will not get. Duck windows draw as shaded bands across the music lane — the same padded spans the render gates its volume with, so what the page shows is what the mix does.

The React editor at `/app/` is the same contract over a different surface. Vite builds it into `src/rein/app_dist/`, which the preview server serves as static files: `/app` redirects to `/app/`, hashed files under `assets/` are immutable, extensionless routes fall back to `index.html`, and a missing build returns a 503 page carrying the npm build command. Serving it from the preview origin avoids CORS and keeps the page, `/api/*` and `/preview.mp4` on one host. The component tree mirrors the API: `App` polls state, `Timeline` draws clip boxes from the resolved timeline and commits `move_clip` / `trim_head` / `trim_clip` with explicit time strings, `Inspector` maps each field to one op, and `Activity` posts agent decisions and notes. A selected graphic mounts a Remotion `Player` with the composition and normalized props, so a prop edit redraws in place; the Player previews the composition alone, while the proxy MP4 stays the authority for the cut. The Tauri shell in `app/src-tauri` loads `<server>/app/`: it opens its window immediately, spawns `rein preview --no-browser` on a worker, waits up to five minutes for the port (a locked screen or a file-permission prompt can hold the child before it binds), points the window at it, and kills the child when the app quits. The project comes from `REIN_PROJECT`, the last project opened (remembered in `~/Library/Application Support/com.rein.editor/recent`), or a native **File → Open Project…** (⌘O) dialog. The shell resolves the CLI through `REIN_BIN`, the project's own `.venv/bin/rein`, the remembered CLI, `PATH`, common install locations, or the login shell, remembers the result, and gives the server a Finder-safe `PATH` so ffmpeg and node remain reachable; its output goes to `server.log` in the same Application Support directory. With no project, or after a refused start, the window shows a card with the shortcut and the log location rather than a terminal snippet alone. The shell declares an overlay title bar, a drag region in the top bar, and an Edit menu with cut/copy/paste/select-all but without Undo/Redo, so ⌘Z belongs to the op log rather than the webview. Closing the only window quits the app, which stops the server. It kills the server's process group, so an in-flight ffmpeg render does not outlive the window.

Two more surfaces share the same gateway:

- **Agent** (`/api/agent`, `/api/agent/decision`): starts an `AgentRun` on the project and relays queued approvals; the panel shows the event log, the pending edit with its arguments, and Apply/Decline/Apply all/Stop.
- **Notes** (`/api/comment`, `/api/comment/resolve`): pins a comment at the current playhead. Notes are read by the agent through `get_comments` and written through `add_comment`/`resolve_comment`, and they live in `.rein/comments.json`, outside the op log.

## MCP

`rein mcp project.json` speaks newline-delimited JSON-RPC 2.0 over stdio, protocol `2024-11-05`, with no SDK. Supported methods: `initialize`, `ping`, `tools/list`, `tools/call`; notifications are ignored; unknown methods return `-32601`, malformed JSON `-32700`. Tool results are text content containing the JSON payload, with `isError` set from `ok`. MCP edits are authored `agent` and validated exactly like built-in loop edits.

## Gaps

- The agent has been run live against TokenHarbor's free `deepseek-v4.1-flash:free` tier on a short narrated fixture; behaviour on long, messy real footage is still untested.
- At most one additional audio (music) track. Overlays are rectangle-in-rectangle pictures with no masks, corner radii or blend modes, and `x`/`y`/`scale`/`opacity` are static per clip — layout cannot be animated over time, so a moving picture-in-picture needs a pre-rendered asset.
- Graphics are two built-in compositions with static props and one lane. Motion is authored inside the Remotion component, not keyframed in the EDL; new compositions mean editing the sidecar's TypeScript and adding a registry entry in both places. The first render of each distinct graphic needs Node, Chrome and `npm install`, and changing any prop invalidates only that entry but still pays a fresh Remotion render. A video project that never uses graphics needs none of that.
- Overlay rendering is one `overlay` filter per clip in track order. Many simultaneous overlays mean a long filtergraph; there is no per-layer cache or GPU compositing.
- The op log has no compaction. Edits are serialized with a POSIX `flock` on `.rein/ops.lock`, which assumes a local filesystem (not NFS/SMB).
- Tightening leaves a hard cut at every new splice — that is what a jump cut is. The generated sub-clips carry no transition of their own; set one afterwards if the pause left handles on both sides.
- Proxy preview re-renders the whole timeline; no incremental rendering.
- `AgentRun` holds one run per server. Two browsers on the same preview can both see the pending edit, but only the first decision is used; a second is refused with `NO_APPROVAL`.
- Beat detection is a solo autocorrelation estimator: nothing corrects octave errors (a 60 bpm grid on a 120 bpm track is possible), and `strength` is the only confidence signal the agent gets. Speech yields weak, unreliable grids — read `strength` before cutting on beats.
- Captions are one style, one track, sentence-level. No word-by-word karaoke, no styling, no per-cue override in the project schema.
- Speed has no pitch preservation. `atempo` keeps tempo and stretches pitch bands; long dialogue at 2x+ sounds synthetic.
- Ducking is a hard knee on sentence spans: no look-ahead, no release curve, no per-band sidechain. Sentence boundaries are also coarser than breaths, so a bed can come back up mid-thought. It needs the transcript — with no index there is nothing to duck under, which is why `set_duck` refuses instead of writing a field the render would ignore.
- Review notes are plain text at a timecode. No attachment, no per-note region, no thread.
- The app previews one composition in isolation; it does not composite the whole timeline in the browser. The proxy MP4 remains the source of truth. The Tauri bundle is unsigned with no auto-update, and it is a shell, not a Python distribution: it needs a `rein` CLI it can find (a project's virtualenv, `REIN_BIN`, or an install on `PATH`). One window holds one project at a time, and switching restarts the preview server on the same port.
