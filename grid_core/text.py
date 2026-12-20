"""Text helpers shared by the CLI, orchestrator and tools."""

from __future__ import annotations

import re


def strip_markdown(text: str) -> str:
    """Remove Markdown markers that read as noise in the plain-text clients."""
    if not text:
        return text
    clean = text
    clean = re.sub(r"```[A-Za-z0-9_+.-]*\n?", "", clean)
    clean = re.sub(r"\*\*(.+?)\*\*", r"\1", clean, flags=re.S)
    clean = re.sub(r"__(.+?)__", r"\1", clean, flags=re.S)
    clean = re.sub(r"(?m)^_{1,2}(.+?)_{1,2}\s*$", r"\1", clean)
    clean = re.sub(r"`([^`\n]+)`", r"\1", clean)
    clean = re.sub(r"^\s{0,3}#{1,6}\s*", "", clean, flags=re.M)
    clean = re.sub(r"^\s{0,3}>\s?", "", clean, flags=re.M)
    clean = re.sub(r"^(\s*)[*+]\s+", r"\1- ", clean, flags=re.M)
    clean = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", clean)
    return clean


def strip_markdown_compact(text: str) -> str:
    """Strip the most visible Markdown from terminal-oriented replies."""
    lines = text.split("\n")
    out = []
    for line in lines:
        s = line.rstrip()
        s = re.sub(r"^#{1,6}\s+", "", s)
        s = re.sub(r"^[*\-]\s+", "   ", s)
        s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
        s = re.sub(r"^>\s+", "", s)
        out.append(s)
    return "\n".join(out).strip()


def estimate_tokens(text: str) -> int:
    from grid_core.tokenizer import estimate_tokens as _calibrated_estimate

    return _calibrated_estimate(text, mode="floor")
