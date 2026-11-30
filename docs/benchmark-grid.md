# The benchmark grid — H5

Generated 2026-11-30 11:03 UTC by `scripts/benchmark-grid.py` (rein 0.13.1 · Python 3.14.7 · Darwin 27.2.0 arm64).

## What was measured

Index and render wall clock through the real CLI verbs, on synthetic footage, for
the three canvas sizes that matter crossed with three durations. Every cell was run
3 times; the tables report the median and, in parentheses, the min–max spread of
the repeats — a single wall clock on a laptop is a rumour, so the spread is printed
beside every number it qualifies.

- **Machine:** Apple M4, 10 cores, 17.2 GB, arm64.
- **Toolchain:** ffmpeg version 9.0.1; whisper model `small.en` (cpu/int8).
- **Load:** 1-minute load average 9.0 before the first pass, peak 12.9, 11.3 after the last, on 10 cores — the machine was not idle (Spotlight, the desktop app and other scheduled jobs share it); the spread column and the pass structure are how that is absorbed and disclosed.
- **Wall clock for the whole grid:** 893.2 s.

## Method

The grid is walked in passes, not cell by cell: every pass visits all nine cells once
(create, index, render) and then the bracket rows, and the table's median is the middle
of those passes. Consecutive runs of one cell share whatever the machine was doing at
that moment; walking the same order every pass applies that drift to every cell instead
of to whichever cell happened to be measured last. The spread column is what is left.

Each cell builds its own project with `rein new --media SRC --size WxH` (timed once per
repeat; it copies the media into `assets/` and hashes it), then

- **`rein index`** — the real index path: faster-whisper `small.en`, shot
  detection, silence detection, beat grid and the frame cache. Each repeat starts from a
  project whose `.rein/` was removed, i.e. an index of footage that was never indexed —
  `--force` cannot be used, because a re-index of an already-indexed project is broken
  (measured below). A fresh process pays the model load, which is what a user pays.
- **`rein render`** — `build_command`'s export settings: libx264 `medium`, CRF 20,
  AAC 192k, `+faststart`, canvas = source size (no scaling, `scale`/`pad` are a no-op
  pass). Output is probed with ffprobe for size, bitrate, frames and audio presence.

Footage is ffmpeg `testsrc2` at CRF 18 (`veryfast`) with macOS `say -v Samantha`
audio looped to length, so the transcript is real words. `testsrc2` is high-detail and
constantly moving — a *hard* source for x264 — so the render column is an upper bound
for typical handheld footage; the flat-source bracket below measures how much of that
cost is the encoder rather than the pipeline.

## Source footage

| cell | source | duration | source MB | source Mbps | encoded in | clips |
|---|---|---:|---:|---:|---:|---:|
| `360p@5s` | 640×360 | 5 s | 0.8 | 1.3 | 0.2 s | 1 |
| `360p@30s` | 640×360 | 30 s | 4.9 | 1.3 | 0.7 s | 1 |
| `360p@120s` | 640×360 | 120 s | 19.5 | 1.3 | 2.5 s | 1 |
| `540p@5s` | 960×540 | 5 s | 1.5 | 2.5 | 0.2 s | 1 |
| `540p@30s` | 960×540 | 30 s | 9.4 | 2.5 | 1.0 s | 1 |
| `540p@120s` | 960×540 | 120 s | 37.6 | 2.5 | 3.8 s | 1 |
| `1080p@5s` | 1920×1080 | 5 s | 5.8 | 9.3 | 0.5 s | 1 |
| `1080p@30s` | 1920×1080 | 30 s | 35.2 | 9.4 | 3.3 s | 1 |
| `1080p@120s` | 1920×1080 | 120 s | 140.7 | 9.4 | 12.8 s | 1 |

## Index and render

`×rt` is output seconds per wall-clock second (higher is faster than real time).
`out/src` compares the render's size to its input's.

| cell | new s | index s | index ×rt | words | shots | render s | render ×rt | out MB | out Mbps | out/src | ok |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:--:|
| `360p@5s` | 0.27 | 3.83 (3.8–3.8) | 1.3 | 19 | 1 | 0.57 (0.6–0.6) | 8.8 | 0.7 | 1.2 | 0.90 | yes |
| `360p@30s` | 0.27 | 8.57 (8.5–8.6) | 3.5 | 107 | 1 | 1.63 (1.6–1.7) | 18.4 | 4.3 | 1.2 | 0.89 | yes |
| `360p@120s` | 0.27 | 25.1 (25.1–25.3) | 4.8 | 434 | 1 | 5.58 (5.4–5.9) | 21.5 | 17.3 | 1.2 | 0.89 | yes |
| `540p@5s` | 0.26 | 3.87 (3.9–4.0) | 1.3 | 19 | 1 | 0.69 (0.7–0.7) | 7.3 | 1.3 | 2.1 | 0.85 | yes |
| `540p@30s` | 0.27 | 8.84 (8.8–8.9) | 3.4 | 107 | 1 | 2.27 (2.2–2.3) | 13.2 | 8.0 | 2.1 | 0.85 | yes |
| `540p@120s` | 0.28 | 26.3 (26.2–26.4) | 4.6 | 434 | 1 | 8.73 (8.7–8.8) | 13.8 | 31.8 | 2.1 | 0.85 | yes |
| `1080p@5s` | 0.28 | 4.29 (4.2–4.3) | 1.2 | 19 | 1 | 1.50 (1.5–1.5) | 3.3 | 4.9 | 7.9 | 0.84 | yes |
| `1080p@30s` | 0.28 | 10.7 (10.6–10.7) | 2.8 | 107 | 1 | 7.55 (7.4–7.6) | 4.0 | 29.7 | 7.9 | 0.85 | yes |
| `1080p@120s` | 0.33 | 33.8 (33.1–33.8) | 3.6 | 434 | 1 | 29.1 (28.8–29.3) | 4.1 | 118.7 | 7.9 | 0.84 | yes |

### Brackets: where the time goes

| bracket | cell | render s | render ×rt | out MB | what it isolates |
|---|---|---:|---:|---:|---|
| flat | `360p@5s` | 0.48 (0.5–0.5) | 10.5 | 0.1 | flat-colour source: the encoder's floor for this canvas |
| flat | `360p@30s` | 1.42 (1.4–1.4) | 21.2 | 0.8 | flat-colour source: the encoder's floor for this canvas |
| flat | `360p@120s` | 4.86 (4.8–4.9) | 24.7 | 3.0 | flat-colour source: the encoder's floor for this canvas |
| flat | `540p@5s` | 0.49 (0.5–0.5) | 10.3 | 0.1 | flat-colour source: the encoder's floor for this canvas |
| flat | `540p@30s` | 1.44 (1.4–1.4) | 20.9 | 0.8 | flat-colour source: the encoder's floor for this canvas |
| flat | `540p@120s` | 4.91 (4.9–4.9) | 24.4 | 3.0 | flat-colour source: the encoder's floor for this canvas |
| flat | `1080p@5s` | 0.74 (0.7–0.7) | 6.7 | 0.1 | flat-colour source: the encoder's floor for this canvas |
| flat | `1080p@30s` | 2.56 (2.4–2.6) | 11.7 | 0.8 | flat-colour source: the encoder's floor for this canvas |
| flat | `1080p@120s` | 9.15 (9.0–9.2) | 13.1 | 3.2 | flat-colour source: the encoder's floor for this canvas |
| cut | `360p@120s` | 5.72 (5.7–5.7) | 21.0 | 17.3 | three clips: one filter branch per clip, same pixels |
| proxy | `360p@120s` | 4.88 (4.9–4.9) | 24.6 | 8.6 | the preview snapshot (veryfast / CRF 28 / 360p) |
| cut | `540p@120s` | 8.96 (8.9–9.1) | 13.4 | 31.8 | three clips: one filter branch per clip, same pixels |
| proxy | `540p@120s` | 5.15 (5.1–5.2) | 23.3 | 7.2 | the preview snapshot (veryfast / CRF 28 / 360p) |
| cut | `1080p@120s` | 29.7 (29.3–29.9) | 4.0 | 118.8 | three clips: one filter branch per clip, same pixels |
| proxy | `1080p@120s` | 6.09 (6.1–6.2) | 19.7 | 9.1 | the preview snapshot (veryfast / CRF 28 / 360p) |

### Fixed cost: a 1-second cell

| verb | wall clock | per-call over a real cell |
|---|---:|---|
| `rein index` (1 s of 1080p) | 3.59 s | model load + decode + process start |
| `rein render` (1 s of 1080p) | 0.65 s | ffmpeg start + graph build + mux |

#### `rein index --force` on an already-indexed project

**Broken.** A project indexed once, then `rein index --force`, exits **1** after 3.6 s with

```
    )
    ^
sqlite3.IntegrityError: UNIQUE constraint failed: media.id
```

That is why every index run in this grid starts from a cleared `.rein/`
instead of `--force`: the flag cannot re-index a project that was already
indexed. Filed as a queue item; the repair track owns the fix.

## What the numbers say

- **The largest cell, both verbs:** `1080p@120s` indexes in **33.8 s** and renders in **29.1 s** at **4.1× real time**; the fastest
  render in the grid (`360p@5s`) runs at **8.8×**.
- **Index scales with duration, render scales with pixels.** At the longest duration the spread across resolutions is `360p@120s` 25.1 s, `540p@120s` 26.3 s, `1080p@120s` 33.8 s — the audio is the same voice, so resolution costs the frame cache only.
  Render goes from 0.57 s (`360p@5s`) to 29.1 s (`1080p@120s`), following the pixel count rather than the duration.
- **The source's own bitrate tracks its detail** (`1080p@120s` at 9.4 Mbps for testsrc2). Render output is smaller than its
  input in every cell (CRF 20 against CRF 18 source), so a re-export is not a size blow-up.
- **What a long take costs.** These cells are linear in duration (the spreads say so), so
  a one-hour 1080p30 take is about **17 min to index** and
  **15 min to render** on this machine, and a ten-minute take about
  2.8 and 2.4 min. Indexing is the half a
  first-time user does not expect: it is whisper on the audio, at about a third of real time.
- **Flat source vs testsrc2 at `360p@120s`:** 4.86 s vs 5.58 s for the same 120 s — the high-detail picture costs **1.1×** the render time, so that is the encoder's share of the bill; every shorter cell is dominated by the fixed cost.
- **Flat source vs testsrc2 at `540p@120s`:** 4.91 s vs 8.73 s for the same 120 s — the high-detail picture costs **1.8×** the render time, so that is the encoder's share of the bill; every shorter cell is dominated by the fixed cost.
- **Flat source vs testsrc2 at `1080p@120s`:** 9.15 s vs 29.07 s for the same 120 s — the high-detail picture costs **3.2×** the render time, so that is the encoder's share of the bill; every shorter cell is dominated by the fixed cost.
- **Three clips instead of one, at `360p@120s`:** 5.72 s vs 5.58 s (1.02×) — the cut itself is nearly free; the filter graph, not the clip count, is the cost.
- **Three clips instead of one, at `540p@120s`:** 8.96 s vs 8.73 s (1.03×) — the cut itself is nearly free; the filter graph, not the clip count, is the cost.
- **Three clips instead of one, at `1080p@120s`:** 29.75 s vs 29.07 s (1.02×) — the cut itself is nearly free; the filter graph, not the clip count, is the cost.
- **Proxy render at `360p@120s`:** 4.88 s (640×360, 8.6 MB) — that is the wait before the editor's snapshot is `ready`.
- **Proxy render at `540p@120s`:** 5.15 s (640×360, 7.2 MB) — that is the wait before the editor's snapshot is `ready`.
- **Proxy render at `1080p@120s`:** 6.09 s (640×360, 9.1 MB) — that is the wait before the editor's snapshot is `ready`.
## Limits

- **Synthetic footage.** `testsrc2` is high-detail and never still, so x264 works harder
  than it does on most real footage; the flat-source bracket is the other end of the
  range, and a real take sits between them. Nothing here measures a phone, a screen
  recording with a mostly-static picture, or 4K.
- **One busy machine, not a lab.** A single Apple M4, 10 cores, 16 GB, on battery, with
  Spotlight, the desktop app and other scheduled jobs running throughout (the load line
  above is what was measured). Passes spread that drift across cells; the spreads in the
  table are the residual. A different machine, or an idle one, moves every number.
- **One configuration.** 30 fps, no fades, no transitions, no overlays, no graphics, one
  audio stream: the cheapest legal edit at each size. A cut adds a filter branch per
  clip (see the bracket), transitions add a blend per boundary, and overlays add a
  composite per overlay clip — none of that is in the main table.
- **Index is speech-independent.** The audio is the same voice at the same level in
  every cell, so this times whisper on clean TTS, not on a noisy room (H3 measures
  what noise does to *accuracy*, not to speed).
- **First run downloads a model.** The ~460 MB `small.en` download is not in these
  numbers; the model is in the cache. A cold machine pays minutes more, once.
- **The flat bracket shares the audio.** ffmpeg 9's native AAC encoder needs
  5.3 s to encode 120 s of a 440 Hz tone against 1.0 s for the same length of speech
  (measured while building this grid), so the bracket keeps the spoken take and changes
  only the picture. A tone-based bracket would have measured the encoder's pathological
  case instead of the picture's cost, and pointed the conclusion the wrong way at 360p.
- **Repeats, not a distribution.** 3 passes; medians below ~1 s are
  quantised by process start (~0.3 s), so read the 5 s cells as order-of-magnitude.

## Reproduce

```sh
cd ~/Documents/Hermes/rein
.venv/bin/python scripts/benchmark-grid.py --report docs/benchmark-grid.md \
    --json docs/benchmark-grid.json
```

