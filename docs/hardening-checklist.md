# Hardening checklist

Quota is cheap and the product's weaknesses are **unmeasured**, not unbuilt. Every
step here turns compute into evidence: it scales with tokens, adds no surface, and
produces an artefact someone can read. Nothing here adds a verb, an op or a tool.

Advance **one** step per run. One artefact, one table, one verdict — and if the
finding is bad news, that is the deliverable.

- [x] **H1. Inverse fuzz.** Generate seeded random op sequences (grow the timeline,
      then trim/move/speed/fade/duck/transition/layout/graphic/markers/media/tracks),
      apply each as a batch, apply its inverse, and assert `project.json` is
      **byte-identical** to before. 500 sequences, no media decode needed (fake
      probes), failures printed with the sequence that produced them. This is the
      single highest-value stress test in the repo: the inverse discipline is the
      product's whole claim and it has only ever been tested by hand-written cases.
      Acceptance: `scripts/fuzz-inverses.py`, a pass/fail count, and any counter-
      example committed as a **fixture plus a queue item** — never as a failing
      test, because `main` stays green.
      **Done 2026-11-28:** `scripts/fuzz-inverses.py` + `docs/inverse-fuzz.md`.
      500 sequences → 212 restored byte-identically, 287 did not, 1 inverse refused;
      every failure is one of two bookkeeping bugs, filed as queue 20 (`add_graphic`
      leaves the lane it created) and 21 (`remove_media` reorders the list). Six
      minimised fixtures, the two decisive ones one op each.
- [x] **H2. The `look` code matrix.** 13 artefact checks, each with a planted
      defect that must fire it *and* a clean case that must not. Table in
      `docs/look-matrix.md`: code · how it was planted · caught · false-positive
      check. A checker nobody has watched fail is decoration.
      **Done 2026-11-28:** `scripts/look-matrix.py` + `docs/look-matrix.md`.
      Every `Issue(...)` in `look.py` (13) planted and caught, 13/13 silent on the
      clean render, 5/5 near-misses held, both span checks flip at their counted
      frame on 24/30/60 fps. Two false-positive classes measured and filed, not
      fixed: a dark film is `MOSTLY_BLACK` (an error, exit 1) and a 6 s locked-off
      shot is a `FROZEN_SPAN` error — queue 27 and 28.
- [x] **H3. Index degradation study.** Synthesise speech with `say`, then degrade
      it: white noise at several SNR levels, clipping, 8 kHz band-limit, phone-codec
      muffle, echo. For each, measure transcript word error rate and whether
      `word:` anchors still resolve to the right frame. Report where anchors break.
      This is the riskiest unknown in the product (messy real speech), and it can be
      measured today with synthetic audio.
      **Done 2026-11-29:** `scripts/index-degradation.py` + `docs/index-degradation.md`.
      19 variants (6 noise levels, 3 clips, 2 band-limits, mu-law, 2 echoes, 2 levels,
      3 combos) indexed through the real `index_project`; clean floor 2.2% WER. Clipping,
      band-limit, mu-law, echo and quiet alone stay ≤3.7% WER and ≥97% anchor hit. The
      failure is **5–0 dB SNR (+echo/band)**: 4–12% WER but **48–66% of clean-written
      addresses still resolve and now name a different word**; refusals are ~0 (1 total).
      Filed as queue 32 — a re-index gives no warning that addresses moved.
- [x] **H4. Install matrix.** The built wheel on every interpreter available
      (3.11–3.14) × base install and `[index]` extra: does it import, run
      `rein --version`, `rein doctor`, and one verb that does not need media.
      Table of pass/fail per cell, with the failing step named. "Works on my venv"
      is not an install claim.
      **Done 2026-11-29:** `scripts/install-matrix.py` + `docs/install-matrix.md`
      (+ the machine-readable `docs/install-matrix.json`). 16 cells — 4
      interpreters (3.11.16, 3.12.16, 3.13.15, 3.14.7) × {wheel, sdist} ×
      {base, `[index]`} — all green: install, import from inside the venv,
      `--version` = pyproject's, `doctor` truthful per variant, `new`+`validate`,
      `manual` from package data, `app_dist` in site-packages **and** the served
      `<script src>` over HTTP, and `preview.status: idle` on a fresh project.
      Three mutant wheels (no app assets, no manual, METADATA version lied)
      must and did turn exactly the expected columns red — 3/3 caught. Clean-venv
      install: 10 s base, ~37 s with the extra, 250–272 MB; the sdist builds and
      ships the same package data. 548 s wall clock. Two findings filed, not
      fixed: queue 36 (a busy `--port` is a traceback) and 37 (classifiers stop
      at 3.13 while 3.14 is measured working).
- [x] **H5. Benchmark grid.** Index and render wall-clock at 360p/540p/1080p ×
      5 s/30 s/120 s of synthetic footage, plus the output size. One table, committed
      under `docs/`. Numbers a stranger can compare against their own footage.
      **Done 2026-11-30:** `scripts/benchmark-grid.py` + `docs/benchmark-grid.md`
      (+ the machine-readable `docs/benchmark-grid.json`; `--from-json` rebuilds the
      report without re-measuring). 9 cells × 3 interleaved passes through the real
      CLI verbs, medians with min–max spread, plus 15 bracket renders (flat source,
      3-clip cut, preview proxy at each 120 s cell) and a 1 s fixed-cost cell.
      1080p/120 s: index **33.8 s** (3.6× real time, 434 words), render **29.1 s**
      (4.1×, 118.7 MB); 360p/120 s render 5.58 s (21.5×). Index is duration-bound
      (25.1/26.3/33.8 s at one duration), render is pixel-bound (8.8× → 4.1× across
      the grid); a 3-clip cut costs +2–3 %; the preview proxy on 1080p/120 s is
      6.1 s; the 1 s floor is 3.6 s index / 0.65 s render. 893 s wall clock, and the
      load average is measured and printed (9.0 before, peak 12.9 on 10 cores) because
      the Mac was not idle — passes exist to spread that drift. Two harness traps
      worth knowing: `rein index --force` cannot be used to repeat an index run
      (queue 41), and a 440 Hz tone costs the AAC encoder 5.3 s per 120 s against
      1.0 s for speech, so the flat bracket keeps the spoken audio.
- [x] **H6. Error-hint sweep.** Enumerate every refusal the codebase can produce
      (validator codes, `OpError`, `CreateError`, `GraphicError`, agent errors) and
      assert each has a hint that names an action, not a restatement. Gaps become
      queue items. A product that refuses well is the product.
      **Done 2026-11-30:** `scripts/error-hint-audit.py` + `docs/error-hint-audit.md`
      (+ `docs/error-hint-audit.json`). AST inventory of **242** literal-code
      refusal sites (+14 re-raised from exceptions, 36 with no stable code), then
      1,016 dynamic calls through the real functions: 36/36 validator codes
      planted and fired, 960 op calls (20 ops × 24 arg shapes × 2 entry points →
      **904** refusals, 7 codes), 6 create, 13 agent (local HTTP server, no
      provider, no tokens), 1 graphic. **68 ACTION / 14 WEAK / 158 MISSING**
      statically; **141 of the 158 omissions are in classes that accept a
      `hint`**, the other 17 in classes with no hint field (`CompositionError`,
      `CommentError`). The op layer is the worst surface: 834 `BAD_ARGS`
      refusals carry a hint **once**. One crash instead of a refusal
      (`KeyError: 'id'`). Four findings filed, not fixed: queue 43 (the 141
      omissions + ten hintless validator codes), 44 (the crash), 45 (6 of 13
      agent refusals hintless), 46 (`MEDIA_MISSING`/`NO_FILES` on `rein new`).
- [ ] **H7. Crash and corruption behaviour.** `kill -9` mid-`apply`: is
      `project.json` intact? A truncated final line in `ops.jsonl`: does the log
      still read? A read-only `assets/`: does the refusal say which path? Each as a
      scripted test, not a manual poke.
- [ ] **H8. Protocol conformance.** `docs/protocol.md` documents 20 ops and their
      args. Walk it against `ops.py` and the validator: every documented op and
      argument accepted, every documented refusal code real, no undocumented op.
      Drift between the promise and the code is what makes a protocol document a lie.

## Log

One dated line per run: step, the artefact, the numbers that mattered.

- 2026-11-28 15:00 — **H1** — `scripts/fuzz-inverses.py` + `docs/inverse-fuzz.md`:
  500 seeded sequences, faked probes, batch + recorded inverse, byte compare;
  **212 restored / 287 mismatch / 1 inverse refused**. Both defects are bookkeeping
  and are filed: `add_graphic` leaves the lane it created (267 sequences, and the
  inverse refuses `DUP_TRACK_ID` when the lane is re-created), `remove_media`
  reorders the list (42). Six minimised fixtures under `tests/fixtures/fuzz-inverses/`.
- 2026-11-28 22:30 — **H2** — `scripts/look-matrix.py` + `docs/look-matrix.md`:
  13 codes planted and caught, **13/13 silent on a clean render, 5/5 near-misses
  held**, both span checks flip at 7 and 30 counted frames and do the same at
  24/30/60 fps. Two false positives on ordinary footage filed as queue 27 (a dark
  film is `MOSTLY_BLACK`, an error, exit 1) and 28 (a 6 s locked-off shot is a
  `FROZEN_SPAN` error). 44 s wall clock.
- 2026-11-29 15:00 — **H3** — `scripts/index-degradation.py` + `docs/index-degradation.md`:
  `say`-synthesised 40 s take, 19 degradations (6 white-noise SNRs, 3 clips, 2 band-limits,
  mu-law, 2 echoes, 2 levels, 3 combos), each indexed through the real `index_project` and
  read back from `index.sqlite`. Clean floor **2.2% WER**. Clipping / band-limit / mu-law /
  echo / quiet alone: **≤3.7% WER, ≥97% of clean addresses still hit**. Worst: `call5`
  (5 dB SNR + 120 ms echo) **11.8% WER but 66% of addresses wrong** (88/133), `bad0` (0 dB
  + band-limit) 48% wrong; only **1 address refused in the whole study**. The failure is a
  resolved anchor that names the wrong word, not a refusal — filed as queue 32. 154 s wall
  clock.
- 2026-11-29 23:30 — **H4** — `scripts/install-matrix.py` + `docs/install-matrix.md`
  (+ `docs/install-matrix.json`): 4 interpreters (3.11.16/3.12.16/3.13.15/3.14.7) ×
  {wheel, sdist} × {base, `[index]`} = **16/16 cells green**, and **3/3 mutant wheels
  caught** by exactly the column they were built to break (no app assets → `app_dist`
  + served bundle; no manual → `manual`; METADATA version 0.0.0 → `--version`).
  Clean install 10 s base / 37 s with the extra / 250–272 MB; the sdist ships the same
  package data as the wheel. 548 s wall clock. Filed queue 36 (`preview --port` on a
  busy port is a traceback) and 37 (classifiers stop at 3.13; 3.14 measured working).
- 2026-11-30 15:00 — **H5** — `scripts/benchmark-grid.py` + `docs/benchmark-grid.md`
  (+ `docs/benchmark-grid.json`): 9 cells (360p/540p/1080p × 5/30/120 s) × 3
  interleaved passes through the real CLI, medians with min–max spread, 15 bracket
  renders and a 1 s floor cell. 1080p/120 s: index **33.8 s** (3.6× real time,
  434 words), render **29.1 s** (4.1×, 118.7 MB); 360p/120 s render 5.58 s (21.5×);
  index is duration-bound (25.1/26.3/33.8 s), render is pixel-bound (8.8×→4.1×); a
  3-clip cut costs +2–3 %; proxy snapshot 6.09 s; floor 3.59 s index / 0.65 s render.
  893 s wall clock, load average 9.0 → peak 12.9 on 10 cores (measured and disclosed).
  Finding, filed as **queue 41**: `rein index --force` — and any re-index of changed
  media — dies on `sqlite3.IntegrityError: UNIQUE constraint failed: media.id`, so no
  index can ever be refreshed; the grid repeats an index by clearing `.rein/` instead.
- 2026-11-30 22:30 — **H6** — `scripts/error-hint-audit.py` + `docs/error-hint-audit.md`
  (+ `docs/error-hint-audit.json`): 242 static refusal sites from the AST, 1,016 dynamic
  calls (36/36 validator codes fired, 904 op refusals over 20 ops × 24 arg
  shapes × 2 entry points, 6 create, 13 agent through a local server, 1 graphic).
  **68 ACTION / 14 WEAK / 158 MISSING**; 141 of the missing are in classes that accept
  a hint, 17 in classes that cannot (`CompositionError` 10, `CommentError` 7). The op
  layer is `BAD_ARGS` 834 times with a hint once; one `KeyError: 'id'` crash on
  `build_inverse(doc, "add_clip", {"clip": {}})`. Queue 43–46 filed. 1.0 s wall clock
  (no media decode); suite untouched.
