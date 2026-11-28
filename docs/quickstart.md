# Quickstart: three edits, start to finish

Every block below was run end to end on an Apple M4 Mac, against one synthetic
141.6 s talk — a macOS `say` voice with gaps over `testsrc2`, 960×540 at 30 fps.
Your numbers will differ; the shape will not. Each block starts from `rein new`
and ends with `rein look --file`, which checks the picture the renderer wrote
instead of trusting the exit code. Install first: [`../README.md`](../README.md).

| edit | the one step that does it | wall time | result |
|---|---|---|---|
| cut the silences | `rein tighten` | 35 s, mostly indexing | 21 MB |
| keep the best 60 s | `rein agent` | 3.7 min on a free model | 14 MB |
| put a caption track on | `rein render --captions` | 7.5 s | 21 MB |

## 1. Cut the silences out of a talk

```sh
rein new talk --media take.mp4 --size 960x540
rein index talk/project.json                      # 23.6 s for 142 s of speech
rein tighten talk/project.json --track v1         # 0.3 s
rein render talk/project.json -o talk/cut.mp4     # 6.1 s
rein look talk/project.json --file talk/cut.mp4   # OK
```

The index found 29 pauses; `tighten` keeps `--pad` seconds on each side of the
speech and drops the rest, as one undoable edit:

```
talk: 28 segments left, cut 52.067s from [0.000-0.933s 6.233-8.033s ...]
timeline: 28 clips, duration 89.533s
```

141.6 s became 89.5 s, 21 MB, `look` reporting −16.2 LUFS. Knobs: `--min-gap 0.8
--pad 0.25` is the podcast setting — 61.4 s cut, 80.2 s left — while `--what
fillers` cuts hesitations the index flagged as filler (this synthetic voice had
none; `rein digest` counts them per media before you ask). `rein undo
talk/project.json` puts the single clip back in one step.

## 2. Keep the best 60 seconds

This is the one block that spends tokens. The model picks the moments; rein turns
each pick into an anchored, reversible edit. Any OpenAI-compatible endpoint works
— this run used a free one:

```sh
rein new best60 --media take.mp4 --size 960x540
rein index best60/project.json
rein agent best60/project.json \
  "Cut this talk down to about 60 seconds. Keep the opening, the three lessons
   and the closing thanks. Remove whole sentences, never mid-sentence." \
  --auto --model deepseek-v4.1-flash:free --max-steps 24
rein render best60/project.json -o best60/out.mp4
rein look best60/project.json --file best60/out.mp4
```

141.6 s became 61.567 s in six clips, 14 MB, `look` OK at −16.5 LUFS. The agent
reads the index (`get_timeline`, `get_context` around candidate words) and then
edits by anchor — `add_clip` with `source_in: word:talk:222.start` — so the cut
lands on a word, not on a timestamp it guessed. `--auto` applies without asking;
without it the agent proposes and waits. `rein log best60/project.json` is the
receipt, and `rein undo` walks it back.

Give the model room: with `--max-steps 12` this same prompt stops at `STEP_LIMIT`
after twelve tool calls with 24.4 s kept and the rest of the cut unbuilt. Either
raise the limit or narrow the instruction. The exact result is the model's
judgement, so it will not reproduce run for run; that it is an edit you can
inspect, undo and render will.

## 3. Put a caption track on it

Captions are built from the index, so there is no second transcription pass:

```sh
rein render talk/project.json --captions -o talk/captioned.mp4   # 7.5 s
ffprobe -v error -show_entries stream=codec_name -of csv=p=0 talk/captioned.mp4
rein captions talk/project.json -o talk/captions.srt
```

The streams are `h264`, `aac`, `mov_text`: 35 cues, 21 MB, embedded as a *soft*
subtitle track — the player turns them on, they are not burned into the picture.
`rein captions` writes the same 35 cues as a sidecar `.srt` for anywhere that
wants a file instead of a track.

## What these blocks assume

`rein index` is the slow step — 23.6 s here for 142 s of speech, and a re-run on
unchanged files took 0.03 s, because the cache is keyed by content hash. The
default Whisper model is `small.en` (English speech); the model and language
knobs are in [`index.md`](index.md). The 1080p numbers, if you keep the default
canvas: the same 89.5 s cut takes 18.7 s to render and 47 MB, against 6.1 s and
21 MB at 960×540. None of this needed the preview, the app, or an MCP client; for
those see [`design.md`](design.md) and `rein manual`.
