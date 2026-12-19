"""Structured metadata for GRID tool results.

Tools still return plain text for model compatibility. This module turns that
text into a typed envelope for the UI, audit layer and API clients so sources,
errors and artifacts do not have to be re-parsed with ad-hoc heuristics.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


_URL_RE = re.compile(r"https?://[^\s<>()\]\"']+", re.IGNORECASE)
_SEARCH_ROW_RE = re.compile(
    r"(?m)^\s*\d+\.\s+(.+?)\s*\n\s+URL:\s*(https?://\S+)"
)
_ERROR_PREFIXES = (
    "error",
    "failed",
    "blocked",
    "[blocked]",
    "permission denied",
    "not found",
    "usage:",
    "invalid",
    "refused",
    "exit code",
    "command timed out",
    "web search failed",
    "ref search failed",
)
_ARTIFACT_RE = re.compile(
    r"(?im)(?:file written|report|artifact|saved to|output):\s*(.+)$"
)


def _clean_url(url: str) -> str:
    return url.rstrip(".,;:)]}\"'")


def _domain(url: str) -> str:
    try:
        return urlsplit(url).netloc.lower()
    except Exception:
        return ""


@dataclass
class ToolResult:
    tool: str
    text: str
    ok: bool = True
    error: str = ""
    sources: list[dict[str, str]] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    chars: int = 0
    input_preview: str = ""

    @classmethod
    def from_text(
        cls, tool: str, text: Any, tool_input: str = ""
    ) -> "ToolResult":
        body = str(text or "")
        low = body.strip().lower()
        error = ""
        if low.startswith(_ERROR_PREFIXES):
            error = body.strip().splitlines()[0][:300]
        from grid_core.audit import redact_text

        sources = _extract_sources(body)
        artifacts = _extract_artifacts(body)
        return cls(
            tool=str(tool or ""),
            text=body,
            ok=not bool(error),
            error=error,
            sources=sources,
            artifacts=artifacts,
            chars=len(body),
            input_preview=redact_text(tool_input, limit=200),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "ok": self.ok,
            "error": self.error,
            "chars": self.chars,
            "sources": self.sources,
            "artifacts": self.artifacts,
            "input_preview": self.input_preview,
        }


def _extract_sources(text: str) -> list[dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for match in _SEARCH_ROW_RE.finditer(text):
        title, url = match.group(1).strip(), _clean_url(match.group(2))
        found.setdefault(
            url,
            {"title": title[:200], "url": url, "domain": _domain(url)},
        )
    for match in _URL_RE.finditer(text):
        url = _clean_url(match.group(0))
        found.setdefault(
            url,
            {"title": "", "url": url, "domain": _domain(url)},
        )
        if len(found) >= 20:
            break
    return list(found.values())


def _extract_artifacts(text: str) -> list[str]:
    artifacts: list[str] = []
    for match in _ARTIFACT_RE.finditer(text):
        candidate = match.group(1).strip().strip("\"'")
        if not candidate:
            continue
        try:
            path = Path(os.path.expanduser(candidate))
            if path.is_file():
                resolved = str(path.resolve())
                if resolved not in artifacts:
                    artifacts.append(resolved)
        except OSError:
            continue
    return artifacts[:10]
