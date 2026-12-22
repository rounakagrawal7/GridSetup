"""Bounded local subagents with isolated context and scoped tools.

Subagents are synchronous workers owned by the current GRID run. They get a
fresh message list, an explicit role, a fixed tool allowlist and hard limits on
turns, nesting depth and output size. They never inherit the parent transcript
or automatic memory capture; the parent receives only their final summary.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import contextvars
import json
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from grid_core.untrusted import wrap_untrusted_tool_output

DEFAULT_POLICY: Dict[str, Any] = {
    "enabled": True,
    "max_depth": 1,
    "max_turns": 8,
    "timeout_seconds": 180,
    "max_input_chars": 6000,
    "max_output_chars": 12000,
    "max_concurrent": 2,
}


@dataclass(frozen=True)
class SubagentRole:
    name: str
    description: str
    tools: Tuple[str, ...]
    instructions: str
    max_turns: int = 0
    timeout_seconds: int = 0
    max_output_chars: int = 0
    model: str = ""
    provider: str = ""
    base_url: str = ""


RESEARCH_TOOLS: Tuple[str, ...] = (
    "web_search", "web_fetch", "http_request", "osint", "youtube_transcript",
    "weather", "ref_read", "ref_search", "memory_recall", "memory_status",
    "table",
)

REVIEWER_TOOLS: Tuple[str, ...] = (
    "read_file", "document_read", "list_directory", "file_search", "get_cwd",
    "data_analyze", "db_query", "db_analytics", "ref_read", "ref_search",
    "memory_recall", "memory_status", "list_skills", "skill_search",
    "skill_load", "skill_read", "table",
)

CODER_TOOLS: Tuple[str, ...] = (
    "read_file", "document_read", "write_file", "create_directory",
    "list_directory", "file_search", "get_cwd", "run_command", "run_code",
    "data_analyze", "list_skills", "skill_search", "skill_load", "skill_read",
    "table",
)


def _unique(*groups: Iterable[str]) -> Tuple[str, ...]:
    seen = set()
    rows = []
    for group in groups:
        for name in group:
            if name not in seen:
                seen.add(name)
                rows.append(name)
    return tuple(rows)


GENERAL_TOOLS = _unique(RESEARCH_TOOLS, REVIEWER_TOOLS, CODER_TOOLS)


ROLES: Dict[str, SubagentRole] = {
    "researcher": SubagentRole(
        name="researcher",
        description="Gather evidence from the web and local references",
        tools=RESEARCH_TOOLS,
        instructions=(
            "Gather evidence with the research tools. Cite source URLs or "
            "domains for every key claim. Separate confirmed facts from "
            "uncertainty and never invent search results."
        ),
    ),
    "coder": SubagentRole(
        name="coder",
        description="Inspect, edit and verify code in the workspace",
        tools=CODER_TOOLS,
        instructions=(
            "Inspect files before changing them. Make minimal focused edits. "
            "Run targeted checks when possible and report exact files changed "
            "plus verification results. Respect the workspace and security "
            "policy."
        ),
    ),
    "reviewer": SubagentRole(
        name="reviewer",
        description="Read-only review of code, data or a plan",
        tools=REVIEWER_TOOLS,
        instructions=(
            "Review the requested code, data or plan without modifying files. "
            "Prioritize concrete bugs, risks and missing tests. Cite file paths "
            "and line numbers when available."
        ),
    ),
    "planner": SubagentRole(
        name="planner",
        description="Break a task into an ordered plan without using tools",
        tools=(),
        instructions=(
            "Break the task into an ordered plan with dependencies, risks and "
            "concrete verification steps. You have no tools; work only from "
            "the task text."
        ),
    ),
    "general": SubagentRole(
        name="general",
        description="General worker with research, read and coding tools",
        tools=GENERAL_TOOLS,
        instructions=(
            "Complete the assigned task using only the allowed tools. Keep the "
            "result concise, concrete and directly useful to the parent agent."
        ),
    ),
}


_ROLE_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_SAFE_ROLE_TOOLS = frozenset(GENERAL_TOOLS)


def _role_override_value(override: Dict[str, Any], key: str, default: Any) -> Any:
    value = override.get(key)
    return default if value is None else value


def _build_role(base: SubagentRole, override: Dict[str, Any]) -> SubagentRole:
    override = override if isinstance(override, dict) else {}
    description = str(
        _role_override_value(override, "description", base.description)
        or base.description
    ).strip()[:200]
    instructions = str(
        _role_override_value(override, "instructions", base.instructions)
        or base.instructions
    ).strip()[:4000]
    raw_tools = override.get("tools")
    if raw_tools is None:
        tools = base.tools
    elif isinstance(raw_tools, (list, tuple, set)):
        clean = []
        for item in raw_tools:
            name = str(item or "").strip()
            if name and name in _SAFE_ROLE_TOOLS and name != "subagent" and name not in clean:
                clean.append(name)
        tools = tuple(clean)
    else:
        tools = tuple(
            name for name in base.tools if name in _SAFE_ROLE_TOOLS
        )
    max_turns = _coerce_int(override.get("max_turns"), base.max_turns, 0, 20)
    timeout = _coerce_int(
        override.get("timeout_seconds"), base.timeout_seconds, 0, 3600
    )
    max_output = _coerce_int(
        override.get("max_output_chars"), base.max_output_chars, 0, 50000
    )
    model = str(_role_override_value(override, "model", base.model) or "").strip()[:120]
    provider = str(
        _role_override_value(override, "provider", base.provider) or ""
    ).strip().lower()[:40]
    base_url = str(
        _role_override_value(override, "base_url", base.base_url) or ""
    ).strip()[:300]
    return SubagentRole(
        name=base.name,
        description=description,
        tools=tools,
        instructions=instructions,
        max_turns=max_turns,
        timeout_seconds=timeout,
        max_output_chars=max_output,
        model=model,
        provider=provider,
        base_url=base_url,
    )


def roles_for(config: Optional[Dict[str, Any]] = None) -> Dict[str, SubagentRole]:
    """Resolve built-in roles with config overrides/custom roles.

    ``config`` may be the full config dict or a subagent policy dict (both
    expose a ``roles`` mapping). Custom roles may only use tools from the safe
    subagent tool set; unknown/unsafe tool names are dropped, never granted.
    """
    raw: Dict[str, Any] = {}
    if isinstance(config, dict):
        if isinstance(config.get("roles"), dict):
            raw = config["roles"]
        elif isinstance(config.get("subagents"), dict) and isinstance(
            config["subagents"].get("roles"), dict
        ):
            raw = config["subagents"]["roles"]
    resolved: Dict[str, SubagentRole] = {}
    for name, base in ROLES.items():
        override = raw.get(name) if isinstance(raw.get(name), dict) else {}
        resolved[name] = _build_role(base, override)
    for name, override in raw.items():
        if name in ROLES or not isinstance(name, str) or not isinstance(override, dict):
            continue
        if not _ROLE_NAME_RE.match(name):
            continue
        base = SubagentRole(
            name=name,
            description=f"Custom role: {name}",
            tools=RESEARCH_TOOLS,
            instructions=(
                "Complete the assigned task using only the allowed tools. "
                "Report concrete findings and uncertainty."
            ),
        )
        resolved[name] = _build_role(base, override)
    return resolved


def role_limits(role: SubagentRole, policy: Dict[str, Any]) -> Dict[str, int]:
    """Effective per-role limits clamped by the global policy ceilings."""
    max_turns = policy["max_turns"]
    if role.max_turns:
        max_turns = min(max_turns, role.max_turns)
    timeout = policy["timeout_seconds"]
    if role.timeout_seconds:
        timeout = min(timeout, role.timeout_seconds)
    max_output = policy["max_output_chars"]
    if role.max_output_chars:
        max_output = min(max_output, role.max_output_chars)
    return {
        "max_turns": max(1, max_turns),
        "timeout_seconds": max(5, timeout),
        "max_output_chars": max(200, max_output),
    }


def resolve_role_backend(
    role: SubagentRole,
    base_backend: Any,
    config: Optional[Dict[str, Any]] = None,
    backend_factory: Optional[Callable[..., Any]] = None,
) -> Tuple[Any, str]:
    """Return a backend for a role's provider/model override, or an error."""
    if base_backend is None:
        return None, "LLM backend is unavailable for subagents"
    provider = str(role.provider or "").strip().lower()
    model = str(role.model or "").strip()
    if not provider and not model:
        return base_backend, ""
    cfg = config if isinstance(config, dict) else {}
    base_type = str(getattr(base_backend, "type", "") or cfg.get("backend_type") or "").lower()
    base_model = str(getattr(base_backend, "model", "") or cfg.get("model") or "")
    target_provider = provider or base_type
    target_model = model or base_model
    if target_provider == base_type and target_model == base_model:
        return base_backend, ""
    if not target_model:
        return None, "role model override has no model name"
    factory = backend_factory
    if factory is None:
        factory = getattr(base_backend, "__class__", None)
        if factory is None or factory is object:
            return None, "role backend override is unavailable"
    defaults = {
        "ollama": "http://localhost:11434",
        "lm_studio": "http://localhost:1234/v1",
        "magnitude": "http://127.0.0.1:10100/inference/v1",
        "openrouter": "https://openrouter.ai/api/v1",
        "openai": "https://api.openai.com/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
        "groq": "https://api.groq.com/openai/v1",
        "deepseek": "https://api.deepseek.com/v1",
        "xai": "https://api.x.ai/v1",
        "mistral": "https://api.mistral.ai/v1",
    }
    if str(role.base_url or "").strip():
        base_url = str(role.base_url).strip()
    elif provider and provider != base_type:
        # A role's provider override must not inherit the active provider's
        # base_url from config.json (e.g. Ollama's port for Magnitude).
        base_url = defaults.get(target_provider, "")
    else:
        base_url = (
            str(cfg.get("base_url") or "").strip()
            or defaults.get(target_provider, "")
            or str(getattr(base_backend, "base_url", "") or "")
        )
    base_url = base_url.rstrip("/")
    try:
        backend = factory(target_provider, target_model, base_url)
    except Exception as exc:
        return None, f"role backend {target_provider}/{target_model} unavailable: {exc}"
    return backend, ""


_DEPTH: contextvars.ContextVar[int] = contextvars.ContextVar(
    "grid_subagent_depth", default=0
)
_ACTIVE_LOCK = threading.Lock()
_ACTIVE_COUNT = 0


@dataclass
class SubagentResult:
    run_id: str
    role: str
    task: str
    status: str
    result: str = ""
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    duration_ms: int = 0
    depth: int = 0
    error: str = ""

    def render(self) -> str:
        if self.status == "completed":
            header = (
                f"[Subagent {self.role} | {len(self.tool_calls)} tool call(s) | "
                f"{self.duration_ms / 1000:.1f}s]"
            )
            body = self.result.strip() or "(no output)"
            return f"{header}\n{body}"
        detail = self.error or self.result or self.status
        return f"Error: subagent {self.role or 'unknown'}: {detail}"


def _coerce_int(
    value: Any,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(maximum, number))


def subagent_policy(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    override: Dict[str, Any] = {}
    if isinstance(config, dict):
        if isinstance(config.get("subagents"), dict):
            override = config["subagents"]
        elif any(key in config for key in DEFAULT_POLICY):
            override = config
    policy = dict(DEFAULT_POLICY)
    if isinstance(override, dict):
        policy.update(override)
    policy["enabled"] = bool(policy.get("enabled", True))
    policy["max_depth"] = _coerce_int(policy.get("max_depth"), 1, 0, 5)
    policy["max_turns"] = _coerce_int(policy.get("max_turns"), 8, 1, 20)
    policy["timeout_seconds"] = _coerce_int(
        policy.get("timeout_seconds"), 180, 5, 3600
    )
    policy["max_input_chars"] = _coerce_int(
        policy.get("max_input_chars"), 6000, 200, 50000
    )
    policy["max_output_chars"] = _coerce_int(
        policy.get("max_output_chars"), 12000, 200, 50000
    )
    policy["max_concurrent"] = _coerce_int(
        policy.get("max_concurrent"), 2, 1, 8
    )
    return policy


def roles_text(policy: Optional[Dict[str, Any]] = None) -> str:
    settings = subagent_policy(policy)
    roles = roles_for(settings)
    state = "enabled" if settings["enabled"] else "disabled"
    lines = [
        f"GRID subagents ({state} | {len(roles)} roles | "
        f"max_depth={settings['max_depth']} | "
        f"max_turns={settings['max_turns']} | "
        f"timeout={settings['timeout_seconds']}s)"
    ]
    for role in roles.values():
        tools = f"{len(role.tools)} tools" if role.tools else "no tools"
        extras = ""
        if role.provider or role.model:
            extras += f" | backend={role.provider or 'default'}/{role.model or 'default'}"
        if role.max_turns:
            extras += f" | max_turns={role.max_turns}"
        if role.timeout_seconds:
            extras += f" | timeout={role.timeout_seconds}s"
        lines.append(
            f"- {role.name}: {role.description} ({tools}{extras})"
        )
    lines.append("Run: subagent <role> | <task>")
    lines.append(
        "Background: /subagents start <role> | <task>, jobs, steer <id> | <text>, "
        "cancel <id>, resume <id>"
    )
    return "\n".join(lines)


def parse_subagent_request(
    spec: str,
    roles: Optional[Dict[str, SubagentRole]] = None,
) -> Tuple[Optional[SubagentRole], str, str]:
    """Parse ``<role> | <task>`` plus a few forgiving variants."""
    role_map = roles or ROLES
    availability = ", ".join(role_map)
    text = str(spec or "").strip()
    if text.lower().startswith("subagent "):
        text = text[len("subagent "):].strip()
    if not text:
        return None, "", "Usage: subagent <role> | <task>"

    if "|" in text:
        left, right = text.split("|", 1)
        token = left.strip().strip("[]").lower()
        if token.startswith("role="):
            token = token[len("role="):].strip()
        role = role_map.get(token)
        if role is None:
            return (
                None,
                "",
                f"unknown subagent role {left.strip()!r}; available: "
                + availability,
            )
        task = right.strip()
        if not task:
            return None, "", "subagent task is empty. Use: <role> | <task>"
        return role, task, ""

    match = re.match(r"^role\s*=\s*([A-Za-z0-9_-]+)\s+(.+)$", text, re.S)
    if match:
        role = role_map.get(match.group(1).lower())
        if role is None:
            return (
                None,
                "",
                f"unknown subagent role {match.group(1)!r}; available: "
                + availability,
            )
        return role, match.group(2).strip(), ""

    match = re.match(r"^\[?([A-Za-z0-9_-]+)\]?\s*:\s*(.+)$", text, re.S)
    if match and match.group(1).lower() in role_map:
        return role_map[match.group(1).lower()], match.group(2).strip(), ""

    for name, role in role_map.items():
        if text.lower().startswith(name + " "):
            return role, text[len(name):].strip(), ""

    return role_map.get("general") or SubagentRole(
        name="general",
        description="General worker",
        tools=GENERAL_TOOLS,
        instructions="Complete the assigned task.",
    ), text, ""


def subagent_input_risk(
    spec: str, config: Optional[Dict[str, Any]] = None
) -> str:
    """Risk used by explicit tool-run endpoints before approval decisions."""
    role, _task, _error = parse_subagent_request(spec, roles_for(config))
    if role is not None and any(
        name in role.tools
        for name in ("write_file", "create_directory", "run_command", "run_code")
    ):
        return "dangerous"
    return "read"


def _error_result(
    run_id: str,
    role: str,
    task: str,
    status: str,
    error: str,
    *,
    duration_ms: int = 0,
    depth: int = 0,
    tool_calls: Optional[List[Dict[str, Any]]] = None,
) -> SubagentResult:
    return SubagentResult(
        run_id=run_id,
        role=role,
        task=task,
        status=status,
        duration_ms=duration_ms,
        depth=depth,
        error=error,
        tool_calls=list(tool_calls or []),
    )


def _system_prompt(
    role: SubagentRole,
    available: List[str],
    registry: Dict[str, Dict[str, Any]],
    workspace: str,
) -> str:
    lines = [
        "You are a GRID subagent operating with an isolated context.",
        f"Role: {role.name} - {role.description}.",
        role.instructions,
        "",
        "Rules:",
        "- Work only on the assigned task. Do not ask the user questions; make "
        "reasonable assumptions and state them.",
        "- Never call the subagent tool or any tool outside your allowlist.",
        "- To use a tool, respond ONLY with:",
        "TOOL_CALL: <tool_name>",
        "INPUT: <tool_input>",
        "- After each tool result, continue working. When done, reply with a "
        "concise, factual final result and no tool call.",
        "- Include concrete names, paths, dates, figures and sources. Never "
        "invent tool results.",
        "- Output plain text only; no Markdown fences.",
    ]
    if workspace:
        lines.append(f"- Working directory: {workspace}")
    lines.append("")
    if available:
        lines.append("Allowed tools:")
        for name in available:
            info = registry.get(name) or {}
            desc = str(info.get("desc") or "").strip().replace("\n", " ")[:180]
            input_desc = str(info.get("input_desc") or "").strip()[:120]
            lines.append(
                f"- {name}: {desc}" + (f" (input: {input_desc})" if input_desc else "")
            )
    else:
        lines.append(
            "Allowed tools: none. Answer from your own reasoning only and never "
            "emit a TOOL_CALL."
        )
    return "\n".join(lines)


def _default_parser(text: str) -> Optional[Tuple[str, str]]:
    from grid_tools import Tools

    return Tools.parse_tool_call(text)


def _default_executor(
    registry: Dict[str, Dict[str, Any]],
) -> Callable[[str, str], str]:
    def execute(name: str, value: str) -> str:
        info = registry.get(name)
        if not info:
            return f"Unknown tool: {name}"
        # When the caller passes the live GRID registry, never execute the raw
        # handler directly: route through the permission-checked gateway.
        try:
            from grid_tools import Tools as _LiveTools

            if registry is getattr(_LiveTools, "registry", None) and callable(
                getattr(_LiveTools, "safe_execute", None)
            ):
                return _LiveTools.safe_execute(name, value)
        except Exception as exc:
            note_swallowed(exc, "subagents._default_executor.execute")
        fn = info.get("fn")
        if not callable(fn):
            return f"Error: tool '{name}' has no callable handler"
        return str(fn(value))

    return execute


def run_subagent(
    spec: str,
    backend: Any,
    *,
    config: Optional[Dict[str, Any]] = None,
    registry: Optional[Dict[str, Dict[str, Any]]] = None,
    enabled: Optional[Iterable[str]] = None,
    execute_tool: Optional[Callable[[str, str], str]] = None,
    parse_tool_call: Optional[Callable[[str], Optional[Tuple[str, str]]]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    workspace: str = "",
    depth: Optional[int] = None,
    roles: Optional[Dict[str, SubagentRole]] = None,
    run_id: Optional[str] = None,
    initial_messages: Optional[List[Dict[str, Any]]] = None,
    initial_tool_calls: Optional[List[Dict[str, Any]]] = None,
    checkpoint: Optional[Callable[[Dict[str, Any]], None]] = None,
    steer_provider: Optional[Callable[[], List[str]]] = None,
    backend_factory: Optional[Callable[..., Any]] = None,
) -> SubagentResult:
    global _ACTIVE_COUNT

    run_id = str(run_id or f"sub_{uuid.uuid4().hex[:12]}")
    started = time.monotonic()
    policy = subagent_policy(config)
    current_depth = _DEPTH.get() if depth is None else int(depth)

    resolved_roles = roles or roles_for(config)
    role, task, parse_error = parse_subagent_request(spec, resolved_roles)
    if role is None:
        return _error_result(run_id, "", "", "error", parse_error, depth=current_depth)
    if not policy["enabled"]:
        return _error_result(
            run_id,
            role.name,
            task,
            "error",
            "subagents are disabled (set subagents.enabled=true to enable)",
            depth=current_depth,
        )
    if current_depth >= policy["max_depth"]:
        return _error_result(
            run_id,
            role.name,
            task,
            "error",
            f"nested subagents are blocked (max_depth={policy['max_depth']})",
            depth=current_depth,
        )
    effective_backend, backend_error = resolve_role_backend(
        role, backend, config, backend_factory=backend_factory
    )
    if effective_backend is None:
        return _error_result(
            run_id,
            role.name,
            task,
            "error",
            backend_error or "LLM backend is unavailable for subagents",
            depth=current_depth,
        )

    limits = role_limits(role, policy)
    max_turns = limits["max_turns"]
    timeout_seconds = limits["timeout_seconds"]
    max_output_chars = limits["max_output_chars"]
    max_chars = policy["max_input_chars"]
    if len(task) > max_chars:
        task = task[:max_chars].rstrip() + "\n...[task truncated]"

    with _ACTIVE_LOCK:
        if _ACTIVE_COUNT >= policy["max_concurrent"]:
            return _error_result(
                run_id,
                role.name,
                task,
                "error",
                f"concurrency limit reached ({policy['max_concurrent']} active subagents)",
                depth=current_depth,
            )
        _ACTIVE_COUNT += 1

    tool_calls: List[Dict[str, Any]] = [
        dict(item) for item in (initial_tool_calls or []) if isinstance(item, dict)
    ]
    last_preview = ""
    try:
        token = _DEPTH.set(current_depth + 1)
        try:
            registry = registry or {}
            enabled_names = (
                set(enabled) if enabled is not None else set(registry.keys())
            )
            available = [
                name
                for name in role.tools
                if name in registry and name in enabled_names and name != "subagent"
            ]
            parser = parse_tool_call or _default_parser
            executor = execute_tool or _default_executor(registry)
            deadline = started + timeout_seconds

            def cancelled() -> bool:
                if cancel_check is None:
                    return False
                try:
                    return bool(cancel_check())
                except Exception:
                    return False

            turns = 0

            def emit() -> None:
                if not callable(checkpoint):
                    return
                try:
                    checkpoint(
                        {
                            "run_id": run_id,
                            "role": role.name,
                            "task": task,
                            "status": "running",
                            "messages": [dict(item) for item in messages],
                            "tool_calls": [dict(item) for item in tool_calls],
                            "turns": turns,
                        }
                    )
                except Exception as exc:
                    note_swallowed(exc, "subagents.run_subagent.emit")

            messages = []
            if initial_messages:
                messages = [
                    dict(item)
                    for item in initial_messages
                    if isinstance(item, dict) and item.get("role")
                ]
            if not messages:
                messages = [
                    {
                        "role": "system",
                        "content": _system_prompt(role, available, registry, workspace),
                    },
                    {"role": "user", "content": f"Task:\n{task}"},
                ]
            status = "error"
            final_text = ""
            error_text = ""
            emit()

            for _turn in range(max_turns + 1):
                if callable(steer_provider):
                    try:
                        steering = list(steer_provider() or [])
                    except Exception:
                        steering = []
                    applied = False
                    for update in steering:
                        clean_update = str(update or "").strip()
                        if not clean_update:
                            continue
                        messages.append(
                            {
                                "role": "user",
                                "content": f"[Steering update from operator]: {clean_update}",
                            }
                        )
                        applied = True
                    if applied:
                        emit()
                if cancelled():
                    status = "cancelled"
                    error_text = "cancelled by user"
                    break
                if time.monotonic() > deadline:
                    status = "timeout"
                    error_text = f"timeout after {timeout_seconds}s"
                    break
                try:
                    raw_reply = effective_backend.chat(messages, temperature=0.2)
                except Exception as exc:
                    status = "error"
                    error_text = f"LLM call failed: {exc}"
                    break
                turns += 1
                if cancelled():
                    status = "cancelled"
                    error_text = "cancelled by user"
                    break
                reply = str(raw_reply or "").strip()
                if not reply:
                    status = "error"
                    error_text = "empty response from the model"
                    break
                if reply.lower().startswith("[error]"):
                    status = "error"
                    error_text = reply[:500]
                    break

                try:
                    call = parser(reply)
                except Exception:
                    call = None
                if not call:
                    status = "completed"
                    final_text = reply
                    break

                tool_name, tool_input = call
                tool_name = str(tool_name or "").strip()
                tool_input = str(tool_input or "").strip()

                if len(tool_calls) >= max_turns:
                    status = "max_turns"
                    error_text = (
                        f"reached tool-call limit ({max_turns}) before a final "
                        "answer"
                    )
                    if last_preview:
                        error_text += f"; last tool result: {last_preview}"
                    break

                if tool_name == "subagent" or tool_name not in role.tools:
                    result_text = (
                        f"[Blocked] subagent role '{role.name}' may not call "
                        f"tool '{tool_name}'. Allowed: "
                        + (", ".join(available) or "none")
                        + "."
                    )
                    ok = False
                elif tool_name not in available:
                    result_text = (
                        f"Error: tool '{tool_name}' is unavailable or disabled "
                        "for this subagent."
                    )
                    ok = False
                else:
                    if cancelled():
                        status = "cancelled"
                        error_text = "cancelled by user"
                        break
                    if time.monotonic() > deadline:
                        status = "timeout"
                        error_text = f"timeout after {timeout_seconds}s"
                        break
                    try:
                        result_text = str(
                            executor(tool_name, tool_input[:max_chars]) or ""
                        )
                    except Exception as exc:
                        result_text = (
                            f"Error: tool '{tool_name}' failed: {exc}"
                        )
                    lowered = result_text.strip().lower()
                    ok = not lowered.startswith(
                        (
                            "error",
                            "failed",
                            "blocked",
                            "[blocked]",
                            "permission denied",
                            "cancelled",
                        )
                    )

                preview = re.sub(r"\s+", " ", result_text).strip()
                last_preview = preview[:400]
                tool_calls.append(
                    {
                        "tool": tool_name,
                        "input": tool_input[:300],
                        "ok": ok,
                        "preview": preview[:200],
                    }
                )
                messages.append({"role": "assistant", "content": reply})
                clipped = result_text
                if len(clipped) > 3000:
                    clipped = clipped[:3000] + "\n...[tool result truncated]"
                messages.append(
                    {
                        "role": "user",
                        "content": wrap_untrusted_tool_output(
                            tool_name,
                            clipped,
                            header=f"[Subagent tool result for {tool_name}]:",
                            extra_instruction=(
                                "Continue based on this result. When finished, reply "
                                "with the final answer and no tool call."
                            ),
                        ),
                    }
                )
                emit()

            duration_ms = int((time.monotonic() - started) * 1000)
            if status == "completed":
                rendered = final_text.strip()
                if len(rendered) > max_output_chars:
                    rendered = (
                        rendered[:max_output_chars].rstrip()
                        + "\n...[subagent output truncated]"
                    )
                return SubagentResult(
                    run_id=run_id,
                    role=role.name,
                    task=task,
                    status=status,
                    result=rendered,
                    tool_calls=tool_calls,
                    duration_ms=duration_ms,
                    depth=current_depth,
                )
            return _error_result(
                run_id,
                role.name,
                task,
                status,
                error_text or "subagent failed",
                duration_ms=duration_ms,
                depth=current_depth,
                tool_calls=tool_calls,
            )
        finally:
            _DEPTH.reset(token)
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE_COUNT = max(0, _ACTIVE_COUNT - 1)


def handle_subagent_request(
    spec: str,
    *,
    backend: Any,
    config: Optional[Dict[str, Any]] = None,
    registry: Optional[Dict[str, Dict[str, Any]]] = None,
    enabled: Optional[Iterable[str]] = None,
    execute_tool: Optional[Callable[[str, str], str]] = None,
    parse_tool_call: Optional[Callable[[str], Optional[Tuple[str, str]]]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    workspace: str = "",
    db: Any = None,
) -> str:
    text = str(spec or "").strip()
    policy = subagent_policy(config)
    if not text or text.lower() in ("list", "roles", "help"):
        return roles_text(policy)
    result = run_subagent(
        text,
        backend,
        config=config,
        registry=registry,
        enabled=enabled,
        execute_tool=execute_tool,
        parse_tool_call=parse_tool_call,
        cancel_check=cancel_check,
        workspace=workspace,
    )
    if db is not None and hasattr(db, "log_subagent_run"):
        try:
            db.log_subagent_run(
                result.run_id,
                result.role or "unknown",
                result.task,
                result.status,
                result.tool_calls,
                result.result or result.error,
                result.duration_ms,
                depth=result.depth,
            )
        except Exception as exc:
            note_swallowed(exc, "subagents.handle_subagent_request")
    return result.render()


def subagent_tool(spec: str) -> str:
    """Registry tool entry point: resolve GRID runtime state and run one job."""
    from grid_core.config import load_config
    from grid_tools import Tools

    try:
        config = load_config() or {}
    except Exception:
        config = {}
    cancel_token = getattr(Tools, "cancel_token", None)
    return handle_subagent_request(
        spec,
        backend=getattr(Tools, "backend", None),
        config=config,
        registry=getattr(Tools, "registry", {}),
        enabled=getattr(Tools, "enabled", set()),
        execute_tool=Tools.safe_execute,
        parse_tool_call=Tools.parse_tool_call,
        cancel_check=(
            (lambda: bool(cancel_token.is_set()))
            if cancel_token is not None
            else None
        ),
        workspace=str(getattr(Tools, "workspace", "") or ""),
        db=getattr(Tools, "db", None),
    )


def format_subagent_runs(runs: Optional[List[Dict[str, Any]]]) -> str:
    rows = list(runs or [])
    if not rows:
        return "No subagent runs recorded yet."
    lines = ["Recent subagent runs:"]
    for row in rows:
        calls = row.get("tool_calls") or []
        if not isinstance(calls, list):
            calls = []
        preview = re.sub(r"\s+", " ", str(row.get("result") or "")).strip()[:120]
        task = re.sub(r"\s+", " ", str(row.get("task") or "")).strip()[:100]
        lines.append(
            f"- {str(row.get('id') or '')[:12]} [{row.get('status', '?')}] "
            f"{row.get('role', '?')} | {task} | {len(calls)} tool(s) | "
            f"{int(row.get('duration_ms') or 0)}ms"
            + (f"\n  result: {preview}" if preview else "")
        )
    return "\n".join(lines)


def subagents_status_text(db: Any = None, config: Optional[Dict[str, Any]] = None) -> str:
    policy = subagent_policy(config)
    role_names = ", ".join(roles_for(policy))
    lines = [
        f"Subagents: {'enabled' if policy['enabled'] else 'disabled'}",
        f"Limits: max_depth={policy['max_depth']} max_turns={policy['max_turns']} "
        f"timeout={policy['timeout_seconds']}s "
        f"max_concurrent={policy['max_concurrent']}",
        f"Roles: {role_names}",
    ]
    if db is not None and hasattr(db, "subagent_counts"):
        try:
            counts = db.subagent_counts()
            lines.append(
                f"Runs: total={counts.get('total', 0)} "
                f"completed={counts.get('completed', 0)} "
                f"failed={counts.get('failed', 0)}"
            )
        except Exception as exc:
            note_swallowed(exc, "subagents.subagents_status_text")
    return "\n".join(lines)


def subagents_command(
    args: str,
    *,
    tools: Any = None,
    config: Optional[Dict[str, Any]] = None,
    backend: Any = None,
    job_dir: Optional[str] = None,
) -> str:
    body = str(args or "").strip()
    parts = body.split(maxsplit=1)
    sub = parts[0].lower() if parts else "status"
    arg = parts[1].strip() if len(parts) > 1 else ""
    db = getattr(tools, "db", None) if tools is not None else None
    workspace = str(getattr(tools, "workspace", "") or "") if tools is not None else ""

    if sub in ("", "status", "show"):
        if arg:
            from grid_core.subagent_jobs import format_jobs_text, get_job

            job = get_job(job_dir, arg, workspace=workspace)
            if job is None:
                return f"Background subagent job not found: {arg}"
            text = format_jobs_text([job])
            if job.get("result"):
                text += f"\n\nResult:\n{job['result']}"
            return text
        text = subagents_status_text(db, config)
        try:
            from grid_core.subagent_jobs import format_jobs_text, list_jobs

            jobs = list_jobs(job_dir, limit=10, workspace=workspace)
            if jobs:
                text += "\n" + format_jobs_text(jobs)
        except Exception as exc:
            note_swallowed(exc, "subagents.subagents_command")
        return text
    if sub in ("roles", "role", "list"):
        return roles_text(subagent_policy(config))
    if sub in ("history", "runs", "log"):
        rows = []
        if db is not None and hasattr(db, "list_subagent_runs"):
            try:
                rows = db.list_subagent_runs(20)
            except Exception:
                rows = []
        return format_subagent_runs(rows)
    if sub in ("jobs", "background", "pending"):
        from grid_core.subagent_jobs import format_jobs_text, list_jobs

        return format_jobs_text(list_jobs(job_dir, limit=30, workspace=workspace))
    if sub == "run":
        if not arg:
            return "Usage: /subagents run <role> | <task>"
        if tools is None:
            return "Subagent runner is unavailable."
        if backend is not None:
            try:
                tools.backend = backend
            except Exception as exc:
                note_swallowed(exc, "subagents.subagents_command")
        return str(tools.safe_execute("subagent", arg))
    if sub in ("start", "bg", "background-start"):
        if not arg:
            return "Usage: /subagents start <role> | <task>"
        if tools is None:
            return "Subagent runner is unavailable."
        if backend is not None:
            try:
                tools.backend = backend
            except Exception as exc:
                note_swallowed(exc, "subagents.subagents_command")
        from grid_core.subagent_jobs import start_background_subagent

        result = start_background_subagent(
            arg,
            backend=getattr(tools, "backend", None),
            config=config,
            registry=getattr(tools, "registry", None),
            enabled=getattr(tools, "enabled", None),
            execute_tool=tools.safe_execute,
            parse_tool_call=getattr(tools, "parse_tool_call", None),
            workspace=workspace,
            db=db,
            job_dir=job_dir,
        )
        if not result.get("ok"):
            return f"Background subagent failed to start: {result.get('error')}"
        job = result.get("job") or {}
        return (
            f"Started background subagent {job.get('run_id')} ({job.get('role')}). "
            f"Use `/subagents status {job.get('run_id')}`, "
            f"`/subagents steer {job.get('run_id')} | <text>`, or "
            f"`/subagents cancel {job.get('run_id')}`."
        )
    if sub == "steer":
        if "|" not in arg:
            return "Usage: /subagents steer <run_id> | <message>"
        run_id, message = arg.split("|", 1)
        from grid_core.subagent_jobs import steer_job

        result = steer_job(
            run_id.strip(), message.strip(), job_dir=job_dir, workspace=workspace
        )
        if not result.get("ok"):
            return f"Steer failed: {result.get('error')}"
        return f"Queued steering for {run_id.strip()}."
    if sub == "cancel":
        if not arg:
            return "Usage: /subagents cancel <run_id>"
        from grid_core.subagent_jobs import cancel_job

        result = cancel_job(arg.strip(), job_dir=job_dir, workspace=workspace)
        if not result.get("ok"):
            return f"Cancel failed: {result.get('error')}"
        job = result.get("job") or {}
        return f"Cancel requested for {job.get('run_id')} (status={job.get('status')})."
    if sub in ("resume", "retry"):
        if tools is None:
            return "Subagent runner is unavailable."
        if backend is not None:
            try:
                tools.backend = backend
            except Exception as exc:
                note_swallowed(exc, "subagents.subagents_command")
        from grid_core.subagent_jobs import resume_job, resume_pending_jobs

        common = dict(
            backend=getattr(tools, "backend", None),
            config=config,
            registry=getattr(tools, "registry", None),
            enabled=getattr(tools, "enabled", None),
            execute_tool=tools.safe_execute,
            parse_tool_call=getattr(tools, "parse_tool_call", None),
            workspace=workspace,
            db=db,
            job_dir=job_dir,
        )
        if arg.lower() in ("pending", "all", ""):
            result = resume_pending_jobs(**common)
            started = result.get("started") or []
            if not started:
                return "No pending background subagent jobs to resume."
            return "Resumed background subagent jobs: " + ", ".join(started)
        result = resume_job(arg.split()[0], **common)
        if not result.get("ok"):
            return f"Resume failed: {result.get('error')}"
        job = result.get("job") or {}
        return f"Resumed background subagent {job.get('run_id')} ({job.get('role')})."
    return (
        "Usage: /subagents [status [<id>] | roles | history | jobs | "
        "run <role> | <task> | start <role> | <task> | "
        "steer <run_id> | <text> | cancel <run_id> | resume <run_id>|pending]"
    )


def record_payload(result: SubagentResult) -> str:
    """Small JSON helper used by tests and diagnostics."""
    return json.dumps(
        {
            "id": result.run_id,
            "role": result.role,
            "status": result.status,
            "tool_calls": result.tool_calls,
            "duration_ms": result.duration_ms,
        },
        ensure_ascii=False,
    )
