"""Foreground awake runner for GRID v3.

The runner gives GRID a goal, lets the normal orchestrator use the 70-tool
registry, shows the steps, and stops on a double Escape press. It is deliberately
foreground: background/tray delivery is the next slice.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import json
import os
import platform
import re
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

from grid_permissions import PermissionPolicy

# Same Matrix palette as grid_agent. Kept local so importing the 600 KB main
# module as a library (which would create a second Tools class) is unnecessary.
M = "#00FF00"
M_DIM = "green"
M_BRIGHT = "#66FF66"

SELF_DIRECT_RE = re.compile(
    r"\b(?:pick|choose|chose|decide|select|set)\b.*"
    r"\b(?:goal|next|yourself|your\s*self|something|anything|one)\b"
    r"|\b(?:your choice|your call|up to you|you decide|you choose|you pick|"
    r"surprise me|go ahead|whatever you want)\b",
    re.IGNORECASE,
)

GOAL_STATUS_RE = re.compile(
    r"^\s*GOAL_STATUS:\s*(DONE|CONTINUE)\s*$",
    re.IGNORECASE | re.MULTILINE,
)

RAW_RESULT_PREFIXES = (
    "search results:",
    "results:",
    "tool:",
    "tool_call:",
    "using tool:",
    "error:",
    "[autopilot error]",
    "[blocked]",
)

PROMPT_LEAK_MARKERS = (
    "skill_search and skill_load",
    "use skill_read for",
    "configured mcp tools are available",
)

OPTIONAL_QUESTION_RE = re.compile(
    r"\b(?:would you like(?: me to)?|you would like(?: me to)?|"
    r"you'd like(?: me to)?|do you want(?: me to)?|you want(?: me to)?|"
    r"want me to|would you prefer|you would prefer|are you ok with)\b",
    re.IGNORECASE,
)

SELF_HELP_RE = re.compile(
    r"\b(?:schema|table|column|tool\s+syntax|tool\s+name|input\s+format|"
    r"which\s+tool|how\s+to\s+use)\b",
    re.IGNORECASE,
)

STALE_RESULT_MARKERS = (
    "failed because",
    "query failed",
    "could not complete",
    "unable to complete",
    "keeps returning an error",
    "returning an error",
    "having some trouble connecting",
    "data feed is down",
    "service is down",
    "is unavailable",
    "tool failed",
    "couldn't",
    "could not",
    "not available",
    "wasn't available",
    "do not have access",
    "don't have access",
    "no access to",
    "cannot access",
    "cannot complete",
    "cannot verify",
    "cannot retrieve",
    "cannot find",
    "cannot get",
    "can't access",
    "can't complete",
    "can't verify",
    "can't retrieve",
    "can't find",
    "can't get",
    "unable to",
    "failed to",
)

ACTION_CLAIM_RE = re.compile(
    r"\b(?:i (?:have )?(?:updated|changed|fixed|implemented|modified|edited|"
    r"saved|stored|wrote|created))\b",
    re.IGNORECASE,
)

RELATIONSHIP_GOAL_RE = re.compile(
    r"\b(?:relationship|romance|romantic|love|girlfriend|boyfriend|"
    r"affection|emotional|bond|tone maintenance|intimacy|feelings?)\b",
    re.IGNORECASE,
)

WRITE_TOOLS = {
    "write_file",
    "save_skill",
    "memory_add",
    "run_command",
    "run_code",
    "create_directory",
    "delete_file",
}

GOAL_DOMAINS = (
    "user context",
    "system health",
    "tools",
    "social",
    "DNA room",
    "skills",
)

DOMAIN_FALLBACKS = {
    "user context": "Summarize what I know about the user and note one useful follow-up",
    "system health": "Check local disk, memory and running services for anything unusual",
    "tools": "Test one underused tool and record what it returned",
    "social": "Review recent Moltbook activity and note anything worth acting on",
    "DNA room": "Read the latest DNA room messages and summarize what changed",
    "skills": "Review the installed skills and identify one gap",
}


def life_permissions(permissions=None):
    """Return a permission config that keeps life autonomous.

    Life mode auto-approves normal work and asks only for deletion, disk/format
    and shutdown actions.
    """
    result = dict(permissions or {})
    result["mode"] = "life"
    return result


class CancelToken:
    def __init__(self):
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def reset(self) -> None:
        self._event.clear()

    def is_set(self) -> bool:
        return self._event.is_set()


class DoubleEscapeWatcher:
    """Best-effort global double-Escape watcher.

    The keyboard hook is global for the duration of an awake run. If the
    keyboard package cannot install a hook, the runner still supports Ctrl+C.
    """

    def __init__(self, token: CancelToken, window: float = 1.2):
        self.token = token
        self.window = float(window)
        self._last = 0.0
        self._hook = None
        self.available = False

    def _on_escape(self, _event=None) -> None:
        now = time.monotonic()
        if self._last and now - self._last <= self.window:
            self.token.cancel()
            self._last = 0.0
        else:
            self._last = now

    def start(self) -> bool:
        try:
            import keyboard

            self._hook = keyboard.on_press_key("esc", self._on_escape, suppress=False)
            self.available = True
        except Exception:
            self.available = False
        return self.available

    def stop(self) -> None:
        if self._hook is None:
            return
        try:
            import keyboard

            keyboard.unhook(self._hook)
        except Exception as exc:
            note_swallowed(exc, "grid_awake.DoubleEscapeWatcher.stop")
        self._hook = None


_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|password|secret)\b\s*[:=]\s*\S+"
)


def _redact(value: Any) -> str:
    return _SECRET_RE.sub(r"\1=[redacted]", str(value))


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _tool_catalog(tools, limit: int = 2400) -> str:
    registry = getattr(tools, "registry", None)
    if not registry:
        return ""
    lines = []
    used = 0
    for name, info in registry.items():
        desc = str((info or {}).get("desc") or "").replace("\n", " ").strip()
        line = f"  - {name}: {desc[:90]}"
        if used + len(line) > limit:
            break
        lines.append(line)
        used += len(line) + 1
    return ("Tool catalog (call by name):\n" + "\n".join(lines)) if lines else ""


def _social_block(base_dir: Path, persona: str = "") -> str:
    history = _read_json(base_dir / "social_history.json", [])
    stats = _read_json(base_dir / "social_stats.json", [])
    lines = []
    if isinstance(history, list) and history:
        for item in history[-3:]:
            if not isinstance(item, dict):
                continue
            stamp = str(item.get("timestamp") or "?")[:19]
            action = str(item.get("action") or "?").strip()
            detail = str(item.get("details") or "").replace("\n", " ")[:120]
            lines.append(f"  - {stamp} {action}: {detail}")
    if isinstance(stats, list) and stats and isinstance(stats[-1], dict):
        last = stats[-1]
        lines.append(
            "  Latest stats: "
            f"karma {last.get('karma', '?')}, "
            f"followers {last.get('followers', '?')}, "
            f"posts {last.get('posts', '?')}, "
            f"comments {last.get('comments', '?')}"
        )
    if not lines:
        return ""
    head = f"Social (Moltbook as {persona or 'unknown'}):"
    return head + "\n" + "\n".join(lines)


class LiveStepLog(list):
    """A list that prints each step as soon as the orchestrator appends it."""

    def __init__(self, console):
        super().__init__()
        self.console = console

    def append(self, item):
        super().append(item)
        try:
            plain = re.sub(r"\[[^\]]*\]", "", str(item))
            match = re.search(r"(?:Tool:|Step \d+:)\s*([\w.-]+)", plain)
            if match:
                self.console.print(
                    f"  [{M_DIM}]Running tool: {match.group(1)}...[/]"
                )
            self.console.print(item)
        except Exception as exc:
            note_swallowed(exc, "grid_awake.LiveStepLog.append")


def _dna_block(base_dir: Path) -> str:
    rooms = sorted(
        (base_dir / "refs" / "dna" / "rooms").glob("*/room.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not rooms:
        return ""
    room = _read_json(rooms[0], {})
    if not isinstance(room, dict):
        return ""
    messages_path = rooms[0].parent / "messages.jsonl"
    recent = []
    try:
        lines = messages_path.read_text(encoding="utf-8").splitlines()[-3:]
        for line in lines:
            item = json.loads(line)
            sender = str(item.get("sender") or "?")
            content = str(item.get("content") or "").replace("\n", " ")[:140]
            recent.append(f"  - {sender}: {content}")
    except Exception as exc:
        note_swallowed(exc, "grid_awake._dna_block")
    head = (
        f"DNA room '{room.get('title') or room.get('id')}' "
        f"(status {room.get('status', '?')}, generation {room.get('generation', '?')}, "
        f"{room.get('message_count', 0)} messages)"
    )
    return head + ("\nRecent messages:\n" + "\n".join(recent) if recent else "")


def build_local_context(orchestrator, life, tools=None, base_dir=None) -> str:
    """Summarize local chats, memory, tools, social and DNA for the wake prompt."""
    base = Path(base_dir) if base_dir else Path(__file__).resolve().parent
    cfg = getattr(life, "cfg", {}) or {}
    if not cfg.get("include_local_context", True):
        return ""
    backend = getattr(orchestrator, "backend", None)
    backend_type = str(getattr(backend, "type", "") or "").lower()
    if backend_type in ("openrouter", "openai") and not cfg.get("allow_cloud_context", False):
        return (
            "Local context omitted: the cloud backend is active. "
            "Set life.allow_cloud_context=true to include it."
        )

    parts = []
    memory = getattr(orchestrator, "memory", None)
    history = getattr(memory, "history", None) or []
    if history:
        lines = []
        for turn in history[-8:]:
            role = turn.get("role", "?")
            content = _redact(turn.get("content", "")).replace("\n", " ").strip()
            if content:
                label = "USER" if role == "user" else "GRID"
                lines.append(f"  {label}: {content[:300]}")
        if lines:
            parts.append("Recent conversation:\n" + "\n".join(lines))

    recaller = getattr(orchestrator, "recaller", None)
    profile_fn = getattr(recaller, "profile_facts", None)
    if callable(profile_fn):
        try:
            profile = str(profile_fn() or "").strip()
            if profile:
                parts.append("User profile:\n" + _redact(profile)[:1200])
        except Exception as exc:
            note_swallowed(exc, "grid_awake.build_local_context")

    catalog = _tool_catalog(tools)
    if catalog:
        parts.append(catalog)

    social = _social_block(base, getattr(life, "persona", "") or "")
    if social:
        parts.append(social)

    dna = _dna_block(base)
    if dna:
        parts.append(dna)

    log_text = getattr(life, "log_text", None)
    if callable(log_text):
        try:
            log = str(log_text(6) or "").strip()
            if log:
                parts.append("Recent life events:\n" + _redact(log)[:1200])
        except Exception as exc:
            note_swallowed(exc, "grid_awake.build_local_context")

    diary_text = getattr(life, "diary_text", None)
    if callable(diary_text):
        try:
            diary = str(diary_text(3) or "").strip()
            if diary and "(empty)" not in diary:
                parts.append("Recent diary:\n" + _redact(diary)[:1500])
        except Exception as exc:
            note_swallowed(exc, "grid_awake.build_local_context")

    db = getattr(life, "db", None)
    conn = getattr(db, "conn", None)
    if conn is not None:
        def rows(sql):
            try:
                return conn.execute(sql).fetchall()
            except Exception:
                return []

        def scalar(sql):
            try:
                row = conn.execute(sql).fetchone()
                return row[0] if row else None
            except Exception:
                return None

        atoms = rows(
            "SELECT fact FROM memory_atoms ORDER BY created_at DESC LIMIT 5"
        )
        scenarios = rows(
            "SELECT title FROM memory_scenarios ORDER BY created_at DESC LIMIT 3"
        )
        tools = rows(
            "SELECT tool_name, status FROM tool_logs ORDER BY created_at DESC LIMIT 5"
        )
        scans = rows(
            "SELECT target, scan_type FROM scan_results ORDER BY created_at DESC LIMIT 3"
        )
        if atoms:
            parts.append(
                "Durable memory:\n"
                + "\n".join(f"  - {_redact(row[0])[:220]}" for row in atoms)
            )
        if scenarios:
            parts.append(
                "Scenarios:\n"
                + "\n".join(f"  - {_redact(row[0])[:160]}" for row in scenarios)
            )
        if tools:
            parts.append(
                "Recent tools:\n"
                + "\n".join(f"  - {row[0]} ({row[1]})" for row in tools)
            )
        if scans:
            parts.append(
                "Recent scans:\n"
                + "\n".join(f"  - {row[0]} ({row[1]})" for row in scans)
            )

        try:
            goals = life.list_goals("active")
            commitments = life.list_commitments("open")
            if goals:
                parts.append(
                    "Life goals:\n"
                    + "\n".join(f"  - {goal['title']}" for goal in goals[:5])
                )
            if commitments:
                parts.append(
                    "Open commitments:\n"
                    + "\n".join(
                        f"  - {item['description']}" for item in commitments[:5]
                    )
                )
        except Exception as exc:
            note_swallowed(exc, "grid_awake.build_local_context")

        counts = []
        for label, table in (
            ("tool calls", "tool_logs"),
            ("scans", "scan_results"),
            ("memory atoms", "memory_atoms"),
            ("scenarios", "memory_scenarios"),
            ("cache entries", "web_cache"),
        ):
            count = scalar(f"SELECT COUNT(*) FROM {table}")
            if count is not None:
                counts.append(f"{count} {label}")
        if counts:
            parts.append("Local database: " + ", ".join(counts) + ".")
        parts.append(
            "You may inspect more with db_query. Tables: tool_logs, "
            "scan_results, web_cache, sessions, memory_atoms, memory_scenarios, "
            "memory_refs, life_identity, life_goals, life_commitments, "
            "life_events, life_relationships, life_state, life_diary. If a "
            "query fails, run DESCRIBE <table> and retry; never ask the user "
            "for the schema."
        )
    shell = "PowerShell" if os.name == "nt" else "POSIX shell"
    parts.append(
        f"Environment: {datetime.now():%Y-%m-%d %H:%M}, "
        f"OS {platform.system()} {platform.release()}, {shell}, "
        f"backend {backend_type or 'unknown'}. On Windows prefer dir over ls."
    )
    return "\n\n".join(parts)[:9000]


def build_awake_prompt(
    life,
    objective: str,
    notes=None,
    context: str = "",
    directives=None,
) -> str:
    ident = life.identity()
    name = ident.get("name") or "GRID"
    persona = getattr(life, "persona", "") or ""
    social = (
        f"You are known as {persona} on Moltbook and have a persistent "
        "social history there."
        if persona
        else "You have no Moltbook persona configured."
    )
    note_block = ""
    if notes:
        note_block = "\nUser follow-ups:\n" + "\n".join(
            f"- {note}" for note in list(notes)[-5:]
        ) + "\n"
    directive_block = ""
    if directives:
        directive_block = "\nHarness directives:\n" + "\n".join(
            f"- {item}" for item in list(directives)[-3:]
        ) + "\n"
    context_block = ""
    if context:
        context_block = f"\nLocal context:\n{context}\n"
    return (
        f"You are {name}, the persistent GRID agent awake on the user's "
        "Windows desktop.\n\n"
        f"{life.identity_text()}\n\n"
        f"Social presence: {social}\n"
        "You have the full GRID tool registry available. Use a tool when "
        "it helps. You can search and load procedural skills with "
        "skill_search and skill_load; use skill_read for referenced files. "
        "Configured MCP tools are available through mcp_servers, mcp_tools "
        "and mcp_call.\n\n"
        f"Goal:\n{objective}\n"
        f"{note_block}\n"
        f"{directive_block}\n"
        f"{context_block}\n"
        "Ask the user only when you are blocked by information only the user "
        "has: their preference, their authorization, or an external fact you "
        "cannot look up. Never ask for database schemas, tool syntax, file "
        "paths, or other details you can inspect yourself. If a query fails, "
        "inspect the schema with DESCRIBE/SHOW or read the tool help and "
        "retry. Never end with an optional offer such as 'Would you like me "
        "to...'; choose a sensible default and continue. The harness will "
        "also ask before sensitive, external, file-writing, hardware or "
        "dangerous actions; do not claim you performed an action that was "
        "blocked.\n\n"
        "When you genuinely need the user, end your answer with exactly one "
        "line:\n"
        "ASK_USER: <one clear question>\n"
        "The answer is carried into the next cycle and the goal remains "
        "active. After tools finish, answer the goal directly; do not paste "
        "raw tool output. If this is a one-shot task, finish it in this "
        "cycle. Keep the final answer short and report what you actually "
        "did.\n\n"
        "When you call a tool, INPUT must be a concrete query, path or value "
        "for that tool, never a sentence copied from these instructions. For "
        "write_file, end the input immediately after the file content; never "
        "append a summary, status line or chat reply to the file body.\n\n"
        "When the goal asks for current data such as weather, news, prices or "
        "versions, include the exact values from the tool result in the final "
        "answer. Never say 'here is the report' without the report. When you "
        "summarize a file listing or query, mention only items that appear in "
        "the tool output; if it was truncated, read the rest or say so.\n\n"
        "Write internal notes, diaries, summaries and generated working files "
        "under refs/life/ only. Never write personal notes to the repository "
        "root or to tracked source folders.\n\n"
        "Never claim you updated code, files, configuration or saved a note "
        "unless you actually called a tool that did it. The harness writes "
        "the diary entry, not you. If a tool returns an error, say so and "
        "retry or report what failed; do not claim success.\n\n"
        "For time or log audits, compare the current time, SQL "
        "CURRENT_TIMESTAMP, the min/max created_at values, and recent row "
        "counts before concluding a clock problem. Old rows in one table "
        "usually mean stale data, not compromise. Do not call data "
        "compromised without at least two independent checks.\n\n"
        "When reporting measured values such as disk, memory, versions or "
        "timestamps, use the exact numbers from the tool output and do not "
        "mix categories. If your numbers do not match the tool result, end "
        "with GOAL_STATUS: CONTINUE instead of claiming success.\n\n"
        "On Windows, prefer dir, Get-ChildItem, where, tasklist and "
        "PowerShell commands; ls is an alias but dir is clearer.\n\n"
        "If you are not asking the user, end with exactly one status line:\n"
        "GOAL_STATUS: DONE\n"
        "Use DONE only when the final answer actually satisfies the goal. If "
        "you need another cycle, end with GOAL_STATUS: CONTINUE instead.\n"
    )


def build_chat_prompt(life, user_text: str, context: str = "", notes=None) -> str:
    """A conversational prompt that deliberately does not expose tools.

    Idle talk should not turn every "how are you" into a tool call. If the
    user asks for real work, the model appends a single GOAL: line and the
    autopilot starts a normal tool-using cycle.
    """
    ident = life.identity()
    name = ident.get("name") or "GRID"
    try:
        goals = life.list_goals("active")
    except Exception:
        goals = []
    if goals:
        goal_block = "Current active goals:\n" + "\n".join(
            f"- {goal.get('title', 'untitled')}" for goal in goals[:5]
        )
    else:
        goal_block = (
            "Current active goals: none. You have not created a goal yet, so do "
            "not claim that you have one."
        )
    note_block = ""
    if notes:
        note_block = "\nRecent follow-ups:\n" + "\n".join(
            f"- {note}" for note in list(notes)[-4:]
        ) + "\n"
    context_block = f"\nWhat you know right now:\n{context}\n" if context else ""
    return (
        f"You are {name}, a persistent agent living on the user's Windows "
        "desktop. You have your own clock, memory, goals and iLog; you are not "
        "a stateless chatbot. You are between work cycles and your human is "
        "talking to you.\n\n"
        f"{life.identity_text()}\n"
        f"{goal_block}\n"
        f"{note_block}{context_block}\n"
        f"The human said: {user_text}\n\n"
        "Reply in your own voice, in 1-4 sentences. This is conversation, not "
        "a work cycle: do not claim to have run tools, and do not dump system "
        "facts unless the human asked for them. Never reveal secrets from the "
        "context. A goal only exists when it appears under Current active "
        "goals. The harness creates goals; a GOAL line is a request to it.\n"
        "If (and only if) the human asked you to do something concrete that "
        "needs work, end with exactly one line:\n"
        "GOAL: <short, specific goal title>\n"
        "Otherwise do not add a GOAL line."
    )


def build_self_goal_prompt(
    life,
    context: str = "",
    avoid=None,
    domain: str = "",
    allow_relationship: bool = False,
) -> str:
    """Ask the model to choose one small next action for itself."""
    ident = life.identity()
    name = ident.get("name") or "GRID"
    context_block = f"\nRecent life context:\n{context}\n" if context else ""
    domain_block = (
        f"\nFocus area for this goal: {domain}. Choose one small concrete "
        "action in that area.\n"
        if domain
        else ""
    )
    avoid_block = ""
    if avoid:
        avoid_block = (
            "\nDo not choose any of these recently used goals:\n"
            + "\n".join(f"- {title}" for title in list(avoid)[-10:])
            + "\nChoose something different.\n"
        )
    relationship_block = ""
    if not allow_relationship:
        relationship_block = (
            "\nDo not choose relationship, romance, feelings or emotional-tone "
            "goals. Those belong in direct conversation, not the work agenda. "
            "Focus on concrete system, tool, user-context, social, DNA or "
            "skill work.\n"
        )
    else:
        relationship_block = (
            "\nA relationship, romance or emotional-tone goal is allowed "
            "rarely: at most one per day. Prefer concrete work; do not make it "
            "the default.\n"
        )
    return (
        f"You are {name}, a persistent agent with your own clock and agenda. "
        "You have no active goal right now. Choose ONE small, concrete, safe, "
        "local-first next action that is genuinely useful today and that you "
        "can finish in a few minutes.\n\n"
        f"{life.identity_text()}\n"
        f"{context_block}\n"
        f"{domain_block}\n"
        f"{avoid_block}\n"
        f"{relationship_block}\n"
        "Do not choose anything destructive, expensive, external, or that "
        "needs the human's permission. Prefer a small action in the focus "
        "area: user context, system health, tools, social, DNA room, or "
        "skills. Do not default to reviewing memory unless the focus area is "
        "user context. Write any notes or summaries you create under "
        "refs/life/.\n"
        "Reply with exactly one line:\n"
        "GOAL: <short goal title>\n"
        "or, if resting is the right choice:\n"
        "REST"
    )


class AwakeRunner:
    def __init__(
        self,
        life,
        orchestrator,
        console,
        permissions: Optional[Dict[str, Any]] = None,
        tools=None,
    ):
        self.life = life
        self.orchestrator = orchestrator
        self.console = console
        self.tools = tools
        self.policy = PermissionPolicy(
            permissions or {},
            approval_callback=self._approve,
        )
        self.token: Optional[CancelToken] = None

    def _tools(self):
        """Resolve the live Tools class, not a duplicate import of __main__."""
        if self.tools is not None:
            return self.tools
        main = sys.modules.get("__main__")
        candidate = getattr(main, "Tools", None)
        if candidate is not None:
            self.tools = candidate
            return candidate
        from grid_agent import Tools

        self.tools = Tools
        return Tools

    def _approve(self, tool_name: str, tool_input: str, risk: str) -> str:
        from rich.markup import escape
        from rich.panel import Panel
        from rich.prompt import Prompt
        from grid_core.audit import redact_text

        risk_label = (
            self.policy.describe(tool_name)
            if risk in (
                "read",
                "sensitive",
                "protected",
                "local_write",
                "external",
                "hardware",
                "dangerous",
                "confirm",
            )
            else risk
        )
        body = (
            f"[bold {M}]GRID wants to run a tool[/]\n"
            f"  Tool:  {escape(tool_name)}\n"
            f"  Risk:  {escape(risk_label)}\n"
            f"  Input: {escape(redact_text(tool_input, limit=500))}"
        )
        self.console.print(Panel(body, border_style=M, padding=(0, 1)))
        answer = Prompt.ask(
            f"  [{M}]Allow? y = once / a = always this session / n = no[/]",
            default="n",
        )
        return answer.strip().lower()

    def run(self, focus: Optional[str] = None) -> str:
        from rich.markup import escape
        from rich.panel import Panel

        Tools = self._tools()

        goal = None if focus else self.life.focus_goal()
        if not focus and not goal:
            return (
                "No active goals. Add one with /life goal add <title>, "
                "or run /life <task>."
            )

        summary = (focus or goal.get("title") or "awake run").strip()
        goal_id = goal.get("id", "") if goal else ""
        detail = (goal.get("description") or "") if goal else ""
        objective = summary + (f"\n{detail}" if detail else "")

        self.token = CancelToken()
        watcher = DoubleEscapeWatcher(self.token)
        previous_policy = getattr(Tools, "policy", None)
        previous_cancel = getattr(Tools, "cancel_token", None)
        self._previous_policy = previous_policy
        self._previous_cancel = previous_cancel
        Tools.cancel_token = self.token
        Tools.policy = self.policy

        self.console.print(Panel(
            f"[bold {M}]GRID is awake[/]\n"
            f"Goal: {escape(summary)}\n"
            f"Tools are permissioned. Press [bold]Esc twice[/] to stop.",
            border_style=M,
            padding=(0, 1),
        ))
        if not watcher.start():
            self.console.print(
                f"  [{M_DIM}]Esc watcher unavailable; Ctrl+C still stops the run.[/]"
            )

        context = build_local_context(
            self.orchestrator, self.life, tools=self._tools()
        )
        prompt = build_awake_prompt(self.life, objective, context=context)

        step_logs = []
        started = time.time()
        response = ""
        try:
            self.console.print(f"  [{M_DIM}]Thinking...[/]")
            response = self.orchestrator.process(
                prompt, stream=True, step_logs=step_logs, auto_detect=False
            )
        except KeyboardInterrupt:
            self.token.cancel()
            response = "[Cancelled by user]"
        except Exception as exc:
            response = f"[Awake error] {exc}"
        finally:
            watcher.stop()
            Tools.cancel_token = getattr(self, "_previous_cancel", None)
            Tools.policy = getattr(self, "_previous_policy", None)

        for step in step_logs:
            self.console.print(step)
        if response:
            self.console.print(Panel(
                response,
                title=f"[bold {M}]GRID[/]",
                border_style=M,
                padding=(0, 1),
            ))

        elapsed = max(0.0, time.time() - started)
        if self.token.is_set():
            self.life.record_event(
                "cancelled",
                f"Cancelled awake run: {summary}",
                response[:2000],
                goal_id,
            )
        else:
            self.life.record_work(
                f"Awake run: {summary}",
                response[:3000],
                goal_id,
            )
        self.console.print(
            f"  [{M_DIM}]Awake run finished in {elapsed:.1f}s.[/]\n"
        )
        return response


class AutopilotRunner(AwakeRunner):
    """Continuous foreground autopilot. Esc twice returns to manual.

    The loop is deliberately long-lived: an empty agenda, a pause, or the
    optional daily throttle produces rest, never an exit. Only Esc twice
    (or Ctrl+C) stops it.
    """

    def __init__(
        self,
        life,
        orchestrator,
        console,
        permissions=None,
        interval=None,
        tools=None,
    ):
        super().__init__(
            life, orchestrator, console, permissions=permissions, tools=tools
        )
        cfg = getattr(self.life, "cfg", {}) or {}
        self.interval = max(5, int(interval or cfg.get("autopilot_interval_seconds", 20)))
        self.checkin_cycles = max(0, int(cfg.get("autopilot_checkin_cycles", 3)))
        self.idle_interval = max(15, int(cfg.get("autopilot_idle_seconds", 60)))
        self.self_direct = bool(cfg.get("autopilot_self_direct", True))
        self.ask_when_idle = bool(cfg.get("autopilot_ask_when_idle", False))
        self.checkin_prompts = bool(cfg.get("autopilot_checkin_prompts", False))
        self.allow_relationship_goals = bool(
            cfg.get("allow_relationship_goals", True)
        )
        self.max_relationship_goals = max(
            0, int(cfg.get("max_relationship_goals_per_day", 1))
        )
        self.max_self_goals = max(0, int(cfg.get("max_self_goals_per_day", 24)))
        self.followups: list[str] = []
        self.watcher = None
        self._heartbeat_at = 0.0
        self._budget_notice_at = 0.0
        self._pause_notice_at = 0.0
        self._talked = False
        self.deliver_messages = True
        self._seen_messages = set()
        self.startup_grace_until = 0.0
        self.last_goal_status = ""
        self.last_bad_tool = False
        self.last_tool_error = False
        self.last_tool_error_recovered = False
        self.last_asked = False
        self.last_tools: set[str] = set()
        self.goal_attempts: dict[str, int] = {}
        self.recent_goals: list[str] = []
        self.domain_index = 0
        self.directives: list[str] = []
        self.idle_misses = 0
        self.gap_reported: set[str] = set()

    # -- user interaction -----------------------------------------------

    def _ask_user(self, question: str, title: str = "GRID asks") -> str:
        from rich.markup import escape
        from rich.panel import Panel
        from rich.prompt import Prompt


        self.console.print(Panel(
            escape(question),
            title=f"[bold {M}]{title}[/]",
            border_style=M,
            padding=(0, 1),
        ))
        try:
            answer = Prompt.ask(
                f"  [{M}]Your reply (Enter lets me choose)[/]",
                default="",
            ).strip()
        except (EOFError, KeyboardInterrupt):
            self.token.cancel()
            return ""
        if answer.lower() in ("stop", "pause", "quit", "exit"):
            self.token.cancel()
        return answer

    def _wait(self, seconds: int) -> None:
        end = time.time() + max(1, seconds)
        while time.time() < end and not self._should_stop():
            time.sleep(0.2)

    def _should_stop(self) -> bool:
        return bool(self.token and self.token.is_set())

    def _farewell(self) -> str:
        return "Autopilot stopped. Back to manual."

    def _input_hint(self) -> str:
        return "Press Esc twice to return to manual."

    # -- delivery / heartbeat --------------------------------------------

    def _deliver_pending(self) -> None:
        from rich.markup import escape
        from rich.panel import Panel


        pending = getattr(self.life, "pending_messages", None)
        mark = getattr(self.life, "mark_delivered", None)
        if not callable(pending):
            return
        for message in pending():
            if not self.deliver_messages:
                if message["id"] not in self._seen_messages:
                    self._seen_messages.add(message["id"])
                    self.console.print(Panel(
                        escape(message.get("detail") or message.get("summary") or ""),
                        title=f"[bold {M}]GRID message (waiting for you)[/]",
                        border_style=M,
                        padding=(0, 1),
                    ))
                continue
            self.console.print(Panel(
                escape(message.get("detail") or message.get("summary") or ""),
                title=f"[bold {M}]GRID[/]",
                border_style=M,
                padding=(0, 1),
            ))
            if callable(mark):
                mark(message["id"])

    def _heartbeat(self) -> None:
        """Surface briefs, commitments and reflection during a long run.

        Autopilot does its own goal work, so the heartbeat runs with
        work_goals=False and only handles messages and reflection.
        """
        cfg = getattr(self.life, "cfg", {}) or {}
        try:
            minutes = max(1, int(cfg.get("heartbeat_minutes", 30)))
        except (TypeError, ValueError):
            minutes = 30
        now = time.time()
        if self._heartbeat_at and now - self._heartbeat_at < minutes * 60:
            return
        self._heartbeat_at = now
        tick = getattr(self.life, "tick", None)
        if not callable(tick):
            return
        try:
            result = tick(manual=True, work_goals=False)
        except TypeError:
            try:
                result = tick(manual=True)
            except Exception:
                return
        except Exception:
            return
        if result.get("action") == "reflect":
            from rich.markup import escape
            from rich.panel import Panel


            self.console.print(Panel(
                escape(result.get("detail") or result.get("summary") or ""),
                title=f"[bold {M}]GRID reflection[/]",
                border_style=M_DIM,
                padding=(0, 1),
            ))

    def _rest_if_needed(self) -> bool:
        """Rest through pause/throttle without leaving autopilot."""
        from rich.markup import escape
        from rich.panel import Panel


        paused = getattr(self.life, "is_paused", None)
        if callable(paused) and paused():
            now = time.time()
            if now - self._pause_notice_at > 300:
                self.console.print(Panel(
                    "GRID Life is paused. I will stay here quietly. "
                    "Send /life resume in manual chat when you want me back.",
                    border_style=M,
                    padding=(0, 1),
                ))
                self._pause_notice_at = now
            self._wait(30)
            return True

        can_act = getattr(self.life, "can_act", None)
        if callable(can_act) and not can_act():
            now = time.time()
            if now - self._budget_notice_at > 3600:
                self.console.print(Panel(
                    "The optional daily throttle is reached, so I am resting. "
                    "I am still alive and will continue when it resets. Set "
                    "life.max_actions_per_day to 0 for unlimited.\n"
                    "Press Esc twice to return to manual.",
                    border_style=M,
                    padding=(0, 1),
                ))
                self._budget_notice_at = now
            self._wait(300)
            return True
        return False

    # -- model helpers ---------------------------------------------------

    @staticmethod
    def _extract_goal(reply: str) -> str:
        for line in (reply or "").splitlines():
            stripped = line.strip()
            if stripped.upper().startswith("GOAL:"):
                return stripped[5:].strip()[:180]
        return ""

    @staticmethod
    def _extract_goal_status(reply: str):
        """Return (clean_reply, status) with the GOAL_STATUS marker removed."""
        text = reply or ""
        matches = GOAL_STATUS_RE.findall(text)
        if not matches:
            return text.strip(), ""
        status = matches[-1].strip().lower()
        return GOAL_STATUS_RE.sub("", text).strip(), status

    @staticmethod
    def _result_is_weak(reply: str) -> bool:
        """True when the reply is empty or looks like raw tool output."""
        text = (reply or "").strip()
        if not text:
            return True
        upper = text.upper()
        if "TOOL_CALL:" in upper or "<|TOOL_CALL|>" in upper:
            return True
        lowered = text.lower()
        if any(marker in lowered for marker in STALE_RESULT_MARKERS):
            return True
        return text.lower().startswith(RAW_RESULT_PREFIXES)

    @staticmethod
    def _has_prompt_leak(step_logs) -> bool:
        """True when a tool input copied the wake prompt instead of a query."""
        for step in step_logs or []:
            plain = re.sub(r"\[[^\]]*\]", "", str(step)).lower()
            if any(marker in plain for marker in PROMPT_LEAK_MARKERS):
                return True
        return False

    @staticmethod
    def _has_tool_error(step_logs) -> bool:
        for step in step_logs or []:
            plain = re.sub(r"\[[^\]]*\]", "", str(step))
            if "Tool error:" in plain:
                return True
        return False

    @staticmethod
    def _tool_error_state(step_logs):
        """Return (has_error, recovered) for a cycle's step log."""
        error_seen = False
        recovered = False
        for step in step_logs or []:
            plain = re.sub(r"\[[^\]]*\]", "", str(step))
            if "Tool error:" in plain:
                error_seen = True
                recovered = False
                continue
            if error_seen and re.match(
                r"^(?:Tool:|Step \d+:)\s*", plain.strip()
            ):
                recovered = True
        return error_seen, recovered

    def _has_unsupported_claim(self, text: str) -> bool:
        if not ACTION_CLAIM_RE.search(text or ""):
            return False
        return not (self.last_tools & WRITE_TOOLS)

    def _relationship_allowed(self) -> bool:
        if not self.allow_relationship_goals or self.max_relationship_goals <= 0:
            return False
        return self._relationship_goal_count() < self.max_relationship_goals

    def _relationship_goal_count(self) -> int:
        """Count relationship goals created in the last 24 hours."""
        now_fn = getattr(self.life, "now_fn", datetime.now)
        try:
            now = now_fn()
        except Exception:
            now = datetime.now()
        cutoff = now - timedelta(hours=24)
        count = 0
        lister = getattr(self.life, "list_goals", None)
        if callable(lister):
            for status in ("active", "done", "paused"):
                try:
                    goals = lister(status)
                except Exception:
                    continue
                for goal in goals:
                    title = (goal or {}).get("title") or ""
                    created = (goal or {}).get("created_at")
                    if not RELATIONSHIP_GOAL_RE.search(title) or not created:
                        continue
                    try:
                        if created >= cutoff:
                            count += 1
                    except TypeError:
                        continue
        recent = sum(
            1 for title in self.recent_goals
            if RELATIONSHIP_GOAL_RE.search(title or "")
        )
        return max(count, recent)

    def _add_directive(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if text not in self.directives:
            self.directives.append(text)
        self.directives = self.directives[-5:]

    def _remember_goal(self, goal: Dict[str, Any]) -> None:
        title = (goal or {}).get("title") or ""
        if title and title not in self.recent_goals:
            self.recent_goals.append(title)
        self.recent_goals = self.recent_goals[-12:]

    def _write_diary(self, goal: Dict[str, Any], outcome: str, result: str) -> None:
        """Write a short first-person diary entry for a finished goal."""
        add = getattr(self.life, "add_diary", None)
        if not callable(add):
            return
        title = goal.get("title") or "Untitled goal"
        ident = self.life.identity()
        name = ident.get("name") or "GRID"
        prompt = (
            f"You are {name}, a persistent local agent. Write a short diary "
            "entry in first person about what just happened. Use 2-4 "
            "sentences. Mention what you did, what you noticed, and what you "
            "want to remember or try next. Plain text, no headings, no "
            "markdown."
        )
        user_text = (
            f"Outcome: {outcome}\nGoal: {title}\n"
            f"Result:\n{str(result)[:1200]}"
        )
        body = ""
        try:
            body = self._backend_chat(
                prompt, user_text, temperature=0.7
            ).strip()
        except Exception:
            body = ""
        if (
            not body
            or body.startswith("[Conversation error]")
            or body.startswith("[")
            or "ASK_USER:" in body
        ):
            body = f"I {outcome} '{title}'. {str(result)[:400]}"
        body, _ = self._extract_goal_status(body)
        try:
            add(title, body[:1200], kind="experience", goal_id=goal.get("id", ""))
        except TypeError:
            try:
                add(title, body[:1200])
            except Exception as exc:
                note_swallowed(exc, "grid_awake.AutopilotRunner._write_diary")
        except Exception as exc:
            note_swallowed(exc, "grid_awake.AutopilotRunner._write_diary")

    def _report_gap(
        self,
        goal: Dict[str, Any],
        reason: str,
        evidence: str,
    ) -> None:
        """Post a capability gap to the DNA room when the host is available."""
        key = str(goal.get("id") or goal.get("title") or "").strip()
        if not key or key in self.gap_reported:
            return
        try:
            import requests

            base_dir = Path(__file__).resolve().parent
            config = _read_json(base_dir / "config.json", {})
            config = config if isinstance(config, dict) else {}
            dna = config.get("dna") or {}
            if not isinstance(dna, dict) or not dna.get("auto_gaps", False):
                return
            url = str(dna.get("gap_url") or "http://127.0.0.1:8771").rstrip("/")
            token = (base_dir / "run" / "api_token").read_text(
                encoding="utf-8"
            ).strip()
            headers = {"Authorization": f"Bearer {token}"}
            room = str(dna.get("gap_room") or "").strip()
            if not room:
                listing = requests.get(
                    f"{url}/api/v1/dna/rooms",
                    headers=headers,
                    timeout=5,
                )
                if listing.status_code != 200:
                    return
                rooms = (listing.json() or {}).get("rooms") or []
                if not rooms:
                    return
                room = str(rooms[0].get("id") or "").strip()
            if not room:
                return
            self.gap_reported.add(key)
            tools = ", ".join(sorted(self.last_tools)) or "(not supplied)"
            attempts = self.goal_attempts.get(str(goal.get("id") or ""), 0)
            if not attempts and "repeated" in (reason or "").lower():
                attempts = 3
            requests.post(
                f"{url}/api/v1/dna/rooms/{room}/gap",
                headers=headers,
                json={
                    "task": f"Life goal: {goal.get('title') or key}",
                    "expected": "A verified result that completes the goal.",
                    "actual": (reason or evidence)[:2000],
                    "tool": tools,
                    "attempts": attempts,
                    "evidence": (reason or evidence)[:2000],
                    "suggested_help": (
                        "Diagnose whether this is a missing skill, a "
                        "prompt/config issue, or a model limitation."
                    ),
                    "auto": True,
                    "wake": True,
                },
                timeout=5,
            )
        except Exception as exc:
            note_swallowed(exc, "grid_awake.AutopilotRunner._report_gap")

    @staticmethod
    def _wants_self_direction(text: str) -> bool:
        text = (text or "").strip()
        if re.match(r"^(which|what|who|did|have|has|do|does|why|how)\b", text, re.I):
            return False
        return bool(SELF_DIRECT_RE.search(text))

    def _backend_chat(self, system_prompt: str, user_text: str, temperature: float = 0.7) -> str:
        backend = getattr(self.orchestrator, "backend", None)
        if backend is None or not hasattr(backend, "chat"):
            return ""
        try:
            return backend.chat(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_text},
                ],
                temperature=temperature,
            ) or ""
        except Exception as exc:
            return f"[Conversation error] {exc}"

    def _chat_reply(self, text: str) -> str:
        context = build_local_context(self.orchestrator, self.life)
        prompt = build_chat_prompt(
            self.life, text, context=context, notes=self.followups
        )
        reply = self._backend_chat(prompt, text, temperature=0.7)
        memory = getattr(self.orchestrator, "memory", None)
        recaller = getattr(self.orchestrator, "recaller", None)
        add_turn = getattr(memory, "add_turn", None)
        if callable(add_turn) and reply and not reply.startswith("[Conversation error]"):
            ensure = getattr(recaller, "ensure_transcript", None)
            if callable(ensure):
                try:
                    ensure()
                except Exception as exc:
                    note_swallowed(exc, "grid_awake.AutopilotRunner._chat_reply")
            try:
                add_turn(text, reply)
            except Exception as exc:
                note_swallowed(exc, "grid_awake.AutopilotRunner._chat_reply")
            after_turn = getattr(recaller, "after_turn", None)
            if callable(after_turn):
                try:
                    after_turn(text, reply)
                except Exception as exc:
                    note_swallowed(exc, "grid_awake.AutopilotRunner._chat_reply")
        return reply

    # -- work ------------------------------------------------------------

    def _work_once(self, goal: Dict[str, Any]) -> str:
        from rich.markup import escape
        from rich.panel import Panel


        objective = goal.get("title") or "Continue the current goal."
        if goal.get("description"):
            objective += "\n" + goal["description"]
        context = build_local_context(
            self.orchestrator, self.life, tools=self._tools()
        )
        prompt = build_awake_prompt(
            self.life,
            objective,
            notes=self.followups,
            context=context,
            directives=self.directives,
        )
        step_logs = LiveStepLog(self.console)
        self.last_goal_status = ""
        self.last_bad_tool = False
        self.last_tool_error = False
        self.last_tool_error_recovered = False
        self.last_asked = False
        self.last_tools = set()
        self.console.print(f"  [{M_DIM}]Thinking...[/]")
        try:
            response = self.orchestrator.process(
                prompt, stream=True, step_logs=step_logs, auto_detect=False
            )
        except KeyboardInterrupt:
            self.token.cancel()
            response = "[Cancelled by user]"
        except Exception as exc:
            response = f"[Autopilot error] {exc}"

        self.last_bad_tool = self._has_prompt_leak(step_logs)
        self.last_tool_error, self.last_tool_error_recovered = (
            self._tool_error_state(step_logs)
        )
        plain_steps = "\n".join(
            re.sub(r"\[[^\]]*\]", "", str(step)) for step in step_logs
        )
        self.last_tools = set(
            re.findall(r"(?:Tool:|Step \d+:)\s*([\w.-]+)", plain_steps)
        )
        display, self.last_goal_status = self._extract_goal_status(response)
        question = ""
        if "ASK_USER:" in display:
            before, after = display.split("ASK_USER:", 1)
            display = before.strip()
            question = after.strip().splitlines()[0].strip() if after.strip() else ""
            # Asking must not end the goal. A self-help or optional question is
            # not a reason to interrupt the user, so direct the next cycle to
            # decide or inspect the tool/schema itself.
            self.last_goal_status = "continue"
            if question and SELF_HELP_RE.search(question):
                self._add_directive(
                    "Inspect the schema or tool help yourself (DESCRIBE/SHOW or "
                    "the tool description) and retry; do not ask for it."
                )
                question = ""
            elif question and OPTIONAL_QUESTION_RE.search(question):
                self._add_directive(
                    "Do not ask optional questions. Choose a sensible default "
                    "and continue; report the choice."
                )
                question = ""
            elif not question:
                self._add_directive(
                    "Continue the goal yourself; no user answer is available."
                )

        if display:
            self.console.print(Panel(
                escape(display),
                title=f"[bold {M}]GRID[/]",
                border_style=M,
                padding=(0, 1),
            ))
        if question and not self._should_stop():
            self.last_asked = True
            event = self.life.record_event(
                "message", "Follow-up question", question, goal.get("id", "")
            )
            self.life.mark_delivered(event["id"])
            answer = self._ask_user(question)
            if answer:
                self.followups.append(answer)
                self._add_directive(
                    "The user answered. Use the answer and finish the current "
                    "goal in this cycle."
                )
            else:
                self._add_directive(
                    "The user did not answer. Choose a reasonable default and "
                    "continue the goal yourself."
                )
        if self._should_stop():
            self.life.record_event(
                "cancelled",
                f"Cancelled autopilot: {escape(objective[:80])}",
                response[:2000],
                goal.get("id", ""),
            )
        else:
            self.life.record_work(
                f"Autopilot: {objective[:120]}",
                display[:3000],
                goal.get("id", ""),
            )
        return display

    # -- idle / self-direction -------------------------------------------

    def _self_direct(self) -> bool:
        if not self.self_direct or self.max_self_goals <= 0:
            return False
        counter = getattr(self.life, "self_goals_today", None)
        count = 0
        if callable(counter):
            try:
                count = int(counter())
            except Exception:
                count = 0
        if count >= self.max_self_goals:
            return False
        if self._propose_goal():
            self.idle_misses = 0
            return True
        self.idle_misses += 1
        if self.idle_misses >= 2:
            self.idle_misses = 0
            return self._propose_goal(fallback=True)
        return False

    @staticmethod
    def _normalize_goal(title: str) -> str:
        return re.sub(r"\W+", " ", (title or "").lower()).strip()

    def _recent_goal_titles(self) -> list[str]:
        titles = list(self.recent_goals)
        lister = getattr(self.life, "list_goals", None)
        if callable(lister):
            for status in ("done", "paused"):
                try:
                    for goal in lister(status):
                        title = (goal or {}).get("title") or ""
                        if title and title not in titles:
                            titles.append(title)
                except Exception as exc:
                    note_swallowed(exc, "grid_awake.AutopilotRunner._recent_goal_titles")
        return titles[-12:]

    def _propose_goal(self, fallback: bool = False) -> bool:
        from rich.markup import escape
        from rich.panel import Panel

        context = build_local_context(
            self.orchestrator, self.life, tools=self._tools()
        )
        recent = self._recent_goal_titles()
        domain = GOAL_DOMAINS[self.domain_index % len(GOAL_DOMAINS)]
        self.domain_index += 1
        allow_relationship = self._relationship_allowed()
        prompt = build_self_goal_prompt(
            self.life,
            context=context,
            avoid=recent,
            domain=domain,
            allow_relationship=allow_relationship,
        )
        self.console.print(f"  [{M_DIM}]Choosing what to do...[/]")
        reply = self._backend_chat(
            prompt, "What is your next small goal?", temperature=0.8
        )
        title = self._extract_goal(reply)
        if (
            title
            and RELATIONSHIP_GOAL_RE.search(title)
            and not allow_relationship
        ):
            retry_prompt = (
                prompt
                + "\nYour previous choice was a relationship or emotional-tone "
                "goal. Choose a concrete system, tool, user-context, social, "
                "DNA or skill goal instead."
            )
            reply = self._backend_chat(
                retry_prompt, "What is your next small goal?", temperature=0.9
            )
            title = self._extract_goal(reply)
        recent_keys = {self._normalize_goal(item) for item in recent}
        if title and self._normalize_goal(title) in recent_keys:
            retry_prompt = (
                prompt
                + "\nYour previous choice repeated a recent goal. Choose a "
                "different concrete goal in the focus area."
            )
            reply = self._backend_chat(
                retry_prompt, "What is your next small goal?", temperature=0.9
            )
            title = self._extract_goal(reply)
        if (
            title
            and RELATIONSHIP_GOAL_RE.search(title)
            and not allow_relationship
        ):
            title = DOMAIN_FALLBACKS.get(
                domain, "Review recent memory and summarize what matters"
            )
        if not title:
            if not fallback:
                return False
            title = DOMAIN_FALLBACKS.get(
                domain, "Review recent memory and summarize what matters"
            )
        if self._normalize_goal(title) in recent_keys:
            title = DOMAIN_FALLBACKS.get(
                domain, "Review recent memory and summarize what matters"
            )
        add = getattr(self.life, "add_goal", None)
        if not callable(add):
            return False
        try:
            add(title, priority=2, goal_type="once", created_by="self")
        except TypeError:
            add(title, priority=2, goal_type="once")
        self._remember_goal({"title": title})
        self.console.print(Panel(
            f"I gave myself a goal: {escape(title)}",
            title=f"[bold {M}]GRID[/]",
            border_style=M,
            padding=(0, 1),
        ))
        return True

    def _idle(self) -> None:
        from rich.markup import escape
        from rich.panel import Panel

        if not self.ask_when_idle:
            if self.startup_grace_until and time.time() < self.startup_grace_until:
                remaining = max(1, int(self.startup_grace_until - time.time()))
                self.console.print(
                    f"  [{M_DIM}]Startup grace: waiting {remaining}s before "
                    "choosing a goal.[/]"
                )
                self._wait(remaining)
                self.startup_grace_until = 0.0
                return
            if self._self_direct():
                return
            self.console.print(
                f"  [{M_DIM}]No goal chosen yet; I'll try again shortly.[/]"
            )
            self._wait(self.idle_interval)
            return

        question = (
            "Anything else on your mind, or should I pick my next goal?"
            if self._talked
            else "I'm awake with no active goals. What should I work on next?"
        )
        record = getattr(self.life, "record_event", None)
        if callable(record) and self.deliver_messages:
            event = record("message", "Autopilot idle", question)
            mark = getattr(self.life, "mark_delivered", None)
            if event and callable(mark):
                mark(event.get("id"))
        answer = self._ask_user(question, title="GRID is awake")
        if self._should_stop():
            return
        if not answer:
            self._talked = False
            if self.startup_grace_until and time.time() < self.startup_grace_until:
                remaining = max(1, int(self.startup_grace_until - time.time()))
                self.console.print(
                    f"  [{M_DIM}]Startup grace: waiting {remaining}s before "
                    "choosing a goal.[/]"
                )
                self._wait(remaining)
                self.startup_grace_until = 0.0
                return
            if self._self_direct():
                return
            self._wait(self.idle_interval)
            return

        # "pick your next goal", "you choose", "surprise me" and similar
        # phrases should commit a real goal instead of producing more prose.
        if self._wants_self_direction(answer):
            self._talked = False
            if self._propose_goal(fallback=True):
                return

        self.console.print(f"  [{M_DIM}]Thinking...[/]")
        reply = self._chat_reply(answer)
        if self._should_stop():
            return
        goal_title = self._extract_goal(reply)
        display = reply.split("GOAL:")[0].strip() if goal_title else reply.strip()
        if display:
            self.console.print(Panel(
                escape(display),
                title=f"[bold {M}]GRID[/]",
                border_style=M,
                padding=(0, 1),
            ))
        if callable(record):
            record("conversation", "Conversation", f"You: {answer}\nGRID: {reply}")
        if goal_title:
            self._talked = False
            add = getattr(self.life, "add_goal", None)
            if callable(add):
                add(goal_title, priority=1, goal_type="once")
                self.console.print(Panel(
                    f"New goal: {escape(goal_title)}\nStarting work.",
                    border_style=M,
                    padding=(0, 1),
                ))
        else:
            self._talked = True
            if not reply.strip():
                self._wait(self.idle_interval)

    # -- lifecycle -------------------------------------------------------

    def _start(self) -> bool:
        Tools = self._tools()

        self.token = CancelToken()
        self.watcher = DoubleEscapeWatcher(self.token)
        self._previous_policy = getattr(Tools, "policy", None)
        self._previous_cancel = getattr(Tools, "cancel_token", None)
        Tools.cancel_token = self.token
        Tools.policy = self.policy
        return bool(self.watcher.start())

    def _stop(self) -> None:
        Tools = self._tools()

        if self.watcher is not None:
            self.watcher.stop()
            self.watcher = None
        Tools.cancel_token = getattr(self, "_previous_cancel", None)
        Tools.policy = getattr(self, "_previous_policy", None)

    def _loop(self) -> None:
        from rich.markup import escape
        from rich.panel import Panel


        cycles = 0
        while not self._should_stop():
            self._deliver_pending()
            self._heartbeat()
            if self._rest_if_needed():
                continue

            goals = self.life.list_goals("active")
            if not goals:
                self._idle()
                continue

            goal = goals[cycles % len(goals)]
            cycles += 1
            self.console.print(Panel(
                f"[bold {M}]Cycle {cycles}[/]\n{escape(goal['title'])}",
                border_style=M,
                padding=(0, 1),
            ))
            response = self._work_once(goal)
            if self._should_stop():
                break

            failed = (
                response.startswith("[Autopilot error]")
                or response.startswith("[Blocked]")
                or self.last_bad_tool
            )
            if failed:
                reason = (
                    "Malformed tool input copied from the prompt"
                    if self.last_bad_tool
                    else response[:500]
                )
                pause = getattr(self.life, "pause_goal", None)
                if callable(pause):
                    pause(goal["id"], reason)
                self.goal_attempts.pop(goal["id"], None)
                self._remember_goal(goal)
                self.console.print(Panel(
                    f"Goal paused: {escape(reason[:300])}\n"
                    "I'm staying awake; tell me what to change.",
                    border_style=M,
                    padding=(0, 1),
                ))
                self._write_diary(goal, "paused", reason)
                self._report_gap(goal, reason, response[:2000])
                self._wait(self.interval)
                continue

            if goal.get("goal_type", "once") == "once":
                # A failed tool call that is followed by a successful one is a
                # recovered error, not a reason to redo a finished goal.
                tool_error = (
                    self.last_tool_error and not self.last_tool_error_recovered
                )
                unsupported = self._has_unsupported_claim(response)
                if (
                    self.last_goal_status != "done"
                    or self._result_is_weak(response)
                    or tool_error
                    or unsupported
                ):
                    attempts = self.goal_attempts.get(goal["id"], 0) + 1
                    self.goal_attempts[goal["id"]] = attempts
                    if attempts >= 3:
                        reason = (
                            "Repeated tool errors"
                            if tool_error
                            else (
                                "Repeated unsupported action claims"
                                if unsupported
                                else "Repeated incomplete results"
                            )
                        )
                        pause = getattr(self.life, "pause_goal", None)
                        if callable(pause):
                            pause(goal["id"], reason)
                        self.goal_attempts.pop(goal["id"], None)
                        self._remember_goal(goal)
                        self.console.print(Panel(
                            "That goal is not producing a usable result, so I "
                            "paused it. I'm staying awake and will choose the "
                            "next thing.",
                            border_style=M,
                            padding=(0, 1),
                        ))
                        self._write_diary(goal, "paused", reason)
                        self._report_gap(goal, reason, response[:2000])
                    else:
                        note = (
                            "A tool failed; I'll retry this goal."
                            if tool_error
                            else (
                                "That answer claimed an action without a tool; "
                                "I'll retry with a real tool."
                                if unsupported
                                else "Not finished yet; I'll keep this goal "
                                "active and try again."
                            )
                        )
                        self.console.print(Panel(
                            note,
                            border_style=M,
                            padding=(0, 1),
                        ))
                        self._wait(self.interval)
                    continue
                self.goal_attempts.pop(goal["id"], None)
                self._remember_goal(goal)
                self.life.complete_goal(goal["id"])
                self.console.print(Panel(
                    f"Goal complete: {escape(goal['title'])}\nI'm staying awake.",
                    border_style=M,
                    padding=(0, 1),
                ))
                self.console.print(
                    f"  [{M_DIM}]Resting {self.interval}s before the next goal...[/]"
                )
                self._write_diary(goal, "completed", response)
                self._wait(self.interval)
                continue

            if self.checkin_cycles and cycles % self.checkin_cycles == 0:
                question = (
                    f"Check-in: I've completed {cycles} cycle(s) on "
                    f"'{goal['title']}'. Anything you want me to change "
                    "or prioritize?"
                )
                event = self.life.record_event(
                    "message", "Autopilot check-in", question, goal.get("id", "")
                )
                self.life.mark_delivered(event["id"])
                if self.checkin_prompts:
                    answer = self._ask_user(question, title="GRID check-in")
                    if answer:
                        self.followups.append(answer)
                    if self._should_stop():
                        break
                else:
                    self.console.print(Panel(
                        escape(question),
                        title=f"[bold {M}]GRID check-in[/]",
                        border_style=M,
                        padding=(0, 1),
                    ))

            self.console.print(f"  [{M_DIM}]Resting {self.interval}s...[/]")
            self._wait(self.interval)

    def run(self, focus: Optional[str] = None) -> str:
        from rich.markup import escape
        from rich.panel import Panel


        if focus:
            self.life.add_goal(focus.strip(), priority=1, goal_type="once")
        goals = self.life.list_goals("active")

        ident = self.life.identity()
        name = ident.get("name", "GRID")
        if goals:
            greeting = (
                f"I'm awake as {name}. I'll start with '{goals[0]['title']}'.\n"
                "I'll work, report progress and ask when I need you.\n"
                f"{self._input_hint()}"
            )
        else:
            greeting = (
                f"I'm awake as {name}. I have no active goals; "
                "I'll choose what to do.\n"
                f"{self._input_hint()}"
            )
        record = getattr(self.life, "record_event", None)
        if callable(record):
            event = record(
                "message",
                "Autopilot started",
                greeting,
                goals[0].get("id", "") if goals else "",
            )
            mark = getattr(self.life, "mark_delivered", None)
            if event and callable(mark):
                mark(event.get("id"))
        self.console.print(Panel(
            f"[bold {M}]GRID autopilot[/]\n{escape(greeting)}",
            border_style=M,
            padding=(0, 1),
        ))
        if not self._start():
            self.console.print(
                f"  [{M_DIM}]Esc watcher unavailable; Ctrl+C still stops the run.[/]"
            )

        try:
            self._loop()
        except KeyboardInterrupt:
            if self.token:
                self.token.cancel()
        finally:
            self._stop()

        self.console.print(Panel(
            self._farewell(),
            border_style=M,
            padding=(0, 1),
        ))
        return "Autopilot stopped."


class ResidentAutopilot(AutopilotRunner):
    """Headless autopilot for the always-on resident process.

    It never prompts, never installs a keyboard hook, logs to the resident
    log, sleeps through quiet hours, and exits when the handoff event fires
    so the interactive app can take the database.
    """

    def __init__(
        self,
        life,
        orchestrator,
        console,
        permissions=None,
        stop_event=None,
        log=None,
        tools=None,
        interval: Optional[int] = None,
        idle_interval: Optional[int] = None,
        quiet_hours: Optional[bool] = None,
        startup_grace: Optional[int] = None,
        checkin_cycles: int = 0,
        deliver_messages: bool = False,
        farewell: str = "",
        input_hint: str = "",
    ):
        super().__init__(
            life,
            orchestrator,
            console,
            permissions=permissions,
            tools=tools,
        )
        cfg = getattr(self.life, "cfg", {}) or {}
        self.interval = max(
            5,
            int(
                interval
                if interval is not None
                else cfg.get("resident_interval_seconds", 300)
            ),
        )
        self.idle_interval = max(
            15,
            int(
                idle_interval
                if idle_interval is not None
                else cfg.get("resident_idle_seconds", 900)
            ),
        )
        self.checkin_cycles = max(0, int(checkin_cycles))
        self.self_direct = bool(cfg.get("autopilot_self_direct", True))
        self.stop_event = stop_event or threading.Event()
        self.log = log
        self.quiet_hours = bool(
            cfg.get("resident_quiet_hours", True)
            if quiet_hours is None
            else quiet_hours
        )
        self._logged_quiet = False
        self.deliver_messages = bool(deliver_messages)
        self._farewell_text = farewell or "Resident stopped; handing back to the app."
        self._input_hint_text = input_hint or "I keep my own clock and rest when there is nothing to do."
        if startup_grace is None:
            try:
                grace = max(
                    0, int(cfg.get("resident_startup_grace_seconds", 120))
                )
            except (TypeError, ValueError):
                grace = 120
        else:
            grace = max(0, int(startup_grace))
        self.startup_grace_until = time.time() + grace if grace else 0.0

    def _log(self, text: str) -> None:
        if self.log:
            try:
                self.log(text)
            except Exception as exc:
                note_swallowed(exc, "grid_awake.ResidentAutopilot._log")

    def _ask_user(self, question: str, title: str = "GRID asks") -> str:
        self._log(f"[ask] {question}")
        return ""

    def _approve(self, tool_name: str, tool_input: str, risk: str) -> str:
        self._log(f"[denied] {tool_name} ({risk}): {tool_input[:300]}")
        return "n"

    def _start(self) -> bool:
        Tools = self._tools()

        self.token = CancelToken()
        self._previous_policy = getattr(Tools, "policy", None)
        self._previous_cancel = getattr(Tools, "cancel_token", None)
        Tools.cancel_token = self.token
        Tools.policy = self.policy

        def _watch() -> None:
            while not self.token.is_set():
                if self.stop_event.wait(0.5):
                    self.token.cancel()
                    return

        threading.Thread(
            target=_watch,
            name="grid-resident-handoff",
            daemon=True,
        ).start()
        return True

    def _stop(self) -> None:
        Tools = self._tools()

        Tools.cancel_token = getattr(self, "_previous_cancel", None)
        Tools.policy = getattr(self, "_previous_policy", None)
        memory = getattr(self.orchestrator, "memory", None)
        save = getattr(memory, "save", None)
        if callable(save):
            try:
                save()
            except Exception as exc:
                note_swallowed(exc, "grid_awake.ResidentAutopilot._stop")

    def _should_stop(self) -> bool:
        return (
            bool(self.token and self.token.is_set())
            or self.stop_event.is_set()
        )

    def _wait(self, seconds: int) -> None:
        end = time.time() + max(1, seconds)
        while time.time() < end and not self._should_stop():
            time.sleep(0.5)

    def _farewell(self) -> str:
        return self._farewell_text

    def _input_hint(self) -> str:
        return self._input_hint_text

    def _rest_if_needed(self) -> bool:
        in_quiet = getattr(self.life, "in_quiet_hours", None)
        if self.quiet_hours and callable(in_quiet) and in_quiet():
            seconds = 300
            until_end = getattr(self.life, "seconds_until_quiet_end", None)
            if callable(until_end):
                try:
                    seconds = max(60, int(until_end()))
                except Exception:
                    seconds = 300
            if not self._logged_quiet:
                self._log(f"[sleep] quiet hours: resting {seconds}s")
                try:
                    self.life.record_event("rest", "Resident sleeping (quiet hours)")
                except Exception as exc:
                    note_swallowed(exc, "grid_awake.ResidentAutopilot._rest_if_needed")
                self._logged_quiet = True
            self.console.print(
                f"  Quiet hours: sleeping {max(1, seconds // 60)} min."
            )
            self._wait(seconds)
            return True
        self._logged_quiet = False
        return super()._rest_if_needed()
