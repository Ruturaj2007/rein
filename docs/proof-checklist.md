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
      **Re-landed 2026-11-29:** the first attempt (`8f030c1`) was reverted because
      its EXIT trap wiped the work dir on success, so the artefact it printed was
      gone by the time anyone looked. The work dir is now a fixed path
      (`~/.cache/rein-smoke-e2e`, wiped and rebuilt before the run, kept after it),
      and the run's last acts are `[[ -s $OUT ]]` plus printing the path — so the
      render at `~/.cache/rein-smoke-e2e/film/out.mp4` exists after the script
      exits. Artefact: that file (ffprobe 640x360, 5.200s, 156 frames, h264/aac,
      −22.1 LUFS), and `rein look --file` on it exits 0.
- [x] **P3. A scripted 60-second demo capture.** `scripts/demo-capture.sh`
      drives a real edit end to end and writes an MP4 plus a contact sheet, so
      it can be re-shot after any change instead of hand-recorded once. OpenFilm
      has a launch video; this repo has none.
      **2026-11-29:** the capture is a screen recording of the *served editor*
      (`agent-browser record`, 1600x900/30), not a composite: title card → three
      synthetic 20s takes laid by `rein new` → anchored fades → two source-time
      trims (1:00.0 → 0:58.0) → a 0.4s dissolve → the same edit undone by
      clicking the real Undo button → a refused `NO_CLIP` with `project.json`
      byte-identical (sha256 checked) → the op log on screen → the cut rendered
      behind the log → the finished file played back → an end card carrying the
      numbers this run measured. Every beat asserts what landed before the
      recording moves on. Artefacts: `~/.cache/rein-demo/demo.mp4` (67.1s, 2014
      frames, 1600x900 h264/aac, mix −32.1 LUFS) and
      `~/.cache/rein-demo/contact-sheet.png` (1950x988, 12 timestamped tiles);
      the cut it renders stays at `~/.cache/rein-demo/film/out.mp4` (58.0s, 1740
      frames, 960x540, h264/aac, −21.77 LUFS, `look --file` clean, 9.02s to
      render). Log reads 6 records: 5 landed, 1 reversed, 0 silent failures.
      Notes: the proxy resets to frame 0 after each edit (inside take-a's fade,
      i.e. black), so the capture parks the playhead at 20s and presses play;
      the script restores `~/.rein/recent.json` on exit because `rein preview`
      would otherwise leave the demo in the user's start screen.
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

2026-11-29 P3 — `scripts/demo-capture.sh`: a 67.1s screen capture of the served
editor, scripted so a re-shoot after a regression fails instead of shipping the
previous behaviour. Beats: title → `rein new` on three synthetic 20s takes
(1:00.0) → fades → two source-time trims (0:58.0) → 0.4s dissolve → real Undo
button click (transition_in back to 0.0) → `NO_CLIP` refused with project.json
byte-identical → op log on screen → render behind the log → the cut played back
→ end card with this run's numbers. **1600x900, 2014 frames, 67.1s, h264/aac,
mix −32.1 LUFS**; the render it produces is **9.02s for a 58.0s cut** (1740
frames, 960x540, −21.77 LUFS, `look --file` clean); contact sheet 1950x988 with
12 timestamped tiles. Log: 6 records, 5 landed, 1 reversed. Suite 436 passed, 1
skipped, same under `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`. Artefact:
`~/.cache/rein-demo/demo.mp4` (+ `contact-sheet.png`, `film/out.mp4`). Two
things the capture taught: an edit bumps the preview proxy, which restarts at
frame 0 — inside take-a's fade, so the stage goes black unless the playhead is
parked and playing; and two `rein preview` servers on one project share one
`.rein/preview/preview.mp4`, so a leftover second server fails the beat with
`preview.status: error` (filed as queue 38). `look` on the capture itself
reports `MOSTLY_BLACK` by design — that is queue 27, not a new defect.

2026-11-29 P2 — `scripts/smoke-e2e.sh` re-landed so the artefact survives the
run. Clean state → synthetic 2×3s clips (640x360/30) → `rein new` → 6 anchored
edits through `EditSession` (fades, two trims that leave transition handles, a
dissolve, one edit landed only to be undone) → the missing-clip proposal refused
`NO_CLIP` → log reads **6 landed, 5 live, 1 reversed, 1 refused** → `rein render`
**0.40s for 5.200s** → `look --file` verdict clean: **640x360, 30.000fps, 156
frames, 5.200s, h264/aac, mix −22.1 LUFS** (true peak −20.7 dBTP). The check can
fail: it catches `DURATION_DRIFT` (`-t 3`), `MISSING_AUDIO` (`-an`) and
`FROZEN_SPAN` (one held frame), each exit 1. The script's own gate fires too — a
copy that renders 320x180 while asserting 640x360 exits 1 with "picture is
320x180, expected 640x360". Artefact after the run (the defect that reverted
`8f030c1`): `~/.cache/rein-smoke-e2e/film/out.mp4`, 468,580 B, still present and
`rein look --file` exit 0. Suite 434 passed, 1 skipped, same under
`env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`.

2026-11-27 P1 — `scripts/long-footage-report.py` (+ `--prove`), proven on a synthetic 15s/3-clip film: 7 proposals → 5 accepted, 1 reversed, 4 live, 2 refused (DECLINED, NO_CLIP), all counts asserted against by construction; index 7.7–12.7s for 15s of footage (1.2–2.0x realtime), render 1.3–1.6s for a 13s cut (8–10x realtime), `look --file` clean at −22.1 LUFS. Negative paths fire: `-t 8` truncation → DURATION_DRIFT, exit 1; journal missing one landed edit → MISMATCH, exit 1. Artefact: the temp dir `--prove` prints (`film/.rein/report/out.mp4`). Finding: refusals are persisted nowhere in rein, so `--attempts` (a driver-written journal) is the only way to count them; ops.jsonl alone reports "not recorded" rather than a false zero.
