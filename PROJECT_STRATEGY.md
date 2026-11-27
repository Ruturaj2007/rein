# PROJECT_STRATEGY.md — rein

Written 2026-11-06. Planning only: no code was written or modified in this session.
Repository state examined: `~/Documents/Hermes/rein` at `7b37b14`, branch `main`,
1 commit unpushed, working tree clean.

---

# PHASE 0 — Ground yourself

## 0.1 Every file read

Documentation and configuration (read in full):

| File | What it gave me |
|---|---|
| `README.md` (172 lines) | Positioning, install path, 22 commands, "what it does not do yet" |
| `docs/design.md` (617 lines) | The full design; invariants; anchors; speed/fades/transitions/layers/graphics/ducking/dead-air/fillers/beats/captions; edit history; preview; workspace; MCP; batches; roadmap; known gaps |
| `docs/protocol.md` (179 lines, new) | Project file, anchor grammar, 20 ops + inverses, log record, renderer obligations |
| `docs/harness.md` (~200 lines: headings + gaps section) | Layers, invariants, edit path, tool surface, agent loop, rendering, preview, MCP, gaps |
| `docs/index.md` (250+ lines: pipeline, schema, addresses, budgets, eval gate, open questions, deviations) | Index design and its evaluation gate |
| `CONTRIBUTING.md` | Setup, test discipline, the two machine-dependent tests |
| `SECURITY.md` | Scope: local server, upload path, tool arguments, agent loop |
| `CHANGELOG.md` | Release history through 0.13.1 + Unreleased |
| `pyproject.toml` | 4 hard dependencies, package data, classifiers, entry point |
| `.github/workflows/ci.yml` | 4-job matrix, 2 smoke tests on 1 job |
| `.github/workflows/release.yml` | test → build → macos-app → publish (gated on `PUBLISH_TO_PYPI`) → github-release; trusted publishing, not a token |
| `.gitignore`, `.env.example` | Key handling; what is disposable |
| `src/rein/agent_manual.md` (163 lines, new) | The agent contract |

Source code read in full or in material part:

| File | Lines | Why |
|---|---|---|
| `src/rein/models.py` | 156 (full) | The schema — this is the product's real shape |
| `src/rein/resolver.py` | 437 (partial: dataclasses, anchor resolution, `resolve()`) | How anchors become frames |
| `src/rein/render.py` | 450 (partial: `build_command` tail, `render()`) | The FFmpeg graph and the post-render check |
| `src/rein/media.py` | 69 (full) | ffprobe wrapper |
| `src/rein/timecode.py` | 60 (full) | Frame maths |
| `src/rein/ops.py` | 700 (partial: inverse dispatch, `apply_op`, `batch`) | Op/inverse machinery |
| `src/rein/session.py` | 30 of opening + log-record shape | Validate-before-write, flock, undo |
| `src/rein/cli.py` | 1,471 (partial: all verb definitions, dispatch, error handlers) | The public surface |
| `src/rein/validator.py` | 60 (full header) + all 26 issue codes | The refusal vocabulary |
| `src/rein/look.py` | 696 (wrote it earlier today) | Artifact QC |
| `src/rein/upload.py` | ~110 (safe_name, is_media_name, filename parsing) | The one untrusted-input path |
| `src/rein/preview.py` | 2,547 (partial: `_read_json`, `_cross_origin`, `_guarded_payload`, `_handle_edit`, server class, routes) | The HTTP surface and its guards |
| `src/rein/agent.py` | opening 40 + function map | The agent loop |
| `src/rein/indexer.py` | function map + the lazy Whisper import | The heavy dependency |
| `src/rein/timeline_tools.py` | 1,390 (enumerated all 30 tool schemas) | The agent's surface |
| `src/rein/workspace.py` | function map | Server lifecycle, recents, background job |
| `src/rein/indexer.py`, `create.py`, `graphics.py`, `tools.py` | headers and function lists | Module boundaries |

Measured, not read: file counts, LOC, test counts per module, per-op test coverage,
dependency weight, venv size, HuggingFace cache size, commit velocity, Git
history, GitHub repo state, PyPI state, release assets, CI run history.

Not read in full (honest gaps): `preview.py` beyond the ~250 lines examined
(2,300 lines of embedded HTML/JS unread), `timeline_tools.py` beyond the schema
list, `indexer.py` implementation, all 19 `app/src` TypeScript files, the
`graphics/` Remotion components, and every test file bodies (counts only).

## 0.2 What the project is

**rein** is a Python harness for LLM video editing. Its thesis, in its own words:
*the model decides what to edit; rein owns how.*

Concretely:

- A project is a folder: `project.json` (state) + `.rein/ops.jsonl` (history) +
  `assets/` + `.rein/index.sqlite` (an index of the footage).
- The timeline is integer frames at the project fps. All maths is frames.
- The agent proposes **named ops** whose arguments are **anchors** — `word:a:342.start`,
  `shot:b:12.end`, `beat:m:388.start`, `marker:drop+0.5s` — not timestamps it invented.
- Every op is applied to a copy, schema-checked and fully validated before
  `project.json` is touched. A refusal leaves the file byte-identical.
- Every op carries its **exact inverse**, computed from the pre-state. Undo applies
  the inverse and appends *that* as a new record. History is linear and attributable.
- A human in the browser and an agent in the CLI drive the **same** ops through the
  **same** validator and land in the **same** log.
- The media index (Whisper transcript with word timings, sentences, silences, shots,
  chapters, a beat grid, a 2 fps frame cache, FTS) is a *map*: bounded answers,
  addressable anchors, and a reference the validator cannot find is refused.

The unit of value is therefore: **an edit that can be refused, attributed, and
reversed — frame-exactly.**

## 0.3 Who it is for

Stated by the project: an "agent-driven" editor, someone who has footage and wants
it cut. Implied but never tested against a real person: podcasters, YouTubers,
documentary/interview editors, course creators, and developers building video agents.

Evidence that no user has ever been consulted: the repo is private with 0 stars,
0 forks, 0 issues, 0 discussions; PyPI returns 404 for `rein-video`; there is no
analytics, no telemetry, no feedback file, and no record of a single external
install. Everything about the audience is assumption.

## 0.4 What exists today (verified)

| Dimension | State |
|---|---|
| Version | `pyproject.toml` says 0.13.1; last tag `v0.13.1` (2026-11-05); the v0.14 work (`look`, `manual`, `protocol.md`) is committed but **untagged and unreleased** |
| Code | 169 tracked files; 20,697 Python LOC recorded by `git ls-files \| xargs cat` (includes the committed JS bundle); 7,594 lines of tests; 3,093 lines of app TS/TSX |
| Tests | **392 passed, 1 skipped in 49s.** 22 test modules. `tests/test_look.py` is new today (16 tests) |
| Surface | 22 CLI verbs, 30 agent tools, 20 ops with inverses, 13 HTTP routes |
| Velocity | **30 commits in 9 days**, 41,067 lines added, 1,590 deleted. Solo. |
| CI | 4 jobs (ubuntu 3.11/3.12/3.13, macOS 3.13). 2 end-to-end smoke tests, only on ubuntu 3.11. Last runs green, but one ubuntu job took **36m23s** while peers took ~1m — an unexplained stall |
| Distribution | Private GitHub repo, 0 stars. PyPI `rein-video` → **404**. `PUBLISH_TO_PYPI` unset (repo has zero Actions variables), though trusted publishing is already wired in the workflow. v0.13.1 assets: wheel, sdist, `Rein_0.13.1_aarch64.app.zip`, `.dmg` — all invisible to anyone but the owner |
| Weight | venv 278 MB across 56 packages; HuggingFace cache **3.8 GB** (4 Whisper models); first `rein index` downloads ~460 MB |
| Dependencies | 4 declared: `pydantic`, `faster-whisper`, `numpy`, `pillow` |
| Hygiene | **Zero** TODO/FIXME/XXX/HACK comments in the entire tree |

## 0.5 What is broken, missing, or fragile

**Broken / wrong right now**

1. **The product is invisible.** The GitHub repository is PRIVATE: 0 stars, 0 forks,
   0 watchers, 0 issues. Every README link to a releases page is a 404 for anyone
   who is not the owner. This is not a marketing gap; it is a shipping gap.
2. **Not installable.** `pip install rein-video` — the literal first command in the
   README — fails with 404. The only install path that works is cloning a repo
   nobody can see.
3. **Version and release are out of step with the code.** `look`, `manual` and
   `protocol.md` are committed; `pyproject.toml` still says 0.13.1. Anyone building
   `dist/` today produces an artifact labelled 0.13.1 that does not match the code.
4. **One commit unpushed**, so the visible history lags the working tree.

**Fragile**

5. **The 36-minute CI job.** Something in the ubuntu py3.13 run stalled for ~35
   minutes with all steps green. Unexplained. It will bite the moment CI is watched.
6. **`app_dist/` is a committed build artifact** (588 KB JS, 25 KB CSS, committed
   by hand). Every frontend change requires a manual `npm run build` and a commit of
   generated files — a permanent merge-conflict generator and a silent staleness
   trap (it bit the project once already).
7. **Three ops have zero test coverage by name**: `remove_media`, `remove_track`,
   `set_markers`. `remove_media` has no inverse test; it is a destructive op.
8. **A three-toolchain monorepo**: Python + Node (app) + Node (graphics sidecar) +
   Rust (Tauri). Any change touching the editor needs all of them installed.
9. **Local server auth is an `Origin`-vs-`Host` comparison** (`preview.py:584-588`)
   with a 1 MB body cap. That stops a normal cross-origin page, but **DNS rebinding**
   makes `Host` and `Origin` both attacker-controlled and the check passes. No
   token, no `Host` allowlist, no CSRF nonce.
10. **Heavy dependency declared as mandatory but imported lazily.** `faster-whisper`
    (which drags `ctranslate2`, `onnxruntime`, `tokenizers`, `huggingface_hub`) is a
    hard dependency in `pyproject.toml` but only imported inside
    `_model()` at `indexer.py:432`. So every install pays ~278 MB and a
    possible Windows/CUDA build headache for a feature they may never use.

**Missing (product-level)**

11. No proof on long, real footage. The agent loop has only been run on short
    synthetic fixtures. This is the load-bearing claim and it is untested.
12. No PyPI, no public repo, no demo video of a real edit, no documentation written
    for a stranger (all docs assume you have the checkout).
13. No Windows or Linux desktop app; the macOS app is unsigned.
14. No motion in the EDL: layout (`x/y/scale/opacity`) is static per clip. Animation
    lives only inside a Remotion component. OpenFilm gets motion for free.
15. Loudness is *measured* by `look` but cannot be *normalised* to a delivery target.
16. No export beyond MP4 + SRT (no GIF, stems, stills, or NLE timeline interchange).
17. `rein prune` does not exist: undoing an import leaves the copied file in
    `assets/` forever.
18. No op-log compaction; no incremental proxy rendering.

## 0.6 Assumptions

| # | Assumption | Status |
|---|---|---|
| A1 | One person is building this, part-time, with no budget | **Verified** (single author in git history; 30 commits/9 days; no CI minutes paid) |
| A2 | The repo being private is deliberate, not an accident | **Unverified** — needs an answer |
| A3 | There is no PyPI account or token yet | **Unverified** — `PUBLISH_TO_PYPI` unset and 404 suggest it, but a token could exist unused |
| A4 | No human other than the author has ever run `rein` | **Unverified** but strongly implied (0 stars/forks/issues, private repo) |
| A5 | The author is a student with limited time and money | **Stated by him in this session** |
| A6 | The long-footage claim is genuinely untested | **Verified** (design.md, harness.md gaps, and no long fixture anywhere in `tests/`) |
| A7 | OpenFilm is the main competitive reference and is ~5,000 stars / 28 contributors | **Verified** (GitHub API, 2026-11-06) |
| A8 | The architecture's invariants (frames, inverses, validation) are the actual differentiator | **Assumption** — plausible but never validated with a buyer |
| A9 | The author's goal is a product with users, not a portfolio piece | **Unverified** — this is the single most important open question |
| A10 | A solo dev cannot out-feature a 28-person MIT community | **Assumption**, well-supported by arithmetic |
| A11 | Video editing for spoken-word footage is a real, painful, paid problem | **Assumption** — the industry's existence supports it, but nothing here proves *this* product addresses it |
| A12 | The Whisper model download is acceptable friction | **Assumption** — 460 MB–3.8 GB is a large ask for a first run |
| A13 | ffmpeg on PATH is acceptable friction | **Assumption** — true for developers, false for podcasters |
| A14 | The Tauri app is worth maintaining | **Assumption** — it is 1 of 3 toolchains and has 0 users |
| A15 | `rein-video` as the PyPI name is not a problem | **Assumption** — command/package mismatch is a documented confusion |

## 0.7 Questions I cannot answer from the code

1. **Why is the repo private?** (Blocks everything downstream.)
2. Do you have, or can you get, a PyPI account with 2FA and a trusted publisher?
3. Do you have any real long footage — an hour of interview, a podcast, a lecture —
   that you are allowed to use and publish results about?
4. Have you ever talked to one person who edits interview or podcast footage?
   Not "would you use this" — *what do they currently do, and what does it cost them?*
5. How many hours per week can you actually give this for the next 6 months?
6. Do you want users and revenue, or a portfolio artifact and mastery? (A9 — decides
   which of Phase 3's directions is right.)
7. Is TokenHarbor's free tier the intended long-term model path, or a placeholder?
8. Are you willing to kill the Tauri app and the `graphics/` sidecar if they prove
   unsupportable for one person?

**I proceed on stated assumptions for all of these** and flag where an answer
would change the plan (Phase 5 and 8 say exactly where).

## 0.8 Key findings — Phase 0

- The codebase is **far more serious than its distribution**: 392 tests, zero TODOs,
  a protocol document, an artifact checker — and it is a private repo who has never
  been installed by anyone.
- The gap is not quality. The gap is **contact with reality**: no users, no public
  presence, no proof on the footage class the thesis targets.
- `look` (added today) closes the largest *engineering* hole — nothing read the
  artifact. It does not touch the largest *product* hole.
- The heavy `faster-whisper` dependency is optional in behaviour but mandatory in
  packaging; that is a one-line fix with outsized onboarding value.
- Velocity is extraordinary (41k lines in 9 days) and is itself a risk: 22 verbs and
  30 tools exist for an audience of zero.

**PHASE 0 COMPLETE**
Key findings: (1) 392 tests, zero TODOs, real architecture; (2) repo PRIVATE, PyPI
404, zero users — the product is invisible and uninstallable; (3) code is ahead of
release (v0.14 committed, untagged); (4) the thesis is unproven on the footage class
it targets; (5) three ops untested by name, one DNS-rebinding hole, `app_dist`
committed by hand, `faster-whisper` wrongly mandatory; (6) 15 assumptions, 8 open
questions, 2 blocking.

---

# PHASE 1 — Define success

Success must be defined differently depending on the answer to A9 (product vs
craft). I define **success as a product**, because that is the reading under which
the project can fail — and a plan that cannot fail cannot guide anything. The craft
reading is handled as Direction F in Phase 3 and as the kill-response in Phase 6.

## 1.1 Horizon 1 — one month (by 2026-12-06)

The month where rein becomes *real to strangers*. Nothing new in the engine.

| Metric | Target | Why this number |
|---|---|---|
| Repo visibility | Public, with README that installs in one command | Table stakes; without it every other metric is 0 |
| PyPI | `rein-video` published, `pip install rein-video` works on a clean machine | The README's own first line |
| Tagged release | v0.14.0 on PyPI with wheel, sdist, macOS app | Code and artifact agree again |
| Long-footage proof | **One ≥20-minute real recording**, indexed, agent-driven end to end, with a written failure report published in `docs/` | The thesis claim, on the footage class it targets |
| External installs | **10** people who are not you run `rein doctor` | 10 is reachable from one post; 1,000 is not |
| Conversations | **10** conversations with people who edit interview/podcast footage | The skill that is actually missing |
| Issues opened by others | ≥3 | Proves someone got past install |
| Demo asset | A 60-second screen recording of a real edit, in the README | OpenFilm's README has a 1:42 launch video; yours has none |

**Failure at this horizon:** repo still private, or no external install.

## 1.2 Horizon 2 — six months (by 2027-05-06)

The horizon where rein either has a niche or does not.

| Metric | Target |
|---|---|
| Weekly active users (people who run a `rein` command in a week) | **50** |
| People who have cut a real deliverable with it | **10**, of whom **3** are not developers |
| Repeat use | ≥5 users who came back in 3 consecutive weeks |
| Paying | **3** people paying *anything* (₹500 one-off counts) — or a waitlist of 25 for a paid tier |
| Long-footage reliability | Agent completes a 45-minute recording with **zero silently-lost edits** and <20% of edits needing reversal |
| Contributors | 2 outside contributors with merged PRs |
| Maintenance load | ≤6 h/week of your time on bugs (i.e. the project is not eating you) |
| Public writing | 4 posts: the long-footage proof, the op/inverse design, the protocol, what broke |

**Failure at this horizon:** 0 non-developer users, or maintenance >10 h/week.

## 1.3 Horizon 3 — two years (by 2028-11-06)

The horizon where the strategic bet is decided.

| Metric | Target |
|---|---|
| Position | The default **auditable cut engine**: the thing other tools and agents call to make a *validated, reversible* edit to a timeline |
| Users | 500+ monthly, or a handful of integrations whose combined users exceed that |
| Revenue | ₹1.5–5 lakh/year (modest, realistic for solo, pre-scale), or a full-time job / funded role that exists *because* of rein |
| Protocol adoption | ≥1 independent implementation or client of `docs/protocol.md` (a bridge, an editor, another agent runtime) |
| Durability | You can take a 3-week break and nothing breaks; the project runs without you |

## 1.4 What failure looks like

Concrete, in order of appearance:

1. **Silent failure (most likely).** Repo public, PyPI published, and then nothing:
   0 external installs, 0 issues, and you keep adding features. This is the failure
   mode you are closest to *right now* and it does not announce itself.
2. **Burnout failure.** 41k lines in 9 days is not sustainable; the "should I stop"
   question already surfaced on 2026-11-06. The project dies of exhaustion, not of
   competition.
3. **Maintenance failure.** Three toolchains, a committed build artifact, an unsigned
   app, and one person. A break of a month means two days of repair to ship anything.
4. **Competitive irrelevance.** OpenFilm (or Descript, or Adobe) ships "agent edits
   your timeline with undo" and the differentiator evaporates before it is proven.
5. **Complexity failure.** 22 verbs and 30 tools become a surface you cannot document
   or test, and quality erodes into the same dogfood-only state as everything else.

## 1.5 What would make me abandon it

Written now, so it cannot be negotiated later:

- **Kill criterion A (contact):** by 2027-02-06 (3 months), fewer than 5 people who
  are not you have completed a real edit with it, *after* it was public and
  installable. → The market was not there; convert to Direction F.
- **Kill criterion B (thesis):** the long-footage proof fails badly — e.g. the agent
  cannot complete a 20-minute recording without ≥40% of edits rejected or reversed,
  and two rounds of prompt/tool fixes do not move it. → The "model selects anchors"
  thesis is wrong at scale; either narrow scope hard or stop.
- **Kill criterion C (self):** you cannot sustain ≥4 h/week for 6 consecutive weeks,
  or the project makes you unhappy for 3 consecutive weeks. → Stop immediately and
  without guilt; the skills transfer.
- **Kill criterion D (maintenance):** >10 h/week of your time goes to keeping it
  working rather than improving it, for a month. → Cut the Tauri app and the graphics
  sidecar, keep the Python core.

Abandonment is not the same as deletion. Under every criterion, the repo stays
public as the portfolio artifact.

## 1.6 Key findings — Phase 1

- The right success metric for a month is **not capability, it is contact**: public,
  installable, 10 strangers, 10 conversations, one long-footage proof.
- The most likely failure is **silent success**: a good repo with no users. The plan
  must make that outcome *loud* (metrics that show it).
- Burnout is a named, top-5 risk, not a footnote. 41k lines in 9 days is a sprint,
  and the project is nowhere near done.
- Kill criteria must be written before the work, because after the work every
  criterion looks negotiable.

**PHASE 1 COMPLETE**
Key findings: (1) success = contact in 1 month, a niche in 6, a position in 2 years;
(2) the most likely failure is silent — a good repo with zero users; (3) four
written kill criteria, each with a date and a number; (4) abandonment ≠ deletion —
the repo survives as portfolio under every criterion.

---

# PHASE 2 — Current-state audit

Scored 1–10. A 10 means "I would not change anything"; a 5 means "works, will cost
you later". Evidence is from the code, not the docs.

| Area | Score | Evidence |
|---|---|---|
| **Architecture** | **8** | Clean module boundaries with a real spine: `models → resolver → validator → session → ops → render`. `session.py` is the honest centre (validate-before-write + flock + append-only log). `look.py` (696) is self-contained and pure where it matters. Deductions: `preview.py` is a **2,547-line** file mixing HTTP, workspace lifecycle, and ~2,300 lines of embedded HTML/JS/CSS; `timeline_tools.py` is 1,390 lines. Those two are where the architecture stops being modular. |
| **Code quality** | **8** | Zero TODO/FIXME in the tree. Docstrings explain *why* ("absolute, always: a decided path is compared against a process's own cwd"), not what. Stable issue codes as a public contract. Deductions: `preview.py`'s embedded JS is untestable by the Python suite; a 588 KB committed bundle is opaque; some functions in `cli.py` are long. |
| **Tech debt** | **7** | Low and, unusually, *named*: design.md admits undo-leaves-copied-assets, no log compaction, no incremental render, `app_dist` rebuild. Accruing fast though — 22 verbs/30 tools/13 routes per 169 files means surface is outgrowing tests. |
| **Security** | **6** | Good instincts: 1 MB body cap, `application/json` requirement, filename sanitisation via `Path(raw.replace("\\","/")).name` + regex + 120-char truncation, streamed multipart (a video is never held in memory), non-media parts read and discarded, refused files deleted again (no orphans). Binds `127.0.0.1`. **Deduction: the origin guard compares `Origin` netloc to the `Host` header** (`preview.py:584–588`) — classic **DNS-rebinding** bypass, no `Host` allowlist, no session token, no CSRF nonce. Also: `SECURITY.md` scopes out prompt injection inside the material being edited, which is honest but means the agent's threat model is "review it yourself". |
| **Scalability** | **6** | The timeline maths scale fine (frames are ints). Real limits: one decode pass per render with no incremental proxy; `ffmpeg` filtergraph grows one `overlay` per simultaneous layer; the index is per-project (`.rein/index.sqlite`) so shared media is re-indexed; annotation: single-user, single-process design — that is appropriate, not a flaw, unless it becomes a server. |
| **Performance** | **7** | A 49s test suite for a video harness is excellent (media is faked through `probe_fn`). Index target of <6 min/hour-of-video is **unmeasured**. Query budget (<50 ms) is gated. `look`'s 64×36 grey scan is a genuinely good idea. Deduction: one CI job took **36m23s** with all steps green — an unexplained stall nobody has investigated. |
| **Testing** | **8** | 392 tests / 7,594 lines; one file per module; `fake_probe` per file; errors asserted by stable code, not message. **Clean under `env -u TOKENHARBOR_API_KEY`** — CI-faithful. Deductions: **zero tests by name** for `remove_media`, `remove_track`, `set_markers` (a destructive op untested for inverse); the editor's TS has no tests; the long-footage path has no test at all; two tests depend on `say`/a model and skip. |
| **Deployment** | **3** | The weakest area by far. Repo **private**; PyPI **404**; `PUBLISH_TO_PYPI` unset so the publish job is skipped by design and has **never run**; trusted publishing configured in the workflow but the PyPI-side setup (per the workflow's own comment) was never done; macOS app unsigned (right-click-to-open); no Windows/Linux app; release requires a human to remember `bump-version.py`, build, tag, push. Version drift already exists (0.13.1 tag vs 0.14 code). |
| **Cost** | **9** | Almost free: no servers, no accounts, no telemetry, GitHub Actions free tier, local inference. Only external cost is the model call and Whisper compute. Genuinely one of the project's strengths. |

**Weighted read:** the engineering (architecture, quality, testing, cost) is 7.6–9.
Deployment is 3. The project is strong where it is easy to be strong alone and weak
exactly where it requires other people.

## 2.1 Top 10 risks, ranked likelihood × impact

L = likelihood (1–5), I = impact (1–5). Score = L×I.

| # | Risk | L | I | Score | Why |
|---|---|---|---|---|---|
| 1 | **Never reaches users** — stays private/unpublished, features keep landing, no contact | 5 | 5 | **25** | Current trajectory exactly. Silent failure mode. |
| 2 | **Thesis unproven on long footage** — agent fails on real hour-long audio, and the differentiator was never real | 4 | 5 | **20** | Only tested on synthetic short fixtures; the honest gap repeated in three docs. |
| 3 | **Burnout / abandonment** — solo, 9-day sprint, already asking "should I stop" | 4 | 5 | **20** | The question was asked on 2026-11-06. |
| 4 | **Solo vs 28 contributors** — OpenFilm ships motion, exports, Windows, marketing weekly | 5 | 3 | **15** | Feature parity is arithmetically lost; only a niche defends. |
| 5 | **Maintenance debt on 3 toolchains** — Python+Node+Remotion+Rust, committed `app_dist`, unsigned app | 4 | 3 | **12** | Every break-a-month costs days to re-enter. |
| 6 | **Onboarding friction kills conversion** — ffmpeg on PATH, 460 MB–3.8 GB model, 278 MB venv, package≠command name | 4 | 3 | **12** | A podcaster stops at step one. |
| 7 | **Surface outgrows tests** — 22 verbs/30 tools/13 routes, 3 ops untested, no TS tests | 3 | 4 | **12** | Quality erosion is gradual then sudden. |
| 8 | **Local-server security incident** — DNS rebinding bypass of the origin check | 2 | 4 | **8** | Low likelihood (requires target + attack), real damage (arbitrary project edit). |
| 9 | **`app_dist` staleness bug recurs** — the served editor does not match src | 3 | 2 | **6** | Already happened once; no CI guard. |
| 10 | **PyPI name/command confusion** — `rein-video` vs `rein` causes dead-end installs | 3 | 2 | **6** | Documented in code comments; still a user-facing trap. |

## 2.2 What the audit actually says

Three things, none flattering:

1. **You have been doing the work that can be done alone.** Architecture, tests,
   validators, protocol docs — all solo-compatible and all excellent. Deployment,
   users, and long-footage proof all require *other people or real material*, and
   all three are at zero. That is not coincidence; it is preference expressed as a
   backlog.
2. **The riskiest assumption is not in the code.** A1–A8 are verified. **A9 (is this
   a product or a craft project?) and A11 (is spoken-word editing painful and paid?)
   are unverified and they decide everything.**
3. **The strongest asset is under-exploited.** `session.py` + `ops.py` + the inverse
   discipline is genuinely rare — most agent tools cannot refuse or reverse an edit.
   It is currently locked inside a private repo behind a 22-verb CLI.

**PHASE 2 COMPLETE**
Key findings: (1) engineering scores 7.6–9, deployment scores **3** — exactly inverted
from where the project needs to win; (2) top three risks are never-reaching-users
(25), unproven thesis (20), burnout (20); (3) `preview.py` at 2,547 lines is the one
architectural weak point; (4) a real DNS-rebinding hole in the origin guard; (5) three
ops untested by name; (6) 22 verbs/30 tools for zero users.

---

# PHASE 3 — Generate possibilities (diverge)

Seven genuinely different directions. Each changes scope, audience, architecture,
or business model — not just features.

## A. The auditable cut engine for long spoken-word footage

**What it is:** rein narrows to one job — take an hour of talking (interview, podcast,
lecture, webinar, testimonial) and produce a tight cut, with every edit refused-if-wrong,
attributed, and reversible. Ships as CLI + MCP + a minimal editor. Position: *the cut
engine you can audit*, not *the AI editor that makes videos*.

**Why it fits the code:** the index (word/shot/silence/beat anchors), `cut_silences`,
`cut_fillers`, transcript ducking, `replace_clips`-as-one-undo, and the op log are all
built for exactly this. Nothing needs deleting; the editor and graphics lane become
optional.

**Needs:** PyPI + public repo (days); one real ≥20-minute recording and the discipline
to publish the failure numbers (1–2 weeks); a minimal editor that does not require
Tauri (already exists at `/app/`); 10 conversations with podcast/interview editors.

**Unlocks:** the only defensible position nobody occupies. OpenFilm's own spec says
timing-that-follows-sound is "data, not API" — they have explicitly ceded the index.
Descript has the category but not the auditability or the agent-addressable anchors.
Every long-form creator is a candidate, and the value is measurable (minutes saved
per episode).

**Costs:** small market per user (one user ≠ one company); the demo requires real
footage you must obtain; the "boring" positioning attracts less attention than
OpenFilm's pretty launch videos.

## B. Agent-native NLE (fight OpenFilm on its own ground)

**What it is:** become a full editor — motion in the EDL, keyframes, blend modes,
masks, unlimited tracks, exports to FCP/Premiere/Resolve, GIF/stems/stills, Windows
+ Linux, `npx`-style onboarding.

**Needs:** 6–12 months solo; a second developer; a designer; a marketing engine.

**Unlocks:** a bigger TAM; the "obvious" product.

**Costs:** you lose by arithmetic — 1 person vs 28 contributors with a head start of
5,000 stars, a spec, and weekly releases. Every week you spend on parity is a week
OpenFilm spends widening the gap. **This is the direction that feels most like
progress and is most certainly a loss.**

## C. The MCP/agent substrate — "the reversible edit layer for video agents"

**What it is:** rein stops being an app and becomes a *library + MCP server* other
agents call. No editor, no app. `pip install rein-core` gives any coding agent a
validated, reversible timeline over video: `rein mcp` already does this. Audience:
developers building video agents (there were 28 contributors on OpenFilm — those
people exist), and tool vendors who need an edit primitive.

**Why it fits:** `mcp_server.py`, `timeline_tools.py` (30 tools), `docs/protocol.md`,
and the inverse discipline are *already* the product. Almost nothing to build; almost
everything to publish.

**Needs:** a crisp public API + versioning promise; PyPI (twice: core + CLI); docs
written for a developer who has never seen the repo; one reference integration
(e.g. a Claude Code / Codex skill like OpenFilm's `npx skills add`); responsiveness
to issues.

**Unlocks:** fastest path to "other people depend on this"; a niche that does not
require you to be a media company; a natural bridge to Direction D (someone builds
the vertical app *on* rein).

**Costs:** developers do not pay much and expect stability; you become a maintainer
of other people's products; no end-user story, so no revenue without someone else
building the app; the MCP ecosystem could consolidate around a different primitive.

## D. Vertical pipeline product (one job, one customer type, productized)

**What it is:** pick one vertical and ship the *outcome*, not the tool. Candidates
visible from India and from the code: (a) podcast → 5 vertical clips with captions;
(b) clinic/coaching testimonial videos from raw phone footage; (c) lecture recording
→ chaptered course video; (d) wedding/documentary rough cut from hours of footage.
Deliver as a paid service first (you run rein, they get files), then productize.

**Why it fits:** `cut_silences`, `cut_fillers`, `captions`, ducking and vertical
canvas are exactly these workflows. Zero new engine work. It also generates the
long-footage proof *as a by-product* of paid work, and hours of real messy audio
you could never afford to create.

**Needs:** the willingness to sell; 1–2 pilot customers; a repeatable runbook;
tolerance for delivering files by hand at first.

**Unlocks:** revenue before product-market fit; real footage; the sharpest possible
answer to "does anyone want this?".

**Costs:** it is a services business, which does not scale and is not what you have
been building; it can eat all your engineering time; you must talk to customers,
which is the exact skill you have been avoiding.

## E. Open protocol + reference implementation (standards play)

**What it is:** publish `docs/protocol.md` as *the* format for agent-editable video
timelines, keep rein as the reference implementation, invite implementations.
Position alongside OpenFilm's `SPEC.md` but for *edits*, not *frames*.

**Needs:** a versioned spec, conformance tests, a second implementation you did not
write (hardest part), governance patience, years.

**Unlocks:** enormous leverage if it lands — the moat becomes the standard, and
competitors implement you.

**Costs:** standards are won by adoption, not by writing the document. Nobody adopts
a format from an unlaunched private repo. Requires Direction A or C to succeed first,
so it is **not a starting move; it is a consequence.**

## F. Craft artifact / mastery project (deliberately not a product)

**What it is:** declare rein a portfolio and learning artifact. Stop chasing users.
Keep building what interests you: keyframes, determinism proofs, formal invariants,
benchmarks. Publish it, write deep posts, use it in job applications. Success =
mastery + employability + satisfaction, not installs.

**Needs:** nothing you do not have. It is the lowest-cost direction and it can start
today.

**Unlocks:** immediate relief from the "nobody uses it" pressure; a genuinely
impressive portfolio piece (392 tests, op/inverse design, a published protocol);
strong signal for jobs, research, or a funded role; and it keeps the door open — a
craft project can become a product later, but a failed product rarely becomes a
beloved artifact.

**Costs:** no revenue, no users, no strategic position. If A9's true answer is
"product", this direction is a decision to not try.

## G. Content/education play (sell the knowledge, not the tool)

**What it is:** you built an LLM video-editing harness with an invertible op log in
9 days as a solo student. That story is more valuable, sooner, than the tool. Write/
record: "how to design an agent that cannot silently corrupt a timeline", "validation
before write", "anchors vs timestamps", "what I learned shipping 392 tests". Charge
for depth (course/workshop/consulting), monetize attention not software.

**Needs:** writing/recording consistency, a distribution channel, nerve.

**Unlocks:** income that does not require product-market fit; distribution that
later feeds A/C/D; positioning as a person who knows this problem.

**Costs:** does not compound into software equity; requires the same audience-
building muscle; can feel like giving away the moat (it isn't — the code is MIT).

## 3.1 What the divergence shows

- **A, C, D share one engine** and differ in audience and packaging. They are
  mutually reinforcing: A creates the proof, C creates dependency, D creates revenue.
- **B is the only direction that is clearly wrong** and it is also the one that feels
  most like productive engineering.
- **E cannot start**, it can only arrive.
- **F and G are the honest answers if A9 = craft**, and G can run *parallel* to A at
  almost no cost.

**PHASE 3 COMPLETE**
Key findings: (1) seven distinct directions, not variations; (2) A/C/D are one engine
with three audiences and reinforce each other; (3) B (feature parity) is arithmetically
lost and psychologically attractive; (4) E is a consequence, not a move; (5) F and G
are the correct answers if the real goal is mastery or income-from-knowledge.

---

# PHASE 4 — Stress-test (attack my own ideas)

Pre-mortems. "It is November 2027 and this failed. Why?" Seven or more reasons each,
then the shared structural risks.

## 4.1 Direction A pre-mortem (auditable cut engine, long spoken word)

1. **You never published it**, so "the engine" never left your laptop; the pre-mortem
   is really "nothing happened", which is what happened.
2. **Long footage broke the thesis.** Whisper word timings drifted ~50 ms and worse on
   accented real speech; the agent picked word addresses that resolved to the wrong
   frame; accepted edits looked wrong to a human, so "validated" meant "internally
   consistent", not "good".
3. **The market was not looking for auditability.** Podcasters want a fast cut and a
   good-looking clip, not a reversible op log. You built the thing an engineer admires
   and a creator shrugs at.
4. **Descript/Premiere/Adobe shipped text-based editing for free** and the niche
   evaporated into table stakes.
5. **You could not get real footage.** NDA'd client material, or your own audio is
   synthetic-sounding, so the demo never convinced anyone.
6. **Onboarding friction**: a podcaster will not install ffmpeg, wait for 460 MB of
   Whisper, and learn a CLI. You refused to build a one-click path because "the engine
   is the product".
7. **Support burden ate the work.** Every user had a codec, a framerate, a corrupt
   file. At 20 users you were a full-time helpdesk with no revenue.
8. **A one-person niche product with ₹0 revenue could not justify the hours** against
   coursework, and it quietly stopped being updated; the niche was real but you were
   not the one to serve it alone.

**Hidden dependencies:** real footage (you do not have it), a *published* repo (not
done), PyPI (not done), and a customer conversation (never had one).
**Bottleneck:** you. **Single point of failure:** your motivation.
**Structural:** the value is per-user-narrow, so each user is a separate sales effort —
the opposite of a compounding product.

## 4.2 Direction B pre-mortem (fight OpenFilm on features)

1. **OpenFilm shipped 40 releases while you shipped 3**, and each of yours was caught
   up within a week.
2. **You never matched motion**, because their browser-native model makes it a
   feature of the medium while yours makes it a feature of the schema.
3. **You burned three months on Windows + Linux packaging** and shipped nothing
   user-visible.
4. **You added an Nth composition to the Remotion sidecar** and discovered you had
   become a UI engineer for a lane nobody used.
5. **Contributors did not arrive** because there was no spec for them to implement
   against (until today, and by then it was too late), and the codebase was one
   person's idiom.
6. **You ran out of runway** — no revenue, no audience, and the competitor was free.
7. **The tool was "just as good" and therefore worthless**: parity products with zero
   distribution do not get adopted.
8. **You hated it** — you were maintaining a worse clone of someone else's vision.

**Hidden dependency:** a community you do not have and a marketing engine you cannot
fund. **Bottleneck:** human throughput. **SPOF:** the feature race itself.

## 4.3 Direction C pre-mortem (MCP substrate for video agents)

1. **Nobody built on it** because a library needs docs, examples, and *trust*, and you
   shipped a repo, a spec and a 22-verb CLI instead.
2. **The MCP ecosystem standardized on something else** (or on file-based tools), and
   rein's server was one of thousands.
3. **You broke your own API** in a refactor and the two developers who adopted it left.
   Versioning discipline was a promise, not a process.
4. **The hard part was not the protocol** — it was media handling, and every integrator
   hit a different codec bug and blamed your library.
5. **No revenue model**: developers would not pay, and the companies that would wanted
   an SLA and a support contract one person cannot give.
6. **`faster-whisper` made installs fragile** on Windows, and half your issue tracker
   became CUDA/DLL problems.
7. **You spent a year being a maintainer of a free dependency** — the classic open-source
   burnout path, with 3 users and no exit.
8. **Nobody wanted a *timeline* primitive.** Agents that make video wanted frames
   (OpenFilm's bet) and agents that edit real footage wanted native NLE plugins.

**Hidden dependency:** an ecosystem decision you do not control. **SPOF:** upstream
protocol churn. **Bottleneck:** support capacity.

## 4.4 Direction D pre-mortem (vertical pipeline product/service)

1. **You never sold anything** because selling requires rejection tolerance, and you
   chose instead to "improve the pipeline" for a customer you had not signed.
2. **The first client's footage was a mess** — noisy rooms, multiple speakers, no
   transcript-quality audio — and rein's index quality collapsed; you delivered by
   hand and learned the engine was not the bottleneck.
3. **You underpriced** (₹2,000 for a cut that took 6 hours), so more clients meant more
   loss.
4. **The work was not repeatable**: every client wanted something different, so no
   product emerged, just a low-margin freelance career.
5. **Your education suffered** — client deadlines do not move for exams.
6. **A competitor (a freelancer on Fiverr) did it for ₹800** with Premiere and no AI,
   and the customer could not tell the difference.
7. **You resented it**: the thing you loved became a job you did not choose.
8. **No leverage**: revenue existed but the asset did not compound.

**Hidden dependency:** sales skill + real footage + delivery reliability.
**SPOF:** your calendar. **Bottleneck:** you, in the loop.

## 4.5 Direction E pre-mortem (standards play)

1. **The spec was read by 40 people and implemented by none** — no second implementation,
   no standard, just a document.
2. **OpenFilm's SPEC.md already occupied the mindshare** and had a reference host.
3. **Your spec described a *different primitive*** (ops/inverses vs frames-as-functions)
   so implementers had nothing to interoperate with.
4. **You had no adoption mechanism**: no conformance suite, no brand, no governance.
5. **You spent weeks polishing a document** instead of shipping software, the classic
   standards trap for a solo dev.
6. **The audience that would implement it (video tool vendors) never heard of you.**
7. **By the time anyone cared, the code had drifted** from the spec, so the spec was a lie.

**Hidden dependency:** pre-existing adoption (i.e., A, C or D succeeded first).
**SPOF:** credibility. **This is why E is a consequence, not a move.**

## 4.6 Direction F pre-mortem (craft artifact)

1. **Nothing failed** — which is the risk: no user, no revenue, no external validation,
   and a quiet sense of "I built a thing nobody wanted".
2. **You kept adding features anyway**, so it was never really a craft project; the
   ambiguous goal meant neither mastery nor product, and the worst of both.
3. **The portfolio value decayed**: a 2026 repo with no users is a weaker signal than a
   smaller repo with 10 users.
4. **You got bored** after the interesting problems (inverses, determinism) and the
   remainder (packaging, UI) felt like chores with no reward.
5. **You never wrote it up**, so it stayed invisible to the people who would have been
   impressed — no blog post, no talk, no case study.
6. **You stopped anyway** at the first dip, and it was labelled "craft" after the fact to
   make stopping feel intentional.
7. **Mission creep back into product**: you kept half-promising "this will be a tool",
   so you carried product guilt without product upside.

**Hidden dependency:** discipline to *publish* the artifact. **SPOF:** honesty with
yourself about which game you are playing.

## 4.7 Direction G pre-mortem (content/education)

1. **You produced one post and stopped** when it did not go viral.
2. **You had no distribution** — no audience, no channel, no email list — so "publishing"
   meant posting into the void.
3. **You taught a design you had not proven** and the first knowledgeable reader
   dismantled it publicly.
4. **The content was about the code, not about the reader's problem**, so nobody read it.
5. **You monetized too early** with a paid workshop for 3 people, and the effort per
   rupee was terrible.
6. **You enjoyed writing about it more than building it**, and the project quietly became
   a topic rather than an artefact.
7. **You kept it separate from the repo**, so neither compounded.

**Hidden dependency:** a channel. **SPOF:** consistency. **Mitigation:** G is cheap and
can be *attached* to A or F, so it does not need to stand alone.

## 4.8 Cross-cutting risks (apply to every direction)

1. **You have never spoken to a user.** Every direction above assumes something about
   a person you have not met. This is the top single risk in the whole plan.
2. **Distribution is a skill you have not practised once.** 2026-11-06 was the first
   time "should I stop" appeared; it will not be the last unless distribution starts.
3. **Three toolchains + 20.7k LOC + 392 tests** is a lot to carry alone. Any direction
   that does not *shrink* the surface adds to this.
4. **Whisper/model/ffmpeg friction** sits in front of every single user in every direction.
5. **Competition moves weekly.** Anything you take 3 months to build will be judged
   against a tool you did not have when you started.
6. **Burnout is already present** — the question was asked before Phase 0 of this
   document.
7. **Money:** ₹0 revenue means every hour must be justified by something other than
   money — learning, users, or joy. Any plan that ignores this is fiction.

**PHASE 4 COMPLETE**
Key findings: (1) 56 named failure reasons, and the most repeated cause across
directions is *not shipping/not talking to anyone*, not technical failure; (2) B fails
structurally, E cannot start, F and G fail only if you stop publishing; (3) A fails on
market-shape and real material; C fails on support load and ecosystem dependence; D
fails on pricing and your calendar; (4) the same two risks — no user contact, no
distribution skill — threaten all seven.

---

# PHASE 5 — Compare and choose (converge)

## 5.1 Comparison matrix

Weights reflect the stated constraints: solo student, limited hours, some budget,
avoid burnout, want the project to matter. Scores 1–10.

| Direction | Impact on the thesis | Effort (10 = cheapest) | Risk (10 = safest) | Time-to-first-value | Learning value | Cost (10 = free) | Long-term upside | **Weighted** |
|---|---|---|---|---|---|---|---|---|
| **A — auditable cut engine (long spoken word)** | 10 | 7 | 6 | 8 | 8 | 9 | 7 | **7.9** |
| **C — MCP/agent substrate** | 8 | 9 | 6 | 9 | 9 | 10 | 6 | **8.0** |
| **D — vertical pipeline product** | 6 | 5 | 6 | 5 | 6 | 8 | 8 | **6.2** |
| **B — agent-native NLE (parity)** | 3 | 1 | 2 | 3 | 5 | 6 | 3 | **3.1** |
| **E — standards play** | 7 | 3 | 3 | 2 | 7 | 9 | 10 | **5.4** |
| **F — craft artifact** | 5 | 10 | 10 | 10 | 7 | 10 | 4 | **7.6** |
| **G — content/education** | 4 | 8 | 8 | 7 | 7 | 9 | 5 | **6.8** |

(Weighted with: impact ×3, effort ×2, risk ×2, time-to-value ×2, learning ×1,
cost ×1, upside ×2, normalised to 10.)

## 5.2 The choice

**Primary: A + C as one motion — "the auditable cut engine for long spoken-word
footage, exposed as a library/MCP server that any agent can call."**

They are not competing; they are the same engine packaged for two audiences, and
together they cover the two things a solo dev can actually win:

- **A gives the proof and the story** (a real hour of footage, cut, with honest
  numbers). Without it, C has nothing to demonstrate and F has nothing to show.
- **C gives the distribution that does not require marketing** — developers find
  libraries through specs, docs, and MCP directories, not launch videos. It also
  produces the *external dependency* that makes a project feel alive without you
  building an audience first.

Concretely: **one engine, two doors** — `pip install rein-video` for the CLI user, and
`rein mcp` documented as *the reversible-edit layer for video agents* for the developer.
Same code, same tests, no divergence.

**Fallback: F + G — declare it craft, publish the artifact, write the case study.**

If kill criterion A fires (fewer than 5 external real edits in 3 months), the fallback
is already half-built: the repo is public, the tests pass, the protocol is documented,
and the long-footage report exists. That is a portfolio piece plus 4 publishable posts.
F is the **lowest-regret** direction in the matrix (7.6 with the highest safety scores),
which is exactly what a fallback should be.

**Explicitly rejected: B** (3.1 — arithmetically lost, and it feels productive, which
makes it dangerous) and **E as a starting move** (5.4 — it is what A/C *earn*, not what
they start with).

## 5.3 Why not D, despite it being the only revenue path

D scores low on effort and time-to-first-value because it requires sales, and the
matrix weights what you can do *this month*. But D should not be discarded — it is the
**monetisation arm of A**, deferred: once the long-footage proof exists, the first
"customer" is the person whose footage you proved it on. That converts A's proof into
D's revenue with no new skill acquisition beyond one conversation.

## 5.4 What evidence would change my mind

| Evidence | Would change the plan to |
|---|---|
| 10 podcast/interview editors say "we do not care about undo or auditability, we want speed and pretty clips" | Drop A's positioning; pivot to D (deliver outcomes) or B (if you accept parity) |
| The long-footage proof fails badly (≥40% of edits reversed, two rounds of fixes do not help) | Narrow to C only (a library for *short*, controllable material) or F |
| A developer integrates rein and asks to pay for support within 6 weeks | Move C to primary; treat A as documentation |
| 20 external installs in month 1 with 0 issues | Push A harder; add a hosted tier faster than planned |
| Answer to A9 is "craft/portfolio, not product" | Switch to F+G immediately; keep A as the repo's story |
| You cannot sustain 4 h/week for 3 weeks | F immediately, with no guilt — and revisit in 3 months |
| Someone ships "agent edits with reversible op log" first | Compete on the index (long spoken word) only, or fold into C |

## 5.5 The uncomfortable note

A and C both require **publication and one conversation** — the two things absent from
nine days of excellent engineering. The matrix does not reward the code you already
wrote; it rewards the two cheap, frightening actions you have not taken. That is the
whole strategy in one sentence.

**PHASE 5 COMPLETE**
Key findings: (1) primary = A+C, one engine with two doors (CLI user + developer/MCP);
(2) fallback = F+G, the lowest-regret option and already half-built; (3) B is rejected
by arithmetic, E is a consequence not a move; (4) D is deferred, not discarded — it is
A's monetisation arm; (5) every direction is gated on public + installable + one real
conversation.

---

# PHASE 6 — Best-case, expected-case, worst-case

## 6.1 Best case (probability: ~15%)

You publish, and within a month 10 strangers install it. One of them is a podcast
editor with 60 hours of backlog who asks a real question in an issue. You cut their
first episode with rein and publish the numbers: *47 minutes in, 31 minutes out, 214
edits, 6 reversed, 0 silently lost.* That post is the first honest long-form benchmark
in the agent-video space and it travels — Hacker News, r/podcasting, a Descript
employee subtweets it.

Because the repo is public with a protocol and an MCP server, two developers build on
it: one a WordPress-plugin-style front end, one a Discord bot that clips podcasts. You
are now the primitive, not the app. By month 6, 50 weekly users, 3 paying for
"cut my episode" (D arrives for free), 2 outside contributors, and the maintenance
load is 4 h/week because the surface *shrank* (you cut the Tauri app and the graphics
sidecar in month 2).

By year 2: `docs/protocol.md` has an independent implementation; you speak about
verifiable agent edits at a meetup; revenue is modest but real; and the thing you have
is not a better OpenFilm, it is the *audit layer* for a whole class of agent tools.

**What must go right, and how to make it more likely:**

1. Publish in week 1 — not after "one more feature". *Make it: the first action.*
2. The long-footage proof must be honest, including failures. *Make it: publish the
   numbers even if ugly; ugly-but-measured beats pretty-but-unmeasured.*
3. One real user's problem must shape the roadmap. *Make it: 10 conversations, and let
   one of them set the next milestone.*
4. Friction must die. *Make it: PyPI + `faster-whisper` optional + a demo that needs no
   ffmpeg install instruction beyond one line.*
5. You must not compete on breadth. *Make it: a written "we will not build" list.*

## 6.2 Expected case (probability: ~50%)

The repo goes public. PyPI works. You post once; it gets 40 upvotes and 6 installs, of
which 2 file issues. You do the long-footage proof on your own recording of a friend's
podcast; the numbers are mediocre (38% of edits reversed) and you spend three weeks on
prompt/tool fixes to get to 15%. You publish both. Nobody virals.

By month 6: ~12 weekly users, 0 paying, 1 outside contributor, and you have learned
that spoken-word creators mostly want *clips*, not *cuts* — which changes A's
positioning toward D. Maintenance is 5 h/week. You have not burned out because the
plan forbade feature work until numbers existed.

By year 2: a respected small tool with a few hundred users, no revenue, and one person
maintaining it. You can point to it in a job interview and it counts. It did not become
a company. **This is a success, and it must be named as one now, or the outcome will
feel like failure later.**

## 6.3 Worst case (probability: ~35%)

The repo stays private "until it's ready". Three more features ship. `look` and
`manual` are never released. The 36-minute CI job is never explained. You ask "should I
stop" again in March, and this time the answer is yes, and the archive is a private
repo with 400 tests that nobody ever saw. Nothing is technically broken; nothing
happened at all.

**Early warning signs (each is a signal, not a feeling):**

| Sign | Threshold | Exact response |
|---|---|---|
| Days since a public commit | 0 (repo private) | Make public **today**; no exceptions |
| Consecutive commits that are not release/distribution work | ≥5 | Stop merging features; next 3 commits are packaging/docs/proof |
| Weeks with 0 external users/installs | ≥4 after publishing | Post where the users are (3 podcasts, 2 subreddits, 1 Discord); hold all code work for 1 week |
| Weeks with 0 conversations with a target user | ≥3 after publishing | Book 3 calls this week; if none possible, post a "help me understand your workflow" thread |
| Your own logged hours | <4 h/week for 2 weeks | Invoke kill criterion C; switch to F, announce nothing |
| Hours/week on bugs | >10 for 3 weeks | Cut Tauri + graphics sidecar (a written, reversible scope cut) |
| Feeling dread before opening the repo | 3 consecutive days | Stop feature work; do only distribution for 1 week; if it persists, invoke C |

**The response plan, in order:** (1) publish if private; (2) stop features; (3) ship
the long-footage proof; (4) talk to 3 people; (5) if all four fail, invoke kill
criterion and convert to F — with the repo left public and the write-up shipped.

## 6.4 Key findings — Phase 6

- Best ~15%, expected ~50%, worst ~35%. **The worst case is not an explosion; it is
  silence**, and it is nearly the current trajectory.
- The expected case is *good* — a respected niche tool with a few hundred users — but
  only if "expected" is defined as success **now**, before the outcome arrives.
- The warning signs are measurable and each has a dated response; the plan is
  therefore falsifiable in practice, not just on paper.

**PHASE 6 COMPLETE**
Key findings: (1) best 15% / expected 50% / worst 35%; (2) worst case = permanent
silence, which is close to today's path; (3) expected case is a legitimate success and
must be defined that way now; (4) seven warning signs with thresholds and scripted
responses.

---

# PHASE 7 — Roadmap

Ordered by dependency. Effort assumes ~8–10 h/week.

## M0 — Publish (in front of everything else)

**Deliverables:** repo public; PyPI publish working (trusted publisher or token);
`bump-version.py 0.14.0`; tag `v0.14.0`; release carries wheel, sdist, macOS app;
`pip install rein-video` verified in a **fresh** venv on a machine that is not the
checkout; README's first command actually works; one 60-second screen recording.

**Acceptance:** a stranger's first command works; a public URL exists; `rein --version`
says 0.14.0 from the wheel.

**Risks:** PyPI name is `rein-video` not `rein` (confusion); trusted publisher setup
mismatch; macOS signing.
**Effort:** 6–10 h. **Cut if short on time:** the macOS app (ship the wheel first;
the app is a convenience, not the product).

## M1 — The long-footage proof

**Deliverables:** one real ≥20-minute recording (yours, a friend's, a public lecture
with permission); `rein index`; agent-driven cut end to end; `rein look` on the
render; `docs/long-footage.md` with the honest numbers — index time, transcript
accuracy spot-checks, edits proposed / accepted / rejected / reversed, wall-clock
saved vs manual, and every failure named.

**Acceptance:** the doc exists with real numbers, including failures; the rendered cut
is watchable; `look --file` reports no errors.

**Risks:** no legal/relevant footage; Whisper quality on accented speech; agent
thrashing; **this is the riskiest milestone and it is also the most valuable.**
**Effort:** 12–20 h. **Cut if short:** do 10 minutes instead of 60 — but do not skip
the doc.

## M2 — Friction removal (the conversion milestone)

**Deliverables:** `faster-whisper` moved to an **optional extra**
(`pip install "rein-video[index]"`), so base install is `pydantic`+`pillow`+`numpy`;
`rein doctor` explains the missing extra with one copy-paste line; a `rein quickstart`
(or `rein demo --open`) that needs no prior knowledge; the four most likely first-run
errors each get a dedicated hint.

**Acceptance:** a fresh install in a container without ffmpeg fails with an actionable
sentence, not a traceback; base wheel install size drops materially.

**Risks:** extras complicate docs; import-time errors if the split is wrong.
**Effort:** 6–10 h. **Cut if short:** keep whisper hard-required but fix the first-run
hints.

## M3 — C's door: the developer story

**Deliverables:** `docs/agents.md` — "use rein as the reversible-edit layer from your
own agent" with a **working copy-paste example** (MCP config + a 20-line Python
example using the library API, which currently does not exist as a public API — expose
`EditSession`/`resolve`/`look` as documented entry points); a versioned compatibility
promise (0.x = pinned); an issue template that asks for `rein doctor` output.

**Acceptance:** an external developer can open a project, make one edit, undo it, and
render — from the doc alone — without reading source.

**Risks:** premature API commitment; the public surface is currently the CLI, not a
library.
**Effort:** 10–16 h. **Cut if short:** ship the MCP doc only (it is already 90% true).

## M4 — Conversations → first paying cut

**Deliverables:** 10 conversations with people who edit talking footage; 1 pilot cut
delivered (free or ₹500); the pilot's footage becomes the *second* long-footage proof;
the pipeline documented as a runbook; a price for episode 2.

**Acceptance:** one person who is not you has received a file from rein and asked for
another.
**Risks:** rejection; scope creep; venue/NDA limits. **Effort:** 15–25 h (mostly
talking). **Cut if short:** 3 conversations, 1 pilot.

## M5 — Shrink the surface (burnout insurance, deliberately after M4)

**Deliverables:** decide the fate of the Tauri app and the graphics sidecar on
evidence (users who use them, or not); if unused, move them to an `extras/` or a
separate branch and delete them from the main path; delete the committed `app_dist` in
favour of building it in CI (or accept the trade-off with a CI staleness check);
close the three untested ops (`remove_media`, `remove_track`, `set_markers`) with
tests; fix the DNS-rebinding hole with a `Host` allowlist + a per-session token.

**Acceptance:** fewer toolchains to build; test gap closed; security finding closed;
CI explains the 36-minute stall or it is fixed.
**Effort:** 12–20 h. **Cut if short:** do only the security fix and the three tests.

## M6 — Publish the writing (G attached to everything)

**Deliverables:** 2 posts — (a) "the edit that cannot be silently lost: validated ops
with exact inverses", (b) "what cutting a 47-minute interview with an agent actually
did". Cross-post to the repo's `docs/`.

**Acceptance:** published, with a link in the README.
**Effort:** 8–12 h. **Cut if short:** one post.

## 7.1 The MVP that delivers real value

**M0 + M1 alone.** Public, installable, and *one honest demonstrated cut of a real
long recording*. That is a product statement: it says the thesis is true (or shows
exactly how it is false) with evidence, and it can be shown to a stranger in one link.

Everything else — friction, developer docs, pilots, surface shrinking — amplifies an
MVP that exists. Nothing amplifies an MVP that does not.

**Ship order: M0 → M1 → M2 → M4 → M3 → M5 → M6.** Note M4 before M3: revenue and real
material beat developer docs, and M3 is mostly writing that improves anyway once a
real integrator exists.

## 7.2 Total effort

M0–M6 ≈ **70–110 h**, i.e. **8–13 weeks at 8–10 h/week**. Phase 1's one-month horizon
is therefore M0+M1 (+M2 if the weeks are good), which is honest only if feature work
stops entirely.

**PHASE 7 COMPLETE**
Key findings: (1) seven milestones, 70–110 h, 8–13 weeks; (2) MVP = public + one
honest long-footage cut; (3) friction removal (M2) is the highest-leverage engineering
left, and it is a dependency change, not a feature; (4) M4 (a real pilot) precedes M3
(docs) because reality beats documentation; (5) M5 is burnout insurance and includes
the security fix; (6) the one-month horizon is only achievable if 100% of feature work
stops.

---

# PHASE 8 — Second-opinion pass

## 8.1 Pass 1 — reviewer who wants this plan to fail

- **"The whole plan is 'publish', dressed as strategy."** Fair. Publication is the
  cheap part; the plan's real claim is that *proof* (M1) is the differentiator. But I
  should admit: if M1's numbers are bad, M0 gains nothing. The plan's centre of gravity
  should be M1, with M0 as its prerequisite — I have it inverted in the ordering
  language ("in front of everything else"). **Fix:** state that M0 is a prerequisite
  *and* that M1 is the actual strategic move; if forced to choose hours, M1 wins.
- **"70–110 h is not an estimate, it is a wish."** The project's own history: 41k
  lines in 9 days. But distribution work has *no* precedent in this history — zero
  posts, zero conversations, ever. There is no data to estimate from. **Fix:** treat
  M4 (conversations) as the least-estimable item and cap it at "3 conversations" as the
  minimum viable version, rather than pretending 10 are plannable.
- **"You claim A+C are one engine, but C needs a public library API that does not
  exist."** Correct and previously glossed. `EditSession`, `resolve`, `look` are module
  internals; the public surface is the CLI and MCP. **Fix:** M3 must include a small,
  *documented* Python API, and its effort estimate raised; or C is reframed as
  "MCP-only" with no library promise, which is honest today.
- **"The kill criteria are unreachable."** Criterion A requires 5 external real edits
  *after* publishing — but if publishing happens in week 1, that is reachable. Fine.
  Criterion B's "two rounds of prompt/tool fixes" is vague. **Fix:** define as "two
  documented fix cycles of ≤1 week each, with the reversal rate measured before and
  after".
- **"The expected case silently accepts no revenue."** Yes, and it calls that success.
  That is defensible only if A9 = craft. If he wants a business, expected case ≠
  success. **Fix:** make the A9 answer an explicit gate before M4 (conversations are
  pointless if he has already decided he does not want customers).
- **"M5 (shrink surface) comes last, so burnout wins the race."** Real. The Tauri app
  and graphics sidecar are the *maintenance* risk, and they sit at M5. **Fix:** pull
  the *decision* on them into M0 (a one-hour audit: does anything you plan to do in the
  next 3 months need them?), and keep the *deletion* in M5.
- **"You never addressed the 36-minute CI stall."** True — I put it in M5 as a bullet.
  It could be a test that downloads a model, which would also mean CI is non-hermetic
  and the green ticks mean less. **Fix:** promote to M2, because it undermines the
  central claim of 392 tests.
- **"The plan assumes the author will do the uncomfortable things."** Yes. Every
  direction's pre-mortem says so. A plan cannot fix that; it can only make avoidance
  visible. **Fix:** add the warning-sign table (Phase 6) to the README-adjacent notes,
  and a single weekly check-in line the author can grep for.
- **"OpenFilm is treated as a fixed target."** It shipped 40+ releases in 33 days. By
  the time M1 lands they will have long-footage features too. **Fix:** state that A's
  moat is *auditability + index*, not *long footage alone*, and that the defense is
  protocol + primitives, not the demo.

## 8.2 Pass 1 fixes applied

1. Reorder the narrative: M0 is prerequisite, **M1 is the strategic move**.
2. M3 either ships a real public Python API (effort up) or is reframed as MCP-only.
3. Kill criterion B gets a measurable form (two ≤1-week fix cycles, reversal rate
   before/after).
4. **New gate:** answer A9 (product vs craft) before M4, in writing.
5. Pull the Tauri/sidecar *decision* into M0; keep deletion in M5.
6. Promote the CI-stall investigation into M2.
7. C's framing changes from "library" to "MCP-first, library later" unless M3's API
   work is done.

## 8.3 Pass 2 — reviewer again, on the fixed plan

- **"You fixed the ordering but the plan is still 7 milestones. He will not do 7."**
  Correct. **Fix:** declare a **single-milestone plan** for the first 2 weeks: M0+M1
  only, and forbid reading the rest until they are done. The rest is context, not a
  backlog he is obliged to run.
- **"The plan never says what to DELETE."** It has a "will not build" reference but no
  list. **Fix:** write the list explicitly in Phase 9.
- **"You are still assuming A+C beats D, but D is the only thing that produces
  money."** Slight tension: I deferred D to M4 inside A. That is right, but I should
  be blunt that **A without D earns nothing and C earns nothing at all** — the only
  currency in the first 6 months is users, proof, and reputation. If money is the
  goal, D must move earlier than M4.
- **"The expected case's 'few hundred users by year 2' for a tool with 0 marketing and
  no moat might be optimistic."** Yes. **Fix:** restate expected case as "a few dozen
  to a few hundred users, most from one or two communities" and mark the upper number
  as upside, not expectation.
- **"Honesty check on the matrix."** The weights were chosen by me and they favour A
  and C. If the author's true constraint is *time* rather than *impact*, F wins. If
  it is *revenue*, D wins. **Fix:** state the weight sensitivity explicitly, with the
  two alternative weightings and their winners (below), so the choice is auditable
  rather than asserted.
- **"You did not give the security finding a severity or an owner."** Right. **Fix:**
  state it as "low severity, must-fix-before-public because the repo going public
  makes the local server the target of anyone reading SECURITY.md" — and it is a ~1 h
  fix (Host allowlist).

## 8.4 Pass 2 — weight sensitivity

| If the dominant constraint is… | weights shift to… | winner becomes |
|---|---|---|
| Time/energy (avoid burnout) | effort ×4, risk ×3 | **F (craft)** |
| Money within 6 months | upside ×4, time-to-value ×4 | **D (vertical)** |
| Strategic impact | impact ×4, upside ×3 | **A** |
| Learning/skill | learning ×4 | **C** |

**Conclusion:** A+C is right *given* "impact with survivable effort". If the author
answers A9 as "craft", F is not a fallback — it is the correct answer, and this
document should be re-read in that light. That is stated once here, plainly.

## 8.5 Final plan changes (what Phase 8 actually changed)

1. First-two-weeks plan = **M0 + M1 only**, everything else deferred.
2. M1 promoted to "the strategic move"; M0 is its prerequisite.
3. New gate: answer the product/craft question in writing before any customer work.
4. M3 = MCP-first; library API either explicit work or dropped.
5. Security fix (Host allowlist) promoted to "before public".
6. CI stall investigation moved to M2 and tied to test credibility.
7. Expected case restated down (dozens→few hundred, one or two communities).
8. A written "will not build" list is a deliverable (Phase 9).

**PHASE 8 COMPLETE**
Key findings: (1) two adversarial passes produced 8 concrete plan changes; (2) the
plan was inverted — M1 (proof) is the strategic move, M0 only its prerequisite;
(3) C needs a public API that does not exist, so it must be MCP-first; (4) weight
sensitivity shows F wins if time is the binding constraint and D wins if money is;
(5) the security fix belongs before the repo goes public; (6) the first two weeks are
one milestone, not seven.

---

# PHASE 9 — Quick wins and immediate actions

## 9.1 Top 5 actions this week, in priority order

**1. Make the repository public (30 minutes, blocking everything).**
Steps: `gh repo edit Ruturaj2007/rein --visibility public --accept-visibility-change-consequences`
→ click **Watch → Custom → nothing** first if you want quiet → verify in a private
browser window that `https://github.com/Ruturaj2007/rein` loads and that the README's
images resolve → check `docs/` images are committed (they are) → confirm no `.env` and
no secrets in history (`git log -p | grep -i "thk_\|api_key"`).

**2. Ship the security fix before anyone can read `SECURITY.md` (1 hour).**
Add a `Host` allowlist (`127.0.0.1[:port]`, `localhost[:port]`) to `_cross_origin` in
`preview.py`, and reject any request whose `Host` is not one of them. Add one test.
Rationale: DNS rebinding currently bypasses `Origin`-vs-`Host`.

**3. Publish to PyPI (2–4 hours, needs your account).**
Steps: create the PyPI account with 2FA → add a **pending trusted publisher** (`rein-video`,
owner `Ruturaj2007`, repo `rein`, workflow `release.yml`, environment `pypi`) →
`gh variable set PUBLISH_TO_PYPI --body true -R Ruturaj2007/rein` →
`python3 scripts/bump-version.py 0.14.0` → commit → `git tag -a v0.14.0 -F msgfile` →
`git push origin main --tags` → verify: fresh venv, `pip install rein-video`,
`rein --version` → **0.14.0**.

**4. Cut the long-footage proof (this week's real work, 8–12 hours).**
Get one ≥20-minute recording with permission. `rein new` → `rein index` → run the
agent on a concrete instruction → render → `rein look --file` → write
`docs/long-footage.md` with: index wall-clock, transcript spot-checks (3 quotes vs
audio), edits proposed/accepted/rejected/reversed, minutes saved vs a manual estimate,
and every failure named plainly. Publish the doc even if the numbers are bad.

**5. Have three conversations with people who edit talking footage (2–3 hours).**
Not "would you use this". Ask: what did you edit last week, how long did it take, what
did it cost you, what did you try, what did you give up on. Write down their words.
One of them becomes the pilot in M4.

## 9.2 What NOT to work on right now — and why

| Do not do | Why |
|---|---|
| **Keyframes / animated layout in the EDL** | The known gap that most tempts you. It is OpenFilm's home turf, it is weeks of schema + renderer work, and it serves zero current users. Revisit after 10 external users. |
| **The Tauri app** (new features, signing, Windows/Linux) | 1 of 3 toolchains, 0 users, and it already costs you CI minutes and a bundle bug. Decide its fate from evidence, not from hope. |
| **A third Remotion composition** | The graphics sidecar is not in the wheel, needs Node+Chrome, and has two compositions nobody has requested. |
| **More CLI verbs (23rd, 24th…)** | 22 verbs / 30 tools / 13 routes already outgrow the tests. Surface is the problem, not the solution. |
| **New export formats** (GIF, FCPXML, Resolve) | Each is a week; none is blocking a user who exists. |
| **Improving the index pipeline's accuracy** | Untested on long footage — you do not yet know whether accuracy is the problem. Measure first (M1). |
| **Rewriting `preview.py` (2,547 lines) into modules** | Real debt, but it does not block publication or proof, and a refactor with no tests on the embedded JS is high-risk/low-reward today. |
| **A hosted/web version** | Servers, storage, costs, abuse, privacy — a different company. Not now. |
| **Rewriting docs for strangers** | Not *yet*: publish first (M0), then let real questions tell you which docs matter. |

## 9.3 The "will not build" list (write it down and keep it)

Animated layout/keyframes · 3rd+ graphics composition · Windows/Linux desktop builds ·
GIF/stems/stills exports · NLE timeline interchange · multi-user/hosted · plugin
marketplace · automatic video generation (text→video) · an AI avatar/voice feature ·
a mobile app · real-time collaborative editing.

**PHASE 9 COMPLETE**
Key findings: (1) five actions, and three of them take under a day combined; (2) the
security fix must come before the repo is public; (3) nine things explicitly deferred,
with reasons, because the temptation is feature work; (4) a written "will not build"
list exists to protect the next three months.

---

# PHASE 10 — Final deliverable

## 10.1 One-page executive summary

**What this is.** rein is a Python harness for LLM video editing with a genuinely rare
property: an agent's edit can be *refused* before it lands, *attributed* after it
lands, and *reversed* exactly. 392 tests, zero TODOs, 20.7k lines, 30 commits in 9
days, one author. Engineering 8/10. **Distribution 3/10**: the repo is private, PyPI
returns 404, and no one but you has ever run it.

**The strategic situation.** You are not behind OpenFilm on quality; you are behind on
*contact with reality*. They have 5,000 stars and 28 contributors and win any feature
race by arithmetic. They have also, in their own spec, ceded the thing you are best
at: timing that follows speech is "data, not API" to them. That leaves one defensible
position — **the auditable cut engine for long spoken-word footage, exposed as an
MCP-first primitive** — and one condition for claiming it: **proof on real footage.**

**The decision.** Primary: **A+C** — one engine, two doors (CLI user, developer via
MCP), narrowed to long spoken-word work. Fallback: **F+G** — declare it craft, publish
the artifact, write the case study; the lowest-regret direction and already half-built.
Rejected: feature parity with OpenFilm (a loss by arithmetic that feels like progress).

**The next two weeks, and nothing else.** (1) Make the repo public. (2) Ship the
one-hour DNS-rebinding fix first (Host allowlist). (3) Publish `rein-video` 0.14.0 to
PyPI so the README's first command works. (4) Cut one real ≥20-minute recording with
the agent and publish the honest numbers, failures included. Then (5) three
conversations with people who edit talking footage. **No features.** The roadmap
beyond that (friction removal, MCP docs, a paid pilot, surface shrinking) is written
down and should be ignored until these five are done.

**What success looks like, named now so it cannot be renegotiated later.** In one
month: public, installable, 10 strangers, 10 conversations, one honest long-footage
proof. In six months: ~50 weekly users, 10 people who cut something real, 3 who paid
anything, ≤6 h/week maintenance. In two years: the default auditable edit primitive,
with one independent implementation of `docs/protocol.md`.

**What failure looks like.** Not an explosion — **silence**. A private repo with 400
tests that nobody saw. The four kill criteria (contact, thesis, self, maintenance) have
dates and numbers, and abandonment converts the project to the portfolio artifact
rather than deleting it.

**The one sentence.** Nine days produced an excellent engine; the next two weeks must
produce its first stranger, and the only thing standing in the way is that it is
private and unproven.

## 10.2 What I need from you before any code is written

I need **approval, and answers to four questions** (not optional — three of them change
the plan):

1. **A9: do you want users and revenue, or mastery and a portfolio piece?** This
   decides A+C vs F+G. Everything else follows.
2. **Is there a reason the repo is private?** (Employer, NDA, embarrassment, "not
   ready".) If it is "not ready", the answer is that it is ready enough and the plan
   proceeds as written.
3. **Do you have a PyPI account, and can you get real long footage** (yours, a
   friend's, a lecture) that you may publish results about?
4. **How many hours per week for the next 6 weeks** — 4, 8, or 12? The roadmap's
   calendar stretches or compresses by that factor, and below 4 the plan is F, not A.

And one instruction I am asking you to accept: **no feature work until M1 exists.**
If that condition is unacceptable, the honest alternative is F — craft — and it should
be chosen deliberately rather than drifted into.

**PHASE 10 COMPLETE — all ten phases done.**

---

## Appendix A — Evidence index

All figures verified 2026-11-06 from `~/Documents/Hermes/rein` at `7b37b14`, the GitHub
API, PyPI, and `gh run list`.

- Files/LOC: 169 tracked; 20,697 Python LOC (`git ls-files '*.py' | xargs cat | wc -l`);
  7,594 test LOC; 3,093 app TS/TSX LOC; `preview.py` 2,547; `cli.py` 1,471;
  `timeline_tools.py` 1,390; `look.py` 696.
- Tests: `392 passed, 1 skipped in 48.82s`; 22 modules; `test_cuts.py` 38,
  `test_graphics.py` 44, `test_preview.py` 40, `test_timeline_tools.py` 31,
  `test_validator.py` 28, `test_create.py` 23.
- Ops with no test naming them: `remove_media`, `remove_track`, `set_markers`.
- Surface: 22 CLI verbs; 30 agent tools; 20 ops; 13 `/api/*` routes.
- Velocity: 30 commits, 2026-10-28 → 2026-11-06; +41,067 / −1,590 lines.
- Repo: PRIVATE; 0 stars, 0 forks, 0 watchers, 0 issues; created 2026-10-28.
- PyPI: `https://pypi.org/pypi/rein-video/json` → 404. Repo Actions variables: 0.
- Release: `v0.13.1` with wheel, sdist, `Rein_0.13.1_aarch64.app.zip`, `.dmg`.
- CI: 4 jobs; last push run green; ubuntu py3.13 took 36m23s vs ~1m peers.
- Dependencies: `pydantic`, `faster-whisper`, `numpy`, `pillow`; venv 278 MB / 56
  packages; HuggingFace cache 3.8 GB. `faster-whisper` imported lazily at
  `indexer.py:432`, declared mandatory at `pyproject.toml`.
- Security: `preview.py:584–588` origin check; `:577` 1 MB cap; `upload.py:63`
  `safe_name`; bind `127.0.0.1`.
- Hygiene: 0 TODO/FIXME/XXX/HACK in `src/`, `tests/`, `app/src/`, `graphics/src/`.
- Competitor: `openfilm/openfilm`, MIT, created 2026-10-04, 4,987 stars, 477 forks,
  28 contributors, v0.2.7, 221 commits, monorepo ~780 source files.

## Appendix B — Assumption status recap

Verified: A1, A6, A7. Unverified and plan-changing: **A9** (product vs craft),
**A11** (is the pain paid?), A2 (why private), A3 (PyPI account), A5 (hours).
Unverified and low-stakes: A8, A10, A12–A15.