# Drive rein from an MCP client

`rein mcp <project.json>` serves one project's timeline over MCP stdio:
newline-delimited JSON-RPC 2.0, protocol `2024-11-05`, no SDK. The 30 tools are
the ones `rein agent` loops over, minus the loop's own `finish` — so Claude
Desktop, Cursor, or a script of your own gets the same edit surface, with every
call going through `EditSession`: validated against the whole timeline, logged
with its inverse, undoable.

This page starts at an installed `rein` and a project. The install is the
README's clone block; a project is `rein new film --media take.mp4 --size
960x540`.

## Configure

```json
{
  "mcpServers": {
    "rein": {
      "command": "/absolute/path/to/rein/.venv/bin/rein",
      "args": ["mcp", "/absolute/path/to/film/project.json"]
    }
  }
}
```

Both paths should be absolute: a client starts the server in its own working
directory, and `project` is a required positional. One project per process:
start a second server for a second project. `--read-only` serves the 10 read
tools and leaves the 20 that write out of `tools/list`; a client that calls
`set_fade` anyway gets JSON-RPC `-32602 unknown tool: set_fade`.

## What the harness adds

**A refusal is a value, and the project does not move.** Asking `set_fade` for a
30-second fade on a 6-second clip returns

```json
{"ok": false, "error": {"code": "FADE_TOO_LONG",
 "message": "fade_in + fade_out is 30.000s but the clip is only 6.000s long",
 "hint": "shorten the fades or the clip"}}
```

and `project.json` is byte-identical before and after that call. The code is the
public part; [`troubleshooting.md`](troubleshooting.md) has the sentence for
every code.

**Every edit has an inverse.** `.rein/ops.jsonl` stores the forward op and the
args that undo it, so `undo` is one tool call. The example's trim logs

```json
{"op": "trim_clip", "args": {"source_in": "1s", "source_out": "media.end", ...},
 "inverse": {"op": "trim_clip", "args": {"source_in": "media.start", ...}}}
```

and the undo appends a second record carrying `"undoes": 1` instead of deleting
the first. History is append-only, and an undo has an inverse too.

**Anchors, not arithmetic.** Source bounds take `media.start`/`media.end`,
`word:`, `shot:` and `beat:`; timeline positions take seconds, `marker:` and
`clip:<id>`. The forms are in [`protocol.md`](protocol.md#3-anchors). The word
and shot forms need the media index — before `rein index`, the same trim is
refused with

```json
{"code": "ANCHOR_NO_INDEX",
 "message": "cannot resolve source anchor 'word:take:0.start': no media index found",
 "hint": "run `rein index <project.json>` first"}
```

## A working example

About twenty lines of Python against `film/project.json`, with `rein` on `PATH`:
open, edit, undo, render.

```python
import json, subprocess

server = subprocess.Popen(["rein", "mcp", "film/project.json"], text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE)

def tool(name, **arguments):                    # one JSON-RPC request, one reply
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": name, "arguments": arguments}}
    server.stdin.write(json.dumps(request) + "\n")
    server.stdin.flush()
    return json.loads(server.stdout.readline())["result"]

server.stdin.write('{"jsonrpc":"2.0","id":0,"method":"initialize","params":{}}\n')
server.stdin.flush()
server.stdout.readline()                        # drop the initialize reply

opened = json.loads(tool("get_timeline")["content"][0]["text"])["timeline"]
first = opened["tracks"][0]
print(opened["duration"], "s,", first["id"], first["clips"][0]["id"])   # 6.0 s, v1 take
print(tool("trim_clip", track="v1", clip_id="take",                     # edit: 1s..end
           source_in="1s", source_out="media.end")["isError"])          # False
print(tool("undo")["isError"], flush=True)                              # False
server.stdin.close(); server.wait()
subprocess.run(["rein", "render", "film/project.json", "-o", "film/cut.mp4"], check=True)
```

```sh
$ python3 example.py
6.0 s, v1 take
False
False
rendered /private/tmp/demo/film/cut.mp4
$ rein look film/project.json --file film/cut.mp4
cut.mp4: 960x540 @ 30.000fps, 6.000s (180 frames), h264, aac 48000Hz 2ch
  loudness -21.8 LUFS integrated, true peak -20.6 dBTP, range 0.0 LU
  the timeline is 6.000s at 960x540 @ 30fps
  180 frames scanned
OK
```

The two `False`s are `isError` from the reply envelope: the edit landed, and the
undo landed. Rendering is a separate process on purpose — MCP has no render
tool, because a render is a batch job over the finished timeline, not an edit.

## Limits

- One project per process, and no render or preview tool: render with
  `rein render`, check with `rein look --file` (both in
  [`quickstart.md`](quickstart.md)).
- `--read-only` filters `tools/list`. It is a tool-list filter, not a per-call
  permission.
- MCP edits are authored `agent` in the log, like the built-in loop's.
- The server keeps no state: every read and every edit re-loads the project, so
  a CLI command running beside it sees what landed.
- The whole edit model — frame-exact ops, inverse log, anchors, refusals — is
  [`design.md`](design.md); this page is only the door.
