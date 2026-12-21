"""TUI modals, panes, console adapters and host facades."""

from __future__ import annotations

import io
from typing import Any, Optional

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.suggester import Suggester
from textual.widgets import (
    Button,
    Input,
    OptionList,
    RichLog,
    Static,
    TabbedContent,
    TabPane,
)
from textual.widgets.option_list import Option

from grid_core.errors import note_swallowed
from grid_core.tui_theme import (
    M_BLUE,
    M_BRIGHT,
    M_ERROR,
    M_MUTED,
    M_TEXT,
    M_WARN,
    _plain_markup,
)
from grid_permissions import RISK_LABELS, classify_tool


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
