#!/usr/bin/env python3
"""R8 — run the release workflow's non-Actions steps, outside Actions.

Why this exists: `.github/workflows/release.yml` has only ever executed inside
GitHub Actions, and the first time its `publish` job runs should not be the time
it is pointed at the real PyPI. Two of its steps are plain shell and Python that
read files already in the repo — the gate that refuses a tag disagreeing with
`pyproject.toml`, and the step that builds the GitHub release body out of the
matching CHANGELOG section. Both are lifted out of the YAML and run here, in a
temp dir holding copies of the two files they read, so they are known to work
before any tag exists.

The steps are read out of the workflow file rather than copied into this script,
so the check cannot describe a workflow that no longer exists: rename a step and
this fails loudly instead of passing against a stale copy.

Distrust is the point. A check that has never fired is not known to work, so the
tag gate is run twice — against a tag equal to the version (must exit 0) and
against a tag that differs (must exit 1, with the workflow's own message).

Everything that is *not* run here needs a line in `NOT_RUN`; a `run:` step nobody
classified fails the check, because R8's claim is "every step that can run outside
Actions has" — and a step nobody classified is a step nobody ran.

Usage:  .venv/bin/python scripts/check-release-workflow.py [--tag vX.Y.Z]
        (--tag defaults to "v" + the version in pyproject.toml)
Exit:   0 only if every step behaved as the workflow intends; 1 otherwise.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"

# The `run:` steps whose bodies are pure repo logic — no runner, no toolchain —
# and are executed by this script. Keyed by the step's `name:` in the workflow.
PURE_STEPS = [
    "the tag agrees with the version",
    "the body is this version's changelog section",
]

# Every other `run:` step, classified by its label (its `name:` if it has one,
# else the first line of its body). The label is what the workflow says, so a
# renamed step shows up here as "unclassified" rather than silently skipped.
NOT_RUN = {
    "sudo apt-get update && sudo apt-get install -y ffmpeg":
        "runner provisioning (Actions-only); ffmpeg is already on PATH here",
    "python -m venv .venv":
        "tooling provisioning; the repo's own .venv is that install",
    ".venv/bin/pytest -q":
        "covered — the suite runs before every commit, and every other check runs it",
    "python -m pip install --upgrade build twine":
        "tooling provisioning",
    "python -m build":
        "covered by scripts/verify-install.sh (R1)",
    "the artifacts are installable":
        "covered by scripts/verify-install.sh (R1)",
    "the sidecar's components the app previews":
        "needs Node; the app build below reads the installed graphics/node_modules",
    "the frontend the shell points at":
        "needs Node; run by hand on this Mac — reproduces the committed app_dist (docs/release.md)",
    "the app bundle, unsigned":
        "needs the Node + Rust app toolchain; run by hand on this Mac → Rein.app (docs/release.md)",
    "name it after the tag and the architecture":
        "renames the .app bundle the step above builds",
}

STEP_RE = re.compile(r"^(?P<indent>[ \t]*)- (?P<rest>.*)$")
JOB_RE = re.compile(r"^  (?P<name>[A-Za-z0-9_.-]+):[ \t]*$")


def _step_scalar(block: list[str], step_indent: int, key: str) -> str | None:
    """The value of `key:` in one step block.

    A step is a YAML mapping whose first key sits *on* the `- ` bullet line
    (`- name: …`) and whose other keys sit at `step_indent + 2`. A `|` value is
    a block scalar; its body is the lines below at `step_indent + 4`.
    """
    for n, line in enumerate(block):
        if n == 0:
            bullet = STEP_RE.match(line)
            if bullet is None:
                continue
            text = bullet.group("rest")
        elif len(line) - len(line.lstrip()) == step_indent + 2:
            text = line.strip()
        else:
            continue
        m = re.match(rf"^{re.escape(key)}:(.*)$", text)
        if not m:
            continue
        rest = m.group(1).strip()
        if rest not in ("|", "|-", ">-", ">"):
            return rest.strip("\"'") or None
        body = []
        for line2 in block[n + 1:]:
            if line2.strip() == "":
                body.append("")
                continue
            if len(line2) - len(line2.lstrip()) <= step_indent + 2:
                break
            body.append(line2[step_indent + 4:])
        return "\n".join(body).strip("\n") or None
    return None


def parse_workflow(text: str) -> list[dict]:
    """Every step in the workflow as a dict: job, name, uses, run, label."""
    lines = text.splitlines()
    bullets = [(i, len(m.group("indent"))) for i, line in enumerate(lines)
               if (m := STEP_RE.match(line))]
    if not bullets:
        raise SystemExit("check-release-workflow: no `- ` step bullets in the workflow")
    step_indent = min(ind for _, ind in bullets)
    starts = [i for i, ind in bullets if ind == step_indent] + [len(lines)]

    try:
        jobs_line = next(i for i, l in enumerate(lines) if l.rstrip() == "jobs:")
    except StopIteration:
        raise SystemExit("check-release-workflow: no `jobs:` in the workflow")
    job_lines = [(i, JOB_RE.match(l).group("name")) for i, l in enumerate(lines)
                 if i > jobs_line and JOB_RE.match(l)]

    def job_of(idx: int) -> str | None:
        name = None
        for i, n in job_lines:
            if i < idx:
                name = n
            else:
                break
        return name

    steps = []
    for a, b in zip(starts, starts[1:]):
        block = lines[a:b]
        name = _step_scalar(block, step_indent, "name")
        uses = _step_scalar(block, step_indent, "uses")
        run = _step_scalar(block, step_indent, "run")
        label = name or (run.splitlines()[0] if run else uses)
        steps.append({"job": job_of(a), "name": name, "uses": uses,
                      "run": run, "label": label})
    return steps


def python_bin_dir() -> str:
    """A directory with both `python` and `python3`, as setup-python provides."""
    venv = ROOT / ".venv" / "bin"
    if (venv / "python").exists():
        return str(venv)
    return str(Path(sys.executable).parent)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", help="the tag to simulate (default: v + pyproject version)")
    args = ap.parse_args()

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]
    tag = args.tag or f"v{version}"
    steps = parse_workflow(WORKFLOW.read_text(encoding="utf-8"))

    run_steps = [s for s in steps if s["run"] is not None]
    by_label = {s["label"]: s for s in run_steps}
    for label in PURE_STEPS:
        if label not in by_label:
            print(f"FAIL: release.yml has no step named {label!r} — "
                  "re-check R8 against the current workflow", file=sys.stderr)
            return 1
    unknown = [s["label"] for s in run_steps
               if s["label"] not in PURE_STEPS and s["label"] not in NOT_RUN]
    if unknown:
        print("FAIL: unclassified `run:` step(s) in release.yml:", file=sys.stderr)
        for u in unknown:
            print(f"  - {u!r}", file=sys.stderr)
        print("Add a reason to NOT_RUN in scripts/check-release-workflow.py, or run "
              "the step here — R8 says every step that can run outside Actions has.",
              file=sys.stderr)
        return 1

    print(f"release-workflow check · tag {tag!r} · version {version} · "
          f"{len(steps)} steps, {len(run_steps)} of them `run:`\n")
    for s in steps:
        if s["run"] is None:
            status = f"actions-only   {s['uses']}"
        elif s["label"] in PURE_STEPS:
            status = "RUN here"
        else:
            status = "not run here   " + NOT_RUN[s["label"]]
        print(f"  [{(s['job'] or '?'):15}] {s['label'][:46]:46} {status}")
    print()

    env = dict(os.environ)
    env["PATH"] = python_bin_dir() + os.pathsep + env.get("PATH", "")
    failures: list[str] = []

    def run(body: str, t: str, work: Path) -> subprocess.CompletedProcess:
        script = work / "step.sh"
        script.write_text(body + "\n", encoding="utf-8")
        (work / "release-body.md").unlink(missing_ok=True)
        return subprocess.run(["bash", "-e", str(script)], cwd=work,
                              env={**env, "GITHUB_REF_NAME": t},
                              capture_output=True, text=True)

    def show(body: str, t: str, p: subprocess.CompletedProcess) -> None:
        print(f"$ GITHUB_REF_NAME={t} bash -e  # {body.splitlines()[0]} …")
        for line in (p.stdout + p.stderr).splitlines():
            print(f"  {line}")
        print(f"  -> exit {p.returncode}\n")

    ver_step = by_label["the tag agrees with the version"]["run"]
    cl_step = by_label["the body is this version's changelog section"]["run"]

    with tempfile.TemporaryDirectory(prefix="rein-workflow-") as tmp:
        work = Path(tmp)
        for f in ("pyproject.toml", "CHANGELOG.md"):
            shutil.copy(ROOT / f, work / f)

        # 1. the tag gate, passing direction: the tag equals the version.
        p = run(ver_step, tag, work)
        show(ver_step, tag, p)
        if p.returncode != 0 or f"version {version} matches the tag" not in p.stdout:
            failures.append(f"tag gate: {tag!r} should pass with "
                            f"'version {version} matches the tag'")

        # 2. the tag gate, failing direction: the tag disagrees. A check that has
        #    never fired is not known to work, so plant the disagreement.
        bad = f"v{version}-mismatch"
        p = run(ver_step, bad, work)
        show(ver_step, bad, p)
        if p.returncode == 0 or f"pyproject says {version} but the tag says {bad.lstrip('v')}" not in p.stderr:
            failures.append(f"tag gate: {bad!r} should exit non-zero naming "
                            f"the two versions")

        # 3. the release body: exactly this version's CHANGELOG section.
        changelog = (work / "CHANGELOG.md").read_text(encoding="utf-8")
        if f"## [{version}]" not in changelog:
            failures.append(f"CHANGELOG.md has no '## [{version}]' section, so the "
                            "release body would silently be the whole changelog")
        p = run(cl_step, tag, work)
        show(cl_step, tag, p)
        body = (work / "release-body.md").read_text(encoding="utf-8")
        if p.returncode != 0:
            failures.append("release body: the step exited non-zero")
        elif not body.startswith(f"## [{version}]"):
            failures.append(f"release body does not start with '## [{version}]' "
                            f"(it starts {body.splitlines()[0][:60]!r})")
        elif body.count("\n## [") != 0:
            failures.append("release body carries more than one version section")
        elif "## [Unreleased]" in body:
            failures.append("release body leaked the [Unreleased] section")

        # 4. the release body, failing direction: a tag whose version has no
        #    CHANGELOG section must fail the job. Rename the heading, which is
        #    what a forgotten step 2 of docs/release.md Part 3 leaves behind; the
        #    old step printed the whole file and released it as the notes.
        (work / "CHANGELOG.md").write_text(
            changelog.replace(f"## [{version}]", f"## [{version}0]"), encoding="utf-8")
        p = run(cl_step, tag, work)
        show(cl_step, tag, p)
        written = (work / "release-body.md")
        size = written.stat().st_size if written.exists() else 0
        if p.returncode == 0:
            failures.append(f"release body: a tag with no '## [{version}]' section "
                            f"exited 0, so the notes would be the whole changelog "
                            f"({size} bytes written)")
        elif f"## [{version}]" not in p.stderr:
            failures.append("release body: the refusal does not name the missing "
                            "CHANGELOG section")
        elif size:
            failures.append(f"release body: the refusal still wrote {size} bytes")
        (work / "CHANGELOG.md").write_text(changelog, encoding="utf-8")

    if failures:
        print("FAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("PASS — the tag gate passes and refuses, and the release body is "
          "exactly this version's section.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
