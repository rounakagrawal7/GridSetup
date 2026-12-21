"""Fail-closed local MCP endpoint (stdio) for GRID Pilot Mode.

Exposes ONLY:
  * ``pilot_status``            - public/redacted session status or list
  * ``pilot_preview``           - redacted plan preview (no desktop access)
  * ``pilot_request_approval``  - create a pending human approval request

There is intentionally no tool to approve, deny, run, resume, undo or
configure drivers. Human approval happens only in the local CLI
(``grid_pilot.py``) or the authenticated host API. Even a malicious MCP client
cannot execute an action through this endpoint.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List

from grid_core.pilot import PilotEngine, PilotError


PROTOCOL_VERSION = "2024-11-05"
TOOL_NAMES = ("pilot_status", "pilot_preview", "pilot_request_approval")


def _tool_descriptions() -> List[Dict[str, Any]]:
    return [
        {
            "name": "pilot_status",
            "description": (
                "Show redacted Pilot session status, or list sessions when "
                "session_id is omitted. Read-only."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "session_id": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                },
            },
        },
        {
            "name": "pilot_preview",
            "description": (
                "Show a redacted dry-run/live action preview for a Pilot session. "
                "Never touches the desktop."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {"session_id": {"type": "string"}},
                "required": ["session_id"],
            },
        },
        {
            "name": "pilot_request_approval",
            "description": (
                "Create a PENDING approval request for one action or a sequence. "
                "A human must approve it separately in grid_pilot.py or the "
                "authenticated host API; this endpoint cannot approve or execute."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "session_id": {"type": "string"},
                    "action_id": {"type": "string"},
                    "sequence": {"type": "boolean"},
                    "notes": {"type": "string"},
                },
                "required": ["session_id"],
            },
        },
    ]


def _send(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _text_result(text: str, is_error: bool = False) -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": str(text)}],
        "isError": bool(is_error),
    }


def _call_tool(engine: PilotEngine, name: str, arguments: Any) -> Dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    if name not in TOOL_NAMES:
        return _text_result(
            f"Tool '{name}' is not exposed. This endpoint only allows preview/request/status; "
            "human approval and execution are not available over MCP.",
            True,
        )
    try:
        if name == "pilot_status":
            session_id = str(args.get("session_id") or "").strip()
            if not session_id:
                rows = engine.list_sessions(limit=int(args.get("limit") or 50))
                return _text_result(
                    json.dumps({"ok": True, "sessions": rows, "local_only": True}, indent=2, ensure_ascii=False)
                )
            session = engine.require(session_id)
            return _text_result(
                json.dumps(engine.public_status(session), indent=2, ensure_ascii=False)
            )
        if name == "pilot_preview":
            session_id = str(args.get("session_id") or "").strip()
            if not session_id:
                return _text_result("session_id is required", True)
            result = engine.preview(session_id, actor="mcp-client")
            return _text_result(json.dumps(result, indent=2, ensure_ascii=False))
        if name == "pilot_request_approval":
            session_id = str(args.get("session_id") or "").strip()
            if not session_id:
                return _text_result("session_id is required", True)
            result = engine.request_approval(
                session_id,
                str(args.get("action_id") or "") or None,
                sequence=bool(args.get("sequence")),
                actor="mcp-client",
                notes=str(args.get("notes") or ""),
            )
            return _text_result(json.dumps(result, indent=2, ensure_ascii=False))
    except PilotError as exc:
        return _text_result(f"Pilot error: {exc}", True)
    except Exception as exc:
        return _text_result(f"Pilot error: {exc}", True)
    return _text_result(f"Unknown tool '{name}'", True)


def main() -> None:
    engine = PilotEngine()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = message.get("method")
        request_id = message.get("id")
        params = message.get("params") or {}
        if request_id is None:
            continue
        if method == "initialize":
            _send({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "grid-pilot", "version": "1.0"},
                },
            })
        elif method == "ping":
            _send({"jsonrpc": "2.0", "id": request_id, "result": {}})
        elif method == "tools/list":
            _send({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {"tools": _tool_descriptions()},
            })
        elif method == "tools/call":
            name = str(params.get("name") or "")
            _send({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": _call_tool(engine, name, params.get("arguments")),
            })
        else:
            _send({
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32601, "message": f"unknown method {method}"},
            })


if __name__ == "__main__":
    main()
