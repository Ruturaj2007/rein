# Proof checklist

The load-bearing claim of this project — *an agent can cut a long real recording
and every edit is refused, attributed or reversed* — has never been tested on
real footage. The suite fakes media through `probe_fn`, so a green run coexists
with an unproven thesis. This file is the night work that produces the evidence
and the assets, so that when footage exists the numbers are generated, not
estimated.

The footage itself is a human dependency (see `PROGRESS.md`, B3). Everything
below must work *without* it: synthetic where possible, scripted either way.

Advance **one** unchecked step per night, prove it with real output (an artefact
you can point at, not a message), tick it, and log it.

- [x] **P1. `scripts/long-footage-report.py`.** Give it a project directory and
      it prints: media duration and fps, index wall-clock, edits proposed /
      accepted / rejected / reversed read from `.rein/ops.jsonl`, render
      wall-clock, and the `look --file` verdict. Run it on a synthetic project
      to prove the counts are right.
- [x] **P2. `scripts/smoke-e2e.sh`.** One command from a clean state: build a
      synthetic clip with ffmpeg, `rein new`, a few anchored edits, `rein
      render`, `rein look --file`. Exits non-zero if the artefact is wrong
      (missing picture, frozen span, missing audio), not merely if a command
      failed. This is the script that proves the pipeline to a stranger.
- [ ] **P3. A scripted 60-second demo capture.** `scripts/demo-capture.sh`
      drives a real edit end to end and writes an MP4 plus a contact sheet, so
      it can be re-shot after any change instead of hand-recorded once. OpenFilm
      has a launch video; this repo has none.
- [ ] **P4. `docs/demo.md`.** What the 60 seconds shows, the exact commands that
      produced it, and the numbers from P1 attached. A video without the numbers
      is marketing; the numbers are the claim.
- [ ] **P5. The first-five-minutes path.** From `pip install` (or a local wheel)
      to a rendered cut, written as commands that were actually run in order,
      with every friction point named where it occurs. This is the document that
      decides whether a stranger converts.
- [ ] **P6. Baseline cost numbers.** Index time per minute of footage, render
      time per minute of output, on a known synthetic project, recorded in
      `docs/index.md` or the report script's output. A long-footage claim without
      a baseline cannot be called fast or slow.

## Log

2026-11-27 P1 — `scripts/long-footage-report.py` (+ `--prove`), proven on a synthetic 15s/3-clip film: 7 proposals → 5 accepted, 1 reversed, 4 live, 2 refused (DECLINED, NO_CLIP), all counts asserted against by construction; index 7.7–12.7s for 15s of footage (1.2–2.0x realtime), render 1.3–1.6s for a 13s cut (8–10x realtime), `look --file` clean at −22.1 LUFS. Negative paths fire: `-t 8` truncation → DURATION_DRIFT, exit 1; journal missing one landed edit → MISMATCH, exit 1. Artefact: the temp dir `--prove` prints (`film/.rein/report/out.mp4`). Finding: refusals are persisted nowhere in rein, so `--attempts` (a driver-written journal) is the only way to count them; ops.jsonl alone reports "not recorded" rather than a false zero.

2026-11-28 P2 — `scripts/smoke-e2e.sh`: clean state to a checked render in one command, 5.4s wall (two 3s 640x360/30 ffmpeg clips → `rein new` → 6 anchored edits landed, 1 refused NO_CLIP, 1 reversed via undo → `rein render` 0.67s for a 5.200s/156-frame cut, 7.8x realtime, h264/aac, −22.1 LUFS → `look --file` clean). The script's own verdict asserts picture codec + canvas size + frames, audio codec + channels, and duration within one frame, and exits 1 on any of them; it does not trust `look`'s exit code. Proven to fail closed: a muted re-mux makes it exit 1 naming MISSING_AUDIO. Its step 6 self-tests the checker — truncated → DURATION_DRIFT, `-an` → MISSING_AUDIO, a still frame → FROZEN_SPAN, each caught with `look` exit 1. Artefact: the `artefact:` path the script prints (`film/out.mp4` in its temp dir). Finding: a batch fade on a clip that already carries a transition is refused TRANSITION_FADE_CONFLICT — correct, but it means a transition and a dip-to-black cannot share a cut in one op.
