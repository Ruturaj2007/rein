# Index: the agent's map of the media

Spec and status for the index pipeline. **Shipped**, schema v2 (word, silence, shot, chapter, frame and beat data). Deviations from the first draft are listed at the end.

The engine never hands the agent a video, or a whole transcript. It builds a queryable map with addresses, zoom levels, and bounded answers.

## Principles

1. **Map, not dump.** No tool returns an entire transcript or shot list.
2. **Everything is addressable.** Words and shots get stable IDs; edits reference IDs, never invented seconds.
3. **Progressive disclosure.** Overview digest → search → local zoom (context + filmstrip).
4. **Bounded payloads.** Every tool has limits; truncation is explicit, never silent.
5. **Hybrid retrieval.** Keyword (FTS5) for exact phrases now; embeddings (sqlite-vec) for paraphrase/visual search in a later phase.
6. **Checkable answers.** Every hit carries an ID and span; the validator rejects references that do not exist.
7. **Fast and cached.** Queries under 50 ms; index build incremental via content hash. Latency shapes agent behavior: slow tools make agents guess.

## Pipeline

Run with `rein index <project.json>`.

1. **Probe** each media file (ffprobe): duration, streams, dimensions, fps.
2. **Audio extract**: 16 kHz mono WAV via ffmpeg in a temp dir, then decoded to a float array with the standard library + numpy. (faster-whisper's own file decoder depends on a PyAV API that is broken in current PyAV; passing an array avoids that path.)
3. **Transcribe**: faster-whisper with word timestamps, language auto-detect, VAD off, `condition_on_previous_text=False`. Model configurable (`REIN_WHISPER_MODEL`, default `small.en`).
4. **Sentences**: group words on pauses > 0.6 s or terminal punctuation.
5. **Silences**: ffmpeg `silencedetect` (threshold −35 dB, min duration 0.4 s).
6. **Shots**: ffmpeg scene detection, `select='gt(scene,0.3)',metadata=print`; cuts closer than 0.3 s to a boundary are dropped. No PySceneDetect/OpenCV dependency.
7. **Frame cache**: 2 fps JPEGs, max width 640, under `.rein/frames/<media>/`; filmstrips assembled on demand into `.rein/filmstrips/`.
8. **Beat grid**: onset envelope from a log-RMS diff, tempo by FFT autocorrelation over the 50–200 bpm band, a parabolic peak refinement, and a phase scan; beats are emitted every beat period in `beat:<media>:<idx>`. Works on music and on speech (a weak grid with low `strength` is still a valid address space).
9. **Chapters**: boundaries at silences longer than 2.5 s; titles are `Ch 1`, `Ch 2`, ...
10. **Full-text**: FTS5 over whole sentences (`porter unicode61`), not individual words — per-word rows make phrase queries impossible.
11. **Cache**: `.rein/index.sqlite` next to the project file. A media file is re-indexed only when its sha256 changes; rows for media removed from the project are pruned. A schema version mismatch wipes and rebuilds the index, except v1 → v2, which adds the beat tables and backfills only the grid.

Transcript captions are not an index stage: `rein captions` and `rein render --captions` build cues from the sentences already in the index, so they need no extra ASR pass. Neither is music ducking: `duck.py` turns the same sentences into speech windows in timeline time, so the mix steps back for the voice without a second pass over the audio. Tightening reads the index directly: `cuts.py` turns `silences` rows into kept/dropped source spans per clip, so `rein tighten` and `cut_silences` cut on real pauses without a second pass, and the same machinery over `words.is_filler` gives `cut_fillers` the hesitations — the `norm` column and the filler flag are computed at index time, so an index built before that flag grew a spelling needs `rein index --force` to pick it up. Transitions need no index data at all: `transition_in` is model state, and `set_transition` checks handle room against the media probes and the timeline, so a dissolve works on footage that was never transcribed. Layers are the same: `x`/`y`/`scale`/`opacity` are model state checked against nothing but the probes, so a picture-in-picture over untranscribed footage needs no index either. Graphics follow the same rule: the composition id and props are model state, and the only generated artefact is a content-addressed WebM under `.rein/graphics/`, so a title needs no index and the index never sees it. Not shipped: diarization (speaker column exists, always NULL), shot captions (`shots.caption` stays NULL), visual embeddings.

## Schema

SQLite. All times are integer milliseconds to avoid float drift. Per-media sequence indices are stable for a given sha256.

```sql
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);           -- schema_version, created_at, updated_at, options

CREATE TABLE media (
  id TEXT PRIMARY KEY,               -- project media id
  path TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  duration_ms INTEGER NOT NULL,
  fps REAL,
  width INTEGER, height INTEGER,
  has_audio INTEGER NOT NULL,
  indexed_at TEXT NOT NULL
);

CREATE TABLE words (
  media_id TEXT NOT NULL,
  idx INTEGER NOT NULL,              -- 0-based, stable for a given sha256
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  text TEXT NOT NULL,                -- as transcribed, punctuation kept
  norm TEXT NOT NULL,                -- lowercase letters/digits only
  is_filler INTEGER NOT NULL,        -- um, uh, hmm, erm, ...
  speaker TEXT,
  PRIMARY KEY (media_id, idx)
);

CREATE TABLE sentences (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  media_id TEXT NOT NULL,
  start_word INTEGER NOT NULL,
  end_word INTEGER NOT NULL,         -- inclusive
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  text TEXT NOT NULL
);

CREATE TABLE shots (
  media_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  caption TEXT,                      -- NULL in v0.2
  PRIMARY KEY (media_id, idx)
);

CREATE TABLE silences (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  media_id TEXT NOT NULL,
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL
);

CREATE TABLE chapters (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  media_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  title TEXT NOT NULL
);

CREATE VIRTUAL TABLE transcript_fts USING fts5(
  media_id UNINDEXED, sent_id UNINDEXED, text, tokenize = 'porter unicode61'
);

CREATE VIRTUAL TABLE shots_fts USING fts5(
  media_id UNINDEXED, shot_idx UNINDEXED, caption
);

CREATE TABLE beat_grid (                    -- v2
  media_id TEXT PRIMARY KEY,
  bpm REAL NOT NULL,
  strength REAL NOT NULL                   -- autocorrelation peak / total energy
);

CREATE TABLE beats (                        -- v2
  media_id TEXT NOT NULL,
  idx INTEGER NOT NULL,                    -- 0-based position in the grid
  time_ms INTEGER NOT NULL,
  PRIMARY KEY (media_id, idx)
);
CREATE INDEX idx_beats_media ON beats(media_id, time_ms);
```

`SCHEMA_VERSION` is 2. A version-1 database migrates additively: the two beat tables are created and the next `rein index` backfills only the grid for already-indexed media, so an existing transcript is never re-run through whisper.

Phase 2 (not created yet): `embeddings` via `sqlite-vec`, one row per shot and per sentence.

## Addresses

Agent-facing IDs are strings; they survive re-renders and re-indexing (as long as the source file is unchanged).

| Address | Meaning |
|---|---|
| `a:word:342` | word 342 in media `a` |
| `a:shot:12` | shot 12 in media `a` |
| `a:ch:3` | chapter 3 (derived; may shift if the file is re-indexed) |
| `a:sil:5420` | silence starting at 5.420 s in media `a` |
| `a:beat:12` | beat 12 of media `a`'s tempo grid |

Every ID emitted by a tool parses with `parse_address()` and resolves through the matching tool. Sentence objects deliberately carry no ID: there is no sentence anchor yet, so inventing one would violate "everything is addressable".

Timeline anchors (resolver work, shipped):

| Anchor | Resolves to |
|---|---|
| `word:a:342.start` / `.end` | word timing on the timeline |
| `shot:a:12.start` / `.end` | shot boundary on the timeline |
| `beat:a:12.start` / `.end` | beat of the tempo grid on the timeline |

Words and shots are addressed relative to their **source media**; the resolver maps source time to timeline time through the clip that references that media.

## Overview digest (`get_overview`)

The only "read everything" tool, and still bounded (~1,200 tokens max):

```json
{
  "project": {"name": "podcast-ep-12", "fps": 30, "duration_s": 1284.2},
  "media": [
    {
      "id": "a", "kind": "video", "duration_s": 1284.2,
      "words": 3421, "fillers": 214, "silences_over_2s": 9, "shots": 31,
      "beats": 2670, "bpm": 128.71,
      "speakers": [],
      "chapters": [
        {"id": "a:ch:0", "span_s": [0.0, 124.0], "title": "Ch 1"},
        {"id": "a:ch:1", "span_s": [124.0, 381.5], "title": "Ch 2"}
      ]
    }
  ],
  "notes": ["1 media file"]
}
```

The digest answers: how long is this, what is it made of, where are the natural seams. Nothing more. Chapters are capped at 20 per media; the cap is reported in `notes`.

## Tools (v0.2 surface)

These are plain Python functions in `rein.tools`, importable today and wrapped by MCP next.

| Tool | Args | Returns | Budget |
|---|---|---|---|
| `get_overview` | — | digest above | 1,200 tokens |
| `search_transcript` | `query`, `media?`, `limit=8` | `{query, mode, results: [{id, span_s, text, sentence, speaker}], truncated, hint?}` | 8 hits, snippet ≤ 25 words |
| `get_context` | `id` (`a:word:342`), `before=3`, `after=3` | surrounding words, sentence, containing shot | 7 words + 2 sentences |
| `get_shots` | `media?`, `start_s?`, `end_s?`, `limit=30` | `{results: [{id, span_s, duration_s, caption}], truncated, hint?}` | 30 rows |
| `get_silences` | `media?`, `min_s=0.7`, `limit=20` | `{results: [{id, span_s, duration_s}], truncated, hint?}` | 20 rows |
| `get_beats` | `media?`, `start_s?`, `end_s?`, `limit=60` | `{results: [{id, address, time_s, media}], grids: {media: {bpm, beat_s, strength}}, truncated, hint?}` | 60 rows |
| `view_frames` | `media`, `at_s`, `count=4` | filmstrip PNG path, frame times, span | 8 frames |

Rules that apply to every tool:

- seconds with 3 decimals; every item carries `id` and `span_s`
- results are ordered deterministically (score, then time)
- when a limit truncates results: `"truncated": true` plus one hint on how to narrow
- unknown media or address returns a typed error (`UNKNOWN_MEDIA`, `BAD_ADDRESS`, `OUT_OF_RANGE`, `INDEX_MISSING`, ...) with the closest valid IDs
- search tries all terms first; if nothing matches, it retries with any term and reports `"mode": "any"`

## CLI surface

```
rein index   <project.json> [--force]
rein digest  <project.json>        # prints the overview digest
```

`rein inspect` stays timeline-only.

The first run downloads the whisper model (with `small.en`, roughly 460 MB) into the Hugging Face cache. Set `REIN_WHISPER_MODEL` to trade speed for accuracy; `REIN_WHISPER_DEVICE` and `REIN_WHISPER_COMPUTE` are passed through.

## Performance budgets

- query: < 50 ms on the SQLite index — verified in the gate
- filmstrip: < 150 ms from the frame cache — verified at fixture scale
- index build: **11.4 s per minute of footage** (whisper `small.en`, Apple M4
  CPU, int8) — measured on a 6-minute film, not a target
- render: **3.6 s per minute of output** at 960x540/30 — measured

### The baseline (P6, 2026-12-02)

`scripts/baseline-cost.py` builds three synthetic films — 60 s, 180 s and 360 s
of a macOS `say` speech bed looped under a moving `testsrc2` picture at
960x540/30 h264/aac — then times the whole `rein index --force` pipeline, an
unchanged re-index, and `rein render` on each, and reduces them to seconds per
minute. Speech rather than a tone on purpose: whisper's cost on speech is the
number that matters, and a sine bed also makes it hallucinate words. (The
`--audio tone` fallback is for machines without `say` and is not comparable: on
the same 20 s film a 440 Hz tone indexed in 14.68 s, 1.4x realtime, against 6.00 s
for speech — whisper loops over a tone that has no words to say.)

| footage | index (force) | per min | unchanged re-index | render | per min |
|---|---|---|---|---|---|
| 60 s | 14.49 s (4.1x realtime) | 14.5 s | 0.23 s | 3.81 s (15.8x) | 3.8 s |
| 180 s | 35.14 s (5.1x realtime) | 11.7 s | 0.25 s | 10.66 s (16.9x) | 3.6 s |
| 360 s | 68.31 s (5.3x realtime) | 11.4 s | 0.27 s | 21.31 s (16.9x) | 3.6 s |

Per-minute cost falls with length because the fixed overhead (interpreter start,
whisper model load) is amortised: the 6-minute film is the figure to quote, and
it is **11.4 s of index per minute of footage (~5.3x realtime)** and
**3.6 s of render per minute of output (~17x)**. Every render probed at exactly
the requested duration and resolution with an audio stream, and `look --file`
passed with 0 errors and 0 warnings (mix −16.5 LUFS). The frame cache is
populated at 2 x duration (720 tiles for 360 s), whisper transcribed the speech
(214 / 639 / 1,283 word rows), and an unchanged re-index answers in ~0.25 s —
the sha256 cache path. Full measurements: `docs/baseline-cost.json`; films stay
in `~/.cache/rein-baseline/`.

Gates, so the numbers cannot be a stale cache or a skipped stage:
`scripts/baseline-cost.py` exits 1 if a build reports `cached`, if the word
count is zero, if the frame cache is short of 2 x duration, if the index curve is
flat (< 1.5x from the shortest to the longest film), if an unchanged re-index
costs half a build or more, or if any render fails its probe or `look --file`.
`--self-test` feeds a fabricated bad row to each gate and exits 0 only when all
of them fire. The synthetic picture is cut-free (scene detection runs and finds
the one shot), so shot-boundary behaviour is exercised by the fixtures, not
here.

What the baseline changes: the budget line this section used to carry was
"1 h video < 6 min (whisper small, M-series CPU)", a guess. At 11.4 s per minute
a 60-minute recording indexes in **~11.4 minutes**, so the guess was about 2x
optimistic on this machine — almost all of it ASR, since `faster-whisper` runs on
CPU through CTranslate2 with no Metal path. The model is the lever:
`REIN_WHISPER_MODEL=base.en` on the same 360 s film indexes in **30.85 s
(11.7x realtime, 5.1 s per minute)**, i.e. a 60-minute recording in ~5.1 minutes,
with the render unchanged at 3.5 s per minute. That is the old budget met — at
base.en's accuracy. See `docs/baseline-cost-base-en.json`; reproduce with
`REIN_WHISPER_MODEL=base.en .venv/bin/python scripts/baseline-cost.py --durations 360`.

## Evaluation gate

Run with `rein`'s test suite (`tests/test_index.py`). Fixture, generated on the fly with macOS `say` and ffmpeg:

- three spoken chunks with known text, edges trimmed so inserted silences are exact
- two planted `uhh` fillers in the middle chunk (whisper reliably emits them as a token; `ummmm` is heard as "arm" by this voice+model)
- two three-second silences inserted between chunks with `anullsrc`
- three textured scenes (`testsrc2`, `smptebars`, `rgbtestsrc`) with hard cuts
- audio muxed with `-c:a copy`; a second AAC generation was enough to make whisper drop all punctuation

Checks (the ten-question gate, plus two):

1. Locate a known phrase → correct word ID and span
2. Longest silence → correct span (±50 ms)
3. Filler count → between 1 and the planted count. ASR filler recall is model-dependent, so the gate asserts lower and upper bounds rather than a 10% band around two.
4. Shot count → exact (3)
5. Chapter count → exact (3)
6. `get_context` on a hit returns the right neighbors
7. Address round-trip: every emitted ID parses and resolves
8. Truncation flag appears when limits hit
9. Digest stays under the token cap (chars / 4)
10. Query latency < 50 ms
11. Re-index skips unchanged media (sha256 cache)
12. Filmstrip is assembled from the frame cache

Beat detection is gated separately (`tests/test_beats.py`) against a synthetic click track: tempo within ±5 bpm of 120, at least six beats, and even spacing; plus the v1 → v2 migration and `get_beats` truncation.

Metrics per run (hit@1, ID validity rate, tokens per query) are not recorded yet; the gate asserts them directly.

## Open questions

- Caption provider default and cost cap (local VLM vs API)
- Whether `.rein/` should move to a user cache dir, so media shared across projects is indexed once
- Whisper on non-speech audio: sine/music produced stray words in the demo, so
  the hallucination question is open and the baseline deliberately uses speech.
  Index time is no longer open — see Performance budgets — but the baseline is
  synthetic; real footage is still B3 in `PROGRESS.md`.

## Deviations from the first draft

- **Sentence-level FTS**, not word-level. Per-word FTS rows break phrase search.
- **ffmpeg scene detection**, not PySceneDetect. One less native dependency; threshold 0.3 plus a 0.3 s minimum shot length.
- **Transcript captions and duck windows live outside the index.** `rein captions` / `rein render --captions` derive cues from `sentences`, and `duck.py` derives speech windows from the same rows, so neither needs a separate ASR pass; `shots.caption` is still NULL because visual shot captions are not shipped.
- **Beats shipped in schema v2**, with an additive v1 → v2 migration instead of the wipe-and-rebuild used for every other version change — re-running whisper to add a tempo grid would have cost minutes per file.
- **Chapters from pauses only**, not pauses plus shot boundaries; shot boundaries over-segment speech.
- **Extra columns** `words.norm` and `words.is_filler` to make filler counts and matching cheap.
- **`a:sil:<start_ms>` addresses** for silences; the first draft had no silence ID.
- **Wipe-and-rebuild** on schema version change, except the v1 → v2 beat migration.
