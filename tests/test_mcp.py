import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from rein.mcp_server import PROTOCOL_VERSION, run_stdio

PROJECT = {
    "name": "mcp-test",
    "fps": 10,
    "width": 160,
    "height": 90,
    "media": [
        {"id": "a", "path": "a.mp4", "kind": "video"},
        {"id": "m", "path": "m.wav", "kind": "audio"},
    ],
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
    directory = tmp_path_factory.mktemp("mcp-media")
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


def run(requests: list[dict | str], project_path, read_only: bool = False) -> list[dict]:
    stdin = io.StringIO(
        "".join(
            (line if isinstance(line, str) else json.dumps(line)) + "\n"
            for line in requests
        )
    )
    stdout = io.StringIO()
    run_stdio(project_path, read_only=read_only, stdin=stdin, stdout=stdout)
    return [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]


def call(call_id: str, name: str, arguments: dict) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": call_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


def payload(response: dict) -> dict:
    return json.loads(response["result"]["content"][0]["text"])


def test_initialize_and_tool_list(project_path):
    responses = run(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ],
        project_path,
    )
    assert len(responses) == 2  # the notification gets no reply
    init = responses[0]["result"]
    assert init["protocolVersion"] == PROTOCOL_VERSION
    assert init["serverInfo"]["name"] == "rein"
    assert init["capabilities"]["tools"] == {"listChanged": False}

    tools = {tool["name"]: tool for tool in responses[1]["result"]["tools"]}
    assert {"get_timeline", "search_transcript", "add_clip", "undo"} <= set(tools)
    assert tools["add_clip"]["inputSchema"]["required"] == ["track", "media"]
    assert tools["get_timeline"]["inputSchema"]["type"] == "object"


def test_get_timeline(project_path):
    response = run([call("1", "get_timeline", {})], project_path)[0]
    assert response["result"]["isError"] is False
    body = payload(response)
    assert body["ok"] is True
    assert body["timeline"]["duration"] == 1.0


def test_edit_tool_writes_and_logs(project_path):
    response = run(
        [
            call(
                "1",
                "add_clip",
                {"track": "v1", "media": "a", "source_out": "0.5s", "timeline_start": "1s"},
            )
        ],
        project_path,
    )[0]
    assert response["result"]["isError"] is False
    body = payload(response)
    assert body["ok"] is True
    assert body["timeline"]["duration"] == 1.5

    data = json.loads(project_path.read_text())
    assert [clip["id"] for clip in data["tracks"][0]["clips"]] == ["c1", "c2"]
    log = (project_path.parent / ".rein" / "ops.jsonl").read_text().splitlines()
    record = json.loads(log[-1])
    assert record["author"] == "agent"
    assert record["op"] == "add_clip"


def test_validation_error_is_marked(project_path):
    response = run(
        [call("1", "add_clip", {"track": "v1", "media": "a", "source_out": "9s"})],
        project_path,
    )[0]
    assert response["result"]["isError"] is True
    body = payload(response)
    assert body["ok"] is False
    assert body["error"]["code"] == "SOURCE_OUT_OF_BOUNDS"


def test_unknown_method_and_bad_json(project_path):
    responses = run(
        [
            '{"jsonrpc": "2.0", "id": 9, "method": "prompts/list"}',
            "not json",
            {"jsonrpc": "2.0", "id": 10, "method": "ping"},
        ],
        project_path,
    )
    assert responses[0]["error"]["code"] == -32601
    assert responses[1]["error"]["code"] == -32700
    assert responses[1]["id"] is None
    assert responses[2]["result"] == {}


def test_read_only_hides_and_rejects_edits(project_path):
    responses = run(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            call("2", "add_clip", {"track": "v1", "media": "a"}),
        ],
        project_path,
        read_only=True,
    )
    names = {tool["name"] for tool in responses[0]["result"]["tools"]}
    assert "add_clip" not in names
    assert "get_timeline" in names
    assert responses[1]["error"]["code"] == -32602


def test_stdio_subprocess(project_path):
    process = subprocess.Popen(
        [sys.executable, "-m", "rein.mcp_server", str(project_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        process.stdin.write(
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
        )
        process.stdin.flush()
        line = process.stdout.readline()
        response = json.loads(line)
        assert response["result"]["serverInfo"]["version"]
    finally:
        process.stdin.close()
        process.wait(timeout=10)
        process.stdout.close()
        process.stderr.close()
    assert process.returncode == 0
