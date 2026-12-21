"""TUI color palette and markup helpers."""

from __future__ import annotations

from typing import Any

from rich.text import Text

M = "#3FB950"

M_BRIGHT = "#7EE787"

M_DIM = "#8B949E"

M_MUTED = "#6E7681"

M_BG = "#0D1117"

M_PANEL = "#161B22"

M_SURFACE = "#1C2128"

M_BORDER = "#30363D"

M_TEXT = "#E6EDF3"

M_ERROR = "#F85149"

M_WARN = "#D29922"

M_BLUE = "#58A6FF"

M_PURPLE = "#BC8CFF"

M_CYAN = "#39C5CF"

STATUS_COLORS = {
    "idle": M_MUTED,
    "thinking": M_BLUE,
    "proposed": M_WARN,
    "changes_requested": M_WARN,
    "verified": M_CYAN,
    "adopted": M_BRIGHT,
    "approved": M_BRIGHT,
    "rejected": M_ERROR,
    "failed": M_ERROR,
}

def _status_color(status: str) -> str:
    return STATUS_COLORS.get(str(status or "").lower(), M_MUTED)

def _plain_markup(value: Any) -> str:
    try:
        return Text.from_markup(str(value)).plain
    except Exception:
        return str(value)
