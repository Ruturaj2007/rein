import json
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

import rein.preview as preview
from rein.indexer import SCHEMA_VERSION, connect, db_path
from rein.media import probe as default_probe
from rein.preview import PreviewState, create_server
from rein.render import RenderError
from rein.session import EditSession, read_log

PROJECT = {
    "name": "preview-test",
    "fps": 10,
    "width": 160,
    "height": 90,
    "media": [
        {"id": "a", "path": "a.mp4", "kind": "video"},
        {"id": "m", "path": "m.wav", "kind": "audio"},
    ],
    "markers": [{"name": "mid", "at": "0.5s"}],
    "tracks": [
        {
            "id": "v1",
            "kind": "video",
            "clips": [
                {
                    "kind": "video",
                    "id": "c1",
                    "media": "a",
                    "source_out": "1s",
                    "timeline_start": "0s",
                }
            ],
        },
        {
            "id": "a1",
            "kind": "audio",
            "clips": [
                {
                    "kind": "audio",
                    "id": "m1",
                    "media": "m",
                    "source_out": "1s",
                    "timeline_start": "0s",
                    "gain_db": -18,
                }
            ],
        },
    ],
}


def ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    directory = tmp_path_factory.mktemp("preview-media")
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10:duration=1",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        str(directory / "a.mp4"),
    )
    ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=4",
        "-c:a", "pcm_s16le",
        str(directory / "m.wav"),
    )
    return directory


@pytest.fixture
def project_path(media, tmp_path):
    path = tmp_path / "project.json"
    path.write_text(json.dumps(PROJECT, indent=2))
    for name in ("a.mp4", "m.wav"):
        (tmp_path / name).symlink_to(media / name)
    return path


@pytest.fixture
def server(project_path):
    httpd, _state = create_server(project_path, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield base
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


def get(url: str, headers: dict | None = None):
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read()


def state(base: str) -> dict:
    status, _headers, body = get(f"{base}/api/state")
    assert status == 200
    return json.loads(body)


def wait_for(base: str, predicate, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snapshot = state(base)
        if predicate(snapshot):
            return snapshot
        time.sleep(0.2)
    raise AssertionError(f"condition not met; last state: {json.dumps(state(base))[:800]}")


def post(base: str, path: str, payload: dict, headers: dict | None = None):
    request = urllib.request.Request(
        base + path,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, {"raw": raw.decode("utf-8", "replace")}


def seed_silences(base: Path, pauses: list[tuple[int, int]], media: str = "a") -> None:
    """A usable index with just the pause list the cutter reads."""
    conn = connect(db_path(base))
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    conn.executemany(
        "INSERT INTO silences(media_id, start_ms, end_ms) VALUES(?, ?, ?)",
        [(media, start, end) for start, end in pauses],
    )
    conn.commit()
    conn.close()


def seed_words(base: Path, words: list[tuple[int, int, str]], media: str = "a") -> None:
    """Flag filler words in the index the way the transcriber would."""
    conn = connect(db_path(base))
    conn.executemany(
        "INSERT INTO words(media_id, idx, start_ms, end_ms, text, norm, is_filler) "
        "VALUES(?, ?, ?, ?, ?, ?, 1)",
        [
            (media, index, start, end, text, text.lower())
            for index, (start, end, text) in enumerate(words)
        ],
    )
    conn.commit()
    conn.close()


def test_cut_endpoint_tightens_and_logs(server, project_path):
    seed_silences(project_path.parent, [(300, 700)])

    status, result = post(server, "/api/cut", {"track": "v1"})
    assert status == 200, result
    assert result["cut"]["seconds_removed"] == 0.6
    video = [t for t in json.loads(project_path.read_text())["tracks"] if t["id"] == "v1"][0]
    assert [clip["id"] for clip in video["clips"]] == ["c1", "c1s1"]

    record = read_log(project_path)[-1]
    assert record["op"] == "replace_clips"
    assert record["author"] == "human"
    assert state(server)["ops"][0]["note"] == "cut 0.6 s of dead air from 1 clip on v1"

    status, refused = post(server, "/api/cut", {"clip_id": "c1"})
    assert status == 400


def test_cut_endpoint_fillers_cuts_the_flagged_words(server, project_path):
    seed_silences(project_path.parent, [])
    seed_words(project_path.parent, [(300, 500, "uh")])

    status, result = post(server, "/api/cut", {"track": "v1", "what": "fillers"})
    assert status == 200, result
    assert result["cut"]["seconds_removed"] == 0.2
    assert '("uh")' in result["note"]

    snapshot = state(server)
    assert snapshot["ops"][0]["note"] == 'cut 0.2 s of filler words from 1 clip on v1 ("uh")'
    assert [clip["id"] for clip in snapshot["timeline"]["tracks"][0]["clips"]] == ["c1", "c1s1"]


def test_cut_endpoint_refuses_an_unknown_kind(server, project_path):
    seed_silences(project_path.parent, [(300, 700)])
    status, result = post(server, "/api/cut", {"track": "v1", "what": "shots"})
    assert status == 400
    assert read_log(project_path) == []


def test_state_with_a_project_open(server):
    snapshot = state(server)
    assert snapshot["project"]["name"] == "preview-test"
    assert snapshot["preview"]["status"] in {"rendering", "ready"}
    assert snapshot["issues"]["errors"] == []


def test_proxy_render_becomes_ready(server):
    snapshot = wait_for(server, lambda s: s["preview"]["status"] == "ready")
    assert snapshot["timeline"]["duration"] == 1.0
    assert snapshot["preview"]["url"]

    status, headers, body = get(server + snapshot["preview"]["url"])
    assert status == 200
    assert headers["Content-Type"] == "video/mp4"
    assert len(body) > 1000

    ranged_status, ranged_headers, ranged = get(
        server + snapshot["preview"]["url"], {"Range": "bytes=0-99"}
    )
    assert ranged_status == 206
    assert ranged_headers["Content-Range"] == f"bytes 0-99/{len(body)}"
    assert len(ranged) == 100


def test_render_refreshes_after_edit(server, project_path):
    first = wait_for(server, lambda s: s["preview"]["status"] == "ready")
    old_url = first["preview"]["url"]

    data = json.loads(project_path.read_text())
    data["tracks"][0]["clips"][0]["source_out"] = "0.5s"
    project_path.write_text(json.dumps(data, indent=2))

    wait_for(server, lambda s: s["preview"]["status"] == "ready" and s["preview"]["url"] != old_url)
    latest = state(server)
    assert latest["timeline"]["duration"] == 0.5
    assert latest["preview"]["stale"] is False


def test_failed_render_is_reported(project_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RenderError("synthetic render failure")

    monkeypatch.setattr("rein.preview.render", boom)
    state = PreviewState(project_path)

    deadline = time.time() + 10
    while time.time() < deadline:
        snapshot = state.snapshot()
        if snapshot["preview"]["status"] != "rendering":
            break
        time.sleep(0.1)
    assert snapshot["preview"]["status"] == "error"
    assert "synthetic render failure" in snapshot["preview"]["error"]
    assert snapshot["preview"]["stale"] is False


def test_two_servers_on_one_project_keep_separate_proxies(project_path):
    """A second editor on one project must not overwrite the first's proxy.

    The proxy is one file per project, so a leftover server used to clobber the
    snapshot the live one was streaming (P3, 2026-11-29). Keying each server's
    snapshot to the port it bound keeps the two apart.
    """
    servers = [create_server(project_path, "127.0.0.1", 0) for _ in range(2)]
    threads = []
    try:
        for httpd, _workspace in servers:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            threads.append(thread)
        for httpd, _workspace in servers:
            base = f"http://127.0.0.1:{httpd.server_address[1]}"
            wait_for(base, lambda s: s["preview"]["status"] == "ready")

        outputs = [workspace.preview.output for _httpd, workspace in servers]
        assert outputs[0] != outputs[1]
        for (httpd, _workspace), path in zip(servers, outputs):
            assert path.parent.name == str(httpd.server_address[1])
            assert path.exists() and path.stat().st_size > 0
    finally:
        for httpd, _workspace in servers:
            httpd.shutdown()
            httpd.server_close()
        for thread in threads:
            thread.join(timeout=5)


def test_preview_state_without_a_namespace_keeps_the_legacy_path(project_path):
    """A bare PreviewState (no serving port) is unchanged."""
    project = PreviewState(project_path)
    assert project.namespace == ""
    assert project.output == project.base_dir / ".rein" / "preview" / "preview.mp4"


def test_invalid_project_is_reported(server, project_path):
    wait_for(server, lambda s: s["preview"]["status"] == "ready")
    project_path.write_text("{broken")

    snapshot = wait_for(server, lambda s: s["preview"]["status"] == "invalid")
    assert snapshot["ok"] is False
    assert snapshot["issues"]["errors"][0]["code"] == "PROJECT_UNREADABLE"


def test_edit_endpoint_applies_and_logs_human(server, project_path):
    wait_for(server, lambda s: s["preview"]["status"] == "ready")
    status, result = post(
        server,
        "/api/edit",
        {
            "op": "trim_clip",
            "args": {"track": "v1", "clip_id": "c1", "source_out": "0.5s"},
        },
    )
    assert status == 200, result
    assert result["ok"] is True

    data = json.loads(project_path.read_text())
    assert data["tracks"][0]["clips"][0]["source_out"] == "0.5s"
    records = read_log(project_path)
    assert records[-1]["op"] == "trim_clip"
    assert records[-1]["author"] == "human"


def test_edit_endpoint_sets_a_transition_on_a_cut(server, project_path):
    wait_for(server, lambda s: s["preview"]["status"] == "ready")
    for payload in (
        {
            "op": "trim_clip",
            "args": {"track": "v1", "clip_id": "c1", "source_out": "0.8s"},
        },
        {
            "op": "add_clip",
            "args": {
                "track": "v1",
                "clip": {
                    "kind": "video",
                    "id": "c2",
                    "media": "a",
                    "source_in": "0.2s",
                    "source_out": "1s",
                    "timeline_start": "0.8s",
                },
            },
        },
        {
            "op": "set_transition",
            "args": {"track": "v1", "clip_id": "c2", "transition_in": 0.4},
        },
    ):
        status, result = post(server, "/api/edit", payload)
        assert status == 200 and result["ok"], result

    data = json.loads(project_path.read_text())
    c2 = data["tracks"][0]["clips"][1]
    assert (c2["transition_in"], c2["transition_kind"]) == (0.4, "dissolve")
    assert result["timeline"]["duration"] == 1.6
    c2_view = [
        clip
        for track in result["timeline"]["tracks"]
        if track["id"] == "v1"
        for clip in track["clips"]
        if clip["id"] == "c2"
    ][0]
    assert (c2_view["transition_in"], c2_view["transition_kind"]) == (0.4, "dissolve")
    assert [record["op"] for record in read_log(project_path)] == [
        "trim_clip",
        "add_clip",
        "set_transition",
    ]


def test_edit_endpoint_places_an_overlay(server, project_path):
    wait_for(server, lambda s: s["preview"]["status"] == "ready")
    data = json.loads(project_path.read_text())
    data["tracks"].insert(1, {"id": "v2", "kind": "video", "clips": []})
    project_path.write_text(json.dumps(data, indent=2))
    wait_for(
        server,
        lambda s: any(track["id"] == "v2" for track in s["timeline"]["tracks"]),
    )

    for payload in (
        {
            "op": "add_clip",
            "args": {
                "track": "v2",
                "clip": {
                    "kind": "video",
                    "id": "o1",
                    "media": "a",
                    "source_out": "0.5s",
                    "timeline_start": "0.2s",
                    "x": 40,
                    "y": 20,
                    "scale": 0.5,
                    "opacity": 0.8,
                },
            },
        },
        {
            "op": "set_layout",
            "args": {"track": "v2", "clip_id": "o1", "x": 24, "opacity": 0.5},
        },
    ):
        status, result = post(server, "/api/edit", payload)
        assert status == 200 and result["ok"], result

    data = json.loads(project_path.read_text())
    overlay = next(track for track in data["tracks"] if track["id"] == "v2")["clips"][0]
    assert (overlay["x"], overlay["y"], overlay["scale"], overlay["opacity"]) == (
        24, 20, 0.5, 0.5,
    )
    view = [
        clip
        for track in result["timeline"]["tracks"]
        if track["id"] == "v2"
        for clip in track["clips"]
    ][0]
    assert (view["x"], view["y"], view["scale"], view["opacity"]) == (24, 20, 0.5, 0.5)
    assert [record["op"] for record in read_log(project_path)] == [
        "add_clip",
        "set_layout",
    ]


def test_edit_endpoint_refuses_invalid_edit(server, project_path):
    wait_for(server, lambda s: s["preview"]["status"] == "ready")
    before = project_path.read_text()
    status, result = post(
        server,
        "/api/edit",
        {
            "op": "trim_clip",
            "args": {"track": "v1", "clip_id": "c1", "source_out": "9s"},
        },
    )
    assert status == 409
    assert result["ok"] is False
    assert result["error"]["code"] == "SOURCE_OUT_OF_BOUNDS"
    assert project_path.read_text() == before


def test_edit_endpoint_rejects_other_origins(server, project_path):
    before = project_path.read_text()
    status, _result = post(
        server,
        "/api/edit",
        {"op": "trim_clip", "args": {"track": "v1", "clip_id": "c1"}},
        headers={"Origin": "http://evil.example"},
    )
    assert status == 403
    assert project_path.read_text() == before


def test_rebind_request_cannot_edit(server, project_path):
    """Under DNS rebinding Origin and Host agree; only the Host allowlist holds."""
    before = project_path.read_text()
    status, _result = post(
        server,
        "/api/edit",
        {"op": "trim_clip", "args": {"track": "v1", "clip_id": "c1", "source_out": "0.5s"}},
        headers={"Host": "evil.example", "Origin": "http://evil.example"},
    )
    assert status == 403
    assert project_path.read_text() == before


def test_rebind_request_cannot_post_payload(server, project_path):
    before = project_path.read_text()
    status, _result = post(
        server,
        "/api/cut",
        {"what": "silences", "track": "v1"},
        headers={"Host": "evil.example", "Origin": "http://evil.example"},
    )
    assert status == 403
    assert project_path.read_text() == before


def test_loopback_host_header_still_edits(server, project_path):
    host = urllib.parse.urlsplit(server).netloc
    status, result = post(
        server,
        "/api/edit",
        {"op": "trim_clip", "args": {"track": "v1", "clip_id": "c1", "source_out": "0.5s"}},
        headers={"Host": host, "Origin": f"http://{host}"},
    )
    assert status == 200, result
    assert json.loads(project_path.read_text())["tracks"][0]["clips"][0]["source_out"] == "0.5s"


@pytest.mark.parametrize(
    "value",
    [
        "127.0.0.1",
        "127.0.0.1:8765",
        "localhost",
        "localhost:8901",
        "LOCALHOST:8901",
        "[::1]",
        "[::1]:8765",
    ],
)
def test_host_allowlist_accepts_loopback_names(value):
    assert preview._host_allowed(value)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "evil.example",
        "evil.example:8765",
        "127.0.0.1.evil.example",
        "evil.example@127.0.0.1",
        "127.0.0.1:notaport",
        "127.0.0.1:99999",
        "127.0.0.1/path",
        "0.0.0.0",
        "[::]",
    ],
)
def test_host_allowlist_rejects_other_names(value):
    assert not preview._host_allowed(value)


def test_undo_endpoint_restores_last_edit(server, project_path):
    wait_for(server, lambda s: s["preview"]["status"] == "ready")
    status, result = post(
        server,
        "/api/edit",
        {
            "op": "trim_clip",
            "args": {"track": "v1", "clip_id": "c1", "source_out": "0.5s"},
        },
    )
    assert status == 200 and result["ok"]

    status, result = post(server, "/api/undo", {})
    assert status == 200, result
    assert result["ok"] is True
    data = json.loads(project_path.read_text())
    assert data["tracks"][0]["clips"][0]["source_out"] == "1s"
    records = read_log(project_path)
    assert [record["op"] for record in records] == ["trim_clip", "trim_clip"]
    assert all(record["author"] == "human" for record in records)


def test_undo_endpoint_steps_back_instead_of_toggling(server, project_path):
    wait_for(server, lambda s: s["preview"]["status"] == "ready")
    for source_out in ("0.8s", "0.6s"):
        status, result = post(
            server,
            "/api/edit",
            {"op": "trim_clip", "args": {"track": "v1", "clip_id": "c1", "source_out": source_out}},
        )
        assert status == 200 and result["ok"], result

    assert json.loads(project_path.read_text())["tracks"][0]["clips"][0]["source_out"] == "0.6s"

    status, result = post(server, "/api/undo", {})
    assert status == 200, result
    bounds = json.loads(project_path.read_text())["tracks"][0]["clips"][0]["source_out"]
    assert bounds == "0.8s", bounds

    status, result = post(server, "/api/undo", {})
    assert status == 200, result
    assert json.loads(project_path.read_text())["tracks"][0]["clips"][0]["source_out"] == "1s"

    snapshot = state(server)
    assert snapshot["can_undo"] is False
    assert [op["undoes"] for op in snapshot["ops"][:2]] == [1, 2]
    assert [op["rolled_back"] for op in snapshot["ops"][2:4]] == [True, True]
    assert snapshot["ops"][0]["rolled_back"] is False

    status, refused = post(server, "/api/undo", {})
    assert status == 409
    assert refused["error"]["code"] == "NOTHING_TO_UNDO"


def test_edit_endpoint_rejects_bad_json(server):
    request = urllib.request.Request(
        server + "/api/edit",
        data=b"{not json",
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as info:
        urllib.request.urlopen(request, timeout=10)
    assert info.value.code == 400


def fake_agent_runner(
    project_path,
    prompt,
    *,
    client,
    approve,
    author,
    on_event,
    probe_fn=default_probe,
):
    on_event({"step": 1, "tool": "get_timeline", "args": {}, "ok": True})
    args = {"track": "v1", "clip_id": "c1", "timeline_start": "0.2s"}
    if not approve("move_clip", args):
        return {"ok": True, "summary": "declined; nothing changed", "steps": 1, "events": []}
    session = EditSession(project_path, author=author, probe_fn=probe_fn)
    result = session.apply("move_clip", args)
    on_event({"step": 2, "tool": "move_clip", "args": args, "ok": result["ok"]})
    return {"ok": True, "summary": "moved c1", "steps": 2, "events": []}


@pytest.fixture
def agent_server(project_path, monkeypatch):
    # The agent run builds a client before it calls the runner, so a key has to
    # exist even though the runner is faked here: without one the run fails with
    # AGENT_NO_KEY before it can ask for approval. State the precondition rather
    # than inheriting whatever the developer's shell happens to export.
    monkeypatch.setenv("TOKENHARBOR_API_KEY", "test-key")
    project_path.parent.joinpath(".env").write_text("")
    httpd, state_obj = create_server(project_path, "127.0.0.1", 0)
    state_obj.agent._runner = fake_agent_runner
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield base
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


def test_agent_waits_for_approval_then_applies(agent_server, project_path):
    status, result = post(agent_server, "/api/agent", {"prompt": "move c1 later"})
    assert status == 200, result
    assert result["ok"] is True

    snapshot = wait_for(agent_server, lambda s: s["agent"]["status"] == "waiting")
    assert snapshot["agent"]["pending"]["op"] == "move_clip"
    assert snapshot["agent"]["events"][0]["tool"] == "get_timeline"

    status, result = post(agent_server, "/api/agent/decision", {"decision": "y"})
    assert status == 200, result
    snapshot = wait_for(agent_server, lambda s: s["agent"]["status"] == "done")
    assert snapshot["agent"]["summary"] == "moved c1"
    assert snapshot["agent"]["pending"] is None

    data = json.loads(project_path.read_text())
    assert data["tracks"][0]["clips"][0]["timeline_start"] == "0.2s"
    assert read_log(project_path)[-1]["author"] == "agent"


def test_agent_declined_edit_is_not_applied(agent_server, project_path):
    status, _result = post(agent_server, "/api/agent", {"prompt": "move c1 later"})
    assert status == 200
    wait_for(agent_server, lambda s: s["agent"]["status"] == "waiting")

    status, result = post(agent_server, "/api/agent/decision", {"decision": "n"})
    assert status == 200, result
    snapshot = wait_for(agent_server, lambda s: s["agent"]["status"] == "done")
    assert snapshot["agent"]["summary"].startswith("declined")
    assert read_log(project_path) == []
    assert json.loads(project_path.read_text())["tracks"][0]["clips"][0]["timeline_start"] == "0s"


def test_agent_start_rejects_cross_origin(agent_server):
    status, _result = post(
        agent_server,
        "/api/agent",
        {"prompt": "move c1"},
        headers={"Origin": "http://evil.example"},
    )
    assert status == 403


def test_agent_start_requires_prompt(agent_server):
    status, result = post(agent_server, "/api/agent", {"prompt": "   "})
    assert status == 409
    assert result["error"]["code"] == "BAD_ARGS"


def test_comment_endpoints_and_state(server):
    status, result = post(server, "/api/comment", {"at": 0.4, "text": "tighten this cut"})
    assert status == 200, result
    assert result["comment"]["id"] == "n1"
    assert result["comment"]["author"] == "human"

    snapshot = state(server)
    assert [note["text"] for note in snapshot["comments"]] == ["tighten this cut"]

    status, result = post(server, "/api/comment/resolve", {"id": "n1"})
    assert status == 200, result
    assert state(server)["comments"][0]["resolved"] is True

    status, result = post(server, "/api/comment/resolve", {"id": "n1", "resolved": False})
    assert status == 200
    assert state(server)["comments"][0]["resolved"] is False


def test_comment_endpoint_refuses_empty_text(server):
    status, result = post(server, "/api/comment", {"at": 0.4, "text": "  "})
    assert status == 409
    assert result["error"]["code"] == "BAD_ARGS"


def test_comment_endpoint_refuses_unknown_id(server):
    status, result = post(server, "/api/comment/resolve", {"id": "nope"})
    assert status == 409
    assert result["error"]["code"] == "NO_COMMENT"


@pytest.fixture
def app_dist_dir(tmp_path, monkeypatch):
    root = tmp_path / "app-dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<title>rein app</title>")
    (root / "assets" / "main.js").write_text("console.log('rein')")
    monkeypatch.setattr(preview, "app_dist", lambda: root)
    return root


def test_app_redirects_to_trailing_slash(server):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    with pytest.raises(urllib.error.HTTPError) as info:
        opener.open(f"{server}/app", timeout=10)
    assert info.value.code == 302
    assert info.value.headers["Location"] == "/app/"


def test_app_serves_index_and_hashed_assets(server, app_dist_dir):
    status, headers, body = get(f"{server}/app/")
    assert status == 200
    assert body == b"<title>rein app</title>"
    assert headers["Content-Type"].startswith("text/html")
    assert headers["Cache-Control"] == "no-store"

    status, headers, body = get(f"{server}/app/assets/main.js")
    assert status == 200
    assert body == b"console.log('rein')"
    assert headers["Content-Type"].startswith("text/javascript")
    assert "immutable" in headers["Cache-Control"]


def test_app_shell_fallback_but_assets_404(server, app_dist_dir):
    status, _headers, body = get(f"{server}/app/projects/current")
    assert status == 200
    assert body == b"<title>rein app</title>"

    status, _headers, _body = get(f"{server}/app/assets/missing.js")
    assert status == 404


def test_app_reports_missing_build(server, monkeypatch):
    monkeypatch.setattr(preview, "app_dist", lambda: None)
    status, _headers, body = get(f"{server}/app/")
    assert status == 503
    assert b"npm run build" in body


# -- the front door: a workspace with nothing open, and the routes that fill it


BOUNDARY = "----rein-preview-test"


def fake_probe(path: Path):
    """A probe for the front-door tests: no ffmpeg, just a suffix."""
    from rein.media import MediaError, MediaProbe

    if path.suffix.lower() == ".mp4":
        return MediaProbe(duration=2.0, has_video=True, has_audio=True)
    if path.suffix.lower() == ".wav":
        return MediaProbe(duration=8.0, has_video=False, has_audio=True)
    raise MediaError(f"ffprobe failed for {path.name}: not media")


def multipart(parts: list[tuple[str, bytes]]) -> tuple[bytes, str]:
    body = b""
    for filename, payload in parts:
        body += f"--{BOUNDARY}\r\n".encode()
        body += (
            f'Content-Disposition: form-data; name="files"; filename="{filename}"\r\n'
        ).encode()
        body += b"Content-Type: application/octet-stream\r\n\r\n" + payload + b"\r\n"
    body += f"--{BOUNDARY}--\r\n".encode()
    return body, f"multipart/form-data; boundary={BOUNDARY}"


def upload(base: str, parts: list[tuple[str, bytes]]):
    body, content_type = multipart(parts)
    request = urllib.request.Request(
        base + "/api/import", data=body, method="POST", headers={"Content-Type": content_type}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw, status = response.read(), response.status
    except urllib.error.HTTPError as exc:
        raw, status = exc.read(), exc.code
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, {"raw": raw.decode("utf-8", "replace")}


@pytest.fixture
def space(tmp_path):
    """A server with no project open: the app starts on the start screen."""
    from rein.workspace import Library

    httpd, workspace = preview.create_server(
        None, "127.0.0.1", 0, probe_fn=fake_probe, library=Library(tmp_path / "home")
    )
    workspace.default_dir = tmp_path / "films"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", workspace, tmp_path
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_state_without_a_project(space):
    base, _workspace, _tmp = space
    snapshot = state(base)
    assert snapshot["project"] is None
    assert snapshot["workspace"]["open"] is False
    assert snapshot["workspace"]["recents"] == []
    assert snapshot["workspace"]["default_dir"].endswith("films")
    assert snapshot["workspace"]["job"]["running"] is False


def test_project_routes_refuse_when_nothing_is_open(space):
    base, _workspace, _tmp = space
    for path, payload in (
        ("/api/edit", {"op": "remove_clip", "args": {"track": "v1", "clip_id": "c1"}}),
        ("/api/undo", {}),
        ("/api/first-cut", {}),
        ("/api/index", {}),
        ("/api/agent", {"prompt": "go"}),
    ):
        status, result = post(base, path, payload)
        assert status == 409, (path, result)
        assert result["error"]["code"] == "NO_PROJECT", (path, result)
    status, _headers, _body = get(f"{base}/preview.mp4")
    assert status == 409


def test_create_a_project_from_the_start_screen(space):
    base, workspace, tmp = space
    status, result = post(
        base,
        "/api/project/new",
        {"name": "cut-01", "directory": str(tmp / "films"), "fps": 24, "width": 1080, "height": 1920},
    )
    assert status == 200, result
    project_path = Path(result["created"])
    assert project_path == tmp / "films" / "cut-01" / "project.json"
    assert project_path.exists()

    snapshot = state(base)
    assert snapshot["project"]["path"] == str(project_path.resolve())
    assert snapshot["project"]["name"] == "cut-01"
    assert snapshot["workspace"]["open"] is True
    assert [entry["path"] for entry in snapshot["workspace"]["recents"]] == [
        str(project_path.resolve())
    ]
    # nothing is placed yet, so there is nothing to render and nothing to undo
    assert snapshot["preview"]["status"] == "idle"
    assert snapshot["can_undo"] is False


def test_create_refuses_nonsense_with_a_reason(space):
    base, workspace, tmp = space
    status, result = post(base, "/api/project/new", {"name": "odd", "directory": str(tmp / "films"), "width": 1081})
    assert status == 409 and result["error"]["code"] == "BAD_ARGS"
    assert "even" in result["error"]["message"]

    status, result = post(base, "/api/project/new", {"name": "", "directory": str(tmp / "films")})
    assert status == 409 and result["error"]["code"] == "NO_NAME"
    assert workspace.is_open is False


def test_import_an_upload_and_undo_it(space):
    base, workspace, tmp = space
    post(base, "/api/project/new", {"name": "cut-01", "directory": str(tmp / "films")})

    status, result = upload(base, [("take-a.mp4", b"A" * 500), ("take-b.mp4", b"B" * 400)])
    assert status == 200, result
    assert [item["id"] for item in result["added"]] == ["take-a", "take-b"]
    assert result["skipped"] == []
    assert result["added"][0]["clip_id"] == "take-a"

    assets = tmp / "films" / "cut-01" / "assets"
    assert sorted(path.name for path in assets.iterdir()) == ["take-a.mp4", "take-b.mp4"]
    assert (assets / "take-a.mp4").read_bytes() == b"A" * 500

    snapshot = state(base)
    clips = snapshot["timeline"]["tracks"][0]["clips"]
    assert [clip["id"] for clip in clips] == ["take-a", "take-b"]
    assert snapshot["can_undo"] is True

    status, result = post(base, "/api/undo", {})
    assert status == 200 and result["ok"] is True
    snapshot = state(base)
    # one import is one edit, so one undo takes the newest file back out
    assert [clip["id"] for clip in snapshot["timeline"]["tracks"][0]["clips"]] == ["take-a"]
    assert [item["id"] for item in snapshot["timeline"]["media"]] == ["take-a"]
    # undo removes the media entry but leaves the uploaded file on disk
    assert (assets / "take-b.mp4").exists()

    post(base, "/api/undo", {})
    # the last undo takes the lane out with it: importing created it
    assert state(base)["timeline"]["tracks"] == []


def test_import_skips_what_is_not_media_and_imports_the_rest(space):
    base, workspace, tmp = space
    post(base, "/api/project/new", {"name": "cut-01", "directory": str(tmp / "films")})
    status, result = upload(
        base,
        [("cover.png", b"PNG"), ("take-a.mp4", b"A" * 100), ("notes.txt", b"hi")],
    )
    assert status == 200, result
    assert [item["id"] for item in result["added"]] == ["take-a"]
    assert result["skipped"] == ["cover.png", "notes.txt"]
    assert [path.name for path in (tmp / "films" / "cut-01" / "assets").iterdir()] == ["take-a.mp4"]


def test_import_of_nothing_usable_is_refused(space):
    base, workspace, tmp = space
    post(base, "/api/project/new", {"name": "cut-01", "directory": str(tmp / "films")})
    status, result = upload(base, [("cover.png", b"PNG")])
    assert status == 400
    assert result["error"]["code"] == "NO_MEDIA"
    assert (tmp / "films" / "cut-01" / "assets").exists() is False or not list(
        (tmp / "films" / "cut-01" / "assets").iterdir()
    )


def test_open_and_close_a_project(space):
    base, workspace, tmp = space
    post(base, "/api/project/new", {"name": "cut-01", "directory": str(tmp / "films")})
    project_path = workspace.project_path

    status, result = post(base, "/api/project/close", {})
    assert status == 200 and result["project"] is None
    assert state(base)["project"] is None

    status, result = post(base, "/api/project/open", {"path": str(project_path)})
    assert status == 200 and Path(result["project"]) == project_path.resolve()

    status, result = post(base, "/api/project/open", {"path": str(tmp / "nowhere")})
    assert status == 409 and result["error"]["code"] == "PROJECT_NOT_FOUND"

    status, result = post(base, "/api/project/open", {"path": ""})
    assert status == 409 and result["error"]["code"] == "NO_PATH"


def test_first_cut_endpoint_lays_what_was_imported(space):
    base, workspace, tmp = space
    post(base, "/api/project/new", {"name": "cut-01", "directory": str(tmp / "films")})
    upload(base, [("take-a.mp4", b"A" * 100), ("take-b.mp4", b"B" * 100)])

    # take one clip off, so the cut has something to lay
    status, result = post(
        base, "/api/edit", {"op": "remove_clip", "args": {"track": "v1", "clip_id": "take-b"}}
    )
    assert status == 200, result
    assert [clip["id"] for clip in state(base)["timeline"]["tracks"][0]["clips"]] == ["take-a"]

    status, result = post(base, "/api/first-cut", {"gain_db": -20})
    assert status == 200, result
    assert result["ok"] is True and result["clips"] == 2
    snapshot = state(base)
    assert [clip["id"] for clip in snapshot["timeline"]["tracks"][0]["clips"]] == [
        "take-a",
        "take-b",
    ]
    assert snapshot["can_undo"] is True

    # one edit, so one undo takes the whole cut back
    status, result = post(base, "/api/undo", {})
    assert status == 200 and result["ok"] is True
    assert [clip["id"] for clip in state(base)["timeline"]["tracks"][0]["clips"]] == ["take-a"]


def test_index_endpoint_reports_progress(space, monkeypatch):
    import rein.workspace as workspace_module

    def fake_index(project_path, *, force=False, progress=None):
        progress("transcribing take-a")
        progress("beat grid")
        return {"indexed": [{"id": "take-a"}], "skipped": [], "db": "x", "elapsed_s": 0.0}

    monkeypatch.setattr(workspace_module, "index_project", fake_index)

    base, workspace, tmp = space
    post(base, "/api/project/new", {"name": "cut-01", "directory": str(tmp / "films")})
    upload(base, [("take-a.mp4", b"A" * 100)])

    status, result = post(base, "/api/index", {})
    assert status == 200 and result["ok"] is True
    snapshot = wait_for(base, lambda s: s["workspace"]["job"]["done"])
    job = snapshot["workspace"]["job"]
    assert job["error"] is None
    assert job["lines"] == ["transcribing take-a", "beat grid"]

    # the second while the first is queued would collide, not queue
    status, result = post(base, "/api/index", {})
    assert status in (200, 409)


def test_the_whole_front_door_then_an_edit(space):
    """Create, import, cut, then edit: the editor is reachable after the door."""
    base, workspace, tmp = space
    post(base, "/api/project/new", {"name": "cut-01", "directory": str(tmp / "films")})
    upload(base, [("take-a.mp4", b"A" * 100), ("take-b.mp4", b"B" * 100)])
    status, result = post(base, "/api/first-cut", {})
    assert status == 200, result

    snapshot = state(base)
    assert snapshot["workspace"]["open"] is True
    assert [clip["id"] for clip in snapshot["timeline"]["tracks"][0]["clips"]] == [
        "take-a",
        "take-b",
    ]

    status, result = post(
        base, "/api/edit", {"op": "set_speed", "args": {"track": "v1", "clip_id": "take-a", "speed": 2}}
    )
    assert status == 200, result
    assert result["ok"] is True
    assert state(base)["timeline"]["tracks"][0]["clips"][0]["speed"] == 2


def test_root_sends_you_to_the_app(space, app_dist_dir):
    """`/` is the address people type; the app is the surface there."""
    base, _workspace, _tmp = space
    status, headers, body = get(f"{base}/")
    assert status == 200
    assert b"<title>rein app</title>" in body  # urllib followed the redirect
    assert headers["Content-Type"].startswith("text/html")


def test_classic_serves_the_older_page(tmp_path, app_dist_dir):
    from rein.workspace import Library

    httpd, _workspace = preview.create_server(
        None, "127.0.0.1", 0, library=Library(tmp_path / "home"), classic=True
    )
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status, _headers, body = get(f"{base}/")
        assert status == 200
        assert b"rein preview" in body
        assert b"<title>rein app</title>" not in body
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
