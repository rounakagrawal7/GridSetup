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



from grid_core.tui_theme import (
    M,
    M_BRIGHT,
    M_DIM,
    M_MUTED,
    M_BG,
    M_PANEL,
    M_SURFACE,
    M_BORDER,
    M_TEXT,
    M_ERROR,
    M_WARN,
    M_BLUE,
    M_PURPLE,
    M_CYAN,
    STATUS_COLORS,
    _status_color,
    _plain_markup,
)
from grid_core.provider_presets import PROVIDERS as _PROVIDER_FALLBACK


def provider_definitions() -> list[dict]:
    return [dict(row) for row in _PROVIDER_FALLBACK]


TUI_COMMANDS = {
    "/help": "Show commands and keys",
    "/status": "Model, backend, tools, turns, queue",
    "/chat": "Go to the Chat tab",
    "/life": "Life tab; start, stop, pause, resume or tick",
    "/dna": "DNA tab; new or refresh",
    "/tools": "Go to the Tools tab",
    "/meetings": "Meeting Notes tab; new, search, life, ics",
    "/pilot": "Pilot approvals tab; new, approve, deny, stop, run",
    "/reviews": "Reviews tab; design reviews and coding fleet",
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
    "/threads": "List or delete host threads",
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
    "/meeting": "Local-first meeting notes",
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
    "/meetings": [
        ("new", "Create meeting notes from a transcript"),
        ("refresh", "Reload meeting notes"),
        ("search", "Search meeting notes: <query>"),
        ("life", "Apply selected meeting action items to Life"),
        ("life goal", "Apply action items and create a follow-up goal"),
        ("ics", "Export selected meeting to a local .ics file"),
    ],
    "/pilot": [
        ("new", "Create a dry-run or live Pilot plan"),
        ("refresh", "Reload Pilot sessions"),
        ("preview", "Preview the selected session"),
        ("pause", "Pause the selected session"),
        ("resume", "Resume the selected session"),
        ("stop", "Emergency stop the selected session"),
        ("run", "Run approved actions or simulate dry-run"),
        ("undo", "Undo the last executed action"),
        ("audit", "Show the session audit log"),
        ("approve", "Approve a requested approval"),
        ("deny", "Deny a requested approval"),
        ("cancel", "Cancel a pending approval or countdown"),
        ("request", "Request approval for an action or the sequence"),
    ],
    "/reviews": [
        ("design", "Open Design Review"),
        ("fleet", "Open Coding Fleet"),
        ("refresh", "Reload Design Review and Coding Fleet"),
        ("new", "Create a Design Review"),
        ("new-fleet", "Create a Coding Fleet session"),
        ("approve", "Approve the selected design variant"),
        ("comment", "Comment on a design variant"),
        ("html", "View the selected design variant HTML source"),
        ("capture", "Capture the selected fleet review card"),
        ("apply", "Apply the approved fleet diff"),
        ("stop", "Stop the selected fleet session"),
        ("cleanup", "Remove the selected fleet session"),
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








from grid_core.tui_widgets import (
    TuiConsole,
    TuiStepLog,
    TuiLifeConsole,
    ApprovalScreen,
    PromptScreen,
    GapScreen,
    ConfirmScreen,
    GridPalette,
    SlashSuggester,
    CommandInput,
    TextViewerScreen,
    LifePane,
    DnaPane,
    ToolsPane,
    _format_dna_messages,
    HostBackend,
    HostTools,
    match_model_name,
)


from grid_core.tui_host_api import HostApiTuiMixin
from grid_core.tui_workflows import (
    MeetingsPane,
    PilotPane,
    ReviewsPane,
    WorkflowFormScreen,
    WorkflowTuiMixin,
)
from grid_core.tui_life import LifeTuiMixin
from grid_core.tui_dna import DnaTuiMixin
from grid_core.tui_tools import ToolsTuiMixin




































class GridTuiApp(
    HostApiTuiMixin,
    LifeTuiMixin,
    DnaTuiMixin,
    ToolsTuiMixin,
    WorkflowTuiMixin,
    App,
):
    """A compact OpenCode-style terminal workspace with Chat, Life, DNA, Tools and workflows."""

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
    ApprovalScreen, PromptScreen, ConfirmScreen, GridPalette, TextViewerScreen, GapScreen, WorkflowFormScreen {{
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

    /* Workflow workspaces: Meetings, Pilot, Reviews */
    .wf-controls {{
        height: 3;
        padding: 0 1;
        background: {M_BG};
    }}
    .wf-controls Button {{
        min-width: 10;
        height: 3;
        margin-right: 1;
        padding: 0 1;
    }}
    .wf-body {{
        height: 1fr;
    }}
    .wf-list-col {{
        width: 36;
        height: 1fr;
        padding: 0 1;
        background: {M_BG};
    }}
    .wf-list-col OptionList {{
        height: 1fr;
        border: none;
        background: {M_PANEL};
    }}
    .wf-detail-col {{
        width: 1fr;
        height: 1fr;
        padding: 0 1;
    }}
    #meeting-search {{
        height: 3;
        margin: 0 0 1 0;
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
        padding: 0 1;
    }}
    #meetings-title, #pilot-title, #design-title, #fleet-title {{
        height: 2;
        padding: 0 1;
        color: {M_BRIGHT};
        text-style: bold;
    }}
    #meetings-detail, #pilot-detail, #design-detail, #fleet-detail {{
        height: 1fr;
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
        padding: 1 2;
    }}
    #reviews-tabs {{
        height: 1fr;
    }}
    #reviews-design-tab, #reviews-fleet-tab {{
        padding: 0;
    }}
    #wf-form-dialog {{
        width: 92;
        max-height: 34;
        background: {M_SURFACE};
        border: solid {M_BORDER};
        padding: 1 2;
    }}
    #wf-form-title {{
        height: 1;
        color: {M_BRIGHT};
        text-style: bold;
    }}
    #wf-form-hint {{
        height: auto;
        color: {M_MUTED};
        margin: 0 0 1 0;
    }}
    #wf-form-scroll {{
        height: 1fr;
        max-height: 24;
        scrollbar-size-vertical: 1;
    }}
    .wf-field-label {{
        height: 1;
        color: {M_DIM};
        margin-top: 1;
    }}
    #wf-form-dialog Input {{
        height: 3;
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
        padding: 0 1;
    }}
    #wf-form-dialog TextArea {{
        height: 8;
        border: none;
        background: {M_PANEL};
        color: {M_TEXT};
    }}
    #wf-form-dialog Checkbox {{
        height: 3;
        margin-top: 1;
        color: {M_TEXT};
    }}
    #wf-form-actions {{
        height: 3;
        align: right middle;
        margin-top: 1;
    }}
    #wf-form-actions Button {{
        margin-left: 1;
        min-width: 12;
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
    #dna-proposals, #tool-list, #tool-detail, #palette-options,
    #meetings-list, #meetings-detail, #pilot-list, #pilot-detail,
    #design-list, #design-detail, #fleet-list, #fleet-detail,
    #reviews-tabs TabbedContent, #reviews-tabs TabPane {{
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
    #palette-options:focus, #meetings-list:focus, #meetings-detail:focus,
    #pilot-list:focus, #pilot-detail:focus, #design-list:focus,
    #design-detail:focus, #fleet-list:focus, #fleet-detail:focus {{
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
    Screen.light #palette-options, Screen.light #meetings-list,
    Screen.light #meetings-detail, Screen.light #pilot-list,
    Screen.light #pilot-detail, Screen.light #design-list,
    Screen.light #design-detail, Screen.light #fleet-list,
    Screen.light #fleet-detail {{
        background: #FFFFFF;
    }}
    Screen.light #wf-form-dialog {{
        background: #FFFFFF;
        border: solid #D0D7DE;
    }}
    Screen.light #wf-form-dialog Input, Screen.light #wf-form-dialog TextArea,
    Screen.light #meeting-search {{
        background: #F6F8FA;
        color: #1F2328;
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
        Binding("ctrl+5", "tab_meetings", "Meetings", show=False),
        Binding("ctrl+6", "tab_pilot", "Pilot", show=False),
        Binding("ctrl+7", "tab_reviews", "Reviews", show=False),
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
        # Workflow workspaces
        self.meetings_rows: list[dict] = []
        self.meeting_id = ""
        self.meeting_detail: Optional[dict] = None
        self.meetings_query = ""
        self.pilot_rows: list[dict] = []
        self.pilot_id = ""
        self.pilot_detail: Optional[dict] = None
        self.pilot_polling = False
        self.design_rows: list[dict] = []
        self.design_id = ""
        self.design_detail: Optional[dict] = None
        self.design_decision: Optional[dict] = None
        self.fleet_rows: list[dict] = []
        self.fleet_id = ""
        self.fleet_detail: Optional[dict] = None
        self.fleet_doctor: dict = {}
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
                with TabPane("Meetings", id="tab-meetings"):
                    yield MeetingsPane()
                with TabPane("Pilot", id="tab-pilot"):
                    yield PilotPane()
                with TabPane("Reviews", id="tab-reviews"):
                    yield ReviewsPane()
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
        elif tab_id == "meetings":
            self.refresh_meetings(self.meetings_query)
        elif tab_id == "pilot":
            self.refresh_pilot_sessions()
        elif tab_id == "reviews":
            try:
                mode = self.query_one(ReviewsPane).active_mode()
            except Exception:
                mode = "design"
            if mode == "fleet":
                self.refresh_fleet_sessions()
            else:
                self.refresh_design_reviews()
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

    def action_tab_meetings(self) -> None:
        self.switch_tab("meetings")

    def action_tab_pilot(self) -> None:
        self.switch_tab("pilot")

    def action_tab_reviews(self) -> None:
        self.switch_tab("reviews")

    def palette_commands(self) -> list[tuple[str, str, str]]:
        return [
            ("tab-chat", "Go to Chat", "tab switch chat conversation"),
            ("tab-life", "Go to Life", "tab switch life autonomous"),
            ("tab-dna", "Go to DNA", "tab switch dna evolution rooms"),
            ("tab-tools", "Go to Tools", "tab switch tools registry"),
            ("tab-meetings", "Go to Meetings", "tab switch meetings notes transcript"),
            ("tab-pilot", "Go to Pilot", "tab switch pilot approvals stop"),
            ("tab-reviews", "Go to Reviews", "tab switch reviews design fleet"),
            ("meetings-new", "Meetings: new note", "meetings create transcript"),
            ("meetings-refresh", "Meetings: refresh", "meetings reload search"),
            ("meetings-life", "Meetings: apply to Life", "meetings action items commitments"),
            ("meetings-ics", "Meetings: export .ics", "meetings calendar export"),
            ("pilot-new", "Pilot: new plan", "pilot create dry-run actions"),
            ("pilot-refresh", "Pilot: refresh", "pilot reload sessions"),
            ("pilot-stop", "Pilot: emergency stop", "pilot stop halt"),
            ("pilot-preview", "Pilot: preview", "pilot preview"),
            ("pilot-run", "Pilot: run approved / simulate", "pilot run simulate"),
            ("pilot-undo", "Pilot: undo last", "pilot undo"),
            ("pilot-audit", "Pilot: audit log", "pilot audit history"),
            ("reviews-refresh", "Reviews: refresh", "reviews design fleet reload"),
            ("design-new", "Reviews: new design review", "reviews design create variants"),
            ("fleet-new", "Reviews: new fleet session", "reviews fleet create worktree"),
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
            "tab-meetings": lambda: self.switch_tab("meetings"),
            "tab-pilot": lambda: self.switch_tab("pilot"),
            "tab-reviews": lambda: self.switch_tab("reviews"),
            "meetings-new": self.prompt_new_meeting,
            "meetings-refresh": lambda: self.refresh_meetings(self.meetings_query),
            "meetings-life": lambda: self.prompt_apply_meeting_to_life(False),
            "meetings-ics": self.export_selected_meeting_calendar,
            "pilot-new": self.prompt_new_pilot_plan,
            "pilot-refresh": self.refresh_pilot_sessions,
            "pilot-stop": self.prompt_stop_pilot_session,
            "pilot-preview": self.pilot_preview,
            "pilot-run": self.prompt_pilot_run,
            "pilot-undo": self.pilot_undo,
            "pilot-audit": self.show_pilot_audit,
            "reviews-refresh": lambda: (
                self.refresh_design_reviews(),
                self.refresh_fleet_sessions(),
            ),
            "design-new": self.prompt_new_design_review,
            "fleet-new": self.prompt_new_fleet_session,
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
        elif self.current_tab() == "pilot":
            self.poll_pilot_detail()
            self.refresh_status()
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
        elif pane_id == "meetings":
            placeholder.placeholder = (
                "Meetings: /meetings new | search <q> | life | ics"
            )
            self.refresh_meetings(self.meetings_query)
        elif pane_id == "pilot":
            placeholder.placeholder = (
                "Pilot: /pilot new | approve | deny | stop | run | audit"
            )
            self.refresh_pilot_sessions()
        elif pane_id == "reviews":
            placeholder.placeholder = (
                "Reviews: /reviews design | fleet | approve | capture | apply"
            )
            try:
                mode = self.query_one(ReviewsPane).active_mode()
            except Exception:
                mode = "design"
            if mode == "fleet":
                self.refresh_fleet_sessions()
            else:
                self.refresh_design_reviews()
        try:
            placeholder.focus()
        except Exception as exc:
            note_swallowed(exc)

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
        elif name == "/meetings":
            self.handle_meetings_command(command)
        elif name == "/pilot":
            self.handle_pilot_command(command)
        elif name == "/reviews":
            self.handle_reviews_command(command)
        elif name in ("/palette", "/commands"):
            self.open_palette()
        elif name == "/threads":
            parts = command.split(maxsplit=2)
            if len(parts) >= 2 and parts[1].lower() in ("delete", "rm", "remove"):
                thread_id = parts[2].strip() if len(parts) >= 3 else ""
                if thread_id:
                    self.delete_host_thread(thread_id)
                else:
                    self.write_chat(
                        f"[{M_WARN}]Usage: /threads delete <thread-id>[/]\n"
                    )
            else:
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

    def delete_host_thread(self, thread_id: str) -> None:
        if self.host is None:
            self.write_activity(
                f"[{M_WARN}]Threads are stored by the host; use --connect.[/]"
            )
            return
        clean_id = str(thread_id or "").strip()
        if not clean_id:
            self.write_chat(f"[{M_WARN}]Usage: /threads delete <thread-id>[/]\n")
            return
        self._host_delete_thread_worker(clean_id)

    @work(thread=True, group="host-threads")
    def _host_delete_thread_worker(self, thread_id: str) -> None:
        try:
            payload = self.host.delete_thread(thread_id)
            message = str(payload.get("message") or f"Deleted chat {thread_id}.")
            try:
                self.call_from_thread(self._host_thread_deleted, thread_id, message)
            except RuntimeError:
                pass
        except Exception as exc:
            try:
                self.call_from_thread(
                    self.write_chat,
                    f"[{M_ERROR}]Could not delete chat:[/] {exc}\n",
                )
            except RuntimeError:
                pass

    def _host_thread_deleted(self, thread_id: str, message: str) -> None:
        if thread_id == self.host_thread_id:
            self.host_thread_id = f"thr-{uuid.uuid4().hex[:16]}"
        self.write_chat(f"[{M_DIM}]{escape(message)}[/]\n")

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
            "  /meetings  Meetings tab; /meetings new|search <q>|life [goal]|ics\n"
            "  /pilot     Pilot tab; /pilot new|approve|deny|cancel|request|stop|run|undo|audit\n"
            "  /reviews   Reviews tab; /reviews design|fleet|approve|comment|capture|apply\n"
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
            "  Ctrl+1..7   Chat / Life / DNA / Tools / Meetings / Pilot / Reviews\n"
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
