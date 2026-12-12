"""Append-only local audit log for GRID tool calls.

The log is JSONL under ``logs/audit.jsonl`` by default and never leaves the
machine. Inputs and outputs are truncated and common secret shapes are
redacted before they are written.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|token|secret|password|passwd)\s*[:=]\s*\S+"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
)


def _redact(value: Any, limit: int = 300) -> str:
    text = str(value or "")
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    return text[:limit]


class AuditLog:
    def __init__(self, path: Optional[str] = None):
        self.path = Path(
            path
            or os.environ.get("GRID_AUDIT_LOG")
            or "logs/audit.jsonl"
        )
        self.enabled = os.environ.get("GRID_AUDIT", "").lower() not in {
            "0",
            "false",
            "off",
        }

    def record(
        self,
        tool: str,
        tool_input: Any,
        result: Any,
        risk: str = "",
        duration_ms: int = 0,
        source: str = "local",
        ok: bool = True,
    ) -> None:
        if not self.enabled:
            return
        entry = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "tool": str(tool or ""),
            "risk": str(risk or ""),
            "source": str(source or "local"),
            "duration_ms": int(duration_ms or 0),
            "ok": bool(ok),
            "input": _redact(tool_input),
            "result": _redact(result),
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass


_DEFAULT: Optional[AuditLog] = None


def default_audit() -> AuditLog:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = AuditLog()
    return _DEFAULT
