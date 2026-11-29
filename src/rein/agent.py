"""Agent loop: an OpenAI-compatible model drives the timeline tools.

The model proposes tool calls; rein validates, asks the human when configured,
and returns compact results. The model never computes frames and never touches
media directly — it selects material and cut points, the harness resolves them.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from .media import MediaProbe, probe as default_probe
from .session import Approve, EditSession
from .timeline_tools import ToolBox, openai_tools
from .tools import ToolError, get_overview

DEFAULT_BASE_URL = "https://tokenharbor.ai/v1"
DEFAULT_MODEL = "deepseek-v4.1-flash"
DEFAULT_MAX_STEPS = 24

# A refused request is a first-run failure, not a bug: say what to change.
_HTTP_HINTS = {
    401: "the API rejected the key: set REIN_API_KEY to a key your provider accepts",
    402: "this key has no credit for this model: top up the account, or set REIN_MODEL to a model it can afford",
    403: "this key is not allowed to use this model: set REIN_MODEL to a model the account can reach",
    404: "no such endpoint or model: check REIN_BASE_URL and REIN_MODEL",
    429: "rate limited: wait and retry, or use a different key",
}


def _http_hint(status: int) -> str | None:
    return _HTTP_HINTS.get(status)


class AgentError(Exception):
    def __init__(self, code: str, message: str, hint: str | None = None):
        self.code = code
        self.message = message
        self.hint = hint
        super().__init__(message if hint is None else f"{message} (hint: {hint})")


class UserAbort(Exception):
    """Raised by an approval callback when the human ends the session."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    parse_error: str | None = None


@dataclass
class Turn:
    assistant_message: dict[str, Any]
    tool_calls: list[ToolCall] = field(default_factory=list)

    @property
    def content(self) -> str:
        return self.assistant_message.get("content") or ""


class Client(Protocol):
    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Turn: ...


class OpenAIClient:
    """Minimal chat-completions client (stdlib only)."""

    def __init__(self, model: str, api_key: str, base_url: str = DEFAULT_BASE_URL, timeout: float = 180.0):
        self.model = model
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    @classmethod
    def from_env(
        cls,
        project_dir: Path,
        model: str | None = None,
        base_url: str | None = None,
    ) -> OpenAIClient:
        """Configure from the environment: any OpenAI-compatible provider.

        ``REIN_API_KEY``/``REIN_BASE_URL`` win; ``TOKENHARBOR_API_KEY`` and
        ``TOKENHARBOR_BASE_URL`` still work as aliases for existing setups.
        """
        # read .env without touching os.environ, so editing the file takes
        # effect on the next run even inside the long-lived preview server
        file_env = {**read_env(Path.cwd()), **read_env(project_dir)}

        def setting(name: str) -> str | None:
            return os.environ.get(name) or file_env.get(name)

        api_key = setting("REIN_API_KEY") or setting("TOKENHARBOR_API_KEY")
        if not api_key:
            raise AgentError(
                "NO_API_KEY",
                "REIN_API_KEY is not set",
                "set REIN_API_KEY (and REIN_BASE_URL, REIN_MODEL for your provider) in your "
                "shell or a gitignored .env; TOKENHARBOR_API_KEY still works as an alias",
            )
        return cls(
            model=model or setting("REIN_MODEL") or DEFAULT_MODEL,
            api_key=api_key,
            base_url=(
                base_url
                or setting("REIN_BASE_URL")
                or setting("TOKENHARBOR_BASE_URL")
                or DEFAULT_BASE_URL
            ),
        )

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Turn:
        body = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0.2,
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise AgentError(
                "API_ERROR",
                f"the model API returned HTTP {exc.code}: {detail}",
                _http_hint(exc.code),
            ) from None
        except urllib.error.URLError as exc:
            raise AgentError(
                "API_UNREACHABLE",
                f"could not reach {self.base_url}: {exc.reason}",
                "check your network and REIN_BASE_URL",
            ) from None
        except json.JSONDecodeError as exc:
            raise AgentError("API_BAD_RESPONSE", f"model API returned invalid JSON: {exc}") from None

        try:
            message = payload["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise AgentError(
                "API_BAD_RESPONSE", f"unexpected response shape: {str(payload)[:300]}"
            ) from None

        calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            function = raw.get("function") or {}
            raw_args = function.get("arguments") or "{}"
            parse_error = None
            try:
                arguments = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                if not isinstance(arguments, dict):
                    raise ValueError("arguments must be an object")
            except (json.JSONDecodeError, ValueError, TypeError) as exc:
                arguments = {}
                parse_error = f"invalid tool arguments: {exc}"
            calls.append(
                ToolCall(
                    id=raw.get("id") or f"call_{len(calls)}",
                    name=function.get("name") or "",
                    arguments=arguments,
                    parse_error=parse_error,
                )
            )
        return Turn(assistant_message=message, tool_calls=calls)


def read_env(directory: Path) -> dict[str, str]:
    """The KEY=VALUE lines of <directory>/.env, without changing the environment."""
    path = Path(directory) / ".env"
    if not path.is_file():
        return {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    values: dict[str, str] = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            values[key] = value.strip().strip("'\"")
    return values


def system_prompt(project_path: Path, toolbox: ToolBox) -> str:
    timeline = toolbox.get_timeline()
    try:
        digest = get_overview(project_path)
    except ToolError as exc:
        digest = {"note": "media index not available", "error": exc.message}
        if exc.hint:
            digest["hint"] = exc.hint

    state = {
        "timeline": timeline.get("timeline", timeline),
        "index": digest,
    }
    return (
        "You are rein's editing agent. You edit a deterministic video timeline through tools.\n"
        "\n"
        "Rules:\n"
        "- Never invent timestamps, clip ids, or media ids. Read them with get_timeline, "
        "search_transcript, get_shots, get_silences, and get_beats.\n"
        "- Cut points come from the material: prefer 'word:<media>:<n>.start/end', "
        "'shot:<media>:<n>.start/end', and 'beat:<media>:<n>.start/end' anchors for "
        "source_in/source_out; use exact seconds from tool output otherwise.\n"
        "- Timeline positions accept seconds, 'auto', 'marker:<name>', or 'clip:<id>.start/end'.\n"
        "- Make one small edit per call and read the returned timeline. If a call fails, use "
        "its error code and hint to correct the arguments.\n"
        "- Edits are validated and may be declined by the human. Do not retry a declined edit.\n"
        "- Review notes live on the timeline. Read get_comments before editing and resolve notes "
        "you addressed with resolve_comment; leave add_comment for questions or things you noticed.\n"
        "- Prefer tight, intentional cuts over dumping whole clips; keep audio under speech.\n"
        "- To remove dead air from a track, use cut_silences once instead of trimming "
        "pause by pause.\n"
        "- To remove filler words ('uh', 'um'), use cut_fillers once per track: it cuts the "
        "words the index flagged and reports which ones went.\n"
        "- Soften a hard cut between two shots with set_transition on the incoming clip: a "
        "cross-dissolve or wipe centred on the cut. It needs unused media on both sides, so "
        "do not trim either clip flush to its media ends first.\n"
        "- The first video track is the full-frame bed. Later video tracks are overlays drawn "
        "on top in order: place and size them with set_layout (x/y pixels from the top-left, "
        "scale as a fraction of the canvas width, opacity), and give overlay clips a "
        "timeline_start so they appear over part of the bed.\n"
        "- Graphics are real text and motion, not footage: call list_compositions, then "
        "add_graphic with a composition id and its props (for example a title just after a "
        "marker). Edit the wording with set_graphic, placement with set_layout, and fades with "
        "set_fade. Graphics render above every video layer and carry no audio.\n"
        "- When you are done, call finish with a short summary of what changed.\n"
        "\n"
        "Current state (JSON):\n"
        + json.dumps(state, ensure_ascii=False, indent=2)
    )


def run_agent(
    project_path: Path,
    prompt: str,
    *,
    client: Client,
    approve: Approve | None = None,
    author: str = "agent",
    max_steps: int = DEFAULT_MAX_STEPS,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    probe_fn: Callable[[Path], MediaProbe] = default_probe,
) -> dict[str, Any]:
    project_path = Path(project_path)
    max_steps = max(1, min(int(max_steps), 60))
    session = EditSession(project_path, author=author, approve=approve, probe_fn=probe_fn)
    toolbox = ToolBox(project_path, session, probe_fn=probe_fn)
    tools = openai_tools(include_edits=True)

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt(project_path, toolbox)},
        {"role": "user", "content": prompt},
    ]
    events: list[dict[str, Any]] = []

    def finish(summary: str, step: int) -> dict[str, Any]:
        timeline = toolbox.get_timeline()
        return {
            "ok": True,
            "summary": summary,
            "steps": step,
            "events": events,
            "timeline": timeline.get("timeline"),
        }

    for step in range(1, max_steps + 1):
        turn = client.complete(messages, tools)
        messages.append(turn.assistant_message)

        if not turn.tool_calls:
            if turn.content.strip():
                return finish(turn.content.strip(), step)
            return {
                "ok": False,
                "error": {"code": "EMPTY_RESPONSE", "message": "the model returned no action"},
                "steps": step,
                "events": events,
            }

        for call in turn.tool_calls:
            if call.name == "finish":
                return finish(str(call.arguments.get("summary") or turn.content).strip(), step)

            if call.parse_error is not None:
                result: dict[str, Any] = {
                    "ok": False,
                    "error": {"code": "BAD_JSON", "message": call.parse_error},
                }
            else:
                result = toolbox.call(call.name, call.arguments)

            event = {
                "step": step,
                "tool": call.name,
                "args": call.arguments,
                "ok": bool(result.get("ok", True)),
                "error": result.get("error", {}).get("code") if isinstance(result.get("error"), dict) else None,
            }
            events.append(event)
            if on_event is not None:
                on_event(event)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )

    return {
        "ok": False,
        "error": {
            "code": "STEP_LIMIT",
            "message": f"the model used {max_steps} steps without finishing",
            "hint": "raise --max-steps or give a narrower instruction",
        },
        "steps": max_steps,
        "events": events,
        "timeline": toolbox.get_timeline().get("timeline"),
    }
