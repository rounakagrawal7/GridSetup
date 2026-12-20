#!/usr/bin/env python3
"""GRID terminal UI (Phase 1).

A Textual front-end over the existing GRID runtime. It deliberately imports
`grid_agent` instead of duplicating the backend, tools, memory or permissions.
The classic terminal remains available with `python grid_agent.py`.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import argparse
import atexit
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from grid_permissions import RISK_LABELS, classify_tool

try:
    from rich.console import Console
    from rich.markup import escape
    from rich.panel import Panel
    from rich.text import Text
    from textual import work
    from textual.app import App, ComposeResult
    from textual.binding import Binding
    from textual.containers import Horizontal, Vertical, VerticalScroll
    from textual.screen import ModalScreen
    from textual.suggester import Suggester
    from textual.widgets import (
        Button,
        Footer,
        Input,
        OptionList,
        RichLog,
        Static,
        TabbedContent,
        TabPane,
    )
    from textual.widgets.option_list import Option
except ImportError as exc:
    print(
        "The GRID TUI needs Textual. Install it with:\n"
        "  .\\.venv\\Scripts\\python.exe -m pip install 'textual>=8.0'",
        file=sys.stderr,
    )
    raise SystemExit(1) from exc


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

_PROVIDER_FALLBACK = [    {
        "id": "ollama",
        "name": "Ollama",
        "description": "Local models on this machine",
        "default_url": "http://localhost:11434",
        "needs_key": False,
    },
    {
        "id": "lm_studio",
        "name": "LM Studio",
        "description": "Local OpenAI-compatible server",
        "default_url": "http://localhost:1234/v1",
        "needs_key": False,
    },
    {
        "id": "magnitude",
        "name": "Magnitude",
        "description": "Optional local server (run `magnitude serve`)",
        "default_url": "http://127.0.0.1:10100/inference/v1",
        "needs_key": False,
        "key_optional": True,
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "description": "Cloud models via openrouter.ai",
        "default_url": "https://openrouter.ai/api/v1",
        "needs_key": True,
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "description": "OpenAI or OpenAI-compatible API",
        "default_url": "https://api.openai.com/v1",
        "needs_key": True,
    },
    {
        "id": "gemini",
        "name": "Gemini",
        "description": "Google Gemini via OpenAI-compatible API",
        "default_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "needs_key": True,
    },
    {
        "id": "groq",
        "name": "Groq",
        "description": "Fast cloud inference via Groq",
        "default_url": "https://api.groq.com/openai/v1",
        "needs_key": True,
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "description": "DeepSeek cloud models",
        "default_url": "https://api.deepseek.com/v1",
        "needs_key": True,
    },
    {
        "id": "xai",
        "name": "xAI",
        "description": "Grok models via xAI",
        "default_url": "https://api.x.ai/v1",
        "needs_key": True,
    },
    {
        "id": "mistral",
        "name": "Mistral",
        "description": "Mistral cloud models",
        "default_url": "https://api.mistral.ai/v1",
        "needs_key": True,
    },
]


def provider_definitions() -> list[dict]:
    try:
        from grid_api import PROVIDERS

        return [dict(row) for row in PROVIDERS]
    except Exception:
        return [dict(row) for row in _PROVIDER_FALLBACK]


TUI_COMMANDS = {
    "/help": "Show commands and keys",
    "/status": "Model, backend, tools, turns, queue",
    "/chat": "Go to the Chat tab",
    "/life": "Life tab; start, stop, pause, resume or tick",
    "/dna": "DNA tab; new or refresh",
    "/tools": "Go to the Tools tab",
    "/palette": "Open the command palette",
    "/provider": "Change provider",
    "/model": "List or switch models",
    "/copy": "Copy the last response or your prompt",
    "/attach": "Attach a text or image file to the next message",
    "/cwd": "Show the working directory",
    "/cd": "Change the working directory",
    "/host": "Start, stop or inspect the local API server",
    "/apikey": "Configure optional API keys",
    "/new": "Start a new host thread",
    "/threads": "List host threads",
    "/thread": "Resume a host thread",
    "/cancel": "Cancel the current run",
    "/clear": "Clear chat, activity and session memory",
    "/save": "Save memory now",
    "/quit": "Exit GRID",
    "/exit": "Exit GRID",
}

HOST_ONLY_COMMANDS = {
    "/memory": "Layered memory",
    "/security": "Security preset and network rules",
    "/schedule": "Scheduled prompts and delivery",
    "/gateway": "Messaging channel status and test sends",
    "/subagents": "Isolated subagents: status, roles, history, run",
    "/browser": "Browser automation: open, text, click, fill, screenshot",
    "/voice": "Voice/TTS: status, voices, speak, save, stop, auto",
    "/persona": "GRID identity",
    "/jobs": "Dynamic skills",
    "/social": "Moltbook social",
    "/rea": "Authorized reverse engineering",
    "/ref": "Read or search offloaded tool results",
    "/plan": "Toggle planner mode",
    "/compact": "Compact conversation history into a checkpoint",
    "/prompt": "Show prompt size and tool-surface stats",
    "/comms": "Communication channels",
    "/ctf": "Local CTF sandbox",
    "/game": "Game worlds",
    "/video": "Local video editor",
    "/last30days": "Recent social/web research",
    "/cli_harness": "CLI-Anything app harnesses",
    "/machines": "Named remote execution machines",
    "/catalog": "Plugin/skill catalog and importer",
    "/ops": "Ops hygiene: audit, storage, prune, diagnostics",
    "/gcal": "Google Calendar",
    "/gsheet": "Google Sheets",
    "/pb": "PocketBase",
    "/export": "Export the conversation",
    "/pair": "Pairing information",
}

TUI_SUBCOMMANDS = {
    "/life": [
        ("start", "Start the autopilot"),
        ("stop", "Stop the autopilot"),
        ("pause", "Pause autonomous work"),
        ("resume", "Resume autonomous work"),
        ("tick", "Run one heartbeat"),
    ],
    "/dna": [
        ("new", "Create a DNA room"),
        ("refresh", "Reload rooms and proposals"),
    ],
    "/provider": [
        ("ollama", "Local models on this machine"),
        ("lm_studio", "Local OpenAI-compatible server"),
        ("magnitude", "Optional local server (run `magnitude serve`)"),
        ("openrouter", "Cloud models via openrouter.ai"),
        ("openai", "OpenAI or OpenAI-compatible API"),
    ],
    "/copy": [("prompt", "Copy your last question")],
}

STATIC_SUBCOMMANDS = {
    "/memory": [
        ("status", "Memory status"),
        ("list", "Stored memory with provenance"),
        ("search", "Hybrid keyword + semantic search"),
        ("history", "Search past conversation turns"),
        ("sessions", "List indexed conversation sessions"),
        ("summarize-session", "Summarize and index a session"),
        ("profile", "Show the user profile"),
        ("usermodel", "Show the inferred user model"),
        ("add", "Save a durable fact to the profile"),
        ("forget", "Forget matching profile facts"),
        ("forget-item", "Forget a memory item with a tombstone"),
        ("edit", "Edit an atom and mark it edited"),
        ("tombstones", "Show recent deletion tombstones"),
        ("nudges", "List pending memory nudges"),
        ("nudge", "Accept or dismiss a nudge"),
        ("consolidate", "Merge duplicate atoms and scenarios"),
        ("context", "Show context token breakdown"),
        ("build-profile", "Mine previous chats for user facts"),
        ("clear-profile", "Clear the user profile"),
        ("clear", "Clear layered technical memory"),
    ],
    "/security": [
        ("status", "Show network and sandbox policy"),
        ("safe", "Allowlist network + Docker shell when available"),
        ("trusted_local", "Open network + host shell override"),
        ("doctor", "Security audit; add --fix for safe fixes"),
        ("storage", "Show storage usage vs budgets"),
        ("prune", "Archive+remove oldest files over budgets"),
        ("diagnostics", "Create a redacted diagnostics bundle"),
        ("allow", "Allow a host pattern"),
        ("deny", "Deny a host pattern"),
        ("remove", "Remove a host rule"),
    ],
    "/subagents": [
        ("status", "Show limits and run counts"),
        ("roles", "List subagent roles and tools"),
        ("history", "Recent subagent runs"),
        ("run", "Run a subagent: <role> | <task>"),
    ],
    "/browser": [
        ("status", "Check Playwright, browser and session state"),
        ("install", "Show browser automation install instructions"),
        ("open", "Open a URL"),
        ("newtab", "Open a new tab"),
        ("tabs", "List open tabs"),
        ("tab", "Switch to a tab number"),
        ("closetab", "Close a tab"),
        ("close", "Close the browser session"),
        ("back", "Go back in history"),
        ("forward", "Go forward in history"),
        ("reload", "Reload the current page"),
        ("info", "Show URL, title and tab count"),
        ("text", "Extract visible text"),
        ("html", "Extract HTML"),
        ("links", "List links"),
        ("click", "Click an element"),
        ("fill", "Fill an input: <selector> | <value>"),
        ("select", "Select an option: <selector> | <value>"),
        ("press", "Press a key"),
        ("wait", "Wait milliseconds or visible selector"),
        ("screenshot", "Capture a screenshot"),
        ("pdf", "Save the page as PDF"),
    ],
    "/voice": [
        ("status", "Show TTS engine, voice and playback state"),
        ("voices", "List installed local voices with gender"),
        ("speak", "Speak text on the host speakers"),
        ("save", "Save speech audio: [path] | <text>"),
        ("stop", "Stop current speech playback"),
        ("auto", "Speak chat replies automatically: on|off"),
        ("gender", "Select voice gender: male|female|any"),
        ("set", "Choose a specific installed voice"),
        ("help", "Show voice commands"),
    ],
    "/persona": [("set", "Set identity"), ("clear", "Clear identity")],
    "/export": [("json", "Export JSON"), ("txt", "Export text"), ("html", "Export HTML")],
    "/jobs": [
        ("list", "List skills"),
        ("new", "Create a skill"),
        ("show", "Show a skill"),
        ("edit", "Edit a skill"),
        ("toggle", "Enable or disable"),
        ("delete", "Delete a skill"),
    ],
    "/rea": [
        ("status", "Reverse-engineering status"),
        ("list", "List reports"),
        ("authorize", "Authorize a target"),
        ("revoke", "Revoke authorization"),
        ("help", "Reference"),
    ],
    "/pb": [
        ("start", "Start PocketBase"),
        ("stop", "Stop PocketBase"),
        ("install", "Install PocketBase"),
        ("sync", "Sync data"),
    ],
}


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


class TuiConsole:
    """A Rich-compatible console that writes into the TUI activity pane."""

    encoding = "utf-8"
    is_tui = True

    def __init__(self, app: "GridTuiApp"):
        self.app = app

    def print(self, *args, **kwargs) -> None:
        buffer = io.StringIO()
        console = Console(
            file=buffer,
            width=120,
            force_terminal=False,
            color_system=None,
            legacy_windows=False,
        )
        try:
            console.print(*args, **kwargs)
        except Exception:
            buffer.write(" ".join(_plain_markup(arg) for arg in args) + "\n")
        text = buffer.getvalue().strip()
        if text:
            self.app.post_activity(text)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


class TuiStepLog(list):
    """List-compatible step log that mirrors tool activity into the TUI."""

    def __init__(self, app: "GridTuiApp"):
        super().__init__()
        self.app = app

    def append(self, item) -> None:
        super().append(item)
        text = _plain_markup(item).strip()
        if text:
            self.app.post_activity(text, reveal=True)


class TuiLifeConsole:
    """Render Life autopilot output into the Life feed instead of stdout."""
    encoding = "utf-8"

    def __init__(self, app: "GridTuiApp"):
        self.app = app

    @staticmethod
    def _plain(value: Any) -> str:
        if isinstance(value, Panel):
            title = value.title
            body = value.renderable
            title_text = (
                TuiLifeConsole._plain(title) if title is not None else ""
            )
            body_text = TuiLifeConsole._plain(body)
            return (title_text + "\n" if title_text else "") + body_text
        if isinstance(value, Text):
            return value.plain
        try:
            return Text.from_markup(str(value)).plain
        except Exception:
            return str(value)

    def print(self, *args, **kwargs) -> None:
        for arg in args:
            text = self._plain(arg)
            for line in text.splitlines():
                clean = " ".join(line.split()).strip()
                if clean:
                    self.app.post_life(clean)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


class ApprovalScreen(ModalScreen[str]):
    """One-shot approval modal for a tool call."""

    BINDINGS = [
        ("escape", "deny", "Deny"),
        ("a", "allow", "Allow once"),
        ("A", "always", "Always"),
        ("d", "deny", "Deny"),
    ]

    def __init__(
        self,
        tool_name: str,
        tool_input: str,
        risk: str,
        allow_always: bool = True,
    ):
        super().__init__()
        self.tool_name = tool_name
        self.tool_input = tool_input
        self.risk = risk
        self.allow_always = allow_always

    def compose(self) -> ComposeResult:
        with Vertical(id="approval-dialog"):
            yield Static("GRID needs approval", id="approval-title", markup=False)
            yield Static(
                f"Tool:  {self.tool_name}\n"
                f"Risk:  {self.risk}\n\n"
                f"Input:\n{self.tool_input[:1200]}",
                id="approval-body",
                markup=False,
            )
            with Horizontal(id="approval-actions"):
                yield Button("Allow once", id="allow", variant="success")
                if self.allow_always:
                    yield Button("Always", id="always", variant="primary")
                yield Button("Deny", id="deny", variant="error")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "allow":
            self.dismiss("y")
        elif event.button.id == "always":
            self.dismiss("a")
        else:
            self.dismiss("n")

    def action_allow(self) -> None:
        self.dismiss("y")

    def action_always(self) -> None:
        self.dismiss("a")

    def action_deny(self) -> None:
        self.dismiss("n")


class PromptScreen(ModalScreen[Optional[str]]):
    """Single-line text prompt used by DNA and Tools actions."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(
        self,
        title: str,
        placeholder: str = "",
        default: str = "",
        password: bool = False,
    ):
        super().__init__()
        self.title_text = title
        self.placeholder = placeholder
        self.default = default
        self.password = password

    def compose(self) -> ComposeResult:
        with Vertical(id="prompt-dialog"):
            yield Static(self.title_text, id="prompt-title", markup=False)
            yield Input(
                value=self.default,
                placeholder=self.placeholder,
                password=self.password,
                id="prompt-input",
            )
            yield Static(
                "Enter to confirm · Esc to cancel",
                id="prompt-hint",
                markup=False,
            )

    def on_mount(self) -> None:
        field = self.query_one("#prompt-input", Input)
        field.focus()
        field.cursor_position = len(field.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        value = event.value.strip()
        self.dismiss(value or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class GapScreen(ModalScreen[dict]):
    """Structured capability-gap form for DNA rooms."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(id="gap-dialog"):
            yield Static(
                "Post a capability gap to the DNA room",
                id="gap-title",
                markup=False,
            )
            yield Input(placeholder="Task the agent was attempting", id="gap-task")
            yield Input(placeholder="Expected behavior", id="gap-expected")
            yield Input(placeholder="Actual behavior", id="gap-actual")
            yield Input(
                placeholder="Suggested help or missing capability",
                id="gap-help",
            )
            yield Input(placeholder="Related tool (optional)", id="gap-tool")
            with Horizontal(id="gap-actions"):
                yield Button("Post gap", id="gap-submit", variant="primary")
                yield Button("Cancel", id="gap-cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "gap-submit":
            self.dismiss(None)
            return
        task = self.query_one("#gap-task", Input).value.strip()
        expected = self.query_one("#gap-expected", Input).value.strip()
        actual = self.query_one("#gap-actual", Input).value.strip()
        help_text = self.query_one("#gap-help", Input).value.strip()
        tool = self.query_one("#gap-tool", Input).value.strip()
        if not (task and expected and actual):
            self.notify("Task, expected and actual are required")
            return
        self.dismiss(
            {
                "task": task,
                "expected": expected,
                "actual": actual,
                "suggested_help": help_text,
                "tool_name": tool,
            }
        )

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmScreen(ModalScreen[bool]):
    """Small yes/no modal for destructive or irreversible actions."""

    BINDINGS = [
        ("escape", "no", "No"),
        ("n", "no", "No"),
        ("y", "yes", "Yes"),
    ]

    def __init__(self, message: str, danger: bool = False):
        super().__init__()
        self.message = message
        self.danger = danger

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-dialog"):
            yield Static("Confirm", id="confirm-title", markup=False)
            yield Static(self.message, id="confirm-body", markup=False)
            with Horizontal(id="confirm-actions"):
                yield Button(
                    "Yes",
                    id="confirm-yes",
                    variant="error" if self.danger else "success",
                )
                yield Button("No", id="confirm-no", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-yes")

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class GridPalette(ModalScreen[str]):
    """OpenCode-style Ctrl+P palette with live filtering."""

    BINDINGS = [("escape", "close", "Close")]

    def __init__(
        self,
        commands: list[tuple[str, str, str]],
        title: str = "Command palette",
        hint: str = "↑↓ move · Enter run · Esc close",
    ):
        super().__init__()
        self.commands = commands
        self.title_text = title
        self.hint_text = hint

    def compose(self) -> ComposeResult:
        with Vertical(id="palette-dialog"):
            yield Static(self.title_text, id="palette-title", markup=False)
            yield Input(placeholder="Type to filter…", id="palette-input")
            yield OptionList(id="palette-options", markup=True)
            yield Static(self.hint_text, id="palette-hint", markup=False)

    def on_mount(self) -> None:
        self.query_one("#palette-input", Input).focus()
        self._rebuild("")

    def _matches(self, query: str) -> list[tuple[str, str, str]]:
        query = query.strip().lower()
        if not query:
            return self.commands
        found = []
        for action, label, keywords in self.commands:
            haystack = f"{action} {label} {keywords}".lower()
            if query in haystack:
                found.append((action, label, keywords))
        return found

    def _rebuild(self, query: str) -> None:
        options = self.query_one("#palette-options", OptionList)
        options.clear_options()
        matches = self._matches(query)
        for action, label, _keywords in matches:
            options.add_option(
                Option(f"{escape(label)}  [dim]{escape(action)}[/]", id=action)
            )
        if matches:
            options.highlighted = 0
        self.query_one("#palette-hint", Static).update(
            f"{len(matches)} match(es) · {self.hint_text}"
        )

    def on_input_changed(self, event: Input.Changed) -> None:
        self._rebuild(event.value)

    def _choose(self) -> None:
        options = self.query_one("#palette-options", OptionList)
        option = options.highlighted_option
        if option is None and options.option_count:
            option = options.get_option_at_index(0)
        if option is not None:
            self.dismiss(option.id)

    def on_key(self, event) -> None:
        options = self.query_one("#palette-options", OptionList)
        if event.key == "down":
            options.action_cursor_down()
            event.stop()
        elif event.key == "up":
            options.action_cursor_up()
            event.stop()
        elif event.key == "enter":
            self._choose()
            event.stop()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    def action_close(self) -> None:
        self.dismiss(None)


class SlashSuggester(Suggester):
    """Inline completion for slash commands and their subcommands."""

    def __init__(self, app: "GridTuiApp"):
        super().__init__(case_sensitive=False)
        self.app = app

    async def get_suggestion(self, value: str) -> Optional[str]:
        options = self.app.completion_options(value)
        if not options:
            return None
        full = options[0][0]
        if full.startswith(value) and len(full) > len(value):
            return full
        return None


class CommandInput(Input):
    """Input that accepts an inline suggestion with Tab as well as Right."""

    BINDINGS = [
        *Input.BINDINGS,
        Binding("tab", "complete", "Complete", show=False),
    ]

    def action_complete(self) -> None:
        if getattr(self, "_suggestion", ""):
            self.action_cursor_right()


class TextViewerScreen(ModalScreen[None]):
    """Read-only scrollable viewer for diffs and long text."""

    BINDINGS = [("escape", "close", "Close")]

    def __init__(self, title: str, text: str):
        super().__init__()
        self.title_text = title
        self.text = text

    def compose(self) -> ComposeResult:
        with Vertical(id="viewer-dialog"):
            yield Static(self.title_text, id="viewer-title", markup=False)
            yield RichLog(id="viewer-log", wrap=True, markup=False)
            with Horizontal(id="viewer-actions"):
                yield Button("Close", id="viewer-close", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#viewer-log", RichLog).write(Text(self.text))
        self.query_one("#viewer-log", RichLog).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "viewer-close":
            self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class LifePane(Vertical):
    """Life controls, live feed, status, goals and diary."""

    def __init__(self):
        super().__init__()
        self._events: list[str] = []

    def compose(self) -> ComposeResult:
        with Horizontal(id="life-controls"):
            yield Button("Start", id="life-start", variant="success")
            yield Button("Pause", id="life-pause", variant="primary")
            yield Button("Stop", id="life-stop", variant="error")
            yield Button("Wake once", id="life-tick", variant="primary")
            yield Button("Refresh", id="life-refresh")
        yield Static("Life is starting…", id="life-summary", markup=False)
        with TabbedContent(initial="life-feed-tab", id="life-tabs"):
            with TabPane("Feed", id="life-feed-tab"):
                with VerticalScroll(id="life-feed-scroll"):
                    yield Static("", id="life-feed", markup=False)
            with TabPane("Status", id="life-status-tab"):
                with VerticalScroll(id="life-status-scroll"):
                    yield Static("", id="life-status", markup=False)
            with TabPane("Goals", id="life-goals-tab"):
                with VerticalScroll(id="life-goals-scroll"):
                    yield Static("", id="life-goals", markup=False)
            with TabPane("Diary", id="life-diary-tab"):
                with VerticalScroll(id="life-diary-scroll"):
                    yield Static("", id="life-diary", markup=False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        app = self.app
        actions = {
            "life-start": app.start_life,
            "life-pause": app.toggle_life_pause,
            "life-stop": app.stop_life,
            "life-tick": app.tick_life_once,
            "life-refresh": app.refresh_life_view,
        }
        action = actions.get(event.button.id or "")
        if action is not None:
            action()

    def set_running(
        self,
        running: bool,
        paused: bool,
        stopping: bool = False,
        allow_tick: bool = True,
    ) -> None:
        start = self.query_one("#life-start", Button)
        pause = self.query_one("#life-pause", Button)
        stop = self.query_one("#life-stop", Button)
        tick = self.query_one("#life-tick", Button)
        start.disabled = running
        pause.disabled = not running
        stop.disabled = not running or stopping
        tick.disabled = running or not allow_tick
        pause.label = "Resume" if paused else "Pause"

    def set_summary(self, text: str) -> None:
        self.query_one("#life-summary", Static).update(text)

    def set_section(self, section: str, text: str) -> None:
        try:
            widget = self.query_one(f"#life-{section}", Static)
            rendered = Text()
            for line in str(text or "").splitlines():
                if line.startswith("GRID Life"):
                    rendered.append(line + "\n", style=f"bold {M_BRIGHT}")
                else:
                    rendered.append(line + "\n", style=M_TEXT)
            widget.update(rendered)
        except Exception as exc:
            note_swallowed(exc)

    def _render_events(self) -> None:
        rendered = Text()
        for event in self._events:
            low = event.lower()
            if "error" in low or "failed" in low:
                color = M_ERROR
            elif "stop" in low or "pause" in low or "rest" in low:
                color = M_WARN
            elif "tool" in low or "step" in low or "result" in low:
                color = M_BLUE
            elif "start" in low or "ready" in low or "complete" in low:
                color = M_BRIGHT
            else:
                color = M_TEXT
            rendered.append(event + "\n", style=color)
        try:
            self.query_one("#life-feed", Static).update(rendered)
        except Exception as exc:
            note_swallowed(exc)

    def add_event(self, text: str) -> None:
        try:
            self._events.append(text)
            self._render_events()
        except Exception as exc:
            note_swallowed(exc)

    def clear_events(self) -> None:
        self._events.clear()
        try:
            self.query_one("#life-feed", Static).update("")
        except Exception as exc:
            note_swallowed(exc)

    def set_events(self, events: list[str]) -> None:
        self._events = [str(item) for item in events][-250:]
        self._render_events()


class DnaPane(Vertical):
    """DNA rooms, transcripts and Level 2 proposals."""

    def compose(self) -> ComposeResult:
        with Horizontal(id="dna-controls"):
            yield Button("Refresh", id="dna-refresh")
            yield Button("New room", id="dna-new", variant="primary")
            yield Button("Archive room", id="dna-archive", variant="warning")
        with Horizontal(id="dna-body"):
            with Vertical(id="dna-rooms-col"):
                yield Static("Rooms", classes="pane-label", markup=False)
                yield OptionList(id="dna-rooms")
            with Vertical(id="dna-detail-col"):
                yield Static("", id="dna-room-title", markup=False)
                with TabbedContent(initial="dna-transcript-tab", id="dna-tabs"):
                    with TabPane("Transcript", id="dna-transcript-tab"):
                        yield RichLog(
                            id="dna-transcript", wrap=True, markup=True
                        )
                    with TabPane("Proposals", id="dna-proposals-tab"):
                        yield Static(
                            "", id="dna-proposal-detail", markup=False
                        )
                        yield OptionList(id="dna-proposals")
                        with Horizontal(id="dna-proposal-actions"):
                            yield Button(
                                "View diff",
                                id="dna-diff",
                                variant="primary",
                            )
                            yield Button(
                                "Approve", id="dna-approve", variant="success"
                            )
                            yield Button(
                                "Reject", id="dna-reject", variant="error"
                            )
                            yield Button(
                                "Request changes",
                                id="dna-changes",
                                variant="warning",
                            )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        app = self.app
        actions = {
            "dna-refresh": app.refresh_dna_rooms,
            "dna-new": app.new_dna_room,
            "dna-archive": app.archive_dna_room,
            "dna-approve": lambda: app.decide_dna("approve"),
            "dna-reject": lambda: app.decide_dna("reject"),
            "dna-changes": lambda: app.decide_dna("changes"),
            "dna-diff": app.show_dna_diff,
        }
        action = actions.get(event.button.id or "")
        if action is not None:
            action()

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        option_id = event.option.id or ""
        if option_id.startswith("room:"):
            self.app.open_dna_room(option_id[len("room:"):])
        elif option_id.startswith("prop:"):
            self.app.select_dna_proposal(option_id[len("prop:"):])

    def set_rooms(self, options: list[tuple[str, str]], selected: str = "") -> None:
        try:
            room_list = self.query_one("#dna-rooms", OptionList)
            room_list.clear_options()
            for room_id, label in options:
                room_list.add_option(Option(label, id=f"room:{room_id}"))
            if selected:
                for index, (room_id, _label) in enumerate(options):
                    if room_id == selected:
                        room_list.highlighted = index
                        break
            self.query_one("#dna-archive", Button).disabled = not selected
        except Exception:
            return

    def set_proposals(
        self, options: list[tuple[str, str]], selected: str = ""
    ) -> None:
        try:
            proposal_list = self.query_one("#dna-proposals", OptionList)
            proposal_list.clear_options()
            for proposal_id, label in options:
                proposal_list.add_option(
                    Option(label, id=f"prop:{proposal_id}")
                )
            if selected:
                for index, (proposal_id, _label) in enumerate(options):
                    if proposal_id == selected:
                        proposal_list.highlighted = index
                        break
            elif options:
                proposal_list.highlighted = 0
        except Exception:
            return

    def set_room_title(self, text: str) -> None:
        try:
            self.query_one("#dna-room-title", Static).update(text)
        except Exception:
            return

    def set_transcript(self, text: Any) -> None:
        try:
            log = self.query_one("#dna-transcript", RichLog)
            log.clear()
            if isinstance(text, Text):
                log.write(text)
            elif text:
                log.write(Text(str(text)))
        except Exception:
            return

    def set_proposal_detail(self, text: str) -> None:
        try:
            self.query_one("#dna-proposal-detail", Static).update(text)
        except Exception:
            return

    def set_proposal_actions(self, enabled: bool) -> None:
        try:
            for button_id in ("dna-approve", "dna-reject", "dna-changes"):
                self.query_one(f"#{button_id}", Button).disabled = not enabled
        except Exception:
            return


class ToolsPane(Vertical):
    """Searchable registry browser with a detail pane and run action."""

    def __init__(self):
        super().__init__()
        self.read_only = False

    def compose(self) -> ComposeResult:
        yield Input(placeholder="Filter tools by name or description…", id="tool-filter")
        with Horizontal(id="tools-body"):
            yield OptionList(id="tool-list")
            yield RichLog(id="tool-detail", wrap=True, markup=True)
        with Horizontal(id="tools-actions"):
            yield Button("Run with input…", id="tool-run", variant="primary")
            yield Button("Refresh", id="tool-refresh")

    def on_mount(self) -> None:
        self.refresh_tools()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "tool-refresh":
            self.refresh_tools()
        elif event.button.id == "tool-run":
            self.run_selected()

    def on_input_changed(self, event: Input.Changed) -> None:
        self._populate(event.value)

    def on_option_list_option_highlighted(
        self, event: OptionList.OptionHighlighted
    ) -> None:
        self._show_detail(event.option.id or "")

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        self._show_detail(event.option.id or "")

    def refresh_tools(self) -> None:
        query = self.query_one("#tool-filter", Input).value
        self._populate(query)

    def _registry(self) -> dict:
        tools = getattr(self.app, "tools", None)
        return getattr(tools, "registry", {}) if tools is not None else {}

    def _populate(self, query: str) -> None:
        registry = self._registry()
        query = (query or "").strip().lower()
        names = sorted(registry)
        matches = []
        for name in names:
            desc = str(registry[name].get("desc") or "")
            if not query or query in name.lower() or query in desc.lower():
                matches.append((name, desc))
        option_list = self.query_one("#tool-list", OptionList)
        option_list.clear_options()
        for name, desc in matches:
            label = f"[bold]{escape(name)}[/]  [dim]{escape(desc[:70])}[/]"
            option_list.add_option(Option(label, id=f"tool:{name}"))
        if matches:
            option_list.highlighted = 0
            self._show_detail(f"tool:{matches[0][0]}")
        else:
            self._show_detail("")

    def _show_detail(self, option_id: str) -> None:
        name = option_id[len("tool:"):] if option_id.startswith("tool:") else ""
        entry = self._registry().get(name)
        log = self.query_one("#tool-detail", RichLog)
        log.clear()
        if not entry:
            log.write(Text("Select a tool to see its description."))
            return
        text = (
            f"{name}\n\n"
            f"{entry.get('desc') or '(no description)'}\n\n"
            f"Input: {entry.get('input_desc') or '(free text)'}"
        )
        log.write(Text(text))

    def selected_tool(self) -> str:
        option = self.query_one("#tool-list", OptionList).highlighted_option
        option_id = option.id if option is not None else ""
        return option_id[len("tool:"):] if option_id.startswith("tool:") else ""

    def run_selected(self) -> None:
        name = self.selected_tool()
        if not name:
            return
        entry = self._registry().get(name) or {}
        self.app.prompt_tool_run(name, str(entry.get("input_desc") or ""))

    def show_result(self, text: str) -> None:
        log = self.query_one("#tool-detail", RichLog)
        log.clear()
        log.write(Text(text[-8000:] if len(text) > 8000 else text))

    def set_read_only(self, read_only: bool) -> None:
        self.read_only = bool(read_only)
        try:
            self.query_one("#tool-run", Button).disabled = self.read_only
        except Exception as exc:
            note_swallowed(exc)


def _format_dna_messages(messages: list[dict], limit: int = 250) -> Text:
    out = Text()
    colors = {
        "user": M_BLUE,
        "grid": M_BRIGHT,
        "opencode": M_WARN,
        "system": M_MUTED,
    }
    for message in messages[-limit:]:
        stamp = str(message.get("timestamp") or "")[:19]
        sender = str(message.get("sender") or "?")
        kind = str(message.get("kind") or "?")
        out.append(f"[{stamp}] ", style=M_MUTED)
        out.append(
            f"{sender} / {kind}\n",
            style=f"bold {colors.get(sender, M_TEXT)}",
        )
        out.append(f"{message.get('content') or ''}\n\n", style=M_TEXT)
    return out


class HostBackend:
    """Backend metadata exposed by a remote GRID host."""

    def __init__(self, health: dict, model_info: dict):
        self.type = str(health.get("backend") or model_info.get("backend") or "host")
        self.model = str(health.get("model") or model_info.get("model") or "")
        self.base_url = ""
        self.last_usage = {"input": 0, "output": 0}


class HostTools:
    """Registry facade for /api/v1/tools; host mode is read-only."""

    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.registry = {
            str(row.get("name") or ""): {
                "desc": str(row.get("description") or ""),
                "input_desc": "",
                "enabled": bool(row.get("enabled", True)),
            }
            for row in rows
            if row.get("name")
        }

    def set_rows(self, rows: list[dict]) -> None:
        self.rows = rows
        self.registry = {
            str(row.get("name") or ""): {
                "desc": str(row.get("description") or ""),
                "input_desc": "",
                "enabled": bool(row.get("enabled", True)),
            }
            for row in rows
            if row.get("name")
        }


def match_model_name(requested: str, models: list[str]) -> tuple[Optional[str], list[str]]:
    requested = str(requested or "").strip()
    if not requested:
        return None, []
    exact = [model for model in models if model.lower() == requested.lower()]
    if len(exact) == 1:
        return exact[0], []
    partial = [model for model in models if requested.lower() in model.lower()]
    if len(partial) == 1:
        return partial[0], []
    return None, partial


class GridTuiApp(App):
    """A compact OpenCode-style terminal workspace with Chat, Life, DNA and Tools."""

    TITLE = "GRID"
    SUB_TITLE = "Local agent"
    ENABLE_COMMAND_PALETTE = False
    CSS = f"""
    Screen {{
        background: {M_BG};
        color: #E8F5E9;
    }}
    #status {{
        height: 1;
        background: {M_PANEL};
        color: {M_DIM};
        padding: 0 1;
    }}
    #workspace {{
        height: 1fr;
        layout: horizontal;
    }}
    #tabs {{
        width: 1fr;
        height: 1fr;
    }}
    #chat-pane {{
        width: 1fr;
        height: 1fr;
    }}
    Tabs {{
        background: {M_PANEL};
        color: {M_MUTED};
    }}
    Tab {{
        color: {M_MUTED};
        padding: 0 2;
    }}
    Tab.-active {{
        color: {M};
        text-style: bold;
    }}
    TabPane {{
        padding: 0;
        height: 1fr;
    }}
    #chat-main {{
        height: 1fr;
        layout: horizontal;
    }}
    #chat-pane {{
        width: 1fr;
        height: 1fr;
    }}
    #chat {{
        height: 1fr;
        border: round {M_BORDER};
        padding: 0 1;
        scrollbar-size: 1 1;
    }}
    #live-scroll {{
        display: none;
        height: auto;
        max-height: 20;
        border: round {M};
        background: {M_PANEL};
        overflow-y: auto;
        scrollbar-size: 1 1;
    }}
    #live {{
        height: auto;
        background: {M_PANEL};
        color: #E8F5E9;
        padding: 0 1;
    }}
    #activity {{
        width: 1fr;
        border: round {M_BORDER};
        padding: 0 1;
        scrollbar-size: 1 1;
    }}
    #composer {{
        height: 3;
        border: round {M_BORDER};
        background: {M_PANEL};
    }}
    Footer {{
        background: {M_PANEL};
        color: {M_MUTED};
    }}
    .pane-label {{
        height: 1;
        color: {M_DIM};
        text-style: bold;
        padding: 0 1;
    }}

    /* Life */
    #life-controls, #dna-controls, #tools-actions {{
        height: 3;
        padding: 0 1;
    }}
    #life-controls Button, #dna-controls Button, #tools-actions Button {{
        margin-right: 1;
        min-width: 12;
    }}
    #life-summary {{
        height: 2;
        padding: 0 1;
        color: {M_DIM};
        background: {M_PANEL};
    }}
    #life-tabs {{
        height: 1fr;
    }}
    #life-feed-scroll, #life-status-scroll, #life-goals-scroll, #life-diary-scroll {{
        height: 1fr;
        border: round {M_BORDER};
        padding: 0 1;
        scrollbar-size: 1 1;
    }}
    #life-feed, #life-status, #life-goals, #life-diary {{
        height: auto;
        color: #E8F5E9;
    }}

    /* DNA */
    #dna-body {{
        height: 1fr;
    }}
    #dna-rooms-col {{
        width: 40;
        height: 1fr;
        padding: 0 1;
    }}
    #dna-rooms {{
        height: 1fr;
        border: round {M_BORDER};
    }}
    #dna-detail-col {{
        width: 1fr;
        height: 1fr;
        padding: 0 1;
    }}
    #dna-room-title {{
        height: 2;
        color: {M_BRIGHT};
        text-style: bold;
    }}
    #dna-transcript {{
        height: 1fr;
        border: round {M_BORDER};
        padding: 0 1;
        scrollbar-size: 1 1;
    }}
    #dna-proposals-panel {{
        height: 11;
        padding: 0 1;
    }}
    #dna-proposal-detail {{
        height: 2;
        color: {M_DIM};
    }}
    #dna-proposal-row {{
        height: 7;
    }}
    #dna-proposals {{
        width: 1fr;
        height: 7;
        border: round {M_BORDER};
    }}
    #dna-proposal-actions {{
        width: 26;
        height: 7;
        padding-left: 1;
    }}
    #dna-proposal-actions Button {{
        width: 24;
        margin-bottom: 1;
    }}

    /* Tools */
    #tool-filter {{
        height: 3;
        margin: 0 1;
        border: round {M_BORDER};
        background: {M_PANEL};
    }}
    #tools-body {{
        height: 1fr;
        padding: 0 1;
    }}
    #tool-list {{
        width: 46;
        height: 1fr;
        border: round {M_BORDER};
    }}
    #tool-detail {{
        width: 1fr;
        height: 1fr;
        border: round {M_BORDER};
        padding: 0 1;
        scrollbar-size: 1 1;
    }}

    /* Modals */
    ApprovalScreen, PromptScreen, ConfirmScreen, GridPalette, TextViewerScreen, GapScreen {{
        align: center middle;
    }}
    #approval-dialog, #prompt-dialog, #confirm-dialog {{
        width: 78;
        height: auto;
        background: {M_PANEL};
        border: round {M_WARN};
        padding: 1 2;
    }}
    #approval-title, #prompt-title, #confirm-title {{
        color: {M_WARN};
        text-style: bold;
        height: 1;
    }}
    #approval-body, #confirm-body {{
        color: #E8F5E9;
        margin: 1 0;
    }}
    #approval-actions, #confirm-actions {{
        height: 3;
        align: right middle;
    }}
    #approval-actions Button, #confirm-actions Button {{
        margin-left: 1;
    }}
    #prompt-input {{
        margin: 1 0;
        border: round {M_BORDER};
        background: {M_BG};
    }}
    #prompt-hint, #palette-hint {{
        color: {M_MUTED};
        height: 1;
    }}
    #palette-dialog {{
        width: 88;
        height: auto;
        max-height: 28;
        background: {M_PANEL};
        border: round {M};
        padding: 1 2;
    }}
    #palette-title {{
        color: {M};
        text-style: bold;
        height: 1;
    }}
    #palette-input {{
        margin: 1 0;
        border: round {M_BORDER};
        background: {M_BG};
    }}
    #palette-options {{
        height: 16;
        border: round {M_BORDER};
    }}

    /* OpenCode-minimal redesign */
    Screen {{
        background: {M_BG};
        color: {M_TEXT};
    }}
    #status {{
        background: {M_PANEL};
        color: {M_MUTED};
        border: none;
    }}
    Tabs {{
        background: {M_BG};
        color: {M_MUTED};
        border-bottom: solid {M_BORDER};
    }}
    Tab {{
        color: {M_MUTED};
        padding: 0 2;
    }}
    Tab:hover {{
        color: {M_TEXT};
        background: {M_PANEL};
    }}
    Tab.-active {{
        color: {M_BRIGHT};
        background: {M_PANEL};
        text-style: bold;
    }}
    TabPane {{
        background: {M_BG};
    }}
    #chat-main {{
        background: {M_BG};
    }}
    #chat {{
        border: none;
        padding: 1 2;
        background: {M_BG};
    }}
    #live-scroll {{
        border: none;
        border-top: solid {M_BORDER};
        background: {M_PANEL};
    }}
    #live {{
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
        padding: 1 2;
    }}
    #activity {{
        width: 46%;
        min-width: 44;
        max-width: 72;
        border: none;
        border-left: solid {M_BORDER};
        background: {M_PANEL};
        padding: 0 1;
        color: {M_MUTED};
    }}
    #composer {{
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
        padding: 0 1;
    }}
    #run-stats {{
        display: none;
        height: 1;
        background: {M_PANEL};
        color: {M_MUTED};
        padding: 0 1;
        border-top: solid {M_BORDER};
    }}
    #completion {{
        display: none;
        height: auto;
        max-height: 22;
        background: {M_PANEL};
        color: {M_MUTED};
        padding: 0 1;
        border-top: solid {M_BORDER};
    }}
    #composer:focus {{
        background: {M_SURFACE};
    }}
    Footer {{
        background: {M_BG};
        color: {M_MUTED};
    }}
    .pane-label {{
        color: {M_MUTED};
        padding: 1 1 0 1;
    }}
    Button {{
        background: {M_PANEL};
        color: {M_TEXT};
        border: none;
        height: 3;
    }}
    Button:hover {{
        background: {M_SURFACE};
        color: {M_BRIGHT};
    }}
    Button:focus {{
        background: {M_SURFACE};
        color: {M_BRIGHT};
    }}
    Button.-primary {{
        background: {M_SURFACE};
        color: {M_BLUE};
    }}
    Button.-success {{
        background: {M_SURFACE};
        color: {M_BRIGHT};
    }}
    Button.-warning {{
        background: {M_SURFACE};
        color: {M_WARN};
    }}
    Button.-error {{
        background: {M_SURFACE};
        color: {M_ERROR};
    }}
    Button.-primary:hover, Button.-success:hover, Button.-warning:hover, Button.-error:hover {{
        background: {M_BORDER};
    }}
    OptionList {{
        background: {M_PANEL};
        border: none;
        padding: 0 1;
    }}
    OptionList > .option-list--option-highlighted {{
        background: {M_SURFACE};
        color: {M_BRIGHT};
    }}
    OptionList > .option-list--option-hover {{
        background: {M_SURFACE};
        color: {M_TEXT};
    }}

    /* Life */
    #life-controls, #dna-controls, #tools-actions {{
        background: {M_BG};
        padding: 0 1;
    }}
    #life-controls Button, #dna-controls Button, #tools-actions Button {{
        min-width: 11;
        margin-right: 1;
    }}
    #life-summary {{
        height: 2;
        padding: 0 1;
        color: {M_BLUE};
        background: {M_BG};
    }}
    #life-feed-scroll, #life-status-scroll, #life-goals-scroll, #life-diary-scroll {{
        border: none;
        background: {M_PANEL};
        padding: 1 2;
    }}
    #life-feed, #life-status, #life-goals, #life-diary {{
        color: {M_TEXT};
    }}

    /* DNA */
    #dna-rooms-col {{
        width: 36;
        padding: 0 1;
        background: {M_BG};
    }}
    #dna-rooms {{
        border: none;
        background: {M_PANEL};
    }}
    #dna-detail-col {{
        padding: 0 1;
    }}
    #dna-room-title {{
        color: {M_PURPLE};
    }}
    #dna-transcript {{
        border: none;
        background: {M_PANEL};
        padding: 1 2;
        color: {M_TEXT};
    }}
    #dna-proposals-panel {{
        border-top: solid {M_BORDER};
        background: {M_BG};
        padding: 0 1;
    }}
    #dna-proposal-detail {{
        color: {M_MUTED};
    }}
    #dna-proposals {{
        border: none;
        background: {M_PANEL};
    }}
    #dna-tabs {{
        height: 1fr;
    }}
    #dna-transcript-tab, #dna-proposals-tab {{
        padding: 0;
    }}
    #dna-proposal-detail {{
        height: 2;
        padding: 0 1;
    }}
    #dna-proposals {{
        height: 1fr;
    }}
    #dna-proposal-actions {{
        width: 1fr;
        height: 3;
        padding: 0 1;
    }}
    #dna-proposal-actions Button {{
        width: 1fr;
        height: 3;
        margin-right: 1;
        margin-bottom: 0;
    }}

    /* Tools */
    #tool-filter {{
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
        padding: 0 1;
    }}
    #tools-body {{
        padding: 0 1;
    }}
    #tool-list {{
        width: 44;
        border: none;
        background: {M_PANEL};
    }}
    #tool-detail {{
        border: none;
        background: {M_PANEL};
        padding: 1 2;
        color: {M_TEXT};
    }}

    /* Modals */
    #approval-dialog, #prompt-dialog, #confirm-dialog {{
        background: {M_SURFACE};
        border: solid {M_BORDER};
    }}
    #approval-title, #prompt-title, #confirm-title {{
        color: {M_TEXT};
    }}
    #approval-body, #confirm-body {{
        color: {M_TEXT};
    }}
    #prompt-input {{
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
    }}
    #palette-dialog {{
        background: {M_SURFACE};
        border: solid {M_BORDER};
    }}
    #palette-title {{
        color: {M_TEXT};
    }}
    #palette-input {{
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
    }}
    #palette-options {{
        border: none;
        background: {M_PANEL};
    }}
    #viewer-dialog {{
        width: 90%;
        height: 85%;
        background: {M_SURFACE};
        border: solid {M_BORDER};
        padding: 1 2;
    }}
    #viewer-title {{
        height: 1;
        color: {M_TEXT};
        text-style: bold;
    }}
    #viewer-log {{
        height: 1fr;
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
        margin: 1 0;
        padding: 0 1;
    }}
    #viewer-actions {{
        height: 3;
        align: right middle;
    }}
    #gap-dialog {{
        width: 90;
        height: auto;
        background: {M_SURFACE};
        border: solid {M_BORDER};
        padding: 1 2;
    }}
    #gap-title {{
        height: 1;
        color: {M_TEXT};
        text-style: bold;
    }}
    #gap-dialog Input {{
        margin: 1 0 0 0;
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
    }}
    #gap-actions {{
        height: 3;
        margin-top: 1;
        align: right middle;
    }}

    /* Quiet scrollbars */
    #chat, #activity, #life-feed-scroll, #life-status-scroll,
    #life-goals-scroll, #life-diary-scroll, #dna-rooms, #dna-transcript,
    #dna-proposals, #tool-list, #tool-detail, #palette-options {{
        scrollbar-size-horizontal: 0;
        scrollbar-size-vertical: 1;
        scrollbar-color: {M_BORDER};
        scrollbar-color-hover: {M_DIM};
        scrollbar-color-active: {M};
        scrollbar-background: {M_PANEL};
    }}
    #chat:focus, #activity:focus, #life-feed-scroll:focus,
    #life-status-scroll:focus, #life-goals-scroll:focus,
    #life-diary-scroll:focus, #dna-rooms:focus, #dna-transcript:focus,
    #dna-proposals:focus, #tool-list:focus, #tool-detail:focus,
    #palette-options:focus {{
        background-tint: {M_BG} 0%;
    }}

    /* Light theme overrides, toggled with Ctrl+T */
    Screen.light {{
        background: #F6F8FA;
        color: #1F2328;
    }}
    Screen.light #status {{
        background: #EAEEF2;
        color: #57606A;
    }}
    Screen.light Tabs {{
        background: #F6F8FA;
        color: #8C959F;
        border-bottom: solid #D0D7DE;
    }}
    Screen.light Tab {{
        color: #57606A;
    }}
    Screen.light Tab:hover {{
        color: #1F2328;
        background: #EAEEF2;
    }}
    Screen.light Tab.-active {{
        color: #116329;
        background: #FFFFFF;
    }}
    Screen.light TabPane {{
        background: #F6F8FA;
    }}
    Screen.light #chat {{
        background: #FFFFFF;
        color: #1F2328;
    }}
    Screen.light #live {{
        background: #EAEEF2;
        color: #1F2328;
        border-top: solid #D0D7DE;
    }}
    Screen.light #activity {{
        background: #EAEEF2;
        color: #57606A;
        border-left: solid #D0D7DE;
    }}
    Screen.light #composer {{
        background: #EAEEF2;
        color: #1F2328;
    }}
    Screen.light #composer:focus {{
        background: #FFFFFF;
    }}
    Screen.light Footer {{
        background: #F6F8FA;
        color: #57606A;
    }}
    Screen.light Button {{
        background: #EAEEF2;
        color: #1F2328;
    }}
    Screen.light Button:hover, Screen.light Button:focus {{
        background: #D0D7DE;
        color: #1F2328;
    }}
    Screen.light OptionList {{
        background: #FFFFFF;
    }}
    Screen.light OptionList > .option-list--option-highlighted {{
        background: #DDE7F0;
        color: #0550AE;
    }}
    Screen.light OptionList > .option-list--option-hover {{
        background: #EAEEF2;
        color: #1F2328;
    }}
    Screen.light #life-summary {{
        color: #0969DA;
        background: #F6F8FA;
    }}
    Screen.light #life-feed-scroll, Screen.light #life-status-scroll,
    Screen.light #life-goals-scroll, Screen.light #life-diary-scroll {{
        background: #FFFFFF;
    }}
    Screen.light #dna-rooms, Screen.light #dna-transcript,
    Screen.light #dna-proposals, Screen.light #tool-list,
    Screen.light #tool-detail, Screen.light #viewer-log,
    Screen.light #palette-options {{
        background: #FFFFFF;
    }}
    Screen.light #dna-room-title {{
        color: #8250DF;
    }}
    Screen.light #dna-proposals-panel {{
        background: #F6F8FA;
        border-top: solid #D0D7DE;
    }}
    Screen.light #tool-filter {{
        background: #FFFFFF;
        color: #1F2328;
    }}
    Screen.light #approval-dialog, Screen.light #prompt-dialog,
    Screen.light #confirm-dialog, Screen.light #palette-dialog,
    Screen.light #gap-dialog, Screen.light #viewer-dialog {{
        background: #FFFFFF;
        border: solid #D0D7DE;
    }}
    Screen.light #approval-title, Screen.light #prompt-title,
    Screen.light #confirm-title, Screen.light #palette-title,
    Screen.light #gap-title, Screen.light #viewer-title {{
        color: #1F2328;
    }}
    Screen.light #approval-body, Screen.light #confirm-body {{
        color: #1F2328;
    }}
    Screen.light Input {{
        background: #FFFFFF;
        color: #1F2328;
    }}
    Screen.light #prompt-input, Screen.light #palette-input,
    Screen.light #gap-dialog Input {{
        background: #F6F8FA;
        color: #1F2328;
    }}
    """
    BINDINGS = [
        Binding("ctrl+p", "palette", "Palette"),
        Binding("ctrl+b", "toggle_activity", "Activity"),
        Binding("ctrl+c", "cancel_or_quit", "Cancel"),
        Binding("ctrl+shift+c", "copy_selection", "Copy", show=False),
        Binding("ctrl+t", "toggle_theme", "Theme", show=False),
        Binding("f1", "help", "Help"),
        Binding("ctrl+1", "tab_chat", "Chat", show=False),
        Binding("ctrl+2", "tab_life", "Life", show=False),
        Binding("ctrl+3", "tab_dna", "DNA", show=False),
        Binding("ctrl+4", "tab_tools", "Tools", show=False),
        Binding("ctrl+q", "quit", "Quit", show=False),
        Binding("ctrl+l", "clear", "Clear", show=False),
    ]

    def __init__(self, auto_start: bool = True, host=None):
        super().__init__()
        self.auto_start = auto_start
        self.host = host
        self.host_thread_id = f"thr-{uuid.uuid4().hex[:16]}"
        self.host_health: dict = {}
        self.host_life: dict = {}
        self.host_life_paused = False
        self.host_life_polling = False
        self.host_life_events_cache: list[str] = []
        self.host_run_error = ""
        self.host_stats: dict = {}
        self.host_always: set[str] = set()
        self.light_theme = False
        self.run_lock = threading.Lock()
        self.api_server = None
        self.dna_waker = None
        self.workspace = str(
            Path(os.environ.get("GRID_WORKDIR") or os.getcwd()).expanduser()
        )
        self._tool_calls: dict[str, dict] = {}
        self.agent_module = None
        self.activity_visible = False
        self.activity_buffer: deque[str] = deque(maxlen=500)
        self.last_prompt = ""
        self.last_answer = ""
        self.attachment_path = ""
        self.backend = None
        self.memory = None
        self.orchestrator = None
        self.tools = None
        self.ready = False
        self.busy = False
        self.queue: list[str] = []
        self._started_at = time.time()
        self.dna_label = "-"
        self._stream_buf = ""
        self._stream_last = 0.0
        self._stream_lock = threading.Lock()
        self.run_active = False
        self.run_stats = {
            "commands": 0,
            "edits": 0,
            "reads": 0,
            "tools": 0,
            "thoughts": 0,
        }
        self._run_started = 0.0
        self._run_elapsed = 0.0
        self._run_finished = False
        self._thinking_frame = 0
        self._pending_tables: list[str] = []
        self._run_tool_results: list[dict] = []
        self._tool_contracts: dict[str, dict] = {}
        self.chat_policy = None
        self.chat_cancel_token = None
        # Life runtime
        self.life_runner = None
        self.life_thread = None
        self.life_stop_event = None
        self.life_started_at = ""
        self.life_stopping = False
        self.life_ticking = False
        self.life_events: deque[str] = deque(maxlen=500)
        self._life_cache: dict[str, str] = {}
        # DNA browser
        self.dna_store = None
        self.dna_rooms: list[dict] = []
        self.dna_room_id = ""
        self.dna_room: Optional[dict] = None
        self.dna_messages: list[dict] = []
        self.dna_proposals: list[dict] = []
        self.dna_selected_proposal = ""
        self.dna_decision_busy = False
        self.dna_polling = False
        self.dna_last_message_id = 0
        self.dna_list_polled_at = 0.0
        # Do not shadow Textual's App.console property; that console renders
        # the app itself. Tool output goes through a separate Rich-compatible
        # shim that forwards into the activity pane.
        self.tool_console = TuiConsole(self)

    def compose(self) -> ComposeResult:
        yield Static("GRID  starting…", id="status", markup=False)
        with Horizontal(id="workspace"):
            with TabbedContent(initial="tab-chat", id="tabs"):
                with TabPane("Chat", id="tab-chat"):
                    with Vertical(id="chat-pane"):
                        yield RichLog(
                            id="chat", wrap=True, markup=True, highlight=True
                        )
                        with VerticalScroll(id="live-scroll"):
                            yield Static("", id="live", markup=False)
                with TabPane("Life", id="tab-life"):
                    yield LifePane()
                with TabPane("DNA", id="tab-dna"):
                    yield DnaPane()
                with TabPane("Tools", id="tab-tools"):
                    yield ToolsPane()
            yield RichLog(
                id="activity", wrap=True, markup=True, highlight=True
            )
        yield Static("", id="run-stats", markup=False)
        yield Static("", id="completion", markup=False)
        yield CommandInput(
            placeholder="Message GRID…",
            suggester=SlashSuggester(self),
            id="composer",
        )
        yield Footer()

    def on_mount(self) -> None:
        # Paint the first frame before the heavy runtime import and setup.
        self.query_one("#composer", Input).focus()
        self.write_chat(
            f"[bold {M}]GRID[/]  [dim]local-first workspace[/]\n"
            f"[{M_MUTED}]Ctrl+P palette   Ctrl+B activity   /help[/]\n"
        )
        self.set_interval(2.0, self._tick_ui)
        self.set_interval(0.15, self._animate_run_stats)
        self._set_activity_visible(False)
        if self.auto_start:
            self.initialize()

    def on_resize(self, event) -> None:
        self.refresh_status()

    @work(thread=True, exclusive=True, group="startup")
    def initialize(self) -> None:
        if self.host is not None:
            self._initialize_host()
            return
        try:
            import grid_agent
            from grid_agent import (
                MEMORY_FILE,
                GridOrchestrator,
                Memory,
                Recaller,
                SkillManager,
                Tools,
                choose_backend,
                load_config,
            )
            from grid_awake import CancelToken
            from grid_db import GridDB
            from grid_dna import DnaStore
            from grid_life import LifeEngine
            from grid_mcp import MCPManager
            from grid_permissions import PermissionPolicy
            from grid_skilldocs import SkillDocManager

            cfg = load_config()
            self.agent_module = grid_agent
            grid_agent.set_preserve_pipe_tables(True)
            grid_agent.console = self.tool_console
            try:
                import grid_tools

                grid_tools.console = self.tool_console
            except Exception as exc:
                note_swallowed(exc)
            self.backend = choose_backend(non_interactive=True)
            self.memory = Memory(MEMORY_FILE)
            self.orchestrator = GridOrchestrator(self.backend, self.memory)

            Tools.memory_ref = self.memory
            self.chat_cancel_token = CancelToken()
            Tools.cancel_token = self.chat_cancel_token
            from grid_permissions import policy_from_config

            self.chat_policy = policy_from_config(
                cfg,
                approval_callback=self.request_approval,
            )
            Tools.policy = self.chat_policy
            Tools.skills = SkillManager()
            Tools.skills.register_all()
            Tools.skilldocs = SkillDocManager()
            self.dna_store = DnaStore()
            self._init_dna_waker(cfg)
            try:
                Tools.mcp = MCPManager(cfg.get("mcp_servers") or {})
                atexit.register(Tools.mcp.close_all)
            except Exception:
                Tools.mcp = None

            if grid_agent.HAS_DUCKDB:
                try:
                    Tools.db = GridDB()
                except Exception as exc:
                    self._post_fail(
                        "Cannot open grid_data.duckdb: "
                        f"{exc}. Stop the desktop app or the --api host, "
                        "then restart the TUI."
                    )
                    return
                recaller = Recaller(self.backend, Tools.db, self.memory)
                self.orchestrator.recaller = recaller
                Tools.recaller = recaller
                try:
                    Tools.life = LifeEngine(
                        Tools.db,
                        (cfg.get("life") or {}),
                        persona=(cfg.get("grid_persona") or ""),
                    )
                except Exception:
                    Tools.life = None
                atexit.register(self._close_db)

            self.tools = Tools
            workspace = Path(
                getattr(Tools, "workspace", self.workspace)
            ).expanduser()
            try:
                workspace = workspace.resolve()
            except OSError:
                pass
            self.workspace = str(workspace)
            Tools.workspace = workspace
            try:
                from grid_dna import DnaStore
                rooms = DnaStore().list_rooms()
                if rooms:
                    self.dna_label = f"{len(rooms)} rooms"
            except Exception as exc:
                note_swallowed(exc)
            try:
                self.call_from_thread(self._startup_done)
            except RuntimeError:
                pass
        except SystemExit as exc:
            self._post_fail(
                f"Setup failed (exit {exc.code}). Open Activity (Ctrl+B) "
                "for the exact backend error."
            )
        except Exception as exc:
            self._post_fail(f"Startup failed: {exc}")

    def _startup_done(self) -> None:
        self.ready = True
        self.refresh_status()
        target = self.host.base_url if self.host is not None else "local"
        self.write_activity(
            f"[{M_DIM}]Ready.[/] {self.backend.type} · {self.backend.model} · "
            f"{target}\n"
        )
        self.refresh_life_view()
        self.refresh_dna_rooms()
        self.query_one(ToolsPane).set_read_only(False)
        self.query_one(ToolsPane).refresh_tools()

    def _initialize_host(self) -> None:
        try:
            health = self.host.health()
            info = self.host.model_info()
            rows = self.host.tools()
            self.host_health = health
            self.backend = HostBackend(health, info)
            self.tools = HostTools(rows.get("tools") or [])
            self.call_from_thread(self._startup_done)
        except Exception as exc:
            self._post_fail(f"Host connection failed: {exc}")

    def _post_fail(self, message: str) -> None:
        try:
            self.call_from_thread(self.fail, message)
        except RuntimeError:
            pass

    def _close_db(self) -> None:
        db = getattr(self.tools, "db", None) if self.tools else None
        if db is not None:
            try:
                db.close()
            except Exception as exc:
                note_swallowed(exc)

    def fail(self, message: str) -> None:
        self.ready = False
        self.write_chat(f"[bold {M_ERROR}]![/] {message}\n")
        self.write_activity(f"[{M_ERROR}]{message}[/]")
        self.set_status(f"GRID · offline · {message[:80]}")
        self._set_activity_visible(True)
        try:
            self.query_one(LifePane).set_summary(f"Offline: {message[:160]}")
        except Exception as exc:
            note_swallowed(exc)
        try:
            self.query_one(DnaPane).set_room_title("Offline: DNA is unavailable.")
        except Exception as exc:
            note_swallowed(exc)

    def write_chat(self, text: Any) -> None:
        try:
            log = self.query_one("#chat", RichLog)
            try:
                log.write(text)
            except Exception:
                # Model output can contain unmatched Rich markup such as a bare
                # "[" or "[1]". Fall back to plain text instead of losing it.
                log.write(Text(str(text)))
        except Exception as exc:
            note_swallowed(exc)

    def write_activity(self, text: Any) -> None:
        self.activity_buffer.append(text)
        if not self.activity_visible:
            return
        try:
            log = self.query_one("#activity", RichLog)
            try:
                log.write(text)
            except Exception:
                log.write(Text(str(text)))
        except Exception as exc:
            note_swallowed(exc)

    def post_activity(self, text: str, reveal: bool = False) -> None:
        self.post_renderable(text, reveal=reveal)

    def post_renderable(self, renderable: Any, reveal: bool = False) -> None:
        if renderable is None:
            return
        if reveal:
            try:
                self.call_from_thread(self._show_activity)
            except RuntimeError:
                self._show_activity()
        try:
            self.call_from_thread(self.write_activity, renderable)
        except RuntimeError:
            self.write_activity(renderable)

    def _show_activity(self) -> None:
        if not self.activity_visible:
            self._set_activity_visible(True)

    def _set_activity_visible(self, visible: bool) -> None:
        self.activity_visible = bool(visible)
        try:
            activity = self.query_one("#activity", RichLog)
            activity.styles.display = "block" if self.activity_visible else "none"
            if self.activity_visible:
                activity.clear()
                for item in self.activity_buffer:
                    try:
                        activity.write(item)
                    except Exception:
                        activity.write(Text(str(item)))
                activity.scroll_end(animate=False)
        except Exception as exc:
            note_swallowed(exc)

    def _tool_activity_kind(self, name: str) -> str:
        key = str(name or "").strip().lower()
        if key in ("run_command", "run_code"):
            return "commands"
        if key in (
            "write_file",
            "delete_file",
            "create_directory",
            "save_skill",
            "delete_skill",
            "memory_add",
        ):
            return "edits"
        if key in (
            "read_file",
            "document_read",
            "file_search",
            "list_directory",
            "get_cwd",
            "ref_read",
            "skill_read",
            "skill_search",
            "list_skills",
            "memory_recall",
            "memory_status",
            "db_query",
            "db_analytics",
        ):
            return "reads"
        return "tools"

    def _record_tool_activity(self, name: str) -> None:
        if not (self.run_active or self.busy):
            return
        category = self._tool_activity_kind(name)
        self.run_stats[category] = int(self.run_stats.get(category, 0)) + 1
        self.run_stats["thoughts"] = int(self.run_stats.get("thoughts", 0)) + 1
        try:
            self.call_from_thread(self._render_run_stats)
        except RuntimeError:
            self._render_run_stats()

    def _begin_run_stats(self) -> None:
        self.run_stats = {
            "commands": 0,
            "edits": 0,
            "reads": 0,
            "tools": 0,
            "thoughts": 0,
        }
        self.run_active = True
        self._run_started = time.monotonic()
        self._run_elapsed = 0.0
        self._run_finished = False
        self._thinking_frame = 0
        self._render_run_stats()

    def _run_stats_parts(self) -> list[str]:
        rows = (
            ("commands", "command", "commands"),
            ("edits", "edit", "edits"),
            ("thoughts", "thought", "thoughts"),
            ("reads", "read", "reads"),
            ("tools", "tool", "tools"),
        )
        parts = []
        for key, singular, plural in rows:
            count = int(self.run_stats.get(key, 0))
            if count > 0:
                parts.append(f"{count} {singular if count == 1 else plural}")
        return parts

    def _render_run_stats(self) -> None:
        try:
            widget = self.query_one("#run-stats", Static)
        except Exception:
            return
        if not self.run_active and not self._run_finished:
            widget.update("")
            widget.styles.display = "none"
            return
        elapsed = (
            self._run_elapsed
            if self._run_finished
            else max(0.0, time.monotonic() - self._run_started)
        )
        parts = self._run_stats_parts()
        text = Text()
        if self._run_finished:
            text.append("✓ ", style=M)
            text.append(f"Done in {int(elapsed)}s", style=M_MUTED)
        else:
            frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
            frame = frames[self._thinking_frame % len(frames)]
            tool_total = sum(
                int(value)
                for key, value in self.run_stats.items()
                if key != "thoughts"
            )
            phase = "thinking" if tool_total == 0 else "working"
            text.append(f"{frame} ", style=M_BLUE)
            text.append(f"GRID {phase}… {int(elapsed)}s", style=M_TEXT)
        if parts:
            text.append("  ·  " + " · ".join(parts), style=M_MUTED)
        widget.update(text)
        widget.styles.display = "block"

    def _animate_run_stats(self) -> None:
        if not self.run_active:
            return
        self._thinking_frame += 1
        self._render_run_stats()
        with self._stream_lock:
            has_text = bool(self._stream_buf)
        if has_text:
            return
        elapsed = max(0.0, time.monotonic() - self._run_started)
        frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        frame = frames[self._thinking_frame % len(frames)]
        tool_total = sum(
            int(value)
            for key, value in self.run_stats.items()
            if key != "thoughts"
        )
        phase = "thinking" if tool_total == 0 else "working"
        self.show_live(f"{frame} GRID {phase}… {int(elapsed)}s")

    def _hide_run_stats(self) -> None:
        self.run_active = False
        self._run_finished = False
        self._run_elapsed = 0.0
        try:
            widget = self.query_one("#run-stats", Static)
            widget.update("")
            widget.styles.display = "none"
        except Exception as exc:
            note_swallowed(exc)

    def _tool_event(self, event: dict) -> None:
        kind = str(event.get("type") or "")
        call_id = str(event.get("toolCallId") or "")
        if kind == "TOOL_CALL_START" and call_id:
            name = str(event.get("toolCallName") or "tool")
            self._record_tool_activity(name)
            self._tool_calls[call_id] = {"name": name, "input": ""}
            self.post_activity(
                f"[{M_BLUE}]Tool[/] {escape(name)}", reveal=True
            )
        elif kind == "TOOL_CALL_ARGS" and call_id in self._tool_calls:
            delta = str(event.get("delta") or "")
            try:
                parsed = json.loads(delta)
            except Exception:
                parsed = None
            if isinstance(parsed, dict) and "input" in parsed:
                self._tool_calls[call_id]["input"] = str(parsed.get("input") or "")
            else:
                self._tool_calls[call_id]["input"] += delta
        elif kind == "TOOL_CALL_RESULT" and call_id:
            record = self._tool_calls.pop(call_id, {"name": "tool", "input": ""})
            name = str(record.get("name") or "tool")
            tool_input = str(record.get("input") or "")
            result_text = str(event.get("content") or "")
            self._run_tool_results.append(
                {"name": name, "input": tool_input, "result": result_text}
            )
            if name == "table":
                if tool_input:
                    self._pending_tables.append(tool_input)
                self.post_activity(
                    f"[{M_BLUE}]Table[/] prepared for chat", reveal=True
                )
            else:
                self._tool_card(
                    name,
                    tool_input,
                    str(event.get("content") or ""),
                    contract=self._tool_contracts.pop(call_id, None),
                )
        elif kind == "CUSTOM":
            name = str(event.get("name") or "")
            value = event.get("value")
            if not isinstance(value, dict):
                return
            if name == "grid.tool":
                contract_id = str(value.get("toolCallId") or "")
                if contract_id:
                    self._tool_contracts[contract_id] = value
                return
            if name == "grid.artifact":
                value = {
                    "artifactPath": value.get("path"),
                    "artifactKind": value.get("kind"),
                }
            elif name != "grid.ui" or not value.get("artifactPath"):
                return
            self._artifact_card(value)

    @staticmethod
    def _is_pipe_table_row(line: str) -> bool:
        text = str(line or "").strip()
        return (
            len(text) > 2
            and text.startswith("|")
            and text.endswith("|")
        )

    def write_answer(self, answer: str) -> None:
        if not answer:
            return
        text_buf: list[str] = []
        table_buf: list[str] = []

        def flush_text() -> None:
            if not text_buf:
                return
            chunk = "\n".join(text_buf)
            if chunk.strip():
                self.write_chat(chunk.rstrip() + "\n")
            text_buf.clear()

        def flush_table() -> None:
            if not table_buf:
                return
            self._write_chat_table("\n".join(table_buf))
            table_buf.clear()

        for line in answer.splitlines():
            if self._is_pipe_table_row(line):
                flush_text()
                table_buf.append(line)
            else:
                flush_table()
                text_buf.append(line)
        flush_table()
        flush_text()

    def _write_chat_table(self, data: str) -> None:
        rows = []
        for line in str(data or "").splitlines():
            if not line.strip():
                continue
            parts = [p.strip() for p in line.strip().strip("|").split("|")]
            if not parts or all(not p for p in parts):
                continue
            if all(set(p) <= {"-", ":", " "} for p in parts):
                continue
            rows.append(parts)
        if not rows:
            return
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
        try:
            from rich.table import Table as RichTable

            table = RichTable(
                show_header=True,
                header_style=f"bold {M_CYAN}",
                border_style=M_BORDER,
                expand=True,
                padding=(0, 1),
            )
            for index, header in enumerate(rows[0]):
                table.add_column(
                    str(header or f"Column {index + 1}"), overflow="fold"
                )
            for row in rows[1:]:
                table.add_row(*[str(cell) for cell in row])
            self.write_chat(Text("\n"))
            self.write_chat(table)
            self.write_chat(Text("\n"))
        except Exception:
            self.write_chat(Text(str(data)))

    def _answer_has_tool_result(self, answer: str, result: str) -> bool:
        normalized = " ".join(str(answer or "").lower().split())
        if not normalized:
            return False
        for line in str(result or "").splitlines():
            probe = " ".join(line.lower().split())
            if len(probe) >= 40 and probe[:160] in normalized:
                return True
        return False

    def _write_tool_result_preview(self, record: dict) -> None:
        name = str(record.get("name") or "tool")
        tool_input = str(record.get("input") or "")
        result = str(record.get("result") or "")
        body = Text()
        if tool_input:
            body.append(
                f"→ {self._shorten_urls(tool_input[:180])}\n\n", style=M_DIM
            )
        body.append(self._shorten_urls(result[:420]), style=M_TEXT)
        if len(result) > 420:
            hint = (
                f"/ref search {tool_input[:60]}"
                if tool_input
                else "the activity rail (Ctrl+B)"
            )
            body.append(
                f"\n\n… {len(result) - 420} more chars. "
                f"Use {hint} or open the activity rail (Ctrl+B).",
                style=M_MUTED,
            )
        self.write_chat(Text("\n"))
        self.write_chat(
            Panel(
                body,
                title=f"Tool result · {name}",
                border_style=M_BLUE,
                padding=(0, 1),
            )
        )
        self.write_chat(Text("\n"))

    def _answer_has_findings(self, answer: str, result: str) -> bool:
        text = str(answer or "")
        if len(text) < 80:
            return False
        if re.search(
            r"\b20\d\d\b|\b(?:january|february|march|april|may|june|july|"
            r"august|september|october|november|december)\b|"
            r"\b\d{1,4}\s*acres?\b",
            text,
            re.I,
        ):
            return True
        if re.search(
            r"\b[\w.-]+\.(?:com|org|net|in|gov|co\.uk|io)\b", text, re.I
        ):
            return True
        if re.search(
            r"\b(?:timesofindia|patnapress|urbanacres|reuters|bbc|thehindu|"
            r"indianexpress|ndtv|swarajya)\b",
            text,
            re.I,
        ):
            return True
        return False

    def _append_missing_tool_result(self, answer: str) -> None:
        content_tools = {
            "osint",
            "web_search",
            "web_fetch",
            "http_request",
            "document_read",
            "data_analyze",
            "rea",
            "youtube_transcript",
            "db_query",
            "db_analytics",
            "read_file",
            "skill_load",
            "skill_read",
            "ref_read",
            "analyze_image",
            "screenshot_ocr",
            "video_analyze",
        }
        for record in reversed(self._run_tool_results):
            name = str(record.get("name") or "")
            result = str(record.get("result") or "")
            if name not in content_tools or len(result) < 120:
                continue
            if self._answer_has_tool_result(answer, result):
                continue
            if self._answer_has_findings(answer, result):
                continue
            self._write_tool_result_preview(record)
            break

    @staticmethod
    def _shorten_urls(text: str, limit: int = 90) -> str:
        def replace(match: re.Match) -> str:
            url = match.group(0)
            if len(url) <= limit:
                return url
            if url.startswith("/go/"):
                return "/go/v1/…"
            if url.startswith("/l/"):
                return "/l/…"
            try:
                parts = urlsplit(url)
                if parts.netloc:
                    path = parts.path[: max(0, limit - len(parts.netloc) - 12)]
                    return f"{parts.scheme}://{parts.netloc}{path}…"
            except Exception as exc:
                note_swallowed(exc)
            return url[:limit] + "…"

        return re.sub(r"(?:https?://|/go/|/l/)\S+", replace, text)

    def _tool_card(
        self,
        name: str,
        tool_input: str,
        result: str,
        contract: Optional[dict] = None,
    ) -> None:
        risk = classify_tool(name)
        colors = {
            "read": M_BLUE,
            "sensitive": M_PURPLE,
            "local_write": M_WARN,
            "external": M_CYAN,
            "hardware": M_CYAN,
            "dangerous": M_ERROR,
            "confirm": M_WARN,
        }
        body = Text()
        if tool_input:
            lines = tool_input.splitlines()
            preview = self._shorten_urls(lines[0][:220])
            if len(lines) > 1:
                preview += f"  (+{len(lines) - 1} lines)"
            body.append("→ ", style=M_DIM)
            body.append(preview + "\n\n", style=M_TEXT)
        body.append("Result\n", style=f"bold {M_MUTED}")
        body.append(
            (self._shorten_urls(result)[:1200] or "(empty)"), style=M_TEXT
        )
        if isinstance(contract, dict):
            sources = contract.get("sources") or []
            domains = []
            for source in sources[:4]:
                if not isinstance(source, dict):
                    continue
                domain = str(source.get("domain") or "")
                if domain and domain not in domains:
                    domains.append(domain)
            if domains:
                more = f" (+{len(sources) - len(domains)})" if len(sources) > len(domains) else ""
                body.append(
                    f"\nSources: {', '.join(domains)}{more}",
                    style=M_MUTED,
                )
            artifacts = contract.get("artifacts") or []
            if artifacts:
                body.append(
                    f"\nArtifacts: {len(artifacts)}", style=M_MUTED
                )
            if not contract.get("ok", True):
                body.append(
                    f"\nError: {contract.get('error') or 'tool failed'}",
                    style=M_ERROR,
                )
        panel = Panel(
            body,
            title=f"{name} · {RISK_LABELS.get(risk, risk)}",
            border_style=colors.get(risk, M_BORDER),
            padding=(0, 1),
        )
        self.post_renderable(panel, reveal=True)
        self.post_renderable(Text("\n"))

    def _artifact_card(self, value: dict) -> None:
        raw = str(value.get("artifactPath") or "").strip()
        if not raw:
            return
        path = Path(raw).expanduser()
        try:
            path = path.resolve()
        except OSError:
            pass
        if not path.exists():
            candidate = Path(self.workspace) / raw
            if candidate.exists():
                path = candidate
        if path.is_dir():
            return
        kind = str(value.get("artifactKind") or "artifact")
        body = Text()
        body.append(f"{path}\n", style=f"bold {M_TEXT}")
        body.append(f"Kind: {kind}\n", style=M_PURPLE)
        if not path.exists():
            body.append("Status: missing\n", style=M_WARN)
        try:
            size = path.stat().st_size
            body.append(f"Size: {size} bytes\n", style=M_MUTED)
        except OSError:
            pass
        suffix = path.suffix.lower()
        if suffix in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"):
            try:
                from PIL import Image

                with Image.open(path) as image:
                    body.append(
                        f"Image: {image.width}x{image.height} {image.format}\n",
                        style=M_MUTED,
                    )
            except Exception as exc:
                note_swallowed(exc)
        elif path.is_file():
            try:
                preview = path.read_text(
                    encoding="utf-8", errors="replace"
                )[:800]
                body.append("\n" + preview, style=M_TEXT)
            except OSError:
                pass
        self.post_renderable(
            Panel(
                body,
                title="Artifact preview",
                border_style=M_PURPLE,
                padding=(0, 1),
            ),
            reveal=True,
        )
        self.post_renderable(Text("\n"))

    def set_status(self, text: Any) -> None:
        try:
            self.query_one("#status", Static).update(text)
        except Exception as exc:
            note_swallowed(exc)

    def refresh_status(self) -> None:
        if not self.ready:
            return
        model = getattr(self.backend, "model", "?")
        backend = getattr(self.backend, "type", "?")
        tools = len(self.tools.registry) if self.tools else 0
        usage = getattr(self.backend, "last_usage", {}) or {}
        tokens = int(usage.get("input", 0)) + int(usage.get("output", 0))
        life = "Life: idle"
        if self.host is not None:
            if self.host_life:
                state = str(self.host_life.get("status") or "idle")
                if self.host_life.get("paused"):
                    state = "paused" if state != "stopping" else state
                life = f"Life: {state}"
            else:
                life = "Life: -"
        else:
            try:
                if self.tools and self.tools.life:
                    paused = self.tools.life.is_paused()
                    running = self._life_running()
                    if running:
                        life = "Life: paused" if paused else "Life: running"
                    else:
                        life = "Life: paused" if paused else "Life: ready"
            except Exception as exc:
                note_swallowed(exc)
        mode = "host" if self.host is not None else "local"
        thread = f"  {self.host_thread_id}" if self.host is not None else ""
        separator = "  "
        width = self.size.width if self.size else 120
        line = Text()
        line.append(" GRID ", style=f"bold {M}")
        line.append(separator, style=M_BORDER)
        if width >= 95:
            line.append(mode, style=f"bold {M_BLUE if mode == 'host' else M_CYAN}")
            line.append(separator, style=M_BORDER)
        line.append(str(model)[:28], style=f"bold {M_TEXT}")
        if width >= 95:
            line.append(separator, style=M_BORDER)
            line.append(str(backend), style=M_MUTED)
            line.append(separator, style=M_BORDER)
            line.append(f"{tools} tools", style=M_MUTED)
            line.append(separator, style=M_BORDER)
            line.append(f"{tokens} tok", style=M_MUTED)
            if self.api_server is not None:
                line.append(separator, style=M_BORDER)
                line.append(
                    f"API:{self.api_server.port}", style=M_CYAN
                )
        line.append(separator, style=M_BORDER)
        if "running" in life or "ready" in life:
            life_style = M
        elif "paused" in life or "stopping" in life:
            life_style = M_WARN
        else:
            life_style = M_MUTED
        line.append(life, style=life_style)
        line.append(separator, style=M_BORDER)
        line.append(f"DNA: {self.dna_label}", style=M_PURPLE)
        if width >= 125:
            line.append(separator, style=M_BORDER)
            directory = Path(self.workspace).name or self.workspace
            line.append(f"dir:{directory[:20]}", style=M_MUTED)
        if width >= 105:
            line.append(separator, style=M_BORDER)
            line.append(self._elapsed(), style=M_MUTED)
        if thread and width >= 120:
            line.append(thread, style=M_MUTED)
        self.set_status(line)

    def _elapsed(self) -> str:
        seconds = int(time.time() - self._started_at)
        return f"{seconds // 60}m{seconds % 60:02d}s"

    # -- tabs and command palette ---------------------------------------

    def current_tab(self) -> str:
        try:
            active = self.query_one("#tabs", TabbedContent).active or "tab-chat"
        except Exception:
            return "chat"
        return active[len("tab-"):] if active.startswith("tab-") else active

    def switch_tab(self, tab_id: str) -> None:
        try:
            self.query_one("#tabs", TabbedContent).active = f"tab-{tab_id}"
        except Exception:
            return
        if tab_id == "life":
            self.refresh_life_view()
        elif tab_id == "dna":
            self.refresh_dna_rooms()
        elif tab_id == "tools":
            self.query_one(ToolsPane).refresh_tools()
        try:
            self.query_one("#composer", Input).focus()
        except Exception as exc:
            note_swallowed(exc)

    def action_tab_chat(self) -> None:
        self.switch_tab("chat")

    def action_tab_life(self) -> None:
        self.switch_tab("life")

    def action_tab_dna(self) -> None:
        self.switch_tab("dna")

    def action_tab_tools(self) -> None:
        self.switch_tab("tools")

    def palette_commands(self) -> list[tuple[str, str, str]]:
        return [
            ("tab-chat", "Go to Chat", "tab switch chat conversation"),
            ("tab-life", "Go to Life", "tab switch life autonomous"),
            ("tab-dna", "Go to DNA", "tab switch dna evolution rooms"),
            ("tab-tools", "Go to Tools", "tab switch tools registry"),
            ("life-start", "Life: start", "life start autonomous awake"),
            ("life-pause", "Life: pause or resume", "life pause resume"),
            ("life-stop", "Life: stop", "life stop halt"),
            ("life-tick", "Life: wake once", "life tick heartbeat wake"),
            ("life-refresh", "Life: refresh", "life status goals diary"),
            ("life-add-goal", "Life: add goal", "life goal add"),
            ("life-complete-goal", "Life: complete goal", "life goal done"),
            ("life-add-commitment", "Life: add commitment", "life commitment add"),
            ("life-complete-commitment", "Life: complete commitment", "life commitment done"),
            ("dna-new", "DNA: new room", "dna create room"),
            ("dna-refresh", "DNA: refresh", "dna rooms proposals"),
            ("dna-propose", "DNA: propose a skill", "dna opencode proposal"),
            ("dna-gap", "DNA: post a capability gap", "dna gap request"),
            ("dna-archive", "DNA: archive selected room", "dna archive"),
            ("dna-approve", "DNA: approve selected proposal", "dna approve level 2"),
            ("dna-reject", "DNA: reject selected proposal", "dna reject"),
            ("dna-changes", "DNA: request changes", "dna changes proposal"),
            ("tools-run", "Tools: run selected", "tools run execute"),
            ("tools-refresh", "Tools: refresh", "tools registry"),
            ("model-list", "Model: list installed", "model switch ollama"),
            ("provider-pick", "Provider: change", "provider switch openai ollama lm studio magnitude openrouter"),
            ("apikey", "API keys: configure", "apikey token credentials"),
            ("host-start", "Host: start API server", "host api server start remote"),
            ("host-stop", "Host: stop API server", "host api server stop"),
            ("host-status", "Host: API server status", "host api server status"),
            ("copy-last", "Copy last response", "copy clipboard answer"),
            ("copy-prompt", "Copy last prompt", "copy clipboard question"),
            ("attach-file", "Attach a file to the next message", "attach file path"),
            ("workspace", "Workspace: change directory", "cd cwd folder directory"),
            ("threads-list", "Host: list threads", "threads sessions history"),
            ("threads-pick", "Host: pick a thread", "threads sessions picker"),
            ("threads-resume", "Host: resume thread…", "threads sessions resume"),
            ("status", "Show status", "status info tokens model"),
            ("help", "Show help", "help keys commands"),
            ("theme-toggle", "Toggle light / dark theme", "theme light dark"),
            ("clear", "Clear chat and memory", "clear reset"),
            ("save", "Save memory", "save memory"),
            ("quit", "Quit GRID", "quit exit close"),
        ]

    def action_palette(self) -> None:
        self.open_palette()

    def action_toggle_activity(self) -> None:
        self._set_activity_visible(not self.activity_visible)
        try:
            self.query_one("#composer", Input).focus()
        except Exception as exc:
            note_swallowed(exc)

    def action_toggle_theme(self) -> None:
        global M, M_BRIGHT, M_DIM, M_MUTED, M_TEXT
        global M_BLUE, M_PURPLE, M_CYAN, M_WARN, M_ERROR
        global M_BG, M_PANEL, M_SURFACE, M_BORDER
        self.light_theme = not self.light_theme
        try:
            self.screen.set_class(self.light_theme, "light")
        except Exception as exc:
            note_swallowed(exc)
        if self.light_theme:
            M = "#1A7F37"
            M_BRIGHT = "#116329"
            M_DIM = "#57606A"
            M_MUTED = "#8C959F"
            M_TEXT = "#1F2328"
            M_BLUE = "#0969DA"
            M_PURPLE = "#8250DF"
            M_CYAN = "#1B7C83"
            M_WARN = "#9A6700"
            M_ERROR = "#CF222E"
            M_BG = "#F6F8FA"
            M_PANEL = "#EAEEF2"
            M_SURFACE = "#FFFFFF"
            M_BORDER = "#D0D7DE"
        else:
            M = "#3FB950"
            M_BRIGHT = "#7EE787"
            M_DIM = "#8B949E"
            M_MUTED = "#6E7681"
            M_TEXT = "#E6EDF3"
            M_BLUE = "#58A6FF"
            M_PURPLE = "#BC8CFF"
            M_CYAN = "#39C5CF"
            M_WARN = "#D29922"
            M_ERROR = "#F85149"
            M_BG = "#0D1117"
            M_PANEL = "#161B22"
            M_SURFACE = "#1C2128"
            M_BORDER = "#30363D"
        self.refresh_status()
        try:
            self.notify("Light theme" if self.light_theme else "Dark theme")
        except Exception as exc:
            note_swallowed(exc)

    def copy_text(self, text: str, announce: bool = True) -> bool:
        text = str(text or "")
        if not text.strip():
            return False
        try:
            self.copy_to_clipboard(text)
            copied = True
        except Exception:
            copied = False
        if announce:
            try:
                self.notify("Copied to clipboard" if copied else "Copy failed")
            except Exception as exc:
                note_swallowed(exc)
        return copied

    def copy_to_clipboard(self, text: str) -> None:
        if sys.platform == "win32":
            try:
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                result = subprocess.run(
                    ["clip.exe"],
                    input=str(text),
                    text=True,
                    timeout=5,
                    creationflags=flags,
                )
                if result.returncode == 0:
                    self._clipboard = str(text)
                    return
            except Exception as exc:
                note_swallowed(exc)
        super().copy_to_clipboard(str(text))

    def action_copy_selection(self) -> None:
        try:
            selection = self.screen.get_selected_text()
        except Exception:
            selection = None
        if selection:
            self.copy_text(selection)
        else:
            try:
                self.notify("Drag to select text first")
            except Exception as exc:
                note_swallowed(exc)

    def copy_last(self, kind: str = "answer") -> None:
        text = self.last_prompt if kind == "prompt" else self.last_answer
        if not text:
            try:
                self.notify("Nothing to copy yet")
            except Exception as exc:
                note_swallowed(exc)
            return
        self.copy_text(text)

    def prompt_attach_file(self) -> None:
        self.push_screen(
            PromptScreen("Attach a file", "Full path to a text or image file"),
            lambda value: self.attach_file(value) if value else None,
        )

    def prompt_workspace(self) -> None:
        self.push_screen(
            PromptScreen(
                "Working directory",
                "Folder for relative file and shell operations",
                default=self.workspace,
            ),
            lambda value: self.set_workspace(value) if value else None,
        )

    def _maybe_attach_path(self, text: str) -> bool:
        value = str(text or "").strip().strip('"').strip("'")
        if not value:
            return False
        try:
            candidate = Path(value).expanduser()
            if candidate.is_file():
                self.attach_file(str(candidate))
                return True
        except OSError:
            return False
        return False

    def attach_file(self, path: Optional[str]) -> None:
        value = str(path or "").strip().strip('"')
        if not value:
            return
        candidate = Path(value).expanduser()
        if not candidate.is_file():
            self.write_activity(f"[{M_ERROR}]File not found:[/] {value}")
            return
        try:
            size = candidate.stat().st_size
        except OSError as exc:
            self.write_activity(f"[{M_ERROR}]Cannot read file:[/] {exc}")
            return
        if size > 5_000_000:
            self.write_activity(f"[{M_WARN}]File is too large to attach:[/] {size} bytes")
            return
        self.attachment_path = str(candidate)
        self.write_chat(
            f"[{M_DIM}]Attached to the next message:[/] {candidate.name}\n"
        )

    def _prompt_with_attachment(self, prompt: str) -> str:
        path = self.attachment_path
        self.attachment_path = ""
        if not path:
            return prompt
        suffix = Path(path).suffix.lower()
        if suffix in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"):
            return (
                f"[Attached image: {path}]\n{prompt}\n"
                "Use analyze_image on the attached path if needed."
            )
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return f"{prompt}\n\n[Attachment could not be read: {exc}]"
        if len(text) > 60_000:
            text = text[:60_000] + "\n[attachment truncated]"
        return (
            f"[Attached file: {path}]\n"
            f"---\n{text}\n---\n\n{prompt}"
        )

    def open_palette(self) -> None:
        if isinstance(self.screen, ModalScreen):
            return
        self.push_screen(
            GridPalette(self.palette_commands()),
            self.run_palette_action,
        )

    def run_palette_action(self, action: Optional[str]) -> None:
        if not action:
            return
        mapping = {
            "tab-chat": lambda: self.switch_tab("chat"),
            "tab-life": lambda: self.switch_tab("life"),
            "tab-dna": lambda: self.switch_tab("dna"),
            "tab-tools": lambda: self.switch_tab("tools"),
            "life-start": self.start_life,
            "life-pause": self.toggle_life_pause,
            "life-stop": self.stop_life,
            "life-tick": self.tick_life_once,
            "life-refresh": self.refresh_life_view,
            "life-add-goal": lambda: self.prompt_life_item("goal", "add"),
            "life-complete-goal": lambda: self.prompt_life_item("goal", "done"),
            "life-add-commitment": lambda: self.prompt_life_item("commitment", "add"),
            "life-complete-commitment": lambda: self.prompt_life_item("commitment", "done"),
            "dna-new": self.new_dna_room,
            "dna-refresh": self.refresh_dna_rooms,
            "dna-propose": self.prompt_dna_propose,
            "dna-gap": self.prompt_dna_gap,
            "dna-archive": self.archive_dna_room,
            "dna-approve": lambda: self.decide_dna("approve"),
            "dna-reject": lambda: self.decide_dna("reject"),
            "dna-changes": lambda: self.decide_dna("changes"),
            "tools-run": self.query_one(ToolsPane).run_selected,
            "tools-refresh": self.query_one(ToolsPane).refresh_tools,
            "model-list": lambda: self.switch_model(""),
            "provider-pick": self.open_provider_picker,
            "apikey": self.prompt_api_key,
            "host-start": self.start_api_host,
            "host-stop": self.stop_api_host,
            "host-status": self.show_api_status,
            "copy-last": lambda: self.copy_last("answer"),
            "copy-prompt": lambda: self.copy_last("prompt"),
            "attach-file": self.prompt_attach_file,
            "workspace": self.prompt_workspace,
            "threads-list": self.list_host_threads,
            "threads-pick": self.prompt_thread_picker,
            "threads-resume": self.prompt_resume_thread,
            "status": lambda: self.handle_command("/status"),
            "help": self.action_help,
            "theme-toggle": self.action_toggle_theme,
            "clear": self.clear_session,
            "save": self.handle_command("/save"),
            "quit": self.exit,
        }
        action_fn = mapping.get(action)
        if action_fn is not None:
            action_fn()

    # -- host API server ------------------------------------------------

    def start_api_host(self) -> None:
        if self.host is not None:
            self.write_activity(
                f"[{M_WARN}]This TUI is already a host client; start the host on its own.[/]"
            )
            return
        if self.api_server is not None:
            self.write_activity(f"[{M_DIM}]API server is already running.[/]")
            return
        if self._life_running():
            self.write_activity(
                f"[{M_WARN}]Stop Life before starting the API server.[/]"
            )
            return
        self.write_activity(f"[{M_DIM}]Starting API server…[/]")
        self._start_api_worker()

    def _build_api_server(self, cfg: dict):
        from grid_api import (
            DEFAULT_THREAD_FILE,
            DEFAULT_TOKEN_FILE,
            GridAPIServer,
            ThreadStore,
            ensure_token,
        )

        api_cfg = cfg.get("api") or {}
        host = str(api_cfg.get("host") or "127.0.0.1")
        port = int(api_cfg.get("port") or 8771)
        token_path = Path(api_cfg.get("token_file") or DEFAULT_TOKEN_FILE)
        thread_path = Path(api_cfg.get("threads_file") or DEFAULT_THREAD_FILE)
        self._api_token_path = str(token_path)
        self._api_bind = f"{host}:{port}"
        return GridAPIServer(
            self.orchestrator,
            config=cfg,
            token=ensure_token(token_path),
            host=host,
            port=port,
            thread_store=ThreadStore(thread_path),
            dna_store=self.dna_store,
            enable_dna_wake=True,
            run_lock=self.run_lock,
        )

    def _init_dna_waker(self, cfg: dict) -> None:
        """Register the DNA wake listener without opening the HTTP port."""
        try:
            self.dna_waker = self._build_api_server(cfg)
        except Exception:
            self.dna_waker = None

    @work(thread=True, group="host-api")
    def _start_api_worker(self) -> None:
        try:
            from grid_agent import load_config

            cfg = load_config()
            server = self.dna_waker or self._build_api_server(cfg)
            if not server.start():
                raise RuntimeError(
                    f"could not bind {getattr(self, '_api_bind', 'the API port')}"
                )
            self.api_server = server
            try:
                self.call_from_thread(
                    self._api_started,
                    server.port,
                    getattr(self, "_api_token_path", "run/api_token"),
                )
            except RuntimeError:
                pass
        except Exception as exc:
            try:
                self.call_from_thread(self._api_failed, str(exc))
            except RuntimeError:
                pass

    def _api_started(self, port: int, token_path: str) -> None:
        self.write_chat(
            f"\n[{M_BRIGHT}]GRID API started[/] on "
            f"http://127.0.0.1:{port}/api/v1\n"
            f"[{M_DIM}]Desktop/Android can connect; token: {token_path}[/]\n"
        )
        self.refresh_status()

    def _api_failed(self, message: str) -> None:
        self.api_server = None
        self.write_chat(f"\n[{M_ERROR}]API server failed:[/] {message}\n")
        self.refresh_status()

    def stop_api_host(self) -> None:
        server = self.api_server
        if server is None:
            self.write_activity(f"[{M_DIM}]API server is not running.[/]")
            return
        try:
            server.stop()
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]API stop:[/] {exc}")
        self.api_server = None
        self.write_chat(f"\n[{M_DIM}]GRID API stopped.[/]\n")
        self.refresh_status()

    def show_api_status(self) -> None:
        if self.api_server is None:
            self.write_chat(f"[{M_DIM}]API server: stopped.[/]\n")
        else:
            self.write_chat(
                f"[{M_DIM}]API server:[/] http://127.0.0.1:"
                f"{self.api_server.port}/api/v1\n"
            )

    # -- slash completion -----------------------------------------------

    def completion_commands(self) -> dict[str, str]:
        commands = dict(TUI_COMMANDS)
        if (
            self.host is not None
            or self.dna_waker is not None
            or self.api_server is not None
        ):
            commands.update(HOST_ONLY_COMMANDS)
        try:
            from grid_subcommands import build_command_catalog

            tool_entries = []
            registry = (
                getattr(self.tools, "registry", {})
                if self.tools is not None
                else {}
            )
            for name, info in registry.items():
                tool_entries.append(
                    {"name": name, "description": str(info.get("desc") or "")}
                )
            for row in build_command_catalog(tool_entries):
                commands.setdefault(
                    str(row.get("name") or ""), str(row.get("description") or "")
                )
        except Exception as exc:
            note_swallowed(exc)
        return commands

    def completion_subcommands(self) -> dict[str, list[tuple[str, str]]]:
        subs = {
            command: list(rows)
            for command, rows in TUI_SUBCOMMANDS.items()
        }
        if (
            self.host is not None
            or self.dna_waker is not None
            or self.api_server is not None
        ):
            subs.update(
                {
                    command: list(rows)
                    for command, rows in STATIC_SUBCOMMANDS.items()
                }
            )
            subs.setdefault("/life", [])
            subs["/life"].extend(
                [
                    ("status", "Host Life status"),
                    ("log", "Recent Life activity"),
                    ("diary", "Life diary"),
                    ("goals", "Active goals"),
                    ("goal", "Add or complete a goal"),
                    ("commitments", "Open commitments"),
                    ("commitment", "Add or complete a commitment"),
                    ("identity", "Life identity"),
                ]
            )
            try:
                from grid_subcommands import SUBCOMMANDS

                for command, rows in SUBCOMMANDS.items():
                    key = f"/{command}"
                    existing = subs.setdefault(key, [])
                    seen = {name for name, _ in existing}
                    for row in rows:
                        name = str(row.get("name") or "")
                        if name and name not in seen:
                            existing.append(
                                (name, str(row.get("description") or ""))
                            )
                            seen.add(name)
            except Exception as exc:
                note_swallowed(exc)
        return subs

    def completion_options(self, value: str) -> list[tuple[str, str]]:
        value = str(value or "")
        if not value.startswith("/"):
            return []
        commands = self.completion_commands()
        if " " not in value:
            prefix = value.lower()
            return [
                (command, description)
                for command, description in commands.items()
                if command.startswith(prefix)
            ]
        parts = value.split(" ")
        command = parts[0].lower()
        subs = self.completion_subcommands().get(command, [])
        if len(parts) == 2:
            prefix = parts[1].lower()
            return [
                (f"{command} {name}", description)
                for name, description in subs
                if name.startswith(prefix)
            ]
        if len(parts) >= 3:
            try:
                from grid_subcommands import nested_subcommands_for

                nested = nested_subcommands_for(command, parts[1])
            except Exception:
                nested = []
            deeper = [
                (str(row.get("name") or ""), str(row.get("description") or ""))
                for row in nested
                if row.get("name")
            ]
            prefix = parts[2].lower()
            return [
                (f"{command} {parts[1]} {name}", description)
                for name, description in deeper
                if name.startswith(prefix)
            ]
        return []

    def update_completion(self, value: str) -> None:
        try:
            widget = self.query_one("#completion", Static)
        except Exception:
            return
        options = self.completion_options(value)
        if not options:
            widget.update("")
            widget.styles.display = "none"
            return
        lines = []
        for full, description in options[:22]:
            lines.append(f"  {full}   {description[:58]}")
        widget.update("\n".join(lines))
        widget.styles.display = "block"

    def on_input_changed(self, event: Input.Changed) -> None:
        if getattr(event.input, "id", None) == "composer":
            self.update_completion(event.value)

    def _tick_ui(self) -> None:
        if not self.ready:
            return
        if self.current_tab() == "dna":
            self._poll_dna_room()
            now = time.monotonic()
            if now - self.dna_list_polled_at >= 10:
                self.dna_list_polled_at = now
                self._poll_dna_room_list()
        if self.current_tab() == "life" or self._life_running():
            self.refresh_life_view()
        else:
            self.refresh_status()

    def on_tabbed_content_tab_activated(
        self, event: TabbedContent.TabActivated
    ) -> None:
        if event.tabbed_content.id != "tabs":
            return
        pane = event.pane
        pane_id = pane.id if pane is not None else ""
        if pane_id.startswith("tab-"):
            pane_id = pane_id[len("tab-"):]
        placeholder = self.query_one("#composer", Input)
        if pane_id == "chat":
            placeholder.placeholder = "Message GRID…"
        elif pane_id == "life":
            placeholder.placeholder = (
                "Life commands: /life start | stop | pause | resume | tick"
            )
            self.refresh_life_view()
        elif pane_id == "dna":
            placeholder.placeholder = (
                "Message the room…  @grid asks GRID · @opencode wakes OpenCode"
            )
            self.refresh_dna_rooms()
        elif pane_id == "tools":
            placeholder.placeholder = "Tools: filter in the panel · Ctrl+P palette"
            self.query_one(ToolsPane).refresh_tools()
        try:
            placeholder.focus()
        except Exception as exc:
            note_swallowed(exc)

    # -- Life ------------------------------------------------------------

    def _life_running(self) -> bool:
        return bool(self.life_thread is not None and self.life_thread.is_alive())

    def _restore_chat_tools(self) -> None:
        if self.tools is not None:
            self.tools.cancel_token = self.chat_cancel_token
            self.tools.policy = self.chat_policy

    def post_life(self, text: str) -> None:
        text = str(text or "").strip()
        if not text:
            return
        try:
            self.call_from_thread(self._post_life_ui, text)
        except RuntimeError:
            self._post_life_ui(text)

    def _post_life_ui(self, text: str) -> None:
        self.life_events.append(text)
        try:
            self.query_one(LifePane).add_event(text)
        except Exception as exc:
            note_swallowed(exc)

    def refresh_life_view(self) -> None:
        if self.host is not None:
            self._host_refresh_life()
            return
        try:
            pane = self.query_one(LifePane)
        except Exception:
            return
        if not self.ready or not self.tools or not self.tools.life:
            pane.set_summary("Life needs DuckDB and a local GRID runtime.")
            pane.set_running(False, False)
            return
        life = self.tools.life
        running = self._life_running()
        try:
            paused = bool(life.is_paused())
        except Exception:
            paused = False
        stopping = bool(running and self.life_stopping)
        state = "stopping" if stopping else (
            "paused" if paused else ("running" if running else "idle")
        )
        summary = f"State: {state}"
        if self.life_started_at and running:
            summary += f" · started {self.life_started_at}"
        summary += " · normal tools run; destructive actions are blocked in Life."
        pane.set_summary(summary)
        pane.set_running(running, paused, stopping)

        sections = {
            "status": life.status_text(),
            "goals": life.goals_text(),
            "diary": life.diary_text(5),
        }
        for name, text in sections.items():
            if self._life_cache.get(name) != text:
                self._life_cache[name] = text
                pane.set_section(name, text)
        self.refresh_status()

    @work(thread=True, group="host-life")
    def _host_refresh_life(self) -> None:
        if self.host_life_polling:
            return
        self.host_life_polling = True
        try:
            payload = self.host.life_status()
        except Exception as exc:
            payload = {"ok": False, "error": str(exc)}
        finally:
            self.host_life_polling = False
        try:
            self.call_from_thread(self._host_life_ready, payload)
        except RuntimeError:
            pass

    def _host_life_ready(self, payload: dict) -> None:
        try:
            pane = self.query_one(LifePane)
        except Exception:
            return
        if not payload.get("ok"):
            pane.set_summary(
                f"Host Life unavailable: {payload.get('error') or 'unknown error'}"
            )
            pane.set_running(False, False, allow_tick=False)
            return
        self.host_life = payload
        self.host_life_paused = bool(payload.get("paused"))
        running = bool(payload.get("running"))
        state = str(payload.get("status") or "idle")
        goal = str(payload.get("goal") or "").strip()
        summary = f"State: {state}"
        if goal:
            summary += f" · goal: {goal[:80]}"
        if payload.get("started_at") and running:
            summary += f" · started {payload['started_at']}"
        error = str(payload.get("error") or "").strip()
        if error:
            summary += f" · error: {error[:100]}"
        pane.set_summary(summary)
        pane.set_running(
            running, self.host_life_paused, state == "stopping", allow_tick=False
        )

        events = [str(item) for item in (payload.get("events") or [])]
        if events != self.host_life_events_cache:
            self.host_life_events_cache = events
            pane.set_events(events)
        sections = {
            "status": str(payload.get("status_text") or ""),
            "goals": str(payload.get("goals_text") or ""),
            "diary": str(payload.get("diary_text") or ""),
        }
        for name, text in sections.items():
            if self._life_cache.get(name) != text:
                self._life_cache[name] = text
                pane.set_section(name, text)
        self.refresh_status()

    def _host_life_action(self, action: str) -> None:
        self._host_life_action_worker(action)

    @work(thread=True, group="host-life-action")
    def _host_life_action_worker(self, action: str) -> None:
        try:
            payload = self.host.life_action(action)
            message = str(payload.get("message") or f"Life {action} requested.")
        except Exception as exc:
            message = f"[life error] {exc}"
        try:
            self.call_from_thread(self._host_life_action_done, message)
        except RuntimeError:
            pass

    def _host_life_action_done(self, message: str) -> None:
        self.post_life(message)
        self._host_refresh_life()

    def start_life(self) -> None:
        if self.host is not None:
            self._host_life_action("start")
            return
        if not self.ready or not self.tools or not self.tools.life:
            self.write_activity(f"[{M_WARN}]Life needs DuckDB and a local runtime.[/]")
            return
        if self.busy:
            self.write_activity(f"[{M_WARN}]Finish or cancel the chat run first.[/]")
            return
        if self.life_ticking:
            self.write_activity(f"[{M_WARN}]Wait for the heartbeat to finish.[/]")
            return
        if self.dna_decision_busy:
            self.write_activity(f"[{M_WARN}]Wait for the DNA decision to finish.[/]")
            return
        if self.api_server is not None:
            self.write_activity(
                f"[{M_WARN}]Stop the API server before starting Life here.[/]"
            )
            return
        if self._life_running():
            self.write_activity(f"[{M_DIM}]Life is already running.[/]")
            return
        try:
            from grid_agent import load_config
            from grid_awake import ResidentAutopilot, life_permissions

            self.life_events.clear()
            self.query_one(LifePane).clear_events()
            self.life_stop_event = threading.Event()
            permissions = life_permissions(
                (load_config().get("permissions") or {})
            )
            runner = ResidentAutopilot(
                self.tools.life,
                self.orchestrator,
                TuiLifeConsole(self),
                permissions=permissions,
                stop_event=self.life_stop_event,
                tools=self.tools,
                interval=20,
                idle_interval=60,
                quiet_hours=False,
                startup_grace=0,
                checkin_cycles=0,
                deliver_messages=True,
                farewell="Life stopped.",
                input_hint="Use the Life tab to stop.",
            )
            self.life_runner = runner
            self.life_started_at = datetime.now().strftime("%H:%M")
            self.life_stopping = False

            def _run() -> None:
                error = ""
                try:
                    runner.run(None)
                except Exception as exc:
                    error = str(exc)
                finally:
                    self.life_runner = None
                    self.life_thread = None
                    self.life_stop_event = None
                    self.life_stopping = False
                    self._restore_chat_tools()
                    try:
                        self.call_from_thread(self._life_stopped, error)
                    except RuntimeError:
                        pass

            thread = threading.Thread(
                target=_run,
                name="grid-tui-life",
                daemon=True,
            )
            self.life_thread = thread
            self.post_life("Life started. Normal work runs without prompts.")
            thread.start()
        except Exception as exc:
            self.post_life(f"[life error] {exc}")
            self.life_thread = None
            self.life_runner = None
            self._restore_chat_tools()
        self.refresh_life_view()

    def _life_stopped(self, error: str) -> None:
        if error:
            self.post_life(f"[life error] {error}")
        self.post_life("Life stopped. Chat is available again.")
        self.refresh_life_view()

    def stop_life(self) -> None:
        if self.host is not None:
            self._host_life_action("stop")
            return
        if not self._life_running():
            self.write_activity(f"[{M_DIM}]Life is not running.[/]")
            return
        self.life_stopping = True
        if self.life_stop_event is not None:
            self.life_stop_event.set()
        token = getattr(self.life_runner, "token", None)
        if token is not None:
            try:
                token.cancel()
            except Exception as exc:
                note_swallowed(exc)
        self.post_life("Stop requested; waiting for the current step to finish.")
        self.refresh_life_view()

    def toggle_life_pause(self) -> None:
        if self.host is not None:
            action = "resume" if self.host_life_paused else "pause"
            self._host_life_action(action)
            return
        if not self.tools or not self.tools.life:
            self.write_activity(f"[{M_WARN}]Life is unavailable.[/]")
            return
        try:
            paused = self.tools.life.is_paused()
            message = self.tools.life.set_paused(not paused)
            self.post_life(message)
        except Exception as exc:
            self.post_life(f"[life error] {exc}")
        self.refresh_life_view()

    def prompt_life_item(self, kind: str, action: str) -> None:
        if not self.ready:
            self.write_activity(f"[{M_WARN}]GRID is still starting.[/]")
            return
        if self._life_running() or (
            self.host is not None and self.host_life.get("running")
        ):
            self.write_activity(
                f"[{M_WARN}]Pause or stop Life before editing {kind}s.[/]"
            )
            return
        if action == "add":
            title = f"Add a Life {kind}"
            placeholder = f"{kind.title()} title"
        else:
            title = f"Complete a Life {kind}"
            placeholder = f"{kind.title()} id"
        self.push_screen(
            PromptScreen(title, placeholder),
            lambda value: self._apply_life_item(kind, action, value)
            if value
            else None,
        )

    def _apply_life_item(self, kind: str, action: str, value: str) -> None:
        value = str(value or "").strip()
        if not value:
            return
        if self.host is not None:
            self._host_command_worker(f"/life {kind} {action} {value}")
            self.set_timer(1.0, self.refresh_life_view)
            return
        if not self.tools or not self.tools.life:
            self.write_activity(f"[{M_WARN}]Life is unavailable.[/]")
            return
        try:
            if kind == "goal":
                message = (
                    self.tools.life.add_goal(value)
                    if action == "add"
                    else self.tools.life.complete_goal(value)
                )
            else:
                message = (
                    self.tools.life.add_commitment(value)
                    if action == "add"
                    else self.tools.life.complete_commitment(value)
                )
            self.post_life(str(message))
        except Exception as exc:
            self.post_life(f"[life error] {exc}")
        self.refresh_life_view()

    def tick_life_once(self) -> None:
        if self.host is not None:
            self.write_activity(
                f"[{M_WARN}]A manual heartbeat is only available in local mode; "
                "use Start/Stop in host mode.[/]"
            )
            return
        if not self.ready or not self.tools or not self.tools.life:
            self.write_activity(f"[{M_WARN}]Life is unavailable.[/]")
            return
        if self._life_running():
            self.write_activity(f"[{M_DIM}]Stop Life before waking it manually.[/]")
            return
        if self.life_ticking:
            self.write_activity(f"[{M_WARN}]A heartbeat is already running.[/]")
            return
        self.life_ticking = True
        self.post_life("Manual heartbeat requested…")
        self._tick_life_worker()

    @work(thread=True, group="life-tick")
    def _tick_life_worker(self) -> None:
        try:
            with self.run_lock:
                result = self.tools.life.tick(manual=True, work_goals=True)
            summary = str(result.get("summary") or "Heartbeat complete.")
            detail = str(result.get("detail") or "").strip()
            self.post_life(summary)
            if detail:
                for line in detail.splitlines():
                    if line.strip():
                        self.post_life(line.strip())
        except Exception as exc:
            self.post_life(f"[life error] {exc}")
        finally:
            try:
                self.call_from_thread(self._tick_life_done)
            except RuntimeError:
                pass

    def _tick_life_done(self) -> None:
        self.life_ticking = False
        self.refresh_life_view()

    # -- DNA -------------------------------------------------------------

    def _ensure_dna_store(self):
        if self.dna_store is None:
            try:
                from grid_dna import DnaStore
                self.dna_store = DnaStore()
            except Exception as exc:
                self.write_activity(f"[{M_ERROR}]DNA unavailable:[/] {exc}")
        return self.dna_store

    @work(thread=True, group="host-dna")
    def _host_refresh_dna_rooms(self) -> None:
        try:
            payload = self.host.dna_rooms()
            rooms = list(payload.get("rooms") or [])
            selected = self.dna_room_id
            ids = [str(room.get("id") or "") for room in rooms]
            if selected not in ids:
                selected = ids[0] if ids else ""
            self.call_from_thread(self._host_rooms_ready, rooms, selected)
        except Exception as exc:
            try:
                self.call_from_thread(
                    self._host_dna_error, f"Could not load DNA rooms: {exc}"
                )
            except RuntimeError:
                pass

    def _host_rooms_ready(self, rooms: list[dict], selected: str) -> None:
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        self.dna_rooms = rooms
        self.dna_label = f"{len(rooms)} rooms"
        options = [
            (
                str(room.get("id") or ""),
                f"[{_status_color(room.get('status'))}]"
                f"{escape(room.get('status') or 'idle')}[/] · "
                f"{escape((room.get('title') or 'room')[:22])}",
            )
            for room in rooms
        ]
        pane.set_rooms(options, selected)
        if selected:
            self.open_dna_room(selected)
        else:
            self.dna_room_id = ""
            self.dna_room = None
            self.dna_messages = []
            pane.set_room_title("No DNA rooms on the host.")
            pane.set_transcript("Create a room to start a DNA conversation.")
            self._host_sync_proposals()
        self.refresh_status()

    @work(thread=True, group="host-dna")
    def _host_open_dna_room(self, room_id: str) -> None:
        try:
            payload = self.host.dna_room(room_id)
            room = payload.get("room") or {}
            messages = list(payload.get("messages") or [])
            self.call_from_thread(self._host_room_ready, room, messages)
        except Exception as exc:
            try:
                self.call_from_thread(
                    self._host_dna_error, f"Could not open the DNA room: {exc}"
                )
            except RuntimeError:
                pass

    def _host_room_ready(self, room: dict, messages: list[dict]) -> None:
        self._apply_dna_room(room, messages)
        self._host_sync_proposals()

    def _apply_dna_room(self, room: dict, messages: list[dict]) -> None:
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        incoming_id = str(room.get("id") or self.dna_room_id)
        if incoming_id != self.dna_room_id:
            self.dna_last_message_id = 0
        self.dna_room_id = incoming_id
        self.dna_room = room
        self.dna_messages = messages
        if messages:
            try:
                self.dna_last_message_id = max(
                    self.dna_last_message_id,
                    max(int(message.get("id") or 0) for message in messages),
                )
            except Exception as exc:
                note_swallowed(exc)
        pane.set_room_title(
            f"{room.get('title') or self.dna_room_id} · "
            f"{room.get('status') or 'idle'} · {len(messages)} message(s)"
        )
        transcript = _format_dna_messages(messages)
        pane.set_transcript(
            transcript if transcript.plain else "No messages in this room yet."
        )
        self.refresh_status()

    def _host_sync_proposals(self) -> None:
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        proposals: dict[str, dict] = {}
        for message in self.dna_messages:
            meta = message.get("meta") or {}
            if not isinstance(meta, dict):
                continue
            proposal_id = str(meta.get("proposal_id") or "")
            if not proposal_id:
                continue
            entry = proposals.setdefault(
                proposal_id,
                {
                    "id": proposal_id,
                    "room_id": self.dna_room_id,
                    "status": "proposed",
                    "report": {},
                },
            )
            kind = str(message.get("kind") or "")
            if kind == "proposal":
                files = meta.get("files")
                tests = meta.get("tests")
                tests_text = str(tests).strip().lower() if tests is not None else ""
                entry["report"] = {
                    "name": str(meta.get("name") or proposal_id),
                    "kind": str(meta.get("kind") or "skill"),
                    "tests": {
                        "ok": tests is True
                        or tests_text in ("pass", "passed", "ok")
                        or tests_text.startswith("pass")
                    },
                    "files": files if isinstance(files, dict) else {},
                    "file_count": files if isinstance(files, int) else 0,
                }
            elif kind == "changes":
                entry["status"] = "changes_requested"
            elif kind == "approval":
                entry["status"] = "adopted" if meta.get("approved") else "rejected"
            elif kind == "verification" and not meta.get("ok"):
                entry["status"] = "failed"
        rows = sorted(
            proposals.values(),
            key=lambda item: (
                0 if item.get("status") == "proposed" else 1,
                item.get("id") or "",
            ),
        )
        self.dna_proposals = rows
        options = [
            (
                str(item.get("id") or ""),
                f"[{_status_color(item.get('status'))}]"
                f"{escape(item.get('status') or '?')}[/] · "
                f"{escape(((item.get('report') or {}).get('name') or item.get('id') or '')[:24])}",
            )
            for item in rows
        ]
        selected = self.dna_selected_proposal
        if not any(pid == selected for pid, _label in options):
            selected = options[0][0] if options else ""
        pane.set_proposals(options, selected)
        if selected:
            self.select_dna_proposal(selected)
        else:
            self.dna_selected_proposal = ""
            pane.set_proposal_detail("No proposals in this room.")
            pane.set_proposal_actions(False)

    def _host_dna_error(self, message: str) -> None:
        self.write_activity(f"[{M_ERROR}]{message}[/]")
        try:
            self.query_one(DnaPane).set_room_title(message[:160])
        except Exception as exc:
            note_swallowed(exc)

    def refresh_dna_rooms(self) -> None:
        if self.host is not None:
            self._host_refresh_dna_rooms()
            return
        store = self._ensure_dna_store()
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        if store is None:
            pane.set_room_title("DNA is unavailable.")
            return
        try:
            rooms = store.list_rooms(include_archived=False)
        except Exception as exc:
            pane.set_room_title(f"DNA error: {exc}")
            return
        self.dna_rooms = rooms
        self.dna_label = f"{len(rooms)} rooms"
        options = [
            (
                str(room.get("id") or ""),
                f"[{_status_color(room.get('status'))}]"
                f"{escape(room.get('status') or 'idle')}[/] · "
                f"{escape((room.get('title') or 'room')[:22])}",
            )
            for room in rooms
        ]
        selected = self.dna_room_id
        if not any(room_id == selected for room_id, _label in options):
            selected = options[0][0] if options else ""
        pane.set_rooms(options, selected)
        if selected:
            self.open_dna_room(selected)
        else:
            self.dna_room_id = ""
            self.dna_room = None
            self.dna_messages = []
            pane.set_room_title("No DNA rooms yet.")
            pane.set_transcript("Create a room to start a DNA conversation.")
        self.refresh_dna_proposals()
        self.refresh_status()

    def open_dna_room(self, room_id: str) -> None:
        if self.host is not None:
            self._host_open_dna_room(room_id)
            return
        store = self._ensure_dna_store()
        if store is None or not room_id:
            return
        try:
            room, messages = store.get_room(room_id, 0)
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]DNA room:[/] {exc}")
            return
        self._apply_dna_room(room, messages)

    def prompt_dna_propose(self) -> None:
        if not self.dna_room_id:
            self.write_activity(
                f"[{M_WARN}]Open a DNA room before proposing a skill.[/]"
            )
            return
        if self.host is not None:
            worker = self._host_dna_propose_worker
        elif self.dna_waker is not None:
            worker = self._local_dna_propose_worker
        else:
            self.write_activity(
                f"[{M_WARN}]DNA propose is unavailable; restart GRID or use /host start.[/]"
            )
            return
        self.push_screen(
            PromptScreen(
                "Propose a skill",
                "What should OpenCode build or improve?",
            ),
            lambda request: worker(self.dna_room_id, request)
            if request
            else None,
        )

    @work(thread=True, group="local-dna-propose")
    def _local_dna_propose_worker(self, room_id: str, request: str) -> None:
        try:
            code, payload = self.dna_waker._dna_propose(
                room_id, {"request": request}
            )
            if code not in (200, 202):
                raise RuntimeError(
                    str(payload.get("error") or f"HTTP {code}")
                )
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    @work(thread=True, group="host-dna-propose")
    def _host_dna_propose_worker(self, room_id: str, request: str) -> None:
        try:
            self.host.dna_propose(room_id, request)
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    def prompt_dna_gap(self) -> None:
        if not self.dna_room_id:
            self.write_activity(
                f"[{M_WARN}]Open a DNA room before posting a gap.[/]"
            )
            return
        if self.host is not None:
            worker = self._host_dna_gap_worker
        elif self.dna_waker is not None:
            worker = self._local_dna_gap_worker
        else:
            self.write_activity(
                f"[{M_WARN}]DNA gaps are unavailable; restart GRID or use /host start.[/]"
            )
            return
        self.push_screen(
            GapScreen(),
            lambda payload: worker(self.dna_room_id, payload)
            if payload
            else None,
        )

    @work(thread=True, group="local-dna-gap")
    def _local_dna_gap_worker(self, room_id: str, payload: Optional[dict]) -> None:
        if not payload:
            return
        try:
            code, response = self.dna_waker._dna_gap(
                room_id,
                {
                    "task": payload.get("task", ""),
                    "expected": payload.get("expected", ""),
                    "actual": payload.get("actual", ""),
                    "suggested_help": payload.get("suggested_help", ""),
                    "tool": payload.get("tool_name", ""),
                    "attempts": 0,
                    "evidence": "",
                    "auto": False,
                    "wake": True,
                },
            )
            if code not in (200, 202):
                raise RuntimeError(
                    str(response.get("error") or f"HTTP {code}")
                )
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    @work(thread=True, group="host-dna-gap")
    def _host_dna_gap_worker(self, room_id: str, payload: Optional[dict]) -> None:
        if not payload:
            return
        try:
            self.host.dna_gap(
                room_id,
                {
                    "task": payload.get("task", ""),
                    "expected": payload.get("expected", ""),
                    "actual": payload.get("actual", ""),
                    "suggested_help": payload.get("suggested_help", ""),
                    "tool": payload.get("tool_name", ""),
                    "attempts": 0,
                    "evidence": "",
                    "auto": False,
                    "wake": True,
                },
            )
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    def send_dna_message(self, text: str) -> None:
        text = str(text or "").strip()
        room_id = self.dna_room_id
        if not room_id:
            self.write_activity(f"[{M_WARN}]Select a DNA room first.[/]")
            return
        if not text:
            return
        if re.search(r"@grid\b", text, re.IGNORECASE):
            self.ask_dna_room(text)
            return
        if self.host is not None:
            self._host_dna_send_worker(room_id, text)
            return
        store = self._ensure_dna_store()
        if store is None:
            return
        try:
            store.add_message(room_id, "user", "chat", text)
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]DNA send:[/] {exc}")
            return
        if re.search(r"@?opencode\b", text, re.IGNORECASE):
            if self.dna_waker is None:
                self.write_activity(
                    f"[{M_WARN}]OpenCode wake is unavailable. "
                    "Start it with /host start or use host mode.[/]"
                )
            else:
                self.write_activity(f"[{M_DIM}]OpenCode wake requested.[/]")
        self.open_dna_room(room_id)

    @work(thread=True, group="host-dna-send")
    def _host_dna_send_worker(self, room_id: str, text: str) -> None:
        try:
            self.host.dna_add_message(
                room_id, "user", "chat", text
            )
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    def _dna_after_send(self, room_id: str, error: str) -> None:
        if error:
            self.write_activity(f"[{M_ERROR}]DNA send:[/] {error}")
            return
        self.open_dna_room(room_id)
        self.write_activity(f"[{M_DIM}]DNA message sent.[/]")

    def ask_dna_room(self, text: str) -> None:
        text = str(text or "").strip()
        if not self.dna_room_id or not text:
            return
        if self.host is not None:
            self._host_dna_ask_worker(self.dna_room_id, text)
            return
        if self.dna_waker is None:
            self.write_activity(
                f"[{M_WARN}]Ask GRID is unavailable; restart GRID or start /host.[/]"
            )
            return
        self._local_dna_ask_worker(self.dna_room_id, text)

    @work(thread=True, group="local-dna-ask")
    def _local_dna_ask_worker(self, room_id: str, text: str) -> None:
        try:
            code, payload = self.dna_waker._dna_ask(
                room_id, {"prompt": text}
            )
            if code not in (200, 202):
                raise RuntimeError(
                    str(payload.get("error") or f"HTTP {code}")
                )
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    @work(thread=True, group="host-dna-ask")
    def _host_dna_ask_worker(self, room_id: str, text: str) -> None:
        try:
            self.host.dna_ask(room_id, text)
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    def _poll_dna_room(self) -> None:
        if self.dna_polling or not self.dna_room_id:
            return
        self.dna_polling = True
        self._dna_poll_worker(self.dna_room_id)

    @work(thread=True, group="dna-poll")
    def _dna_poll_worker(self, room_id: str) -> None:
        room = None
        messages = []
        try:
            if self.host is not None:
                payload = self.host.dna_room(room_id)
                room = payload.get("room") or {}
                messages = list(payload.get("messages") or [])
            else:
                store = self._ensure_dna_store()
                if store is not None:
                    room, messages = store.get_room(room_id, 0)
        except Exception:
            room = None
        finally:
            self.dna_polling = False
        if not room or room_id != self.dna_room_id:
            return
        latest = 0
        try:
            latest = max(int(message.get("id") or 0) for message in messages)
        except ValueError:
            latest = 0
        if latest <= self.dna_last_message_id:
            return
        try:
            self.call_from_thread(self._dna_poll_ready, room, messages)
        except RuntimeError:
            pass

    def _dna_poll_ready(self, room: dict, messages: list[dict]) -> None:
        self._apply_dna_room(room, messages)
        if self.host is not None:
            self._host_sync_proposals()
        else:
            self.refresh_dna_proposals()

    def _poll_dna_room_list(self) -> None:
        self._dna_room_list_worker()

    @work(thread=True, group="dna-room-list")
    def _dna_room_list_worker(self) -> None:
        try:
            if self.host is not None:
                payload = self.host.dna_rooms()
                rooms = list(payload.get("rooms") or [])
            else:
                store = self._ensure_dna_store()
                rooms = store.list_rooms(include_archived=False) if store else []
        except Exception:
            return
        try:
            self.call_from_thread(self._dna_room_list_ready, rooms)
        except RuntimeError:
            pass

    def _dna_room_list_ready(self, rooms: list[dict]) -> None:
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        self.dna_rooms = rooms
        self.dna_label = f"{len(rooms)} rooms"
        options = [
            (
                str(room.get("id") or ""),
                f"[{_status_color(room.get('status'))}]"
                f"{escape(room.get('status') or 'idle')}[/] · "
                f"{escape((room.get('title') or 'room')[:22])}",
            )
            for room in rooms
        ]
        selected = self.dna_room_id
        if not any(room_id == selected for room_id, _label in options):
            selected = ""
        pane.set_rooms(options, selected)
        self.refresh_status()

    def new_dna_room(self) -> None:
        default = f"DNA room {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        self.push_screen(
            PromptScreen("New DNA room", "Room title", default=default),
            self._create_dna_room,
        )

    def _create_dna_room(self, title: Optional[str]) -> None:
        if not title:
            return
        if self.host is not None:
            self._host_create_dna_room(title)
            return
        store = self._ensure_dna_store()
        if store is None:
            return
        try:
            room = store.create_room(title)
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]DNA create:[/] {exc}")
            return
        self.dna_room_id = room.get("id", "")
        self.write_activity(f"[{M_DIM}]DNA room created:[/] {room.get('title')}")
        self.refresh_dna_rooms()

    def archive_dna_room(self) -> None:
        room_id = self.dna_room_id
        if not room_id:
            self.write_activity(f"[{M_DIM}]Select a DNA room first.[/]")
            return
        title = (self.dna_room or {}).get("title") or room_id
        self.push_screen(
            ConfirmScreen(
                f"Archive DNA room '{title}'?\n"
                "It will be hidden from the room list; files stay on disk.",
                danger=False,
            ),
            lambda confirmed: self._archive_dna_room(room_id) if confirmed else None,
        )

    def _archive_dna_room(self, room_id: str) -> None:
        if self.host is not None:
            self._host_archive_dna_room(room_id)
            return
        store = self._ensure_dna_store()
        if store is None:
            return
        try:
            store.archive_room(room_id, True)
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]DNA archive:[/] {exc}")
            return
        if self.dna_room_id == room_id:
            self.dna_room_id = ""
        self.write_activity(f"[{M_DIM}]DNA room archived.[/]")
        self.refresh_dna_rooms()

    def refresh_dna_proposals(self) -> None:
        if self.host is not None:
            self._host_sync_proposals()
            return
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        try:
            from grid_dna_skills import STAGING_DIR, load_proposal

            proposals = []
            for path in STAGING_DIR.glob("prop-*/proposal.json"):
                try:
                    proposals.append(load_proposal(path.parent.name))
                except Exception:
                    continue
        except Exception:
            proposals = []
        proposals.sort(
            key=lambda item: (
                0 if item.get("status") == "proposed" else 1,
                str(item.get("decided_at") or ""),
            )
        )
        self.dna_proposals = proposals
        options = []
        for proposal in proposals:
            report = proposal.get("report") or {}
            name = report.get("name") or proposal.get("id")
            options.append(
                (
                    str(proposal.get("id") or ""),
                    f"[{_status_color(proposal.get('status'))}]"
                    f"{escape(proposal.get('status') or '?')}[/] · "
                    f"{escape(name[:24])}",
                )
            )
        selected = self.dna_selected_proposal
        if not any(pid == selected for pid, _label in options):
            selected = options[0][0] if options else ""
        pane.set_proposals(options, selected)
        if selected:
            self.select_dna_proposal(selected)
        else:
            self.dna_selected_proposal = ""
            pane.set_proposal_detail("No Level 2 proposals in staging.")
            pane.set_proposal_actions(False)

    def select_dna_proposal(self, proposal_id: str) -> None:
        proposal = next(
            (item for item in self.dna_proposals if item.get("id") == proposal_id),
            None,
        )
        pane = self.query_one(DnaPane)
        if proposal is None:
            self.dna_selected_proposal = ""
            pane.set_proposal_detail("Proposal not found.")
            pane.set_proposal_actions(False)
            return
        self.dna_selected_proposal = proposal_id
        report = proposal.get("report") or {}
        tests = report.get("tests") or {}
        files = report.get("files") or {}
        detail = (
            f"{report.get('name') or proposal_id} · "
            f"{proposal.get('status') or '?'}"
        )
        if tests:
            detail += f" · tests {'pass' if tests.get('ok') else 'fail'}"
        file_count = report.get("file_count") or len(files)
        if file_count:
            detail += f" · {file_count} file(s)"
        pane.set_proposal_detail(detail)
        pane.set_proposal_actions(proposal.get("status") == "proposed")

    def show_dna_diff(self) -> None:
        proposal_id = self.dna_selected_proposal
        if not proposal_id:
            self.write_activity(f"[{M_DIM}]Select a proposal first.[/]")
            return
        self.write_activity(f"[{M_DIM}]Loading diff:[/] {proposal_id}")
        self._dna_diff_worker(proposal_id)

    @work(thread=True, group="dna-diff")
    def _dna_diff_worker(self, proposal_id: str) -> None:
        try:
            if self.host is not None:
                payload = self.host.dna_diff(proposal_id)
            else:
                from types import SimpleNamespace

                from grid_api import GridAPIServer

                code, payload = GridAPIServer._dna_diff(
                    SimpleNamespace(), proposal_id
                )
                if code != 200:
                    raise RuntimeError(
                        str(payload.get("error") or "diff failed")
                    )
            files = list(payload.get("files") or [])
            chunks = []
            for entry in files:
                path = str(entry.get("path") or "file")
                diff = str(entry.get("diff") or "(no changes)")
                marker = "new" if entry.get("new") else "modified"
                chunks.append(f"=== {path} ({marker}) ===\n{diff}")
            text = "\n\n".join(chunks) or "No diff entries."
            title = f"Diff · {payload.get('name') or proposal_id}"
        except Exception as exc:
            text = f"Could not load diff: {exc}"
            title = f"Diff · {proposal_id}"
        try:
            self.call_from_thread(self._show_diff_screen, title, text)
        except RuntimeError:
            pass

    def _show_diff_screen(self, title: str, text: str) -> None:
        self.push_screen(TextViewerScreen(title, text))

    def decide_dna(self, decision: str) -> None:
        if self._life_running() or (
            self.host is not None and self.host_life.get("running")
        ):
            self.write_activity(
                f"[{M_WARN}]Stop Life before approving or rejecting DNA changes.[/]"
            )
            return
        proposal_id = self.dna_selected_proposal
        if not proposal_id or self.dna_decision_busy:
            self.write_activity(f"[{M_DIM}]Select a proposed DNA change first.[/]")
            return
        proposal = next(
            (item for item in self.dna_proposals if item.get("id") == proposal_id),
            None,
        )
        if proposal is None or proposal.get("status") != "proposed":
            self.write_activity(f"[{M_DIM}]That proposal is not pending.[/]")
            return
        report = proposal.get("report") or {}
        name = report.get("name") or proposal_id
        if decision == "changes":
            self.push_screen(
                PromptScreen(
                    f"Request changes for {name}",
                    "Notes for the next iteration (optional)",
                ),
                lambda notes: self._start_dna_decision(proposal_id, decision, notes or ""),
            )
            return
        if decision == "approve":
            message = (
                f"Approve '{name}' and apply it as a Level 2 skill?\n\n"
                f"Tests: {'pass' if (report.get('tests') or {}).get('ok') else 'unknown'}\n"
                "This writes skill files and records a genome generation."
            )
        else:
            message = f"Reject '{name}'? The proposal will not be applied."
        self.push_screen(
            ConfirmScreen(message, danger=decision == "approve"),
            lambda confirmed: self._start_dna_decision(proposal_id, decision, "")
            if confirmed
            else None,
        )

    def _start_dna_decision(
        self, proposal_id: str, decision: str, notes: str
    ) -> None:
        if self.dna_decision_busy:
            return
        self.dna_decision_busy = True
        self.write_activity(
            f"[{M_DIM}]DNA {decision}:[/] {proposal_id}"
        )
        if self.host is not None:
            self._host_decision_worker(proposal_id, decision, notes)
        else:
            self._dna_decision_worker(proposal_id, decision, notes)

    @work(thread=True, group="host-dna")
    def _host_create_dna_room(self, title: str) -> None:
        try:
            payload = self.host.dna_create(title)
            room = payload.get("room") or {}
            message = f"DNA room created: {room.get('title') or title}"
            self.dna_room_id = str(room.get("id") or "")
        except Exception as exc:
            message = f"[DNA error] {exc}"
        try:
            self.call_from_thread(self._host_dna_created, message)
        except RuntimeError:
            pass

    def _host_dna_created(self, message: str) -> None:
        self.write_activity(f"[{M_DIM}]{message}[/]")
        self._host_refresh_dna_rooms()

    @work(thread=True, group="host-dna")
    def _host_archive_dna_room(self, room_id: str) -> None:
        try:
            self.host.dna_archive(room_id)
            message = "DNA room archived."
            self.dna_room_id = ""
        except Exception as exc:
            message = f"[DNA error] {exc}"
        try:
            self.call_from_thread(self._host_dna_created, message)
        except RuntimeError:
            pass

    @work(thread=True, group="host-dna-decision")
    def _host_decision_worker(
        self, proposal_id: str, decision: str, notes: str
    ) -> None:
        try:
            payload = self.host.dna_decision(proposal_id, decision, notes)
            result = str(
                payload.get("status")
                or payload.get("generation")
                or payload.get("error")
                or "done"
            )
        except Exception as exc:
            result = f"error: {exc}"
        try:
            self.call_from_thread(
                self._host_decision_done, proposal_id, result
            )
        except RuntimeError:
            pass

    def _host_decision_done(self, proposal_id: str, result: str) -> None:
        self.dna_decision_busy = False
        self.write_activity(f"[{M_DIM}]DNA decision:[/] {proposal_id} → {result}")
        self._host_refresh_dna_rooms()

    @work(thread=True, group="dna-decision")
    def _dna_decision_worker(
        self, proposal_id: str, decision: str, notes: str
    ) -> None:
        try:
            from types import SimpleNamespace

            from grid_api import GridAPIServer

            # Reuse the API's decision path so the TUI and desktop cannot
            # drift. That method only needs the DNA store and the live Tools.
            stub = SimpleNamespace(
                dna=self.dna_store,
                runtime=SimpleNamespace(Tools=self.tools),
            )
            code, payload = GridAPIServer._dna_decision(
                stub,
                proposal_id,
                decision,
                {"notes": notes, "approver": "tui"},
            )
            result = str(payload.get("status") or payload.get("error") or code)
        except Exception as exc:
            result = f"error: {exc}"
        try:
            self.call_from_thread(self._dna_decision_done, proposal_id, result)
        except RuntimeError:
            pass

    def _dna_decision_done(self, proposal_id: str, result: str) -> None:
        self.dna_decision_busy = False
        self.write_activity(f"[{M_DIM}]DNA decision:[/] {proposal_id} → {result}")
        self.refresh_dna_rooms()
        self.query_one(ToolsPane).refresh_tools()

    # -- Tools -----------------------------------------------------------

    def prompt_tool_run(self, name: str, input_desc: str) -> None:
        if self.busy:
            self.write_activity(f"[{M_WARN}]Finish or cancel the chat run first.[/]")
            return
        if self.life_ticking:
            self.write_activity(f"[{M_WARN}]Wait for the heartbeat to finish.[/]")
            return
        if self._life_running() or (
            self.host is not None and self.host_life.get("running")
        ):
            self.write_activity(f"[{M_WARN}]Stop Life before running tools manually.[/]")
            return
        if self.dna_decision_busy:
            self.write_activity(f"[{M_WARN}]Wait for the DNA decision to finish.[/]")
            return
        self.push_screen(
            PromptScreen(
                f"Run tool: {name}",
                input_desc or "Tool input (optional)",
            ),
            lambda value: self.run_tool(name, value or ""),
        )

    def run_tool(self, name: str, tool_input: str) -> None:
        if self.host is not None:
            risk = classify_tool(name)
            if risk != "read":
                label = RISK_LABELS.get(risk, risk)
                self.push_screen(
                    ConfirmScreen(
                        f"Run '{name}' on the host?\n\n"
                        f"Risk: {label}\n"
                        f"Input: {tool_input[:500]}",
                        danger=risk in ("dangerous", "local_write"),
                    ),
                    lambda ok: self._start_host_tool(name, tool_input)
                    if ok
                    else None,
                )
                return
        self.post_activity(
            f"[{M_BLUE}]Tool:[/] {name}  {tool_input[:160]}", reveal=True
        )
        if self.host is not None:
            self._host_tool_worker(name, tool_input, False)
        else:
            self._run_tool_worker(name, tool_input)

    def _start_host_tool(self, name: str, tool_input: str) -> None:
        self.post_activity(
            f"[{M_BLUE}]Tool:[/] {name}  {tool_input[:160]}", reveal=True
        )
        self._host_tool_worker(name, tool_input, True)

    @work(thread=True, group="host-tool-run")
    def _host_tool_worker(
        self, name: str, tool_input: str, approve: bool
    ) -> None:
        try:
            payload = self.host.run_tool(name, tool_input, approve=approve)
            result = str(payload.get("result") or "")
        except Exception as exc:
            result = f"[error] {exc}"
        try:
            self.call_from_thread(self._tool_finished, name, result)
        except RuntimeError:
            pass

    @work(thread=True, group="tool-run")
    def _run_tool_worker(self, name: str, tool_input: str) -> None:
        try:
            result = self.tools.safe_execute(name, tool_input)
        except Exception as exc:
            result = f"[error] {exc}"
        try:
            self.call_from_thread(self._tool_finished, name, result)
        except RuntimeError:
            pass

    def _tool_finished(self, name: str, result: str) -> None:
        self._tool_card(name, "", result)
        try:
            self.query_one(ToolsPane).show_result(f"{name}\n\n{result}")
        except Exception as exc:
            note_swallowed(exc)
        self.refresh_status()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "composer":
            return
        text = event.value.strip()
        self.query_one("#composer", Input).value = ""
        self.update_completion("")
        if not text:
            return
        if text.startswith("/"):
            self.handle_command(text)
            return
        tab = self.current_tab()
        if tab == "dna":
            if not self.ready:
                self.write_activity(f"[{M_WARN}]GRID is not ready yet.[/]")
                return
            self.send_dna_message(text)
            return
        if tab != "chat":
            self.write_activity(
                f"[{M_WARN}]Switch to Chat or DNA to send a message, "
                "or use a /command.[/]"
            )
            return
        if self._maybe_attach_path(text):
            return
        if not self.ready:
            self.write_activity(f"[{M_WARN}]GRID is not ready yet.[/]")
            return
        if self.host is None and self._life_running():
            self.write_activity(
                f"[{M_WARN}]Life is running.[/] Stop it from the Life tab "
                "(Ctrl+P → Life: stop) before chatting."
            )
            return
        if self.busy:
            if self.host is not None and callable(getattr(self.host, "steer", None)):
                self.write_activity(f"[{M_WARN}]Steering queued:[/] {text[:100]}")
                self._host_steer_worker(text)
                return
            self.queue.append(text)
            self.write_activity(f"[{M_WARN}]Queued:[/] {text[:100]}")
            return
        self.start_prompt(text)

    def handle_command(self, command: str) -> None:
        name = command.split(None, 1)[0].lower()
        if name == "/?":
            name = "/help"
        if name in ("/quit", "/exit"):
            self.exit()
        elif name in ("/back", "/menu"):
            self.switch_tab("chat")
        elif name == "/clear":
            self.clear_session()
        elif name == "/save":
            if self.host is not None:
                self.write_chat(f"[{M_DIM}]The host stores threads automatically.[/]\n")
            else:
                self._save_memory()
                self.write_chat(f"[{M_DIM}]Memory saved.[/]\n")
        elif name == "/help":
            self.action_help()
        elif name == "/status":
            self.refresh_status()
            turns = len(self.memory.history) // 2 if self.memory else 0
            mode = "host" if self.host is not None else "local"
            thread = f" · thread {self.host_thread_id}" if self.host else ""
            self.write_chat(
                f"[{M_DIM}]Mode:[/] {mode}{thread}\n"
                f"[{M_DIM}]Model:[/] {getattr(self.backend, 'model', '?')}\n"
                f"[{M_DIM}]Backend:[/] {getattr(self.backend, 'type', '?')}\n"
                f"[{M_DIM}]Tools:[/] {len(self.tools.registry) if self.tools else 0}\n"
                f"[{M_DIM}]Working dir:[/] {self.workspace}\n"
                f"[{M_DIM}]Config:[/] {Path('config.json').resolve()}\n"
                f"[{M_DIM}]Turns:[/] {turns}\n"
                f"[{M_DIM}]Queue:[/] {len(self.queue)}\n"
            )
        elif name in ("/cwd", "/cd"):
            target = command.partition(" ")[2].strip()
            if name == "/cwd" or not target:
                self.write_chat(
                    f"\n[{M_DIM}]Working directory:[/] {self.workspace}\n"
                )
            else:
                self.set_workspace(target)
        elif name == "/model":
            if not self.ready:
                self.write_activity(f"[{M_WARN}]GRID is still starting.[/]")
            elif self.busy:
                self.write_activity(f"[{M_WARN}]Finish or cancel the current run first.[/]")
            else:
                self.switch_model(command[len("/model"):].strip())
        elif name == "/provider":
            provider_id = command[len("/provider"):].strip().lower()
            if provider_id and self._provider_info(provider_id):
                self._provider_chosen(provider_id)
            elif provider_id:
                self.write_activity(
                    f"[{M_WARN}]Unknown provider:[/] {provider_id}"
                )
                self.open_provider_picker()
            else:
                self.open_provider_picker()
        elif name == "/copy":
            kind = command[len("/copy"):].strip().lower()
            self.copy_last("prompt" if kind in ("prompt", "question") else "answer")
        elif name == "/attach":
            value = command[len("/attach"):].strip().strip('"')
            if value:
                self.attach_file(value)
            else:
                self.prompt_attach_file()
        elif name == "/host":
            sub = command[len("/host"):].strip().lower()
            if sub == "start":
                self.start_api_host()
            elif sub == "stop":
                self.stop_api_host()
            else:
                self.show_api_status()
        elif name == "/apikey":
            key = command[len("/apikey"):].strip()
            if not key:
                self.prompt_api_key()
            else:
                try:
                    from grid_api import API_KEY_FIELDS

                    known = key in API_KEY_FIELDS
                except Exception:
                    known = False
                if known:
                    self._prompt_api_key_value(key)
                else:
                    self.write_activity(f"[{M_WARN}]Unknown API key:[/] {key}")
                    self.prompt_api_key()
        elif name == "/cancel":
            if self.busy and self.host is not None:
                try:
                    self.host.cancel()
                except Exception as exc:
                    note_swallowed(exc)
                self.write_activity(f"[{M_WARN}]Cancelling the host run…[/]")
            elif self.busy and self.chat_cancel_token is not None:
                self.chat_cancel_token.cancel()
                self.write_activity(f"[{M_WARN}]Cancelling after the current step…[/]")
            else:
                self.write_activity(f"[{M_DIM}]Nothing is running.[/]")
        elif name == "/new" and self.host is not None:
            self.clear_session()
        elif name in ("/chat", "/life", "/dna", "/tools"):
            sub = command[len(name):].strip().lower()
            if name == "/chat":
                self.switch_tab("chat")
            elif name == "/life":
                if sub in ("start", "go", "awake"):
                    self.start_life()
                elif sub in ("stop", "halt"):
                    self.stop_life()
                elif sub in ("pause", "resume"):
                    paused = False
                    if self.host is not None:
                        paused = bool(self.host_life_paused)
                    else:
                        try:
                            paused = bool(self.tools.life.is_paused()) if self.tools and self.tools.life else False
                        except Exception as exc:
                            note_swallowed(exc)
                    wants_pause = sub == "pause"
                    if paused != wants_pause:
                        self.toggle_life_pause()
                    else:
                        self.write_activity(
                            f"[{M_DIM}]Life is already {'paused' if paused else 'running'}.[/]"
                        )
                elif sub in ("tick", "wake", "now"):
                    self.tick_life_once()
                elif sub and self.host is not None:
                    self._host_command_worker(command)
                elif sub and (self.api_server is not None or self.dna_waker is not None):
                    self._local_command_worker(command)
                else:
                    self.switch_tab("life")
            elif name == "/dna":
                dna_text = command[len("/dna"):].strip()
                dna_sub, _, dna_rest = dna_text.partition(" ")
                dna_sub = dna_sub.lower()
                if dna_sub in ("new", "create"):
                    self.new_dna_room()
                elif dna_sub in ("refresh", "reload"):
                    self.refresh_dna_rooms()
                elif dna_sub == "propose":
                    request = dna_rest.strip()
                    if request and self.dna_room_id:
                        if self.host is not None:
                            self._host_dna_propose_worker(
                                self.dna_room_id, request
                            )
                        elif self.dna_waker is not None:
                            self._local_dna_propose_worker(
                                self.dna_room_id, request
                            )
                        else:
                            self.write_activity(
                                f"[{M_WARN}]DNA propose is unavailable; restart GRID.[/]"
                            )
                    else:
                        self.prompt_dna_propose()
                elif dna_sub == "gap":
                    self.prompt_dna_gap()
                else:
                    self.switch_tab("dna")
            elif name == "/tools":
                self.switch_tab("tools")
        elif name in ("/palette", "/commands"):
            self.open_palette()
        elif name == "/threads":
            self.list_host_threads()
        elif name == "/thread":
            thread_id = command.partition(" ")[2].strip()
            if thread_id:
                self.resume_host_thread(thread_id)
            else:
                self.prompt_thread_picker()
        elif self.host is not None:
            self._host_command_worker(command)
        elif self.api_server is not None or self.dna_waker is not None:
            self._local_command_worker(command)
        else:
            tool_entry = None
            try:
                from grid_subcommands import build_command_catalog

                registry = (
                    getattr(self.tools, "registry", {})
                    if self.tools is not None
                    else {}
                )
                entries = [
                    {"name": key, "description": str(info.get("desc") or "")}
                    for key, info in registry.items()
                ]
                for row in build_command_catalog(entries):
                    if str(row.get("name") or "").lower() == name:
                        tool_entry = row
                        break
            except Exception:
                tool_entry = None
            if tool_entry is not None and tool_entry.get("source") == "tool":
                self.run_prompt(command.lstrip("/"))
            else:
                self.write_activity(f"[{M_WARN}]Unknown command:[/] {name}")

    def set_workspace(self, value: str) -> None:
        raw = str(value or "").strip().strip('"').strip("'")
        if not raw:
            self.write_chat(
                f"\n[{M_DIM}]Working directory:[/] {self.workspace}\n"
            )
            return
        if self.host is not None:
            self.write_activity(
                f"[{M_WARN}]--connect keeps the host's workspace; "
                "change it from the host TUI or run the local TUI.[/]"
            )
            return
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = Path(self.workspace) / candidate
        try:
            candidate = candidate.resolve()
        except OSError:
            pass
        if not candidate.is_dir():
            self.write_activity(
                f"[{M_WARN}]Not a directory:[/] {candidate}"
            )
            return
        self.workspace = str(candidate)
        if self.tools is not None:
            self.tools.workspace = candidate
        self.write_chat(
            f"\n[{M_DIM}]Working directory:[/] {candidate}\n"
        )
        self.refresh_status()

    @work(thread=True, group="model")
    def switch_model(self, requested: str) -> None:
        try:
            if self._life_running() or (
                self.host is not None and self.host_life.get("running")
            ):
                self.call_from_thread(
                    self.write_chat,
                    f"[{M_WARN}]Stop Life before switching models.[/]\n",
                )
                return
            if self.busy:
                self.call_from_thread(
                    self.write_chat,
                    f"[{M_WARN}]Finish or cancel the current run first.[/]\n",
                )
                return
            if self.host is not None:
                self._host_switch_model(requested)
                return
            from grid_agent import LLMBackend, _match_model_name, load_config, save_config

            models = LLMBackend.fetch_models(self.backend.type, self.backend.base_url)
            if not requested:
                if models:
                    lines = [
                        f"  {'*' if name == self.backend.model else ' '} {name}"
                        for name in models[:40]
                    ]
                    more = (
                        f"\n  … {len(models) - 40} more"
                        if len(models) > 40
                        else ""
                    )
                    text = (
                        f"[bold {M}]Models[/]  [dim]({len(models)})[/]\n"
                        + "\n".join(lines)
                        + more
                        + "\n[dim]Switch with /model <name> or a unique substring.[/]\n"
                    )
                else:
                    text = (
                        f"[{M_WARN}]Could not fetch the model list.[/] "
                        "Enter a name directly: /model <name>\n"
                    )
                self.call_from_thread(self.write_chat, text)
                return

            new_model = requested
            if models:
                new_model, matches = _match_model_name(requested, models)
                if not new_model:
                    available = ", ".join(matches[:12]) if matches else ", ".join(models[:12])
                    label = "Matches" if matches else "Available"
                    self.call_from_thread(
                        self.write_chat,
                        f"[{M_ERROR}]Model '{requested}' is not installed.[/]\n"
                        f"[dim]{label}: {available}[/]\n"
                        + (
                            f"[dim]Install it with: ollama pull {requested}[/]\n"
                            if self.backend.type == "ollama"
                            else ""
                        ),
                    )
                    return

            cfg = load_config()
            cfg["model"] = new_model
            save_config(cfg)
            self.backend.model = new_model
            self.call_from_thread(self._model_switched, new_model)
        except Exception as exc:
            try:
                self.call_from_thread(
                    self.write_chat, f"[{M_ERROR}]Model switch failed:[/] {exc}\n"
                )
            except RuntimeError:
                pass

    def _host_switch_model(self, requested: str) -> None:
        try:
            info = self.host.model_info()
            models = [str(item) for item in (info.get("models") or [])]
            if not requested:
                if models:
                    lines = [
                        f"  {'*' if name == self.backend.model else ' '} {name}"
                        for name in models[:40]
                    ]
                    text = (
                        f"[bold {M}]Host models[/]  [dim]({len(models)})[/]\n"
                        + "\n".join(lines)
                        + "\n[dim]Switch with /model <name> or a unique substring.[/]\n"
                    )
                else:
                    text = (
                        f"[{M_WARN}]The host did not return a model list.[/] "
                        "Enter a name directly: /model <name>\n"
                    )
                self.call_from_thread(self.write_chat, text)
                return
            new_model = requested
            if models:
                new_model, matches = match_model_name(requested, models)
                if not new_model:
                    available = ", ".join(matches[:12]) if matches else ", ".join(models[:12])
                    label = "Matches" if matches else "Available"
                    self.call_from_thread(
                        self.write_chat,
                        f"[{M_ERROR}]Model '{requested}' is not installed.[/]\n"
                        f"[dim]{label}: {available}[/]\n",
                    )
                    return
            self.host.set_model(new_model)
            self.backend.model = new_model
            self.call_from_thread(self._model_switched, new_model)
        except Exception as exc:
            try:
                self.call_from_thread(
                    self.write_chat, f"[{M_ERROR}]Host model switch failed:[/] {exc}\n"
                )
            except RuntimeError:
                pass

    def _model_switched(self, new_model: str) -> None:
        self.refresh_status()
        self.write_chat(
            f"[{M_DIM}]Model changed to[/] [bold {M}]{new_model}[/]\n"
        )

    # -- providers -------------------------------------------------------

    def open_provider_picker(self) -> None:
        if not self.ready:
            self.write_activity(f"[{M_WARN}]GRID is still starting.[/]")
            return
        if self.busy or self.life_ticking:
            self.write_activity(f"[{M_WARN}]Finish the current run first.[/]")
            return
        if self._life_running() or (
            self.host is not None and self.host_life.get("running")
        ):
            self.write_activity(
                f"[{M_WARN}]Stop Life before changing providers.[/]"
            )
            return
        current = str(getattr(self.backend, "type", "") or "")
        rows = []
        for info in provider_definitions():
            provider_id = str(info.get("id") or "")
            name = str(info.get("name") or provider_id)
            label = f"{'* ' if provider_id == current else '  '}{name}"
            rows.append(
                (
                    provider_id,
                    f"{label}  ·  {info.get('description') or ''}",
                    str(info.get("description") or ""),
                )
            )
        self.push_screen(
            GridPalette(
                rows,
                title="Choose a provider",
                hint="↑↓ move · Enter select · Esc close",
            ),
            self._provider_chosen,
        )

    def prompt_api_key(self) -> None:
        try:
            from grid_api import API_KEY_FIELDS
        except Exception:
            self.write_activity(f"[{M_ERROR}]API key list is unavailable.[/]")
            return
        rows = [
            (key, f"{key}  ·  {description}", description)
            for key, description in API_KEY_FIELDS.items()
        ]
        self.push_screen(
            GridPalette(
                rows,
                title="Choose an API key",
                hint="↑↓ move · Enter edit · Esc close",
            ),
            lambda key: self._prompt_api_key_value(key) if key else None,
        )

    def _prompt_api_key_value(self, key: str) -> None:
        self.push_screen(
            PromptScreen(
                f"API key: {key}",
                "Leave blank to clear; input is hidden",
                password=True,
            ),
            lambda value: self._save_api_key(key, value or ""),
        )

    def _save_api_key(self, key: str, value: str) -> None:
        if self.host is not None:
            self._host_apikey_worker(key, value)
            return
        try:
            from grid_agent import load_config, save_config

            cfg = load_config()
            cfg[key] = value
            save_config({key: value})
        except Exception as exc:
            self.write_chat(f"[{M_ERROR}]API key save failed:[/] {exc}\n")
            return
        masked = (
            value[:4] + "..." + value[-4:]
            if len(value) > 12
            else ("(set)" if value else "(cleared)")
        )
        self.write_chat(f"\n[{M_DIM}]API key saved:[/] {key} {masked}\n")
        if key in ("openrouter_api_key", "openai_api_key", "magnitude_api_key"):
            self.write_chat(
                f"[{M_DIM}]Restart GRID or switch provider to use the new key.[/]\n"
            )

    @work(thread=True, group="host-apikey")
    def _host_apikey_worker(self, key: str, value: str) -> None:
        try:
            payload = self.host.set_apikey(key, value)
            message = (
                f"API key saved on host: {key} {payload.get('masked', '')}"
            )
        except Exception as exc:
            message = f"API key save failed: {exc}"
        try:
            self.call_from_thread(
                self.write_chat, f"\n[{M_DIM}]{message}[/]\n"
            )
        except RuntimeError:
            pass

    def _provider_info(self, provider_id: str) -> dict:
        for info in provider_definitions():
            if info.get("id") == provider_id:
                return info
        return {}

    def _provider_chosen(self, provider_id: Optional[str]) -> None:
        if not provider_id:
            return
        if not self.ready:
            self.write_activity(f"[{M_WARN}]GRID is still starting.[/]")
            return
        if self.busy or self.life_ticking:
            self.write_activity(f"[{M_WARN}]Finish the current run first.[/]")
            return
        if self._life_running() or (
            self.host is not None and self.host_life.get("running")
        ):
            self.write_activity(
                f"[{M_WARN}]Stop Life before changing providers.[/]"
            )
            return
        info = self._provider_info(provider_id)
        if not info:
            self.write_activity(f"[{M_ERROR}]Unknown provider:[/] {provider_id}")
            return
        current = str(getattr(self.backend, "type", "") or "")
        base_url = str(info.get("default_url") or "")
        if provider_id == current:
            base_url = str(getattr(self.backend, "base_url", "") or base_url)
        name = str(info.get("name") or provider_id)
        if info.get("needs_key"):
            self.push_screen(
                PromptScreen(
                    f"{name} API key",
                    "Leave blank to use the saved key",
                    password=True,
                ),
                lambda key: self._fetch_provider_models(
                    provider_id, base_url, key or ""
                ),
            )
        else:
            self._fetch_provider_models(provider_id, base_url, "")

    def _fetch_provider_models(
        self, provider_id: str, base_url: str, api_key: str
    ) -> None:
        self.write_activity(
            f"[{M_DIM}]Fetching models from[/] {provider_id}…"
        )
        self._provider_models_worker(provider_id, base_url, api_key)

    @work(thread=True, group="provider-models")
    def _provider_models_worker(
        self, provider_id: str, base_url: str, api_key: str
    ) -> None:
        try:
            if self.host is not None:
                payload = self.host.provider_models(
                    provider_id, base_url, api_key
                )
            else:
                from types import SimpleNamespace

                import grid_agent
                from grid_api import GridAPIServer

                stub = SimpleNamespace(
                    runtime=grid_agent,
                    orchestrator=self.orchestrator,
                )
                code, payload = GridAPIServer._provider_models(
                    stub,
                    {
                        "provider": provider_id,
                        "base_url": base_url,
                        "api_key": api_key,
                    },
                )
                if code != 200:
                    raise RuntimeError(
                        str(payload.get("error") or "model list failed")
                    )
            models = [str(model) for model in (payload.get("models") or [])]
        except Exception as exc:
            try:
                self.call_from_thread(
                    self._provider_error, f"Could not list models: {exc}"
                )
            except RuntimeError:
                pass
            return
        try:
            self.call_from_thread(
                self._provider_models_ready,
                provider_id,
                base_url,
                api_key,
                models,
            )
        except RuntimeError:
            pass

    def _provider_models_ready(
        self,
        provider_id: str,
        base_url: str,
        api_key: str,
        models: list[str],
    ) -> None:
        info = self._provider_info(provider_id)
        name = str(info.get("name") or provider_id)
        if models:
            commands = [(model, model, "") for model in models]
            self.push_screen(
                GridPalette(
                    commands,
                    title=f"{name} models",
                    hint="↑↓ move · Enter select · Esc cancel",
                ),
                lambda model: self._apply_provider(
                    provider_id, base_url, api_key, model
                )
                if model
                else None,
            )
            return
        self.push_screen(
            PromptScreen(f"{name} model", "Model name"),
            lambda model: self._apply_provider(
                provider_id, base_url, api_key, model
            )
            if model
            else None,
        )

    def _apply_provider(
        self,
        provider_id: str,
        base_url: str,
        api_key: str,
        model: Optional[str],
    ) -> None:
        if not model:
            return
        self.write_activity(
            f"[{M_DIM}]Switching provider:[/] {provider_id} · {model}"
        )
        self._apply_provider_worker(provider_id, model, base_url, api_key)

    @work(thread=True, group="provider-switch")
    def _apply_provider_worker(
        self,
        provider_id: str,
        model: str,
        base_url: str,
        api_key: str,
    ) -> None:
        try:
            if self.host is not None:
                payload = self.host.set_provider(
                    provider_id, model, base_url, api_key
                )
            else:
                from types import SimpleNamespace

                import grid_agent
                from grid_api import GridAPIServer

                stub = SimpleNamespace(
                    runtime=grid_agent,
                    orchestrator=self.orchestrator,
                )
                code, payload = GridAPIServer._set_provider(
                    stub,
                    {
                        "provider": provider_id,
                        "model": model,
                        "base_url": base_url,
                        "api_key": api_key,
                    },
                )
                if code != 200:
                    raise RuntimeError(
                        str(payload.get("error") or "provider switch failed")
                    )
            message = str(
                payload.get("message")
                or f"Switched to {provider_id} · {model}"
            )
        except Exception as exc:
            try:
                self.call_from_thread(
                    self._provider_error, f"Provider switch failed: {exc}"
                )
            except RuntimeError:
                pass
            return
        try:
            self.call_from_thread(
                self._provider_done,
                provider_id,
                model,
                base_url,
                message,
            )
        except RuntimeError:
            pass

    def _provider_done(
        self,
        provider_id: str,
        model: str,
        base_url: str,
        message: str,
    ) -> None:
        if self.host is None and self.orchestrator is not None:
            self.backend = self.orchestrator.backend
            try:
                if self.tools is not None:
                    self.tools.backend = self.backend
            except Exception as exc:
                note_swallowed(exc)
        else:
            self.backend.type = provider_id
            self.backend.model = model
            self.backend.base_url = base_url
        self.write_chat(f"\n[{M_DIM}]{message}[/]\n")
        self.refresh_status()

    def _provider_error(self, message: str) -> None:
        self.write_chat(f"\n[{M_ERROR}]{message}[/]\n")
        self.write_activity(f"[{M_ERROR}]{message}[/]")

    def start_prompt(self, prompt: str) -> None:
        self.busy = True
        self._begin_run_stats()
        self._pending_tables = []
        self._run_tool_results = []
        self._tool_contracts = {}
        self.last_prompt = prompt
        model_prompt = self._prompt_with_attachment(prompt)
        self.set_status("GRID · thinking…")
        self.write_chat(f"\n[bold {M_BLUE}]You[/]\n{prompt}\n")
        self.write_activity(f"[{M_DIM}]→ {prompt[:160]}[/]")
        with self._stream_lock:
            self._stream_buf = ""
        self._stream_last = 0.0
        self.show_live("⠋ GRID is thinking… 0s")
        if self.host is not None:
            self.run_host_prompt(model_prompt)
        else:
            self.run_prompt(model_prompt)

    @work(thread=True, exclusive=True)
    def run_host_prompt(self, prompt: str) -> None:
        answer = ""
        self.host_run_error = ""
        try:
            self.host.run(prompt, self.host_thread_id, self._host_event)
            with self._stream_lock:
                answer = self._stream_buf
            if self.host_run_error:
                answer = (
                    f"[Host error] {self.host_run_error}"
                    + (f"\n\n{answer}" if answer else "")
                )
        except Exception as exc:
            answer = f"[Host error] {exc}"
        finally:
            try:
                self.call_from_thread(self.finish_prompt, answer)
            except RuntimeError:
                pass

    @work(thread=True, group="host-steer")
    def _host_steer_worker(self, text: str) -> None:
        try:
            self.host.steer(text)
        except Exception as exc:
            try:
                self.call_from_thread(
                    self.write_activity,
                    f"[{M_ERROR}]Steering failed:[/] {exc}",
                )
            except RuntimeError:
                pass

    def _host_event(self, event: dict) -> None:
        kind = str(event.get("type") or "")
        if kind == "TEXT_MESSAGE_CONTENT":
            self._stream_chunk(str(event.get("delta") or ""))
        elif kind.startswith("TOOL_CALL_"):
            self._tool_event(event)
        elif kind == "CUSTOM":
            name = str(event.get("name") or "")
            value = event.get("value") or {}
            if name == "grid.approval_required" and isinstance(value, dict):
                self._host_approval(value)
            elif name == "grid.stats" and isinstance(value, dict):
                self._host_stats(value)
            elif name == "grid.ui" and isinstance(value, dict):
                self._tool_event(event)
            elif name == "grid.tool" and isinstance(value, dict):
                self._tool_event(event)
            elif name == "grid.steer_queued" and isinstance(value, dict):
                text = str(value.get("text") or "")[:100]
                try:
                    self.call_from_thread(
                        self.write_activity,
                        f"[{M_WARN}]Steering queued:[/] {text}",
                    )
                except RuntimeError:
                    pass
            elif name == "grid.steer_applied" and isinstance(value, dict):
                try:
                    self.call_from_thread(
                        self.write_activity,
                        f"[{M_DIM}]Steering applied to the active run.[/]",
                    )
                except RuntimeError:
                    pass
            elif name == "grid.run_resumed" and isinstance(value, dict):
                try:
                    self.call_from_thread(
                        self.write_activity,
                        f"[{M_DIM}]Resumed host run {str(value.get('runId') or '')}[/]",
                    )
                except RuntimeError:
                    pass
            elif name == "grid.approval_resolved" and isinstance(value, dict):
                try:
                    self.call_from_thread(
                        self.write_activity,
                        f"[{M_DIM}]Approval {str(value.get('approvalId') or '')}: "
                        f"{str(value.get('decision') or 'resolved')}[/]",
                    )
                except RuntimeError:
                    pass
        elif kind == "RUN_ERROR":
            self.host_run_error = str(event.get("message") or "host run failed")

    def _host_stats(self, value: dict) -> None:
        self.host_stats = dict(value)
        try:
            backend = self.backend
            backend.last_usage["input"] = int(value.get("inputTokens") or 0)
            backend.last_usage["output"] = int(value.get("outputTokens") or 0)
        except Exception as exc:
            note_swallowed(exc)
        try:
            self.call_from_thread(self.refresh_status)
        except RuntimeError:
            pass

    def _host_approval(self, value: dict) -> None:
        approval_id = str(value.get("approvalId") or "")
        tool = str(value.get("tool") or "tool")
        tool_input = str(value.get("input") or "")
        risk = str(value.get("risk") or "confirm")
        if tool in self.host_always:
            try:
                self.host.approve(approval_id, "approve")
            except Exception as exc:
                self.post_activity(f"[{M_ERROR}]Approval failed:[/] {exc}")
            return
        result = {"value": "n"}
        done = threading.Event()

        def show() -> None:
            def completed(answer: Optional[str]) -> None:
                result["value"] = answer or "n"
                done.set()

            self.push_screen(
                ApprovalScreen(tool, tool_input, risk),
                completed,
            )

        try:
            self.call_from_thread(show)
        except RuntimeError:
            show()
        if not done.wait(timeout=300):
            try:
                self.host.approve(approval_id, "deny")
            except Exception as exc:
                note_swallowed(exc)
            return
        if result["value"] == "a":
            self.host_always.add(tool)
            decision = "always"
        else:
            decision = "approve" if result["value"] == "y" else "deny"
        try:
            self.host.approve(approval_id, decision)
        except Exception as exc:
            self.post_activity(f"[{M_ERROR}]Approval failed:[/] {exc}")

    def list_host_threads(self) -> None:
        if self.host is None:
            self.write_activity(f"[{M_WARN}]Threads are stored by the host; use --connect.[/]")
            return
        self._host_threads_worker()

    @work(thread=True, group="host-threads")
    def _host_threads_worker(self) -> None:
        try:
            payload = self.host.threads()
            rows = list(payload.get("threads") or [])
        except Exception as exc:
            rows = [{"error": str(exc)}]
        try:
            self.call_from_thread(self._host_threads_ready, rows)
        except RuntimeError:
            pass

    def _host_threads_ready(self, rows: list[dict]) -> None:
        if rows and rows[0].get("error"):
            self.write_chat(f"[{M_ERROR}]Host threads:[/] {rows[0]['error']}\n")
            return
        if not rows:
            self.write_chat(f"[{M_DIM}]The host has no saved threads.[/]\n")
            return
        lines = [f"[bold {M}]Host threads[/]  [dim]({len(rows)})[/]"]
        for row in rows[:40]:
            thread_id = str(row.get("id") or "")
            marker = "*" if thread_id == self.host_thread_id else " "
            title = str(row.get("title") or "(untitled)")[:80]
            lines.append(
                f"  {marker} [bold]{escape(thread_id)}[/]  {escape(title)}  "
                f"[dim]{row.get('message_count', 0)} msg[/]"
            )
        lines.append("[dim]Resume with /thread <id> or Ctrl+P → Host: resume thread.[/]")
        self.write_chat("\n".join(lines) + "\n")

    def prompt_resume_thread(self) -> None:
        if self.host is None:
            self.write_activity(f"[{M_WARN}]Threads are stored by the host; use --connect.[/]")
            return
        self.push_screen(
            PromptScreen("Resume host thread", "Thread id (for example thr-…)"),
            lambda value: self.resume_host_thread(value) if value else None,
        )

    def prompt_thread_picker(self) -> None:
        if self.host is None:
            self.write_activity(f"[{M_WARN}]Threads are stored by the host; use --connect.[/]")
            return
        self._thread_picker_worker()

    @work(thread=True, group="host-threads")
    def _thread_picker_worker(self) -> None:
        try:
            payload = self.host.threads()
            rows = list(payload.get("threads") or [])
        except Exception as exc:
            rows = [{"error": str(exc)}]
        try:
            self.call_from_thread(self._thread_picker_ready, rows)
        except RuntimeError:
            pass

    def _thread_picker_ready(self, rows: list[dict]) -> None:
        if rows and rows[0].get("error"):
            self.write_chat(f"[{M_ERROR}]Host threads:[/] {rows[0]['error']}\n")
            return
        if not rows:
            self.write_chat(f"[{M_DIM}]The host has no saved threads.[/]\n")
            return
        commands = []
        for row in rows:
            thread_id = str(row.get("id") or "")
            title = str(row.get("title") or "(untitled)")[:70]
            count = int(row.get("message_count") or 0)
            commands.append(
                (thread_id, f"{title}  ·  {count} msg  ·  {thread_id}", "")
            )
        self.push_screen(
            GridPalette(
                commands,
                title="Resume a host thread",
                hint="↑↓ move · Enter resume · Esc close",
            ),
            lambda thread_id: self.resume_host_thread(thread_id)
            if thread_id
            else None,
        )

    def resume_host_thread(self, thread_id: str) -> None:
        if self.host is None:
            self.write_activity(f"[{M_WARN}]Threads are stored by the host; use --connect.[/]")
            return
        self.write_activity(f"[{M_DIM}]Loading host thread:[/] {thread_id}")
        self._host_thread_worker(thread_id)

    @work(thread=True, group="host-thread")
    def _host_thread_worker(self, thread_id: str) -> None:
        try:
            payload = self.host.thread(thread_id)
            thread = payload.get("thread") or {}
        except Exception as exc:
            try:
                self.call_from_thread(
                    self.write_chat,
                    f"[{M_ERROR}]Could not load thread:[/] {exc}\n",
                )
            except RuntimeError:
                pass
            return
        try:
            self.call_from_thread(self._host_thread_ready, thread)
        except RuntimeError:
            pass

    def _host_thread_ready(self, thread: dict) -> None:
        thread_id = str(thread.get("id") or "")
        if not thread_id:
            return
        self.host_thread_id = thread_id
        self.query_one("#chat", RichLog).clear()
        self.write_chat(
            f"[bold {M_PURPLE}]Resumed host thread[/] [dim]{escape(thread_id)}[/]\n"
        )
        for message in (thread.get("messages") or [])[-250:]:
            role = str(message.get("role") or "")
            content = str(message.get("content") or "").strip()
            if not content:
                continue
            if role == "user":
                self.write_chat(f"\n[bold {M_BLUE}]You[/]\n{content}\n")
            elif role == "assistant":
                self.write_chat(f"\n[bold {M_BRIGHT}]GRID[/]\n{content}\n")
            elif role == "tool":
                self.write_chat(
                    f"\n[dim]Tool {escape(str(message.get('name') or ''))}[/]\n"
                    f"{content[:1200]}\n"
                )
        self.refresh_status()

    @work(thread=True, group="local-command")
    def _local_command_worker(self, command: str) -> None:
        server = self.api_server or self.dna_waker
        try:
            if server is None:
                raise RuntimeError("local command runtime is unavailable")
            code, payload = server._local_command(command)
            output = str(payload.get("output") or payload.get("error") or "")
            if code >= 400:
                output = f"[Host error] {output}"
        except Exception as exc:
            output = f"[Local command error] {exc}"
        try:
            self.call_from_thread(self.write_chat, f"\n{output}\n")
        except RuntimeError:
            pass

    @work(thread=True, group="host-command")
    def _host_command_worker(self, command: str) -> None:
        try:
            payload = self.host.command(command)
            output = str(payload.get("output") or "")
        except Exception as exc:
            output = f"[Host error] {exc}"
        try:
            self.call_from_thread(self.write_chat, f"\n{output}\n")
        except RuntimeError:
            pass

    def _consume_steer_queue(self) -> list[str]:
        items = list(self.queue)
        self.queue.clear()
        if items:
            preview = "; ".join(item[:80] for item in items)
            try:
                self.call_from_thread(
                    self.write_activity,
                    f"[{M_WARN}]Steering applied to the active run:[/] {preview}",
                )
            except RuntimeError:
                pass
        return items

    @work(thread=True, exclusive=True)
    def run_prompt(self, prompt: str) -> None:
        answer = ""
        try:
            self._restore_chat_tools()
            if self.chat_cancel_token is not None:
                self.chat_cancel_token.reset()
            logs = TuiStepLog(self)
            if self.agent_module is not None:
                self.agent_module.set_event_sink(self._tool_event)
            try:
                process_kwargs = {
                    "stream": True,
                    "step_logs": logs,
                    "stream_cb": self._stream_chunk,
                }
                try:
                    import inspect

                    if (
                        "steer_provider"
                        in inspect.signature(
                            self.orchestrator.process
                        ).parameters
                    ):
                        process_kwargs["steer_provider"] = (
                            self._consume_steer_queue
                        )
                except (TypeError, ValueError):
                    pass
                with self.run_lock:
                    answer = self.orchestrator.process(prompt, **process_kwargs)
            finally:
                if self.agent_module is not None:
                    self.agent_module.set_event_sink(None)
            self._after_turn(prompt, answer)
            try:
                from grid_core.voice import voice_auto_speak

                voice_auto_speak(answer, self.agent_module.load_config() if self.agent_module is not None else None)
            except Exception as exc:
                note_swallowed(exc)
        except Exception as exc:
            answer = f"[TUI error] {exc}"
        finally:
            try:
                self.call_from_thread(self.finish_prompt, answer)
            except RuntimeError:
                pass

    def _stream_chunk(self, chunk: str) -> None:
        if not chunk:
            return
        now = time.monotonic()
        with self._stream_lock:
            self._stream_buf += chunk
        if now - self._stream_last < 0.12:
            return
        self._stream_last = now
        try:
            self.call_from_thread(self._render_live)
        except RuntimeError:
            pass

    def _render_live(self) -> None:
        with self._stream_lock:
            text = self._stream_buf
        if not text:
            return
        try:
            live = self.query_one("#live", Static)
            scroll = self.query_one("#live-scroll", VerticalScroll)
            at_bottom = (
                scroll.scroll_offset.y >= scroll.max_scroll_y - 1
            )
            live.update(text[-6000:])
            if live.styles.display != "block":
                live.styles.display = "block"
            if scroll.styles.display != "block":
                scroll.styles.display = "block"
            if at_bottom:
                scroll.scroll_end(animate=False)
        except Exception as exc:
            note_swallowed(exc)

    def show_live(self, text: str) -> None:
        try:
            live = self.query_one("#live", Static)
            scroll = self.query_one("#live-scroll", VerticalScroll)
            live.update(text)
            live.styles.display = "block"
            scroll.styles.display = "block"
            scroll.scroll_end(animate=False)
        except Exception as exc:
            note_swallowed(exc)

    def hide_live(self) -> None:
        try:
            live = self.query_one("#live", Static)
            scroll = self.query_one("#live-scroll", VerticalScroll)
            live.update("")
            live.styles.display = "none"
            scroll.styles.display = "none"
        except Exception as exc:
            note_swallowed(exc)

    def finish_prompt(self, answer: str) -> None:
        self.busy = False
        self.run_active = False
        self._run_finished = True
        if self._run_started:
            self._run_elapsed = max(
                0.0, time.monotonic() - self._run_started
            )
        self._render_run_stats()
        self.hide_live()
        if answer:
            self.last_answer = answer
            self.write_chat(f"\n[bold {M_BRIGHT}]GRID[/]\n")
            self.write_answer(answer)
        tables = self._pending_tables
        self._pending_tables = []
        answer_has_table = any(
            self._is_pipe_table_row(line)
            for line in str(answer or "").splitlines()
        )
        if not answer_has_table:
            for data in tables:
                self._write_chat_table(data)
        self._append_missing_tool_result(answer)
        with self._stream_lock:
            self._stream_buf = ""
        if self.queue:
            next_prompt = self.queue.pop(0)
            self.write_activity(f"[{M_DIM}]Next queued message.[/]")
            self.start_prompt(next_prompt)
        else:
            self.refresh_status()

    def _after_turn(self, prompt: str, answer: str) -> None:
        """Persist the turn and advance memory, like the classic terminal."""
        if not answer or not self.memory:
            return
        recaller = getattr(self.orchestrator, "recaller", None)
        if recaller is not None:
            try:
                ensure = getattr(recaller, "ensure_transcript", None)
                if callable(ensure):
                    ensure()
            except Exception as exc:
                note_swallowed(exc)
        try:
            self.memory.add_turn(prompt, answer)
        except Exception as exc:
            note_swallowed(exc)
        self._save_memory()
        if recaller is not None:
            try:
                after_turn = getattr(recaller, "after_turn", None)
                if callable(after_turn):
                    after_turn(prompt, answer)
                else:
                    recaller.tick()
            except Exception as exc:
                note_swallowed(exc)
        try:
            pb = getattr(self.tools, "pb", None) if self.tools else None
            if pb is not None and getattr(pb, "token", None):
                pb.sync_conversation("user", prompt[:500], "grid")
                pb.sync_conversation("assistant", answer[:500], "grid")
        except Exception as exc:
            note_swallowed(exc)

    def _save_memory(self) -> None:
        if self.memory is None:
            return
        try:
            self.memory.save()
        except Exception as exc:
            note_swallowed(exc)

    def clear_session(self) -> None:
        self.action_clear()
        if self.host is not None:
            self.host_thread_id = f"thr-{uuid.uuid4().hex[:16]}"
            self.write_chat(
                f"[{M_DIM}]Started a new host thread:[/] {self.host_thread_id}\n"
            )
            return
        if self.memory is not None:
            self.memory.history.clear()
            self._save_memory()
        self.write_chat(f"[{M_DIM}]Conversation cleared.[/]\n")

    def on_unmount(self) -> None:
        if self.api_server is not None:
            try:
                self.api_server.stop()
            except Exception as exc:
                note_swallowed(exc)
            self.api_server = None
        if self.host is not None:
            try:
                disconnect = getattr(self.host, "disconnect", None)
                if callable(disconnect):
                    disconnect()
                else:
                    self.host.cancel()
            except Exception as exc:
                note_swallowed(exc)
            return
        if self._life_running():
            if self.life_stop_event is not None:
                self.life_stop_event.set()
            token = getattr(self.life_runner, "token", None)
            if token is not None:
                try:
                    token.cancel()
                except Exception as exc:
                    note_swallowed(exc)
        if self.chat_cancel_token is not None:
            self.chat_cancel_token.cancel()
        self._save_memory()

    def request_approval(self, tool_name: str, tool_input: str, risk: str) -> str:
        from grid_core.audit import redact_text

        result = {"value": "n"}
        done = threading.Event()

        def show() -> None:
            def completed(value: Optional[str]) -> None:
                result["value"] = value or "n"
                done.set()

            self.push_screen(
                ApprovalScreen(tool_name, redact_text(tool_input, limit=2000), risk),
                completed,
            )

        try:
            self.call_from_thread(show)
        except RuntimeError:
            show()
        if not done.wait(timeout=300):
            return "n"
        return result["value"]

    def action_cancel_or_quit(self) -> None:
        if self.busy:
            if self.host is not None:
                try:
                    self.host.cancel()
                except Exception as exc:
                    note_swallowed(exc)
            elif self.chat_cancel_token is not None:
                self.chat_cancel_token.cancel()
            self.write_activity(f"[{M_WARN}]Cancelling after the current step…[/]")
            return
        if self.life_ticking:
            if self.chat_cancel_token is not None:
                self.chat_cancel_token.cancel()
            self.write_activity(
                f"[{M_WARN}]Heartbeat is running. Cancelling after the current step; "
                "press Ctrl+C again when it stops.[/]"
            )
            return
        if self._life_running():
            self.stop_life()
            self.write_activity(
                f"[{M_WARN}]Life is running. Stopping it instead of quitting; "
                "press Ctrl+C again to exit.[/]"
            )
            return
        self.exit()

    def action_clear(self) -> None:
        self.query_one("#chat", RichLog).clear()
        self.query_one("#activity", RichLog).clear()
        self._hide_run_stats()
        self._pending_tables = []
        self._run_tool_results = []
        self._tool_contracts = {}
        self.write_chat(f"[{M_DIM}]Cleared.[/]\n")

    def action_help(self) -> None:
        self.write_chat(
            f"[bold {M}]Commands[/]\n"
            "  /help      this help\n"
            "  /status    model, backend, tools, queue\n"
            "  /chat      go to the Chat tab\n"
            "  /life      Life tab; /life start|stop|pause|resume|tick\n"
            "  /dna       DNA tab; /dna new|refresh|propose|gap\n"
            "  /tools     Tools tab\n"
            "  /palette   command palette (Ctrl+P)\n"
            "  /new       start a new host thread (host mode)\n"
            "  /threads   list host threads (host mode)\n"
            "  /thread <id> resume a host thread (host mode)\n"
            "  /provider  change provider (Ollama, LM Studio, Magnitude, OpenRouter, OpenAI)\n"
            "  /copy      copy the last response; /copy prompt copies your question\n"
            "  /attach    attach a text or image file to the next message\n"
            "  /cwd       show the working directory\n"
            "  /cd <dir>  change the working directory\n"
            "  /host      start|stop|status the local API server\n"
            "  /apikey    configure optional API keys\n"
            "  /model     list models; /model <name> switches\n"
            "  /cancel    cancel the current run\n"
            "  /clear     clear chat, activity and session memory\n"
            "  /save      save memory now\n"
            "  /ref       read <id> or search <query> offloaded tool output\n"
            "  /quit      exit\n\n"
            f"[bold {M}]DNA room[/]\n"
            "  Plain text posts to the open room. @grid asks GRID to reply;\n"
            "  @opencode wakes OpenCode.\n\n"
            f"[bold {M}]Keys[/]\n"
            "  Enter       send\n"
            "  Ctrl+P      command palette\n"
            "  Ctrl+1..4   Chat / Life / DNA / Tools\n"
            "  Ctrl+C      cancel a run, stop Life, or quit when idle\n"
            "  Ctrl+L      clear chat and activity\n"
            "  Ctrl+T      toggle light / dark theme\n"
            "  Tab / →     complete slash commands and subcommands\n"
            "  F1          help\n"
            "\n"
            f"[bold {M}]Copy[/]\n"
            "  Drag to select, then Ctrl+Shift+C. On Windows Terminal,\n"
            "  Shift+drag uses the terminal's native selection.\n"
            "  /copy copies the last response; /copy prompt the question.\n"
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="GRID terminal UI")
    parser.add_argument("--no-handoff", action="store_true", help="skip resident handoff")
    parser.add_argument(
        "--connect",
        nargs="?",
        const="default",
        default=None,
        metavar="URL",
        help="attach to a running GRID host instead of opening the database",
    )
    parser.add_argument("--token", default=None, help="host API token")
    parser.add_argument(
        "--token-file",
        default=None,
        help="path to the host API token file (default: run/api_token)",
    )
    args = parser.parse_args(argv)

    # Run GRID's config/runtime from the clone, but keep the directory the user
    # launched from as the workspace for relative file and shell operations.
    try:
        launch_dir = Path(
            os.environ.get("GRID_WORKDIR") or Path.cwd()
        ).expanduser().resolve()
    except OSError:
        launch_dir = Path.cwd()
    os.environ["GRID_WORKDIR"] = str(launch_dir)
    if args.token_file and not os.path.isabs(args.token_file):
        args.token_file = str((launch_dir / args.token_file).resolve())
    try:
        from grid_core.paths import prepare_runtime_home

        os.chdir(prepare_runtime_home())
    except OSError:
        try:
            os.chdir(Path(__file__).resolve().parent)
        except OSError:
            pass

    host = None
    if args.connect is not None:
        try:
            from grid_tui_host import (
                DEFAULT_URL,
                HostClient,
                HostError,
                resolve_token,
            )

            url = DEFAULT_URL if args.connect == "default" else args.connect
            token = resolve_token(args.token, args.token_file)
            host = HostClient(url, token)
            host.health()
        except Exception as exc:
            print(f"Cannot attach to the GRID host: {exc}", file=sys.stderr)
            return 1
    elif not args.no_handoff:
        try:
            from grid_resident import ensure_db_available
            if not ensure_db_available(Console()):
                return 1
        except Exception as exc:
            note_swallowed(exc)

    app = GridTuiApp(host=host)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
