# Index: the agent's map of the media

Spec for the v0.2 index pipeline. Status: design locked, implementation next.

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

1. **Probe** each media file (ffprobe): duration, streams, dimensions.
2. **Audio extract**: 16 kHz mono WAV via ffmpeg (temp file, cached in `.rein/`).
3. **Transcribe**: faster-whisper with word timestamps, language auto-detect. Model configurable (`REIN_WHISPER_MODEL`, default `small.en` for speed; `medium` for accuracy).
4. **Sentences**: group words on pauses > 0.6 s or terminal punctuation.
5. **Silences**: ffmpeg `silencedetect` (threshold −35 dB, min duration 0.4 s).
6. **Shots**: PySceneDetect `ContentDetector`, threshold 27.
7. **Frame cache**: 2 fps JPEGs, max width 640, under `.rein/frames/<media>/`; filmstrips assembled on demand.
8. **Captions** (optional in v0.2): one line per shot from the midpoint frame via a VLM, only if `REIN_VLM=1` and credentials exist. Missing captions degrade gracefully — shots are still addressable.
9. **Chapters**: deterministic segmentation on pauses > 2.5 s and shot boundaries; titles are omitted in v0.2 (`Ch 1`, `Ch 2`, ... are acceptable placeholders).
10. **Full-text**: FTS5 over word text and shot captions.
11. **Cache**: `.rein/index.sqlite` next to the project file. A media file is re-indexed only when its sha256 changes.

Not in v0.2: diarization (speaker column exists, always NULL), beats, visual embeddings.

## Schema

SQLite. All times are integer milliseconds to avoid float drift. Per-media sequence indices are stable.

```sql
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);           -- schema_version, created_at, options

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
  text TEXT NOT NULL,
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
  caption TEXT,                      -- NULL when captions are disabled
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
  media_id UNINDEXED, word_idx UNINDEXED, text
);

CREATE VIRTUAL TABLE shots_fts USING fts5(
  media_id UNINDEXED, shot_idx UNINDEXED, caption
);
```

Phase 2 (not created yet): `embeddings` via `sqlite-vec`, one row per shot and per sentence.

## Addresses

Agent-facing IDs are strings; they survive re-renders and re-indexing (as long as the source file is unchanged).

| Address | Meaning |
|---|---|
| `a:word:342` | word 342 in media `a` |
| `a:shot:12` | shot 12 in media `a` |
| `a:ch:3` | chapter 3 (derived; index may shift if the file is re-indexed) |

Planned timeline anchor extensions (resolver work in v0.2):

| Anchor | Resolves to |
|---|---|
| `word:a:342.start` / `.end` | word timing on the timeline |
| `shot:a:12.start` / `.end` | shot boundary on the timeline |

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
      "speakers": [],
      "chapters": [
        {"id": "a:ch:0", "span_s": [0.0, 124.0], "title": "Ch 1"},
        {"id": "a:ch:1", "span_s": [124.0, 381.5], "title": "Ch 2"}
      ]
    }
  ],
  "notes": ["captions disabled", "1 media file"]
}
```

The digest answers: how long is this, what is it made of, where are the natural seams. Nothing more.

## Tools (v0.2 surface)

| Tool | Args | Returns | Budget |
|---|---|---|---|
| `get_overview` | — | digest above | 1,200 tokens |
| `search_transcript` | `query`, `media?`, `limit=8` | ranked hits: `{id, span_s, text, sentence, speaker}` | 8 hits, snippet ≤ 25 words |
| `get_context` | `id` (`a:word:342`), `before=3`, `after=3` | surrounding words, sentence, containing shot | 7 words + 2 sentences |
| `get_shots` | `media?`, `start_s?`, `end_s?`, `limit=30` | `{id, span_s, duration_s, caption}` | 30 rows |
| `get_silences` | `media?`, `min_s=0.7`, `limit=20` | `{id, span_s, duration_s}` | 20 rows |
| `view_frames` | `media`, `at_s`, `count=4` | filmstrip PNG path; MCP image content when server mode | 4 frames |

Rules that apply to every tool:

- seconds with 3 decimals; every item carries `id` and `span_s`
- results are ordered deterministically (score, then time)
- when a limit truncates results: `"truncated": true` plus one hint on how to narrow
- unknown media or address returns a typed error with the closest valid ID

## CLI surface

```
rein index   <project.json> [--force] [--no-captions]
rein digest  <project.json>        # prints the overview digest
```

`rein inspect` stays timeline-only.

## Performance budgets

- query: < 50 ms on the SQLite index
- index build: 1 h video < 6 min (whisper small, M-series CPU); captions extra and optional
- filmstrip: < 150 ms from the frame cache

## Evaluation gate (v0.2 done when)

Fixture: a generated narrated video via macOS `say` — known script, known filler words placed at known times, two inserted silences, three scenes. Swapped for real footage when available.

Checks (10 questions, in `tests/test_index.py`):

1. Locate a known phrase → correct word ID and span
2. Longest silence → correct span (±50 ms)
3. Filler count → within 10% of planted count
4. Shot count → exact
5. Chapter count → exact
6. `get_context` on a hit returns the right neighbors
7. Address round-trip: every emitted ID parses and resolves
8. Truncation flag appears when limits hit
9. Digest stays under the token cap
10. Query latency < 50 ms

Metrics recorded per run: hit@1, ID validity rate, tokens per query.

## Open questions

- Caption provider default and cost cap (local VLM vs API)
- FTS5 tokenizer: `porter unicode61` vs `trigram` for partial phrases
- Whether `.rein/` should live next to the project or in a user cache dir (shared media across projects)
- Index schema versioning and migration policy
