import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from rein.preview import create_server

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


def test_dashboard_and_state(server):
    status, headers, body = get(f"{server}/")
    assert status == 200
    assert "text/html" in headers["Content-Type"]
    assert b"rein preview" in body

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


def test_invalid_project_is_reported(server, project_path):
    wait_for(server, lambda s: s["preview"]["status"] == "ready")
    project_path.write_text("{broken")

    snapshot = wait_for(server, lambda s: s["preview"]["status"] == "invalid")
    assert snapshot["ok"] is False
    assert snapshot["issues"]["errors"][0]["code"] == "PROJECT_UNREADABLE"
