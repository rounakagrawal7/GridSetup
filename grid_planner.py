"""Deterministic intent routing for GRID's one-shot tool auto-detection.

The planner owns the safety-critical shortcuts that used to live as scattered
regular expressions inside ``grid_agent.py``: file-location questions, explicit
app launches, vague search follow-ups and natural-language OSINT requests.
It returns ``None`` when it is not confident, so the larger phrase table can
still handle specialised tools.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class Route:
    tool: str
    tool_input: str
    reason: str


_APP_RE = re.compile(
    r"^(?:open|launch|start)\s+(?:the\s+)?"
    r"((?:app|application|program|browser|file explorer|explorer|notepad|"
    r"calculator|calc|terminal|cmd|powershell|settings|control panel|"
    r"chrome|firefox|edge|code|vscode|spotify|word|excel)\b.*)$",
    re.IGNORECASE,
)
_FILE_INTENT_RE = re.compile(
    r"\b(?:where(?:'s| is)|location of|path (?:of|to)|locate|find)\b"
    r"|\b(?:file|folder|directory)\s+(?:location|path)\b",
    re.IGNORECASE,
)
_FILE_WORD_RE = re.compile(
    r"\b(?:file|folder|directory)\b", re.IGNORECASE
)
_FILENAME_RE = re.compile(
    r"([A-Za-z0-9_.()\-]+\.[A-Za-z0-9]{1,12})\b"
)
_VAGUE_SEARCH_RE = re.compile(
    r"\b(?:search|look up|find out)\s+"
    r"(?:again|more|deeper|further|online|it|this|that)\b"
    r"|\b(?:search|look up|find out)\b[^\n?]*"
    r"\b(?:this|that|same)\s+topic\b",
    re.IGNORECASE,
)
_OSINT_NATURAL_RE = re.compile(
    r"^\s*osint\s+(.+)$", re.IGNORECASE
)
_OSINT_TARGET_RE = re.compile(
    r"^\s*(?:camera|flight|dork|search|youtube|https?://)\b",
    re.IGNORECASE,
)


class Planner:
    def __init__(self, memory: Any = None):
        self.memory = memory

    @staticmethod
    def clean_search_context(text: str) -> str:
        cleaned = str(text or "").strip()
        cleaned = re.sub(
            r"^(?:hey|hi|ok|okay|please|can you|could you|would you|will you)\s+",
            "",
            cleaned,
            flags=re.I,
        )
        cleaned = re.sub(
            r"^(?:what have you searched so far about|"
            r"what did you search about|what have you found about|"
            r"what do you know about|give me (?:the )?news about|"
            r"latest news about|news about|tell me about|search about|"
            r"search for|search|look up|look for|find)\s+",
            "",
            cleaned,
            flags=re.I,
        )
        cleaned = re.sub(
            r"\b(?:please|for me|so far|again|more|deeper|further|online|now)\b",
            "",
            cleaned,
            flags=re.I,
        )
        cleaned = re.sub(
            r"^(?:about|for|on|into)\s+", "", cleaned, flags=re.I
        )
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ?.!,")
        question = re.search(
            r"\b(?:how long|when|what|where|why|which)\b", cleaned, re.I
        )
        if question:
            prefix = cleaned[: question.start()].strip(" ,.;:-")
            if len(prefix.split()) >= 2:
                cleaned = prefix
        return cleaned

    def context_query(self) -> str:
        history = getattr(self.memory, "history", None) or []
        recent = [
            str(item.get("content") or "")
            for item in history[-16:]
            if item.get("role") == "user"
        ]
        for message in reversed(recent):
            if re.search(r"\b(?:this|that|same)\s+topic\b", message, re.I):
                continue
            cleaned = self.clean_search_context(message)
            words = cleaned.split()
            if len(words) < 4:
                continue
            if re.search(
                r"\b(?:when|start|timeline|date|news|latest|update|status|"
                r"release|price|construction|project|schedule|completed?)\b",
                cleaned,
                re.I,
            ):
                return cleaned
        for message in reversed(recent):
            cleaned = self.clean_search_context(message)
            if len(cleaned.split()) >= 3:
                return cleaned
        return ""

    def route(self, user_input: str) -> Optional[Route]:
        text = str(user_input or "").strip()
        if not text:
            return None
        low = text.lower()

        # File-location questions must never fall through to shell/radio rules.
        if _FILE_INTENT_RE.search(low):
            if _FILE_WORD_RE.search(low) or _FILENAME_RE.search(text):
                named = _FILENAME_RE.search(text)
                if named:
                    return Route(
                        "file_search",
                        named.group(1),
                        "file location with a filename",
                    )
                return Route(
                    "get_cwd", "", "file-location question without a filename"
                )

        app = _APP_RE.match(text)
        if app:
            return Route(
                "run_command", f"start {app.group(1)}", "explicit app launch"
            )

        if _VAGUE_SEARCH_RE.search(low):
            cleaned = self.clean_search_context(text)
            if (
                len(cleaned.split()) >= 3
                and not re.search(
                    r"\b(?:this|that|same)\s+topic\b", cleaned, re.I
                )
            ):
                return Route(
                    "web_search", cleaned, "explicit follow-up search"
                )
            query = self.context_query()
            if query:
                return Route(
                    "web_search", query, "resolved follow-up from history"
                )
            return Route("", "", "vague search without context")

        osint = _OSINT_NATURAL_RE.match(text)
        if osint:
            target = osint.group(1).strip()
            if not _OSINT_TARGET_RE.match(target):
                natural = re.search(
                    r"\b(?:news|project|construction|when|where|how|why|"
                    r"latest|update|timeline|about|airport|government|"
                    r"today|current|status)\b",
                    target,
                    re.I,
                )
                if natural:
                    cleaned = self.clean_search_context(target)
                    return Route(
                        "web_search",
                        cleaned or target,
                        "natural-language osint request",
                    )

        return None
