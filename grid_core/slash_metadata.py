"""Canonical slash-command metadata and prompt-toolkit completion helpers."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple


SLASH_COMMANDS = {
    "/apikey": "Configure API keys",
    "/back": "Return to main menu",
    "/catalog": "License-vetted plugin/skill catalog and importer",
    "/clear": "Clear conversation history",
    "/compact": "Compact conversation history into a checkpoint",
    "/cli_harness": "CLI-Anything app harness catalog and runner",
    "/comms": "Communication channels (Telegram, etc.)",
    "/ctf": "Local CTF sandbox",
    "/exit": "Save and exit",
    "/export": "Export chat (json/txt/html)",
    "/game": "Play game worlds & MiniGrid RL envs",
    "/gcal": "Google Calendar",
    "/gsheet": "Google Sheets + Excel",
    "/help": "Show this help (also /?)",
    "/jobs": "Manage dynamic skills",
    "/last30days": "Recent social/web research (last 30 days)",
    "/machines": "Remote execution on named SSH/Docker machines",
    "/meeting": "Local-first meeting notes: transcribe, summarize, search, export",
    "/life": "Start autopilot (Esc twice returns to manual)",
    "/security": "Security preset and network rules",
    "/subagents": "Isolated subagents: status, roles, history, run",
    "/browser": "Browser automation: open, text, click, fill, screenshot",
    "/voice": "Voice/TTS: status, voices, speak, save, stop, auto",
    "/memory": "View, recall or clear layered memory",
    "/menu": "Return to main menu",
    "/model": "Switch LLM model (`/model <name>` or picker)",
    "/ops": "Ops hygiene: audit --fix, storage, briefing, prune, diagnostics",
    "/pb": "PocketBase: start/stop/install/sync",
    "/persona": "Set/view/clear your GRID identity",
    "/plan": "Toggle planner mode (step-by-step)",
    "/prompt": "Show prompt size and tool-surface stats",
    "/ref": "Read a full offloaded tool output",
    "/rea": "Authorized reverse-engineering teardown",
    "/save": "Save conversation now",
    "/social": "Moltbook social platform",
    "/tools": "View & toggle tools",
    "/video": "Local video editor (cut, caption, fit, loudness, export)",
}

SLASH_SUBCOMMANDS = {
    "/catalog": ["list", "info", "installed", "import", "import-bundle", "help"],
    "/cli_harness": [
        "list", "search", "categories", "info", "installed", "install", "run", "help",
    ],
    "/ctf": ["start", "status", "hint", "submit", "score", "list", "reset"],
    "/last30days": ["diagnose", "help"],
    "/machines": ["list", "info", "doctor", "run", "sandbox", "help"],
    "/meeting": [
        "new", "import", "transcribe", "list", "show", "search", "apply",
        "calendar", "delete", "doctor", "help",
    ],
    "/ops": ["audit", "doctor", "storage", "briefing", "prune", "diagnostics", "help"],
    "/video": [
        "list", "doctor", "contract", "mcp", "probe", "cut", "fit", "join",
        "caption", "loudness", "silence", "audio", "export", "check", "verify",
        "render", "help",
    ],
    "/export": ["json", "txt", "html"],
    "/game": ["world", "minigrid"],
    "/gcal": ["setup", "calendars", "events", "create", "search"],
    "/gsheet": ["list", "read", "new", "stats", "plot"],
    "/jobs": ["list", "new", "show", "edit", "toggle", "delete", "usage", "suggest"],
    "/life": [
        "status", "show", "help", "log", "goals", "goal",
        "commitments", "commitment", "pause", "resume", "identity",
        "diary",
    ],
    "/memory": [
        "status", "list", "search", "profile", "add", "forget",
        "forget-item", "edit", "tombstones", "build-profile",
        "clear-profile", "clear",
    ],
    "/security": [
        "status", "safe", "trusted_local", "doctor", "storage", "briefing",
        "prune", "diagnostics", "allow", "deny", "remove",
    ],
    "/subagents": ["status", "roles", "history", "run", "start", "jobs", "steer", "cancel", "resume"],
    "/browser": [
        "status", "install", "open", "newtab", "tabs", "tab", "closetab",
        "close", "back", "forward", "reload", "info", "text", "html",
        "links", "click", "fill", "select", "press", "wait", "screenshot",
        "pdf",
    ],
    "/voice": ["status", "voices", "speak", "save", "stop", "auto", "gender", "set", "help"],
    "/rea": ["status", "list", "authorize", "revoke", "help"],
    "/pb": ["start", "stop", "install", "sync"],
    "/persona": ["set", "clear"],
    "/social": ["auto", "daemon", "history"],
}

_PROMPT_SESSION = None


SLASH_SUBSUBCOMMANDS = {
    ("/life", "goal"): ["add", "done"],
    ("/life", "commitment"): ["add", "done"],
}


def _slash_completion_pairs(text: str):
    """Return (value, meta) completions for a slash-command prefix."""
    pairs = []
    if not text.startswith("/"):
        return pairs
    if " " in text:
        cmd, arg = text.split(" ", 1)
        if " " in arg:
            parent, subarg = arg.split(" ", 1)
            if " " in subarg:
                return pairs
            for sub in SLASH_SUBSUBCOMMANDS.get((cmd, parent), []):
                if sub.startswith(subarg):
                    pairs.append((sub, f"{cmd} {parent}"))
            return pairs
        for sub in SLASH_SUBCOMMANDS.get(cmd, []):
            if sub.startswith(arg):
                pairs.append((sub, cmd))
    else:
        for cmd, desc in SLASH_COMMANDS.items():
            if cmd.startswith(text):
                pairs.append((cmd, desc))
    return pairs
def _make_slash_completer():
    from prompt_toolkit.completion import Completer, Completion

    class SlashCompleter(Completer):
        def get_completions(self, document, complete_event):
            text = document.text_before_cursor
            token = text.rsplit(" ", 1)[-1]
            for value, meta in _slash_completion_pairs(text):
                yield Completion(
                    value,
                    start_position=-len(token),
                    display=value,
                    display_meta=meta,
                )

    return SlashCompleter()

