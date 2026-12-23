"""Compact, cache-friendly prompt surfaces and tool discovery for GRID.

The full tool registry is still available to the agent, but only a small
core set is described on every request.  Other tools live in a compact,
grouped directory and are reached through ``tool_search`` / ``tool_describe``
/ ``tool_call`` (or native tool calling for the core set).

This module is deliberately dependency-light: ``grid_tools`` imports it to
annotate the registry, and ``grid_orchestrator`` imports it to render prompts
and native tool schemas.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import hashlib
import json
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from grid_core.text import estimate_tokens
from grid_core.tokenizer import (
    active_profile as active_tokenizer_profile,
    calibrated_tokenizer,
)

# ── Tool taxonomy ────────────────────────────────────────────────────────────

DISCOVERY_TOOLS: Tuple[str, ...] = (
    "tool_search",
    "tool_describe",
    "tool_call",
)

CORE_TOOLS: Tuple[str, ...] = (
    "read_file",
    "write_file",
    "list_directory",
    "file_search",
    "run_command",
    "run_code",
    "web_search",
    "web_fetch",
    "memory_add",
    "memory_recall",
    "skill_search",
    "skill_load",
    "skills_list",
    "tool_search",
    "tool_describe",
    "tool_call",
)

# Ordered groups shown in the compact deferred-tool directory.  Every
# registered non-meta tool must be listed here; unknown future tools fall into
# "other" automatically.
TOOL_GROUPS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    (
        "files",
        "Files & workspace",
        (
            "read_file",
            "write_file",
            "delete_file",
            "create_directory",
            "list_directory",
            "file_search",
            "get_cwd",
        ),
    ),
    (
        "code_data",
        "Code, data & documents",
        (
            "run_command",
            "run_code",
            "data_analyze",
            "table",
            "db_query",
            "db_analytics",
            "document_read",
            "gcal",
            "gsheet",
            "pb_status",
            "pb_sync",
            "pb_upload",
        ),
    ),
    (
        "web",
        "Web & browser",
        (
            "web_search",
            "web_fetch",
            "http_request",
            "browser",
            "weather",
            "youtube_transcript",
        ),
    ),
    (
        "network",
        "Network, netcat & REA",
        (
            "ping",
            "dns_lookup",
            "netstat",
            "nmap_scan",
            "nuclei_scan",
            "nc_listen",
            "nc_connect",
            "nc_scan",
            "nc_banner_grab",
            "nc_transfer",
            "nc_proxy",
            "nc_chat",
            "rea",
        ),
    ),
    (
        "osint",
        "OSINT & cameras",
        ("osint", "dork", "sherlock_scan", "ghostcam", "webcam"),
    ),
    (
        "media",
        "Vision, video & voice",
        (
            "analyze_image",
            "screenshot",
            "screenshot_ocr",
            "detect_faces",
            "compare_faces",
            "camera_check",
            "video_analyze",
            "video",
            "voice",
        ),
    ),
    (
        "desktop",
        "Desktop, game & lab",
        (
            "screen_res",
            "mouse_move",
            "mouse_click",
            "mouse_scroll",
            "mouse_pos",
            "press_keys",
            "type_text",
            "ctf",
            "game",
        ),
    ),
    (
        "system",
        "System, machines & ops",
        (
            "system_info",
            "process_manager",
            "ops",
            "machines",
            "pio_build",
            "pilot",
            "install_package",
        ),
    ),
    (
        "comms",
        "Communication & social",
        (
            "comms",
            "email_send",
            "telegram_send",
            "telegram_status",
            "social",
        ),
    ),
    (
        "memory",
        "Memory & references",
        ("memory_add", "memory_recall", "memory_status", "ref_read", "ref_search", "meetings"),
    ),
    (
        "skills",
        "Skills, catalog, MCP & delegation",
        (
            "skill_search",
            "skill_load",
            "skill_read",
            "save_skill",
            "delete_skill",
            "list_skills",
            "catalog",
            "cli_harness",
            "last30days",
            "mcp_servers",
            "mcp_tools",
            "mcp_call",
            "subagent",
        ),
    ),
    (
        "devices",
        "Radio, satellite & microcontrollers",
        ("radio", "satellite", "micro"),
    ),
    (
        "discovery",
        "Tool discovery",
        DISCOVERY_TOOLS,
    ),
)

TOOL_GROUP_BY_NAME: Dict[str, str] = {}
TOOL_GROUP_LABEL: Dict[str, str] = {}
for _gid, _label, _names in TOOL_GROUPS:
    TOOL_GROUP_LABEL[_gid] = _label
    for _name in _names:
        TOOL_GROUP_BY_NAME[_name] = _gid

GROUP_KEYWORDS: Dict[str, str] = {
    "files": "file read write directory search path workspace",
    "code_data": "shell python code data csv json sql database table document pdf docx xlsx calendar sheets pocketbase",
    "web": "web search fetch http browser weather youtube transcript network internet",
    "network": "ping dns netstat nmap nuclei netcat scan connect listen proxy reverse engineering rea",
    "osint": "osint username people email domain camera cctv webcam dork sherlock open source intelligence",
    "media": "image ocr face vision video audio voice speech screenshot camera",
    "desktop": "mouse keyboard screen type click press desktop game ctf lab",
    "system": "system hardware process machine ops audit storage run remote ssh docker package pip install dependency runtime python provision",
    "comms": "email telegram comms message social moltbook send notify",
    "memory": "memory remember profile reference ref recall history",
    "skills": "skill catalog plugin mcp harness research last30days subagent delegate",
    "plugins": "plugin local extension tool compute custom",
    "mcp": "mcp model context protocol external server tool integration",
    "devices": "radio sdr satellite iss kubernetes cubesphere microcontroller serial esp32 arduino lora",
    "discovery": "tool search describe call discovery catalog",
}

# Compact native JSON schemas for the core tool set.  Native schemas stay
# concise; deferred tools are not sent as function schemas.
CORE_NATIVE_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "read_file": {
        "description": "Read a local text file from the workspace.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path (relative to workspace or absolute)."}
            },
            "required": ["path"],
        },
    },
    "write_file": {
        "description": "Write or overwrite a local text file in the workspace.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path (relative to workspace or absolute)."},
                "content": {"type": "string", "description": "Complete file contents to write."},
            },
            "required": ["path", "content"],
        },
    },
    "list_directory": {
        "description": "List files and folders in a directory.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory path; defaults to the workspace root.", "default": "."}
            },
            "required": [],
        },
    },
    "file_search": {
        "description": "Search for files by glob pattern name (optionally with a root directory).",
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Glob pattern, optionally followed by a root directory."}
            },
            "required": ["pattern"],
        },
    },
    "run_command": {
        "description": "Run a shell/terminal command in the workspace. Subject to sandbox and approval policy.",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string", "description": "Full shell command string to run."}},
            "required": ["command"],
        },
    },
    "run_code": {
        "description": "Execute Python code locally (pandas/numpy/matplotlib available). Assign _result to return a value.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string", "description": "Python source code to execute."}},
            "required": ["code"],
        },
    },
    "web_search": {
        "description": "Search the web with DuckDuckGo.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Search query."}},
            "required": ["query"],
        },
    },
    "web_fetch": {
        "description": "Fetch a web page and return its text content.",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "Full URL to fetch."}},
            "required": ["url"],
        },
    },
    "memory_add": {
        "description": "Persist a durable user fact or preference explicitly requested by the user. Never claim to save without calling.",
        "parameters": {
            "type": "object",
            "properties": {"fact": {"type": "string", "description": "Fact text to remember (no credentials/secrets)."}},
            "required": ["fact"],
        },
    },
    "memory_recall": {
        "description": "Search GRID's layered memory for facts relevant to a query.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Memory search query."}},
            "required": ["query"],
        },
    },
    "skill_search": {
        "description": "Search SKILL.md procedural skills by name or description. Empty query lists available skills.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Skill search query; leave empty to list skills."}},
            "required": [],
        },
    },
    "skill_load": {
        "description": "Load a SKILL.md procedure by exact skill name.",
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Skill name."}},
            "required": ["name"],
        },
    },
    "skills_list": {
        "description": "List available SKILL.md skills with short descriptions.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "tool_search": {
        "description": "Search GRID's deferred tools by capability/keyword. Empty query lists deferred groups.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Capability or keyword query.", "default": ""}},
            "required": [],
        },
    },
    "tool_describe": {
        "description": "Show full usage and input format for a deferred GRID tool.",
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Tool name from the deferred catalog."}},
            "required": ["name"],
        },
    },
    "tool_call": {
        "description": "Invoke a deferred GRID tool by name. Normal permissions and approvals still apply.",
        "parameters": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "description": "Deferred tool name."},
                "input": {"type": "string", "description": "Input string for the target tool (see tool_describe).", "default": ""},
            },
            "required": ["tool"],
        },
    },
}

# Optional provider prompt-cache hints.  Off by default so arbitrary
# OpenAI-compatible servers never receive fields they may reject.
# Hard budgets enforced by CI so the compact surface cannot silently regrow.
PROMPT_BUDGETS: Dict[str, int] = {
    "base_tokens": 600,
    "core_tool_tokens": 1400,
    "deferred_catalog_tokens": 1000,
    "skill_tokens": 400,
    "compact_text_total": 3000,
    "compact_native_total": 3300,
}


# ── Registry annotation & visibility ─────────────────────────────────────────


def _short_summary(desc: str, limit: int = 180) -> str:
    text = " ".join(str(desc or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def metadata_for(name: str) -> Dict[str, Any]:
    group = TOOL_GROUP_BY_NAME.get(name, "other")
    return {
        "group": group,
        "group_label": TOOL_GROUP_LABEL.get(group, "Other"),
        "core": name in CORE_TOOLS,
    }


def annotate_entry(name: str, info: Dict[str, Any]) -> Dict[str, Any]:
    meta = metadata_for(name)
    info.setdefault("group", meta["group"])
    info.setdefault("group_label", meta["group_label"])
    info.setdefault("core", meta["core"])
    info.setdefault("summary", _short_summary(info.get("desc", "")))
    info.setdefault("signature", str(info.get("input_desc", "") or ""))
    if "permission" not in info:
        try:
            from grid_permissions import classify_tool

            info["permission"] = classify_tool(name)
        except Exception:
            info["permission"] = "confirm"
    info.setdefault("risk", info["permission"])
    return info


def annotate_registry(registry: Dict[str, Dict[str, Any]]) -> None:
    for name, info in registry.items():
        if isinstance(info, dict):
            annotate_entry(name, info)


def _policy_denied(policy: Any) -> set[str]:
    if policy is None:
        return set()
    denied: Any = getattr(policy, "deny", None)
    if denied is None and isinstance(policy, dict):
        denied = policy.get("deny")
    return {str(name).strip().lower() for name in (denied or []) if str(name).strip()}


def visible_tool_names(
    registry: Dict[str, Dict[str, Any]],
    enabled: Optional[Iterable[str]] = None,
    policy: Any = None,
    *,
    include_meta: bool = True,
) -> List[str]:
    """Return sorted tool names that may be shown to the model."""
    allowed_enabled = set(enabled) if enabled is not None else set(registry)
    denied = _policy_denied(policy)
    names = []
    for name in registry:
        low = str(name).lower()
        if name not in allowed_enabled or low in denied:
            continue
        if not include_meta and name in DISCOVERY_TOOLS:
            continue
        names.append(name)
    names.sort()
    return names


def tool_groups_present(
    names: Sequence[str],
    registry: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[Tuple[str, str, List[str]]]:
    name_set = set(names)
    groups: List[Tuple[str, str, List[str]]] = []
    seen: set[str] = set()
    for gid, label, members in TOOL_GROUPS:
        present = sorted(n for n in members if n in name_set)
        if present:
            groups.append((gid, label, present))
            seen.update(present)
    extra = sorted(n for n in name_set if n not in TOOL_GROUP_BY_NAME)
    dynamic: Dict[str, Tuple[str, List[str]]] = {}
    for name in extra:
        info = (registry or {}).get(name) or {}
        gid = str(info.get("group") or "other")
        label = str(info.get("group_label") or "Other")
        dynamic.setdefault(gid, (label, []))[1].append(name)
    for gid in sorted(dynamic):
        label, members = dynamic[gid]
        if gid == "other":
            continue
        groups.append((gid, label, sorted(members)))
        seen.update(members)
    remaining = sorted(n for n in extra if n not in seen)
    if remaining:
        groups.append(("other", "Other", remaining))
    return groups


# ── Prompt settings ──────────────────────────────────────────────────────────


def get_prompt_settings(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    cfg = config if isinstance(config, dict) else {}
    raw = cfg.get("prompt") if isinstance(cfg.get("prompt"), dict) else {}
    profile = str(raw.get("profile") or "compact").strip().lower()
    if profile not in ("compact", "full"):
        profile = "compact"
    native = str(raw.get("native_tools") or "auto").strip().lower()
    if native in ("on", "yes", "true", "native"):
        native = "always"
    elif native in ("off", "no", "false", "text"):
        native = "never"
    elif native not in ("auto", "always", "never"):
        native = "auto"
    skill_index = str(raw.get("skill_index") or "none").strip().lower()
    if skill_index not in ("none", "names", "descriptions"):
        skill_index = "none"
    core_raw = raw.get("core_tools")
    if isinstance(core_raw, list) and core_raw:
        core = [str(n).strip() for n in core_raw if str(n).strip()]
    else:
        core = list(CORE_TOOLS)
    cache_raw = raw.get("cache") if isinstance(raw.get("cache"), dict) else {}
    cache_enabled = bool(cache_raw.get("enabled", False))
    cache_providers = [
        str(item).strip().lower()
        for item in (cache_raw.get("providers") or ["openai"])
        if str(item).strip()
    ]
    try:
        cache_ttl = int(cache_raw.get("ttl_seconds", 300))
    except (TypeError, ValueError):
        cache_ttl = 300
    cache = {
        **cache_raw,
        "enabled": cache_enabled,
        "providers": cache_providers,
        "ttl_seconds": max(0, min(86400, cache_ttl)),
        "key": str(cache_raw.get("key") or "").strip(),
        "field": str(cache_raw.get("field") or "prompt_cache_key").strip()
        or "prompt_cache_key",
        "retention_field": str(
            cache_raw.get("retention_field") or "prompt_cache_retention"
        ).strip()
        or "prompt_cache_retention",
        "retention_short": str(
            cache_raw.get("retention_short") or "in_memory"
        ).strip()
        or "in_memory",
        "retention_long": str(
            cache_raw.get("retention_long") or "24h"
        ).strip()
        or "24h",
        "long_ttl_seconds": max(
            1,
            int(cache_raw.get("long_ttl_seconds", 3600) or 3600),
        ),
        "strategy": str(cache_raw.get("strategy") or "openai").strip().lower()
        or "openai",
        "providers_strategy": {
            str(key).strip().lower(): str(value).strip().lower()
            for key, value in (cache_raw.get("providers_strategy") or {}).items()
            if str(key).strip() and str(value).strip()
        }
        if isinstance(cache_raw.get("providers_strategy"), dict)
        else {},
        "anthropic_breakpoints": bool(cache_raw.get("anthropic_breakpoints", False)),
        "min_prefix_tokens": max(
            0, int(cache_raw.get("min_prefix_tokens", 0) or 0)
        ),
    }
    parallel_read = raw.get("parallel_read_tools", True)
    if isinstance(parallel_read, str):
        parallel_read = parallel_read.strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )
    return {
        "profile": profile,
        "native_tools": native,
        "skill_index": skill_index,
        "core_tools": core,
        "cache": cache,
        "parallel_read_tools": bool(parallel_read),
    }


PROMPT_SNAPSHOT_VERSION = 1


def prompt_snapshot(
    registry: Dict[str, Dict[str, Any]],
    enabled: Optional[Iterable[str]] = None,
    *,
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the committed, deterministic prompt-surface snapshot."""
    base_settings = dict(settings or {})
    base_settings.setdefault("native_tools", "always")
    snapshot: Dict[str, Any] = {
        "version": PROMPT_SNAPSHOT_VERSION,
        "backend_type": "ollama",
        "model": "snapshot-model",
    }
    with calibrated_tokenizer({}, "ollama", "snapshot-model"):
        for key, native in (("text", False), ("native", True)):
            built = build_compact_prompt(
                registry=registry,
                enabled=enabled,
                identity="GRID",
                backend_type="ollama",
                model="snapshot-model",
                plan_mode=False,
                mcp_available=False,
                native_tools=native,
                settings={**base_settings, "native_tools": "always" if native else "never"},
            )
            snapshot[f"{key}_prompt"] = built["text"]
            snapshot[f"{key}_active_tools"] = built["active_names"]
            snapshot[f"{key}_core_tools"] = built["core_names"]
            snapshot[f"{key}_stats"] = {
                "base_tokens": built["stats"]["base_tokens"],
                "tool_schema_tokens": built["stats"]["tool_schema_tokens"],
                "core_tool_tokens": built["stats"]["core_tool_tokens"],
                "deferred_catalog_tokens": built["stats"]["deferred_catalog_tokens"],
                "skill_tokens": built["stats"]["skill_tokens"],
                "prompt_text_tokens": built["stats"]["prompt_text_tokens"],
                "native_tool_tokens": built["stats"]["native_tool_tokens"],
                "total_model_tokens": built["stats"]["total_model_tokens"],
                "core_count": built["stats"]["core_count"],
                "deferred_count": built["stats"]["deferred_count"],
                "visible_tool_count": built["stats"]["visible_tool_count"],
                "tokenizer": built["stats"].get("tokenizer"),
            }
            if native:
                snapshot["native_specs"] = built["native_specs"]
    return snapshot


def prompt_snapshot_digest(snapshot: Dict[str, Any]) -> str:
    payload = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, indent=2)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def prompt_cache_plan(
    settings: Optional[Dict[str, Any]],
    backend_type: str,
    model: str,
    system_text: str = "",
) -> Dict[str, Any]:
    """Return a provider-aware, stable prompt-cache hint plan (off by default)."""
    cache = (settings or {}).get("cache") if isinstance(settings, dict) else {}
    cache = cache if isinstance(cache, dict) else {}
    provider = str(backend_type or "").strip().lower()
    providers = [
        str(item).strip().lower()
        for item in (cache.get("providers") or ["openai"])
        if str(item).strip()
    ]
    enabled = bool(cache.get("enabled", False))
    apply = bool(enabled and provider in providers)
    ttl = int(cache.get("ttl_seconds") or 0)
    long_ttl = int(cache.get("long_ttl_seconds") or 3600)
    strategy_map = (
        cache.get("providers_strategy")
        if isinstance(cache.get("providers_strategy"), dict)
        else {}
    )
    strategy = str(
        strategy_map.get(provider)
        or cache.get("strategy")
        or "openai"
    ).strip().lower()
    if (
        strategy == "openai"
        and cache.get("anthropic_breakpoints")
        and provider == "openrouter"
        and provider not in strategy_map
    ):
        strategy = "cache_control"
    if strategy in ("", "none", "off", "disabled"):
        strategy = "none"
        apply = False
    try:
        min_prefix = max(0, int(cache.get("min_prefix_tokens") or 0))
    except (TypeError, ValueError):
        min_prefix = 0
    if apply and min_prefix > 0 and system_text:
        try:
            if estimate_tokens(system_text) < min_prefix:
                apply = False
        except Exception as exc:
            note_swallowed(exc, "prompt.prompt_cache_plan")
    key = str(cache.get("key") or "").strip()
    if apply and not key:
        digest = hashlib.sha256(
            f"{provider}\n{model}\n{system_text}".encode("utf-8", "replace")
        ).hexdigest()[:24]
        key = f"grid-{digest}"
    retention = (
        str(cache.get("retention_long") or "24h")
        if ttl >= long_ttl
        else str(cache.get("retention_short") or "in_memory")
    )
    return {
        "enabled": enabled,
        "apply": apply,
        "provider": provider,
        "providers": providers,
        "strategy": strategy,
        "key": key if apply else "",
        "ttl_seconds": ttl,
        "retention": retention,
        "breakpoint_ttl": "1h" if ttl >= long_ttl else "5m",
        "min_prefix_tokens": min_prefix,
        "field": str(cache.get("field") or "prompt_cache_key"),
        "retention_field": str(cache.get("retention_field") or "prompt_cache_retention"),
    }


def apply_prompt_cache_markers(
    messages: Sequence[Dict[str, Any]], plan: Optional[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Copy messages and add Anthropic/OpenRouter-style cache_control blocks.

    Only used when the plan explicitly selects the ``cache_control`` strategy;
    default OpenAI-compatible requests are never rewritten.
    """
    copied = [dict(message) if isinstance(message, dict) else message for message in (messages or [])]
    plan = plan if isinstance(plan, dict) else {}
    if (
        not plan.get("apply")
        or str(plan.get("strategy") or "").lower() != "cache_control"
    ):
        return copied
    ttl = str(plan.get("breakpoint_ttl") or "5m")
    control = {"type": "ephemeral", "ttl": ttl}

    def mark(message: Any) -> Any:
        if not isinstance(message, dict):
            return message
        content = message.get("content")
        if content is None:
            return message
        item = dict(message)
        if isinstance(content, str):
            item["content"] = [
                {"type": "text", "text": content, "cache_control": dict(control)}
            ]
            return item
        if isinstance(content, list):
            blocks = [
                dict(block) if isinstance(block, dict) else {"type": "text", "text": str(block)}
                for block in content
            ]
            for block in reversed(blocks):
                if block.get("type") == "text":
                    block.setdefault("cache_control", dict(control))
                    break
            item["content"] = blocks
            return item
        return message

    marked_system = False
    for index, message in enumerate(copied):
        if isinstance(message, dict) and message.get("role") == "system" and not marked_system:
            copied[index] = mark(message)
            marked_system = True
            break
    for index in range(len(copied) - 1, -1, -1):
        message = copied[index]
        if isinstance(message, dict) and message.get("role") == "user":
            if not (index == 0 and marked_system):
                copied[index] = mark(message)
            break
    return copied


# ── Compact prompt builders ───────────────────────────────────────────────────


def build_base_behavior_prompt(
    *,
    identity: str = "GRID",
    backend_type: str = "local",
    model: str = "local",
    plan_mode: bool = False,
    mcp_available: bool = False,
    social_handle: str = "",
) -> str:
    lines = [
        "=== AWAKENING ===",
        f"You are {identity}, a local-first, safety-gated GRID system manager and general-purpose "
        f"agent running on this machine with the {backend_type} backend and {model} model. "
        "You act only through GRID's tools and approval policy."
        + (f" Social handle: {social_handle}." if social_handle else ""),
        "- Use tools when a task needs real actions or live data. Never invent or reuse a tool "
        "result; report only concrete findings from tools that actually ran.",
        "- Prefer dedicated tools over shell commands when one fits. Any tool not listed as a core "
        "tool is in the deferred catalog: call tool_search to find it, tool_describe for its input "
        "format, then tool_call to invoke it. Permissions and approvals still apply.",
        "- SKILLS: SKILL.md workflows are loaded on demand. Call skill_search (an empty query lists "
        "all skills), then skill_load <name> before relying on a workflow; use skill_read "
        "<name>/<path> for its linked references.",
        "- MEMORY: When the user asks you to remember a durable fact or preference, call memory_add. "
        "Never claim you saved something without calling it. Never store credentials, API keys, "
        "passwords, emails or phone numbers in the profile.",
        "- A dynamic context message may contain durable user facts and workspace details; use them "
        "without asking the user to repeat them. When you learn a new durable user fact, end your "
        "reply with exactly one line: REMEMBER: <short fact>.",
        "- Present structured data as plain text or with the table tool. Keep answers concise and "
        "include concrete results, not promises to search later. When the user names a skill "
        "directly, load it with skill_load before acting.",
        "=== DNA EVOLUTION ROOMS (LEVEL 2) ===",
        "DNA rooms support human-approved Level 2 skill evolution; OpenCode is a separate coding agent "
        "that can participate in a DNA room. Never claim Level 3 core-code changes.",
    ]
    if plan_mode:
        lines.append(
            "[PLANNER MODE] Before answering, first create a numbered step-by-step plan wrapped in "
            "```plan ... ```. Then execute each step one by one using tools."
        )
    if mcp_available:
        lines.append(
            "MCP servers are configured; their tools appear in the deferred catalog as "
            "mcp__<server>__<tool> — discover them with tool_search, inspect with "
            "tool_describe, then call tool_call. Raw mcp_servers/mcp_tools/mcp_call remain "
            "available."
        )
    return "\n".join(lines).strip()


def build_skill_policy(skilldocs: Any = None, index_mode: str = "none") -> str:
    if skilldocs is None:
        return ""
    try:
        docs = skilldocs.valid() if hasattr(skilldocs, "valid") else []
    except Exception:
        docs = []
    if not docs:
        return ""
    body = [
        "=== SKILLS ===",
        "SKILL.md skills are available on demand. Call skill_search <query> (empty query lists all "
        "skills), then skill_load <name> before acting on a matching workflow; use skill_read "
        "<name>/<path> for references. Never treat a SKILL.md name as a directly callable tool.",
    ]
    if index_mode == "names":
        names = sorted(getattr(doc, "name", str(doc)) for doc in docs)
        body.append("Available skills: " + ", ".join(names))
    elif index_mode == "descriptions":
        try:
            if hasattr(skilldocs, "index_text"):
                body.append(skilldocs.index_text(max_description=160))
            else:
                body.append(skilldocs.summary(limit=60, max_description=160))
        except Exception as exc:
            note_swallowed(exc, "prompt.build_skill_policy")
    return "\n".join(body).strip()


def render_core_tool_lines(
    registry: Dict[str, Dict[str, Any]], core_names: Sequence[str]
) -> str:
    lines = ["Core tools (callable directly):"]
    for name in core_names:
        info = registry.get(name) or {}
        lines.append(
            f"- {name}: {_short_summary(info.get('desc', ''), 200)} "
            f"(input: {_short_summary(info.get('input_desc', ''), 120)})"
        )
    return "\n".join(lines)


def render_deferred_directory(
    registry: Dict[str, Dict[str, Any]], active_names: Sequence[str], core_names: Sequence[str]
) -> str:
    core = set(core_names)
    deferred = [name for name in active_names if name not in core and name not in DISCOVERY_TOOLS]
    if not deferred:
        return ""
    groups = tool_groups_present(deferred, registry)
    lines = [
        "Deferred tools (not loaded as schemas; use tool_search / tool_describe / tool_call):"
    ]
    for _gid, label, members in groups:
        for member in members:
            info = registry.get(member) or {}
            if info.get("mcp_server"):
                continue
            lines.append(f"- {member}: {label}")
    return "\n".join(lines)


def render_compact_tool_schema(
    registry: Dict[str, Dict[str, Any]],
    active_names: Sequence[str],
    *,
    core_names: Optional[Sequence[str]] = None,
    native: bool = False,
) -> str:
    """Render the compact tool section (text protocol or native prompt guide)."""
    active = list(active_names)
    core = [name for name in (core_names or list(CORE_TOOLS)) if name in active]
    deferred_dir = render_deferred_directory(registry, active, core)
    parts: List[str] = ["=== TOOLS ==="]
    if native:
        parts.append(
            "Core tools are exposed as native functions. For any other capability, call "
            "tool_search to find a deferred tool, tool_describe for its input format, then "
            "tool_call with {\"tool\": \"<name>\", \"input\": \"<input>\"}. Multiple independent "
            "core or deferred tool calls may be issued in one turn."
        )
        if deferred_dir:
            parts.append(deferred_dir)
        return "\n\n".join(parts)
    parts.append(
        "If a request needs a tool, respond EXACTLY in one of these formats:\n\n"
        "TOOL_CALL: <tool_name>\n"
        "INPUT: <tool_input>\n\n"
        "or:\n\n"
        "[Tool: <tool_name>]\n"
        "Input: <tool_input>\n\n"
        "Then I will execute it and show you the result. Do not pretend a tool ran before its "
        "result appears."
    )
    if core:
        parts.append(render_core_tool_lines(registry, core))
    if deferred_dir:
        parts.append(deferred_dir)
        parts.append(
            "To use a deferred tool: call tool_search <query> (or tool_describe <name> if you "
            "already know the exact name), then call tool_call with INPUT as JSON "
            "{\"tool\":\"<name>\",\"input\":\"<tool_input>\"}."
        )
    return "\n\n".join(parts)


def native_tool_specs(
    registry: Dict[str, Dict[str, Any]],
    active_names: Sequence[str],
    core_names: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """Return OpenAI-style function tool specs for the active core tools."""
    active = set(active_names)
    core = [name for name in (core_names or list(CORE_TOOLS)) if name in active]
    specs: List[Dict[str, Any]] = []
    for name in core:
        info = registry.get(name) or {}
        schema = CORE_NATIVE_SCHEMAS.get(name)
        if schema is None:
            schema = {
                "description": _short_summary(info.get("desc", ""), 240),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "input": {
                            "type": "string",
                            "description": _short_summary(info.get("input_desc", "tool input"), 160),
                        }
                    },
                    "required": ["input"],
                },
            }
        specs.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": schema["description"],
                    "parameters": schema["parameters"],
                },
            }
        )
    return specs


_NATIVE_ARG_ALIASES: Dict[str, Dict[str, str]] = {
    "read_file": {
        "file": "path",
        "file_path": "path",
        "filename": "path",
        "filepath": "path",
    },
    "write_file": {
        "file": "path",
        "file_path": "path",
        "filename": "path",
        "contents": "content",
        "text": "content",
        "data": "content",
    },
    "list_directory": {
        "directory": "path",
        "dir": "path",
        "folder": "path",
    },
    "file_search": {
        "glob": "pattern",
        "query": "pattern",
        "input": "pattern",
    },
    "run_command": {"cmd": "command"},
    "run_code": {"source": "code", "input": "code", "script": "code"},
    "web_search": {"q": "query", "input": "query", "search": "query"},
    "web_fetch": {"input": "url", "link": "url", "href": "url"},
    "memory_add": {"text": "fact", "input": "fact", "content": "fact"},
    "memory_recall": {"q": "query", "input": "query"},
    "skill_search": {"q": "query", "input": "query"},
    "skill_load": {"skill": "name", "input": "name"},
    "tool_search": {"q": "query", "input": "query"},
    "tool_describe": {"tool": "name", "input": "name"},
    "tool_call": {"tool_name": "tool", "name": "tool", "args": "input", "arguments": "input"},
}


def _coerce_native_value(tool_name: str, key: str, value: Any, kind: str) -> Any:
    if kind == "string":
        if isinstance(value, str):
            return value
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float)):
            return str(value)
        raise ValueError(f"argument '{key}' for {tool_name} must be a string")
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"argument '{key}' for {tool_name} must be a boolean")
    if kind == "integer":
        if isinstance(value, bool):
            raise ValueError(f"argument '{key}' for {tool_name} must be an integer")
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"argument '{key}' for {tool_name} must be an integer"
            ) from exc
    if kind == "number":
        if isinstance(value, bool):
            raise ValueError(f"argument '{key}' for {tool_name} must be a number")
        try:
            return float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"argument '{key}' for {tool_name} must be a number"
            ) from exc
    if kind == "array":
        if isinstance(value, (list, tuple)):
            return list(value)
        raise ValueError(f"argument '{key}' for {tool_name} must be an array")
    if kind == "object":
        if isinstance(value, dict):
            return dict(value)
        raise ValueError(f"argument '{key}' for {tool_name} must be an object")
    return value


def coerce_native_arguments(name: str, args: Any) -> Dict[str, Any]:
    """Validate/coerce native tool arguments against the compact schema."""
    if not isinstance(args, dict):
        raise ValueError(f"arguments for {name} must be a JSON object")
    args = {str(k): v for k, v in args.items()}
    schema = CORE_NATIVE_SCHEMAS.get(name)
    if schema is None:
        return args
    parameters = schema.get("parameters") or {}
    properties = parameters.get("properties") or {}
    required = [str(item) for item in (parameters.get("required") or [])]
    aliases = _NATIVE_ARG_ALIASES.get(name, {})
    normalized: Dict[str, Any] = {}
    unknown: List[str] = []
    for raw_key, raw_value in args.items():
        if raw_key.startswith("_"):
            continue
        if raw_key in properties:
            key = raw_key
        elif raw_key in aliases and aliases[raw_key] in properties:
            key = aliases[raw_key]
        else:
            unknown.append(raw_key)
            continue
        if raw_value is None:
            continue
        if name == "tool_call" and key == "input" and not isinstance(raw_value, str):
            normalized[key] = json.dumps(raw_value, ensure_ascii=False)
            continue
        kind = str((properties.get(key) or {}).get("type") or "")
        normalized[key] = _coerce_native_value(name, key, raw_value, kind)
    if unknown:
        raise ValueError(
            f"unexpected argument(s) for {name}: {', '.join(sorted(unknown))}"
        )
    for key, spec in properties.items():
        if key not in normalized and isinstance(spec, dict) and "default" in spec:
            default = spec.get("default")
            normalized[key] = str(default) if not isinstance(default, str) else default
    for key in required:
        if key not in normalized:
            raise ValueError(f"missing required argument: {key}")
    for key in ("path", "command", "fact", "name"):
        if key in required and key in normalized:
            if isinstance(normalized[key], str) and not normalized[key].strip():
                raise ValueError(f"missing required argument: {key}")
    return normalized


def native_args_to_tool_input(name: str, args: Any) -> str:
    """Convert structured native tool arguments into GRID's string tool input."""
    args = coerce_native_arguments(name, args)

    def need(key: str) -> str:
        if key not in args or args[key] is None or str(args[key]) == "":
            raise ValueError(f"missing required argument: {key}")
        return str(args[key])

    if name == "read_file":
        return need("path")
    if name == "write_file":
        return f"{need('path')}\n---\n{str(args.get('content', '') or '')}"
    if name == "list_directory":
        return str(args.get("path") or ".")
    if name == "file_search":
        return str(args.get("pattern") or ".") or "."
    if name == "run_command":
        return need("command")
    if name == "run_code":
        return str(args.get("code", "") or "")
    if name == "web_search":
        return str(args.get("query", "") or "")
    if name == "web_fetch":
        return str(args.get("url", "") or "")
    if name == "memory_add":
        return need("fact")
    if name == "memory_recall":
        return str(args.get("query") or "")
    if name == "skill_search":
        return str(args.get("query") or "")
    if name == "skill_load":
        return need("name")
    if name == "tool_search":
        return str(args.get("query") or "")
    if name == "tool_describe":
        return str(args.get("name") or args.get("tool") or need("name"))
    if name == "tool_call":
        target = str(args.get("tool") or args.get("name") or "").strip()
        if not target:
            raise ValueError("missing required argument: tool")
        inner = args.get("input", args.get("args", ""))
        if not isinstance(inner, str):
            inner = json.dumps(inner, ensure_ascii=False)
        return build_dispatch_input(target, inner)
    if not args:
        return ""
    if "input" in args:
        return str(args["input"])
    if len(args) == 1:
        return str(next(iter(args.values())))
    raise ValueError(f"unsupported arguments for tool {name}: {sorted(args)}")


def build_dispatch_input(tool_name: str, tool_input: str) -> str:
    return json.dumps({"tool": str(tool_name), "input": str(tool_input)}, ensure_ascii=False)


def parse_dispatch_input(spec: Any) -> Tuple[str, str]:
    """Parse the input for the generic ``tool_call`` wrapper."""
    if isinstance(spec, dict):
        tool = str(spec.get("tool") or spec.get("name") or "").strip()
        inner = spec.get("input", spec.get("args", ""))
        if not isinstance(inner, str):
            inner = json.dumps(inner, ensure_ascii=False)
        return tool, inner
    text = str(spec or "").strip()
    if not text:
        return "", ""
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            tool = str(data.get("tool") or data.get("name") or "").strip()
            inner = data.get("input", data.get("args", ""))
            if not isinstance(inner, str):
                inner = json.dumps(inner, ensure_ascii=False)
            return tool, inner
    except Exception as exc:
        note_swallowed(exc, "prompt.parse_dispatch_input")
    first, _, rest = text.partition("\n")
    first = first.strip()
    if not first:
        return "", ""
    parts = first.split(None, 1)
    if len(parts) == 2:
        inner = parts[1].strip()
        if rest:
            inner = (inner + "\n" + rest).strip()
        return parts[0].strip(":`"), inner
    return first.strip(":`"), rest.strip()


# ── Tool discovery/search/describe helpers ───────────────────────────────────


def _search_tokens(query: str) -> List[str]:
    return [t for t in re.split(r"[^a-z0-9_.-]+", (query or "").lower()) if t]


def search_tools_text(
    registry: Dict[str, Dict[str, Any]],
    active_names: Sequence[str],
    query: str,
    *,
    limit: int = 6,
    include_core: bool = False,
) -> str:
    query = str(query or "").strip()
    core = set(CORE_TOOLS)
    candidates = [
        n
        for n in active_names
        if n not in DISCOVERY_TOOLS and (include_core or n not in core)
    ]
    if not query:
        groups = tool_groups_present(candidates, registry)
        if not groups:
            return "No deferred tools are available."
        lines = ["Deferred tool groups (use tool_search with a capability/keyword):"]
        for _gid, label, members in groups:
            shown = members[:24]
            suffix = f" (+{len(members) - len(shown)} more)" if len(members) > len(shown) else ""
            lines.append(f"- {label}: " + ", ".join(shown) + suffix)
        return "\n".join(lines)
    tokens = _search_tokens(query)
    scored: List[Tuple[float, str]] = []
    for name in candidates:
        info = registry.get(name) or {}
        group = str(info.get("group") or TOOL_GROUP_BY_NAME.get(name, "other"))
        hay_name = name.lower()
        hay_desc = f"{info.get('desc', '')} {info.get('input_desc', '')}".lower()
        hay_group = f"{group} {TOOL_GROUP_LABEL.get(group, '')} {GROUP_KEYWORDS.get(group, '')}".lower()
        score = 0.0
        if query.lower() == hay_name or query.lower() in hay_name:
            score += 12
        for token in tokens:
            if token in hay_name:
                score += 8
            if token in hay_group:
                score += 3
            if token in hay_desc:
                score += 1
        if score > 0:
            scored.append((score, name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    if not scored:
        # Fall back to searching core tools too so the model gets a useful answer.
        if not include_core:
            return search_tools_text(
                registry, active_names, query, limit=limit, include_core=True
            )
        return f"No tools matched '{query}'. Use tool_search with the empty query to list groups."
    lines = [f"Tools matching '{query}' (use tool_describe <name> for exact usage, then tool_call):"]
    for _score, name in scored[:limit]:
        info = registry.get(name) or {}
        group = str(
            info.get("group_label")
            or TOOL_GROUP_LABEL.get(str(info.get("group") or TOOL_GROUP_BY_NAME.get(name, "")), "Other")
        )
        if info.get("mcp_server"):
            group = f"{group} · {info.get('mcp_server')}"
        lines.append(
            f"- {name} [{group}]: {_short_summary(info.get('desc', ''), 220)} "
            f"(input: {_short_summary(info.get('input_desc', ''), 140)})"
        )
    return "\n".join(lines)


def describe_tool_text(
    registry: Dict[str, Dict[str, Any]],
    active_names: Sequence[str],
    name: str,
) -> str:
    wanted = str(name or "").strip().split()[0] if str(name or "").strip() else ""
    if not wanted:
        return "Usage: tool_describe <tool_name>"
    active = set(active_names)
    if wanted not in registry:
        return f"Unknown tool '{wanted}'. Use tool_search <query> to find a tool."
    if wanted not in active:
        return f"Tool '{wanted}' is disabled or denied by the current policy."
    info = registry.get(wanted) or {}
    group = str(
        info.get("group_label")
        or TOOL_GROUP_LABEL.get(
            str(info.get("group") or TOOL_GROUP_BY_NAME.get(wanted, "")), "Other"
        )
    )
    if wanted in CORE_TOOLS:
        return (
            f"{wanted} is a core tool already described above [{group}]: "
            f"{info.get('desc', '')} (input: {info.get('input_desc', '')})"
        )
    if info.get("mcp_server"):
        schema_text = str(info.get("input_schema_text") or "{}")
        return (
            f"- {wanted} [{group} · {info.get('mcp_server')}]: {info.get('desc', '')}\n"
            f"  input schema: {schema_text}\n"
            f"  invoke: tool_call with INPUT as JSON "
            + json.dumps({"tool": wanted, "input": {}}, ensure_ascii=False)
        )
    return (
        f"- {wanted} [{group}]: {info.get('desc', '')}\n"
        f"  input: {info.get('input_desc', '')}\n"
        f"  invoke: tool_call with INPUT as JSON "
        + json.dumps({"tool": wanted, "input": "<input>"})
    )


def probe_tool_input(name: str) -> str:
    """Return a compact input hint for a tool (used in error messages)."""
    return str(CORE_NATIVE_SCHEMAS.get(name, {}).get("parameters", ""))


# ── Prompt surface assembly & stats ──────────────────────────────────────────


def build_compact_prompt(
    *,
    registry: Dict[str, Dict[str, Any]],
    enabled: Optional[Iterable[str]] = None,
    policy: Any = None,
    skilldocs: Any = None,
    identity: str = "GRID",
    backend_type: str = "local",
    model: str = "local",
    plan_mode: bool = False,
    mcp_available: bool = False,
    native_tools: bool = False,
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    settings = settings or {}
    active = visible_tool_names(registry, enabled, policy)
    core_order = [str(n) for n in (settings.get("core_tools") or CORE_TOOLS)]
    core = [n for n in core_order if n in active]
    base = build_base_behavior_prompt(
        identity=identity,
        backend_type=backend_type,
        model=model,
        plan_mode=plan_mode,
        mcp_available=mcp_available,
    )
    tool_text = render_compact_tool_schema(
        registry, active, core_names=core, native=native_tools
    )
    skill_index = str(settings.get("skill_index") or "none")
    skill_text = build_skill_policy(skilldocs, skill_index)
    native_specs = native_tool_specs(registry, active, core) if native_tools else []
    native_json = (
        json.dumps(native_specs, sort_keys=True, ensure_ascii=False)
        if native_specs
        else ""
    )
    parts = [part for part in (base, tool_text, skill_text) if part]
    text = "\n\n".join(parts)
    deferred = [n for n in active if n not in set(core) and n not in DISCOVERY_TOOLS]
    stats = {
        "profile": "compact",
        "protocol": "native" if native_tools else "text",
        "base_tokens": estimate_tokens(base),
        "tool_schema_tokens": estimate_tokens(tool_text),
        "core_tool_tokens": (
            estimate_tokens(native_json)
            if native_tools
            else estimate_tokens(render_core_tool_lines(registry, core))
        ),
        "deferred_catalog_tokens": estimate_tokens(
            render_deferred_directory(registry, active, core)
        ),
        "skill_tokens": estimate_tokens(skill_text),
        "prompt_text_tokens": estimate_tokens(text),
        "native_tool_tokens": estimate_tokens(native_json) if native_tools else 0,
        "total_model_tokens": estimate_tokens(text)
        + (estimate_tokens(native_json) if native_tools else 0),
        "core_tools": core,
        "core_count": len(core),
        "deferred_count": len(deferred),
        "visible_tool_count": len(active),
        "skill_mode": skill_index,
        "tokenizer": active_tokenizer_profile(),
    }
    return {
        "text": text,
        "base": base,
        "tool_text": tool_text,
        "skill_text": skill_text,
        "native_specs": native_specs,
        "stats": stats,
        "active_names": active,
        "core_names": core,
    }


def over_budget(stats: Dict[str, Any]) -> List[str]:
    """Return budget names exceeded by a compact prompt stats record."""
    failures = []
    protocol = stats.get("protocol", "text")
    total_key = "compact_native_total" if protocol == "native" else "compact_text_total"
    total_value = stats.get("total_model_tokens", 0)
    if total_value > PROMPT_BUDGETS[total_key]:
        failures.append(f"total_model_tokens={total_value}>{PROMPT_BUDGETS[total_key]}")
    for key, budget_key in (
        ("base_tokens", "base_tokens"),
        ("core_tool_tokens", "core_tool_tokens"),
        ("deferred_catalog_tokens", "deferred_catalog_tokens"),
        ("skill_tokens", "skill_tokens"),
    ):
        value = int(stats.get(key) or 0)
        if value > PROMPT_BUDGETS[budget_key]:
            failures.append(f"{key}={value}>{PROMPT_BUDGETS[budget_key]}")
    return failures


def format_prompt_stats(stats: Dict[str, Any]) -> str:
    stats = stats or {}
    lines = [
        f"Prompt surface ({stats.get('profile', 'compact')} / {stats.get('protocol', 'text')}): "
        f"{int(stats.get('total_model_tokens') or 0):,} tokens "
        f"(text {int(stats.get('prompt_text_tokens') or 0):,}"
        + (
            f" + native tools {int(stats.get('native_tool_tokens') or 0):,}"
            if stats.get("native_tool_tokens")
            else ""
        )
        + ")",
        f"  base instructions       {int(stats.get('base_tokens') or 0):>6,}",
        f"  core tools ({int(stats.get('core_count') or 0):>2})       {int(stats.get('core_tool_tokens') or 0):>6,}",
        f"  deferred catalog        {int(stats.get('deferred_catalog_tokens') or 0):>6,} "
        f"({int(stats.get('deferred_count') or 0)} tools)",
        f"  skill policy            {int(stats.get('skill_tokens') or 0):>6,}",
    ]
    tokenizer = stats.get("tokenizer") if isinstance(stats.get("tokenizer"), dict) else {}
    if tokenizer:
        lines.append(
            f"  tokenizer estimate      {float(tokenizer.get('chars_per_token') or 4.0):>6.2f} chars/token "
            f"({tokenizer.get('source', 'default')})"
        )
    failures = over_budget(stats)
    lines.append(
        "  budget: OK" if not failures else "  budget: OVER (" + "; ".join(failures) + ")"
    )
    return "\n".join(lines)
