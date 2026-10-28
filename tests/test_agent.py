import json
from pathlib import Path
from typing import Any

import pytest

from rein.agent import ToolCall, Turn, run_agent
from rein.media import MediaProbe
from rein.models import Project
from rein.session import read_log

PROBES = {
    "a.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "b.mp4": MediaProbe(duration=2.0, has_video=True, has_audio=True),
    "m.wav": MediaProbe(duration=8.0, has_video=False, has_audio=True),
}


def fake_probe(path: Path) -> MediaProbe:
    return PROBES[Path(path).name]


def make_project() -> Project:
    return Project.model_validate(
        {
            "name": "agent test",
            "fps": 10,
            "width": 160,
            "height": 90,
            "media": [
                {"id": "a", "path": "a.mp4", "kind": "video"},
                {"id": "b", "path": "b.mp4", "kind": "video"},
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
                }
            ],
        }
    )


@pytest.fixture
def project_path(tmp_path):
    for name in PROBES:
        (tmp_path / name).write_bytes(b"\0")
    path = tmp_path / "project.json"
    path.write_text(json.dumps(make_project().model_dump(mode="json"), indent=2))
    return path


class ScriptedClient:
    def __init__(self, turns: list[Turn]):
        self.turns = list(turns)
        self.seen: list[list[dict[str, Any]]] = []

    def complete(self, messages, tools):
        self.seen.append(json.loads(json.dumps(messages)))
        assert self.turns, "scripted client ran out of turns"
        assert any(tool["function"]["name"] == "finish" for tool in tools)
        return self.turns.pop(0)


def calls(*items, content: str | None = None) -> Turn:
    tool_calls = []
    parsed = []
    for call_id, name, args in items:
        tool_calls.append(
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        )
        parsed.append(ToolCall(call_id, name, args))
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return Turn(assistant_message=message, tool_calls=parsed)


def text_turn(content: str) -> Turn:
    return Turn(assistant_message={"role": "assistant", "content": content}, tool_calls=[])


NEW_CLIP = {"track": "v1", "media": "b", "source_out": "0.5s", "timeline_start": "1s"}


def test_agent_reads_edits_and_finishes(project_path):
    client = ScriptedClient(
        [
            calls(("t1", "get_timeline", {})),
            calls(("t2", "add_clip", NEW_CLIP)),
            calls(("t3", "finish", {"summary": "added a closing clip"})),
        ]
    )
    result = run_agent(
        project_path,
        "add half a second of b at the end",
        client=client,
        probe_fn=fake_probe,
    )

    assert result["ok"], result
    assert result["summary"] == "added a closing clip"
    assert result["steps"] == 3
    assert [event["tool"] for event in result["events"]] == ["get_timeline", "add_clip"]
    assert all(event["ok"] for event in result["events"])
    assert result["timeline"]["duration"] == 1.5

    data = json.loads(project_path.read_text())
    assert [c["id"] for c in data["tracks"][0]["clips"]] == ["c1", "c2"]
    records = read_log(project_path)
    assert len(records) == 1
    assert records[0]["author"] == "agent"
    assert records[0]["op"] == "add_clip"

    system = client.seen[0][0]
    assert system["role"] == "system"
    assert "Never invent timestamps" in system["content"]
    assert "Current state (JSON)" in system["content"]


def test_agent_sees_validation_errors_and_corrects(project_path):
    bad = dict(NEW_CLIP, source_out="9s")
    client = ScriptedClient(
        [
            calls(("t1", "add_clip", bad)),
            calls(("t2", "add_clip", NEW_CLIP)),
            calls(("t3", "finish", {"summary": "fixed"})),
        ]
    )
    result = run_agent(project_path, "edit", client=client, probe_fn=fake_probe)
    assert result["ok"]

    tool_messages = [m for m in client.seen[1] if m.get("role") == "tool"]
    first = json.loads(tool_messages[-1]["content"])
    assert not first["ok"]
    assert first["error"]["code"] == "SOURCE_OUT_OF_BOUNDS"
    assert first["error"]["hint"]

    assert result["events"][0]["ok"] is False
    assert result["events"][0]["error"] == "SOURCE_OUT_OF_BOUNDS"
    assert result["events"][1]["ok"] is True


def test_declined_edit_is_reported_to_the_model(project_path):
    client = ScriptedClient(
        [
            calls(("t1", "add_clip", NEW_CLIP)),
            calls(("t2", "finish", {"summary": "declined"})),
        ]
    )
    result = run_agent(
        project_path,
        "edit",
        client=client,
        approve=lambda op, args: False,
        probe_fn=fake_probe,
    )
    assert result["ok"]
    assert result["events"][0]["error"] == "DECLINED"
    assert len(json.loads(project_path.read_text())["tracks"][0]["clips"]) == 1
    assert read_log(project_path) == []


def test_step_limit(project_path):
    client = ScriptedClient(
        [
            calls(("t1", "get_timeline", {})),
            calls(("t2", "get_timeline", {})),
        ]
    )
    result = run_agent(project_path, "loop", client=client, max_steps=2, probe_fn=fake_probe)
    assert not result["ok"]
    assert result["error"]["code"] == "STEP_LIMIT"
    assert len(result["events"]) == 2


def test_bad_json_arguments_are_reported(project_path):
    message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "t1",
                "type": "function",
                "function": {"name": "add_clip", "arguments": "{not json"},
            }
        ],
    }
    bad_turn = Turn(
        assistant_message=message,
        tool_calls=[ToolCall("t1", "add_clip", {}, parse_error="invalid tool arguments")],
    )
    client = ScriptedClient(
        [bad_turn, calls(("t2", "finish", {"summary": "gave up"}))]
    )
    result = run_agent(project_path, "edit", client=client, probe_fn=fake_probe)
    assert result["ok"]
    assert result["events"][0]["error"] == "BAD_JSON"


def test_text_only_turn_ends_the_session(project_path):
    client = ScriptedClient([text_turn("Nothing suitable to cut.")])
    result = run_agent(project_path, "look", client=client, probe_fn=fake_probe)
    assert result["ok"]
    assert result["summary"] == "Nothing suitable to cut."
    assert result["steps"] == 1


def test_empty_turn_is_an_error(project_path):
    client = ScriptedClient([calls()])
    result = run_agent(project_path, "look", client=client, probe_fn=fake_probe)
    assert not result["ok"]
    assert result["error"]["code"] == "EMPTY_RESPONSE"
