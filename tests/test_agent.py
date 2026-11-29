import json
import os
from pathlib import Path
from typing import Any

import pytest

from rein.agent import AgentError, OpenAIClient, ToolCall, Turn, run_agent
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


@pytest.fixture
def clean_provider_env(tmp_path, monkeypatch):
    for name in (
        "REIN_API_KEY",
        "REIN_BASE_URL",
        "REIN_MODEL",
        "TOKENHARBOR_API_KEY",
        "TOKENHARBOR_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_client_takes_any_custom_provider_from_env(clean_provider_env, monkeypatch):
    monkeypatch.setenv("REIN_API_KEY", "sk-custom")
    monkeypatch.setenv("REIN_BASE_URL", "https://api.example.com/v1/")
    monkeypatch.setenv("REIN_MODEL", "custom-model")
    client = OpenAIClient.from_env(clean_provider_env)
    assert client.api_key == "sk-custom"
    assert client.base_url == "https://api.example.com/v1"
    assert client.model == "custom-model"


def test_missing_api_key_is_a_named_first_run_failure(clean_provider_env):
    # `rein agent` has no key out of the box. That is a first-run failure, so it
    # must be a code with a next step, not a stack trace about urllib.
    with pytest.raises(AgentError) as caught:
        OpenAIClient.from_env(clean_provider_env)
    assert caught.value.code == "NO_API_KEY"
    assert "REIN_API_KEY" in (caught.value.hint or "")


def test_dot_env_edit_applies_without_restarting(clean_provider_env, monkeypatch):
    env_file = clean_provider_env / ".env"
    env_file.write_text(
        "REIN_API_KEY=first\nREIN_BASE_URL=https://first.example.com/v1\n",
        encoding="utf-8",
    )
    first = OpenAIClient.from_env(clean_provider_env)
    env_file.write_text(
        "REIN_API_KEY=second\nREIN_BASE_URL=https://second.example.com/v1\n",
        encoding="utf-8",
    )
    second = OpenAIClient.from_env(clean_provider_env)
    assert (first.api_key, first.base_url) == ("first", "https://first.example.com/v1")
    assert (second.api_key, second.base_url) == (
        "second",
        "https://second.example.com/v1",
    )
    assert "REIN_API_KEY" not in os.environ


def test_tokenharbor_env_still_works_and_base_url_override_wins(
    clean_provider_env, monkeypatch
):
    monkeypatch.setenv("TOKENHARBOR_API_KEY", "thk-legacy")
    monkeypatch.setenv("TOKENHARBOR_BASE_URL", "https://legacy.example.com/v1")
    legacy = OpenAIClient.from_env(clean_provider_env)
    override = OpenAIClient.from_env(
        clean_provider_env, base_url="https://override.example.com/v1"
    )
    assert legacy.api_key == "thk-legacy"
    assert legacy.base_url == "https://legacy.example.com/v1"
    assert override.base_url == "https://override.example.com/v1"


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


def test_refused_request_says_what_to_change(clean_provider_env, monkeypatch):
    # A key with no credit (HTTP 402) is a first-run failure too: the raw provider
    # body stays for debugging, but the hint has to name the setting to fix.
    import io
    import urllib.error

    def refuse(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url, 402, "Payment Required", {}, io.BytesIO(b'{"error":"balance_zero"}')
        )

    monkeypatch.setenv("REIN_API_KEY", "sk-broke")
    client = OpenAIClient(api_key="sk-broke", base_url="https://example.test/v1", model="m")
    monkeypatch.setattr("urllib.request.urlopen", refuse)
    with pytest.raises(AgentError) as caught:
        client.complete([{"role": "user", "content": "hi"}], [])
    assert caught.value.code == "API_ERROR"
    assert "balance_zero" in caught.value.message
    assert "REIN_MODEL" in (caught.value.hint or "")
