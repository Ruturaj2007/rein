# Stranger docs checklist

The 4-week goal is *install → rendered cut with nobody's checkout*. Code is no
longer the obstacle; the obstacle is that every document in this repo assumes you
already have the repo. These steps are token-heavy and produce prose, which is
exactly what the leftover Pass quota should buy.

**Ownership rule, to stop two tracks writing the same page:** the executable
claims belong to other tracks — R9 owns "the README's first block works", P5 owns
"the install-to-cut path is real", R7 owns the release commands. This file owns
the *prose around them* and links to those, never re-states them.

- [x] **D1. README for someone who has never seen the repo.** 60 lines maximum:
      what it is in one sentence, the one command that installs it, the one command
      that cuts something, and one screenshot. Everything else moves to `docs/`.
      Acceptance: a reader who stops after the first screen knows whether to keep
      going — and the install line is the one R9 proves.
      **Closed 2026-11-28:** 59 lines. Install is the clone block (the line R9
      proves is still `pip install "rein-video[index]"`, named as unproven until
      the publish); the cut is `rein demo`, then `new`/`render`/`look` on your own
      files. The commands and the CPU/3.9 trap were run, not remembered — see the
      Log.
- [x] **D2. A quickstart with three real examples.** "Cut the silences out of a
      talk", "keep the best 60 seconds", "put a caption track on it" — each as a
      copy-pasteable block, each run at least once before it is written down, with
      the runtime and output size noted.
      **Closed 2026-11-28:** `docs/quickstart.md`, linked from the README's
      closing paragraph. All three run on one 141.6 s synthetic talk
      (macOS `say` over `testsrc2`, 960×540@30): tighten 141.6 → 89.5 s in 0.3 s
      and a 21 MB render in 6.1 s; `rein agent` on the free model 141.6 → 61.6 s
      in 3.7 min and a 14 MB render in 4.9 s; `--captions` gives 35 cues, a
      `mov_text` stream, 21 MB. Runtimes, sizes and every printed line in the
      page come from those runs — see the Log.
- [x] **D3. Troubleshooting from the code's own refusals.** Take every refusal
      code the product can emit (validator, `OpError`, `CreateError`,
      `GraphicError`, agent errors) and write the sentence a stranger needs: what
      it means, the most likely cause, the command that fixes it. This is the
      document that decides whether a stuck user files an issue or leaves.
      **Closed 2026-11-29:** `docs/troubleshooting.md`, linked from the README's
      closing paragraph. Ten tables grouped by where the code comes from —
      machine, `validate`, create/import, edit, anchors, `look --file`, index,
      graphics, agent, editor — one row per code with meaning and the command
      that clears it. The list comes from an AST sweep of the twelve error
      classes (227 raise sites); the twelve render-check codes carry their
      severity, because `[ERROR ...]` exits 1 and `[WARN ...]` exits 0. Every
      printed line in the page was produced by a run on 960×540 synthetic
      footage: 22 validator variants, the create/import refusals, the anchor
      refusals, nine deliberately broken renders, a corrupt and a stale index,
      a real 401 and a missing key. Three defects the runs exposed are in the
      queue (33–35) — notably `rein index` does not repair a corrupt index, so
      the page says to delete it.
- [x] **D4. The MCP page for a developer.** What `rein mcp` gives an agent that raw
      ffmpeg does not: validated ops, exact inverses, anchors. One working config
      snippet, one 20-line example that opens, edits, undoes and renders. Every
      command in it run once.
      **Closed 2026-11-30:** `docs/mcp.md` (linked from `docs/design.md`), 132
      lines — a client config, the 30-tool surface, three claims each with the
      refusal or log record a run printed (a 30 s fade on a 6 s clip leaves
      `project.json` byte-identical; undo appends a record with `"undoes": 1`; a
      `word:` anchor is refused with `ANCHOR_NO_INDEX` before `rein index`), then
      a 20-line Python script that opens (6.0 s, `v1`/`take`), trims to `1s`..
      `media.end`, undoes, and renders — `look --file` then says `OK` on the
      180-frame h264/aac output. No render tool exists over MCP, so the example
      shells out to `rein render`; the page says so rather than implying one.
      One claim in `troubleshooting.md` was false and is corrected in this
      commit: `--read-only` omits the edit tools, so a client sees `-32602
      unknown tool`, not the `READ_ONLY` code. A traceback found while writing
      the anchor paragraph is filed as queue 39.
- [x] **D5. "What rein is not."** Four short paragraphs: not a NLE, not
      text-to-video, not a Descript replacement, not a hosted service. Names the
      honest limits (no motion in the EDL, no loudness normalisation, no Windows
      app) so nobody installs it expecting the thing it does not do.
      **Closed 2026-11-30:** `docs/not.md`, linked from the README's closing
      paragraph (still 60 lines) and from `design.md`'s known gaps. Every claim
      is a run: `rein --help`, `rein render --help` and `rein place --help` exit
      0 with no grade/mask/keyframe/loudness verb; a 4 s sine at `volume=0.02`
      renders to `-55.8 LUFS` and `look --file` says `MIX_QUIET`, so the mix is
      not normalised; `rein preview --no-browser --port 8905` shows
      `TCP 127.0.0.1:8905 (LISTEN)`, never `0.0.0.0`; only `agent.py` makes an
      outbound request. The Windows claim comes from `tauri.conf.json`
      (`app`, `dmg`) and the CI matrix (Linux, macOS), not from a build.
- [x] **D6. The five-minute tour of the editor.** What the start screen, timeline,
      inspector and activity panel are for, with one screenshot each from the served
      app — the ability the wheel actually ships, and the one no document explains.
      **Closed 2026-12-01:** `docs/editor-tour.md`, linked from the README's closing
      paragraph (still 60 lines). One screen per surface plus the assembled editor:
      `docs/tour-start.png`, `docs/tour-timeline.png`, `docs/tour-inspector.png`,
      `docs/tour-activity.png`, `docs/tour-editor.png`, all captured from
      `rein preview` over `agent-browser` at 1440×1200 (2×), not mocked or cropped
      from a design. The page's three commands were run in order on three synthetic
      takes; the four screenshots come from that 16.4 s project with one title and
      two transitions. See the Log for the runs and a usage defect filed as queue 47.

## Log

One dated line per run: step, the page, and the commands in it that were executed.

> **Queue state (2026-12-02): empty.** D1–D6 are closed and this file has no
> unchecked step. The docs track does not invent its own pages — the weekly
> review refills this queue. Until then a docs run takes only a filed defect
> against a page this file already owns (like queue 50/51 below).

2026-11-28 D1 — `README.md`, 221 lines down to 59: one sentence, the install
block, `rein demo`, `new`/`render`/`look` on your own footage, one screenshot,
and links to `docs/` for everything else. Every command in it was run, from a
fresh `git clone` into an empty directory: `/opt/homebrew/bin/python3 -m venv
.venv && .venv/bin/pip install -e ".[index]"` (11.9 s), `export
PATH="$PWD/.venv/bin:$PATH"`, `rein doctor`, `rein demo` (1.0 s →
`rein-demo/out.mp4`, 5.000 s, 640×360, 412,658 B), `rein new film --media
take-a.mp4 take-b.mp4 --size 1920x1080`, `rein render film/project.json -o
film/cut.mp4`, `rein look film/project.json --file film/cut.mp4` (`OK`, exit 0),
`rein index film/project.json` (5.07 s for 5 s of footage), `rein preview
film/project.json --no-browser --port 8902` (302 → `/app/`, `/api/state`
`ready`). Three claims in the old page were false or unverifiable and are now
corrected: `pip install rein-video` (PyPI 404, repo private — named as an owner
action instead of shown as the install), `python3 -m venv` on a stock Mac
(`/usr/bin/python3` is 3.9.6 and its pip 21.2.4 fails the editable install with
"setup.py or setup.cfg not found", so the page names 3.11+ and that exact
symptom), and `rein demo`'s output location (`rein-demo/`, not the cwd). Filed
queue 19: the demo's own render trips `BLACK_SPAN` + `FROZEN_SPAN` in `look
--file`. Suite green before and after: 433 passed, 1 skipped, also under `env -u
REIN_API_KEY -u TOKENHARBOR_API_KEY`.

2026-11-28 D2 — `docs/quickstart.md`, three blocks, each run first. Footage: a
141.6 s 960×540@30 talk built from macOS `say -v Samantha -r 175` over
`testsrc2` (28 spoken sentences, 1.4 s gaps). (1) `rein new talk --media
talk.mp4 --size 960x540` (0.28 s), `rein index` (23.6 s → 322 words, 29
silences, 283 frames; a re-run on the unchanged project 0.03 s), `rein tighten
--track v1` (0.32 s → 28 clips, 89.533 s,
"cut 52.067 s"), `rein render` (6.1 s, 21 MB), `rein look --file` → OK,
−16.2 LUFS; `--min-gap 0.8 --pad 0.25` → 61.4 s cut, 80.2 s left; `rein undo`
restores the single 141.6 s clip; the same cut at 1920×1080 renders in 18.7 s to
47 MB. (2) `rein agent … --auto --model deepseek-v4.1-flash:free` (220.6 s →
61.567 s in six clips, anchored `word:talk:222.start` + 0.4 s dissolves),
`rein render` 4.9 s / 14 MB, `look --file` OK at −16.5 LUFS; the same prompt at
`--max-steps 12` stops at `STEP_LIMIT` with 24.4 s kept, which the page names.
(3) `rein render --captions` (7.5 s, 21 MB, streams `h264`/`aac`/`mov_text`),
`rein captions -o captions.srt` → 35 cues, 161 lines. Nothing in the page is
remembered that was not printed by one of those commands. Two findings filed as
queue 22 (a one-clip "keep only this part" pays for a refused `remove_clip`) and
23 (`tighten`'s "nothing cut" advises `min_gap` when the pauses are merely
outside the kept spans). README's closing paragraph now links the page, still 60
lines. No code changed.


2026-11-29 D3 — `docs/troubleshooting.md`, one row per refusal code, and every
row that shows printed output produced by a run. Codes came from an AST sweep of
the twelve error classes (227 raise sites) plus the twelve `look --file` codes;
commands run: `rein doctor`, `rein --help`, `rein new` (existing dir, missing
media, a text file, `--size 1920x1081`, `--fps 0`, audio only, a folder), `rein
add` (no files, missing file, unreadable file), `rein validate` on 22 hand-broken
variants (overlap, layout on base, empty base, transitions ×6, fades, kinds, ids,
layouts, gain, markers, sample rate), `rein validate` on a missing path, bad JSON
and `{"name":"x"}`, `rein new --force` to fix an odd size, `rein place` (bad
track, bad clip, base track), `rein transition` (first clip; and after trimming
both sides, which lands a 0.5 s dissolve), `rein graphic` (unknown composition,
empty text, unknown prop, `--list`), `rein index` (fresh, on a corrupt DB, on a
stale schema), `rein digest` (before any index, stale, corrupt), `rein render`
with `ffmpeg` off `PATH`, `rein agent` without a key, with a bogus key (a real
401) and without `--auto`, and `rein look --file` on nine deliberate breaks
(short, muted, hot, flash, frozen, black gap, mostly black, silent, 25 fps,
480×270) with their exit codes. Three findings filed as queue 33–35; the page
claims nothing the runs did not print. README still 60 lines.

2026-11-30 D4 — `docs/mcp.md`, a client config plus one script that opens, edits,
undoes and renders. Every line in the page came from a run on a 6 s 960×540
testsrc2/sine clip: `rein new film --media take.mp4 --size 960x540`; an MCP
stdio session (`initialize` → protocol `2024-11-05`, `tools/list` → 30 tools;
`--read-only` → the 10 read tools, `set_fade` → `-32602 unknown tool`);
`get_timeline` → `6.0 s, v1 take`; `trim_clip` `1s`..`media.end` then `undo`,
where `.rein/ops.jsonl` shows seq 1's inverse and seq 2 with `"undoes": 1`;
`set_fade fade_in=30` → `FADE_TOO_LONG` with `sha256 project.json` unchanged
(`f4fcca034ae6` before and after); `get_digest` → `INDEX_MISSING`;
`trim_clip source_in="word:take:0.start"` → `ANCHOR_NO_INDEX`; the 20-line
`example.py` → `6.0 s, v1 take`, `False`, `False`, `rendered …/film/cut.mp4`;
`rein look --file` → `OK`, 180 frames, −21.8 LUFS. No render tool exists over
MCP, so the example calls `rein render` and the page says why. Two corrections:
`troubleshooting.md`'s `READ_ONLY` row was false for `rein mcp --read-only`
(it is a tool-list filter, not a per-call refusal) and is fixed here; a
`clip:` anchor in a source bound escapes `resolve()` as a traceback
(`rein validate` on both `clip:take.end` and `clip:nope.end`) and is filed as
queue 39. Suite green: 438 passed, 1 skipped, also under
`env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`. README still 60 lines.

2026-11-30 D5 — `docs/not.md`, four "not this" paragraphs and three limits, each
claim backed by a run: `rein --help` (22 verbs, none for grade/mask/keyframe),
`rein render --help` (`-o`, `--proxy`, `--captions` only), `rein place --help`
(x/y/scale/opacity, nothing animated), `rein agent --help`; a 4 s 960×540
testsrc2+sine file with `volume=0.02` built by ffmpeg, then `rein new`, `rein
render`, `rein look --file` → `-55.8 LUFS`, `[WARN MIX_QUIET]`, `OK (1 warning)`,
exit 0; `rein preview /tmp/d5/film/project.json --no-browser --port 8905` with
`curl -s localhost:8905/api/state` (`ok: true`) and `lsof -nP -iTCP:8905` →
`TCP 127.0.0.1:8905 (LISTEN)`. The Windows claim is read off `tauri.conf.json`
(`targets: app, dmg`) and the CI matrix (ubuntu 3.11–3.13, macos 3.13) — no
Windows build was attempted. README's closing paragraph now points here and is
still 60 lines. Suite green both ways: 438 passed, 1 skipped.

2026-12-01 D6 — `docs/editor-tour.md`, five screenshots from the served editor:
`docs/tour-start.png`, `tour-editor.png`, `tour-timeline.png`, `tour-inspector.png`,
`tour-activity.png`. Footage: three 1280×720@30 testsrc2 takes (6/5/7 s, sine
audio), `rein new tour --media take-a.mp4 take-b.mp4 take-c.mp4 --size 1280x720`
(16.4 s after trims), `rein graphic tour/project.json --composition title
--props '{"text":"The five-minute tour","subtitle":"rein editor"}' --at 1s
--duration 4 --fade-in 0.4 --fade-out 0.4`, and two `rein transition` runs
(0.6 s dissolve on `take-b`, 0.6 s wipe on `take-c`) after a `trim_clip` batch on
both heads and the first tail — untrimmed clips refused `TRANSITION_NO_HANDLE`
on each side, which is the op working. Servers: `rein preview tour/project.json
--no-browser --port 8906` (proxy `ready` after ~20 s of polling
`curl -s localhost:8906/api/state`) and `rein preview --no-browser --port 8907`
with `HOME` on an empty directory so the start screen showed no recents (without
it the pytest tmp projects from the suite are listed — the known recents bug).
Screenshots were driven with `agent-browser open http://localhost:8906`,
`set viewport 1440 1200 2`, `click ".lane .clip:nth-child(2)"` and the History
tab; panel shots are element captures whose `scrollHeight` equals
`clientHeight` (no hidden scroll), and the images were read back with the local
vision model against the same DOM snapshot. Every command printed in the page
was run in that order; the only extra page claim is that `--no-browser` may be
dropped, which is `preview.py`'s own flag. `rein graphic --list` without a
project exits 2 demanding one, filed as queue 47. Suite green both ways:
441 passed, 1 skipped. README still 60 lines; no code changed.

2026-12-02 D1 follow-up — `README.md`, queues 50 and 51, the two defects the
verifier filed against D1's own page. (1) The install section said the repository
was private; `gh repo view Ruturaj2007/rein --json visibility,isPrivate` →
`PUBLIC private=false`, so the clause is gone. (2) The page had grown to 64 lines
after R10; the five-line Remotion-sidecar how-to became one sentence naming
`rein doctor`'s `sidecar` row, and `wc -l README.md` → 59. Every claim in the new
text was executed first, from a wheel built out of the checkout: `.venv/bin/python
-m build` (0, `rein_video-0.13.1-py3-none-any.whl` + sdist), `python -m venv` from
the project interpreter and `pip install dist/*.whl` (0), then from that venv
`rein --version` → 0.13.1, `rein doctor` → `sidecar  not shipped in the wheel
clone the repository, npm install in its graphics/ folder, set REIN_GRAPHICS_DIR`
plus `whisper not installed (optional index extra)`, exit 0; `rein demo` → 5.000 s,
412,658 B and `rein look --file` → `OK (2 warnings)` (the known BLACK_SPAN +
FROZEN_SPAN in queue 19); `rein new film --media take.mp4 --size 960x540`,
`rein render` → 4.000 s / 120 frames, `rein look --file` → `OK`. PyPI is still
`curl … pypi.org/pypi/rein-video/json` → 404, so "not on PyPI yet" stays. The
Blocked table's B1 ("make the repository public") is stale and is the owner's to
delete. Suite green both ways: 442 passed, 1 skipped, also under `env -u
REIN_API_KEY -u TOKENHARBOR_API_KEY`. README 59 lines, no code changed.

2026-12-02 D3 follow-up — `docs/troubleshooting.md`, queue 55: the Anchors table
gains `CLIP_ANCHOR_SOURCE`, the code queue 39's fix (`00ec786`, 11:30 today)
added when it stopped a `clip:` anchor from being read as a source frame. D3's
charter is one row per refusal code and the table ended at
`SOURCE_ANCHOR_POSITION`. Run first, on a 4 s / 960×540 `testsrc2`+sine take and
a 3 s second take: `rein new /tmp/d7/film --media take.mp4 take-b.mp4 --size
960x540` (exit 0, `first cut: 2 clip(s)`), `rein validate` → `OK`; a copy with
`take.source_out: "clip:take-b.end"` → `[ERROR CLIP_ANCHOR_SOURCE] ... clip
anchor 'clip:take-b.end' is another clip's timeline position, so it cannot bound
a clip's source` + hint, exit 1; the same anchor as `take.timeline_start` (with
take-b at `0s`) → `OK`, `rein inspect` → take-b 0.000–3.000 s, take 3.000–7.000 s.
Two adjacent claims re-checked while there: `timeline_start: "marker:nope"` →
`UNKNOWN_MARKER` + hint, exit 1; `rein place --track v1 --clip take` →
`LAYOUT_ON_BASE` (the page's "place only works on an overlay track"),
`rein graphic film/project.json --list` prints `title`/`lower-third` and their
props (the page's example form). No code changed; suite green both ways.
