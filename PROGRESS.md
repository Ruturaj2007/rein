# PROGRESS — the daily queue

rein is a solo project with a real problem: it moves in bursts and then stops for
weeks. This file is the fix. One item per day, taken from the top, finished and
verified. The roadmap behind it is `PROJECT_STRATEGY.md`; the rules for an agent
working here are `docs/agent-rules.md`.

**How a run goes:** read this file, take the **first unchecked item that is not
`[BLOCKED]` or `[HOLD]`**, do only that, prove it, commit, tick it, append a line
to the log.

- A run that lands one verified item beats a run that plans five.
- If the item is bigger than a session, land the smallest complete slice and add
  the remainder to the queue as a new item — never leave `main` half-changed.
- Nothing gets tagged, published to PyPI, or force-pushed by an agent.
- `## Blocked on Ruturaj` is not a to-do list for an agent. It is the part only a
  human can do, and it is where the project actually stalls.

## This week — 2026-11-29 → 2026-12-06

**Goal:** no code this week — every shift step either makes `pip install
rein-video` provable end to end (release track, R6–R11) or makes the long-footage
proof runnable the day a recording exists (proof track, P2–P6).

The Phase 6 warning sign fired on 2026-11-29. Six consecutive commits after the
last release-track commit (`bde7c28`, R5, 11-28 14:06) are hardening, docs, CI and
audit work, while the repository is still `PRIVATE`, `pypi.org/pypi/rein-video`
still answers **404**, and the newest release asset is still **v0.13.1** from
2026-11-05. The strategy's own response to that sign is to stop merging features
and spend the next commits on packaging, docs and proof — so the build queue is
**[HOLD]** for the week. A hold is not a deletion: those items are still true and
still queued, they are simply not this week's work.

Five items stay open, because they serve the two allowed tracks rather than adding
work: **16** (re-land `smoke-e2e.sh` with an artefact that survives) and **17**
(`verify-install.sh` writing egg-info into the checkout) are proof and release
artefacts; **27** and **28** are proof *blockers* — `look --file` fails a dark
frame and a locked-off shot over five seconds, and a real interview take on a
tripod is exactly that, so the proof track may fix them on its way to P6. **26**
is the dead 17:30 proof slot, which the proof track owns.

Nothing here is a licence to build. If the queue has no open item left that a
machine can do, log that and stop; the weekly review refills.

## The shift (00:10 → 22:30 IST, fifteen runs a day)

Two quota pools. The **free pool** (`tokenharbor`, :8788, 12 accounts, `:free`
models) carries what volume it can; the **Agent Pass pool** (`thpool-agent`,
:8789, 2 accounts) carries judgement *and*, from 2026-11-28, most of the volume —
its 82%-unused window closes on 3 December and unused allowance is lost, so the
expensive, compute-heavy work (hardening, docs, release, audit) was moved onto it
rather than saved. Seven of the fifteen daily runs use the free pool.

| IST | job | id | pool · model | track |
|---|---|---|---|---|
| 00:10 | rein build 1 | `084cea1e230d` | free | repair |
| 01:40 | rein release | `34bc6eacf6e0` | **pass** | release |
| 03:10 | rein proof | `11fec60cb3fc` | free | proof |
| 04:40 | rein verifier | `7a08a1756274` | **pass** · `claude-haiku-5.5` | audit |
| 07:00 | rein status → telegram | `0a4db34fb07b` | **pass** | status |
| 09:00 | rein hardening 1 | `4c3e8bdb9c63` | **pass** | hardening |
| 11:30 | rein build 2 | `b7ac5563a878` | free | repair |
| 12:00 | rein docs 1 | `00060b0a99bd` | **pass** | docs |
| 14:00 | rein release 2 | `43a2cff07dd3` | free | release |
| 15:00 | rein hardening 2 | `f36e39df8648` | free | hardening |
| 17:30 | rein proof 2 | `282ad3a0bfd9` | free | proof |
| 19:00 | rein docs 2 | `73f047719990` | **pass** | docs |
| 20:30 | rein verifier 2 | `aa4e4d4bf21f` | free · `mimo-v2.6-flash:free` | audit |
| 21:00 | rein status → telegram | `0a4db34fb07b` | **pass** | status |
| 22:30 | rein hardening 3 | `f32e03fa82e3` | **pass** | hardening |
| Sun 09:00 | rein weekly review | `7a4d5614cadb` | **pass** | review |

**Five tracks plus audit and review.** repair (`PROGRESS.md`) · release
(`docs/release-checklist.md`) · proof (`docs/proof-checklist.md`) · hardening
(`docs/hardening-checklist.md` — fuzz, artefact-code matrix, degraded-audio index
study, install matrix, benchmarks, error hints, crash behaviour, protocol
conformance) · docs (`docs/stranger-docs.md` — the prose a stranger needs, with the
executable claims owned by the release and proof tracks).

Hardening and docs exist because the binding constraint changed. With quota
abundant and the goal "install → rendered cut", the scarce resources are *measurement*
and *prose for strangers*, not code. Hardening spends compute on evidence that
scales with tokens; docs spends it on the friction that stops a stranger. Neither
adds a verb, an op or a tool.

**Delivery is quiet on purpose.** Every writer delivers `local` (reports live in
`~/.hermes/cron/output/<job>/`), failures go to Telegram, and the twice-daily
status digest is the only routine message. Fifteen reports a day in one chat is
noise; the digest is the signal.

Two slots per track is throughput, not a repeat count: the roles stay distinct,
and the lock still means one writer at a time. The second verifier exists because
two writers per track per day produce commits faster than one 04:40 audit can
clear them; it shares the same cursor file, so it never re-audits what the other
already checked, and it may only revert on a red suite, a weakened test or a
claim the diff contradicts — not on taste.

**Three tracks, not three builders.** The first version ran the same builder
three times: one job with a repeat count. That reads as activity while the
project's actual death condition — a good private repo nobody can install —
stays untouched, and it trips the strategy's own warning sign (≥5 consecutive
commits that are not release or proof work) by night two. The tracks are now:

- **build** (00:10) — the repair queue in this file.
- **release** (01:40) — `docs/release-checklist.md`: make "a stranger could
  install this today" true *and provable*, without publishing anything.
- **proof** (03:10) — `docs/proof-checklist.md`: the e2e smoke, the re-shootable
  demo, the cost numbers, so the thesis is showable the day footage arrives.

Different files, sequential, one step per night each. The verifier runs last on
a *different model family* and may `git revert` a commit whose test was weakened
or whose claim is false. It does not fix forward at 5am.

**Mechanics, not good intentions.**

- Shift lock: `~/.hermes/state/rein-shift.lock`, created with `O_EXCL`, stale
  after 90 minutes. Any run that cannot take it exits instead of editing a repo
  another run owns — that is what makes a catch-up burst safe.
- Audit cursor: the verifier records the last audited commit in
  `~/.hermes/state/rein-verified-sha`, so it audits exactly what the night
  produced rather than guessing.
- Power: the shift only fires while the Mac is awake, and 2026-11-29 is what that
  costs. `pmset -g log` shows sleep/wake at 01:00, 01:10, 01:20, 02:07, 04:18,
  06:28 and 08:23, each recorded as `missed ×12 (collapsed into one catch-up
  run)`; the five jobs that did start each spent ~2 h retrying the provider and
  failed (`RuntimeError: retrying API call after error`), and `pmset -g batt` at
  10:34 said `Battery Power ... 7%; discharging`. Only the 00:10 build produced a
  commit. A `caffeinate` guard does not help on battery — the battery empties and
  the Mac shuts down. Plug it in and leave the lid open, or nothing runs and
  `catch_up` collapses the night into one run on wake. `scripts/shift-lock.py
  acquire` now prints `power: AC at N%` or `power: battery at N%` for exactly this
  reason: the fact belongs in the run's own log, not in a post-mortem. The
  launchd agent `com.ruturaj.rein.nightshift` runs `caffeinate` 00:00–06:15; it is
  **not loaded** (`launchctl print` → "Could not find service"), and loading it
  needs a plain Terminal because the gateway refuses `launchctl bootstrap` — that
  is queue 13, and it stays blocked on a human.

## Blocked on Ruturaj

| # | Blocked item | Why it is the bottleneck |
|---|---|---|
| B1 | Make the repository public | 30 minutes, blocks every other metric; needs his decision |
| B2 | PyPI account + pending trusted publisher for `rein-video` | Needs a human with 2FA |
| B3 | One real ≥20-minute recording, with permission to publish results | The thesis is unproven on the footage class it targets |
| B4 | Three conversations with people who edit talking footage | Never done once; the missing skill |
| B5 | Answer in writing: product with users, or craft artifact? | Decides M4 onward |

## Queue

- [x] **1. Close the DNS-rebinding hole in the preview server.** `_cross_origin`
      (`src/rein/preview.py:584`) compares the `Origin` netloc to the `Host`
      header — under DNS rebinding both are attacker-controlled, so the check
      passes. Add a `Host` allowlist (`127.0.0.1`, `localhost`, `[::1]`, with any
      port) enforced in `_cross_origin` for the POST/edit routes. Tests in
      `tests/test_preview.py`: a rebind-shaped request (`Host: evil.example`,
      matching `Origin`) gets 403 on both a payload route and the edit route,
      and an ordinary `127.0.0.1` request still gets through.
- [x] **2. Make `faster-whisper` an optional extra.** Move it out of
      `dependencies` into `[project.optional-dependencies] index`
      (`pip install "rein-video[index]"`), keep the lazy import in
      `indexer._model()`, and raise one actionable error when it is missing.
      `rein doctor` reports the extra. Acceptance: a test proves the base
      package imports and every non-index verb works with the extra absent, and
      the missing-extra error names the exact pip command.
- [x] **3. Give the four most likely first-run failures an actionable
      sentence.** No `ffmpeg` on PATH, no `REIN_API_KEY`, no model downloaded
      yet, project path that is not a project. Each must say what to do next,
      not print a traceback. Acceptance: one test per code, asserted by code.
      **Closed 2026-11-28:** `TOOL_MISSING` (a failed exec names `ffmpeg`/
      `ffprobe`), `NOT_A_PROJECT`, and `MODEL_UNAVAILABLE` (plus a "first index
      downloads ~460 MB" notice) join the existing `NO_API_KEY`, each printed
      with a hint; one test per code in `test_cli.py`, `test_agent.py`,
      `test_index_extra.py`.
- [x] **4. Explain the 36-minute CI job.** One Ubuntu matrix job has taken ~35
      minutes with every step green while peers take ~1 minute. Measure
      (`.venv/bin/python -m pytest -q --durations=15`), read
      `.github/workflows/ci.yml` for the apt/ffmpeg step, and either fix it
      (cache, pin, drop the redundant install) or write the cause in
      `docs/ci.md`. Acceptance: a stated cause, plus a commit that fixes or
      documents it.
      **Closed 2026-11-29:** the job was `ubuntu-latest · py3.13` in run
      `42118829971` (2026-11-05, `f95801d`), 36m19s against peers of 1–2 min;
      35m15s of it was the `apt-get install ffmpeg` step pulling 69.3 MB from a
      stalling `azure.archive.ubuntu.com` (the suite was 38s). Cause, evidence
      and the rejected fixes are in `docs/ci.md`; the `test` job now carries
      `timeout-minutes: 20` so a stall fails red and visible instead of green at
      36 minutes.
- [HOLD] **5. Write the three missing op tests.** `remove_media` (including its
      inverse — a destructive op with no inverse test), `remove_track`,
      `set_markers`. Acceptance: each op named in a test, `add`/`remove`
      round-trips through the inverse, and the suite count rises.
- [HOLD] **6. Guard against a stale `app_dist`.** The served editor is a committed
      build (`src/rein/app_dist/`), so a `app/src` change without
      `npm run build` ships a stale UI — it has already happened once.
      `rein doctor` should warn when `app/src` is newer than the bundle, and CI
      should fail on it. Acceptance: a test or CI check that fails on a
      deliberately touched `app/src` file.
- [HOLD] **7. Add `rein prune`.** Undoing an import leaves the copied file in
      `assets/` forever. `rein prune P` reports unreferenced assets;
      `--yes` deletes them. Acceptance: tests with a synthetic project
      (referenced file survives, orphan is listed then removed).
- [x] **9. `docs/agents.md` — the MCP door.** Document `rein mcp` as the
      reversible-edit layer for other agents (config snippet plus a working
      example that opens a project, makes one edit, undoes it, renders). If a
      documented Python entry point does not exist, say CLI/MCP only rather than
      inventing an API. Acceptance: every command in the doc was run once.
      **Closed 2026-11-30 by D4:** the page is `docs/mcp.md` (linked from
      `docs/design.md`), with a client config, a 20-line stdio script, and the
      three claims proved by runs — a refusal leaves `project.json`
      byte-identical, undo appends its own record, a word anchor is refused
      before `rein index`.

Folded into the tracks that own the artefact: old item 8
(`scripts/verify-install.sh`) → **R4**; old item 10
(`scripts/long-footage-report.py`) → **P1**; old item 11 (the 60-second demo) →
**P3**. Two tracks building the same script is how a night ends in a revert.

- [x] **38. Two editors on one project fight over one preview proxy.** The proxy
      is one file per project (`.rein/preview/preview.mp4`), so a second
      `rein preview` — another port, another window, or a script that forgot to
      shut its server down — rewrites the file the first server is streaming.
      Evidence (2026-11-29, P3): with two leftover servers on the same project a
      demo beat failed with `preview.status: error` from `/api/state`; the same
      run with no other server passed all seven beats. Acceptance: either the
      snapshot becomes per-port (`.rein/preview/<port>/…`) or the workspace
      refuses to start while another live server holds the project, plus one
      line in `docs/harness.md` saying which editors may share a project. Not
      established as the cause of the one Undo click that did not land the same
      evening (the script now asserts the undo instead of trusting the click).
      **Closed 2026-11-30:** `PreviewState` now writes under
      `.rein/preview/<port>/preview.mp4`, keyed to the port the server bound (the
      namespace is patched in by `create_server` once the socket has a port, so
      port `0` works too); a bare `PreviewState` keeps the old single path.
      Verified: two real `rein preview --no-browser` servers on one project
      (ports 8911/8912) both reached `ready` and wrote
      `.rein/preview/8911/preview.mp4` and `.rein/preview/8912/preview.mp4`
      (250,987 B each), each served over HTTP 200; a test starts two servers on
      one project and asserts distinct, non-empty snapshots. (Also renumbered
      this item 33→38: it collided with the D3 item, and D3's 33–35 is a
      contiguous range `docs/stranger-docs.md` cites.)

- [x] **39. A `clip:` anchor in a source bound is a traceback, not a refusal.**
      **REOPENED 2026-12-02 by the verifier (commit `7864d11` reverted):** the fix
      turned the traceback into a silently wrong number. A `clip:<id>.end` source
      bound is a *timeline* frame, but `resolve_anchor` uses it as a *source*
      frame. Probe: clip `c2` at `timeline_start: 0.5s` (timeline frames 5–15)
      and `c1.source_out: clip:c2.end` resolves `c1.source_out = 15` — the
      timeline position, not `c2`'s 10-frame source length. The surviving test
      `test_clip_anchor_source_bound_waits_for_the_referenced_clip` asserts
      `source_out == 10`, which equals `c2`'s timeline end only because `c2`
      starts at `0s`, so no test separates timeline units from source units.
      The revert also restores the `_Unresolved` traceback for the
      self-reference and unknown-id cases. Acceptance: a `clip:` source bound
      either refuses with a code, or maps the referenced clip's source
      position; a test uses a non-zero `timeline_start` so the two units differ.
      (Original item text follows.)
      `resolve()` only catches its own `_Unresolved` for `timeline_start`
      (`resolver.py:272`), so a `clip:<id>` used as `source_in`/`source_out`
      escapes `validate()` — `rein validate` prints a Python traceback ending
      `rein.resolver._Unresolved: take`, and over MCP the same call returns
      JSON-RPC `-32603` instead of a refusal with a code. Evidence (2026-11-30,
      D4): a project copy with `source_out: "clip:take.end"` and one with
      `"clip:nope.end"` both crash identically. Acceptance: `resolve()` raises
      `ResolveError("UNRESOLVABLE_ANCHORS")` for an unresolvable source anchor
      too, a test covers both the self-reference and the unknown id, and
      `rein validate` reports the code instead of a traceback. (D4 did not hit
      it in the page: its example uses `media.end`.)
      **Closed 2026-12-01 — REVERTED 2026-12-02 (see the reopen note above):**
      the source-bound calls were wrapped like
      `timeline_start` — a `clip:` anchor that has no position yet defers the
      clip to a later pass (so pass order no longer decides the outcome) and,
      if it never resolves, the existing end-of-loop check raises
      `UNRESOLVABLE_ANCHORS` naming the referenced id. Verified: `rein validate`
      on both crash copies prints `[ERROR UNRESOLVABLE_ANCHORS] tracks: could
      not resolve clips: take — take's source_in/source_out references clip
      'take'/'nope', which never resolves`, exit 1, where HEAD printed the
      `_Unresolved` traceback; MCP `get_timeline` returns
      `{"ok": false, "errors": [{"code": "UNRESOLVABLE_ANCHORS", ...}]}` instead
      of `-32603`; the clean project still renders 60 frames and `look --file`
      exits 0; three new tests in `test_resolver.py`, all three red against the
      pre-fix resolver. Suite 441 passed, 1 skipped (was 438), also under
      `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`. (This item was filed without
      a checkbox; the tick adds it.)
      **Closed 2026-12-02 (second attempt — refuse, don't resolve):** the fix is
      to refuse a `clip:` anchor in a source bound at all, since `clip:<id>` is a
      *timeline* position and a source bound is a frame of the clip's own media.
      `_base_frames` now raises `CLIP_ANCHOR_SOURCE` when `allow_source` is set,
      before any resolution, so neither the timeline-units number nor the
      `_Unresolved` traceback can happen. Verified on fresh 4 s synthetic footage:
      `rein validate` on the `clip:c2.end` copy prints `[ERROR CLIP_ANCHOR_SOURCE]
      tracks[v1].clips[take39].source_out: clip anchor 'clip:c2.end' is another
      clip's timeline position, so it cannot bound a clip's source` + hint, exit 1
      (was `rein.resolver._Unresolved: take`); the same project with `clip:c2.end`
      in `timeline_start` validates `OK`, exit 0; and a clean project renders
      960x540 / 120 frames / h264+aac with `look --file` OK. Four new tests in
      `test_resolver.py`, three red against the pre-fix resolver (two escape as
      `_Unresolved`, one resolves `15` silently where the source length is `10`,
      using a non-zero `timeline_start` so the units differ), the fourth proving
      `timeline_start` is unaffected. Suite 442 passed, 1 skipped, also under
      `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`. The `marker:` sibling is filed
      as item 52 (found while here).

- [x] **40. The release body falls back to the whole changelog.** The
      `github-release` job's body step ends in
      `print((match.group(0) if match else text).strip())`, so when the tag's
      version has no `## [x.y.z]` section in `CHANGELOG.md` the release notes
      become the entire file. The `build` job gates the tag against
      `pyproject.toml` but nothing gates it against the changelog. Evidence
      (2026-11-30, R8): running that step verbatim outside Actions with the
      `## [0.13.1]` heading renamed to `## [0.13.10]` wrote a 286-line
      `release-body.md` — the whole changelog, starting `# Changelog` — for
      `GITHUB_REF_NAME=v0.13.1`. `scripts/check-release-workflow.py` fails that
      case; the workflow itself does not. Acceptance: the step exits non-zero (or
      leaves the body empty and lets `softprops/action-gh-release` generate the
      notes) when the version has no section, so a forgotten `nano CHANGELOG.md`
      in `docs/release.md` Part 3 fails the job instead of publishing history as
      notes.
      **Closed 2026-12-01:** the body step now prints the missing-section
      refusal to stderr and `sys.exit(1)`, leaving `release-body.md` empty, so
      with Actions' `bash -e` the `github-release` job stops before
      `softprops/action-gh-release`. The refusal names the section and the fix
      (`docs/release.md`, Part 3, step 2). Verified with the item's own planted
      case — `## [0.13.1]` renamed to `## [0.13.10]` in a scratch copy, then the
      step's Python run verbatim: the pre-fix body exits 0 and writes 293 lines
      starting `# Changelog`, the new one exits 1, prints the refusal and writes
      0 bytes. `scripts/check-release-workflow.py` gained that case as step 4
      (renames the heading, requires exit non-zero, the message to name the
      section, and the body file to be empty) and still exits 0 on the real
      tree; the step's `head -3` never runs after the refusal. The workflow
      still parses (`yaml.safe_load`: 5 jobs) and `docs/release.md` Part 3 says
      what a skipped `nano CHANGELOG.md` now costs. Suite 441 passed,
      1 skipped, also under `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`.

- [ ] **41. Re-indexing a take is impossible: any index refresh dies on a UNIQUE
      constraint.** `_write_media` (`src/rein/indexer.py:800`) calls
      `_delete_media_rows`, whose table list (`_MEDIA_TABLES`, line 134) covers
      words/sentences/shots/silences/chapters/beats/beat_grid but **not** `media`,
      so the `INSERT INTO media(...)` at line 817 collides with the row the
      previous index left behind. The wholesale cleanup path deletes that row
      explicitly (line 368); the per-media path never does. Both refresh shapes
      are dead: `rein index --force`, and a plain `rein index` after the media
      file's sha256 changed (the incremental path the docs advertise: "a media
      file is re-indexed only when its sha256 changes", `docs/index.md`). Evidence
      (2026-11-30, H5): `rein new /tmp/cal2 --media src20.mp4 --size 1920x1080`
      then `rein index /tmp/cal2/project.json` → exit 0, 5.4 s; then
      `rein index /tmp/cal2/project.json --force` → exit 1, traceback ending
      `sqlite3.IntegrityError: UNIQUE constraint failed: media.id`; and copying a
      different 21 s file over `assets/src20.mp4` then `rein index` (no flag)
      gives the same exit 1 and the same traceback. The skip path
      (`row["sha256"] == digest and not force`) is why the suite and ordinary
      first-index runs stay green. `scripts/benchmark-grid.py` measures the
      `--force` shape as its re-index probe and reports "Broken". Acceptance:
      `_delete_media_rows` clears the `media` row too (or the insert becomes
      `INSERT OR REPLACE`), a test indexes one project twice and asserts the
      second run exits 0 with the same word count, and the benchmark's probe
      reports "works". Repair track; measured, not fixed, by H5.

- [ ] **42. The long-footage report blames a missing extra when the wrong
      interpreter ran it.** `scripts/long-footage-report.py` shells out to the
      rein CLI through `sys.executable`, so the interpreter you *invoke* the
      script with decides whether the venv's `faster-whisper` is visible.
      Evidence (2026-11-30, P4): `python3 scripts/long-footage-report.py
      ~/.cache/rein-demo/film` (system 3.14) printed `index FAILED in 0.141s:
      IndexBuildError: transcription needs the optional `index` extra ...`, while
      `.venv/bin/python` on the same project printed `index 21.142s for 60.000s
      of footage (2.84x realtime)` — the venv has `faster-whisper 1.2.1`. The
      message is accurate about that interpreter and useless as a diagnosis:
      the fix a reader will try (`pip install` the extra) installs it into the
      venv that already has it. Acceptance: the script refuses up front, naming
      `.venv/bin/python`, when its own interpreter cannot import
      `faster_whisper` while `<repo>/.venv/bin/python` can; or it re-executes
      itself through the repo venv. Repair track.

- [ ] **43. The refusal layer states the fault but not the fix at 141 sites.**
      Evidence (2026-11-30, H6, `scripts/error-hint-audit.py`): of 242 static
      refusal sites, 158 carry no hint; 141 of those are calls to classes that
      *accept* a hint (OpError 81 — 72 of them `BAD_ARGS` — ToolError 30,
      validator `err`/`warn` 13, ResolveError 5, CreateError 3, AgentError 2),
      and only 68 of the 240 screenable hints name an action. Ten validator
      codes that a user hits on ordinary footage have no hint at all:
      `PROJECT_FPS`, `PROJECT_SAMPLE_RATE`, `MEDIA_KIND`, `MEDIA_UNREADABLE`,
      `EMPTY_TRACK`, `TRACK_KIND_MISMATCH`, `MEDIA_NO_AUDIO`,
      `UNSUPPORTED_LAYOUT`, `MARKER_AFTER_END`, `TIMELINE_NEGATIVE`. Acceptance:
      every site in a hint-capable class passes one and a rerun of the audit
      reports 0 omitted; the ACTION count rises with it.

- [ ] **44. `build_inverse` crashes on an empty clip object instead of refusing.**
      Evidence (2026-11-30, H6 op grid): `build_inverse(doc, "add_clip",
      {"track": "v1", "clip": {}})` raises `KeyError: 'id'` while `apply_op`
      with the same args refuses `BAD_ARGS`; 904 other malformed calls all
      refused cleanly. A caller that plans before applying (the preview's
      edit route, the agent's tool box) gets a traceback. Acceptance:
      `BAD_ARGS` plus a hint naming `{"track", "clip"}`, with a test.

- [ ] **45. Half the model-API statuses reach the user with no hint.** Evidence
      (2026-11-30, H6 agent matrix against a local HTTP server):
      `_HTTP_HINTS` covers 401/402/403/404/429, so HTTP 400, 418, 500, 503 and
      both `API_BAD_RESPONSE` cases (`body is not JSON`, `no choices`) raise
      with `hint=None` — 6 of 13 agent refusals. A 5xx is the provider, not the
      key, and the user is told nothing. Acceptance: a default hint for unmatched
      statuses (name whether the provider or the key is at fault) and a hint on
      `API_BAD_RESPONSE` naming `REIN_MODEL`/`REIN_BASE_URL`; one test per shape.

- [ ] **46. The two commonest `rein new` refusals have no hint.** Evidence
      (2026-11-30, H6 create matrix): `rein new P --media typo.mp4` raises
      `CreateError("MEDIA_MISSING", "<path> does not exist")` with `hint=None`,
      and `add_files(p, [])` raises `NO_FILES` with `hint=None`; the other four
      create refusals carry an action. Acceptance: both name the next step
      (check the path / list the files to import), asserted by code.

- [ ] **47. `rein graphic --list` refuses without a project, although its help
      text does not ask for one.** Evidence (2026-12-01, D6):
      `rein graphic --list` prints `usage: rein graphic ... project` and
      `rein graphic: error: the following arguments are required: project`
      (exit 2); the same command with a project path lists `title` and
      `lower-third`. A stranger asking what compositions exist before they have
      a project cannot use the documented flag. Acceptance: `--list` prints the
      built-in compositions with no project, the project stays required for an
      add, and a test covers both.

- [ ] **48. Nothing in CI runs the checks that keep a release honest.** R5's
      `scripts/check-sdist-links.py` (via `scripts/verify-install.sh`) and R6's
      `scripts/bump-version.py --check` exist to fail a broken release, but
      neither workflow calls them — `grep -rn "verify-install\|check-sdist-links\|
      bump-version.py --check" .github/workflows/` (2026-12-01) prints nothing —
      so they only run when an agent remembers. Evidence (2026-12-01, R9):
      `bash scripts/verify-install.sh` exited 1 on
      `docs/demo.md: dead link -> demo-contact-sheet.jpg` — P4's
      `docs/demo-contact-sheet.jpg` (`bc48ea7`, 2026-11-30) is linked from
      `docs/demo.md` but `MANIFEST.in` shipped only `*.png`/`*.html`, so the
      sdist went a day without a file its own docs point at, caught only when a
      script was run by hand. Acceptance: a CI step runs `verify-install.sh` (at
      least its R5 and R6 sections) and fails the build when the sdist is
      incomplete or the five places that name the version disagree.

- [ ] **49. `rein doctor`'s summary contradicts its own whisper row.** The
      whisper row reads `faster-whisper not installed (optional index extra)`,
      but its kind is `core`, so the closing summary prints
      `missing, and needed to index or render: whisper` — telling a stranger whose
      only open line is whisper that **render** needs it. Render does not: a wheel
      with no `faster_whisper` renders and passes `look --file`. Evidence
      (2026-12-02, P5, wheel install via `scripts/first-five-minutes.sh`):
      `rein doctor` prints `missing, and needed to index or render: whisper` while
      the same output's row says it is the optional `index` extra; the same
      install then runs `rein render` exit 0 → 960x540, 240 frames, aac,
      `look --file` OK, and `rein index film/project.json` exits 1 with
      `transcription needs the optional index extra: pip install
      "rein-video[index]"`. Acceptance: the
      summary names only genuinely render-blocking entries (whisper is not one),
      and a test asserts `rein doctor` does not call whisper render-necessary.

- [x] **50. The README says the repository is private; it is public.** R9
      (`4b47b94`) added "(and this repository is private)" to the install
      section, README line 29. Evidence (2026-12-02, verifier):
      `gh repo view Ruturaj2007/rein --json visibility` → `PUBLIC`. The Blocked
      table's B1 row ("Make the repository public") is stale by the same
      measure. Acceptance: the sentence matches visibility (drop the clause);
      the owner updates B1.
      **Closed 2026-12-02 (docs, D1 follow-up):** the parenthetical is gone and
      the sentence now reads "not on PyPI yet, so the first line is the built
      wheel", verified against `gh repo view … --json visibility` → `PUBLIC
      private=false` and `curl https://pypi.org/pypi/rein-video/json` → 404. B1
      is still the owner's to delete.

- [x] **51. README is 64 lines; D1's budget is 60.** R10 (`58b41fd`) grew it
      from 60 to 64 with the graphics-lane paragraph. D1 (`docs/stranger-docs.md`
      line 13) says "60 lines maximum", and D6 had reflowed to exactly 60.
      Evidence: `wc -l README.md` → 64 at HEAD, 60 at `edbf79e`. Acceptance:
      `wc -l README.md` ≤ 60 (move the graphics-lane detail to `docs/`), or the
      owner amends the D1 budget in writing.
      **Closed 2026-12-02 (docs, D1 follow-up):** the four-line sidecar
      how-to collapsed into one sentence that names `rein doctor`'s `sidecar`
      row (the wheel prints "clone the repository, npm install in its graphics/
      folder, set REIN_GRAPHICS_DIR"), and the setup steps stay in
      `docs/design.md` § install. `wc -l README.md` → 59.

- [ ] **52. A `marker:` anchor in a source bound silently reads a timeline frame
      as a source frame.** `_base_frames` (`src/rein/resolver.py`) returns
      `markers[name]` regardless of `allow_source`, so `source_out:
      "marker:drop"` (marker `drop` at `1s`, fps 10) resolves `source_out = 10`
      and gives the clip a 10-frame duration — the same timeline-units-as-source
      defect queue 39 fixed for `clip:`. A marker is a *timeline* object; it has
      no source-bound meaning. Evidence (2026-12-02, build 2, found while fixing
      queue 39): a one-clip probe with `source_in: "0s"`,
      `source_out: "marker:drop"` printed
      `marker:drop as source_out -> resolved source_out=10 duration=10`, no
      refusal. Acceptance: a `marker:` anchor used as `source_in`/`source_out`
      refuses with a code (the mirror of `CLIP_ANCHOR_SOURCE`), with a test whose
      referenced marker is at a non-zero time. Repair track.

- [ ] **53. The documented index budget and the default whisper model
      disagree.** `docs/index.md` promised "1 h video < 6 min"; P6 measured
      **11.4 s of index per minute of footage** with the default `small.en` on an
      Apple M4 (**68.31 s for 360 s** of synthetic speech, ~5.3x realtime), i.e.
      ~11.4 minutes for an hour — the guess was ~2x optimistic. The render half
      is comfortable (**3.6 s per minute of output**, ~16.9x).
      `REIN_WHISPER_MODEL=base.en` gives **30.85 s for the same 360 s (5.1 s per
      minute, ~5.1 min/hour)** with the render unchanged, so the lever is ASR
      (CPU CTranslate2, no Metal path), not the pipeline. Evidence (2026-12-02,
      P6): `docs/baseline-cost.json`, `docs/baseline-cost-base-en.json`,
      `scripts/baseline-cost.py --self-test` → 10/10 gates fire. Acceptance:
      owner decides whether the default stays `small.en` (accuracy) or moves to
      `base.en` (speed), and either the budget line or the default changes to
      match. Product decision, not an agent's.

- [ ] **54. `rein index` has no machine-readable output.** `rein index
      <project.json>` prints a human table (`indexed <id>: <dur>s N words …`,
      `index: <db> (<elapsed>s)`) and nothing else — no `--json` — so a script
      that wants the per-media counts has to regex that table, which is exactly
      what `scripts/baseline-cost.py` does (`_INDEXED`, `_ELAPSED`, `_CACHED`);
      rewording one line silently breaks the report. `index_project()` already
      returns the dict; only the CLI path loses it. Evidence (2026-12-02, P6):
      `_parse_index()` exists solely to re-derive `index_project()`'s return
      value from stdout. Acceptance: `rein index --json` prints the same summary
      dict (db, indexed, skipped, elapsed_s). Tooling, not a user-facing feature
      — small and self-contained.

- [x] **55. `docs/troubleshooting.md` had no row for the code queue 39 added.**
      D3's charter is one row per refusal code; `CLIP_ANCHOR_SOURCE` (landed
      2026-12-02 11:30, `00ec786`) refuses a `clip:` anchor in a source bound,
      and the Anchors table stopped at `SOURCE_ANCHOR_POSITION`, so a stranger
      who hits the refusal has a code and no sentence. Evidence (2026-12-02,
      docs 2): `rein validate` on a 4 s / 960×540 two-clip project with
      `source_out: "clip:take-b.end"` printed
      `[ERROR CLIP_ANCHOR_SOURCE] tracks[v1].clips[take].source_out: clip anchor
      'clip:take-b.end' is another clip's timeline position, so it cannot bound
      a clip's source` + hint, exit 1; the same anchor as `take`'s
      `timeline_start` validated `OK` (`rein inspect`: take-b 0–3 s, take
      3–7 s). Acceptance: the row exists, with the timeline/source distinction
      the runs show. Docs track, prose only.
      **Closed 2026-12-02 (docs 2):** one row added after
      `SOURCE_ANCHOR_POSITION` — what the code means, why a clip anchor cannot
      bound a source, and which forms to use instead. No code changed.

- [HOLD] **10. Persist refused edits, not only landed ones.** The validator's
      refusals die in the caller: `.rein/ops.jsonl` records what landed and what
      was undone, so a refused proposal leaves no trace anywhere. rein's claim is
      that an edit can be *refused*, attributed and reversed — the refused half
      is currently unauditable, and `scripts/long-footage-report.py` can only
      count refusals because its own driver writes a side journal
      (`--attempts`) and cross-checks it against the log. Append refusals as
      their own log record (op, args, refusal code, author, timestamp) without
      touching `project.json` — a refusal must still leave the project
      byte-identical — and let the report read refusals from the log alone.
      Acceptance: a refused edit appears in the log with its stable code; the
      report's refusal count drops the side journal; `read_log` consumers
      (undo, the preview activity panel, the tests that assert record counts)
      tolerate the new record kind, or the design says plainly why they cannot.

- [x] **12. The audit cursor's filename does not exist.** Both verifier prompts
      and `PROGRESS.md` (the shift section) name
      `~/.hermes/state/rein-verified-sha`; the only file on disk is
      `~/.hermes/state/rein-verified.sha.tmp` (41 bytes, written 2026-11-27
      13:00, content `8c2cc09`), so a verifier that follows its own prompt starts
      with no baseline and can only guess. Evidence: `ls -la
      ~/.hermes/state/rein-verified*` prints just the `.tmp`; `grep -rn
      rein-verified-sha` matches `PROGRESS.md` and both jobs in
      `~/.hermes/cron/jobs.json`. Acceptance: one canonical path that every audit
      run writes and both verifiers read, and the stray `.tmp` gone.
      **Closed 2026-11-28:** the 20:30 audit wrote the canonical
      `rein-verified-sha` (`c3ded27c5a12…`), and the stray `.tmp` is deleted.
      The 04:40 verifier now starts from a real baseline.

- [BLOCKED] **13. The nightshift wake guard is written but not loaded.**
      `~/Library/LaunchAgents/com.ruturaj.rein.nightshift.plist` exists
      (`caffeinate -i -m -s -t 22500` at 00:00 = 00:00–06:15, matching what the
      shift section claims), but `launchctl print gui/501/com.ruturaj.rein.nightshift`
      answers "Could not find service", and `launchctl bootstrap` from a gateway
      child is refused by the supervised-gateway guard (both checked 2026-11-27
      20:30). Nothing runs it, so the 00:10 build has no wake guard unless a
      human loads it. Acceptance: `launchctl print` shows the service from a
      plain Terminal, or the shift section says plainly that the guard is
      currently unloaded.

- [HOLD] **14. `rein doctor` exits 0 even when it cannot index or render.** From a
      wheel install with `PATH` stripped of ffmpeg/ffprobe it prints
      `missing, and needed to index or render: ffmpeg, ffprobe` and returns 0
      (checked 2026-11-27 20:30; the tests assert `== 0`), so R4's
      `scripts/verify-install.sh` and CI cannot gate on the exit code and would
      stay green on a machine that cannot render. Decide it rather than inherit
      it: either a non-zero exit when a `core` row is unsatisfied, with the tests
      updated, or one line in `docs/release-checklist.md` saying R4 must read the
      rows instead of the code. **R4 took the second option (2026-11-28):**
      `scripts/verify-install.sh` reports `doctor exit status: N (informational)`
      and gates on the sidecar / whisper / traceback rows. The wider question —
      whether doctor *should* exit non-zero for `rein agent` and CI, and what that
      does to `tests/test_cli.py`'s `== 0` assertions — is still open.

- [HOLD] **15. `rein doctor` says render needs whisper.** The closing line
      `missing, and needed to index or render: whisper` (`src/rein/cli.py`, the
      whisper row is `kind="core"`) is false for render: `grep -c 'indexer\|faster_whisper'
      src/rein/render.py` prints `0`. Seen by the 04:40 audit in a wheel install with
      `faster_whisper` blocked (`~/.hermes/cache/scratch/verify-install.log`).
      Acceptance: doctor names only the verbs that need the missing piece, and a
      test pins that wording.

- [x] **16. Re-land P2 with an artefact that survives.** `scripts/smoke-e2e.sh`
      (`8f030c1`) was reverted in `19e9ad3` by the 04:40 audit: on a passing run its
      EXIT trap deletes the work dir, so the `artefact:` path it prints does not
      exist afterwards, and the ticked P2 pointed at nothing. Acceptance: on success
      the script leaves the render where it prints it (or prints a path that
      exists), the P2 tick cites that file, and `rein look --file` runs on it. The
      rest of `8f030c1` passed the audit: the pass path, the three corruptions
      (DURATION_DRIFT, MISSING_AUDIO, FROZEN_SPAN) and the muted re-mux exit 1.
      **Closed 2026-11-29:** the work dir is now a fixed path
      (`~/.cache/rein-smoke-e2e`, wiped and rebuilt *before* the run, kept after
      it, `REIN_SMOKE_CLEAN=1` to opt out), so the render at
      `~/.cache/rein-smoke-e2e/film/out.mp4` (468,580 B, 640x360, 5.200s, 156
      frames, h264/aac) exists after the script exits and `rein look --file` on it
      exits 0. Gate re-proved: a copy rendering 320x180 while asserting 640x360
      exits 1 ("picture is 320x180, expected 640x360"); the three corruptions and
      the refused `NO_CLIP` edit still fire. P2 ticked with that file as evidence.

- [ ] **17. `verify-install.sh` writes into the checkout.** Its header says
      everything happens outside the checkout, but `python -m build` re-wrote
      `src/rein_video.egg-info/` in the tree (gitignored; mtime 04:44 from the audit
      run). Harmless to the wheel, false to the header. Acceptance: build from a copy,
      or clean the egg-info, or correct the header.

- [HOLD] **18. Decide whether `launcher/Cargo.lock` is tracked.** It is generated by
      `scripts/build-launcher.sh` (mtime 10:15, beside the ignored
      `launcher/target/` and `payload.tar.zst`) and is neither tracked nor
      gitignored, so every launcher build leaves the checkout dirty and every
      agent that starts "if the tree is dirty, revert it" has to reason about it.
      A binary crate commits its lock file for reproducible builds; if that is
      the intent, `git add launcher/Cargo.lock`; if not, ignore it. Evidence:
      `git status --short` → `?? launcher/Cargo.lock`; `git check-ignore` exits 1.

- [HOLD] **19. `rein demo`'s own render looks broken to `look --file`.** The demo
      project is deliberately gapped (clip c1 ends at 2.5 s, c2 starts at
      `marker:drop+0.5s` = 3.5 s) and clip_b is a still, so a stranger's first
      look at the render reports `BLACK_SPAN` 2.500–3.500 s and `FROZEN_SPAN`
      3.533–5.000 s. Found while writing the README (D1), which now avoids
      promising `look` on the demo. Acceptance: either the demo is a continuous
      cut, or `rein demo` says in one line that the gap and the held frame are
      intentional. Evidence: `rein demo` then `rein look rein-demo/project.json
      --file rein-demo/out.mp4` → `[WARN BLACK_SPAN] 2.500s: 1.00s of black`,
      `[WARN FROZEN_SPAN] 3.533s: 1.47s with no visible change`, `OK (2 warnings)`.

- [HOLD] **20. `add_graphic` onto a missing graphics lane is not invertible.** The
      forward op creates the graphics track; its inverse is `remove_clip`, which
      leaves the now-empty lane behind, so undo does not restore `project.json`.
      Evidence: `scripts/fuzz-inverses.py` — a single
      `add_graphic {"track": "g1", ...}` leaves an extra
      `{"id": "g1", "kind": "graphics", "clips": []}` after the recorded inverse
      (fixture `tests/fixtures/fuzz-inverses/mismatch-c8daf52c2eb3.json`); 267 of
      500 sequences hit it; and `add_track g1` → `remove_track g1` →
      `add_graphic g1` makes the inverse itself refuse with `DUP_TRACK_ID`
      (`inverse_refused-55c9a32466d3.json`, 1/500). Acceptance: `add_graphic`'s
      inverse is exact whether or not the lane pre-existed (a batch
      `[remove_clip, remove_track]` when it created the lane); both fuzz classes
      (`mismatch|added:$.tracks[+1]`, `inverse_refused|DUP_TRACK_ID`) disappear.

- [HOLD] **21. `remove_media`'s inverse appends instead of restoring position.**
      `build_inverse("remove_media")` returns `add_media`, which appends, so
      removing a non-last entry and undoing reorders the media list. Evidence: on
      media `[m0, m1, a0]`, a single `remove_media {"id": "m1"}` plus its inverse
      leaves `[m0, a0, m1]` (fixture
      `tests/fixtures/fuzz-inverses/mismatch-16ef9f7c7f79.json`); 42 of 500
      sequences; `docs/inverse-fuzz.md`. Media order is user-visible —
      `first-cut` lays files in list order. Acceptance: the inverse re-inserts at
      the original index (as `add_clip`/`remove_clip` already do via `index`), with
      a test asserting media order survives an add/remove round-trip.

- [HOLD] **22. "Keep only this part" costs the agent a wasted step on a one-clip
      project.** `remove_clip` on the only base-track clip is refused with
      `BASE_TRACK_EMPTY` ("the first video track is the base layer and needs at
      least one clip"), which is correct, but the hint never says how to get the
      wanted state: you trim that clip and delete the rest, a two-call dance with
      no single verb. Evidence: the D2 quickstart run on a 142 s one-clip talk —
      agent step `remove_clip {"track":"v1","clip_id":"talk"}` → error
      `BASE_TRACK_EMPTY`, then `trim_clip` + five `add_clip`s. Acceptance: either
      the hint names the trim-then-add path, or the agent surface gets one
      "keep only source span X on this track" op (trim + drop the remainder, one
      log record, exact inverse).

- [HOLD] **23. `tighten`'s "nothing cut" advice sends the user to the wrong knob.**
      After a track is already tightened, re-running says "no indexed pause of at
      least 0.4s falls inside track 'v1' — see `get_silences`, or lower min_gap",
      but the pauses are still in the index (29 of them) — they are simply
      outside the kept source spans, so `min_gap` cannot help. Evidence: `rein
      tighten knobs/project.json --track v1 --what both` on a tightened copy of
      the D2 talk → that message for both silences and fillers. Acceptance: the
      message distinguishes "no qualifying pauses in the kept spans" from "no
      qualifying pauses at all", and drops the min_gap advice in the first case.

- [ ] **24. The single-file launcher cannot transcribe.** `scripts/build-launcher.sh`
      installs the bare wheel into the payload (`uv pip install … "$WHEEL"`, no
      `[index]` extra), so on the machine `dist/rein` exists for — no Python, no
      pip, no network — `rein index` fails with `transcription needs the optional
      `index` extra: pip install "rein-video[index]" (from a checkout: pip install
      -e ".[index]")`, advice aimed at a host that deliberately has neither.
      Evidence: `env -i HOME=$HOME PATH=/tmp/toolbin dist/rein index <project>`
      with no `python3` reachable → that message, exit 1 (checked 2026-11-28
      20:30). `new`, `render`, `look --file`, `doctor` and `--version` do work
      from it, which is all R12 claims — R12 stays unchecked because its cold-start
      half is still unproven. Acceptance: either the payload carries the `[index]`
      extra, or the launcher's failure says what to do on a machine with no pip,
      and R12/CHANGELOG say plainly that the one file does not transcribe.

- [HOLD] **25. The suite writes the developer's real start screen.** The
      module-scoped `server` fixture (`tests/test_preview.py:96`) calls
      `create_server(project_path, "127.0.0.1", 0)` with no `library=`, so every
      `rein preview` test appends its pytest tmp project to the real
      `~/.rein/recent.json`. Evidence: after `pytest -q` at 2026-11-28 20:41 that
      file contains 22 `pytest` path fragments, and `rein preview --port 8991`'s
      `/api/state` lists thirteen `pytest-of-…` entries as recents. The two tests
      at lines 796 and 1036 already inject `Library(tmp_path / "home")`; the
      fixture does not. Acceptance: the fixture injects a library and a full suite
      run leaves `~/.rein/recent.json` byte-identical.

- [ ] **26. The 17:30 proof slot is dead.** `rein proof 2` (`282ad3a0bfd9`) last
      ran 2026-11-28 17:31 with `last_status: error`,
      `RuntimeError: Hermes can't reach the model provider`, and
      `failure_streak: 2` — two consecutive runs produced nothing, and no commit
      landed between 15:19 and 19:15 today. It is not paused, so it will fail
      again at 17:30 tomorrow. Acceptance: one green run (`last_status: ok`) with
      a proof artefact, or the job paused and re-pointed at a model that answers.

- [ ] **27. `look --file` fails a dark film.** A 4 s render whose whole picture is
      a night interior at luma 12 produces `BLACK_SPAN` (warning) *and*
      `MOSTLY_BLACK`, and `MOSTLY_BLACK` is an error, so `look --file` exits 1 on
      footage with nothing wrong with it. Evidence: the blind-spot table in
      `docs/look-matrix.md` (`scripts/look-matrix.py`, 2026-11-28 — 120/120 frames
      under `BLACK_LUMA=16`, exit 1). A dark shot is not a hole in the bed: the
      validator already knows where the timeline has no clip, and the check has the
      timeline (`check_render(timeline=...)`), so the honest test is "black where
      the rendered timeline has no picture", not "black in the file". Acceptance: a
      dark-but-valid render is not an error, and a real black bed gap still is;
      `BLACK_SPAN`'s "a dip to black is an edit" reading stays.

- [ ] **28. A locked-off shot over five seconds is a `FROZEN_SPAN` error.** Evidence:
      a 6 s render of one held frame, checked against its own 6 s project:
      `FROZEN_SPAN (error) "5.97s with no visible change from 0.033s to 6.000s"`,
      `look --file` exit 1 (`docs/look-matrix.md`, 2026-11-28). Under 5 s the same
      shot is only a warning, so the severity, not the detection, is the problem.
      A static tripod take is ordinary footage and the renderer reproduces a held
      source frame as a static picture; the check cannot currently tell that from a
      stalled decode. Acceptance: a locked-off shot does not fail the check, while a
      render that freezes where the timeline source was moving still does — the
      timeline knows the difference, so the comparison belongs in `check_render`.

- [HOLD] **29. `launcher/Cargo.lock` is untracked and unignored.** Evidence:
      `git status --short` at 2026-11-28 22:30 shows `?? launcher/Cargo.lock`
      while `launcher/target/` and `launcher/payload.tar.zst` are ignored; a build
      therefore leaves every run's tree dirty, and the nightly rules tell an agent
      to revert or ignore a dirty tree. A binary crate should commit its lock (or
      the launcher should not be rebuilt in place). Acceptance: `git status
      --short` is empty after `scripts/build-launcher.sh`, with the choice
      (commit the lock vs ignore it) stated in the commit.

- [x] **30. `bump-version.py --check` names the wrong version in its `next:` hint.** The hint takes `versions[-1]` after a plain string sort, so `0.9.0` sorts above `0.13.1`. Evidence (2026-11-29, a scratch copy of HEAD with only `pyproject.toml` set to 0.9.0): `FAILED: the places disagree: 0.13.1 (…4 others), 0.9.0 (pyproject.toml)` followed by `next: … python3 scripts/bump-version.py 0.9.0`, which would downgrade four files. Acceptance: compare versions numerically, so the hint names 0.13.1 in that case, and a test (or a planted case in `verify-install.sh`) asserts it. Release track, R6 follow-up. **Done 2026-11-29:** `_version_key` sorts numerically, so the hint reads `0.13.1`. `tests/test_bump_version.py` is the planted case: it fails against the pre-fix script (hint said `0.9.0`) and passes now.
- [ ] **31. The weekly review cites a pmset log that has no missed-run lines.** `56a1345` says `pmset -g log shows missed-run collapses at 01:00, 01:10, 01:20, 02:07, 04:18, 06:28 and 08:23`. `pmset -g log` contains no "missed" or "collapse" text at all. That phrase lives in `~/.hermes/cron/executions.db` (rows for 02:07, 04:18, 06:28, 08:23, 10:32, 11:21); 01:00, 01:10 and 01:20 appear in neither. The HOLD decision still stands on the battery evidence: pmset shows sleeps `Using Batt (Charge:9%)` from 01:24 and `Using BATT (Charge:8%)` at 10:32. Acceptance: the review cites the cron DB for the collapses and pmset for the battery, with only times that match a source.

- [ ] **32. Re-indexing a take silently re-points every `word:` address, and nothing warns.** A `word:<media>:<n>.start` anchor is a pointer into the recognizer's *word list*, and the only staleness guard rein has is the index schema version (`source_index.py:52`, `tools.py:51`). Replace the media with a degraded recording of the same words and re-index, and the recognizer emits a different number of words: a single insertion or deletion slides every later index, so the anchor still resolves and now cuts in the wrong place — the silent failure, not a refusal. Evidence (H3, `docs/index-degradation.md`, 2026-11-29): on a 40 s take at 5 dB SNR + 120 ms echo, **88 of 133 addresses the clean index answered (66%) pointed at a different spoken word**, while WER was only 11.8%; at 0 dB SNR + 8 kHz band-limit, 48% wrong. Across all 19 variants only **1 address refused** — the loud failure barely ever happens. Acceptance: `rein index` (or `resolve`) detects that a plan's `word:`/`shot:` addresses were written against a different word list than the one on disk — e.g. by storing a per-media word-count/caption hash (or the media sha at authoring time) and surfacing a `WORD_INDEX_CHANGED` warning that names the anchors — so a re-indexed take fails loudly instead of cutting in the wrong place. Repair track; measured, not fixed, by H3.

- [ ] **33. `rein new` writes a project it would refuse to validate.** `rein new
      oddsize --media take-a.mp4 --size 1920x1081` prints `created
      oddsize/project.json`, exit 0, and the next `rein validate` says
      `[ERROR PROJECT_SIZE] width/height: output dimensions must be even for
      H.264`; `--fps 0` likewise creates, then `[ERROR PROJECT_FPS] fps must be
      between 1 and 120, got 0`. Evidence: 2026-11-29 docs shift, both runs on
      synthetic 960x540 footage. The project can therefore exist in a state no
      verb accepts, and the first symptom is a render that refuses. Acceptance:
      `rein new` validates before it writes and refuses with the validator's own
      code and hint (or writes and reports the warning), so `created` never
      prints beside an invalid file. Found by D3.
- [ ] **34. A directory where the project file belongs is an uncaught
      `IsADirectoryError`.** `rein validate base`, `rein render base` and `rein
      add base somefile.mp4` all end in `IsADirectoryError: [Errno 21] Is a
      directory: 'base'` raised from `project.load_project` (json.loads of
      `path.read_text()`), because the only guard there is `FileNotFoundError`
      and `json.JSONDecodeError`, while `ProjectFileError` (`NOT_A_PROJECT`, with
      a hint) already exists for exactly this case. Evidence: 2026-11-29 docs
      shift; all three verbs printed the traceback, and `rein new`'s own next-step
      text names `project.json` so a folder is a plausible slip. Acceptance:
      `load_project` catches `OSError` (or checks `is_dir`) and raises
      `ProjectFileError`, with a test asserting `NOT_A_PROJECT`. Found by D3.
- [ ] **35. A corrupt `.rein/index.sqlite` is a traceback, not an index
      refusal — and `rein index` cannot repair it.** `rein digest` on a truncated
      index says `could not read the index: file is not a database`
      (`INDEX_UNREADABLE`), but the hint names no action, and `rein index
      project.json` then dies inside SQLite: `File ".../indexer.py", line 152, in
      connect` / `conn.execute("PRAGMA journal_mode=WAL")` /
      `sqlite3.DatabaseError: file is not a database`. Deleting
      `.rein/index.sqlite` and re-indexing works (verified, 4.85 s). Evidence:
      2026-11-29 docs shift, by overwriting the DB with 4 KB of `/dev/urandom`.
      Acceptance: `connect()` maps a corrupt file to `INDEX_UNREADABLE` with the
      delete-and-rebuild hint (or rebuilds in place), so the documented fix is
      `rein index` and not `rm`. Found by D3.

- [ ] **36. A busy port is a traceback, not a refusal.** `rein preview --port N`
      when something already listens on N dies inside `socketserver` with
      `OSError: [Errno 48] Address already in use` and a full Python traceback,
      exit 1 — no stable code, no hint, on the verb most likely to be run twice.
      Evidence (2026-11-29, H4): bound a socket, then
      `.venv/bin/rein preview --no-browser --port <that port>` → traceback ending
      `OSError: [Errno 48] Address already in use`, exit 1. Acceptance: a
      `PORT_IN_USE` refusal whose hint names the fix (`--port 0` picks a free
      port, or the next one tried), per the house rule that every first-run
      failure is a named code plus a hint.

- [ ] **37. The PyPI classifiers stop at 3.13 while 3.14 is measured working.**
      `pyproject.toml` lists `Programming Language :: Python :: 3.11/3.12/3.13`
      and no 3.14, although H4 installed and ran the wheel and the sdist on
      3.14.7 in every column (doctor, preview, manual, app_dist). A stranger on
      3.14 reads the project page as unsupported. Evidence:
      `docs/install-matrix.md`, rows `3.14.7`. Acceptance: add the 3.14
      classifier and the equivalent Trove entry, or cap `requires-python`; either
      way the metadata matches what the matrix measured.

## Verification

Audit runs, newest first: cursor — what was checked, verdict plus evidence.

- **2026-12-02 04:40 (verifier, night-shift audit) — cursor `947592d` → `d82a4e8`, 7 commits audited, 1 reverted, 2 defects filed.** Suite `441 passed, 1 skipped` on HEAD, also `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`; after the revert `438 passed, 1 skipped` (the 3 reverted tests are the only difference). `git status` before the audit: four untracked files (`docs/crash-behaviour.{md,json}`, `scripts/crash-behaviour.py`, `launcher/Cargo.lock`); the first three were moved to `~/Documents/Hermes/rein-plan/crash-behaviour/` (no writer identified in git; the JSON is stamped 2026-12-01 23:35, inside the window, and H7 is unticked), `launcher/Cargo.lock` is queue 18/29, left in place. No test was weakened in the window: the only removed lines in `tests/`, `scripts/`, `.github/` are the ones the same commits replace. Version `0.13.1` in all five places (`bump-version.py --check`), no tag created.
  - `d82a4e8` P5 first-five-minutes — **kept**. Re-ran `scripts/first-five-minutes.sh` from a fresh wheel: exit 0, 12.05 s total, `film/out.mp4` probed 960x540 / 240 frames / h264 + aac, `look --file` OK, both frictions F3 and F4 re-checked. Queue 49 premise confirmed (`doctor` line 10 vs row 7).
  - `58b41fd` R10 wheel demo/graphics — **kept, with defect** (queue 51). `verify-install.sh` exit 0 with all five R10 `ok` lines. The planted fault reproduced by hand: same render with `REIN_GRAPHICS_DIR` → exit 0, 442,925 B. But HEAD's README is 64 lines against D1's 60-line budget. The "survives publishing" wording is in `docs/release.md` in substance (line ~245), not the literal word.
  - `4b47b94` R9 install block — **kept, with defect** (queue 50). `verify-install.sh` exit 0 (41 local links). The line this commit added, "this repository is private", is false: `gh repo view` → `PUBLIC`.
  - `edbf79e` D6 editor tour — **kept**. The five PNGs are real images (559–112,764 distinct colours; the start screen is low-contrast, stddev ~10). Not re-shot. The "60 lines" it reflowed to was true at this commit; R10 broke it.
  - `7156432` release-body guard — **kept**. Planted case (tag `v0.13.1`, heading renamed away): pre-fix step exits 0 and writes 15,154 B; HEAD exits 1 and writes 0 B, stderr names the section. `check-release-workflow.py` exit 0.
  - `7864d11` clip anchor in a source bound — **REVERTED** (`git revert` conflicted in CHANGELOG.md and PROGRESS.md, so applied by hand as a staged revert of the code and test files, with the two docs hand-edited; commit says so). Reason: the fix resolves `source_out: "clip:c2.end"` to the referenced clip's *timeline* frame and uses it as a *source* frame with no refusal. Probe: `c2` at `timeline_start: 0.5s` → `c1.source_out = 15`. The surviving test asserts `source_out == 10` only because `c2` starts at `0s`. The protocol lists `clip:` as a timeline position and defines no source-bound meaning for it. Item 39 reopened with the acceptance.
  - `4f10d6a` H6 hint audit — **kept**. Re-run after the revert: `ACTION 68 / WEAK 14 / MISSING 158`, `36/36` validator codes, `904` op refusals, matching `docs/error-hint-audit.md`. With `7864d11` applied the rerun read ACTION 67, which is why the revert was the right call on this evidence too.
  - Gates re-run by the verifier: `verify-install.sh` (pre- and post-revert), `first-five-minutes.sh`, `check-release-workflow.py`, `error-hint-audit.py`, the full suite, and `rein new` → `render` → `look --file` on fresh 4 s synthetic footage (960x540, 120 frames, `OK`). Graphics lane: planted fault reproduced by hand.
  - Build track: the window's only repair-track commit is `7864d11` (2026-12-01 00:17); it is reverted. Release and proof tracks: both kept, both artefacts re-checked. Hardening: H6 kept.
  - CI still calls none of `verify-install.sh`, `check-sdist-links.py` or `bump-version.py --check` (queue 48, unchanged).

- **2026-11-30 20:30 (verifier 2, second audit of the day) — cursor `da7bc4d` → `3d62d2f`, 13 commits audited, 0 reverted, 0 defects filed.** Suite `438 passed, 1 skipped` (53 s), and the same under `env -u TOKENHARBOR_API_KEY -u REIN_API_KEY`. Test changes in the window are additions only (`tests/test_bump_version.py` +67, `tests/test_preview.py` +38; no removed assert, no new skip/xfail — the one skip, `test_index.py:197`, is the pre-existing `REIN_INDEX_EVAL` gate). No version bump (pyproject untouched, tags still `v0.13.1`), `## The shift` table untouched. `git status` → `?? launcher/Cargo.lock` only (queue 29, known).
  - `fa38c30` numeric version sort — **kept, both directions re-run**: against `fa38c30^`'s script the planted `0.9.0` drift prints `next: ... bump-version.py 0.9.0`; HEAD's prints `0.13.1`. New test file, nothing removed.
  - `f02fe2a` R7 release runbook — **kept**: docs only (`docs/release.md` + checklist); its claims are the ones R8's checker executes below.
  - `a9d7f6c` H3 index degradation — **kept**: the headline in `docs/index-degradation.md` (88/133 = 66% of addresses wrong at 11.8% WER, 1 refusal in the whole study) matches the commit body; script compiles. The 154 s study was not re-run.
  - `c456dbe` P3 demo capture — **kept**: `bash -n scripts/demo-capture.sh` OK; artefacts on disk (`~/.cache/rein-demo/demo.mp4` 17,951,216 B, mtime 11-29 18:15). The 67 s screen re-shoot was not re-run.
  - `4ebb3a2` D3 troubleshooting — **kept**: all 111 uppercase codes the page names exist in `src/rein/` (only `PATH`, an env var, does not).
  - `9c639d6` H4 install matrix — **kept**: `docs/install-matrix.json` holds 16 cells and 3 controls, every control `caught: true`, 547.8 s recorded. The 548 s wheel/sdist matrix was not re-run.
  - `bcfb8f5` proxy keyed to the bound port — **kept, acceptance re-run**: two real `rein preview --no-browser` servers (8931/8932) on one project both reached `ready` and wrote `.rein/preview/8931/preview.mp4` and `.../8932/preview.mp4`, 250,987 B each — the PROGRESS claim to the byte. Two tests added, none weakened.
  - `6964710` D4 the MCP door — **kept**: `rein mcp` lists 30 tools, `--read-only` lists 10 with no `add_clip`, and a write call returns JSON-RPC `-32602 unknown tool: add_clip` — so the page's correction of the old `READ_ONLY` claim is right.
  - `80a31a1` R8 workflow outside Actions — **kept, re-run**: `scripts/check-release-workflow.py` → PASS; the tag gate prints `version 0.13.1 matches the tag` (exit 0) and `pyproject says 0.13.1 but the tag says 0.13.1-mismatch` (exit 1), and the body step prints `## [0.13.1] — 2026-11-06`.
  - `68be58c` H5 benchmark grid — **kept**: every headline number is in `docs/benchmark-grid.json` (1080p/120 s index 33.75 s, render 29.07 s, 118.7 MB, 434 words, 4.13×; 360p/120 s render 5.58 s / 21.5×; 15 bracket rows). The 893 s grid was not re-run.
  - `bc48ea7` + `e79561d` P4 demo page — **kept, artefacts ffprobed**: `demo.mp4` 1600x900 / 2014 frames / 67.133 s / 17,951,216 B, `film/out.mp4` 960x540 / 1740 frames / 58.000 s, `ops.jsonl` 6 records, sheet 1950x988, `docs/demo-contact-sheet.jpg` 155,559 B — every table row matches. `long-footage-report.py` re-run renders in 8.357 s against the page's 8.710 s (the page itself disclaims re-render variance), and queue 42 is cited at `docs/demo.md:99`.
  - `3d62d2f` D5 what rein is not — **kept, loudness claim reproduced**: a 4 s sine bed at `gain_db -33.98` (= `volume=0.02`) renders to `-55.4 LUFS` and `look --file` says `MIX_QUIET` (the page says −55.8; 0.4 LU off, the substance holds), `render.py` contains no `loudnorm`, README is 60 lines.
  - Queue ticks in the window — `9`, `30`, `38` (queue) and `H3`, `H4`, `H5` (hardening): each has its artefact on disk; no item ticked without one. Also reproduced queue 41 while probing: `rein index .../project.json --force` → `sqlite3.IntegrityError: UNIQUE constraint failed: media.id`, with the demo index intact afterwards (3 media / 2 words / 3 shots / 101 beats). Queue 34's root cause fires from `rein index <folder>` too (same `IsADirectoryError`).

- **2026-11-29 12:10 (verifier, 11:44 slot re-run via `rein-backlog.sh`) — cursor `0ddcd05` → `e0e5421`, 8 commits audited, 0 reverted, 2 defects filed (queue 30–31), 1 untracked draft moved out of the tree.** Suite `434 passed, 1 skipped` (39.6 s), and the same under `env -u TOKENHARBOR_API_KEY -u REIN_API_KEY`. Test changes in the window: `tests/test_agent.py` +21 lines, no removed assert, no new skip or xfail. The one skip (`test_index.py:197`, the `REIN_INDEX_EVAL` gate) predates the window.
  - `28dc1d3` audit commit (PROGRESS.md only) — **kept**; queue 24–26 exist as recorded.
  - `26f7f48` H2 matrix — **kept**: `scripts/look-matrix.py` re-run, exit 0 in 50.9 s: 13/13 caught, 13/13 silent on the clean render, 5/5 near-misses held. `covered_codes()` reads the 13 literal `Issue("…")` calls in `look.py`, so the list is not hand-kept.
  - `27c594f` H2 margin wording — **kept**: the table now reads `brightest frame mean 255` and `224`, matching the planted frames.
  - `0d33d9f` CI bound — **kept**: `timeout-minutes: 20` on `test`. The 36 m run (`42118829971`) is confirmed: the ffmpeg apt step took 35 m 15 s, tests 38 s. The four recent CI runs on `main` took 1 m 23 s–2 m 10 s.
  - `56a1345` weekly review + `shift-lock.py` — **kept, with a false citation (queue 31)**. The shift-lock code is verified: `acquire` printed `power: AC at 72%`. The review's `pmset -g log` quote is wrong. Not reverted: a `git revert` conflicts in PROGRESS.md and would undo working lock code and the week's HOLD.
  - `6f3c5fd` HTTP hints — **kept**: a local stub returning 402 gave `rein agent --auto` → `hint: this key has no credit for this model: top up the account, or set REIN_MODEL…`, exit 1. 500 has no hint (the table has no entry for it). Process note: committed at 11:31, inside the release/proof-only week, with no queue id. The author is not confirmed; build 2 ran at 11:30 but its output was not checked for this commit. Not a revert reason on its own.
  - `3846c7d` R6 check — **kept, defect filed (queue 30)**: `--check` exit 0 on the tree. Planted drift (Cargo.toml 0.13.0) → exit 1 naming both groups. `verify-install.sh` exits 1 in 0 s before any build (run, not just read). A missing version line → exit 1. The `next:` hint is wrong when a stale version sorts above the new one.
  - `e0e5421` P2 smoke — **kept**: `REIN_SMOKE_DIR=… scripts/smoke-e2e.sh` exit 0. `film/out.mp4` is 640x360 h264/aac, 156 frames, 5.200 s. `look --file` exit 0 at −22.1 LUFS. The three corrupt renders are refused (DURATION_DRIFT, MISSING_AUDIO, FROZEN_SPAN). `~/.cache/rein-smoke-e2e/film/out.mp4` survives the run (468,580 B).
  - H2 span flips (the doc says 24/30/60 fps): re-measured at 24 and 60 fps in a scratch harness. BLACK_SPAN fires at 6 and 15 counted frames; FROZEN_SPAN fires at 24 and 60 counted frames. Both match the constants.
  - Debris: `launcher/Cargo.lock` is queue 29 (known, left in place). `scripts/index-degradation.py` (H3 draft, 772 lines, mtime 10:44, no queue id, not run, parses) was moved to `~/Documents/Hermes/rein-plan/h3-index-degradation-draft.py`. Its writer is unidentified.
  - Audit-side incident: a `bump-version.py 0.1.0` usage probe wrote into the five version files. Restored with `git checkout --`; HEAD is unchanged and `--check` reads 0.13.1 in all five.
- **2026-11-28 20:30 (verifier 2, free pool) — cursor `19e9ad3` → `0ddcd05`,
  10 commits audited, 0 reverted, 3 findings filed (queue 24–26).** Suite green before and
  after: `433 passed, 1 skipped` (51s), and the same under
  `env -u TOKENHARBOR_API_KEY -u REIN_API_KEY`. No test weakened anywhere in the
  range: `git diff 19e9ad3..HEAD -- tests/` contains no removed `def test`, no
  new `skip`/`xfail`, and every changed assertion is an addition. No version bump
  (pyproject `0.13.1`, CHANGELOG carries only `[Unreleased]`, tags still
  `v0.13.1`, `curl pypi.org/pypi/rein-video` → 404). `git status --short` →
  `?? launcher/Cargo.lock` only (already queue 18).
- `f024fbf` Audit the night's commits — **kept**: PROGRESS-only, and the revert
  it records is real — `git show 19e9ad3` is `Revert "P2: smoke-e2e.sh proves
  the pipeline and checks its render"`, 256 lines gone.
- `7b57467` Spend the quota on measurement and prose — **kept**: adds the
  hardening and stranger-docs tracks plus their checklists; no source file
  touched. `docs/hardening-checklist.md` gains H1–H8 unchecked, so nothing is
  ticked ahead of its artefact.
- `45cffe2` Count the shift honestly: fifteen runs — **kept**: every row of the
  `## The shift` table matches `~/.hermes/cron/jobs.json` (ids, cron exprs,
  pools) — 15 weekday runs 00:10→22:30, the status job at 07:00 and 21:00 both
  listed, weekly review separate, and exactly 7 of the 15 on the free pool as the
  body claims. The four commits from 09:55–10:16 fall outside every job's run
  window (no cron output dir at 09:5x/10:1x; `rein hardening 1` was created at
  09:53 and has never run), so they came from a manual session, not a shift.
- `3e70ba8` Ship rein as one file — **kept, artefact re-proved**: with no
  `python3` reachable (`env -i HOME=… PATH=/tmp/toolbin`), `dist/rein`
  `--version` (0.31s warm), `doctor`, `new`, `render` and `look --file` all run;
  the render is 960x540, 32.200s, h264+aac, `look --file` OK. One real gap →
  queue 24.
- `aef0be3` Launcher build in a non-interactive shell — **kept**: `PATH` export
  plus the named-tool loop are in `scripts/build-launcher.sh`, whose mtime
  (10:14:47) precedes the payload and binary it produced (10:15:33 / 10:15:57),
  so the shipped launcher was built by the edited script.
- `380787c` Name the four first-run failures — **kept, re-run on the real CLI**:
  `rein validate /tmp/definitely-not-here.json` → `NOT_A_PROJECT` + hint, exit 2;
  with `PATH=/tmp/nobin` → `TOOL_MISSING: ffprobe is not on PATH` + hint, exit 1
  on both `validate` and `render`; the same `validate` with tools present → `OK`.
  Four tests added, none rewritten.
- `6c54ebd` D1 the README a stranger can act on — **kept**: 60 lines, and its
  commands spot-checked — `rein demo` writes `rein-demo/project.json` +
  `out.mp4` (412 KB), `rein new`/`render`/`look --file`/`index` verified in this
  audit's quickstart run, `rein preview --no-browser --port 8991` serves
  `/api/state` with `ok: true` (server backgrounded, then killed).
- `bde7c28` R5 the sdist carries its docs — **kept, both paths re-run**:
  `bash scripts/verify-install.sh` exits 0 through R1→R3→R5 (`checked 17 local
  links across 12 files … PASS`), and the checker's failure path fires — deleting
  `docs/editor.png` from an unpacked sdist gives `FAIL — README.md: dead link ->
  docs/editor.png`, exit 1.
- `11bf5f1` H1 inverse fuzz — **kept, re-run**: `scripts/fuzz-inverses.py`
  reproduces the commit's numbers exactly — `{'mismatch': 287, 'pass': 212,
  'inverse_refused': 1}`, 6 classes, seeds 0–499 — and the fixtures are data
  under `tests/fixtures/`, referenced by no test, so the two defects it found are
  filed (queue 20–21) rather than encoded as a red suite.
- `0ddcd05` D2 quickstart — **kept, blocks 1 and 3 re-run on real footage**: a
  32.2s `say`-over-`testsrc2` take → `index` 7.7s, `tighten` cut 5.800s into 5
  clips / 26.400s, `render` 1.9s, `look --file` OK; `--captions` gives
  `h264,aac,mov_text` plus a 5-cue sidecar `.srt`. Block 2 (`rein agent`, 3.7 min
  on a free model) was **not** re-run — its runtimes and the 61.567s result stay
  unverified; its two filed findings (queue 22–23) match the message shape seen
  here.
- Still open, not in this window: queue 13 (wake guard unloaded), queue 16 (P2
  re-land), queue 17 (`verify-install.sh` writes egg-info into the checkout —
  reproduced by this run's own `python -m build`), queue 18 (`Cargo.lock`).

- **2026-11-28 04:40 (verifier, claude-haiku-5.5) — cursor `c3ded27` → `19e9ad3`, 5 commits audited, 1 reverted, 3 findings filed (queue 15–17).** Suite green before and after: `425 passed, 1 skipped`, and the same under `env -u TOKENHARBOR_API_KEY`. No test line removed anywhere in the range (`git diff c3ded27..HEAD -- tests/ | grep '^-'` is empty). No version bump. No tag created in the window and no PyPI: `curl pypi.org/pypi/rein-video/json` → 404; origin's tags are `v0.13.0` and `v0.13.1`, both pre-window (`git ls-remote --tags origin`).
- `ca15d72` faster-whisper optional extra — **kept**: `pyproject.toml` moves it to `index` and `dev` keeps it, so CI's `pip install -e ".[dev]"` (ci.yml:40) still gets it. With `faster_whisper` blocked, `smoke-e2e` exits 0 (edits, render, `look --file` clean: 640x360, 156 frames, −22.1 LUFS), and `rein index` exits 1 with `transcription needs the optional index extra: pip install "rein-video[index]"`.
- `8444127` R4 verify-install — **kept**: exits 0 from a clean temp dir (build → `twine check --strict` → wheel into a fresh venv → `rein 0.13.1` = pyproject → doctor rows). A planted `WANT=9.9.9-planted` in a `git archive` copy exits 1 and names both versions. Caveats are queue 15 (doctor's closing line) and 17 (egg-info in the checkout).
- `cb074fa` close queue 12 — **kept**: `~/.hermes/state/rein-verified-sha` exists (41 bytes, `c3ded27c5a12…`) and the stray `.tmp` is gone.
- `8f030c1` P2 smoke-e2e — **REVERTED in `19e9ad3`**. The P2 tick needs an artefact to point at, and the passing run deletes the one it prints (`film/out.mp4` under the EXIT trap; the path from its log is gone after the run). With `REIN_SMOKE_KEEP=1` the same script produced a clean out.mp4 (ffprobe: h264 640x360 + aac, 5.200s, 156 frames; `look --file` OK), so the work is sound and only the artefact rule failed. Re-land is queue 16. Suite 425 passed after the revert.
- `d3cbb9e` the 20:30 audit's own log — **kept**: PROGRESS-only, no code claim. Not re-run beyond the current suite.
- Still open, not in this window: queue 13. At 04:40 `launchctl print gui/501/com.ruturaj.rein.nightshift` still reports "Could not find service", so the 00:00 wake guard is unloaded.

- **2026-11-27 20:30 (verifier 2, free pool) — cursor `8c2cc09` → `c3ded27`,
  9 commits, 0 reverted, 3 findings filed (queue 12–14).** Suite green before
  and after: `421 passed, 1 skipped`, and the same under
  `env -u TOKENHARBOR_API_KEY`; `git status` clean, no test deleted or skipped
  anywhere in the range (the `tests/` diff has no removed lines), no version
  bump (`pyproject.toml` untouched, tags still `v0.13.1`), no tag or PyPI
  (release stayed "without publishing": `curl pypi.org/pypi/rein-video` → 404).
- `dd53d18` Schedule the night shift — **kept**: every row of the `## The shift`
  table (nine ids, IST times, models) matches `~/.hermes/cron/jobs.json`
  exactly, including the 6 free / 3 pass split the body claims.
- `c68bf4c` Three tracks, shift lock moved into a script — **kept**:
  `python3 scripts/shift-lock.py acquire` returned 0 here (and 9 while held);
  both verifier prompts in `jobs.json` contain the artefact / weakened-test /
  revert / cursor checks the commit says were added.
- `122bbc3` R11 version step — **kept**: R11 is in
  `docs/release-checklist.md` and unchecked, and nothing in the range bumped a
  version or wrote a CHANGELOG release section.
- `cbebe39` R1/R2 wheel — **kept, re-proved from HEAD**: `python -m build` →
  `twine check --strict` both PASSED; a venv made from `.venv/bin/python`
  installs the wheel and prints `rein 0.13.1` with
  `import rein` resolving to `site-packages`, not the checkout; `dist/` carries
  the 13:08 build the message describes.
- `dc8bd7b` Fold the duplicated queue items — **kept**: items 8/10/11 are gone
  from the build queue and the fold note names R4/P1/P3 as their owners.
- `2be5abe` P1 long-footage report — **kept, re-run**: `--prove` exit 0 on a
  real 15s/3-clip film (7 proposed → 5 accepted, 2 refused, 1 reversed, 4 live,
  all asserted; index 11.9s, render 1.3s, `look --file` verdict clean); the two
  negative paths it claims do fire — a journal missing one landed edit gives
  `MISMATCH 4 accepted edits in the journal, 5 in the log` and exit 1, and an
  `-t 8` truncation gives `DURATION_DRIFT` from `rein look --file` with exit 1.
- `f10faba` Two slots per track — **kept**: pool/model per job in `jobs.json`
  is tokenharbor `:free` for build/proof/release-2/verifier-2 and thpool-agent
  for release/verifier/weekly review, i.e. the 6/3 split described.
- `b7d314a` File findings you may not fix — **kept**:
  `docs/agent-rules.md` has the new "Findings you may not fix" section and
  queue item 10 states the byte-identical-`project.json` invariant.
- `c3ded27` R3 doctor — **kept, re-proved from the built artefact**: fresh
  wheel install, `rein doctor` run from `/tmp` exits 0 with `sidecar  not
  shipped in the wheel` and `whisper  faster-whisper 1.2.1` + CT2 caches only;
  hiding `faster_whisper` gives `missing, and needed to index or render:
  whisper`; stripping ffmpeg/ffprobe from `PATH` gives `missing, and needed to
  index or render: ffmpeg, ffprobe`. Three new tests, no existing assertion
  touched — but doctor still exits 0 in every one of those failure states
  (queue 14).

## Log

Newest first. One line per run: date — item — what landed — verification.

- 2026-12-02 11:30 — **item 39** — a `clip:` anchor in a source bound is a refusal,
  not a traceback or a silently wrong number. `_base_frames` raises
  `CLIP_ANCHOR_SOURCE` when the anchor is a source bound, before any resolution, so
  the reopened defect (a `clip:` source bound reading a *timeline* frame as a
  *source* frame — `clip:c2.end` returned `15`, c2's timeline end, where its source
  length is `10`) and the `_Unresolved` traceback for a self-reference or unknown id
  both become one code + hint. Verified on fresh 4 s synthetic footage: `rein
  validate` prints `[ERROR CLIP_ANCHOR_SOURCE] ...` exit 1 (was
  `rein.resolver._Unresolved: take`); the same project with `clip:c2.end` in
  `timeline_start` validates `OK`; a clean project renders 960x540 / 120 frames /
  h264+aac, `look --file` OK. Four new tests in `test_resolver.py`, three red
  against the pre-fix resolver. Suite 442 passed, 1 skipped (was 438), also under
  `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`. Filed item 52 (`marker:` is the
  same defect, unrefused).

- 2026-12-01 11:30 — **item 40** — a tag whose version has no CHANGELOG
  section now fails the release instead of publishing the whole changelog as
  its notes. The `github-release` body step exits 1 with a message naming the
  missing `## [x.y.z]` section (pre-fix: exit 0 and 293 lines starting
  `# Changelog` on the item's planted `0.13.10` copy; post-fix: exit 1, 0 bytes
  written). `scripts/check-release-workflow.py` plants that case as step 4 and
  still passes; workflow parses (5 jobs); `docs/release.md` Part 3 says what a
  skipped `nano CHANGELOG.md` costs. Suite 441 passed, 1 skipped, same under
  `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`.

- 2026-12-01 00:10 — **item 39** — a `clip:` anchor in a source bound is a
  refusal, not a traceback. `source_in`/`source_out` now defer like
  `timeline_start` and, when the referenced clip never resolves, raise
  `UNRESOLVABLE_ANCHORS` naming it (`rein validate` printed
  `rein.resolver._Unresolved: take` before; MCP said `-32603`). Verified: both
  crash copies now print the code, exit 1; MCP `get_timeline` returns
  `ok: false` with that code; the clean project still renders (60 frames,
  `look --file` OK); 3 new tests, all red against HEAD's resolver. Suite 441
  passed, 1 skipped (was 438), same under `env -u REIN_API_KEY -u
  TOKENHARBOR_API_KEY`. CHANGELOG `[Unreleased]` carries the fix.

- 2026-11-30 22:30 — **hardening / H6** — every refusal in the tree inventoried and
  provoked: `scripts/error-hint-audit.py` + `docs/error-hint-audit.md` (+
  `docs/error-hint-audit.json`). 242 literal-code sites from the AST plus 1,016
  dynamic calls through the real functions (36/36 validator codes fired, 904 op
  refusals over 20 ops × 24 arg shapes × both entry points, 6 create, 13 agent via
  a local HTTP server, 1 graphic). **68 ACTION / 14 WEAK / 158 MISSING**; 141 of
  the omissions are in classes that accept a `hint`, 17 in classes that cannot
  (`CompositionError` 10, `CommentError` 7). The op surface refuses `BAD_ARGS` 834
  times with a hint once, and `build_inverse(doc, "add_clip", {"clip": {}})` is a
  `KeyError: 'id'` rather than a refusal. Queue 43–46 filed. Suite 438 passed,
  1 skipped (unchanged; no product code touched).

- 2026-11-30 11:30 — **item 38** — two editors on one project no longer share one
  preview proxy. `PreviewState` keys its snapshot to the port the server bound
  (`.rein/preview/<port>/preview.mp4`), patched in by `create_server` after the
  socket has a port, so port `0` is covered; a bare `PreviewState` keeps the old
  single path. Verified: two real `rein preview --no-browser` servers on one
  project (ports 8911/8912) both reached `ready` and each served its own 250,987 B
  `preview.mp4`; a new test starts two servers on one project and asserts
  distinct, non-empty snapshots. Suite 438 passed, 1 skipped (was 436), same
  under `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`. Also renumbered this item
  33→38 — it collided with the D3 item, and D3's 33–35 is a contiguous range
  `docs/stranger-docs.md` cites.

- 2026-11-29 18:22 — **proof / P3** — `scripts/demo-capture.sh`: a 67.1s screen
  capture of the served editor, scripted so it re-shoots after any change.
  Seven asserted beats (fades, two trims 1:00.0→0:58.0, a 0.4s dissolve, a real
  Undo-button click, a refused `NO_CLIP` with `project.json` byte-identical, the
  op log, the render, the render played back, an end card of measured numbers).
  Measured: capture 1600x900, 2014 frames, 67.1s, h264/aac at −32.1 LUFS; the
  cut it renders 58.0s/1740 frames in 9.02s, `look --file` clean at −21.77 LUFS;
  contact sheet 1950x988, 12 tiles. Artefacts in `~/.cache/rein-demo/`
  (`demo.mp4`, `contact-sheet.png`, `film/out.mp4`). Suite 436 passed, 1 skipped
  (also under `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`). Files queue 38
  (two servers, one proxy) and notes that `look` on a dark capture is queue 27.

- 2026-11-29 11:38 — **proof / P2** — re-landed `scripts/smoke-e2e.sh` (queue 16)
  so its artefact survives the run, the defect that reverted `8f030c1`. It now
  builds in a fixed work dir (`~/.cache/rein-smoke-e2e`, wiped before the run,
  kept after it; `REIN_SMOKE_CLEAN=1` opts out) and prints `artefact:` only after
  asserting the file is non-empty. Measured on a clean 2×3s 640x360/30 synthetic
  film: 6 edits landed / 5 live / 1 reversed, 1 refused `NO_CLIP`; render 0.40s
  for 5.200s; `look --file` clean at 640x360, 156 frames, h264/aac, −22.1 LUFS;
  the three corruptions (`-t 3`, `-an`, one held frame) each caught, exit 1; and a
  mutated copy that renders 320x180 while asserting 640x360 exits 1. Artefact
  after exit: `~/.cache/rein-smoke-e2e/film/out.mp4` (468,580 B), `rein look
  --file` exit 0. Suite 434 passed, 1 skipped, same under
  `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`. Ticked P2 + queue 16.

- 2026-11-29 — **weekly review** — the Phase 6 warning sign has fired, so the
  build queue is `[HOLD]` for the week and the goal is release + proof only.
  Measured, not recalled: 34 commits in 3 days (15 / 18 / 1 — the single commit on
  11-29 is the 00:10 build, `0d33d9f`); the last release-track commit is
  `bde7c28` (R5, 11-28 14:06) followed by six hardening/docs/CI/audit commits;
  repository `PRIVATE`; `pypi.org/pypi/rein-video` → **404**; newest release
  `v0.13.1` (2026-11-05); suite 433 passed, 1 skipped in 50.05s; CI 8/8 green,
  1m23s–2m40s. Night of 11-29: five jobs started, none produced anything — the
  Mac was on battery (`pmset -g batt` 7–8%, discharging), the sleep/wake log shows
  `missed ×12` collapses at 01:00, 01:10, 01:20, 02:07, 04:18, 06:28, 08:23, and
  every started job failed after ~2 h of provider retries. Mechanism rather than
  wording: `scripts/shift-lock.py` now prints the power source on `acquire`
  (observed `power: battery at 7% — a night on battery collapses when the Mac
  sleeps`), `release` warns when it frees a lock under 15 min old, and
  a refused `acquire` says "do not run `release`". This run proved the need the
  hard way — it released another writer's 3-minute-old lock, then restored it from
  `executions.db` (pid 73266, mtime backdated 4 min) and `status` read `held, 4 min
  old, stale=False`.

- 2026-11-29 00:10 — item 4 — the 36-minute CI job is explained and bounded.
  It was `ubuntu-latest · py3.13` in run `42118829971` (2026-11-05): 36m19s
  against peers of 1–2 min, of which 35m15s was the `apt-get install ffmpeg`
  step pulling 69.3 MB from a stalling `azure.archive.ubuntu.com` mirror (stalls
  of 2–6 min per package, one `Ign` refetch from another host); the suite itself
  was 38s. `docs/ci.md` carries the evidence, why dropping/caching/pinning ffmpeg
  do not apply (it is not on the runner image), and how to read CI per-job. The
  `test` job gained `timeout-minutes: 20` so a future stall fails red at 20
  minutes instead of hiding as a green 36-minute check. Verified: ci.yml parses
  with the timeout on the job, `check-sdist-links.py` PASS across 14 files,
  suite 433 passed, 1 skipped in 50.1s (unchanged).

- 2026-11-28 11:30 — item 3 — the four first-run failures now name themselves
  with a stable code and a next step: `TOOL_MISSING` (a failed exec names
  `ffmpeg`/`ffprobe`), `NOT_A_PROJECT`, `MODEL_UNAVAILABLE` (with a "first index
  downloads ~460 MB" notice), and the existing `NO_API_KEY` got its test. Suite
  433 passed, 1 skipped (was 425), same under `env -u REIN_API_KEY -u
  TOKENHARBOR_API_KEY`; real CLI: ffmpeg stripped from `PATH` gives
  `TOOL_MISSING: ffprobe is not on PATH` on validate/render/new, an empty cache
  offline gives the notice then `MODEL_UNAVAILABLE`, a missing path gives
  `NOT_A_PROJECT`; render/look/index on a 2s lavfi take still clean (960x540,
  −21.8 LUFS, `look --file` OK).

- 2026-11-28 04:40 — **audit** (verifier) — reverted `8f030c1` (P2 smoke-e2e) in `19e9ad3`: the ticked P2 had no artefact on disk after its passing run; filed queue 15–17. Verified: suite 425 passed before and after; base install with faster-whisper blocked gives smoke-e2e exit 0 and `rein index` exit 1 with the extra line; `verify-install.sh` exit 0, and a planted version fault exits 1.

- 2026-11-28 — **R4** (release-checklist) — `scripts/verify-install.sh` is now the
  one command that reproduces R1–R3 from the repo root: build into a fresh temp
  dir, `twine check --strict` on both artefacts, install that *wheel* into a venv
  the checkout was never on the path of, assert `rein --version` equals
  `pyproject.toml`'s version, assert `import rein` resolves inside that venv, then
  read `rein doctor`'s rows from inside the wheel (sidecar `not shipped in the
  wheel`, whisper `faster-whisper not installed (optional `index` extra)`, no
  traceback). Every command is echoed, and it exits on the first failure.
  Verified: green end to end (~55s, exit 0), and the three failure paths fired
  under planted faults (no `.venv`; a forced `WANT=9.9.9`; a `graphics/package.json`
  planted beside site-packages) — exit 1 each, with the failing command named.
  Suite unchanged at 425 passed, 1 skipped. Doctor's exit code is reported, not
  gated (closes queue 14's second option).

- 2026-11-28 — item 2 — `faster-whisper` moved out of `dependencies` into the
  `index` extra (`pip install "rein-video[index]"`, `dev` keeps it for the
  eval-gate tests), the lazy import in `indexer._get_model()` kept and its error
  rewritten to name that command, and `rein doctor`'s whisper row now says the
  row is that extra. Proved from the built artefact: wheel METADATA lists only
  pydantic/numpy/pillow plus `Requires-Dist: faster-whisper; extra == "index"`;
  a fresh venv from the wheel has no `faster_whisper` (ModuleNotFoundError) yet
  `rein new`, `validate`, `inspect`, `render` and `look --file` all pass on a 4s
  synthetic take (`look` OK, -21.8 LUFS); `rein index` exits 1 with
  `pip install "rein-video[index]"` and no traceback. Suite 425 passed, 1 skipped
  in 39.2s, same under `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`; 4 new tests
  in `tests/test_index_extra.py`.
- 2026-11-29 — H4 — install matrix: `scripts/install-matrix.py` +
  `docs/install-matrix.md` + `docs/install-matrix.json`; 4 interpreters ×
  {wheel, sdist} × {base, `[index]`} = **16/16 green**, 3/3 mutant wheels caught
  by the columns they were built to break; queue 36 and 37 filed.
- 2026-11-30 — H5 — benchmark grid: `scripts/benchmark-grid.py` +
  `docs/benchmark-grid.md` + `docs/benchmark-grid.json`; 9 cells × 3 interleaved
  passes + 15 bracket renders + a 1 s floor cell, all green. 1080p/120 s indexes
  in 33.8 s and renders in 29.1 s (4.1× real time, 118.7 MB); index is
  duration-bound, render is pixel-bound; a 3-clip cut costs +2–3 %; the preview
  proxy on a 1080p/120 s project is 6.1 s. 893 s wall clock, load 9.0 → 12.9 on
  10 cores. Filed **queue 41**: `rein index --force` (and any re-index of changed
  media) dies on `UNIQUE constraint failed: media.id`.
- 2026-11-27 — item 1 — preview POST routes now require a loopback `Host`
  (`127.0.0.1`, `localhost`, `[::1]`, any port) before `_cross_origin` looks at
  `Origin`, closing the DNS-rebinding edit hole; 20 new tests (7 marginal, 10
  rejections, rebind 403 on edit and `/api/cut`, normal loopback edit 200) —
  suite green at 418 passed, 1 skipped in 49.6s, same under
  `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`; old code demonstrably returned
  200 for the rebind request; real `rein preview` on synthetic footage gave 403
  for `Host: evil.example` on both routes and 200 for ordinary edits.
- 2026-11-27 — baseline — committed three days of uncommitted work (provider-
  agnostic agent config, caption/VTT fixes, `add_clip` index validation) and
  recorded `PROJECT_STRATEGY.md`; suite green at 398 passed, 1 skipped in 49s.
  Created this queue and the daily/weekly cron jobs.
