"""MCP stdio server: expose the timeline tools to any MCP client.

Minimal JSON-RPC 2.0 over newline-delimited stdin/stdout — no SDK dependency.
Every edit still goes through EditSession, so it is validated and logged.
Point Claude Desktop, Qoder, or another MCP client at `rein mcp <project.json>`.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path
from typing import Any

from . import __version__
from .media import probe as default_probe
from .session import EditSession
from .timeline_tools import ToolBox, tool_schemas

PROTOCOL_VERSION = "2024-11-05"


def _result(request_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": payload}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class MCPServer:
    def __init__(self, project_path: Path, *, read_only: bool = False):
        self.project_path = Path(project_path)
        self.read_only = read_only
        session = None
        if not read_only:
            session = EditSession(self.project_path, author="agent")
        self.toolbox = ToolBox(self.project_path, session, probe_fn=default_probe)
        self.schemas = tool_schemas(include_edits=not read_only)
        self.by_name = {schema["name"]: schema for schema in self.schemas}

    def handle(self, request: dict[str, Any]) -> dict[str, Any] | None:
        request_id = request.get("id")
        method = request.get("method")

        if not isinstance(method, str):
            return _error(request_id, -32600, "invalid request: missing method")

        if method.startswith("notifications/"):
            return None

        if method == "initialize":
            return _result(
                request_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "rein", "version": __version__},
                },
            )

        if method == "ping":
            return _result(request_id, {})

        if method == "tools/list":
            return _result(
                request_id,
                {
                    "tools": [
                        {
                            "name": schema["name"],
                            "description": schema["description"],
                            "inputSchema": schema["parameters"],
                        }
                        for schema in self.schemas
                    ]
                },
            )

        if method == "tools/call":
            params = request.get("params") or {}
            name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(name, str):
                return _error(request_id, -32602, "tools/call requires a tool name")
            if name not in self.by_name:
                return _error(request_id, -32602, f"unknown tool: {name}")
            if not isinstance(arguments, dict):
                return _error(request_id, -32602, "arguments must be an object")
            try:
                payload = self.toolbox.call(name, arguments)
            except Exception as exc:  # never kill the session on a tool bug
                traceback.print_exc(file=sys.stderr)
                return _error(request_id, -32603, f"{type(exc).__name__}: {exc}")
            return _result(
                request_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(payload, ensure_ascii=False),
                        }
                    ],
                    "isError": not payload.get("ok", True),
                },
            )

        return _error(request_id, -32601, f"method not found: {method}")


def run_stdio(
    project_path: Path,
    *,
    read_only: bool = False,
    stdin=sys.stdin,
    stdout=sys.stdout,
) -> None:
    server = MCPServer(project_path, read_only=read_only)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            stdout.write(json.dumps(_error(None, -32700, f"parse error: {exc}")) + "\n")
            stdout.flush()
            continue
        if not isinstance(request, dict):
            stdout.write(json.dumps(_error(None, -32600, "request must be an object")) + "\n")
            stdout.flush()
            continue
        response = server.handle(request)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rein mcp", description="serve the rein timeline tools over MCP (stdio)"
    )
    parser.add_argument("project")
    parser.add_argument(
        "--read-only", action="store_true", help="expose only the read tools"
    )
    args = parser.parse_args(argv)
    try:
        run_stdio(Path(args.project), read_only=args.read_only)
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
