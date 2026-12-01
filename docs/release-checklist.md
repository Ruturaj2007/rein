# Release checklist

The strategy audit scored distribution **3/10**: the repo is private, `pip install
rein-video` returns 404, and nobody but you has ever run it. Every other score is
7–9. This file is the night work that moves the 3.

Advance **one** unchecked step per night, prove it with real output, tick it, and
log it. Publishing itself needs a human: never `git tag`, never push a tag,
never publish to PyPI, never change repo visibility. Make each step true so the
human step becomes five minutes of clicking instead of an evening of yak-shaving.

- [x] **R1. The wheel builds and passes `twine check`.** `python -m build` into a
      throwaway output dir; every artefact passes `twine check`. A warning here
      is a packaging defect, not cosmetic.
- [x] **R2. The *built wheel* installs into a venv that is not the checkout.**
      Create the venv from `.venv/bin/python -m venv` (the project needs
      >=3.11), `pip install dist/*.whl`, and `rein --version` must print the
      version in `pyproject.toml`. An editable install is not evidence.
- [x] **R3. `rein doctor` runs clean from that install.** No traceback, and it
      tells the truth about the graphics sidecar (absent in a wheel) and the
      Whisper extra. Whatever it cannot see, it must say it cannot see.
- [x] **R4. `scripts/verify-install.sh` reproduces R1–R3 in one command.** Green
      from the repo root, prints every command it ran, exits non-zero on the
      first failure. It reads `rein doctor`'s **rows**, not its exit code: doctor
      returns 0 even when a core row is missing (PROGRESS queue 14), so the script
      reports the status as informational and asserts the sidecar, whisper and
      traceback rows instead.
- [x] **R5. The sdist is complete.** Unpack it in a temp dir and check every path
      the README links to exists (CHANGELOG, CONTRIBUTING, SECURITY, `docs/*.md`,
      LICENSE). A packager who gets a sdist that points at missing files is a
      lost user. **Done 2026-11-28:** `MANIFEST.in` shipped `docs/*.md` but no
      images, so the sdist's README linked `docs/editor.png` to a file the
      archive lacked (plus three more from `docs/design.md`). `scripts/check-sdist-links.py`
      now proves completeness and runs as the R5 section of
      `scripts/verify-install.sh`.
- [x] **R6. Version consistency is checkable, not remembered.**
      `scripts/bump-version.py` gains a `--check` that compares the five places
      that name the version and fails on drift; CI or `verify-install.sh` runs
      it. **Done 2026-11-29:** `--check` reads the five through the same table
      the bump writes from, so a place cannot be writable but unchecked. Failures
      fire with the table printed first: a drifted `Cargo.toml` exits 1 naming
      both version groups, a missing version line exits 1 naming the file, and
      `scripts/verify-install.sh`'s new first section runs it in 0 s — before the
      ~40 s build, which is the point: pyproject's version is what the wheel
      reports, Cargo's is what the .app is stamped with.
- [x] **R7. `docs/release.md` is a copy-pasteable human script.** Exact commands
      for the steps only the owner can do (PyPI account + pending trusted
      publisher, `gh variable set PUBLISH_TO_PYPI`, tag, push), no placeholders,
      no "configure as appropriate". Someone should be able to follow it at 1am.
      **Done 2026-11-29:** `docs/release.md` is six parts — what the night shift
      already proved, the one-time PyPI pending publisher (the five fields, with
      the values that matter and why a `404` on the JSON endpoint is *correct*
      before the first publish, not a failure), the one-time GitHub environment +
      `PUBLISH_TO_PYPI`, the per-release script, the verify-the-artefact step, and
      the failure/rollback cases (moving a tag, the OIDC name mismatch, PyPI yank
      as the only undo). Every command was checked against the tree before it was
      written down: the workflow's `environment: pypi`, its `vars.PUBLISH_TO_PYPI`
      gate and its tag-equals-pyproject check, `gh variable set`/`gh api
      --method PUT` syntax, and the version read from `pyproject.toml` rather than
      retyped. Three traps found and removed by that check: this Mac has no commit
      signing key (so `git commit -S` would fail — the script uses a plain
      commit), `$EDITOR` is unset (so the script names `nano`), and `gh run watch`
      needs an explicit run id (the script derives it).
- [x] **R8. Each release-workflow step that can run outside Actions has been run
      outside Actions**, with the result recorded in `docs/release.md`. The
      pipeline has never executed the publish job; the first time should not be
      the real time. **Done 2026-11-30:** `scripts/check-release-workflow.py`
      reads the `run:` steps out of `release.yml` itself — so a renamed step fails
      the check instead of passing against a stale copy — and executes the two
      that are pure repo logic in a temp dir holding copies of the files they
      read: the tag gate passes on `v0.13.1` and refuses `v0.13.1-mismatch`, and
      the release body is exactly `## [0.13.1]`. Every other step carries its
      reason in the script's table, and an unclassified `run:` step fails it. The
      `publish` job is the one step with no outside-Actions equivalent (it needs
      the `environment: pypi` OIDC token), so the record points at Part 5's
      dispatch for it. Three planted faults were proved to fire. `npm run build`
      and `npx tauri build --bundles app` were also run by hand on this Mac. The
      record is `docs/release.md` § "What has already been run outside Actions".
- [x] **R9. The README's first command block works verbatim on a clean shell**
      with no checkout: `pip install rein-video`, `rein doctor`, one real verb.
      Until PyPI exists, prove the block with a local wheel path and say which
      line changes when it publishes.
      **Done 2026-12-01:** the README's Install section now leads with the
      no-checkout block — `pip install "rein-video[index]"`, `rein doctor`,
      `rein demo` — and names the one line that changes until PyPI exists
      (line 1 becomes the built wheel, `python -m build && pip install
      dist/*.whl`); the clone/editable path moves to a closing sentence.
      Proved from a wheel built into `/tmp/rein-dist-r9` and installed into
      `/tmp/rein-install-check` with cwd `/tmp/rein-r9-shell`, never the
      checkout: `rein --version` → `rein 0.13.1`; `rein doctor` exit 0 with
      `sidecar  not shipped in the wheel` and `whisper  faster-whisper not
      installed (optional index extra)`; `rein demo` exit 0 →
      `rein-demo/out.mp4` 640x360, 150 frames, h264 + aac, 5.000s; `rein look
      --file` → `OK (2 warnings)`. pip parsed `…whl[index]`, so the published
      block's extra works on the wheel path too.
- [x] **R10. `rein demo` works from the installed wheel**, not just the
      checkout — the graphics sidecar is not in the wheel, so prove what a
      wheel install can and cannot do.
      **Done 2026-12-02:** the boundary is now `scripts/verify-install.sh`'s
      R10 section, run against the *built* wheel in a venv outside the checkout:
      `rein demo` exits 0 and writes `rein-demo/out.mp4`, `rein look --file`
      says `OK (2 warnings)`; `rein graphic --list` and `rein graphic
      --composition title` work with no Node (listing and placing are pure
      Python); `rein render` of that timeline exits 1 with `render failed: this
      install has no graphics lane` plus the `REIN_GRAPHICS_DIR` hint, no
      traceback, and no output file. The positive control for the refusal: the
      same render with `REIN_GRAPHICS_DIR` pointing at the checkout's
      `graphics/` exits 0 in 23 s and writes the picture — so the wheel's
      failure is the missing sidecar, not a broken render path. The README's
      Install section now says this before a user meets it, and
      `docs/release.md` records that the paragraph survives publishing (it is a
      property of every wheel install, not of the pre-PyPI workaround).
- [ ] **R11. The next version number is applied in all five places.** Ask the
      owner for the number in the report; do not invent one. Then
      `python3 scripts/bump-version.py X.Y.Z`, `--check` passes, a freshly built
      wheel reports that version from a clean venv, and the CHANGELOG's
      `[Unreleased]` section becomes that version's section with a date. The
      code currently runs ahead of the last tag, which is how a release ends up
      labelled with the wrong number — it already happened once.
- [ ] **R12. One file, no Python on the host.** `./scripts/build-launcher.sh`
      produces `dist/rein`: a single ~31 MB binary carrying CPython and the
      installed wheel, wrapped in Rust (`launcher/`). Prove it on a machine state
      that has no interpreter: run it with `PATH` pointing at an empty directory
      and no `python3` reachable, cold (no cache) and warm, for `--version`,
      `doctor`, `new`, `render` and `look --file`. Acceptance: the first run
      unpacks a runtime into `~/Library/Caches/rein/<version>/runtime` and prints
      the elapsed time, the second run starts in well under 0.3 s, and the render
      it produces passes `look --file`. This is the install story that does not
      depend on PyPI, pip or a virtualenv.

## Log

One dated line per run: which step, the command that proved it, the observed
output that mattered.

- 2026-11-27 — **R1** — `.venv/bin/python -m build --outdir /tmp/rein-dist-r1`
  then `.venv/bin/python -m twine check --strict /tmp/rein-dist-r1/*` →
  `rein_video-0.13.1-py3-none-any.whl: PASSED`,
  `rein_video-0.13.1.tar.gz: PASSED`, exit 0. Not run against the repo's `dist/`,
  which held 2026-11-06 artefacts of the same version number and is gitignored.
- 2026-11-27 — **R2** — `rein/.venv/bin/python -m venv /tmp/rein-install-check &&
  /tmp/rein-install-check/bin/pip install /tmp/rein-dist-r1/rein_video-0.13.1-py3-none-any.whl`
  (deps resolved from PyPI, Python 3.14.7), then from `/tmp`:
  `/tmp/rein-install-check/bin/rein --version` → `rein 0.13.1`, matching
  `pyproject.toml`; `import rein` resolved to
  `.../site-packages/rein/__init__.py`, not the checkout. `rein doctor` from that
  install prints every row and `sidecar  not in this install` with its hint —
  R3's subject, not yet ticked.
- 2026-11-27 — **R3** — rebuilt the wheel
  (`.venv/bin/python -m build --outdir /tmp/rein-dist-r3`, `twine check --strict`
  PASSED) and installed it into a fresh `/tmp/rein-install-check`; from `/tmp`,
  `rein doctor` exits 0 with no traceback and rows
  `sidecar  not shipped in the wheel` (clone the repo, npm install in graphics/,
  set REIN_GRAPHICS_DIR) and `whisper  faster-whisper 1.2.1  Systran/faster-whisper-*`.
  Hiding the library in the same installed code
  (`sys.modules['faster_whisper']=None`) prints
  `missing, and needed to index or render: whisper` and `pip install faster-whisper`.
  The row now reports the import, not a possibly-unrelated cached model, and the
  closing line no longer lists `ffmpeg`/`ffprobe` as things rein can do without.
- 2026-11-28 — **R4** — `scripts/verify-install.sh` from the repo root, exit 0 in
  ~55s from a clean temp dir: `python -m build` → `twine check --strict` PASSED on
  both artefacts → the *wheel* installed into a venv the checkout was never on
  the path of → that venv's `rein --version` → `rein 0.13.1`
  (`pyproject.toml` says 0.13.1), `import rein` →
  `.../site-packages/rein/__init__.py`, and `rein doctor` from inside the wheel
  prints `sidecar  not shipped in the wheel` and
  `faster-whisper not installed (optional `index` extra)`. Every command is
  echoed by a `run()` wrapper, so the output is a transcript. Failure paths were
  proved with planted faults rather than assumed: no `.venv` → exit 1 with the
  venv command; a planted `WANT=9.9.9` → exit 1 `installed command reports 'rein
  0.13.1', pyproject.toml says 'rein 9.9.9-planted'`; a `graphics/package.json`
  planted beside site-packages (so doctor believes the sidecar shipped) → exit 1
  `sidecar row does not say the sidecar is not shipped in the wheel`.
- 2026-11-28 — **R5** — `bash scripts/verify-install.sh` → exit 0, its new R5
  section prints
  `+ tar -xzf .../dist/rein_video-0.13.1.tar.gz -C .../sdist`,
  `checked 13 local links across 10 files under rein_video-0.13.1`,
  `PASS — every named file is present and every local link resolves`. The check
  found four dead links in the pre-fix sdist and exits 1 naming them:
  `README.md: dead link -> docs/editor.png` and, from `docs/design.md`,
  `ux-mockup.html`, `index-filmstrip.png`, `preview.png` — `MANIFEST.in`'s
  `recursive-include docs *.md` shipped the prose and dropped every image it
  shows. Fix: `recursive-include docs *.png` and `*.html`; the rebuilt sdist's
  `docs/` now lists all four files. `twine check` never opened the archive, so
  R1 was green throughout. Suite 433 passed, 1 skipped, same under
  `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`.
- 2026-11-29 — **R6** — `python3 scripts/bump-version.py --check` → five rows at
  `0.13.1`, `version: 0.13.1 (all 5 places agree)`, exit 0. `bash
  scripts/verify-install.sh` → exit 0 (work dir `/tmp/rein-verify-install.2ih5z8`;
  `rein 0.13.1` from the venv, doctor's sidecar row still says
  `not shipped in the wheel`, `checked 17 local links across 14 files`), its new
  first section printing the R6 table. Planted drift (`Cargo.toml` 0.13.0) →
  `--check` exit 1, `the places disagree: 0.13.0 (app/src-tauri/Cargo.toml),
  0.13.1 (...4 others)`, and `verify-install` exit 1 **in 0 s**, before the
  build; a planted missing `"version"` line → exit 1 `no version line in
  app/src-tauri/tauri.conf.json`. Both repairs restored, tree clean. Write path
  still idempotent (`bump-version.py 0.13.1` → no diff), usage exit 2. Suite 434
  passed, 1 skipped, same under `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`.
- 2026-11-29 — **R7** — `docs/release.md` written (new file, 6 parts, ~8.8 kB). Its
  claims were checked, not asserted: the publish job's `environment: pypi` and
  `vars.PUBLISH_TO_PYPI == 'true'` gate come from `.github/workflows/release.yml`,
  `gh variable set PUBLISH_TO_PYPI --body true` and
  `gh api --method PUT repos/Ruturaj2007/rein/environments/pypi` were validated
  against `gh`'s own usage, and `curl -s -o /dev/null -w '%{http_code}'
  https://pypi.org/pypi/rein-video/json` → `404` (the doc says so and says why it
  is correct before the first publish). Three environment traps the check caught:
  `git config --get commit.gpgsign` → exit 1, so `git commit -S` in a draft would
  have failed on this Mac; `EDITOR` unset (→ the script names `nano`); `gh run
  watch` requires a run id (→ the script derives it with `gh run list --json
  databaseId`). `bash scripts/verify-install.sh` → exit 0 with the new file in the
  sdist: `checked 18 local links across 15 files` (was 17/14), `PASS — every named
  file is present and every local link resolves`; the wheel still installs into a
  venv that never saw the checkout and `rein --version` → `rein 0.13.1`. Suite 436
  passed, 1 skipped, same under `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`. No
  tag, no push of a tag, no PyPI, no visibility change.
- 2026-11-30 — **R8** — `.venv/bin/python scripts/check-release-workflow.py` →
  exit 0: it reads 28 steps / 12 `run:` steps out of `release.yml`, and runs the
  two that are pure repo logic in a temp dir holding copies of `pyproject.toml`
  and `CHANGELOG.md`. `GITHUB_REF_NAME=v0.13.1` → `version 0.13.1 matches the tag`
  (exit 0); `GITHUB_REF_NAME=v0.13.1-mismatch` → `pyproject says 0.13.1 but the tag
  says 0.13.1-mismatch` (exit 1); the release body is exactly
  `## [0.13.1] — 2026-11-06`, one section, exit 0. Three planted faults all fire —
  an unclassified `run:` step, the gate step renamed, the CHANGELOG heading
  missing — so the check is known to fail, not just known to pass. Run by hand
  outside Actions: `npm run build` reproduces `src/rein/app_dist` byte-for-byte
  (tree hash unchanged) and `npx tauri build --bundles app` → `Rein.app` 5.91 MiB
  in 2m07s. The by-hand run of the release-body step found a defect (queue 40: a
  version with no CHANGELOG section publishes the whole file as the release body).
  The record is `docs/release.md` § "What has already been run outside Actions".
  Suite 438 passed, 1 skipped. No tag, no push of a tag, no PyPI, no visibility
  change.
- 2026-12-01 — **R9** — the README's Install section now leads with the
  no-checkout block (`pip install "rein-video[index]"`, `rein doctor`,
  `rein demo`); its one pre-publish line is named. Proved from the built wheel:
  `.venv/bin/python -m build --outdir /tmp/rein-dist-r9` → `twine check
  --strict` PASSED on the wheel and the sdist; `.venv/bin/python -m venv
  /tmp/rein-install-check && /tmp/rein-install-check/bin/pip install
  /tmp/rein-dist-r9/rein_video-0.13.1-py3-none-any.whl`; then from
  `/tmp/rein-r9-shell` (cwd outside the checkout, checkout not on `sys.path`):
  `rein --version` → `rein 0.13.1`, `rein doctor` exit 0 (`sidecar  not shipped
  in the wheel`, `whisper  faster-whisper not installed (optional index
  extra)`), `rein demo` exit 0 → `rein-demo/out.mp4` 640x360 / 150 frames /
  h264 + aac / 5.000s, `rein look --file` → `OK (2 warnings)`. `pip install
  "…whl[index]"` parsed, so the extra resolves on the wheel path. Only that
  first line changes at publish: it becomes `pip install "rein-video[index]"`
  and the local-wheel sentence is deleted. Pushing this needed a green
  `verify-install.sh`, which was **red** for an unrelated reason: `docs/demo.md`
  links `demo-contact-sheet.jpg` (P4, `bc48ea7`) but `MANIFEST.in` shipped only
  `*.png`/`*.html`, so the sdist lacked the file its docs point at — R5's own
  defect class, repeated when P4 added the first `*.jpg`. Added `recursive-include
  docs *.jpg`; `bash scripts/verify-install.sh` → exit 0, `checked 41 local links
  across 24 files`, `PASS`. The fact that it took an agent running the script by
  hand is queue 48. Suite 441 passed, 1 skipped. No tag, no push of a tag, no
  PyPI, no visibility change.
- 2026-12-02 — **R10** — `bash scripts/verify-install.sh` → exit 0, its new R10
  section runs from the wheel installed in a temp venv whose cwd is never the
  checkout: `rein demo` → `rendered .../rein-demo/out.mp4` (412 kB), `rein look
  --file` → `OK (2 warnings)`; `rein graphic --list` → `title  Title` (works
  without Node), `rein graphic --composition title --props '{"text":"From the
  wheel"}'` → `graphics/c3: title  0.000-3.000s`, then `rein render` → exit 1,
  `render failed: this install has no graphics lane`, hint naming
  `REIN_GRAPHICS_DIR` and where it looked
  (`.../site-packages/python3.14/graphics`), no traceback, no file written.
  Planted fault (the check must be able to fail): the same render with
  `REIN_GRAPHICS_DIR=$HOME/Documents/Hermes/rein/graphics` exits 0 in 23 s and
  writes `with-sidecar.mp4` — the wheel's refusal is the absent sidecar, not a
  broken render path, and R10's `exit 1` assertion fires on a wheel that has
  one. README's Install section names the boundary before a user hits it;
  `docs/release.md` says that paragraph survives publishing. Suite 441 passed,
  1 skipped, also under `env -u REIN_API_KEY -u TOKENHARBOR_API_KEY`. No tag,
  no push of a tag, no PyPI, no visibility change.
