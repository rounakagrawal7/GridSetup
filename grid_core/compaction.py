"""Context budgeting, tool-result offload and checkpoint compaction for GRID.

The goal is simple: keep every model call inside a predictable context budget
without losing the thread of the conversation.  Long tool output is saved to
GRID's existing ref store and replaced by a short preview; older turns are
replaced by a deterministic checkpoint that records what the user asked and
which tools ran.  No extra model call is required to compact, so local models
stay fast and offline-safe.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from grid_context import estimate_tokens

# Hard ceiling used when a backend does not report a context window.  Kept in
# line with the previous orchestrator limit (32k tokens).
FALLBACK_CONTEXT_LIMIT = 32000

DEFAULT_SETTINGS: Dict[str, Any] = {
    "auto_compact": True,
    "threshold_tokens": 0,
    "keep_tokens": 0,
    "reserve_tokens": 0,
    "tool_result_offload_chars": 800,
    "tool_result_preview_chars": 400,
    "max_tool_result_chars": 3000,
    "checkpoint_max_chars": 4000,
    "llm_checkpoint": False,
}

BOOL_KEYS = ("auto_compact", "llm_checkpoint")
INT_KEYS = (
    "threshold_tokens",
    "keep_tokens",
    "reserve_tokens",
    "tool_result_offload_chars",
    "tool_result_preview_chars",
    "max_tool_result_chars",
    "checkpoint_max_chars",
)

CHECKPOINT_PREFIX = "[COMPACTED CONVERSATION CHECKPOINT]"
TOOL_RESULT_PREFIX_RE = re.compile(r"^\s*\[Tool result(?: for ([^\]]+))?\]", re.I)
OPEN_ITEM_RE = re.compile(
    r"\b(?:TODO|FIXME|next step|remaining|still need|follow[- ]?up|pending|"
    r"not yet|open task|to do)\b",
    re.I,
)
DECISION_RE = re.compile(
    r"\b(?:decided|decision|chose|chosen|switched to|will use|agreed to)\b",
    re.I,
)
FILE_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\|/)?(?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]{1,8}\b|"
    r"\b[\w.-]+\.(?:py|js|ts|tsx|jsx|json|md|txt|yaml|yml|toml|html|css|"
    r"sh|ps1|kt|java|cpp|c|h|sql|env)\b"
)


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "enable", "enabled"):
        return True
    if text in ("0", "false", "no", "off", "disable", "disabled"):
        return False
    return default


def _as_int(value: Any, default: int, minimum: int = 0) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, number)


def get_compaction_settings(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Read compaction/offload settings from config.json."""
    cfg = config if isinstance(config, dict) else {}
    raw = cfg.get("prompt") if isinstance(cfg.get("prompt"), dict) else {}
    fallback = cfg.get("compaction") if isinstance(cfg.get("compaction"), dict) else {}
    merged: Dict[str, Any] = {}
    for key in (*BOOL_KEYS, *INT_KEYS):
        if key in raw:
            merged[key] = raw[key]
        elif key in fallback:
            merged[key] = fallback[key]
    settings = dict(DEFAULT_SETTINGS)
    settings["auto_compact"] = _as_bool(
        merged.get("auto_compact"), DEFAULT_SETTINGS["auto_compact"]
    )
    settings["llm_checkpoint"] = _as_bool(
        merged.get("llm_checkpoint"), DEFAULT_SETTINGS["llm_checkpoint"]
    )
    for key in INT_KEYS:
        minimum = 0 if key in ("threshold_tokens", "keep_tokens", "reserve_tokens") else 50
        settings[key] = _as_int(merged.get(key), DEFAULT_SETTINGS[key], minimum=minimum)
    if settings["max_tool_result_chars"] < settings["tool_result_preview_chars"]:
        settings["max_tool_result_chars"] = settings["tool_result_preview_chars"]
    return settings


def resolve_limits(
    context_limit: Optional[int],
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, int]:
    """Return threshold/keep/reserve limits for a context window."""
    cfg = dict(DEFAULT_SETTINGS)
    cfg.update(settings or {})
    limit = int(context_limit) if context_limit and int(context_limit) > 0 else 0
    threshold = int(cfg.get("threshold_tokens") or 0)
    keep = int(cfg.get("keep_tokens") or 0)
    reserve = int(cfg.get("reserve_tokens") or 0)
    if limit:
        reserve = reserve or max(512, int(limit * 0.15))
        threshold = threshold or max(1200, int(limit * 0.72))
        # Never schedule compaction so late that the next reply has no room.
        threshold = min(threshold, max(1200, limit - reserve))
        keep = keep or max(800, min(threshold // 2, int(limit * 0.28)))
    else:
        reserve = reserve or 4096
        threshold = threshold or 24000
        keep = keep or 6000
    keep = max(50, min(keep, max(50, threshold - 50)))
    return {
        "context_limit": limit or FALLBACK_CONTEXT_LIMIT,
        "threshold_tokens": threshold,
        "keep_tokens": keep,
        "reserve_tokens": reserve,
    }


def message_text(message: Any) -> str:
    """Best-effort text for token estimation and checkpoint extraction."""
    if not isinstance(message, dict):
        return str(message or "")
    content = message.get("content")
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                parts.append(str(item))
        text = "\n".join(part for part in parts if part)
    else:
        text = str(content or "")
    calls = message.get("tool_calls")
    if calls:
        try:
            import json

            text += "\n" + json.dumps(calls, ensure_ascii=False)
        except Exception:
            text += f"\n{calls}"
    return text


def messages_tokens(messages: Optional[Sequence[Any]]) -> int:
    total = 0
    for message in messages or []:
        if isinstance(message, dict):
            total += estimate_tokens(message_text(message)) + 4
    return total


def _one_line(text: Any, limit: int) -> str:
    value = " ".join(str(text or "").split())
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)].rstrip() + "…"


def _tool_name_for_message(message: Dict[str, Any]) -> str:
    if message.get("role") == "tool":
        return str(message.get("name") or "tool")
    match = TOOL_RESULT_PREFIX_RE.match(str(message.get("content") or ""))
    if match:
        return match.group(1) or "tool"
    return ""


def _assistant_call_names(message: Dict[str, Any]) -> List[str]:
    names: List[str] = []
    calls = message.get("tool_calls")
    if isinstance(calls, list):
        for call in calls:
            if not isinstance(call, dict):
                continue
            fn = call.get("function") if isinstance(call.get("function"), dict) else {}
            name = fn.get("name") or call.get("name")
            if name:
                names.append(str(name))
    name = message.get("name")
    if name and message.get("role") == "assistant":
        names.append(str(name))
    return names


def extract_checkpoint_structure(
    older_messages: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    """Extract an explicit goal, open items, decisions and touched files."""
    requests: List[str] = []
    open_items: List[str] = []
    decisions: List[str] = []
    files: List[str] = []
    seen_open: set[str] = set()
    seen_decisions: set[str] = set()
    seen_files: set[str] = set()
    for message in older_messages:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "")
        if role == "system":
            continue
        content = message.get("content")
        if not isinstance(content, str):
            content = message_text(message)
        stripped = content.strip()
        if role == "user":
            if stripped.startswith(CHECKPOINT_PREFIX):
                continue
            if TOOL_RESULT_PREFIX_RE.match(stripped) or stripped.startswith(
                "[Tool result"
            ):
                continue
            if stripped:
                line = _one_line(stripped, 220)
                if line not in requests:
                    requests.append(line)
        scan_text = message_text(message) if role != "user" else stripped
        for line in str(scan_text or "").splitlines():
            clean = _one_line(line, 150)
            if not clean:
                continue
            if OPEN_ITEM_RE.search(clean) and clean not in seen_open:
                seen_open.add(clean)
                if len(open_items) < 6:
                    open_items.append(clean)
            if DECISION_RE.search(clean) and clean not in seen_decisions:
                seen_decisions.add(clean)
                if len(decisions) < 4:
                    decisions.append(clean)
        for match in FILE_PATH_RE.findall(str(scan_text or "")):
            path = str(match or "").strip()
            if path and path not in seen_files:
                seen_files.add(path)
                if len(files) < 8:
                    files.append(path)
    return {
        "goal": requests[-1] if requests else "",
        "requests": requests[-6:],
        "open_items": open_items,
        "decisions": decisions,
        "files": files,
    }


def build_checkpoint_with_info(
    older_messages: Sequence[Dict[str, Any]],
    *,
    max_chars: int = 4000,
    summary: str = "",
) -> Tuple[str, Dict[str, Any]]:
    """Build a deterministic structured checkpoint plus its extracted structure."""
    prior_lines: List[str] = []
    user_lines: List[str] = []
    assistant_lines: List[str] = []
    tool_counts: Dict[str, int] = {}
    tool_previews: List[str] = []
    seen_previews: set[str] = set()

    for message in older_messages:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "")
        content = message.get("content")
        if not isinstance(content, str):
            content = message_text(message)
        stripped = content.strip()
        if role == "system":
            continue
        if role == "user":
            if stripped.startswith(CHECKPOINT_PREFIX):
                prior_lines.append(stripped[len(CHECKPOINT_PREFIX):].strip())
                continue
            if TOOL_RESULT_PREFIX_RE.match(stripped) or stripped.startswith("[Tool result"):
                continue
            if stripped:
                user_lines.append(_one_line(stripped, 220))
            continue
        if role == "assistant":
            for name in _assistant_call_names(message):
                tool_counts[name] = tool_counts.get(name, 0) + 1
            if stripped:
                assistant_lines.append(_one_line(stripped, 180))
            continue
        name = _tool_name_for_message(message)
        if name:
            tool_counts[name] = tool_counts.get(name, 0) + 1
        preview_source = stripped
        match = re.search(r"Preview:\s*(.+)$", stripped, re.S | re.I)
        if match:
            preview_source = match.group(1).strip()
        preview = _one_line(preview_source, 160)
        if preview and preview not in seen_previews and len(tool_previews) < 8:
            seen_previews.add(preview)
            tool_previews.append(f"- {name or 'tool'}: {preview}")

    structure = extract_checkpoint_structure(older_messages)
    sections = [
        CHECKPOINT_PREFIX,
        "Earlier turns were compacted to save context. Use this checkpoint plus the "
        "recent messages below; do not ask the user to repeat what is captured here.",
    ]
    summary_text = " ".join(str(summary or "").split()).strip()
    if summary_text:
        sections.append("Model summary:\n" + summary_text[:1600])
    if prior_lines:
        sections.append("Prior checkpoint:\n" + "\n".join(prior_lines[-3:])[:900])
    if structure.get("goal"):
        sections.append("Current goal: " + str(structure["goal"]))
    if structure.get("open_items"):
        sections.append(
            "Open items:\n"
            + "\n".join(f"- {item}" for item in structure["open_items"])
        )
    if structure.get("decisions"):
        sections.append(
            "Decisions:\n"
            + "\n".join(f"- {item}" for item in structure["decisions"])
        )
    if structure.get("files"):
        sections.append("Files touched: " + ", ".join(structure["files"]))
    if user_lines:
        sections.append(
            "User requests:\n" + "\n".join(f"- {line}" for line in user_lines[-8:])
        )
    if assistant_lines:
        sections.append(
            "Assistant notes:\n"
            + "\n".join(f"- {line}" for line in assistant_lines[-4:])
        )
    if tool_counts:
        summary_counts = "; ".join(
            f"{name} x{count}" for name, count in sorted(tool_counts.items())
        )
        sections.append("Tools used: " + summary_counts)
    if tool_previews:
        sections.append("Key tool outputs:\n" + "\n".join(tool_previews))
    text = "\n\n".join(sections)
    if len(text) > max_chars:
        text = text[: max(0, max_chars - 32)].rstrip() + "\n\n...[checkpoint truncated]"
    return text, structure


def build_checkpoint(
    older_messages: Sequence[Dict[str, Any]],
    *,
    max_chars: int = 4000,
    summary: str = "",
) -> str:
    """Build a deterministic structured checkpoint for messages being compacted."""
    text, _structure = build_checkpoint_with_info(
        older_messages, max_chars=max_chars, summary=summary
    )
    return text


def _tool_group_start(non_system: Sequence[Dict[str, Any]], start: int) -> int:
    """Move a split boundary back so tool results stay with their call."""
    while start > 0 and str(non_system[start].get("role") or "") == "tool":
        start -= 1
    return start


def compact_messages(
    messages: Optional[Sequence[Dict[str, Any]]],
    *,
    threshold_tokens: Optional[int] = None,
    keep_tokens: int = 6000,
    checkpoint_max_chars: int = 4000,
    force: bool = False,
    summarizer: Optional[Callable[[List[Dict[str, Any]], str], str]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Compact older messages into a checkpoint when over threshold.

    Returns ``(messages, info)``.  When no compaction happens the original list
    object is returned unchanged so callers/tests can compare identity.
    """
    if not isinstance(messages, list):
        messages = list(messages or [])
    before_tokens = messages_tokens(messages)
    info: Dict[str, Any] = {
        "compacted": False,
        "messages_before": len(messages),
        "messages_after": len(messages),
        "tokens_before": before_tokens,
        "tokens_after": before_tokens,
        "saved_tokens": 0,
        "threshold_tokens": int(threshold_tokens) if threshold_tokens else 0,
        "checkpoint": "",
    }
    threshold = int(threshold_tokens) if threshold_tokens and int(threshold_tokens) > 0 else 0
    if not force and (not threshold or before_tokens <= threshold):
        return messages, info

    system = [m for m in messages if isinstance(m, dict) and m.get("role") == "system"]
    non_system = [
        m for m in messages if isinstance(m, dict) and m.get("role") != "system"
    ]
    if len(non_system) < 2:
        return messages, info

    keep = max(200, int(keep_tokens or 0))
    accumulated = 0
    start = len(non_system)
    for index in range(len(non_system) - 1, -1, -1):
        cost = estimate_tokens(message_text(non_system[index])) + 4
        if start < len(non_system) and accumulated + cost > keep:
            break
        accumulated += cost
        start = index
        if start == 0:
            break
    start = _tool_group_start(non_system, start)
    if start <= 0:
        # Everything fits inside the recent budget: still compact if forced
        # and there is enough history, keeping just the last exchange.
        if not force or len(non_system) < 3:
            return messages, info
        start = max(1, len(non_system) - 2)
    older = non_system[:start]
    recent = non_system[start:]
    if not older:
        return messages, info

    deterministic = build_checkpoint(older, max_chars=checkpoint_max_chars)
    model_summary = ""
    if callable(summarizer):
        try:
            model_summary = str(summarizer(list(older), deterministic) or "").strip()
        except Exception:
            model_summary = ""
        if model_summary.lower().startswith("[error]"):
            model_summary = ""
    checkpoint, structure = build_checkpoint_with_info(
        older, max_chars=checkpoint_max_chars, summary=model_summary
    )
    checkpoint_message = {"role": "user", "content": checkpoint}
    new_messages = [*system, checkpoint_message, *recent]
    after_tokens = messages_tokens(new_messages)
    if after_tokens >= before_tokens and not force:
        return messages, info
    info.update(
        {
            "compacted": True,
            "messages_after": len(new_messages),
            "tokens_after": after_tokens,
            "saved_tokens": max(0, before_tokens - after_tokens),
            "checkpoint": checkpoint,
            "kept_messages": len(recent),
            "compacted_messages": len(older),
            "structure": structure,
            "llm_summary": bool(model_summary),
        }
    )
    return new_messages, info


def compact_history(
    history: Sequence[Dict[str, Any]],
    *,
    threshold_tokens: Optional[int] = None,
    keep_tokens: int = 2000,
    checkpoint_max_chars: int = 4000,
    force: bool = False,
    summarizer: Optional[Callable[[List[Dict[str, Any]], str], str]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Compact stored conversation history (user/assistant turns)."""
    return compact_messages(
        history,
        threshold_tokens=threshold_tokens,
        keep_tokens=keep_tokens,
        checkpoint_max_chars=checkpoint_max_chars,
        force=force,
        summarizer=summarizer,
    )


def format_compaction_info(info: Optional[Dict[str, Any]]) -> str:
    data = info if isinstance(info, dict) else {}
    if data.get("compacted"):
        return (
            f"Context compacted: {int(data.get('tokens_before') or 0):,} -> "
            f"{int(data.get('tokens_after') or 0):,} tokens "
            f"(saved {int(data.get('saved_tokens') or 0):,}); "
            f"{int(data.get('messages_before') or 0)} -> "
            f"{int(data.get('messages_after') or 0)} messages."
        )
    threshold = int(data.get("threshold_tokens") or 0)
    tokens = int(data.get("tokens_after", data.get("tokens_before")) or 0)
    if threshold:
        return (
            f"Nothing to compact: {tokens:,} tokens is within the "
            f"{threshold:,}-token threshold."
        )
    return f"Nothing to compact: {tokens:,} tokens."


def offload_result(
    tool_name: str,
    tool_input: str,
    result: str,
    recaller: Any = None,
    *,
    offload_chars: int = 800,
    preview_chars: int = 400,
    max_chars: int = 3000,
    no_offload: Iterable[str] = (),
) -> Tuple[str, Dict[str, Any]]:
    """Return model-facing tool result text plus offload metadata.

    Long results are saved verbatim to the ref store (when a recaller is
    attached) and replaced with a short preview naming the ref id.  Otherwise
    the text is truncated to ``max_chars``.
    """
    result = str(result or "")
    info: Dict[str, Any] = {
        "tool": tool_name,
        "original_chars": len(result),
        "offloaded": False,
        "ref_id": "",
        "truncated": False,
    }
    blocked = {str(name) for name in no_offload or ()}
    if recaller is not None and len(result) > int(offload_chars) and tool_name not in blocked:
        try:
            rid = recaller.offload(tool_name, result, tool_input)
        except Exception:
            rid = ""
        if rid:
            preview = result[: max(50, int(preview_chars))]
            info.update({"offloaded": True, "ref_id": rid})
            content = (
                f"Full output saved to ref '{rid}'. Preview:\n{preview}\n\n"
                f"Continue based on the preview. Include concrete findings in your "
                f"final answer, not just a promise to search. Call ref_read {rid} "
                f"if you need the complete output."
            )
            return content, info
    limit = max(200, int(max_chars))
    if len(result) > limit:
        info["truncated"] = True
        preview = result[:limit] + "\n...[output truncated]"
    else:
        preview = result
    content = (
        f"{preview}\n\n"
        "Continue based on the result above. Include concrete findings in your "
        "final answer, not just a promise to search."
    )
    return content, info
