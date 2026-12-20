"""Optional local context compression + context-size breakdown for GRID v3.

Headroom is never required. When enabled and installed, it compresses only the
non-system conversation messages; the system prompt and tool schema stay
byte-for-byte intact. ``context_breakdown`` estimates how many tokens each
context category contributes (system prompt, profile, user model, recalled
memory, past-session matches, nudges, recent history, user input, tool results)
so clients and ``/memory context`` can show what is filling the window.
"""

from __future__ import annotations

import importlib.util
import sys
from typing import Any, Dict, List, Optional, Tuple


SECTION_MARKERS = (
    ("=== USER PROFILE", "profile"),
    ("=== USER MODEL", "user_model"),
    ("=== RECALLED MEMORY", "recalled_memory"),
    ("=== PAST SESSION MATCHES", "past_sessions"),
    ("=== MEMORY NUDGES", "memory_nudges"),
)

CATEGORY_LABELS = (
    ("system", "System prompt / tools"),
    ("profile", "User profile"),
    ("user_model", "User model"),
    ("recalled_memory", "Recalled memory"),
    ("past_sessions", "Past sessions (FTS)"),
    ("memory_nudges", "Memory nudges"),
    ("recent_history", "Recent history"),
    ("user_input", "User input"),
    ("tool_results", "Tool results"),
    ("other", "Other"),
)


def estimate_tokens(text: Any) -> int:
    """Token estimate using the active calibrated chars-per-token ratio."""
    from grid_core.tokenizer import estimate_tokens as _calibrated_estimate

    return _calibrated_estimate(text, mode="ceil")


def estimate_messages_tokens(messages: Optional[List[Dict[str, Any]]]) -> int:
    total = 0
    for message in messages or []:
        if isinstance(message, dict):
            total += estimate_tokens(message.get("content") or "")
            total += 4  # per-message role/framing overhead
    return total


def _headroom_installed() -> bool:
    if "headroom" in sys.modules:
        return sys.modules.get("headroom") is not None
    try:
        return importlib.util.find_spec("headroom") is not None
    except Exception:
        return False


def compress_messages_with_info(
    messages: List[Dict[str, Any]],
    model: str,
    enabled: bool = False,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Compress non-system messages when enabled; always returns (messages, info)."""
    before = estimate_messages_tokens(messages)
    info: Dict[str, Any] = {
        "enabled": bool(enabled),
        "installed": _headroom_installed(),
        "compressed": False,
        "before_tokens": before,
        "after_tokens": before,
    }
    if not enabled or not messages:
        return messages, info
    try:
        from headroom import compress
    except ImportError:
        info["installed"] = False
        return messages, info
    info["installed"] = True
    system = [message for message in messages if message.get("role") == "system"]
    rest = [message for message in messages if message.get("role") != "system"]
    if not rest:
        return messages, info
    try:
        result = compress(rest, model=model)
        compressed = getattr(result, "messages", None) or result
        if not isinstance(compressed, list) or not compressed:
            return messages, info
        new_messages = system + compressed
        info["compressed"] = compressed != rest
        info["after_tokens"] = estimate_messages_tokens(new_messages)
        return new_messages, info
    except Exception:
        return messages, info


def compress_messages(
    messages: List[Dict[str, Any]],
    model: str,
    enabled: bool = False,
) -> List[Dict[str, Any]]:
    compressed, _info = compress_messages_with_info(messages, model, enabled)
    return compressed


def _system_section_tokens(content: str) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    current = "system"
    buffer: List[str] = []

    def flush() -> None:
        if buffer:
            counts[current] = counts.get(current, 0) + estimate_tokens("\n".join(buffer))
            buffer.clear()

    for line in str(content or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("=== "):
            matched = None
            for marker, category in SECTION_MARKERS:
                if stripped.upper().startswith(marker):
                    matched = category
                    break
            flush()
            current = matched or "system"
            buffer.append(line)
        else:
            buffer.append(line)
    flush()
    return counts


def context_breakdown(
    messages: Optional[List[Dict[str, Any]]],
    context_limit: Optional[int] = None,
    compression: Optional[Dict[str, Any]] = None,
    compaction: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Estimate per-category token usage for one model context window."""
    rows = [message for message in (messages or []) if isinstance(message, dict)]
    last_user_index = -1
    for index in range(len(rows) - 1, -1, -1):
        if rows[index].get("role") == "user":
            last_user_index = index
            break

    buckets: Dict[str, int] = {}
    for index, message in enumerate(rows):
        role = str(message.get("role") or "other")
        content = message.get("content") or ""
        if not isinstance(content, str):
            content = str(content)
        if role == "system":
            for category, tokens in _system_section_tokens(content).items():
                buckets[category] = buckets.get(category, 0) + tokens
            buckets["system"] = buckets.get("system", 0) + 4
        elif role == "user":
            category = "user_input" if index == last_user_index else "recent_history"
            buckets[category] = buckets.get(category, 0) + estimate_tokens(content) + 4
        elif role == "assistant":
            buckets["recent_history"] = buckets.get("recent_history", 0) + estimate_tokens(content) + 4
        elif role in ("tool", "function"):
            buckets["tool_results"] = buckets.get("tool_results", 0) + estimate_tokens(content) + 4
        else:
            buckets["other"] = buckets.get("other", 0) + estimate_tokens(content) + 4

    breakdown: Dict[str, Any] = {}
    for key, _label in CATEGORY_LABELS:
        breakdown[key] = int(buckets.get(key, 0))
    total = int(sum(breakdown[key] for key, _label in CATEGORY_LABELS))
    breakdown["total_tokens"] = total
    limit = int(context_limit) if context_limit else None
    breakdown["context_limit"] = limit
    breakdown["percent"] = round((total / limit) * 100.0, 1) if limit and limit > 0 else None
    breakdown["compression"] = dict(compression or {})
    breakdown["compaction"] = dict(compaction or {})
    return breakdown


def merge_compression_info(
    breakdown: Optional[Dict[str, Any]],
    compression: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    merged = dict(breakdown or {})
    if compression:
        merged["compression"] = dict(compression)
    elif "compression" not in merged:
        merged["compression"] = {}
    return merged


def format_context_breakdown(breakdown: Optional[Dict[str, Any]]) -> str:
    data = breakdown or {}
    if not data or not data.get("total_tokens"):
        return "No context breakdown yet - send a message first."
    total = int(data.get("total_tokens") or 0)
    limit = data.get("context_limit")
    lines = ["Context breakdown (estimated tokens)"]
    if limit:
        percent = data.get("percent")
        suffix = f" ({percent:.1f}%)" if isinstance(percent, (int, float)) else ""
        lines[0] += f": {total:,} / {int(limit):,}{suffix}"
    else:
        lines[0] += f": {total:,}"
    for key, label in CATEGORY_LABELS:
        tokens = int(data.get(key) or 0)
        if tokens <= 0:
            continue
        share = (tokens / total * 100.0) if total else 0.0
        lines.append(f"  {label:<24} {tokens:>7,}  {share:5.1f}%")
    info = data.get("compression") or {}
    if info:
        if not info.get("enabled"):
            state = "disabled (life.compress_context=false)"
        elif not info.get("installed"):
            state = "enabled, headroom not installed"
        elif info.get("compressed"):
            state = (
                f"compressed {int(info.get('before_tokens') or 0):,} -> "
                f"{int(info.get('after_tokens') or 0):,} tokens"
            )
        else:
            state = "enabled, nothing compressed on the last call"
        lines.append(f"  Context compression: {state}")
    compact = data.get("compaction") or {}
    if compact.get("compacted"):
        lines.append(
            "  Context compaction: "
            f"{int(compact.get('tokens_before') or 0):,} -> "
            f"{int(compact.get('tokens_after') or 0):,} tokens "
            f"({int(compact.get('messages_before') or 0)} -> "
            f"{int(compact.get('messages_after') or 0)} messages)"
        )
    return "\n".join(lines)
