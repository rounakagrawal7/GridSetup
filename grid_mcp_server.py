"""GRID as an MCP server.

Run: python grid_mcp_server.py

Exposes a read-only subset of GRID's tools over the MCP stdio transport, so
Claude Code, Codex, Cursor or another MCP client can use GRID's local recon,
document and skill tools. No PocketBase, memory writes or LLM are started.
Read-only GRID-specific helpers (``memory_search``, ``storage_briefing``,
``life_status``, ``skills_list``) never mutate state and redact private data.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from grid_agent import Tools
from grid_permissions import READ_ONLY
from grid_skilldocs import SkillDocManager


PROTOCOL_VERSION = "2024-11-05"

ALLOWED = [
    "system_info",
    "get_cwd",
    "list_directory",
    "read_file",
    "file_search",
    "document_read",
    "dns_lookup",
    "ping",
    "netstat",
    "web_fetch",
    "web_search",
    "weather",
    "osint",
    "skill_search",
    "skill_load",
]
ALLOWED = [name for name in ALLOWED if name in Tools.registry and name in READ_ONLY]

EXTRA_TOOLS: Dict[str, Dict[str, Any]] = {
    "memory_search": {
        "description": (
            "Search GRID's local memory atoms, scenarios and offloaded refs "
            "read-only. Input: query text (or JSON {\"query\": \"...\", \"limit\": 5})."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "input": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
            },
        },
    },
    "storage_briefing": {
        "description": (
            "Read-only GRID workspace storage briefing (refs/logs/run usage, "
            "disk free space, budgets, warnings). Never prunes files."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"input": {"type": "string"}},
        },
    },
    "life_status": {
        "description": (
            "Redacted GRID Life status: identity name, awake/paused state and "
            "counts only. Never returns goal titles, commitments, diary or events."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"input": {"type": "string"}},
        },
    },
    "skills_list": {
        "description": "List discovered local SKILL.md skills with short descriptions.",
        "inputSchema": {
            "type": "object",
            "properties": {"input": {"type": "string"}},
        },
    },
    "meetings_search": {
        "description": (
            "Search local GRID meeting notes (read-only SQLite FTS5 under "
            "refs/meetings/). Input: query text or {\"query\": \"...\", \"limit\": 5}."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "input": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
        },
    },
    "meetings_list": {
        "description": "List saved local meeting notes (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 100}
            },
        },
    },
    "meetings_show": {
        "description": "Show one local meeting note as Markdown (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "input": {"type": "string"},
            },
        },
    },
}
EXTRA_READ_ONLY = set(EXTRA_TOOLS)


def _tool_descriptions():
    tools = []
    for name in ALLOWED:
        info = Tools.registry.get(name, {})
        tools.append({
            "name": name,
            "description": info.get("desc", name),
            "inputSchema": {
                "type": "object",
                "properties": {"input": {"type": "string"}},
                "required": ["input"],
            },
        })
    for name, spec in EXTRA_TOOLS.items():
        tools.append({
            "name": name,
            "description": spec["description"],
            "inputSchema": spec["inputSchema"],
        })
    tools.append({
        "name": "grid_tool",
        "description": "Run a read-only GRID tool. Use grid_tool with tool and input.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "enum": ALLOWED},
                "input": {"type": "string"},
            },
            "required": ["tool"],
        },
    })
    return tools


def _send(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _text_result(text: str, is_error: bool = False):
    return {
        "content": [{"type": "text", "text": str(text)}],
        "isError": bool(is_error),
    }


def _duckdb_read_only(path: Path):
    import duckdb

    return duckdb.connect(str(path), read_only=True)


def _query_tokens(query: str) -> List[str]:
    import re

    tokens = re.findall(r"[A-Za-z0-9_]{2,}", str(query or "").lower())
    return tokens[:8]


def _memory_search_text(query: str, limit: int = 5, base_dir: Path | None = None) -> str:
    query = str(query or "").strip()
    if not query:
        return "Usage: memory_search <query>"
    try:
        limit = max(1, min(20, int(limit)))
    except (TypeError, ValueError):
        limit = 5
    tokens = _query_tokens(query)
    if not tokens:
        return "Usage: memory_search <query>"
    base = Path(base_dir) if base_dir else Path.cwd()
    db_path = base / "grid_data.duckdb"
    if not db_path.is_file():
        return (
            "No local GRID database found in this workspace; "
            "memory_search has nothing to read."
        )
    rows: List[str] = []
    try:
        conn = _duckdb_read_only(db_path)
    except Exception as exc:
        return f"Memory database is unavailable for read-only search: {exc}"
    try:
        like_clauses = " OR ".join("lower(fact) LIKE ?" for _ in tokens)
        params = [f"%{token}%" for token in tokens] + [limit]
        try:
            for fact, created_at in conn.execute(
                f"SELECT fact, created_at FROM memory_atoms WHERE {like_clauses} "
                "ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall():
                rows.append(f"[atom] {str(fact)[:500]}")
        except Exception as exc:
            note_swallowed(exc, "grid_mcp_server._memory_search_text")
        if len(rows) < limit:
            clauses = " OR ".join(
                "(lower(title) LIKE ? OR lower(body) LIKE ?)" for _ in tokens
            )
            params = []
            for token in tokens:
                params.extend([f"%{token}%", f"%{token}%"])
            params.append(limit - len(rows))
            try:
                for title, body in conn.execute(
                    f"SELECT title, body FROM memory_scenarios WHERE {clauses} "
                    "ORDER BY created_at DESC LIMIT ?",
                    params,
                ).fetchall():
                    snippet = " ".join(str(body or "").split())[:500]
                    rows.append(f"[scenario] {str(title or '')}: {snippet}")
            except Exception as exc:
                note_swallowed(exc, "grid_mcp_server._memory_search_text")
        if len(rows) < limit:
            clauses = " OR ".join(
                "(lower(preview) LIKE ? OR lower(target) LIKE ?)" for _ in tokens
            )
            params = []
            for token in tokens:
                params.extend([f"%{token}%", f"%{token}%"])
            params.append(limit - len(rows))
            try:
                for ref_id, source, target, preview in conn.execute(
                    f"SELECT id, tool_name, target, preview FROM memory_refs "
                    f"WHERE {clauses} ORDER BY created_at DESC LIMIT ?",
                    params,
                ).fetchall():
                    rows.append(
                        f"[ref {ref_id}] {source or ''} {target or ''}: "
                        f"{' '.join(str(preview or '').split())[:400]}"
                    )
            except Exception as exc:
                note_swallowed(exc, "grid_mcp_server._memory_search_text")
    except Exception as exc:
        return f"Memory search failed: {exc}"
    finally:
        try:
            conn.close()
        except Exception as exc:
            note_swallowed(exc, "grid_mcp_server._memory_search_text")
    if not rows:
        return f"No local memory matches for '{query}'."
    return f"Local memory matches for '{query}':\n" + "\n".join(
        f"- {row}" for row in rows[:limit]
    )


def _storage_briefing_text() -> str:
    from grid_core.config import load_config
    from grid_core.ops import storage_briefing, storage_briefing_text

    report = storage_briefing(load_config() or {}, Path.cwd(), record=False)
    return storage_briefing_text(report)


def _life_status_text(base_dir: Path | None = None) -> str:
    base = Path(base_dir) if base_dir else Path.cwd()
    db_path = base / "grid_data.duckdb"
    if not db_path.is_file():
        return "No local GRID database found in this workspace; Life status is unavailable."
    try:
        conn = _duckdb_read_only(db_path)
    except Exception as exc:
        return f"Life database is unavailable for read-only status: {exc}"
    try:
        def scalar(sql: str, default: Any = None) -> Any:
            try:
                row = conn.execute(sql).fetchone()
                return row[0] if row else default
            except Exception:
                return default

        name = scalar("SELECT name FROM life_identity WHERE id = 1", "GRID") or "GRID"
        paused = str(scalar("SELECT value FROM life_state WHERE state_key = 'paused'", "0") or "0")
        state = "paused" if paused in ("1", "true", "True") else "awake"
        active_goals = int(
            scalar("SELECT COUNT(*) FROM life_goals WHERE status = 'active'", 0) or 0
        )
        open_commitments = int(
            scalar("SELECT COUNT(*) FROM life_commitments WHERE status = 'open'", 0) or 0
        )
        lines = [
            "GRID Life - redacted status",
            f"  Identity:    {str(name)[:80]}",
            f"  State:       {state}",
            f"  Goals:       {active_goals} active",
            f"  Commitments: {open_commitments} open",
            "  Detail:      goal titles, commitments, diary and events are not exposed over MCP.",
        ]
        return "\n".join(lines)
    except Exception as exc:
        return f"Life status failed: {exc}"
    finally:
        try:
            conn.close()
        except Exception as exc:
            note_swallowed(exc, "grid_mcp_server._life_status_text")


def _skills_list_text() -> str:
    if Tools.skilldocs is None:
        Tools.skilldocs = SkillDocManager()
    try:
        return Tools._skills_list("")
    except Exception as exc:
        return f"Skills list failed: {exc}"


def _meetings_read_only_root(base_dir=None):
    return Path(base_dir) if base_dir else Path.cwd() / "refs" / "meetings"


def _meetings_search_text(query: str, limit: int = 5, base_dir=None) -> str:
    from grid_core.meetings import MeetingError, MeetingsStore

    query = str(query or "").strip()
    if not query:
        return "Usage: meetings_search <query>"
    root = _meetings_read_only_root(base_dir)
    if not root.is_dir():
        return "No local meeting notes found."
    try:
        limit = max(1, min(50, int(limit)))
    except (TypeError, ValueError):
        limit = 5
    try:
        rows = MeetingsStore(root=root).search(query, limit=limit)
    except MeetingError as exc:
        return f"Meeting search failed: {exc}"
    if not rows:
        return f"No meeting notes matched '{query}'."
    lines = [f"Meeting notes matching '{query}' ({len(rows)}):"]
    for row in rows:
        lines.append(f"- {row['id']}: {row['title']}")
        if row.get("snippet"):
            lines.append(f"  {str(row['snippet'])[:260]}")
    return "\n".join(lines)


def _meetings_list_text(limit: int = 20, base_dir=None) -> str:
    from grid_core.meetings import MeetingsStore

    root = _meetings_read_only_root(base_dir)
    if not root.is_dir():
        return "No local meeting notes found."
    try:
        limit = max(1, min(100, int(limit)))
    except (TypeError, ValueError):
        limit = 20
    rows = MeetingsStore(root=root).list(limit=limit)
    if not rows:
        return "No local meeting notes found."
    lines = [f"Local meeting notes ({len(rows)}):"]
    for row in rows:
        lines.append(
            f"- {row['id']}  {str(row.get('created_at') or '')[:16]}  {row['title']}"
        )
    return "\n".join(lines)


def _meetings_show_text(meeting_id: str, base_dir=None) -> str:
    from grid_core.meetings import MeetingError, MeetingsStore, render_markdown

    meeting_id = str(meeting_id or "").strip()
    if not meeting_id:
        return "Usage: meetings_show <meeting_id>"
    root = _meetings_read_only_root(base_dir)
    if not root.is_dir():
        return "Meeting not found."
    try:
        store = MeetingsStore(root=root)
        meeting = store.load(meeting_id)
    except MeetingError as exc:
        return f"Meeting error: {exc}"
    if meeting is None:
        return f"Meeting not found: {meeting_id}"
    return render_markdown(meeting)


def _extra_tool(name: str, arguments: Dict[str, Any]) -> str | None:
    if name == "memory_search":
        query = str(arguments.get("query") or arguments.get("input") or "").strip()
        return _memory_search_text(query, arguments.get("limit", 5))
    if name == "storage_briefing":
        return _storage_briefing_text()
    if name == "life_status":
        return _life_status_text()
    if name == "skills_list":
        return _skills_list_text()
    if name == "meetings_search":
        query = str(arguments.get("query") or arguments.get("input") or "").strip()
        return _meetings_search_text(query, arguments.get("limit", 5))
    if name == "meetings_list":
        return _meetings_list_text(arguments.get("limit", 20))
    if name == "meetings_show":
        meeting_id = str(arguments.get("id") or arguments.get("input") or "").strip()
        return _meetings_show_text(meeting_id)
    return None


def _call_tool(name: str, arguments):
    arguments = arguments or {}
    if not isinstance(arguments, dict):
        arguments = {}
    if name == "grid_tool":
        tool = str(arguments.get("tool", "")).strip()
        if tool not in ALLOWED:
            return _text_result(f"Tool '{tool}' is not exposed by this server.", True)
        tool_input = str(arguments.get("input", ""))
    elif name in ALLOWED:
        tool = name
        tool_input = str(arguments.get("input", ""))
    elif name in EXTRA_READ_ONLY:
        try:
            output = _extra_tool(name, arguments)
        except Exception as exc:
            return _text_result(f"GRID error: {exc}", True)
        return _text_result(output or "")
    else:
        return _text_result(f"Unknown tool '{name}'.", True)
    try:
        return _text_result(Tools.execute(tool, tool_input))
    except Exception as exc:
        return _text_result(f"GRID error: {exc}", True)


def main():
    Tools.skilldocs = SkillDocManager()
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
                    "serverInfo": {"name": "grid", "version": "3.0"},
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
            name = str(params.get("name", ""))
            result = _call_tool(name, params.get("arguments"))
            _send({"jsonrpc": "2.0", "id": request_id, "result": result})
        else:
            _send({
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32601, "message": f"unknown method {method}"},
            })


if __name__ == "__main__":
    main()
