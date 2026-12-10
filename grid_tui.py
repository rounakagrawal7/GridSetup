#!/usr/bin/env python3
"""GRID terminal UI (Phase 1).

A Textual front-end over the existing GRID runtime. It deliberately imports
`grid_agent` instead of duplicating the backend, tools, memory or permissions.
The classic terminal remains available with `python grid_agent.py`.
"""

from __future__ import annotations

import argparse
import atexit
import io
import sys
import threading
import time
from collections import deque
from datetime import datetime
from typing import Any, Optional

try:
    from rich.console import Console
    from rich.markup import escape
    from rich.panel import Panel
    from rich.text import Text
    from textual import work
    from textual.app import App, ComposeResult
    from textual.containers import Horizontal, Vertical, VerticalScroll
    from textual.screen import ModalScreen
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


M = "#00FF88"
M_DIM = "#7CF7B0"
M_BRIGHT = "#66FFB2"
M_MUTED = "#8A9B8F"
M_BG = "#0B0F0C"
M_PANEL = "#111813"
M_BORDER = "#1F3B2A"
M_ERROR = "#FF6B6B"
M_WARN = "#FFD166"


def _plain_markup(value: Any) -> str:
    try:
        return Text.from_markup(str(value)).plain
    except Exception:
        return str(value)


class TuiConsole:
    """A Rich-compatible console that writes into the TUI activity pane."""

    encoding = "utf-8"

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
            self.app.post_activity(text)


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

    def __init__(self, tool_name: str, tool_input: str, risk: str):
        super().__init__()
        self.tool_name = tool_name
        self.tool_input = tool_input
        self.risk = risk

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

    def __init__(self, title: str, placeholder: str = "", default: str = ""):
        super().__init__()
        self.title_text = title
        self.placeholder = placeholder
        self.default = default

    def compose(self) -> ComposeResult:
        with Vertical(id="prompt-dialog"):
            yield Static(self.title_text, id="prompt-title", markup=False)
            yield Input(
                value=self.default,
                placeholder=self.placeholder,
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

    def __init__(self, commands: list[tuple[str, str, str]]):
        super().__init__()
        self.commands = commands

    def compose(self) -> ComposeResult:
        with Vertical(id="palette-dialog"):
            yield Static("Command palette", id="palette-title", markup=False)
            yield Input(placeholder="Type to filter commands…", id="palette-input")
            yield OptionList(id="palette-options", markup=True)
            yield Static(
                "↑↓ move · Enter run · Esc close",
                id="palette-hint",
                markup=False,
            )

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
            f"{len(matches)} command(s) · ↑↓ move · Enter run · Esc close"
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

    def set_running(self, running: bool, paused: bool, stopping: bool = False) -> None:
        start = self.query_one("#life-start", Button)
        pause = self.query_one("#life-pause", Button)
        stop = self.query_one("#life-stop", Button)
        tick = self.query_one("#life-tick", Button)
        start.disabled = running
        pause.disabled = not running
        stop.disabled = not running or stopping
        tick.disabled = running
        pause.label = "Resume" if paused else "Pause"

    def set_summary(self, text: str) -> None:
        self.query_one("#life-summary", Static).update(text)

    def set_section(self, section: str, text: str) -> None:
        try:
            widget = self.query_one(f"#life-{section}", Static)
            widget.update(text or "")
        except Exception:
            pass

    def add_event(self, text: str) -> None:
        try:
            self._events.append(text)
            widget = self.query_one("#life-feed", Static)
            widget.update("\n".join(self._events[-250:]))
        except Exception:
            pass

    def clear_events(self) -> None:
        self._events.clear()
        try:
            self.query_one("#life-feed", Static).update("")
        except Exception:
            pass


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
                yield RichLog(id="dna-transcript", wrap=True, markup=True)
        with Vertical(id="dna-proposals-panel"):
            yield Static("Level 2 proposals", classes="pane-label", markup=False)
            yield Static("", id="dna-proposal-detail", markup=False)
            with Horizontal(id="dna-proposal-row"):
                yield OptionList(id="dna-proposals")
                with Vertical(id="dna-proposal-actions"):
                    yield Button("Approve", id="dna-approve", variant="success")
                    yield Button("Reject", id="dna-reject", variant="error")
                    yield Button("Request changes", id="dna-changes", variant="warning")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        app = self.app
        actions = {
            "dna-refresh": app.refresh_dna_rooms,
            "dna-new": app.new_dna_room,
            "dna-archive": app.archive_dna_room,
            "dna-approve": lambda: app.decide_dna("approve"),
            "dna-reject": lambda: app.decide_dna("reject"),
            "dna-changes": lambda: app.decide_dna("changes"),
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
        room_list = self.query_one("#dna-rooms", OptionList)
        room_list.clear_options()
        for room_id, label in options:
            room_list.add_option(Option(escape(label), id=f"room:{room_id}"))
        if selected:
            for index, (room_id, _label) in enumerate(options):
                if room_id == selected:
                    room_list.highlighted = index
                    break
        self.query_one("#dna-archive", Button).disabled = not selected

    def set_proposals(
        self, options: list[tuple[str, str]], selected: str = ""
    ) -> None:
        proposal_list = self.query_one("#dna-proposals", OptionList)
        proposal_list.clear_options()
        for proposal_id, label in options:
            proposal_list.add_option(
                Option(escape(label), id=f"prop:{proposal_id}")
            )
        if selected:
            for index, (proposal_id, _label) in enumerate(options):
                if proposal_id == selected:
                    proposal_list.highlighted = index
                    break
        elif options:
            proposal_list.highlighted = 0

    def set_room_title(self, text: str) -> None:
        self.query_one("#dna-room-title", Static).update(text)

    def set_transcript(self, text: str) -> None:
        log = self.query_one("#dna-transcript", RichLog)
        log.clear()
        if text:
            log.write(Text(text))

    def set_proposal_detail(self, text: str) -> None:
        self.query_one("#dna-proposal-detail", Static).update(text)

    def set_proposal_actions(self, enabled: bool) -> None:
        for button_id in ("dna-approve", "dna-reject", "dna-changes"):
            self.query_one(f"#{button_id}", Button).disabled = not enabled


class ToolsPane(Vertical):
    """Searchable registry browser with a detail pane and run action."""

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
    #tabs {{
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
        width: 2fr;
        height: 1fr;
    }}
    #chat {{
        height: 1fr;
        border: round {M_BORDER};
        padding: 0 1;
        scrollbar-size: 1 1;
    }}
    #live {{
        display: none;
        height: auto;
        max-height: 14;
        border: round {M};
        background: {M_PANEL};
        color: #E8F5E9;
        padding: 0 1;
        overflow-y: auto;
        scrollbar-size: 1 1;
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
    ApprovalScreen, PromptScreen, ConfirmScreen, GridPalette {{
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
    """
    BINDINGS = [
        ("ctrl+p", "palette", "Palette"),
        ("ctrl+1", "tab_chat", "Chat"),
        ("ctrl+2", "tab_life", "Life"),
        ("ctrl+3", "tab_dna", "DNA"),
        ("ctrl+4", "tab_tools", "Tools"),
        ("ctrl+c", "cancel_or_quit", "Cancel/Quit"),
        ("ctrl+q", "quit", "Quit"),
        ("ctrl+l", "clear", "Clear"),
        ("f1", "help", "Help"),
    ]

    def __init__(self, auto_start: bool = True):
        super().__init__()
        self.auto_start = auto_start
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
        # Do not shadow Textual's App.console property; that console renders
        # the app itself. Tool output goes through a separate Rich-compatible
        # shim that forwards into the activity pane.
        self.tool_console = TuiConsole(self)

    def compose(self) -> ComposeResult:
        yield Static("GRID · starting…", id="status", markup=False)
        with TabbedContent(initial="tab-chat", id="tabs"):
            with TabPane("Chat", id="tab-chat"):
                with Horizontal(id="chat-main"):
                    with Vertical(id="chat-pane"):
                        yield RichLog(
                            id="chat", wrap=True, markup=True, highlight=True
                        )
                        yield Static("", id="live", markup=False)
                    yield RichLog(
                        id="activity", wrap=True, markup=True, highlight=True
                    )
            with TabPane("Life", id="tab-life"):
                yield LifePane()
            with TabPane("DNA", id="tab-dna"):
                yield DnaPane()
            with TabPane("Tools", id="tab-tools"):
                yield ToolsPane()
        yield Input(
            placeholder="Message GRID…  Enter to send · Ctrl+P palette · Ctrl+C stop",
            id="composer",
        )
        yield Footer()

    def on_mount(self) -> None:
        # Paint the first frame before the heavy runtime import and setup.
        self.query_one("#composer", Input).focus()
        self.write_chat(
            f"[bold {M}]GRID[/]  [dim]local-first workspace[/]\n"
            "[dim]Chat · Life · DNA · Tools. Ctrl+P opens the command palette. "
            "/help lists commands.[/]\n"
        )
        self.set_interval(2.0, self._tick_ui)
        if self.auto_start:
            self.initialize()

    @work(thread=True, exclusive=True, group="startup")
    def initialize(self) -> None:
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
            grid_agent.console = self.tool_console
            self.backend = choose_backend(non_interactive=True)
            self.memory = Memory(MEMORY_FILE)
            self.orchestrator = GridOrchestrator(self.backend, self.memory)

            Tools.memory_ref = self.memory
            self.chat_cancel_token = CancelToken()
            Tools.cancel_token = self.chat_cancel_token
            self.chat_policy = PermissionPolicy(
                cfg.get("permissions") or {"mode": "ask"},
                approval_callback=self.request_approval,
            )
            Tools.policy = self.chat_policy
            Tools.skills = SkillManager()
            Tools.skills.register_all()
            Tools.skilldocs = SkillDocManager()
            self.dna_store = DnaStore()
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
            try:
                from grid_dna import DnaStore
                rooms = DnaStore().list_rooms()
                if rooms:
                    self.dna_label = f"{len(rooms)} rooms"
            except Exception:
                pass
            try:
                self.call_from_thread(self._startup_done)
            except RuntimeError:
                pass
        except SystemExit as exc:
            self._post_fail(f"Setup failed (exit {exc.code}). Check config.json and Ollama.")
        except Exception as exc:
            self._post_fail(f"Startup failed: {exc}")

    def _startup_done(self) -> None:
        self.ready = True
        self.refresh_status()
        self.write_activity(
            f"[{M_DIM}]Ready.[/] {self.backend.type} · {self.backend.model}\n"
        )
        self.refresh_life_view()
        self.refresh_dna_rooms()
        self.query_one(ToolsPane).refresh_tools()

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
            except Exception:
                pass

    def fail(self, message: str) -> None:
        self.ready = False
        self.write_chat(f"[bold {M_ERROR}]![/] {message}\n")
        self.write_activity(f"[{M_ERROR}]{message}[/]")
        self.set_status(f"GRID · offline · {message[:80]}")
        try:
            self.query_one(LifePane).set_summary(f"Offline: {message[:160]}")
        except Exception:
            pass
        try:
            self.query_one(DnaPane).set_room_title("Offline: DNA is unavailable.")
        except Exception:
            pass

    def write_chat(self, text: Any) -> None:
        try:
            log = self.query_one("#chat", RichLog)
            try:
                log.write(text)
            except Exception:
                # Model output can contain unmatched Rich markup such as a bare
                # "[" or "[1]". Fall back to plain text instead of losing it.
                log.write(Text(str(text)))
        except Exception:
            pass

    def write_activity(self, text: Any) -> None:
        try:
            log = self.query_one("#activity", RichLog)
            try:
                log.write(text)
            except Exception:
                log.write(Text(str(text)))
        except Exception:
            pass

    def post_activity(self, text: str) -> None:
        if not text:
            return
        try:
            self.call_from_thread(self.write_activity, text)
        except RuntimeError:
            self.write_activity(text)

    def set_status(self, text: str) -> None:
        try:
            self.query_one("#status", Static).update(text)
        except Exception:
            pass

    def refresh_status(self) -> None:
        if not self.ready:
            return
        model = getattr(self.backend, "model", "?")
        backend = getattr(self.backend, "type", "?")
        tools = len(self.tools.registry) if self.tools else 0
        usage = getattr(self.backend, "last_usage", {}) or {}
        tokens = int(usage.get("input", 0)) + int(usage.get("output", 0))
        life = "Life: idle"
        try:
            if self.tools and self.tools.life:
                paused = self.tools.life.is_paused()
                running = self._life_running()
                if running:
                    life = "Life: paused" if paused else "Life: running"
                else:
                    life = "Life: paused" if paused else "Life: ready"
        except Exception:
            pass
        dna = f"DNA: {self.dna_label}"
        self.set_status(
            f"GRID · {model} · {backend} · {tools} tools · {tokens} tok · "
            f"{life} · {dna} · {self._elapsed()}"
        )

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
        if tab_id == "chat":
            self.query_one("#composer", Input).focus()
        elif tab_id == "life":
            self.refresh_life_view()
        elif tab_id == "dna":
            self.refresh_dna_rooms()
        elif tab_id == "tools":
            self.query_one(ToolsPane).refresh_tools()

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
            ("dna-new", "DNA: new room", "dna create room"),
            ("dna-refresh", "DNA: refresh", "dna rooms proposals"),
            ("dna-archive", "DNA: archive selected room", "dna archive"),
            ("dna-approve", "DNA: approve selected proposal", "dna approve level 2"),
            ("dna-reject", "DNA: reject selected proposal", "dna reject"),
            ("dna-changes", "DNA: request changes", "dna changes proposal"),
            ("tools-run", "Tools: run selected", "tools run execute"),
            ("tools-refresh", "Tools: refresh", "tools registry"),
            ("model-list", "Model: list installed", "model switch ollama"),
            ("status", "Show status", "status info tokens model"),
            ("help", "Show help", "help keys commands"),
            ("clear", "Clear chat and memory", "clear reset"),
            ("save", "Save memory", "save memory"),
            ("quit", "Quit GRID", "quit exit close"),
        ]

    def action_palette(self) -> None:
        self.open_palette()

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
            "dna-new": self.new_dna_room,
            "dna-refresh": self.refresh_dna_rooms,
            "dna-archive": self.archive_dna_room,
            "dna-approve": lambda: self.decide_dna("approve"),
            "dna-reject": lambda: self.decide_dna("reject"),
            "dna-changes": lambda: self.decide_dna("changes"),
            "tools-run": self.query_one(ToolsPane).run_selected,
            "tools-refresh": self.query_one(ToolsPane).refresh_tools,
            "model-list": lambda: self.switch_model(""),
            "status": lambda: self.handle_command("/status"),
            "help": self.action_help,
            "clear": self.clear_session,
            "save": self.handle_command("/save"),
            "quit": self.exit,
        }
        action_fn = mapping.get(action)
        if action_fn is not None:
            action_fn()

    def _tick_ui(self) -> None:
        if not self.ready:
            return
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
            placeholder.placeholder = (
                "Message GRID…  Enter to send · Ctrl+P palette · Ctrl+C stop"
            )
            placeholder.focus()
        elif pane_id == "life":
            placeholder.placeholder = (
                "Life commands: /life start | stop | pause | resume | tick"
            )
            self.refresh_life_view()
        elif pane_id == "dna":
            placeholder.placeholder = "DNA commands: /dna new | refresh"
            self.refresh_dna_rooms()
        elif pane_id == "tools":
            placeholder.placeholder = "Tools: filter in the panel · Ctrl+P palette"
            self.query_one(ToolsPane).refresh_tools()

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
        except Exception:
            pass

    def refresh_life_view(self) -> None:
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

    def start_life(self) -> None:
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
            except Exception:
                pass
        self.post_life("Stop requested; waiting for the current step to finish.")
        self.refresh_life_view()

    def toggle_life_pause(self) -> None:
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

    def tick_life_once(self) -> None:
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

    def refresh_dna_rooms(self) -> None:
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
                room.get("id", ""),
                f"{room.get('status') or 'idle'} · {room.get('title') or 'room'}",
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
        store = self._ensure_dna_store()
        if store is None or not room_id:
            return
        try:
            room, messages = store.get_room(room_id, 0)
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]DNA room:[/] {exc}")
            return
        self.dna_room_id = room_id
        self.dna_room = room
        self.dna_messages = messages
        pane = self.query_one(DnaPane)
        pane.set_room_title(
            f"{room.get('title') or room_id} · {room.get('status') or 'idle'} · "
            f"{len(messages)} message(s)"
        )
        lines = []
        for message in messages[-250:]:
            stamp = str(message.get("timestamp") or "")[:19]
            lines.append(
                f"[{stamp}] {message.get('sender') or '?'} / "
                f"{message.get('kind') or '?'}\n{message.get('content') or ''}\n"
            )
        pane.set_transcript("\n".join(lines) or "No messages in this room yet.")

    def new_dna_room(self) -> None:
        default = f"DNA room {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        self.push_screen(
            PromptScreen("New DNA room", "Room title", default=default),
            self._create_dna_room,
        )

    def _create_dna_room(self, title: Optional[str]) -> None:
        if not title:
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
                    f"{proposal.get('status') or '?'} · {name}",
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
        if files:
            detail += f" · {len(files)} file(s)"
        pane.set_proposal_detail(detail)
        pane.set_proposal_actions(proposal.get("status") == "proposed")

    def decide_dna(self, decision: str) -> None:
        if self._life_running():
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
        self._dna_decision_worker(proposal_id, decision, notes)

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
        if self._life_running():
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
        self.write_activity(f"[{M_DIM}]Tool:[/] {name}  {tool_input[:160]}")
        self._run_tool_worker(name, tool_input)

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
        self.write_activity(f"[{M_DIM}]↳ {name}[/]")
        try:
            self.query_one(ToolsPane).show_result(f"{name}\n\n{result}")
        except Exception:
            pass
        self.refresh_status()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        self.query_one("#composer", Input).value = ""
        if not text:
            return
        if text.startswith("/"):
            self.handle_command(text)
            return
        if not self.ready:
            self.write_activity(f"[{M_WARN}]GRID is not ready yet.[/]")
            return
        if self._life_running():
            self.write_activity(
                f"[{M_WARN}]Life is running.[/] Stop it from the Life tab "
                "(Ctrl+P → Life: stop) before chatting."
            )
            return
        if self.current_tab() != "chat":
            self.switch_tab("chat")
        if self.busy:
            self.queue.append(text)
            self.write_activity(f"[{M_WARN}]Queued:[/] {text[:100]}")
            return
        self.start_prompt(text)

    def handle_command(self, command: str) -> None:
        name = command.split(None, 1)[0].lower()
        if name in ("/quit", "/exit"):
            self.exit()
        elif name == "/clear":
            self.clear_session()
        elif name == "/save":
            self._save_memory()
            self.write_chat(f"[{M_DIM}]Memory saved.[/]\n")
        elif name == "/help":
            self.action_help()
        elif name == "/status":
            self.refresh_status()
            turns = len(self.memory.history) // 2 if self.memory else 0
            self.write_chat(
                f"[{M_DIM}]Model:[/] {getattr(self.backend, 'model', '?')}\n"
                f"[{M_DIM}]Backend:[/] {getattr(self.backend, 'type', '?')}\n"
                f"[{M_DIM}]Tools:[/] {len(self.tools.registry) if self.tools else 0}\n"
                f"[{M_DIM}]Turns:[/] {turns}\n"
                f"[{M_DIM}]Queue:[/] {len(self.queue)}\n"
            )
        elif name == "/model":
            if not self.ready:
                self.write_activity(f"[{M_WARN}]GRID is still starting.[/]")
            elif self.busy:
                self.write_activity(f"[{M_WARN}]Finish or cancel the current run first.[/]")
            else:
                self.switch_model(command[len("/model"):].strip())
        elif name == "/cancel":
            token = self.chat_cancel_token
            if self.busy and token is not None:
                token.cancel()
                self.write_activity(f"[{M_WARN}]Cancelling after the current step…[/]")
            else:
                self.write_activity(f"[{M_DIM}]Nothing is running.[/]")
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
                    try:
                        paused = bool(self.tools.life.is_paused()) if self.tools and self.tools.life else False
                    except Exception:
                        pass
                    wants_pause = sub == "pause"
                    if paused != wants_pause:
                        self.toggle_life_pause()
                    else:
                        self.write_activity(
                            f"[{M_DIM}]Life is already {'paused' if paused else 'running'}.[/]"
                        )
                elif sub in ("tick", "wake", "now"):
                    self.tick_life_once()
                else:
                    self.switch_tab("life")
            elif name == "/dna":
                if sub in ("new", "create"):
                    self.new_dna_room()
                elif sub in ("refresh", "reload"):
                    self.refresh_dna_rooms()
                else:
                    self.switch_tab("dna")
            elif name == "/tools":
                self.switch_tab("tools")
        elif name in ("/palette", "/commands"):
            self.open_palette()
        else:
            self.write_activity(f"[{M_WARN}]Unknown command:[/] {name}")

    @work(thread=True, group="model")
    def switch_model(self, requested: str) -> None:
        try:
            if self._life_running():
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

    def _model_switched(self, new_model: str) -> None:
        self.refresh_status()
        self.write_chat(
            f"[{M_DIM}]Model changed to[/] [bold {M}]{new_model}[/]\n"
        )

    def start_prompt(self, prompt: str) -> None:
        self.busy = True
        self.set_status("GRID · thinking…")
        self.write_chat(f"\n[bold {M}]You[/]\n{prompt}\n")
        self.write_activity(f"[{M_DIM}]→ {prompt[:160]}[/]")
        with self._stream_lock:
            self._stream_buf = ""
        self._stream_last = 0.0
        self.show_live("GRID is thinking…")
        self.run_prompt(prompt)

    @work(thread=True, exclusive=True)
    def run_prompt(self, prompt: str) -> None:
        answer = ""
        try:
            self._restore_chat_tools()
            if self.chat_cancel_token is not None:
                self.chat_cancel_token.reset()
            logs = TuiStepLog(self)
            answer = self.orchestrator.process(
                prompt,
                stream=True,
                step_logs=logs,
                stream_cb=self._stream_chunk,
            )
            self._after_turn(prompt, answer)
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
            live.update(text[-6000:])
            if live.styles.display != "block":
                live.styles.display = "block"
            live.scroll_end(animate=False)
        except Exception:
            pass

    def show_live(self, text: str) -> None:
        try:
            live = self.query_one("#live", Static)
            live.update(text)
            live.styles.display = "block"
        except Exception:
            pass

    def hide_live(self) -> None:
        try:
            live = self.query_one("#live", Static)
            live.update("")
            live.styles.display = "none"
        except Exception:
            pass

    def finish_prompt(self, answer: str) -> None:
        self.busy = False
        self.hide_live()
        if answer:
            self.write_chat(f"\n[bold {M}]GRID[/]\n{answer}\n")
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
        try:
            self.memory.add_turn(prompt, answer)
        except Exception:
            pass
        self._save_memory()
        recaller = getattr(self.orchestrator, "recaller", None)
        if recaller is not None:
            try:
                recaller.tick()
            except Exception:
                pass
        try:
            pb = getattr(self.tools, "pb", None) if self.tools else None
            if pb is not None and getattr(pb, "token", None):
                pb.sync_conversation("user", prompt[:500], "grid")
                pb.sync_conversation("assistant", answer[:500], "grid")
        except Exception:
            pass

    def _save_memory(self) -> None:
        if self.memory is None:
            return
        try:
            self.memory.save()
        except Exception:
            pass

    def clear_session(self) -> None:
        self.action_clear()
        if self.memory is not None:
            self.memory.history.clear()
            self._save_memory()
        self.write_chat(f"[{M_DIM}]Conversation cleared.[/]\n")

    def on_unmount(self) -> None:
        if self._life_running():
            if self.life_stop_event is not None:
                self.life_stop_event.set()
            token = getattr(self.life_runner, "token", None)
            if token is not None:
                try:
                    token.cancel()
                except Exception:
                    pass
        if self.chat_cancel_token is not None:
            self.chat_cancel_token.cancel()
        self._save_memory()

    def request_approval(self, tool_name: str, tool_input: str, risk: str) -> str:
        result = {"value": "n"}
        done = threading.Event()

        def show() -> None:
            def completed(value: Optional[str]) -> None:
                result["value"] = value or "n"
                done.set()

            self.push_screen(
                ApprovalScreen(tool_name, tool_input, risk),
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
        if self.busy and self.chat_cancel_token is not None:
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
        self.write_chat(f"[{M_DIM}]Cleared.[/]\n")

    def action_help(self) -> None:
        self.write_chat(
            f"[bold {M}]Commands[/]\n"
            "  /help      this help\n"
            "  /status    model, backend, tools, queue\n"
            "  /chat      go to the Chat tab\n"
            "  /life      Life tab; /life start|stop|pause|resume|tick\n"
            "  /dna       DNA tab; /dna new|refresh\n"
            "  /tools     Tools tab\n"
            "  /palette   command palette (Ctrl+P)\n"
            "  /model     list models; /model <name> switches\n"
            "  /cancel    cancel the current run\n"
            "  /clear     clear chat, activity and session memory\n"
            "  /save      save memory now\n"
            "  /quit      exit\n\n"
            f"[bold {M}]Keys[/]\n"
            "  Enter       send\n"
            "  Ctrl+P      command palette\n"
            "  Ctrl+1..4   Chat / Life / DNA / Tools\n"
            "  Ctrl+C      cancel a run, stop Life, or quit when idle\n"
            "  Ctrl+L      clear chat and activity\n"
            "  F1          help\n"
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="GRID terminal UI")
    parser.add_argument("--no-handoff", action="store_true", help="skip resident handoff")
    args = parser.parse_args(argv)

    if not args.no_handoff:
        try:
            from grid_resident import ensure_db_available
            if not ensure_db_available(Console()):
                return 1
        except Exception:
            pass

    app = GridTuiApp()
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
