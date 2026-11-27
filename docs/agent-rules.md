# Agent rules for the rein repo

Read this, `PROGRESS.md`, and `docs/design.md` before touching the edit path.
This repo is a Python harness for LLM video editing: integer-frame timeline,
validated ops with exact inverses, an append-only op log, a Whisper/FTS media
index, an FFmpeg renderer, an MCP server, and a React + Tauri editor. The model
decides *what*; rein owns *how*. Distribution name is `rein-video` (the name
`rein` is taken on PyPI); the command is `rein`.

## What to work on

`PROGRESS.md` is the queue. Take the first unchecked item that is not
`[BLOCKED]`, do only that, and tick it when it is verified. `PROJECT_STRATEGY.md`
is the reasoning behind the queue; `## Blocked on Ruturaj` is human work and must
not be attempted by an agent.

No new features, no new CLI verbs, no new agent tools unless the queue item says
so. The surface already outgrows the tests.

## Verify before saying it works

```sh
cd ~/Documents/Hermes/rein
.venv/bin/python -m pytest -q                                            # ~50s
env -u REIN_API_KEY -u TOKENHARBOR_API_KEY .venv/bin/python -m pytest -q # as CI sees it
```

The suite fakes media through `probe_fn`, so it never proves a render. Anything
touching render, graphics, captions, or the app also needs the real CLI on
synthetic footage (free, no model calls):

```sh
ffmpeg -f lavfi -i "testsrc2=size=960x540:rate=30:duration=4" -f lavfi -i "sine=duration=4" \
  -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest /tmp/take.mp4
.venv/bin/rein new /tmp/film --media /tmp/take.mp4 --size 960x540
.venv/bin/rein render /tmp/film/project.json -o /tmp/film/out.mp4
.venv/bin/rein look /tmp/film/project.json --file /tmp/film/out.mp4
```

"Exists and is non-empty" is the floor, not the check. Never run `rein agent`
against a paid model to prove something a unit test can prove.

## House style

- Docstrings explain *why* (the constraint that made the code look like this),
  not what the line does.
- Errors carry a stable code plus a hint that says what to do next. Stable codes
  are a public contract; tests assert the code, not the message.
- Write tests in the module's own file, with that file's `fake_probe`. Assert
  validator refusals by code.
- Commit voice: imperative subject under ~70 characters, body explains why the
  old behaviour was wrong. No emoji, no "update", no changelog filler.
- Keep `CHANGELOG.md`'s `[Unreleased]` section honest for anything user-visible.

## Findings you may not fix

A writer that is forbidden to add features still learns things. Do not drop them:
append a numbered item to `PROGRESS.md`'s `## Queue` in the same commit, with
one line of evidence (the command and what it printed), and say so in your
report. A defect nobody wrote down is a defect the next run has to rediscover.

Then continue with your own step. Filing is not scope creep; silence is.

## Never

- `git push --force`, `git commit --no-verify`, `git tag`, publishing to PyPI, or
  changing the repo's visibility.
- Touching `.env`, real keys, or anything in `~/.rein/` that belongs to the user.
- Leaving `main` with a red suite. If an attempt fails twice, revert it
  (`git checkout -- .`) and append what you learned to `PROGRESS.md`.
- Editing `PROJECT_STRATEGY.md`'s judgements to make the plan look better.

## Where things are

`create.py` front door · `ops.py` mutations and inverses · `session.py`
validate-before-write, log, undo · `resolver.py` anchors to frames ·
`validator.py` issue codes · `look.py` contact sheet and render check ·
`indexer.py` transcript/shots/silences/beats · `render.py` EDL to FFmpeg ·
`preview.py` the served workspace (~2,500 lines, least modular file) ·
`mcp_server.py` + `timeline_tools.py` the agent surface · `cli.py` verbs ·
`app/src` the editor (needs `cd app && npm run build` into the committed
`src/rein/app_dist/`).
