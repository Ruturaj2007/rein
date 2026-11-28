# Inverse fuzz — H1

Generated 2026-11-28 09:44 UTC by `scripts/fuzz-inverses.py --seeds 500 --start 0` (`rein 0.13.1`, Python 3.14.7).

## What was measured

rein claims every edit has an exact inverse. This measures that claim on random sequences instead of hand-written cases: generate a sequence, apply it as one `batch` op through `EditSession`, apply the *recorded* inverse (the thing `rein undo` runs), and compare `project.json` byte for byte. Any difference is an inverse the product cannot honestly call exact.

## Method

- 500 seeded sequences (seeds 0–499), one `random.Random(seed)` each.
- Each sequence grows the timeline (media, tracks, clips, graphics, a fresh first cut) then mutates it (trim, move, speed, fade, duck, transition, layout, graphic, markers, media/track add and remove).
- A proposal is only admitted if the **final** state of the sequence still validates on a scratch copy, so the batch lands instead of exercising the validator. Rejected proposals are dropped and not counted.
- The starting project is fixed: fps 30, 320×180, one video track `v1` with a single 2 s clip, and three media entries — one placed, two imported but not laid (a real project carries footage it has not used yet, and a non-last `remove_media` is only legal against unplaced media).
- Probes are faked (`probe_fn`); media files are written empty; **no decode, no render, no model call.**
- Byte comparison is against the normalised pydantic dump (`_save`), which is what `project.json` actually holds.

## Limits

- Synthetic probes: the media is not real, so this says nothing about pixels or audio, only about the edit path's bookkeeping.
- One base project and one interpreter; a different starting state may reach ops this one cannot.
- Sequences are filtered to valid *final* states, so the sampled distribution skews toward states that validate — an op that only breaks the inverse is still caught, but rare invalid intermediates are not explored.
- A mismatch means the inverse is not byte-exact; it does not by itself rank severity. The fixture and the queue item carry that judgement.

## Results

| outcome | sequences |
|---|---:|
| restored byte-identical | 212 |
| inverse did not restore the bytes | 287 |
| the inverse itself was refused | 1 |
| harness fault: a pre-validated batch was refused | 0 |
| harness fault: raised | 0 |
| no proposal survived (sequence empty) | 0 |

Ops applied across accepted sequences: **3433** (mean 6.9 per sequence). Op mix:

| op | times applied |
|---|---:|
| `add_clip` | 452 |
| `add_graphic` | 447 |
| `add_track` | 442 |
| `replace_clips` | 256 |
| `add_media` | 219 |
| `set_markers` | 213 |
| `set_speed` | 197 |
| `move_clip` | 191 |
| `set_fade` | 174 |
| `trim_clip` | 166 |
| `trim_head` | 129 |
| `remove_clip` | 128 |
| `set_layout` | 97 |
| `remove_media` | 87 |
| `set_graphic` | 86 |
| `remove_track` | 73 |
| `set_transition` | 56 |
| `set_duck` | 13 |
| `set_audio` | 7 |

## Root causes

A sequence can show both defects at once, so these counts overlap; a sequence appears once per cause it exhibits.

| cause | sequences |
|---|---:|
| a graphics track survives undo (tracks[+N]) | 267 |
| the media list is reordered (media[i] paths differ) | 42 |
| inverse refused: DUP_TRACK_ID | 1 |

## Failure classes

Each class is a distinct *shape* of difference (paths, not values), minimised to the shortest prefix that still reproduces it.

| # | signature | count | example seed | ops in the example | fixture |
|---|---|---:|---|---|---|
| 1 | `mismatch|added:$.tracks[+1]` | 245 | 0 | `add_graphic`, `replace_clips`, `replace_clips`, `add_clip`, `remove_clip`, `set_markers`, `add_clip`, `add_graphic`, `set_markers` | `tests/fixtures/fuzz-inverses/mismatch-c8daf52c2eb3.json` |
| 2 | `mismatch|added:$.tracks[+1];changed:$.media[1].id;changed:$.media[1].kind;changed:$.media[1].path;changed:$.media[2].id;changed:$.media[2].kind;changed:$.media[2].path` | 17 | 8 | `add_clip`, `add_media`, `add_track`, `remove_media`, `add_graphic` | `tests/fixtures/fuzz-inverses/mismatch-36f4bef2df69.json` |
| 3 | `mismatch|changed:$.media[1].id;changed:$.media[1].kind;changed:$.media[1].path;changed:$.media[2].id;changed:$.media[2].kind;changed:$.media[2].path` | 17 | 49 | `add_clip`, `set_fade`, `remove_clip`, `set_speed`, `remove_media`, `move_clip`, `set_fade` | `tests/fixtures/fuzz-inverses/mismatch-16ef9f7c7f79.json` |
| 4 | `mismatch|added:$.tracks[+1];changed:$.media[0].id;changed:$.media[0].path;changed:$.media[1].id;changed:$.media[1].kind;changed:$.media[1].path;changed:$.media[2].id;changed:$.media[2].kind;changed:$.media[2].path` | 5 | 122 | `replace_clips`, `add_graphic`, `add_clip`, `set_markers`, `remove_media`, `add_track` | `tests/fixtures/fuzz-inverses/mismatch-d31a417efc5e.json` |
| 5 | `mismatch|changed:$.media[0].id;changed:$.media[0].path;changed:$.media[1].id;changed:$.media[1].kind;changed:$.media[1].path;changed:$.media[2].id;changed:$.media[2].kind;changed:$.media[2].path` | 3 | 247 | `add_clip`, `replace_clips`, `add_track`, `add_clip`, `set_transition`, `remove_media`, `remove_clip` | `tests/fixtures/fuzz-inverses/mismatch-adee1ccf464e.json` |
| 6 | `inverse_refused|DUP_TRACK_ID` | 1 | 423 | `add_track`, `replace_clips`, `replace_clips`, `remove_track`, `add_track`, `add_track`, `remove_track`, `move_clip`, `set_markers`, `add_graphic` | `tests/fixtures/fuzz-inverses/inverse_refused-55c9a32466d3.json` |

### Class 1

Minimal reproduction (seed 0):

```json
[
  {
    "op": "add_graphic",
    "args": {
      "track": "g1",
      "clip": {
        "kind": "graphic",
        "id": "g",
        "composition": "title",
        "props": {
          "text": "hello"
        },
        "timeline_start": "0f",
        "duration": 2.0
      }
    }
  }
]
```
Difference:

```
added    $.tracks[+1]   -> {"id": "g1", "kind": "graphics", "clips": []}
```

### Class 2

Minimal reproduction (seed 8):

```json
[
  {
    "op": "remove_media",
    "args": {
      "id": "m1"
    }
  },
  {
    "op": "add_graphic",
    "args": {
      "track": "g1",
      "clip": {
        "kind": "graphic",
        "id": "g",
        "composition": "lower-third",
        "props": {
          "name": "Ruturaj"
        },
        "timeline_start": "0f",
        "duration": 2.0
      }
    }
  }
]
```
Difference:

```
changed  $.media[1].id  "m1" -> "a0"
changed  $.media[1].kind  "video" -> "audio"
changed  $.media[1].path  "assets/take-b.mp4" -> "assets/music.wav"
changed  $.media[2].id  "a0" -> "m1"
changed  $.media[2].kind  "audio" -> "video"
changed  $.media[2].path  "assets/music.wav" -> "assets/take-b.mp4"
added    $.tracks[+1]   -> {"id": "g1", "kind": "graphics", "clips": []}
```

### Class 3

Minimal reproduction (seed 49):

```json
[
  {
    "op": "remove_media",
    "args": {
      "id": "m1"
    }
  }
]
```
Difference:

```
changed  $.media[1].id  "m1" -> "a0"
changed  $.media[1].kind  "video" -> "audio"
changed  $.media[1].path  "assets/take-b.mp4" -> "assets/music.wav"
changed  $.media[2].id  "a0" -> "m1"
changed  $.media[2].kind  "audio" -> "video"
changed  $.media[2].path  "assets/music.wav" -> "assets/take-b.mp4"
```

### Class 4

Minimal reproduction (seed 122):

```json
[
  {
    "op": "replace_clips",
    "args": {
      "track": "v1",
      "clips": [
        {
          "kind": "video",
          "id": "m1",
          "media": "m1",
          "source_in": "0s",
          "source_out": "1.0s",
          "timeline_start": "0.0s"
        }
      ]
    }
  },
  {
    "op": "add_graphic",
    "args": {
      "track": "g1",
      "clip": {
        "kind": "graphic",
        "id": "g",
        "composition": "title",
        "props": {
          "text": "hello"
        },
        "timeline_start": "0f",
        "duration": 1.0
      }
    }
  },
  {
    "op": "remove_media",
    "args": {
      "id": "m0"
    }
  }
]
```
Difference:

```
changed  $.media[0].id  "m0" -> "m1"
changed  $.media[0].path  "assets/take-a.mp4" -> "assets/take-b.mp4"
changed  $.media[1].id  "m1" -> "a0"
changed  $.media[1].kind  "video" -> "audio"
changed  $.media[1].path  "assets/take-b.mp4" -> "assets/music.wav"
changed  $.media[2].id  "a0" -> "m0"
changed  $.media[2].kind  "audio" -> "video"
changed  $.media[2].path  "assets/music.wav" -> "assets/take-a.mp4"
```

### Class 5

Minimal reproduction (seed 247):

```json
[
  {
    "op": "replace_clips",
    "args": {
      "track": "v1",
      "clips": [
        {
          "kind": "video",
          "id": "m1-2",
          "media": "m1",
          "source_in": "0s",
          "source_out": "0.5s",
          "timeline_start": "0.0s"
        }
      ]
    }
  },
  {
    "op": "remove_media",
    "args": {
      "id": "m0"
    }
  }
]
```
Difference:

```
changed  $.media[0].id  "m0" -> "m1"
changed  $.media[0].path  "assets/take-a.mp4" -> "assets/take-b.mp4"
changed  $.media[1].id  "m1" -> "a0"
changed  $.media[1].kind  "video" -> "audio"
changed  $.media[1].path  "assets/take-b.mp4" -> "assets/music.wav"
changed  $.media[2].id  "a0" -> "m0"
changed  $.media[2].kind  "audio" -> "video"
changed  $.media[2].path  "assets/music.wav" -> "assets/take-a.mp4"
```

### Class 6

Minimal reproduction (seed 423):

```json
[
  {
    "op": "add_track",
    "args": {
      "track": {
        "id": "g1",
        "kind": "graphics",
        "clips": []
      }
    }
  },
  {
    "op": "remove_track",
    "args": {
      "id": "g1"
    }
  },
  {
    "op": "add_graphic",
    "args": {
      "track": "g1",
      "clip": {
        "kind": "graphic",
        "id": "g",
        "composition": "title",
        "props": {
          "text": "hello"
        },
        "timeline_start": "0f",
        "duration": 3.0
      }
    }
  }
]
```
The inverse was refused:

```
{
  "code": "DUP_TRACK_ID",
  "message": "track id 'g1' already exists"
}
```

## Verdict

**212 of 500** sequences that applied at least one op restored `project.json` byte-identically; **288** did not. Every failure collapses to a root cause above.

The one-op reproductions name the defective inverses directly: `add_graphic`, `remove_media`; the longer fixtures only put the project into the state that exposes them.

The differences are bookkeeping, not timeline geometry: clips, trims, speeds, fades, transitions, layouts and markers all round-trip. What breaks is a **lane** that outlives its undo and a **list position** that is not restored. So the claim "every edit has an exact inverse" is true for the edit geometry at this scale and false for two ops' bookkeeping — narrow, but it makes the unqualified word *exact* wrong until both are fixed.

## Reproduce

```sh
cd ~/Documents/Hermes/rein
.venv/bin/python scripts/fuzz-inverses.py --seeds 500
```
