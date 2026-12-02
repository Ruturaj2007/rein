# Changelog

Notable changes to rein, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
`MAJOR.MINOR.PATCH` while it is pre-1.0: a minor bump is a feature, a patch is a
fix.

## [Unreleased]

### Added

- `dist/rein` — the whole tool in one file. `scripts/build-launcher.sh` builds a
  ~31 MB Rust binary (`launcher/`) with CPython 3.12, the wheel and its
  dependencies compressed inside it. The first run unpacks a runtime into
  `~/Library/Caches/rein/<version>/runtime` in 1.6 s and says so; every run after
  starts in 0.18 s — faster than the development virtualenv. Verified with no
  interpreter reachable at all: `--version`, `doctor`, `new`, `render` and
  `look --file` all work from a `PATH` containing no `python3`. The target machine
  needs no Python, no pip, no venv and no network.

- `rein look` — the first thing in rein that looks at a *file* rather than a
  document. `rein look P` draws a contact sheet of evenly spaced moments across the
  cut, each captioned with its timecode and clip; `rein look P 12.5s` writes one
  moment at full width; `rein look P --source out.mp4` samples the same sheet from a
  render, so overlays and graphics show; `rein look P --file out.mp4` checks a
  render against the project. That check is one grey decode pass plus `ffprobe` and
  `loudnorm`: black spans, white flashes, frozen stretches, a mostly-black film, a
  duration a frame off the timeline, a frame-rate or size mismatch, a missing
  soundtrack, and a mix that is too hot, too quiet or silent. Findings are the
  validator's `Issue` shape with stable codes, so it prints like `rein validate` and
  exits 1 on an error. `rein look take.mp4` checks a take before it is cut.
- `rein manual` prints `src/rein/agent_manual.md` — the verbs, the ops, the anchor
  grammar, and what each refusal code means, in one file, shipped in the wheel. A
  coding agent that can run a command can drive a project without reading the
  source.
- The release workflow builds the macOS app: a `macos-app` job installs Node and
  Rust, builds the frontend the shell points at, bundles `Rein.app` unsigned, and
  attaches it to the release beside the wheel and the sdist.

### Changed

- **The README's install block is the path that needs no checkout.** It leads
  with `pip install "rein-video[index]"`, `rein doctor` and `rein demo`, and
  names the one line that becomes the built wheel until `rein-video` is on PyPI;
  the clone and editable install are a closing sentence for people developing
  rein itself, not the first thing a stranger meets.

- **`faster-whisper` is an optional `index` extra.** A plain `pip install
  rein-video` no longer pulls in CTranslate2 and a 460 MB model download for
  verbs that never transcribe; `pip install "rein-video[index]"` adds it. A base
  install imports, edits, renders and serves, and `rein index` fails with one
  actionable line naming that command — and `rein doctor` says the same — rather
  than an ImportError from deep inside the indexer.

### Fixed

- **A `clip:` anchor in a source bound was a traceback or a silently wrong
  number.** `clip:<id>` names another clip's *timeline* position, but a clip's
  `source_in`/`source_out` address its own media, so resolving one as the other
  read timeline frames as source frames: `source_out: "clip:c2.end"` with `c2` at
  `timeline_start: 0.5s` returned `15` — `c2`'s timeline end — instead of its
  10-frame source length, and a self-reference or an unknown id escaped
  `rein validate` as an uncaught `_Unresolved` traceback. Both shapes now refuse
  with `CLIP_ANCHOR_SOURCE` and a hint naming what a source bound accepts;
  `clip:` in `timeline_start` is unchanged.

- **The sdist shipped docs that link an image it did not carry.** `MANIFEST.in`
  included `docs/*.md`, `*.png` and `*.html` but not `*.jpg`, so
  `docs/demo.md`'s `demo-contact-sheet.jpg` resolved in the checkout and was
  missing from the archive a packager unpacks — `scripts/check-sdist-links.py`
  caught it as `docs/demo.md: dead link -> demo-contact-sheet.jpg`. Every image
  pattern a shipped doc links is now included.

- **Two preview servers on one project overwrote each other's proxy.** The proxy
  was one file per project (`.rein/preview/preview.mp4`), so a second
  `rein preview` — another port, another window, or a leftover server — rewrote
  the file the first was streaming, and the live page flipped to
  `preview.status: error` mid-playback. Each server now writes under
  `.rein/preview/<port>/`, keyed to the port it bound, so several editors can
  open one project at once.
- **The four most likely first-run failures name themselves.** A machine with no
  `ffmpeg`/`ffprobe` printed a `subprocess` traceback; a mistyped project path
  printed a bare sentence with no next step; `rein index` with no cached model
  died inside `faster-whisper`, and before the ~460 MB download even started it
  said nothing. Each now carries a stable code and one actionable line —
  `TOOL_MISSING`, `NOT_A_PROJECT`, `MODEL_UNAVAILABLE` beside the existing
  `NO_API_KEY` — and a first index announces the download instead of hanging
  silently.
- **The preview server trusted any `Host` header.** The cross-origin check
  compared `Origin` to `Host`, which under DNS rebinding are both chosen by the
  attacker's page, so the comparison passed and a public site could edit a local
  project. POST routes now require `Host` to be `127.0.0.1`, `localhost` or
  `[::1]` (any port) before anything else is looked at.
- `scripts/bump-version.py` now writes `app/src-tauri/Cargo.toml`. It was the
  fifth place the version lives, and missing it stamped the built `.app` with
  0.12.2 while its DMG was named after the new tag.
- `rein doctor` no longer claims `rein index` and `rein render` work without the
  tools they need. Each row records whether the core verbs require it, so a
  machine missing `ffmpeg` reads "missing, and needed to index or render" rather
  than being listed among the things rein can do without. The Whisper row reports
  whether the `faster-whisper` library is importable, with the exact install line
  when it is not, instead of passing on the strength of some unrelated cached
  model; and a wheel install says the Node sidecar is "not shipped in the wheel"
  rather than looking merely unconfigured.
- **A tag whose version had no `CHANGELOG.md` section released the whole
  changelog as its notes.** The release workflow's body step fell back to the
  full file, so forgetting step 2 of `docs/release.md` Part 3 published every
  version's history under the new tag. The step now exits non-zero naming the
  missing `## [x.y.z]` section, and `scripts/check-release-workflow.py` plants
  that case so the guard itself is exercised.

## [0.13.1] — 2026-11-06

The release that made the graphics lane work from the command line, and made a
wheel install say what it does not have.

### Fixed

- **A graphic could never be rendered by `rein render`.** The resolved timeline
  carried the project's folders exactly as the command was typed, so
  `rein render film/project.json` produced a *relative* cache path for the
  graphic. The sidecar runs with its own working directory, so it wrote the
  rendered WebM beside itself; rein then looked for it relative to yours, did not
  find it, and failed with "wrote no file" after a complete, successful encode.
  `resolve` now decides absolute paths, and the leak is a regression test.
- Remotion exits 0 on some hard failures — a `TypeError` from its own option
  parsing included — and rein was discarding the output. A missing file now
  carries the sidecar's own last lines, and the hint says what usually causes it.
- A `GraphicError` from any command is a message and a hint, not a traceback.

### Added

- `rein doctor` reports the graphics sidecar: where it is, whether `npm install`
  has run there, and — in a wheel install, where there is none — that the lane
  needs `REIN_GRAPHICS_DIR`.
- A wheel install refuses graphics with an instruction instead of telling you to
  run `npm install` inside `site-packages`.

### Changed

- The source distribution carries the files the README links to: `CHANGELOG.md`,
  `CONTRIBUTING.md`, `SECURITY.md` and `docs/`.
- `Rein_0.13.1_aarch64.app.zip` and `.dmg` on the release: the macOS shell, built
  after the tag with `npm run tauri build` (see Unreleased — its `Cargo.toml` had
  to be corrected first). Unsigned; it wraps the same local server.

## [0.13.0] — 2026-11-06

The release that made it possible to start: a project can be created, footage can
be brought in, and the app has a front door.

### Added

- **The app has a front door.** `rein preview` with no project now serves the
  start screen: make a project (name, folder, canvas, frame rate), open one of
  the projects you had open last, or type a folder path. From there the import
  step takes dropped files, uploads them with progress, reports what landed and
  what was skipped, offers one-click indexing with the progress lines the job
  prints, and hands you the editor. Nothing about it needs the command line.
- Routes for the front door: `/api/project/new`, `/api/project/open`,
  `/api/project/close`, `/api/import` (multipart, streamed to disk),
  `/api/index` (a background job the state poll carries), and `/api/first-cut`.
- A workspace the server serves: an optional open project, the recent projects
  (kept in `~/.rein/recent.json` — that is what the app means by "Recent"), and
  one background job with a bounded tail of progress lines.
- `upload.py`: multipart/form-data streamed straight into `assets/`, so a video
  is never held in memory. Files that are not media by name are read and
  discarded; the rest go through the same atomic import the CLI uses.
- **The front door.** There was no way to create a project or bring a file into
  one: the schema could describe media, but nothing could put media in it. Now
  `rein new` creates a project from footage, `rein add` imports into an existing
  one, and `rein first-cut` lays everything imported end to end on the bed with
  audio underneath. Files are copied into the project's `assets/` folder unless
  `--reference` asks otherwise, so a project is a folder you can move.
- `rein doctor`: what this machine has (python, ffmpeg, ffprobe, node, chrome,
  the whisper model, the agent key) and what each missing piece is needed for.
- Four ops: `add_media`, `remove_media`, `add_track`, `remove_track`.
- A `batch` op, and `EditSession.apply_many`, so a plan that is only valid once
  all of it lands — importing the first file into an empty project, laying a
  first cut — is one validated edit, one log record, and one undo.
- `docs/ux-mockup.html`: a clickable sketch of the interface rethink (start
  screen, import with progress, edits proposed on the timeline, op-log view,
  a command palette built from the tool schemas).
- `docs/design.md`: the design document that used to be the README.

### Changed

- `rein preview` takes an optional project. With none, it serves the start
  screen; the shell also prints the app URL either way.
- `add_files` imports one file at a time, so a dropped file that is not media —
  or is unreadable — costs only itself: the rest of the drop still lands.
- The edit and cut routes honour the injected probe, like every other path.
- `NO_VIDEO_CLIPS` is a warning, not an error. A project with media imported and
  nothing placed yet is a normal working state, and undo has to be able to walk
  back to an empty timeline; the renderer is what refuses an empty picture, and
  it already did. The preview now reports an empty project as `idle` instead of
  `rendering` forever.
- Imports are planned against a scratch copy before anything is written, so a
  file that would be refused costs nothing: no stray copy in `assets/`, no
  half-applied edit.
- Media ids and clip ids are separate namespaces, and the lanes a first cut
  rewrites give their clip ids back, so `take-a` stays `take-a` instead of
  drifting to `take-a-2` and `take-a-3`.
- The README is a front door now; the design notes live in `docs/design.md`.
- The distribution is named `rein-video` (`rein` is taken on PyPI by an
  unrelated project). The command is still `rein`.

## [0.12.2] — 2026-10-29

### Fixed

- Harden the macOS shell after review.

## [0.12.1] — 2026-10-29

### Fixed

- The launch crash, and opening projects from the app.

## [0.12] — 2026-10-29

### Added

- Editor out of the browser tab: a React app served same-origin at `/app/`, a
  live Remotion Player for graphic clips in the inspector, and a Tauri macOS
  shell that owns the preview server's lifecycle and remembers the project.

## [0.11] — 2026-10-28

### Added

- Graphics as model state: titles and lower thirds are Remotion compositions with
  editable props, rendered once per content hash into a transparent WebM and
  composited above every layer. `add_graphic`, `set_graphic`, `rein graphic`.

## [0.10] — 2026-10-28

### Added

- Stacked layers: the first video track is the full-frame bed and every later one
  is an overlay with `x`/`y`/`scale`/`opacity`, composited in FFmpeg, with its own
  audio in the mix. `set_layout`, `rein place`.

## [0.9] — 2026-10-28

### Added

- Cross-dissolves and wipes centred on a join, rendered from handle frames so the
  timeline keeps its length, with handle validation. `set_transition`,
  `rein transition`.

## [0.8] — 2026-10-28

### Added

- Filler words: `cut_fillers` removes the hesitations the transcript already
  knows about, as one undoable edit per track, with an honest word-level report.

### Changed

- Undo steps back through history instead of toggling, and the preview's History
  shows reverted edits.

## [0.7] — 2026-10-28

### Added

- Dead-air tightening: `cut_silences` and `rein tighten` turn indexed silences
  into kept/dropped source spans, as one undoable `replace_clips` per track.

## [0.6] — 2026-10-28

### Added

- Clip fades that dip to black inside a cut, and music ducking driven by the
  indexed transcript (`duck_db`, `duck_pad`).

## [0.5] — 2026-10-28

### Added

- Transcript captions, per-clip speed, a beat grid with `beat:` cut anchors,
  review notes the agent can read, and agent runs started from the preview page
  with per-edit approval.

## [0.4] — 2026-10-28

### Added

- The preview becomes a shared editing surface: drag clips, trim edges and edit
  fields in the page, with every human edit validated, attributed, logged and
  undoable exactly like the agent's.

## [0.3] — 2026-10-28

### Added

- The editing loop: an agent over the timeline, word- and shot-accurate anchors
  from the media index, an append-only op log with inverses, a live localhost
  preview, and an MCP server so any MCP client can drive it.

## [0.2] — 2026-10-28

### Added

- The media index: transcript, sentences, silences, shots, chapters, beats and a
  frame cache in SQLite, plus the agent's query tools over it. Index spec in
  `docs/index.md`.

## [0.1] — 2026-10-28

### Added

- Deterministic timeline core at integer frames, the project schema, the
  resolver, the validator with stable issue codes, and the FFmpeg renderer.
