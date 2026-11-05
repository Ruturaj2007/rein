"""The workspace: an optional open project, the recent list, and the index job."""

import json
from pathlib import Path

import pytest

import rein.workspace as workspace_module
from rein.create import MUSIC_GAIN_DB
from rein.media import MediaError, MediaProbe
from rein.session import read_log
from rein.validator import validate
from rein.workspace import Job, Library, Workspace, WorkspaceError

PROBES = {
    "take-a.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "take-b.mp4": MediaProbe(duration=3.0, has_video=True, has_audio=True),
    "music.wav": MediaProbe(duration=8.0, has_video=False, has_audio=True),
}


def fake_probe(path: Path) -> MediaProbe:
    if path.name in PROBES:
        return PROBES[path.name]
    if path.suffix.lower() == ".mp4":
        return MediaProbe(duration=2.0, has_video=True, has_audio=True)
    if path.suffix.lower() == ".wav":
        return MediaProbe(duration=8.0, has_video=False, has_audio=True)
    raise MediaError(f"ffprobe failed for {path.name}: not media")


class FakePreview:
    """Stands in for the preview server's own state, which needs no project."""

    def __init__(self, path: Path):
        self.project_path = Path(path)
        self.base_dir = self.project_path.parent
        self.output = self.base_dir / ".rein" / "preview" / "preview.mp4"
        self.agent = None

    def snapshot(self) -> dict:
        return {
            "ok": True,
            "project": {"path": str(self.project_path)},
            "timeline": None,
            "preview": {"status": "idle", "url": None, "poster": None, "stale": False, "error": None},
        }


def make_workspace(tmp_path: Path, project: Path | None = None) -> Workspace:
    return Workspace(
        project,
        preview_factory=FakePreview,
        probe_fn=fake_probe,
        library=Library(tmp_path / "home"),
        default_dir=tmp_path / "films",
    )


def touch(path: Path, body: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


def footage(tmp_path: Path) -> list[Path]:
    incoming = tmp_path / "incoming"
    return [
        touch(incoming / "take-a.mp4"),
        touch(incoming / "take-b.mp4"),
        touch(incoming / "music.wav"),
    ]


# -- the library ---------------------------------------------------------


def test_library_remembers_newest_first(tmp_path):
    library = Library(tmp_path)
    one = touch(tmp_path / "one" / "project.json", b"{}")
    two = touch(tmp_path / "two" / "project.json", b"{}")
    library.remember(one)
    library.remember(two)
    assert [entry["path"] for entry in library.read()] == [
        str(two.resolve()),
        str(one.resolve()),
    ]
    # remembering again moves a project back to the front, without duplicating it
    library.remember(one)
    assert [entry["path"] for entry in library.read()] == [
        str(one.resolve()),
        str(two.resolve()),
    ]


def test_library_caps_and_forgets(tmp_path):
    library = Library(tmp_path)
    for index in range(15):
        library.remember(touch(tmp_path / f"p{index}" / "project.json", b"{}"))
    assert len(library.read()) == 12
    library.forget(tmp_path / "p14" / "project.json")
    assert not any("p14" in entry["path"] for entry in library.read())


def test_library_survives_a_broken_file(tmp_path):
    library = Library(tmp_path)
    library.path.parent.mkdir(parents=True, exist_ok=True)
    library.path.write_text("not json at all", encoding="utf-8")
    assert library.read() == []
    library.path.write_text(json.dumps({"projects": "nope"}), encoding="utf-8")
    assert library.read() == []
    library.path.write_text(json.dumps({"projects": [{"nope": 1}, {"path": "x/y.json"}]}), encoding="utf-8")
    entries = library.read()
    assert len(entries) == 1 and entries[0]["exists"] is False


def test_library_reports_a_moved_project_and_a_broken_one(tmp_path):
    library = Library(tmp_path)
    good = touch(tmp_path / "good" / "project.json")
    good.write_text(
        json.dumps({"name": "kept", "fps": 30, "width": 16, "height": 16, "tracks": []}),
        encoding="utf-8",
    )
    broken = touch(tmp_path / "broken" / "project.json", b"{ not json")
    library.remember(good)
    library.remember(broken)
    library.remember(touch(tmp_path / "gone" / "project.json"))
    (tmp_path / "gone" / "project.json").unlink()
    entries = {Path(entry["path"]).parent.name: entry for entry in library.read()}
    assert entries["good"]["exists"] is True and entries["good"]["name"] == "kept"
    assert entries["broken"]["exists"] is False
    assert entries["gone"]["exists"] is False


def test_library_is_silent_when_it_cannot_write(tmp_path):
    library = Library(tmp_path / "home")
    (tmp_path / "home" / ".rein").mkdir(parents=True)
    (tmp_path / "home" / ".rein" / "recent.json").mkdir()  # a directory, not a file
    library.remember(touch(tmp_path / "p" / "project.json"))  # must not raise
    assert library.read() == []


# -- the job -------------------------------------------------------------


def test_job_runs_and_reports():
    job = Job()
    assert job.snapshot()["running"] is False

    def target(emit):
        emit("one")
        emit("two")
        return {"indexed": 2}

    assert job.start("index", target) is True
    snapshot = job.snapshot()
    for _ in range(200):
        snapshot = job.snapshot()
        if snapshot["done"]:
            break
        import time

        time.sleep(0.01)
    assert snapshot["done"] and snapshot["error"] is None
    assert snapshot["lines"] == ["one", "two"]
    assert snapshot["result"] == {"indexed": 2}
    assert snapshot["name"] == "index" and snapshot["started"] and snapshot["finished"]


def test_job_reports_a_failure_and_only_runs_one_at_a_time():
    import threading

    job = Job()
    release = threading.Event()

    def slow(emit):
        emit("working")
        release.wait(timeout=5)
        return {}

    assert job.start("index", slow) is True
    assert job.start("index", slow) is False  # already running
    release.set()
    for _ in range(200):
        if job.snapshot()["done"]:
            break
        import time

        time.sleep(0.01)

    def explode(emit):
        raise OSError("no room")

    assert job.start("index", explode) is True
    snapshot = job.snapshot()
    for _ in range(200):
        snapshot = job.snapshot()
        if snapshot["done"]:
            break
        import time

        time.sleep(0.01)
    assert snapshot["error"] == "OSError: no room"


def test_job_keeps_a_bounded_tail():
    job = Job()
    for number in range(Job.TAIL + 20):
        job.line(f"line {number}")
    lines = job.snapshot()["lines"]
    assert len(lines) == Job.TAIL
    assert lines[-1] == f"line {Job.TAIL + 19}"


# -- the workspace -------------------------------------------------------


def test_a_workspace_can_have_nothing_open(tmp_path):
    space = make_workspace(tmp_path)
    snapshot = space.snapshot()
    assert snapshot["project"] is None
    assert snapshot["workspace"]["open"] is False
    assert snapshot["workspace"]["recents"] == []
    assert snapshot["workspace"]["default_dir"] == str(tmp_path / "films")


def test_open_and_close(tmp_path):
    path, _ = _make_project(tmp_path)
    space = make_workspace(tmp_path)
    opened = space.open_project(path)
    assert opened["project"] == str(path.resolve())
    assert space.is_open and space.project_path == path
    assert space.snapshot()["workspace"]["open"] is True
    assert [entry["path"] for entry in space.snapshot()["workspace"]["recents"]] == [
        str(path.resolve())
    ]

    # a folder is enough: the project file inside it is found
    space.close_project()
    assert space.is_open is False
    space.open_project(path.parent)
    assert space.project_path == path


def test_open_refuses_what_is_not_a_project(tmp_path):
    space = make_workspace(tmp_path)
    with pytest.raises(WorkspaceError) as caught:
        space.open_project(tmp_path / "nowhere" / "project.json")
    assert caught.value.code == "PROJECT_NOT_FOUND"

    broken = touch(tmp_path / "broken" / "project.json", b"{ nope")
    with pytest.raises(WorkspaceError) as caught:
        space.open_project(broken)
    assert caught.value.code == "PROJECT_UNREADABLE"
    assert space.is_open is False


def test_a_bad_path_on_startup_still_serves(tmp_path):
    space = Workspace(
        tmp_path / "missing" / "project.json",
        preview_factory=FakePreview,
        probe_fn=fake_probe,
        library=Library(tmp_path / "home"),
    )
    snapshot = space.snapshot()
    assert snapshot["project"] is None
    assert snapshot["workspace"]["error"]["code"] == "PROJECT_NOT_FOUND"


def _make_project(tmp_path: Path, name: str = "film"):
    from rein.create import create_project

    files = footage(tmp_path)
    return create_project(
        tmp_path / name, files=files, probe_fn=fake_probe, **{}
    )


def test_create_makes_the_folder_and_opens_it(tmp_path):
    space = make_workspace(tmp_path)
    result = space.create(directory=tmp_path / "films", name="cut-01", fps=24, width=1080, height=1920)
    project_path = Path(result["created"])
    assert project_path == tmp_path / "films" / "cut-01" / "project.json"
    assert project_path.exists()
    assert space.project_path == project_path
    project = json.loads(project_path.read_text(encoding="utf-8"))
    assert project["name"] == "cut-01"
    assert (project["fps"], project["width"], project["height"]) == (24, 1080, 1920)
    assert project["media"] == [] and project["tracks"] == []
    # creating is not an edit: the log starts empty and there is nothing to undo
    assert read_log(project_path) == []


@pytest.mark.parametrize(
    "payload,code",
    [
        ({"name": "  "}, "NO_NAME"),
        ({"name": "x", "fps": "fast"}, "BAD_ARGS"),
        ({"name": "x", "fps": 0}, "BAD_ARGS"),
        ({"name": "x", "width": 1081, "height": 1080}, "BAD_ARGS"),
        ({"name": "x", "width": 8, "height": 1080}, "BAD_ARGS"),
    ],
)
def test_create_refuses_nonsense(tmp_path, payload, code):
    space = make_workspace(tmp_path)
    with pytest.raises(WorkspaceError) as caught:
        space.create(directory=tmp_path / "films", **payload)
    assert caught.value.code == code
    assert space.is_open is False


def test_create_refuses_to_clobber(tmp_path):
    space = make_workspace(tmp_path)
    space.create(directory=tmp_path / "films", name="cut-01")
    with pytest.raises(WorkspaceError) as caught:
        space.create(directory=tmp_path / "films", name="cut-01")
    assert caught.value.code == "PROJECT_EXISTS"


def test_import_needs_a_project(tmp_path):
    space = make_workspace(tmp_path)
    with pytest.raises(WorkspaceError) as caught:
        space.import_files([tmp_path / "take-a.mp4"])
    assert caught.value.code == "NO_PROJECT"


def test_import_brings_files_in_and_logs_them(tmp_path):
    space = make_workspace(tmp_path)
    space.create(directory=tmp_path / "films", name="cut-01")
    incoming = footage(tmp_path)
    result = space.import_files(incoming)

    assert [item["id"] for item in result["added"]] == ["take-a", "take-b", "music"]
    assert result["refused"] == []
    records = read_log(space.project_path)
    assert [record["op"] for record in records] == ["batch", "batch", "batch"]

    project_path = space.project_path
    report = validate(
        __import__("rein.project", fromlist=["load_project"]).load_project(project_path),
        project_path.parent,
        probe_fn=fake_probe,
    )
    assert report.ok
    clips = report.resolved.tracks["v1"]
    assert [clip.clip_id for clip in clips] == ["take-a", "take-b"]
    assert report.resolved.tracks["a1"][0].gain_db == MUSIC_GAIN_DB


def test_import_refuses_a_file_it_cannot_read(tmp_path):
    space = make_workspace(tmp_path)
    space.create(directory=tmp_path / "films", name="cut-01")
    junk = touch(tmp_path / "incoming" / "notes.txt")
    result = space.import_files([junk])
    assert result["added"] == []
    assert result["refused"][0]["error"]["code"] == "MEDIA_UNREADABLE"
    assert read_log(space.project_path) == []


def test_first_cut_relays_what_is_imported(tmp_path):
    space = make_workspace(tmp_path)
    space.create(directory=tmp_path / "films", name="cut-01")
    space.import_files(footage(tmp_path))
    before = len(read_log(space.project_path))

    result = space.first_cut()
    assert result["ok"] and result["clips"] == 3
    records = read_log(space.project_path)
    assert len(records) == before + 1          # one edit, not one per track
    assert records[-1]["op"] == "batch"
    assert "first cut" in records[-1]["note"]


def test_index_runs_as_a_job(tmp_path, monkeypatch):
    seen: dict = {}

    def fake_index(project_path, *, force=False, progress=None):
        seen["path"] = Path(project_path)
        seen["force"] = force
        progress("transcribing take-a")
        progress("beats")
        return {"indexed": [{"id": "take-a"}], "skipped": [], "db": "x", "elapsed_s": 0.1}

    monkeypatch.setattr(workspace_module, "index_project", fake_index)

    space = make_workspace(tmp_path)
    space.create(directory=tmp_path / "films", name="cut-01")
    started = space.start_index()
    assert started["ok"] is True

    import time

    snapshot = space.snapshot()["workspace"]["job"]
    for _ in range(200):
        snapshot = space.snapshot()["workspace"]["job"]
        if snapshot["done"]:
            break
        time.sleep(0.01)
    assert snapshot["error"] is None
    assert snapshot["lines"] == ["transcribing take-a", "beats"]
    assert seen["path"] == space.project_path and seen["force"] is False

    # the state poll carries the job, so the page needs no second endpoint
    assert space.snapshot()["workspace"]["job"]["result"]["indexed"][0]["id"] == "take-a"


def test_index_needs_a_project(tmp_path):
    space = make_workspace(tmp_path)
    with pytest.raises(WorkspaceError) as caught:
        space.start_index()
    assert caught.value.code == "NO_PROJECT"
