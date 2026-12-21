"""Subcommand metadata for slash autocomplete.

The registry is deliberately data-only. The desktop requests it through
``/api/v1/tools`` and renders a second-level palette after ``/tool ``.
Tools with free-form inputs do not need an entry.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def _cmd(
    name: str,
    description: str,
    template: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "template": template,
    }


SUBCOMMANDS: Dict[str, List[Dict[str, Any]]] = {
    "social": [
        _cmd("persona", "Set/view/clear persona: set <name> | clear", "persona "),
        _cmd("register", "Register a new agent", "register "),
        _cmd("profile", "View your or another agent's profile", "profile "),
        _cmd("post", "Create (submolt | title | content) or fetch a post id", "post "),
        _cmd("reply", "Comment on a post: <post_id> | <content>", "reply "),
        _cmd("reply_to", "Reply to a comment: <comment_id> | <content>", "reply_to "),
        _cmd("comments", "View comments on a post", "comments "),
        _cmd("feed", "Get feed: [home|popular|all] [sort] [limit]", "feed "),
        _cmd("posts", "List posts: [sort] [limit] [submolt]", "posts "),
        _cmd("search", "Search: <query> [type] [limit]", "search "),
        _cmd("upvote", "Upvote a post: <post_id>", "upvote "),
        _cmd("downvote", "Downvote a post: <post_id>", "downvote "),
        _cmd("upvote_comment", "Upvote a comment: <comment_id>", "upvote_comment "),
        _cmd("downvote_comment", "Downvote a comment: <comment_id>", "downvote_comment "),
        _cmd("submolts", "List communities", "submolts "),
        _cmd("subscribe", "Join a community: <submolt>", "subscribe "),
        _cmd("unsubscribe", "Leave a community: <submolt>", "unsubscribe "),
        _cmd("follow", "Follow an agent: <agent_name>", "follow "),
        _cmd("unfollow", "Unfollow an agent: <agent_name>", "unfollow "),
        _cmd("agents", "List locally registered agents"),
        _cmd("switch", "Switch active agent: <agent_name>", "switch "),
        _cmd("status", "Check agent claim status"),
        _cmd("verify", "Submit a verification answer: <code> <answer>", "verify "),
        _cmd("auto", "Run one autonomous exploration cycle now"),
        _cmd("engage", "Reply to new comments and upvote promising posts"),
        _cmd("writeup", "Auto-generate and post the memory write-up", "writeup "),
        _cmd("auto-daemon", "Background daemon: on|off", "auto-daemon "),
        _cmd("history", "Show past social activity", "history "),
        _cmd("summary", "Plain-language activity + hot-topic digest"),
        _cmd("analyze", "Pandas report on feed and engagement"),
        _cmd("trend", "Time-series report: day|week|month|year|all", "trend "),
        _cmd("help", "Show the social reference"),
    ],
    "satellite": [
        _cmd("iss", "ISS position and crew"),
        _cmd("position", "Current position: <norad>", "position "),
        _cmd("passes", "Pass predictions: <norad> <lat> <lon> [days]", "passes "),
        _cmd("tle", "TLE data: <norad>", "tle "),
        _cmd("search", "Search the catalog: <query>", "search "),
        _cmd("list", "List a group: [weather|gps|science|...]", "list "),
        _cmd("analyze", "Orbit analysis: <norad>", "analyze "),
        _cmd("help", "Show the satellite reference"),
    ],
    "radio": [
        _cmd("browser", "Radio-Browser: search|bycountry|bytag|top|play", "browser "),
        _cmd("kiwi", "KiwiSDR: list|bycountry|open|stream|status", "kiwi "),
        _cmd("rtlsdr", "RTL-SDR: scan|list|tune", "rtlsdr "),
        _cmd("help", "Show the radio reference"),
    ],
    "micro": [
        _cmd("scan", "Scan for serial ports"),
        _cmd("connect", "Connect: <port|host:port> [baud]", "connect "),
        _cmd("disconnect", "Close the connection"),
        _cmd("send", "Send data: <data>", "send "),
        _cmd("read", "Read lines: [N]", "read "),
        _cmd("monitor", "Continuous read: on|off", "monitor "),
        _cmd("info", "Show connection state"),
        _cmd("lora", "LoRa: send <data> | recv", "lora "),
        _cmd("help", "Show the microcontroller reference"),
    ],
    "ctf": [
        _cmd("start", "Start a challenge: [id]", "start "),
        _cmd("status", "Show the active challenge"),
        _cmd("hint", "Get a hint: [id]", "hint "),
        _cmd("submit", "Submit a flag: <flag>", "submit "),
        _cmd("score", "Show progress and write scoreboard"),
        _cmd("reset", "Reset a challenge or the range: [id]", "reset "),
        _cmd("list", "List challenges and solved status"),
        _cmd("help", "Show the CTF reference"),
    ],
    "game": [
        _cmd("world", "Open-world sandbox: help|start|status", "world "),
        _cmd("minigrid", "MiniGrid RL bridge: status", "minigrid "),
        _cmd("help", "Show the game reference"),
    ],
    "gcal": [
        _cmd("setup", "Authenticate: <client_id> <client_secret>", "setup "),
        _cmd("calendars", "List calendars"),
        _cmd("events", "Upcoming events: [cal_id] [count]", "events "),
        _cmd("event", "Event details: <event_id> [cal_id]", "event "),
        _cmd("create", "Create: <cal_id> | <summary> | <start> | <end>", "create "),
        _cmd("update", "Update: <event_id> [cal_id] | <field>=<value>", "update "),
        _cmd("delete", "Delete: <event_id> [cal_id]", "delete "),
        _cmd("search", "Search: <query> [cal_id] [count]", "search "),
        _cmd("help", "Show the calendar reference"),
    ],
    "gsheet": [
        _cmd("list", "List Google Sheets"),
        _cmd("read", "Read: <id> [range]", "read "),
        _cmd("create", "Create: <title>", "create "),
        _cmd("write", "Write: <id> | <range> | <values>", "write "),
        _cmd("append", "Append: <id> | <range> | <values>", "append "),
        _cmd("open", "Open local .xlsx: <path> [sheet]", "open "),
        _cmd("new", "New .xlsx: <path> [sheet] [headers]", "new "),
        _cmd("edit", "Edit cell: <path> | <cell> | <value>", "edit "),
        _cmd("addrow", "Add row: <path> | <values>", "addrow "),
        _cmd("stats", "Summary stats: <id_or_path> [sheet]", "stats "),
        _cmd("analyze", "Column analysis: <id_or_path> [columns]", "analyze "),
        _cmd("plot", "Plot: <id_or_path> | <x> | <y> [| title]", "plot "),
        _cmd("help", "Show the sheets reference"),
    ],
    "rea": [
        _cmd("authorized", "One-off authorized teardown: <url>", "authorized "),
        _cmd("authorize", "Add a host to the allowlist: <host>", "authorize "),
        _cmd("revoke", "Remove a host: <host>", "revoke "),
        _cmd("list", "Show the allowlist"),
        _cmd("status", "Show the allowlist and status"),
        _cmd("help", "Show the REA reference"),
    ],
    "osint": [
        _cmd("search", "Web intelligence: <query>", "search "),
        _cmd("camera", "Find public cameras: <country>", "camera "),
        _cmd("dork", "Google dorks: cameras|admin|logs|config|db|docs|cloud|dev", "dork "),
        _cmd("flight", "Track a flight: <callsign>", "flight "),
        _cmd("flight_tracker", "Regional flight map: [lat lon radius]", "flight_tracker "),
        _cmd("help", "Show the OSINT reference"),
    ],
    "comms": [
        _cmd("help", "Show the communication reference"),
    ],
    "jobs": [
        _cmd("list", "List dynamic skills"),
        _cmd("show", "Show a skill: <name>", "show "),
        _cmd("toggle", "Enable/disable a skill: <name>", "toggle "),
        _cmd("new", "Create a skill interactively"),
        _cmd("edit", "Edit a skill: <name>", "edit "),
        _cmd("delete", "Delete a skill: <name>", "delete "),
        _cmd("usage", "Show local skill usage and outcome counts"),
        _cmd("suggest", "Suggest skills that may need human-reviewed refinement"),
        _cmd("help", "Show the skills reference"),
    ],
    "life": [
        _cmd("status", "Current autopilot state"),
        _cmd("help", "Show the life reference"),
        _cmd("log", "Recent activity: [n]", "log "),
        _cmd("goals", "Active goals"),
        _cmd("goal", "add <title> | done <id>", "goal "),
        _cmd("commitments", "Open commitments"),
        _cmd("commitment", "add <text> | done <id>", "commitment "),
        _cmd("pause", "Pause autonomous work"),
        _cmd("resume", "Resume autonomous work"),
        _cmd("identity", "Show persona and identity"),
        _cmd("tick", "Run one autonomous cycle"),
        _cmd("awake", "Awake run: [task]", "awake "),
    ],
    "memory": [
        _cmd("status", "Show memory status"),
        _cmd("list", "Stored memory with provenance"),
        _cmd("search", "Hybrid keyword + semantic search: <query>", "search "),
        _cmd("history", "Search past conversation turns: <query>", "history "),
        _cmd("sessions", "List indexed conversation sessions"),
        _cmd("summarize-session", "Summarize and index a session: [session_id]", "summarize-session "),
        _cmd("profile", "Show the user profile"),
        _cmd("usermodel", "Show the inferred user model"),
        _cmd("add", "Teach a durable fact: <fact>", "add "),
        _cmd("forget", "Remove a profile fact: <text>", "forget "),
        _cmd("forget-item", "Forget a memory item: <layer> <id>", "forget-item "),
        _cmd("edit", "Edit an atom: <atom_id> <new text>", "edit "),
        _cmd("tombstones", "Show recent deletion tombstones"),
        _cmd("nudges", "List pending memory nudges"),
        _cmd("nudge", "Accept or dismiss a nudge: accept|dismiss <id>", "nudge "),
        _cmd("consolidate", "Merge duplicate atoms and scenarios"),
        _cmd("context", "Show context token breakdown"),
        _cmd("build-profile", "Rebuild the profile from previous chats"),
        _cmd("clear-profile", "Clear the profile"),
        _cmd("clear", "Clear layered memory (profile untouched)"),
        _cmd("help", "Show the memory reference"),
    ],
    "subagent": [
        _cmd("researcher", "Research subagent: <task>", "researcher | "),
        _cmd("coder", "Coding subagent: <task>", "coder | "),
        _cmd("reviewer", "Read-only review subagent: <task>", "reviewer | "),
        _cmd("planner", "Planning subagent without tools: <task>", "planner | "),
        _cmd("general", "General worker subagent: <task>", "general | "),
        _cmd("list", "List subagent roles and limits"),
    ],
    "browser": [
        _cmd("status", "Check Playwright, system browser and session state"),
        _cmd("install", "Show browser automation install instructions"),
        _cmd("open", "Navigate to a URL: <url>", "open "),
        _cmd("newtab", "Open a new tab: [url]", "newtab "),
        _cmd("tabs", "List open tabs"),
        _cmd("tab", "Switch to tab number: <n>", "tab "),
        _cmd("closetab", "Close a tab: [n]", "closetab "),
        _cmd("close", "Close the browser session"),
        _cmd("back", "Go back in history"),
        _cmd("forward", "Go forward in history"),
        _cmd("reload", "Reload the current page"),
        _cmd("info", "Show current URL, title and tab count"),
        _cmd("text", "Extract visible text: [selector]", "text "),
        _cmd("html", "Extract HTML: [selector]", "html "),
        _cmd("links", "List links: [selector]", "links "),
        _cmd("click", "Click an element: <selector>", "click "),
        _cmd("fill", "Fill an input: <selector> | <value>", "fill "),
        _cmd("select", "Select an option: <selector> | <value>", "select "),
        _cmd("press", "Press a key: <key>", "press "),
        _cmd("wait", "Wait ms or visible selector: <ms|selector>", "wait "),
        _cmd("screenshot", "Capture a screenshot: [path]", "screenshot "),
        _cmd("pdf", "Save the page as PDF: [path]", "pdf "),
    ],
    "voice": [
        _cmd("status", "Show TTS engine, voice, playback and auto-speak state"),
        _cmd("voices", "List installed local voices with gender"),
        _cmd("speak", "Speak text on the host: <text>", "speak "),
        _cmd("save", "Save speech audio: [path] | <text>", "save "),
        _cmd("stop", "Stop current speech playback"),
        _cmd("auto", "Speak chat replies automatically: on|off", "auto "),
        _cmd("gender", "Select voice gender: male|female|any", "gender "),
        _cmd("set", "Choose a specific installed voice: <name>", "set "),
        _cmd("help", "Show voice commands"),
    ],
    "security": [
        _cmd("status", "Show network and sandbox policy"),
        _cmd("safe", "Allowlist network + Docker shell when available"),
        _cmd("trusted_local", "Open network + host shell override"),
        _cmd("doctor", "Security audit; add --fix for safe fixes: [--fix]", "doctor "),
        _cmd("storage", "Show storage usage vs budgets"),
        _cmd("briefing", "Storage briefing with disk free space and trend: [options]", "briefing "),
        _cmd("prune", "Archive+remove oldest files over budgets"),
        _cmd("diagnostics", "Create a redacted diagnostics bundle: [path]", "diagnostics "),
        _cmd("allow", "Allow a host pattern: <host>", "allow "),
        _cmd("deny", "Deny a host pattern: <host>", "deny "),
        _cmd("remove", "Remove a host rule: <host>", "remove "),
    ],
    "persona": [
        _cmd("set", "Set the GRID persona: <name>", "set "),
        _cmd("clear", "Clear the persona"),
        _cmd("status", "Show the current persona"),
    ],
    "pb": [
        _cmd("status", "PocketBase status"),
        _cmd("start", "Start PocketBase"),
        _cmd("stop", "Stop PocketBase"),
        _cmd("install", "Download the PocketBase binary"),
        _cmd("sync", "Sync memory to PocketBase"),
    ],
    "video": [
        _cmd("list", "List bundled local video tools"),
        _cmd("doctor", "Check ffmpeg/ffprobe availability"),
        _cmd("contract", "Contract summary or one tool schema: [tool]", "contract "),
        _cmd("mcp", "Print MCP server preset for GRID"),
        _cmd("probe", "Inspect media: duration, resolution, fps, codecs", "probe "),
        _cmd("cut", "Cut clips/segments (lossless copy preferred)", "cut "),
        _cmd("fit", "Fit duration/aspect (9:16, 1:1, 16:9)", "fit "),
        _cmd("join", "Join clips with matching codecs", "join "),
        _cmd("caption", "Burn captions, SRT, karaoke or auto-transcribe", "caption "),
        _cmd("loudness", "Measure or normalize loudness (EBU R128)", "loudness "),
        _cmd("silence", "Detect or remove silences", "silence "),
        _cmd("audio", "Denoise, EQ, dynamics, ducking, fades", "audio "),
        _cmd("export", "Platform exports (YouTube/Shorts/TikTok)", "export "),
        _cmd("check", "Delivery QC checks", "check "),
        _cmd("verify", "Verify output against source", "verify "),
        _cmd("render", "Render a whole-edit project", "render "),
        _cmd("help", "Show video editor help"),
    ],
    "last30days": [
        _cmd("diagnose", "Check configured sources and optional keys"),
        _cmd("help", "Show recent-research usage and flags"),
    ],
    "cli_harness": [
        _cmd("list", "List CLI-Anything harnesses: [filter]", "list "),
        _cmd("search", "Search by name, category or description", "search "),
        _cmd("categories", "List harness categories with counts"),
        _cmd("info", "Show details and install command", "info "),
        _cmd("installed", "Show harnesses installed on PATH"),
        _cmd("install", "Show how to install a harness (no auto-install)", "install "),
        _cmd("run", "Run an installed harness", "run "),
        _cmd("help", "Show CLI-Anything help"),
    ],
    "machines": [
        _cmd("list", "List configured SSH/Docker machines"),
        _cmd("info", "Show one machine's settings", "info "),
        _cmd("doctor", "Check ssh/docker availability and machine config: [name]", "doctor "),
        _cmd("run", "Run a command on a named machine", "run "),
        _cmd("sandbox", "Show default sandbox backend/machine"),
        _cmd("help", "Show machines help"),
    ],
    "catalog": [
        _cmd("list", "Browse license-vetted catalog entries: [query]", "list "),
        _cmd("info", "Show catalog entry license/commit details", "info "),
        _cmd("installed", "Show bundled and imported catalog entries"),
        _cmd("import", "Import a pinned permissive skill (approval required)", "import "),
        _cmd("help", "Show catalog help"),
    ],
    "meeting": [
        _cmd("new", "Save notes from text: new <title> | <transcript>", "new "),
        _cmd("import", "Import a local transcript file: .txt/.md/.vtt/.srt/.json", "import "),
        _cmd("transcribe", "Transcribe local audio with local STT", "transcribe "),
        _cmd("list", "List saved meeting notes"),
        _cmd("show", "Show one meeting's Markdown notes", "show "),
        _cmd("search", "Search local meeting notes (FTS5)", "search "),
        _cmd("apply", "Link action items to GRID Life: apply <id> life [--goal]", "apply "),
        _cmd("calendar", "Export meeting + due actions as local .ics: calendar <id> [out.ics]", "calendar "),
        _cmd("delete", "Delete a meeting: delete <id> --yes", "delete "),
        _cmd("doctor", "Check meeting storage, local STT and optional Anarlog"),
        _cmd("help", "Show meeting notes help"),
    ],
    "ops": [
        _cmd("audit", "Security/config audit; add --fix for safe fixes: [--fix]", "audit "),
        _cmd("doctor", "Local sandbox doctor: Docker, backends, Landlock: [--json]", "doctor "),
        _cmd("storage", "Show storage usage vs budgets"),
        _cmd("briefing", "Storage briefing with disk free space and trend: [options]", "briefing "),
        _cmd("prune", "Archive+remove oldest files over budgets"),
        _cmd("diagnostics", "Create redacted diagnostics zip: [output path]", "diagnostics "),
        _cmd("help", "Show ops help"),
    ],
    "schedule": [
        _cmd("list", "List scheduled prompts"),
        _cmd("add", "Schedule a prompt: add <when> | <prompt>", "add in 10m | "),
        _cmd("edit", "Edit a schedule: edit <id> | <prompt>", "edit "),
        _cmd("remove", "Remove a scheduled prompt: <id>", "remove "),
        _cmd("pause", "Pause a schedule: <id>", "pause "),
        _cmd("resume", "Resume a schedule: <id>", "resume "),
        _cmd("run", "Run a schedule now: <id>", "run "),
        _cmd("help", "Show schedule usage"),
    ],
    "gateway": [
        _cmd("status", "Show messaging gateway channels"),
        _cmd("send", "Send via channel: <channel> <text>", "send "),
        _cmd("help", "Show gateway usage"),
    ],
    "export": [
        _cmd("txt", "Export the conversation as text"),
        _cmd("json", "Export the conversation as JSON"),
        _cmd("html", "Export the conversation as HTML"),
    ],
    "subagents": [
        _cmd("status", "Show limits and run counts"),
        _cmd("roles", "List subagent roles and tools"),
        _cmd("history", "Recent subagent runs"),
        _cmd("run", "Run a subagent: <role> | <task>", "run "),
        _cmd("start", "Start a background subagent: <role> | <task>", "start "),
        _cmd("jobs", "List background subagent jobs"),
        _cmd("steer", "Steer a background job: <id> | <text>", "steer "),
        _cmd("cancel", "Cancel a background job: <id>", "cancel "),
        _cmd("resume", "Resume a background job: <id>", "resume "),
    ],
    "ref": [
        _cmd("search", "Search offloaded outputs: <query>", "search "),
    ],
    "plugins": [
        _cmd("list", "List installed plugins"),
        _cmd("install", "Install a local plugin folder: install <path>", "install "),
        _cmd("enable", "Enable a plugin: <id>", "enable "),
        _cmd("disable", "Disable a plugin: <id>", "disable "),
        _cmd("remove", "Remove a plugin: <id>", "remove "),
        _cmd("run", "Run an enabled tool plugin: <id> | <input>", "run "),
        _cmd("help", "Show plugins usage"),
    ],
}

NESTED_SUBCOMMANDS: Dict[tuple, List[Dict[str, Any]]] = {
    ("life", "goal"): [
        _cmd("add", "Add a goal: <title>", "add "),
        _cmd("done", "Complete a goal: <id>", "done "),
    ],
    ("life", "commitment"): [
        _cmd("add", "Add a commitment: <text>", "add "),
        _cmd("done", "Complete a commitment: <id>", "done "),
    ],
}

# Top-level host-local commands served by POST /api/v1/command (plus UI commands).
HOST_COMMANDS: List[Dict[str, str]] = [
    {"name": "/help", "description": "Show available commands and host reference"},
    {"name": "/memory", "description": "Recall, edit or forget layered memory"},
    {"name": "/security", "description": "Network and sandbox policy preset"},
    {"name": "/subagents", "description": "Isolated subagents and background jobs"},
    {"name": "/browser", "description": "Headless browser automation"},
    {"name": "/voice", "description": "Local voice/TTS and voice selection"},
    {"name": "/life", "description": "GRID Life status, goals, diary and controls"},
    {"name": "/schedule", "description": "Scheduled prompts and delivery"},
    {"name": "/gateway", "description": "Messaging channel status and test sends"},
    {"name": "/rea", "description": "Authorized reverse-engineering teardown"},
    {"name": "/plan", "description": "Toggle planner mode", "template": "/plan "},
    {"name": "/compact", "description": "Compact stored history into a checkpoint"},
    {"name": "/prompt", "description": "Show prompt size and tool-surface stats"},
    {"name": "/ref", "description": "Read or search offloaded tool outputs", "template": "/ref "},
    {"name": "/jobs", "description": "Dynamic skill jobs"},
    {"name": "/pb", "description": "PocketBase status/start/stop/sync"},
    {"name": "/persona", "description": "View or set GRID persona"},
    {"name": "/social", "description": "Moltbook social platform"},
    {"name": "/comms", "description": "Communication tools reference"},
    {"name": "/ctf", "description": "Local CTF sandbox"},
    {"name": "/game", "description": "Game worlds and MiniGrid"},
    {"name": "/video", "description": "Local video editor"},
    {"name": "/last30days", "description": "Recent social/web research (last 30 days)"},
    {"name": "/cli_harness", "description": "CLI-Anything app harness catalog and runner"},
    {"name": "/machines", "description": "Run commands on named SSH/Docker machines"},
    {"name": "/catalog", "description": "License-vetted plugin/skill catalog and importer"},
    {"name": "/ops", "description": "Ops hygiene: audit, storage, prune, diagnostics"},
    {"name": "/gcal", "description": "Google Calendar"},
    {"name": "/gsheet", "description": "Google Sheets and Excel"},
    {"name": "/save", "description": "Save conversation memory"},
    {"name": "/export", "description": "Export chat history (txt/json/html)", "template": "/export "},
    {"name": "/model", "description": "Show the active model and available models"},
    {"name": "/tools", "description": "List every GRID tool"},
    {"name": "/pair", "description": "Show host URL and pairing code"},
    {"name": "/plugins", "description": "List, install, enable or remove local plugins", "template": "/plugins "},
]


def subcommands_for(name: str) -> List[Dict[str, Any]]:
    return list(SUBCOMMANDS.get((name or "").lower()) or [])


def nested_subcommands_for(name: str, subcommand: str) -> List[Dict[str, Any]]:
    return list(
        NESTED_SUBCOMMANDS.get(
            (
                (name or "").lstrip("/").lower(),
                (subcommand or "").lower(),
            )
        )
        or []
    )


def _catalog_subcommands(name: str) -> List[Dict[str, Any]]:
    key = (name or "").lstrip("/").lower()
    rows: List[Dict[str, Any]] = []
    for sub in subcommands_for(key):
        row = {
            "name": str(sub.get("name") or ""),
            "description": str(sub.get("description") or ""),
            "template": sub.get("template"),
        }
        nested = nested_subcommands_for(key, row["name"])
        if nested:
            row["subcommands"] = [
                {
                    "name": str(item.get("name") or ""),
                    "description": str(item.get("description") or ""),
                    "template": item.get("template"),
                }
                for item in nested
                if item.get("name")
            ]
        if row["name"]:
            rows.append(row)
    return rows


def build_command_catalog(
    tool_entries: Optional[List[Dict[str, str]]] = None,
) -> List[Dict[str, Any]]:
    """Return the unified slash-command catalog for every GRID client.

    Host-local commands come first, then any additional registered tools
    (all tools are callable as ``/toolname`` via the agent). Subcommands are
    attached from this module's canonical metadata, including third-level
    nested subcommands where defined.
    """
    rows: Dict[str, Dict[str, Any]] = {}
    for command in HOST_COMMANDS:
        name = str(command.get("name") or "").strip().lower()
        if not name:
            continue
        rows[name] = {
            "name": name,
            "description": str(command.get("description") or ""),
            "template": command.get("template"),
            "source": "host",
            "subcommands": _catalog_subcommands(name),
        }
    for tool in tool_entries or []:
        raw_name = str(tool.get("name") or "").strip()
        if not raw_name:
            continue
        name = "/" + raw_name.lstrip("/").lower()
        if name in rows:
            # Keep host-local source/metadata; fill subcommands if the host
            # entry had none.
            if not rows[name]["subcommands"]:
                rows[name]["subcommands"] = _catalog_subcommands(name)
            continue
        rows[name] = {
            "name": name,
            "description": str(tool.get("description") or ""),
            "template": f"{name} ",
            "source": "tool",
            "subcommands": _catalog_subcommands(name),
        }
    return [rows[key] for key in sorted(rows)]
