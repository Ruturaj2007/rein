# Releasing rein

The human script. Everything here is a step an agent is forbidden to take:
creating the PyPI project, flipping the publish switch, tagging, pushing,
publishing. Run it top to bottom at 1am and it works.

Read it once end to end before you start. The only line in this file you edit is
the `VERSION=` assignment in Part 3.

## What is already true (do not re-do it)

The night shift has, and `scripts/verify-install.sh` re-proves in one command:

- the wheel and sdist build and pass `twine check --strict`;
- that **wheel** installs into a venv that has never seen the checkout, and
  `rein --version` prints the number in `pyproject.toml`;
- the sdist is complete (every path the README links to is in the archive);
- the five places that name the version agree (`scripts/bump-version.py --check`).

So from the repo root, before you trust the tree:

```sh
cd ~/Documents/Hermes/rein
git status --short                # expect no output
.venv/bin/python -m pytest -q     # expect "… passed"
bash scripts/verify-install.sh    # expect exit 0; ~40 s
```

If any of those fail, stop — the release is not blocked on PyPI, it is blocked on
the tree.

## Part 1 — One time: let PyPI trust this repository

Without this, the `publish` job in `.github/workflows/release.yml` has nothing to
authenticate against and copies nothing to PyPI. Publishing uses **trusted
publishing** (an OIDC token minted per run), not an API token, so nothing secret
lives in the repo or in your shell.

1. Create the account and the pending publisher. Sign in at <https://pypi.org>
   (or register — the same email is fine). Go to
   **Your account → Publishing → Add a pending publisher**, choose **GitHub**,
   and fill the five fields exactly:

   | Field | Value |
   |---|---|
   | PyPI Project Name | `rein-video` |
   | Owner | `Ruturaj2007` |
   | Repository name | `rein` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

   `Environment name` must be `pypi`: the publish job declares
   `environment: pypi` and PyPI checks that name. Capitalisation and the exact
   strings matter — `Rein`, `rein-video/…` or a missing `.yml` all fail the
   handshake at publish time, not at setup time.

2. Confirm it landed:

   ```sh
   curl -s -o /dev/null -w '%{http_code}\n' https://pypi.org/pypi/rein-video/json
   ```

   `404` before the first publish is correct — the pending publisher is a
   *permission to publish*, not a project. It becomes `200` only after Part 3
   uploads. Do not treat the `404` as a setup failure.

No email verification step blocks publishing; if PyPI asks you to verify the
address, do it before Part 3 or the first upload is rejected.

## Part 2 — One time: create the environment and flip the switch

The publish job is gated on a repository variable so that tagging *before* Part 1
is a green run that still produces the GitHub release, instead of a red one. Turn
it on once, after Part 1.

```sh
# the environment the workflow references; GitHub creates it empty if absent,
# this makes it exist now so PyPI's name check has something to match
gh api --method PUT repos/Ruturaj2007/rein/environments/pypi

# the switch: with this set, a tag publishes to PyPI
gh variable set PUBLISH_TO_PYPI --body true --repo Ruturaj2007/rein

# prove it is visible to Actions
gh api repos/Ruturaj2007/rein/actions/variables --jq '.variables[].name'
# expect: PUBLISH_TO_PYPI
```

That is the whole one-time setup. Every release after this is Part 3.

## Part 3 — Each release

The version number comes from the owner (R11 in
[`release-checklist.md`](release-checklist.md)); it is not invented here. Set it
once, below, and nothing else in this file needs editing.

```sh
cd ~/Documents/Hermes/rein
git switch main
git pull --ff-only

VERSION=0.14.0        # <-- the ONLY line you edit. The release's number.

# 1. write it into all five files that name the version
python3 scripts/bump-version.py "$VERSION"
python3 scripts/bump-version.py --check      # all five agree, or it exits 1

# 2. date the changelog: turn [Unreleased] into this release's section.
#    Keep a Changelog wants a fresh empty [Unreleased] above a dated heading,
#    e.g. "## [0.14.0] — $(date +%F)". Edit CHANGELOG.md by hand; leave a
#    "## [Unreleased]" heading at the top for the next change.
nano CHANGELOG.md
#    Skipping this no longer publishes the whole file as the notes: the release
#    workflow's body step exits 1 and names the missing section, so the release
#    stops — move the tag after fixing it (Part 6).

# 3. commit the version bump and the changelog together
.venv/bin/python -m pytest -q                # green before you commit
git add pyproject.toml src/rein/__init__.py app/package.json \
        app/src-tauri/tauri.conf.json app/src-tauri/Cargo.toml CHANGELOG.md
git commit -m "rein $VERSION"

# 4. the tag message: one line plus the body. Write it from a FILE — never
#    -m "...backtick...": the shell command-substitutes inside double quotes and
#    silently eats the words it finds there.
nano /tmp/rein-tag-msg.txt                   # first line: "rein $VERSION — <what changed>"
git tag -a "v$VERSION" -F /tmp/rein-tag-msg.txt

# 5. push the commit, then the tag. Pushing the tag is what runs the release.
git push origin main
git push origin "v$VERSION"
```

That push starts `.github/workflows/release.yml`. It runs the suite, builds the
sdist and wheel on Ubuntu, builds the unsigned `Rein.app` on macOS, publishes to
PyPI (because Part 2 set the variable), and creates the GitHub release whose body
is this version's CHANGELOG section and whose assets are the wheel, the sdist and
the app zip.

## Part 4 — Verify the release (the part that is not the exit code)

```sh
# the run itself, per job — a job taking 30 min is the apt step, not the suite
gh run list --repo Ruturaj2007/rein --limit 3
RUN=$(gh run list --repo Ruturaj2007/rein --limit 1 \
        --json databaseId --jq '.[0].databaseId')
gh run watch "$RUN" --repo Ruturaj2007/rein     # follow the newest run

# PyPI actually has it — this is the only proof `pip install` works
curl -s -o /dev/null -w '%{http_code}\n' https://pypi.org/pypi/rein-video/json
# expect: 200   (was 404 all through Parts 1–2; 200 means it is live)

# install the PUBLISHED wheel into a throwaway venv, same as a stranger would.
# The interpreter must be >= 3.11; macOS /usr/bin/python3 (3.9) fails install.
python3.13 -m venv /tmp/rein-pypi-check
/tmp/rein-pypi-check/bin/pip install "rein-video==$VERSION"
/tmp/rein-pypi-check/bin/rein --version       # expect: rein $VERSION

# the GitHub release carries the artefacts
gh release view "v$VERSION" --json assets --jq '.assets[].name'
```

If `rein --version` in that throwaway venv prints `$VERSION`, a stranger can now
install rein with one command. That is the whole point of the release.

## Part 5 — The dry run (before the first real publish)

The publish job has never executed. To exercise the workflow *without* uploading,
run it by hand on the default branch with the switch off:

```sh
gh variable delete PUBLISH_TO_PYPI --repo Ruturaj2007/rein   # only if set
gh workflow run release.yml --repo Ruturaj2007/rein           # dispatch, no tag
gh run watch --repo Ruturaj2007/rein
```

`test`, `build` and `macos-app` run; `publish` and `github-release` are skipped
(they need the variable and a tag respectively). Restore the variable afterwards.

Remember: **a tag runs the workflow as of that tag.** Editing `release.yml` after
tagging does not change a run already started, so to test a workflow *change* you
must dispatch it or tag a commit that contains it.

### What has already been run outside Actions

Half of `release.yml` is not the runner at all — it is shell and Python that reads
files in this repo. That half has been run here, off the runner, so the first time
each piece executes in a release is not the first time anyone has debugged it:

```sh
.venv/bin/python scripts/check-release-workflow.py      # exit 0 = they behave
```

It reads the steps out of `release.yml` itself, so a renamed step fails the check
instead of passing against a stale copy, and it fails on any `run:` step nobody
has classified as runnable, covered elsewhere or Actions-only. It runs the two
pure steps in a temp dir holding copies of `pyproject.toml` and `CHANGELOG.md`.

Observed 2026-11-30 (version `0.13.1`, tag `v0.13.1`):

| workflow step | how it is accounted for | what happened |
|---|---|---|
| `the tag agrees with the version` (build) | **run here** | `GITHUB_REF_NAME=v0.13.1` → `version 0.13.1 matches the tag` (exit 0); `v0.13.1-mismatch` → `pyproject says 0.13.1 but the tag says 0.13.1-mismatch` (exit 1) |
| `the body is this version's changelog section` (github-release) | **run here** | `release-body.md` is exactly `## [0.13.1] — 2026-11-06`, one section, exit 0 |
| `the frontend the shell points at` (macos-app) | **run by hand** | `npm run build` reproduces the committed `src/rein/app_dist` byte-for-byte |
| `the app bundle, unsigned` (macos-app) | **run by hand** | `npx tauri build --bundles app` → `Rein.app` (5.91 MiB, `rein-app` arm64) in 2m07s |
| `python -m build`, `twine check`, the suite, the wheel install (build, test) | **covered** by `scripts/verify-install.sh` and the suite | green on every run |
| `npm ci` (graphics, app) | needs Node and the network | the app build above consumes the installed `graphics/node_modules` |
| `apt-get install ffmpeg` (test) | runner-only | `ffmpeg`/`ffprobe` are on this Mac's `PATH` |
| every `uses:` step, and `pypa/gh-action-pypi-publish` | **Actions-only** | they *are* the pipeline, not logic with an outside-Actions equivalent |
| the **`publish` job** | **cannot run outside Actions** | it needs the OIDC token GitHub mints for `environment: pypi`; Part 3 is its first real run, and Part 5's dispatch proves every other job without it |

One thing this surfaced: the release-body step falls back to the *whole* changelog
when the version has no `## [x.y.z]` section, so a tag whose changelog was never
dated publishes 286 lines of history as the release notes. The check above fails
that case; the workflow does not (queue 40).

## Part 6 — If it goes wrong

- **The run is red before publish.** Nothing is on PyPI. Fix, commit, and move the
  tag: `git push --delete origin "v$VERSION" && git tag -d "v$VERSION"`, then
  re-tag the fixed commit and push again. A tag whose workflow never got as far as
  `publish` is safe to move. (There is no `--force` anywhere in this workflow, and
  you should not need `git push --force` to move a tag.)
- **`publish` fails the OIDC handshake.** Nine times in ten it is a typo in Part 1:
  owner, repo, workflow filename or environment name. PyPI prints which claim it
  expected.
- **It published a broken artefact.** PyPI does not allow re-uploading a version,
  so you cannot overwrite `$VERSION`. Yank it (PyPI → the release → **Yank**,
  which hides it from `pip install` without deleting the record), bump to the next
  patch, and release again. Yank is the undo; there is no delete.
- **You tagged the wrong number.** The build job refuses a tag that disagrees with
  `pyproject.toml`, so this fails in CI rather than mislabelling a release. Delete
  the tag locally and remotely, `python3 scripts/bump-version.py <right-number>`,
  commit, re-tag.

## After the first publish

Two things change once Part 4 prints `200`:

- the README's install note loses its "not on PyPI yet" caveat (R9). The block
  itself already reads `pip install "rein-video[index]"`, `rein doctor`,
  `rein demo` — R9 proved the last two from a wheel, so only the sentence that
  names the local-wheel substitution for line 1 is deleted. The paragraph after
  it about the graphics sidecar **stays**: it is a property of every wheel
  install, not of the pre-PyPI workaround (R10);
- `gh variable set PUBLISH_TO_PYPI` must stay `true`, or later tags silently
  produce a GitHub release with no PyPI upload.
