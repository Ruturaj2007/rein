# Contributing

rein is a harness for LLM video editing: a deterministic timeline, a queryable
index of the footage, and an agent that edits through validated operations it can
explain. The design notes are in [`docs/design.md`](docs/design.md) — read the
invariants there before changing anything on the edit path, because they are the
reason the rest of it works.

## Get set up

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q
```

You need `ffmpeg` and `ffprobe` on `PATH` for anything that touches media, and
`rein doctor` will tell you what else this machine is missing. The suite runs
without any external service: media is faked through `probe_fn`, and the
graphics tests are the only ones that need Node and Chrome.

Two things in the suite are about *this machine* rather than about the code, and
they say so when they skip:

- `tests/test_index.py` needs macOS `say` to synthesise the speech it indexes.
- One test in it — that the planted filler words are found — measures what your
  voice and Whisper do with them, and is skipped unless `REIN_INDEX_EVAL=1`.
  It found both fillers on the machine the fixture was written on and none on a
  CI runner. The filler classifier itself is covered by a test that needs no
  model at all.

```sh
REIN_INDEX_EVAL=1 .venv/bin/pytest tests/test_index.py -q   # the quality gate
```

The React app previews titles with the components the Remotion sidecar renders
(`app/src/components/GraphicPreview.tsx` imports `graphics/src/Title.tsx`), so
`npm run build` in `app/` needs the sidecar's dependencies installed as well —
`cd graphics && npm ci` — or `tsc` fails on `remotion` and `react` before it ever
looks at your change.

```sh
.venv/bin/rein demo --dir /tmp/rein-demo   # synthetic footage, a project, a render
```

The editor app is a React + Vite frontend in `app/`, built into
`src/rein/app_dist/`. To work on it, rebuild after changing `app/src`:

```sh
cd app && npm install && npm run build    # then reload the page
```

## How to make a change

1. **Write the failing test first.** `tests/` is one file per module, with
   `fake_probe` fixtures so nothing hits ffmpeg. A change to the edit path needs
   a test that would fail without it.
2. **Keep the invariants.** All timeline maths is in integer frames at the
   project's fps. The model selects named anchors; the harness computes times.
   Every mutation is validated before it is written, and every mutation is
   recorded with its exact inverse and an author. Nothing is silently
   overwritten.
3. **One op, one inverse.** If you add an op, add its inverse in
   `ops.build_inverse` and its forward path in `ops.apply_op`, then decide
   whether it belongs in the agent's tool surface in `timeline_tools.py`. Arg
   names and op names are part of the agent-facing contract: keep them stable and
   self-describing.
4. **Say what it refuses.** Every refusal carries a stable issue `code`, a
   message about what went wrong, and ideally a `hint` about what to do instead.
   The hint is the whole difference between a harness and a wall.
5. **Run the suite** (`.venv/bin/pytest -q`) and, for anything on the render or
   preview path, render something real: `rein render` on `rein-demo` catches what
   unit tests cannot.
6. **Update `CHANGELOG.md`** under `## [Unreleased]`. Describe the change in
   terms of what a user can now do.

## Style

- Python 3.11+, `from __future__ import annotations`, type hints on public
  functions.
- Comments explain *why*, not what. If a rule exists because of a failure mode,
  name the failure mode.
- Small modules with one responsibility, named after it: `validator.py` validates,
  `resolver.py` resolves anchors to frames, `create.py` creates projects.
- No new runtime dependencies without a real argument for them. The current set
  is `pydantic`, `faster-whisper`, `numpy`, `pillow`, plus `ffmpeg` on `PATH`.

## Reporting a bug

Include the output of `rein doctor`, the project's `project.json` (redact paths if
you like), the op that failed, and what you expected instead. If it is about the
render, `rein inspect <project>` output is usually enough to see the disagreement.

## Known gaps

The README's last section lists what rein does not do yet, honestly and in
detail. It is a good place to find something worth fixing.
