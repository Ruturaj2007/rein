#!/usr/bin/env python3
"""H4 — the install matrix: does the built wheel work on every interpreter?

Why this exists
---------------
`tests/` fakes media and runs inside the developer venv (3.14 on this Mac), and
`scripts/verify-install.sh` installs the wheel into *one* clean venv. Neither
says anything about the interpreters a stranger may have: pyproject promises
`>=3.11` with no upper bound, PyPI will hand the wheel to whoever asks, and the
heavy dependencies (numPy/scipy/ctranslate2, the last only via the `index`
extra) publish wheels per CPython minor. "Works on my venv" is not an install
claim.

What it does
------------
Builds the wheel and the sdist once (into a throwaway dir, never the checkout),
then for each interpreter 3.11-3.14 x {wheel, wheel[index], sdist, sdist[index]}:

  pip install        the wheel or the sdist, with or without the `[index]` extra
  import rein        resolves inside the venv, not the checkout
  rein --version     equals pyproject.toml's version
  rein doctor        no traceback; the whisper row tells the truth for the variant
  rein new/validate  a verb pair that needs no media (creation + validation)
  rein manual        packaged agent_manual.md is in the wheel
  app_dist           the committed editor bundle is in the wheel and is served
  rein preview       start screen answers HTTP 200 on / and /api/state, and the
                     <script src> it names is served (a shell alone is a blank page)
  index refusal      base install: `rein index` names the pip command to fix it
  faster_whisper     index install: the import works and reports a version

Then three negative controls: the same wheel with one packaging defect planted
(assets deleted, the manual deleted, the METADATA version lied about), each
installed into a clean venv, each required to turn the expected column red. A
matrix whose checks have never fired is decoration.

Every cell runs in its own venv, its own HOME (so `~/.rein/recent.json` is not
the user's) and its own cwd outside the checkout. Nothing is skipped to make the
table green: a failing cell is the deliverable.

Usage
-----
  .venv/bin/python scripts/install-matrix.py            # 4 x 2 cells, ~6 min
  .venv/bin/python scripts/install-matrix.py --variants base
  .venv/bin/python scripts/install-matrix.py --python 3.13=... --keep
  .venv/bin/python scripts/install-matrix.py --report docs/install-matrix.md

Exit status: 0 if every cell passed every check, 2 if any cell failed a check
(the report is still written — a red cell is evidence, not a crash), 1 if the
wheel could not be built at all.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"
DEFAULT_PYTHONS = ("3.11", "3.12", "3.13", "3.14")
# Env keys that would turn a clean-install check into a test of this machine.
SCRUB = (
    "REIN_API_KEY",
    "TOKENHARBOR_API_KEY",
    "REIN_MODEL",
    "REIN_GRAPHICS_DIR",
    "REIN_WHISPER_MODEL",
    "PYTHONPATH",
    "VIRTUAL_ENV",
    "PYTHONHOME",
)


def log(msg: str) -> None:
    print(msg, flush=True)


def run(cmd: list[str], *, cwd: Path, env: dict[str, str], timeout: int = 900):
    """Run a command, never raise; a refusal is data."""
    started = time.monotonic()
    try:
        done = subprocess.run(
            cmd, cwd=str(cwd), env=env, capture_output=True, text=True, timeout=timeout
        )
        out = (done.stdout or "") + (done.stderr or "")
        code = done.returncode
    except subprocess.TimeoutExpired as exc:
        def as_text(value) -> str:
            if isinstance(value, bytes):
                return value.decode("utf-8", "replace")
            return value or ""

        out = as_text(exc.stdout) + as_text(exc.stderr)
        out += f"\n[install-matrix] timeout after {timeout}s"
        code = 124
    except OSError as exc:  # missing interpreter, unexecutable path
        out, code = f"[install-matrix] could not execute {cmd[0]}: {exc}", 127
    return code, out, time.monotonic() - started


def tail(text: str, lines: int = 12) -> str:
    rows = [r for r in text.strip().splitlines() if r.strip()]
    return "\n".join(rows[-lines:])


def inside_venv(path: str) -> bool:
    """A venv's bin/python is a symlink to a base build; creating a venv from it
    mostly works but makes the label lie about which interpreter was measured."""
    p = Path(path).resolve()
    return (p.parent.parent / "pyvenv.cfg").exists() or (p.parent / "pyvenv.cfg").exists()


def find_python(minor: str) -> str | None:
    """Prefer uv's managed builds (identical on every machine), then PATH.

    `uv python find` answers with the project's `.venv` when one exists in the
    cwd, which is how the 3.14 cell once reported the dev venv as its base — so
    a venv-contained answer is rejected in favour of a real base interpreter.
    """
    uv = shutil.which("uv")
    candidates: list[str] = []
    if uv:
        for args in ([uv, "--no-project", "python", "find", minor], [uv, "python", "find", minor]):
            code, out, _ = run(args, cwd=ROOT, env=dict(os.environ), timeout=60)
            if code == 0 and out.strip():
                candidates.append(out.strip().splitlines()[-1])
    on_path = shutil.which(f"python{minor}")
    if on_path:
        candidates.append(on_path)
    real = [c for c in candidates if not inside_venv(c)]
    if real:
        return real[0]
    return candidates[0] if candidates else None


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def http_ok(url: str, timeout: float = 2.0) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status, resp.read(200_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except Exception:
        return 0, ""


def http_size(url: str, timeout: float = 10.0) -> tuple[int, int]:
    """Status and byte count for a binary route; never raises on a 404."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status, len(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, 0
    except Exception:
        return 0, 0


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class Cell:
    interpreter: str
    version: str
    variant: str
    checks: list[Check] = field(default_factory=list)
    packages: dict[str, str] = field(default_factory=dict)
    venv_mb: float = 0.0
    install_s: float = 0.0
    log: str = ""

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append(Check(name, ok, detail))

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)

    @property
    def first_failure(self) -> Check | None:
        return next((c for c in self.checks if not c.ok), None)


def cell_to_dict(cell: Cell) -> dict:
    return {
        "interpreter": cell.interpreter,
        "version": cell.version,
        "variant": cell.variant,
        "packages": cell.packages,
        "venv_mb": cell.venv_mb,
        "install_s": cell.install_s,
        "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in cell.checks],
    }


def cell_from_dict(data: dict) -> Cell:
    cell = Cell(
        interpreter=data["interpreter"],
        version=data["version"],
        variant=data["variant"],
        packages=data.get("packages", {}),
        venv_mb=data.get("venv_mb", 0.0),
        install_s=data.get("install_s", 0.0),
    )
    for row in data.get("checks", []):
        cell.add(row["name"], bool(row["ok"]), row.get("detail", ""))
    return cell


def build_artifacts(work: Path, py: Path) -> tuple[Path | None, Path | None, str]:
    """Build the wheel and the sdist once, into a throwaway dir.

    Both are measured: the wheel is what a platform with a matching wheel gets,
    and the sdist is what everyone else builds — and a sdist that drops
    `package-data` produces a wheel with no editor.
    """
    dist = work / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in SCRUB}
    code, out, _ = run(
        [str(py), "-m", "build", "--outdir", str(dist), str(ROOT)],
        cwd=work,
        env=env,
        timeout=600,
    )
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    if code != 0 or not wheels or not sdists:
        return (wheels[-1] if wheels else None), (sdists[-1] if sdists else None), tail(out, 20)
    return wheels[-1], sdists[-1], ""


def venv_python(venv: Path) -> Path:
    return venv / "bin" / "python"


def setup_venv(python: str, venv: Path, env: dict[str, str]) -> tuple[bool, str]:
    code, out, _ = run([python, "-m", "venv", str(venv)], cwd=venv.parent, env=env, timeout=300)
    if code != 0:
        return False, f"python -m venv failed:\n{tail(out)}"
    vpy = venv_python(venv)
    code, out, _ = run([str(vpy), "-m", "pip", "--version"], cwd=venv.parent, env=env, timeout=120)
    if code == 0:
        return True, ""
    # Homebrew 3.13+ builds can lack ensurepip's bundled pip; uv can seed it.
    uv = shutil.which("uv")
    if uv:
        code, out, _ = run(
            [uv, "pip", "install", "--python", str(vpy), "pip"], cwd=venv.parent, env=env, timeout=300
        )
        if code == 0:
            return True, "pip seeded by uv (no pip in the base build)"
    return False, f"venv has no pip:\n{tail(out)}"


def pip_install(venv: Path, target: str, env: dict[str, str]) -> tuple[int, str, float]:
    code, out, secs = run(
        [
            str(venv_python(venv)),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--progress-bar",
            "off",
            target,
        ],
        cwd=venv.parent,
        env=env,
        timeout=1800,
    )
    return code, out, secs


def mutate_wheel(src: Path, kind: str, dest: Path) -> Path:
    """Write a wheel with one packaging defect planted, to prove a column can go red.

    A matrix where every cell is green and every checker has never fired measures
    the checks, not the product. These mutants are the H2 lesson applied to the
    install path: ship a wheel that is deliberately wrong and watch the right
    column catch it.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(src) as zin:
        entries = zin.namelist()
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zout:
            for name in entries:
                data = zin.read(name)
                if kind == "no-app-assets" and "/app_dist/assets/" in name:
                    continue
                if kind == "no-manual" and name.endswith("/agent_manual.md"):
                    continue
                if kind == "version-lie" and name.endswith(".dist-info/METADATA"):
                    text = data.decode("utf-8")
                    data = re.sub(r"^Version: .*$", "Version: 0.0.0", text, count=1, flags=re.M).encode()
                zout.writestr(name, data)
    return dest


# mutant -> (what was planted, the columns that must catch it)
MUTANTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "no-app-assets": (
        "`rein/app_dist/assets/` deleted from the wheel (the editor HTML ships, the JS does not)",
        ("app_dist in wheel", "preview serves the bundle"),
    ),
    "no-manual": (
        "`rein/agent_manual.md` deleted from the wheel (package-data drift)",
        ("rein manual",),
    ),
    "version-lie": (
        "`Version:` in the dist-info METADATA rewritten to 0.0.0 (installed metadata, wrong number)",
        ("--version",),
    ),
}


def serve_and_probe(rei: Path, extra: list[str], env: dict[str, str], cwd: Path,
                    timeout: float = 45) -> dict:
    """Start `rein preview`, read the page and the state route, then stop it.

    The server is always backgrounded and terminated: a foreground preview never
    returns, and a run that looks hung measures nothing.
    """
    port = free_port()
    proc = subprocess.Popen(
        [str(rei), "preview", "--no-browser", "--port", str(port), *extra],
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    status, body = 0, ""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, body = http_ok(f"http://127.0.0.1:{port}/")
        if status == 200 or proc.poll() is not None:
            break
        time.sleep(0.5)
    state_status, state_body = http_ok(f"http://127.0.0.1:{port}/api/state") if status == 200 else (0, "")
    # Fetch the script the page names while the server is still up: the HTML shell
    # alone renders a blank page, so this is the served-editor check.
    script_refs = re.findall(r'<script[^>]*src="([^"]+)"', body)
    script_status, script_size = (
        http_size(f"http://127.0.0.1:{port}{script_refs[0]}") if status == 200 and script_refs else (0, 0)
    )
    proc.terminate()
    try:
        out = proc.communicate(timeout=15)[0] or ""
    except subprocess.TimeoutExpired:
        proc.kill()
        out = proc.communicate()[0] or ""
    try:
        state = json.loads(state_body) if state_status == 200 else None
    except json.JSONDecodeError:
        state = None
    return {
        "port": port,
        "status": status,
        "body": body,
        "state_status": state_status,
        "state": state,
        "script_refs": script_refs,
        "script_status": script_status,
        "script_size": script_size,
        "out": out,
    }


def check_cell(
    *,
    label: str,
    python: str,
    variant: str,
    artifact: Path,
    extra: bool,
    wanted_version: str,
    work: Path,
    keep: bool,
) -> Cell:
    cell_dir = work / f"{label}-{variant}"
    home = cell_dir / "home"
    home.mkdir(parents=True, exist_ok=True)
    cwd = cell_dir / "cwd"
    cwd.mkdir(exist_ok=True)
    venv = cell_dir / "venv"

    env = {k: v for k, v in os.environ.items() if k not in SCRUB}
    env.update(
        HOME=str(home),
        # Redirecting HOME moves the Hugging Face cache too; keep the real one so
        # this measures the wheel, not a 460 MB re-download.
        HF_HOME=str(Path.home() / ".cache" / "huggingface"),
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        PATH=env.get("PATH", "/usr/bin:/bin"),
    )

    cell = Cell(interpreter=label, version="", variant=variant)

    code, out, _ = run([python, "-c", "import sys; print(sys.version.split()[0])"], cwd=cwd, env=env, timeout=60)
    cell.version = out.strip().splitlines()[-1] if code == 0 and out.strip() else "?"
    cell.log += f"$ {python} --version -> {cell.version}\n"

    ok, why = setup_venv(python, venv, env)
    cell.add("venv", ok, why)
    if not ok:
        cell.log += why + "\n"
        return cell
    if why:
        cell.log += why + "\n"

    target = f"{artifact}[index]" if extra else str(artifact)
    code, out, secs = pip_install(venv, target, env)
    cell.install_s = secs
    cell.log += f"$ pip install {target}\n{out}\n"
    cell.add("pip install", code == 0, "" if code == 0 else tail(out, 10))
    if code != 0:
        return cell

    vpy = venv_python(venv)
    rei = venv / "bin" / "rein"
    cell.add("rein command", rei.exists(), "" if rei.exists() else "no bin/rein after install")

    code, out, _ = run([str(vpy), "-c", "import rein; print(rein.__file__)"], cwd=cwd, env=env, timeout=120)
    module = out.strip().splitlines()[-1] if code == 0 and out.strip() else ""
    # /tmp is a symlink to /private/tmp on macOS, so compare real paths.
    inside = bool(module) and Path(module).resolve().is_relative_to(venv.resolve())
    cell.add(
        "import rein",
        code == 0 and inside,
        "" if code == 0 and inside else (tail(out, 8) or f"imported {module or 'nothing'}"),
    )

    code, out, _ = run([str(rei), "--version"], cwd=cwd, env=env, timeout=120)
    got = out.strip().splitlines()[-1] if out.strip() else ""
    cell.add(
        "--version",
        code == 0 and got == f"rein {wanted_version}",
        "" if got == f"rein {wanted_version}" else f"got {got!r}, pyproject says rein {wanted_version}",
    )

    code, doctor, _ = run([str(rei), "doctor"], cwd=cwd, env=env, timeout=300)
    cell.log += f"$ rein doctor\n{doctor}\n"
    no_trace = "Traceback" not in doctor
    whisper_row = next((r for r in doctor.splitlines() if r.startswith("whisper")), "")
    if not extra:
        # The absence must be reported as the extra, with the install line.
        row_ok = "optional `index` extra" in whisper_row and "rein-video[index]" in whisper_row
    else:
        row_ok = re.match(r"whisper\s+faster-whisper \d", whisper_row) is not None
    cell.add("doctor", no_trace and bool(whisper_row) and row_ok, "" if no_trace and row_ok else whisper_row or "no whisper row")

    project = cwd / "film"
    code, out, _ = run(
        [str(rei), "new", str(project), "--size", "960x540"], cwd=cwd, env=env, timeout=300
    )
    cell.add("rein new", code == 0 and (project / "project.json").exists(), "" if code == 0 else tail(out, 10))

    code, out, _ = run(
        [str(rei), "validate", str(project / "project.json")], cwd=cwd, env=env, timeout=300
    )
    cell.add("rein validate", code == 0, "" if code == 0 else tail(out, 10))

    code, manual, _ = run([str(rei), "manual"], cwd=cwd, env=env, timeout=300)
    cell.add("rein manual", code == 0 and len(manual) > 1000, f"{len(manual)} chars" if code == 0 else tail(out, 10))

    bundle = next((venv / "lib").glob("python3.*/site-packages/rein/app_dist/index.html"), None)
    if bundle is None:
        cell.add("app_dist in wheel", False, "no rein/app_dist/index.html in site-packages")
    else:
        # index.html is a few hundred bytes of shell; the proof is that the asset
        # it names is there too, because a wheel that ships the HTML and drops
        # assets/ serves a blank editor.
        html = bundle.read_text(encoding="utf-8", errors="replace")
        refs = [
            ref.split("?", 1)[0].replace("/app/", "", 1) if ref.startswith("/app/") else ref
            for ref in re.findall(r'(?:src|href)="([^"]*assets/[^"]+)"', html)
        ]
        missing = [ref for ref in refs if not (bundle.parent / ref).exists()]
        biggest = max(
            ((bundle.parent / ref).stat().st_size for ref in refs if (bundle.parent / ref).exists()),
            default=0,
        )
        cell.add(
            "app_dist in wheel",
            bool(refs) and not missing and biggest > 50_000,
            f"{len(refs)} asset refs, largest {biggest} B" + (f", missing {missing}" if missing else ""),
        )

    if bundle is not None:
        env_preview = dict(env, REIN_NO_BROWSER="1")

        # Start screen: no project, so the state deliberately has no `preview`.
        start = serve_and_probe(rei, [], env_preview, cwd)
        cell.log += f"$ rein preview --no-browser --port {start['port']}\n{start['out']}\n"
        served = start["status"] == 200 and "root" in start["body"] and "<script" in start["body"]
        cell.add(
            "preview start screen",
            served and start["state_status"] == 200,
            f"GET / -> {start['status'] or 'no answer'}, /api/state -> {start['state_status'] or 'no answer'}",
        )
        state = start["state"]
        cell.add(
            "start-screen state",
            isinstance(state, dict)
            and state.get("project") is None
            and isinstance(state.get("workspace"), dict)
            and state["workspace"].get("open") is False,
            "" if isinstance(state, dict) else "no JSON from /api/state",
        )

        # The HTML shell alone renders a blank page: fetch the script it names.
        cell.add(
            "preview serves the bundle",
            start["script_status"] == 200 and start["script_size"] > 50_000,
            f"{(start['script_refs'] or ['no <script src>'])[0]} -> "
            f"{start['script_status'] or 'no answer'}, {start['script_size']} B",
        )

        # An open project: this exercises the served editor against a project the
        # installed wheel created, and `preview.status` is the field the page polls.
        opened = serve_and_probe(rei, [str(project / "project.json")], env_preview, cwd)
        cell.log += f"$ rein preview {project / 'project.json'} --no-browser --port {opened['port']}\n{opened['out']}\n"
        preview_block: dict = {}
        state_open = opened["state"]
        if isinstance(state_open, dict) and isinstance(state_open.get("preview"), dict):
            preview_block = state_open["preview"]
        cell.add(
            "preview of a new project",
            opened["status"] == 200
            and bool(preview_block)
            # an empty project is idle by design, not "rendering forever"
            and preview_block.get("status") == "idle",
            f"GET / -> {opened['status'] or 'no answer'}, preview.status -> {preview_block.get('status')!r}",
        )

    if not extra:
        probe = (
            "import sys\n"
            "from rein.indexer import _get_model, IndexBuildError\n"
            "try:\n"
            "    _get_model()\n"
            "except IndexBuildError as exc:\n"
            "    print('REFUSED:', exc)\n"
            "    sys.exit(0)\n"
            "print('MODEL LOADED — the extra was not needed')\n"
            "sys.exit(3)\n"
        )
        code, out, _ = run([str(vpy), "-c", probe], cwd=cwd, env=env, timeout=300)
        cell.log += f"$ python -c <_get_model without the extra>\n{out}\n"
        good = code == 0 and "REFUSED:" in out and 'pip install "rein-video[index]"' in out
        cell.add("index refusal names the pip line", good, tail(out, 6))
    else:
        probe = (
            "import faster_whisper, ctranslate2\n"
            "from faster_whisper import WhisperModel\n"
            "print('faster_whisper', faster_whisper.__version__, 'ctranslate2', ctranslate2.__version__)\n"
            "print('WhisperModel ok', WhisperModel.__name__)\n"
        )
        code, out, _ = run([str(vpy), "-c", probe], cwd=cwd, env=env, timeout=300)
        cell.log += f"$ python -c <import faster_whisper, ctranslate2>\n{out}\n"
        cell.add(
            "faster_whisper imports",
            code == 0 and "WhisperModel ok" in out,
            "" if code == 0 else tail(out, 8),
        )

    code, listing, _ = run(
        [str(vpy), "-m", "pip", "list", "--format=json", "--disable-pip-version-check"],
        cwd=cwd,
        env=env,
        timeout=300,
    )
    if code == 0:
        try:
            for row in json.loads(listing):
                if row["name"].lower() in {
                    "pydantic",
                    "numpy",
                    "pillow",
                    "faster-whisper",
                    "ctranslate2",
                    "tokenizers",
                    "onnxruntime",
                }:
                    cell.packages[row["name"].lower()] = row["version"]
        except json.JSONDecodeError:
            pass

    code, out, _ = run(["du", "-sm", str(venv)], cwd=cwd, env=env, timeout=300)
    try:
        cell.venv_mb = float(out.split()[0])
    except (IndexError, ValueError):
        pass

    if not keep:
        shutil.rmtree(venv, ignore_errors=True)
        shutil.rmtree(cwd / "film", ignore_errors=True)
    return cell


def render_report(cells: list[Cell], wanted: str, wheel: Path, mach: str, seconds: float,
                  controls: list[tuple[str, str, tuple[str, ...], tuple[str, ...], bool]]) -> str:
    def mark(ok: bool) -> str:
        return "pass" if ok else "**FAIL**"

    lines: list[str] = []
    lines.append("# Install matrix — the built wheel on CPython 3.11-3.14")
    lines.append("")
    lines.append(
        "Generated by `scripts/install-matrix.py`. Regenerate with "
        "`.venv/bin/python scripts/install-matrix.py` (~10 min, no model calls)."
    )
    lines.append("")
    lines.append(f"- artefacts: `{wheel.name}` and the matching sdist (pyproject version {wanted})")
    lines.append(f"- host: {mach}")
    lines.append(f"- wall clock for the whole matrix: {seconds:.0f} s")
    lines.append(f"- generated: {time.strftime('%Y-%m-%d %H:%M %Z')}")
    lines.append("")
    lines.append("## The matrix")
    lines.append("")
    lines.append("| interpreter | variant | pip install | import | `--version` | `doctor` | `new`+`validate` | `manual` | `app_dist` | start screen | bundle | project preview | extra check | verdict | first failure |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")

    def by(cell: Cell, name: str) -> str:
        item = next((c for c in cell.checks if c.name == name), None)
        if item is None:
            return "—"
        return mark(item.ok)

    for cell in cells:
        extra_name = "faster_whisper imports" if "index" in cell.variant else "index refusal names the pip line"
        failure = cell.first_failure
        lines.append(
            "| {ver} | {variant} | {pip} | {imp} | {version} | {doctor} | {newv} | {manual} | {dist} | {preview} | {bundle} | {preview_project} | {extra} | {verdict} | {fail} |".format(
                ver=cell.version,
                variant=cell.variant,
                pip=mark(next((c.ok for c in cell.checks if c.name == "pip install"), False)),
                imp=by(cell, "import rein"),
                version=by(cell, "--version"),
                doctor=by(cell, "doctor"),
                newv=by(cell, "rein new"),
                manual=by(cell, "rein manual"),
                dist=by(cell, "app_dist in wheel"),
                preview=by(cell, "preview start screen"),
                bundle=by(cell, "preview serves the bundle"),
                preview_project=by(cell, "preview of a new project"),
                extra=by(cell, extra_name),
                verdict="pass" if cell.ok else "**FAIL**",
                fail="—" if failure is None else f"`{failure.name}`",
            )
        )
    lines.append("")
    lines.append("Resolved versions and install cost per cell:")
    lines.append("")
    lines.append("| interpreter | variant | pip install s | venv MB | " + " | ".join(["pydantic", "numpy", "pillow", "faster-whisper", "ctranslate2"]) + " |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for cell in cells:
        pk = cell.packages
        lines.append(
            "| {} | {} | {:.1f} | {:.0f} | {} | {} | {} | {} | {} |".format(
                cell.version,
                cell.variant,
                cell.install_s,
                cell.venv_mb,
                pk.get("pydantic", "—"),
                pk.get("numpy", "—"),
                pk.get("pillow", "—"),
                pk.get("faster-whisper", "—"),
                pk.get("ctranslate2", "—"),
            )
        )
    lines.append("")
    lines.append("## What each column means")
    lines.append("")
    lines.append(
        "Every cell is a fresh `python -m venv` outside the checkout, its own `HOME` "
        "(so `~/.rein/recent.json` is never the user's), `HF_HOME` pointed at the real "
        "model cache, and the wheel installed with plain `pip install` — the path a "
        "stranger takes. Commands run from a cwd that cannot import the source tree."
    )
    lines.append("")
    for name, meaning in [
        ("pip install", "`pip install <wheel>` / `<sdist>` / `<either>[index]` exited 0; the sdist cells make pip build a wheel from source first, which is the path a platform with no matching wheel takes"),
        ("import rein", "`import rein` resolved to a path inside the cell's venv"),
        ("`--version`", "printed exactly `rein <pyproject version>` — the installed metadata, not a source constant"),
        ("`doctor`", "no traceback, and the whisper row tells the truth for the variant: base says the extra is missing **with** the pip line, index names the installed version"),
        ("`new`+`validate`", "`rein new DIR --size 960x540` wrote `project.json` and `rein validate` accepted it (the no-media verb path)"),
        ("`manual`", "`rein manual` printed the packaged `agent_manual.md` (>1000 chars)"),
        ("`app_dist`", "`rein/app_dist/index.html` is in site-packages and every `assets/…` file it names is there too, the largest over 50 KB — the committed editor bundle made it into the wheel"),
        ("start screen", "`rein preview --no-browser --port N` with no project answered 200 on `/` (HTML with the app root and a script) and 200 JSON on `/api/state`, then was terminated"),
        ("bundle", "the `<script src>` that HTML names answered 200 with more than 50 KB — the shell alone renders a blank page, so this is the served-editor check"),
        ("project preview", "the same server, opened on the project `rein new` just wrote: 200 on `/` and `/api/state` carries `preview.status == \"idle\"` for an empty project (not `rendering` forever)"),
        ("index refusal / faster_whisper", "base: calling `_get_model()` from a real no-extra install raises with the exact pip command; index: `import faster_whisper` + `ctranslate2` work and `WhisperModel` exists"),
    ]:
        lines.append(f"- **{name}** — {meaning}.")
    lines.append("")
    lines.append("## Negative control — proof a column can go red")
    lines.append("")
    lines.append(
        "A checker nobody has watched fail is decoration (the H2 lesson). Each row is the "
        "real wheel with one packaging defect planted in it, installed into a clean venv: "
        "the columns named under *must catch* have to fail, and the cell as a whole has to "
        "read FAIL. A mutant that installs green means the matrix measures nothing."
    )
    lines.append("")
    lines.append("| planted defect | column that must catch it | observed failures | verdict |")
    lines.append("|---|---|---|---|")
    for kind, desc, expect, observed, caught in controls:
        lines.append(
            f"| `{kind}`: {desc} | {', '.join(f'`{e}`' for e in expect)} | "
            f"{', '.join(f'`{o}`' for o in observed) or 'none — installed green'} | "
            f"{'caught' if caught else '**MISSED**'} |"
        )
    lines.append("")
    lines.append("## Findings")
    lines.append("")
    failures = [c for c in cells if not c.ok]
    if not failures:
        lines.append(
            "No cell failed a check. Every interpreter in the promise installs and runs the "
            "artefacts — the wheel **and** the sdist, with and without the `index` extra — and "
            "the sdist cells prove `package-data` survives the source distribution, which is the "
            "failure that would give someone on a platform with no prebuilt wheel an editor-less install."
        )
    else:
        lines.append("| interpreter | variant | failing check | what it printed |")
        lines.append("|---|---|---|---|")
        for cell in failures:
            for check in cell.checks:
                if not check.ok:
                    excerpt = check.detail.replace("|", "\\|").replace("\n", " ")[:300]
                    lines.append(f"| {cell.version} | {cell.variant} | `{check.name}` | `{excerpt}` |")
    # The PyPI page is the promise; compare what it claims with what was measured.
    meta = tomllib.loads(PYPROJECT.read_text())["project"]
    claimed = sorted(
        {
            minor
            for line in meta.get("classifiers", [])
            if "Programming Language :: Python :: 3." in line
            for minor in re.findall(r"3\.\d+", line)
        }
    )
    measured = sorted({".".join(c.version.split(".")[:2]) for c in cells if c.version != "?"})
    unclaimed = [minor for minor in measured if minor not in claimed]
    if unclaimed:
        lines.append("")
        lines.append(
            f"- **The PyPI classifiers stop at {claimed[-1] if claimed else 'nothing'}** while "
            f"{', '.join(unclaimed)} installs and runs every column above (`pyproject.toml` "
            "`classifiers`). A stranger on that interpreter reads the project page as unsupported. "
            "Filed as a queue item, not fixed here."
        )
    lines.append("")
    lines.append("## What this does not cover")
    lines.append("")
    lines.append(
        "- **Linux and Windows.** Every cell here is macOS arm64, the only OS this machine has. "
        "The per-platform wheel availability that actually breaks installs (ffmpeg binaries, "
        "`ctranslate2` manylinux/musl wheels) is untested; CI covers Linux CPython 3.11-3.13 for the "
        "*source* tree, not this matrix."
    )
    lines.append(
        "- **The `index` extra doing work.** The cells prove the import; none transcribes, because that "
        "downloads ~460 MB and needs ffmpeg decoding. `docs/index-degradation.md` covers accuracy, not install."
    )
    lines.append(
        "- **`pip install rein-video` from an index.** This installs a local wheel file; nothing here proves "
        "the PyPI artefact, which is unset (`PUBLISH_TO_PYPI` unset) and stays a `## Blocked on Ruturaj` item."
    )
    lines.append(
        "- **Upgrades, uninstalls, `--user`, pipx, uv tool install, editable installs.** One clean venv per cell."
    )
    lines.append(
        "- **`rein render` / `rein index` end-to-end.** They need ffmpeg and footage; the render path is "
        "covered by `scripts/smoke-e2e.sh`, the install path is this table."
    )
    lines.append("")
    lines.append("## Raw per-cell transcript")
    lines.append("")
    for cell in cells:
        lines.append(f"### {cell.version} · {cell.variant} — {'pass' if cell.ok else 'FAIL'}")
        lines.append("")
        for check in cell.checks:
            lines.append(f"- {'ok' if check.ok else 'FAIL'} `{check.name}`" + (f" — {check.detail}" if check.detail else ""))
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="H4 install matrix for the rein wheel")
    parser.add_argument("--python", action="append", default=[], metavar="3.11=/path/to/python",
                        help="pin an interpreter (repeatable); default: uv/PATH discovery for 3.11-3.14")
    parser.add_argument("--variants", default="wheel,wheel+index,sdist,sdist+index",
                        help="comma list from wheel, wheel+index, sdist, sdist+index")
    parser.add_argument("--work", default="", help="build/venv dir (default: a fresh dir under the scratch cache)")
    parser.add_argument("--report", default=str(ROOT / "docs" / "install-matrix.md"))
    parser.add_argument("--keep", action="store_true", help="keep the venvs after each cell")
    parser.add_argument("--no-control", action="store_true",
                        help="skip the negative control (three mutated wheels that must fail)")
    parser.add_argument("--json", default="",
                        help="where to write the machine-readable result (default: <work>/report.json)")
    parser.add_argument("--from-json", default="",
                        help="re-render the markdown report from a previous --json, without installing anything")
    args = parser.parse_args()

    if args.from_json:
        data = json.loads(Path(args.from_json).read_text())
        cells = [cell_from_dict(row) for row in data["cells"]]
        controls = [
            (row["kind"], row["desc"], tuple(row["expect"]), tuple(row["observed"]), bool(row["caught"]))
            for row in data.get("controls", [])
        ]
        report = render_report(
            cells, data["wanted"], Path(data["wheel"]), data["mach"], data["seconds"], controls
        )
        Path(args.report).write_text(report)
        log(f"[install-matrix] re-rendered {args.report} from {args.from_json}")
        return 0 if all(c.ok for c in cells) and all(row[4] for row in controls) else 2

    interps: list[tuple[str, str]] = []
    if args.python:
        for spec in args.python:
            minor, _, path = spec.partition("=")
            interps.append((minor, path or (find_python(minor) or "")))
    else:
        for minor in DEFAULT_PYTHONS:
            path = find_python(minor)
            if path:
                interps.append((minor, path))
            else:
                log(f"[install-matrix] no interpreter for {minor} — install it with: uv python install {minor}")

    wanted = tomllib.loads(PYPROJECT.read_text())["project"]["version"]
    specs = {
        "wheel": ("wheel", False),
        "wheel+index": ("wheel", True),
        "sdist": ("sdist", False),
        "sdist+index": ("sdist", True),
    }
    variants = [v.strip() for v in args.variants.split(",") if v.strip()]
    unknown = [v for v in variants if v not in specs]
    if unknown:
        log(f"[install-matrix] unknown variant(s): {', '.join(unknown)} — pick from {', '.join(specs)}")
        return 1

    base = Path(args.work) if args.work else Path(
        os.environ.get("TMPDIR", "/tmp")
    ) / f"rein-install-matrix-{time.strftime('%Y%m%d-%H%M%S')}"
    base.mkdir(parents=True, exist_ok=True)
    log(f"[install-matrix] work dir {base}")

    py = Path(sys.executable)
    wheel, sdist, why = build_artifacts(base, py)
    if wheel is None or sdist is None:
        log(f"[install-matrix] the artefacts did not build:\n{why}")
        return 1
    log(f"[install-matrix] built {wheel.name} and {sdist.name}")

    import platform

    mach = f"{platform.system()} {platform.release()} {platform.machine()}, python {platform.python_version()}"
    started = time.monotonic()
    cells: list[Cell] = []
    for minor, path in interps:
        for variant in variants:
            kind, extra = specs[variant]
            log(f"\n===== {minor} · {variant} =====")
            cell = check_cell(
                label=f"py{minor}",
                python=path,
                variant=variant,
                artifact=wheel if kind == "wheel" else sdist,
                extra=extra,
                wanted_version=wanted,
                work=base,
                keep=args.keep,
            )
            for check in cell.checks:
                log(f"  {'ok  ' if check.ok else 'FAIL'} {check.name}" + (f" — {check.detail.splitlines()[0] if check.detail else ''}"))
            cells.append(cell)

    seconds = time.monotonic() - started

    # Negative control: the same wheel with a packaging defect planted, so the
    # report can show the columns firing instead of asserting that they would.
    controls: list[tuple[str, str, tuple[str, ...], tuple[str, ...], bool]] = []
    if not args.no_control and interps:
        control_python = interps[-1][1]
        for kind, (desc, expect) in MUTANTS.items():
            log(f"\n===== control · {kind} =====")
            # pip refuses a wheel whose file name is not name-version-py3-none-any,
            # so the mutant keeps the real name in its own directory.
            mutant_dir = base / "mutants" / kind
            mutant = mutate_wheel(wheel, kind, mutant_dir / wheel.name)
            control_cell = check_cell(
                label=f"control-{kind}",
                python=control_python,
                variant="wheel",
                artifact=mutant,
                extra=False,
                wanted_version=wanted,
                work=base,
                keep=False,
            )
            observed = tuple(check.name for check in control_cell.checks if not check.ok)
            caught = all(name in observed for name in expect)
            (base / "logs").mkdir(exist_ok=True)
            (base / "logs" / f"control-{kind}.log").write_text(control_cell.log)
            log(f"  planted: {desc}")
            log(f"  expected to fail: {', '.join(expect)}")
            log(f"  observed failures: {', '.join(observed) or 'none'} -> {'caught' if caught else 'MISSED'}")
            controls.append((kind, desc, expect, observed, caught))

    report = render_report(cells, wanted, wheel, mach, seconds, controls)
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report)

    json_out = Path(args.json) if args.json else base / "report.json"
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(
        json.dumps(
            {
                "wanted": wanted,
                "wheel": wheel.name,
                "mach": mach,
                "seconds": seconds,
                "cells": [cell_to_dict(cell) for cell in cells],
                "controls": [
                    {"kind": k, "desc": d, "expect": list(e), "observed": list(o), "caught": c}
                    for k, d, e, o, c in controls
                ],
            },
            indent=2,
        )
    )

    logs = base / "logs"
    logs.mkdir(exist_ok=True)
    for cell in cells:
        (logs / f"{cell.interpreter}-{cell.variant}.log").write_text(cell.log)

    bad = [c for c in cells if not c.ok]
    missed = [row for row in controls if not row[4]]
    log(f"\n[install-matrix] {len(cells) - len(bad)}/{len(cells)} cells passed · report {out}")
    if controls:
        log(f"[install-matrix] negative control: {len(controls) - len(missed)}/{len(controls)} mutants caught")
    for cell in bad:
        fail = cell.first_failure
        assert fail is not None  # a failing cell always has one
        log(f"  FAIL {cell.version} · {cell.variant}: {fail.name} — {fail.detail.splitlines()[0] if fail.detail else ''}")
    for kind, _, expect, observed, _ in missed:
        log(f"  MISSED {kind}: expected {', '.join(expect)} to fail, observed {', '.join(observed) or 'none'}")
    return 2 if bad or missed else 0


if __name__ == "__main__":
    raise SystemExit(main())
