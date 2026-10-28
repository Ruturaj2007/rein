# The harness

rein exists because a language model should decide *what* the edit is, not compute *when* anything happens. The model reads a compact map of the media and proposes clip-level changes; rein resolves every anchor to integer frames, validates the whole timeline, writes it atomically, and renders it. The model never sees pixels and never writes a timestamp it made up.

This is the v0.3 design. The index that feeds the model is described in [index.md](index.md).

## Layers

```
project.json ──► resolver ──► validator ──► renderer (FFmpeg)
     ▲              ▲             ▲
     │              └── .rein/index.sqlite (word/shot anchors)
     │
  EditSession ◄── timeline tools ◄── agent loop (OpenAI-compatible)
     │                ▲
     │                └── MCP stdio (external clients)
     ├── .rein/ops.jsonl (append-only history + inverses)
     └── preview server (localhost dashboard)
```

| Module | Responsibility |
|---|---|
| `models.py`, `project.py` | pydantic schema and project loading |
| `resolver.py`, `source_index.py` | anchors → integer frames |
| `validator.py` | semantic checks, stable issue codes and hints |
| `render.py` | EDL → FFmpeg filtergraph |
| `index/` | transcript, sentences, silences, shots, chapters, frames |
| `ops.py` | pure timeline mutations and their inverses |
| `session.py` | validate-before-write edits, op log, undo |
| `timeline_tools.py` | tool surface for the model (reads + edits) |
| `agent.py` | chat-completions loop and prompt contract |
| `preview.py` | read-only localhost dashboard and proxy renderer |
| `mcp_server.py` | JSON-RPC tools over stdio |

## Invariants

1. **Integer frames.** All timeline math happens in frames at the project fps. Seconds exist only at the edges (parsing, rendering).
2. **The model selects, the harness computes.** Tool arguments are anchors — names from the index, not numbers the model invented.
3. **Validate before write.** An edit is applied to a copy, schema-checked, and fully validated. If anything fails, `project.json` is untouched.
4. **The log is the history.** `project.json` is current state; `.rein/ops.jsonl` is append-only. Every record carries the forward op, its exact inverse, author, and sequence number.
5. **Undo is an edit.** Undo applies the last inverse and appends that as a new record. History stays linear and attributable; nothing is rewritten.
6. **Approval after validation.** A human is asked only about edits that would actually succeed, so a decline always means a real editorial choice, not a typo.
7. **No silent overwrites.** Every apply re-reads `project.json` and the log first, so concurrent edits from another author are seen rather than clobbered.
8. **The model never retries a decline.** `DECLINED` is a decision, not an error to work around.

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
| `+0.5s`, `-2f`, `+100ms` | offset suffix | any anchor |

Source anchors are media-qualified: `word:a:342.start` is only valid inside a clip whose `media` is `a`. Using one in a timeline position is `SOURCE_ANCHOR_POSITION`; a mismatch is `SOURCE_ANCHOR_MEDIA`; no index is `ANCHOR_NO_INDEX`; a missing address is `UNKNOWN_SOURCE_ADDRESS` or `INDEX_NO_MEDIA`.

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
                              └─ append {seq, ts, author, op, args, inverse}
```

Ops are small and composable: `add_clip`, `remove_clip`, `trim_clip`, `move_clip`, `set_audio`, `set_markers`. `ops.py` knows nothing about files or people; `session.py` adds freshness, validation, approval, persistence, and attribution.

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
| `get_timeline` | tracks, clips, resolved start/end, source bounds, anchors, markers, duration |
| `get_digest` | chapters and counts for indexed media |
| `search_transcript` | word matches with addresses |
| `get_context` | sentence and neighbours around a word address |
| `get_shots` | shot spans and shot addresses |
| `get_silences` | silences, longest first |
| `view_frames` | filmstrip image path around a timestamp |

Edits (all go through `EditSession.apply`): `add_clip`, `trim_clip`, `move_clip`, `remove_clip`, `set_audio`, `set_marker`, `remove_marker`, `undo`. `finish` ends the session.

The same schemas feed OpenAI tool calling and MCP. `tool_schemas(include_edits=False)` is the read-only surface exposed by `rein mcp --read-only`.

## Agent loop

`rein agent project.json "prompt"` runs one session:

1. Build the system prompt: rules plus current timeline and index digest as JSON.
2. Send the user prompt with the tool schemas.
3. Execute each tool call through `ToolBox`; append the assistant message and one `tool` message per call with the JSON result.
4. Repeat until `finish`, a text-only reply, an error, or `max_steps`.

The system prompt states: never invent timestamps or ids; read before editing; prefer word/shot anchors; one small edit per call; use error codes and hints to correct; do not retry declined edits; call `finish` with a summary.

Loop-level errors: `NO_API_KEY`, `API_UNREACHABLE`, `API_ERROR` (HTTP status and first 500 bytes), `API_BAD_RESPONSE`, `BAD_JSON` (tool arguments did not parse), `EMPTY_RESPONSE`, `STEP_LIMIT`.

Provider: any OpenAI-compatible chat-completions endpoint. Defaults are TokenHarbor (`https://tokenharbor.ai/v1`) with `deepseek-v4.1-flash`. Credentials come only from `TOKENHARBOR_API_KEY` in the environment or a gitignored `.env`; the key is never logged, stored in the project, or sent anywhere except the configured base URL.

Approval modes in the CLI: `y` apply, `n` decline (becomes `DECLINED`), `a` apply all remaining, `q` end the session. `--auto` applies everything. Validation still runs in every mode.

## Preview

`rein preview` is a stdlib `ThreadingHTTPServer` on localhost. The page polls `/api/state` at 1.5 s. The state includes resolved timeline, errors, warnings, the last ten edits, and preview status.

A background renderer rebuilds a 360p proxy when the project signature `(mtime_ns, size)` changes. Renders go to a temp file and are moved into place, so readers never see a partial MP4. The route supports `Range`/206 for seeking, and a poster JPEG extracted at 0.2 s avoids a blank first paint. Status is one of `idle`, `rendering`, `ready`, `error`, `invalid`; invalid projects report validator issues instead of a video.

Preview renders are disposable: `.rein/preview/` can be deleted at any time. v0.3 is read-only by design; edits from the page arrive in v0.4 with the same `EditSession` underneath.

## MCP

`rein mcp project.json` speaks newline-delimited JSON-RPC 2.0 over stdio, protocol `2024-11-05`, with no SDK. Supported methods: `initialize`, `ping`, `tools/list`, `tools/call`; notifications are ignored; unknown methods return `-32601`, malformed JSON `-32700`. Tool results are text content containing the JSON payload, with `isError` set from `ok`. MCP edits are authored `agent` and validated exactly like built-in loop edits.

## Gaps

- The agent loop has been tested against a scripted client, not a live TokenHarbor call from this repo (no key in the dev environment).
- One video track and at most one additional audio track.
- The op log has no compaction or file lock; it assumes one writer at a time. Last-writer freshness is checked per edit, not per session.
- Proxy preview re-renders the whole timeline; no incremental rendering.
- Captions, speed changes, transitions, beat grids, and Remotion compositions are not implemented.
