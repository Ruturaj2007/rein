# The `look` code matrix — H2

Generated 2026-11-28 17:24 UTC by `scripts/look-matrix.py` (rein 0.13.1 · Python 3.14.7 · Darwin arm64).

## What was measured

`rein look --file` is the only code in rein that reads the rendered bytes. Each
artefact check is a claim that a defect of a particular shape cannot leave the
building. This measures the claim from both sides: every defect is planted with
ffmpeg and the real CLI is run against it, and the same code is checked to stay
silent on a clean render of the same project. Each planted file is also *scanned*
and described in the terms the checks use, so a missed code can never be blamed on
a plant that silently did nothing.

## Method

- One 4 s project at 30fps for the matrix: `testsrc2` moving pattern + pink noise,
  960x540, made with `rein new` and rendered with `rein render`. Two more
  projects (24fps, 60fps) carry the frame-rate cross-check, and a 6 s one carries the
  long-static case; each is built and rendered the same way.
- Every planted file starts from that clean render and changes exactly one thing
  (a `drawbox` span, a `-t`, an `-an`, an `-af`, a re-time), so a code that fires is
  firing on the defect and not on a different picture.
- The check itself is the CLI: `rein look <project> --file <planted> --json`, whose
  `issues[].code` is parsed. That covers argument plumbing and timeline comparison,
  not only `check_render`.
- Coverage is discovered from the source: every `Issue("CODE", …)` in
  `src/rein/look.py` must appear in the matrix.
- The "in the file" column comes from scanning the planted file after the fact, so
  it states the defect's measured size (frames, LUFS, dBTP, duration), not its
  intent.

## Results

Clean render first: **0 issue(s)**, -17.1 LUFS integrated, -6.9 dBTP. Codes in `look.py`: **13**, in the matrix: **13**, uncovered: **none**.

| code | how it was planted | in the file, as measured | caught | exit | other codes | clean silent |
|---|---|---|:--:|:--:|---|:--:|
| `BLACK_SPAN` | 0.5 s of full-frame black at 1.5 s (`drawbox t=fill`) | 15 black frames, 14 unchanged frames | yes | 0 | — | yes |
| `WHITE_FLASH` | 3 frames of white at 2.0 s (`drawbox t=fill` white) | 3 white frames, brightest frame mean 255, 2 unchanged frames | yes | 0 | — | yes |
| `FROZEN_SPAN` | one frame held for the whole 4 s, audio from the clean render | 119 unchanged frames | yes | 0 | — | yes |
| `EMPTY_RENDER` | a single-frame PNG; ffprobe reads it as a video of no duration | 0.000s vs 4.000s, 25.000fps, no audio | yes | 1 | DURATION_DRIFT, FPS_MISMATCH, MISSING_AUDIO | yes |
| `DURATION_DRIFT` | torn off at 3.5 s (`-t 3.5 -c copy`) | 3.567s vs 4.000s, 2 unchanged frames | yes | 1 | — | yes |
| `FPS_MISMATCH` | re-timed to 25 fps (`-vf fps=25`) | 25.000fps | yes | 1 | — | yes |
| `SIZE_MISMATCH` | scaled to 640x360 against a 960x540 project | 640x360 | yes | 0 | — | yes |
| `MISSING_AUDIO` | audio dropped (`-an`), picture copied | no audio | yes | 1 | — | yes |
| `MOSTLY_BLACK` | black from 0 to 2.6 s — 65% of the frames | 78 black frames, 77 unchanged frames | yes | 1 | BLACK_SPAN | yes |
| `SILENT_MIX` | `anullsrc` replacing the mix | -inf LUFS, -inf dBTP | yes | 0 | — | yes |
| `MIX_HOT` | `volume=24dB` on the mix | -7.0 LUFS, 15.0 dBTP | yes | 0 | TRUE_PEAK | yes |
| `MIX_QUIET` | `volume=-20dB` on the mix | -37.2 LUFS, -26.7 dBTP | yes | 0 | — | yes |
| `TRUE_PEAK` | a -10 dB bed plus a 50 ms burst at ~0 dBFS at 2 s | -18.7 LUFS, -0.4 dBTP | yes | 0 | — | yes |

**13/13 planted defects caught; 13/13 codes silent on the clean render.**

## Threshold margins

The same codes, probed from the safe side of their limit. A checker that fires on
these is a checker that fires on anything.

| code | planted, deliberately under the limit | in the file, as measured | fired | verdict |
|---|---|---|:--:|---|
| `BLACK_SPAN` | a black dip under the 0.25 s minimum (5 frames asked for) | 6 black frames, 5 unchanged frames | no | held |
| `FROZEN_SPAN` | the picture held 0.6 s, under the 1 s minimum | 17 unchanged frames | no | held |
| `WHITE_FLASH` | a mean-224 frame at 2.0 s, under the 235 limit | brightest frame mean 224, 5 unchanged frames | no | held |
| `MIX_HOT` | +6 dB (about -11 LUFS), under the -9 limit | -11.0 LUFS, -1.2 dBTP | no | held |
| `MIX_QUIET` | -11 dB (about -28 LUFS), above the -30 limit | -28.2 LUFS, -18.3 dBTP | no | held |

**5/5 near-misses stayed silent.**

## Where each span check flips

The same defect at several sizes, to turn "0.25 s minimum" into counted frames.
`BLACK_SPAN` uses `max(2, int(fps*0.25))` and `FROZEN_SPAN` uses `max(2, int(fps*1.0))`; at
30fps that is 7 and 30 frames.

| check | planted | counted in the file | fired |
|---|---|---|:--:|
| `BLACK_SPAN` | 6 frames (0.200 s) | 6 frames | no |
| `BLACK_SPAN` | 7 frames (0.233 s) | 7 frames | yes |
| `BLACK_SPAN` | 8 frames (0.267 s) | 9 frames | yes |
| `BLACK_SPAN` | 9 frames (0.300 s) | 9 frames | yes |
| `BLACK_SPAN` | 15 frames (0.500 s) | 15 frames | yes |
| `FROZEN_SPAN` | 24 frames (0.800 s) | 23 frames | no |
| `FROZEN_SPAN` | 29 frames (0.967 s) | 28 frames | no |
| `FROZEN_SPAN` | 30 frames (1.000 s) | 29 frames | no |
| `FROZEN_SPAN` | 31 frames (1.033 s) | 30 frames | yes |
| `FROZEN_SPAN` | 45 frames (1.500 s) | 44 frames | yes |

The freeze sweep runs a frame high on purpose: `FROZEN_SPAN` counts frames whose change
from the previous frame is under the frozen threshold, and the *first* frame of a hold
differs from the moving frame before it by definition — so N held frames produce N-1
counted frames. The check needs 30 unchanged frames, which is a 31-frame hold (1.03 s).

## The same spans at other frame rates

Both minimums are derived from fps, so a check that counted frames instead of seconds
would pass at 30 and fail here. Each row is a separate project and render, not a
re-interpretation of the 30fps file.

| project fps | black minimum | 0.5 s black: counted / fired | freeze minimum | 1.25 s hold: counted / fired |
|---|---|---|---|---|
| 24 | 6 frames | 12 / yes | 24 frames | 29 / yes |
| 60 | 15 frames | 30 / yes | 60 frames | 74 / yes |

## Blind spots: legitimate footage the span checks cannot tell from a defect

This is the false-positive side that matters. A dark shot and a static shot are
ordinary footage; the span checks are shape-based and luma-based, so they report
them. Reported, not counted as failures — but it is why `look`'s span warnings need
reading, not obeying.

| footage | `look`'s codes | exit code | in the file, as measured |
|---|---|:--:|---|
| a night interior at luma 12 for the whole film | `BLACK_SPAN`, `MOSTLY_BLACK` | 1 | 120 black frames, 119 unchanged frames |
| an interview on a tripod: one frame, 4 s | `FROZEN_SPAN` | 0 | 119 unchanged frames |

### The same blind spot past the error threshold

`FROZEN_SPAN` is a warning for a span under 5 s and an **error** from 5 s
(`look.py:504`), and an error makes `look --file` exit non-zero. A locked-off
shot longer than five seconds is not a defect; it is an interview.

| footage | what `look` said | exit |
|---|---|:--:|
| a 6 s locked-off shot, its own project and render | `FROZEN_SPAN` (error): "5.97s with no visible change from 0.033s to 6.000s" | 1 |

## Limits

- Synthetic footage from ffmpeg: one codec path (H.264/AAC in MP4), one resolution,
  one frame rate, one loudness profile. A defect in a proxy render, an HDR source or
  a 60p timeline is not in this table.
- The defects are the shapes the checks were written for. A defect that artfully
  avoids the shape (a black frame lifted to luma 17, a freeze with a one-frame
  twitch) is not tested, and would not fire — by construction, not by accident.
- Thresholds are measured through ffmpeg's own encoder on this machine; `-crf` and
  AAC noise shift luma and loudness slightly, which is why the near-misses sit a few
  units inside the limit rather than on it, and why the sweep's counted frame can be
  one above or below the number asked for.
- Each case is one file, not a distribution: this says a defect *can* be caught, not
  the rate at which a random defect is caught.
- The blind spots are two shapes, not a corpus: they show *that* shape-based checks
  misfire on quiet footage, not how often a real film trips them.
- Wall clock for the whole matrix: 47.2 s.

## Findings

Good news for the checks, bad news for two thresholds.

**Every code is real.** 13/13 planted defects were caught, 13/13 stayed silent on a
clean render of the same project, and 5/5 near-misses held — a span or a level just
under the limit does not fire. Both span checks flip at the counted frame their
constant names (`BLACK_SPAN` at 7, `FROZEN_SPAN` at 30) and do the same on 24, 30
and 60 fps timelines, so the minimums are seconds, not frame counts. A checker
nobody had watched fail now has a page of evidence that it does.

**Two thresholds misfire on ordinary footage**, filed as queue items rather than
fixed here (`main` stays green, no feature work):

1. A night interior — uniform picture at luma 12, no defect — is reported as
   `BLACK_SPAN` (warning) *and* `MOSTLY_BLACK` (error), and the error makes
   `look --file` exit 1. Filed as PROGRESS.md #27. The measurement cannot tell the
   difference between a dark film and an empty bed; the fix is a threshold that
   knows how much of the dark is *uniform* versus a hole in the timeline.
2. A locked-off shot of 6 s is a `FROZEN_SPAN` **error**: "5.97s with no visible
   change from 0.033s to 6.000s", exit 1. Under 5 s the same shot is only a
   warning. A static take longer than five seconds is an interview, not a defect.
   Filed as #28.

**One nuance worth writing down before someone quotes it.** `FROZEN_SPAN`'s "1 s
minimum" needs a 31-frame hold at 30 fps. The first frame of a hold is never
counted: "unchanged" is measured against the previous frame, and the first held
frame differs from the moving frame before it. So a 30-frame hold reports 29
unchanged frames and stays silent — measured, not inferred, in the sweep above.

**What is still unmeasured.** The `EMPTY_RENDER` plant is a still, so it also fails
the timeline and audio comparisons; there is no file in this matrix that is purely
"a video of no duration". A file that ffprobe cannot read at all raises `LookError`
rather than producing a code, and that path is not exercised here either.
