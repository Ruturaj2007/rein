# The first five minutes

What a stranger runs, in order, from a wheel to a cut they can look at. Every
command below was run on an Apple silicon Mac on **2026-12-02**, from a wheel
built at `v0.13.1` — each line of output is copied from that run, and each wall
time is that run's. Reproduce it with `bash scripts/first-five-minutes.sh`, which
builds the wheel, installs it into a throwaway venv, walks this path and exits
non-zero if the render is wrong.

One line in the install block is not yet real: `pip install rein-video` returns
**404**, the repo is private and nothing has been published. So the substitution
is `python -m build --wheel` on a checkout (1.71 s) or a wheel from a GitHub
release asset. Everything after the install is exactly what a stranger does.

## The path, measured from a clean state

| stage | command | wall | produced |
|---|---|---|---|
| build the wheel | `python -m build --wheel` | 1.71 s | `rein_video-0.13.1-py3-none-any.whl` |
| venv + install | `python -m venv venv && venv/bin/pip install *.whl` | 6.20 s | 9 packages, no compiler |
| synthetic take | `ffmpeg … testsrc2=960x540 -t 8 … take.mp4` | 0.52 s | `take.mp4`, 1.6 MB |
| what the machine has | `rein doctor` | 0.46 s | exit 0 |
| a cut with no footage | `rein demo` | 1.04 s | `rein-demo/out.mp4`, 412,658 B |
| create a project | `rein new film --media take.mp4 --size 960x540` | 0.28 s | `film/project.json` |
| render it | `rein render film/project.json -o film/out.mp4` | 0.82 s | `film/out.mp4`, 2.0 MB |
| check the artefact | `rein look film/project.json --file film/out.mp4` | 0.80 s | `OK` |

Total measured work **11.83 s**; from `pip install` onward, **10.12 s**. The
render is **0.82 s for 8.000 s of 960×540** (≈ 9.8× real time) and `look --file`
scans **240 frames** in 0.80 s. That is the whole claim of this page: a stranger
can install rein and look at a rendered cut inside one coffee refill, with no
footage of their own.

## The commands, in order

```sh
# 1. the wheel.  (Until PyPI exists, this replaces `pip install rein-video`.)
python -m build --wheel --outdir dist
# -> Successfully built rein_video-0.13.1-py3-none-any.whl   (1.71 s)

# 2. a fresh venv from an interpreter that is 3.11 or newer
python -m venv venv
venv/bin/pip install dist/rein_video-0.13.1-py3-none-any.whl
# -> 9 packages, no compilation   (6.20 s)

export PATH="$PWD/venv/bin:$PATH"     # `rein` is not on PATH until you do this
rein --version
# -> rein 0.13.1

# 3. some footage.  None needed to try it; eight seconds of ffmpeg testsrc is
#    what this page used, and what scripts/first-five-minutes.sh builds.
ffmpeg -f lavfi -i "testsrc2=size=960x540:rate=30:duration=8" \
       -f lavfi -i "sine=frequency=440:duration=8" \
       -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest take.mp4

# 4. what this machine has
rein doctor
```

```
python     3.14.7                                                          ok
ffmpeg     /opt/homebrew/bin/ffmpeg  ffmpeg version 9.0.1 …                 ok
ffprobe    /opt/homebrew/bin/ffprobe ffprobe version 9.0.1 …                ok
node       v26.13.1                                                        ok
chrome     /Applications/Google Chrome.app/Contents/MacOS/Google Chrome     ok
sidecar    not shipped in the wheel    clone the repository, npm install in its graphics/ folder, set REIN_GRAPHICS_DIR
whisper    faster-whisper not installed (optional `index` extra)  missing (index needs it: pip install "rein-video[index]")
agent key  not set                     `rein agent` needs REIN_API_KEY (any OpenAI-compatible provider)

missing, and needed to index or render: whisper
rein can index and render without: sidecar
```

(The `agent key` row reflects the ambient environment — this run had no
`REIN_API_KEY`, so doctor says `not set`; the same row reads `set` when one is
exported. Nothing on the path below needs a key.)

```sh
# 5. a rendered cut with no footage at all — the fastest way to see the product
rein demo
# -> demo project: rein-demo/project.json
#    rendered …/rein-demo/out.mp4            (1.04 s, 412,658 B, 640x360, 150 frames)

# 6. now your own take: create, render, look
rein new film --media take.mp4 --size 960x540
# -> created film/project.json
#      imported take (video)  assets/take.mp4
#      first cut: 1 clip(s) laid end to end (creation is not an edit, so no undo)

rein render film/project.json -o film/out.mp4
# -> rendered /…/film/out.mp4               (0.82 s)

rein look film/project.json --file film/out.mp4
# -> out.mp4: 960x540 @ 30.000fps, 8.000s (240 frames), h264, aac 48000Hz 2ch
#      loudness -21.8 LUFS integrated, true peak -19.5 dBTP, range 0.0 LU
#      240 frames scanned
#    OK
```

`rein look --file` is the point of the last block: it opens the file the renderer
wrote and checks the picture, so a green exit is evidence about the artefact, not
about a command. The gate is real — a build that renders 1280×720 while the check
expects 960×540 exits 1 with `picture is 960x540, expected 960x540` (proved with a
mutated copy of the script, 2026-12-02).

## Friction, named where it occurs

Every one of these is a real run's output, not a prediction.

| # | where it bites | what it prints | what to do |
|---|---|---|---|
| F1 | `pip install` on a stock Mac | `ERROR: Package 'rein-video' requires a different Python: 3.9.6 not in '>=3.11'` | make the venv from a 3.11+ interpreter. `/usr/bin/python3` on this Mac is **3.9.6** and fails here. |
| F2 | first `rein` after install | `rein: command not found` (your shell does not know about `venv/bin`) | `export PATH="$PWD/venv/bin:$PATH"`, or activate the venv. |
| F3 | a **wheel** install, adding a title | `rein graphic …` **succeeds** (it only writes the EDL), then `rein render` fails: `this install has no graphics lane` + a hint naming `REIN_GRAPHICS_DIR` | titles and lower-thirds need the source checkout (`npm install` in `graphics/`). `rein doctor` warns before you get here. A wheel cannot render a graphic — the biggest gap in the first five minutes. |
| F4 | `rein index` without the extra | `index failed: transcription needs the optional index extra: pip install "rein-video[index]"` | install `rein-video[index]`. Not needed for `new`/`render`/`look` — but `rein doctor`'s **summary line says otherwise** (`missing, and needed to index or render: whisper`), contradicting its own row; filed as queue 49. |
| F5 | the first `rein look` a stranger runs | `[WARN BLACK_SPAN] 2.500s` and `[WARN FROZEN_SPAN] 3.533s`, then `OK (2 warnings)` | the demo has a deliberate 1.0 s gap (a "drop" marker) and a held frame, so its own picture is flagged. Explain it or fix the demo (queue 19, `[HOLD]`). |
| F6 | finding the demo's output | `rein demo` writes `rein-demo/` **in the current directory**, not into it | `cd` where you want it, or read the path it prints. |
| F7 | preview / app | needs `node` and Chrome | `rein doctor` lists both; the CLI path above needs neither. |

## What this page does not cover

- **Graphics from a wheel** (F3): impossible today, by design — the Remotion
  sidecar is a Node project and is not in the wheel.
- **`rein index` / `rein agent`**: the first needs the `[index]` extra (and, on a
  cold cache, a ~460 MB model download); the second needs `REIN_API_KEY`. The
  path above deliberately needs neither.
- **The served editor**: `rein preview … --no-browser` plus a browser; see
  [`editor-tour.md`](editor-tour.md).
- **A long real recording.** This page proves the install-to-cut path, not M1.
  That is the whole point of `docs/proof-checklist.md`, and it still waits on
  footage.

## How this page stays true

`scripts/first-five-minutes.sh` is the executable copy of this page. It rebuilds
the work dir at `~/.cache/rein-5min/` (wiped before the run, kept after it),
walks the path, probes the render (size, frame count, an audio stream), requires
`look --file` to say `OK`, and re-checks F3 and F4 so a fix or a regression in
those messages changes the script's verdict. It exits non-zero on a wrong result.
