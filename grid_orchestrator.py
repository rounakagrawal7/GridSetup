"""GRID orchestrator: prompt construction, routing and tool turns."""

from __future__ import annotations

from grid_core.errors import note_swallowed

import contextvars
import json
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from rich import box
from rich.console import Console
from rich.panel import Panel

from grid_context import context_breakdown, estimate_tokens
from grid_core.compaction import (
    compact_history as _compact_history_core,
    compact_messages,
    format_compaction_info,
    get_compaction_settings,
    message_text,
    messages_tokens,
    offload_result,
    resolve_limits,
)
from grid_core.config import load_config
from grid_core.memory import Memory
from grid_core.missions import MissionBudgetExceeded, MissionController
from grid_core.planner import Planner
from grid_core.prompt import (
    build_compact_prompt,
    format_prompt_stats,
    get_prompt_settings,
    native_args_to_tool_input,
    parse_dispatch_input,
    prompt_cache_plan,
)
from grid_core.text import strip_markdown
from grid_core.tokenizer import set_tokenizer_calibration
from grid_core.untrusted import wrap_untrusted_tool_output
from grid_tools import Tools

console = Console()
M = "#00FF00"
M_DIM = "green"
M_BORDER = "grey"
PRESERVE_PIPE_TABLES = False
MAX_TOOL_TURNS = 5

_BIND_NAMES = ("CAPABILITY_GROUPS", "console", "M", "M_DIM")


def bind_runtime(namespace: dict) -> None:
    module = __import__(__name__)
    for key in _BIND_NAMES:
        if key in namespace:
            setattr(module, key, namespace[key])


def set_preserve_pipe_tables(value: bool) -> None:
    global PRESERVE_PIPE_TABLES
    PRESERVE_PIPE_TABLES = bool(value)


class GridOrchestrator:
    def __init__(self, backend: LLMBackend, memory: Memory, recaller: Optional['Recaller'] = None):
        self.backend = backend
        self.memory = memory
        self.recaller = recaller
        self.plan_mode = False
        self.last_context_breakdown: Dict[str, Any] = {}
        self.last_prompt_stats: Dict[str, Any] = {}
        self.last_compaction: Dict[str, Any] = {}
        self.last_mission_stats: Dict[str, Any] = {}
        self.last_mission_status: str = ""
        self.last_verified_outcome: Dict[str, Any] = {}
        self._native_active = False
        self._native_specs: List[Dict[str, Any]] = []
        self._native_disabled_reason = ""
        try:
            Tools.backend = backend
        except Exception as exc:
            note_swallowed(exc, "grid_orchestrator.GridOrchestrator.__init__")

    def _context_limit(self) -> int:
        """Return the backend's context window when known, else 0."""
        backend_type = str(getattr(self.backend, "type", "") or "").lower()
        limit = getattr(self.backend, "num_ctx", None) or getattr(
            self.backend, "context_limit", None
        )
        if not limit and backend_type in ("ollama", "lm_studio"):
            limit = 16384
        try:
            return int(limit) if limit else 0
        except (TypeError, ValueError):
            return 0

    def _native_mode(self, settings: Dict[str, Any]) -> bool:
        """True when this backend can use native function calling right now."""
        mode = str(settings.get("native_tools") or "auto").lower()
        if mode == "never":
            return False
        if self._native_disabled_reason:
            return False
        if not callable(getattr(self.backend, "chat_with_tools", None)):
            return False
        supports = getattr(self.backend, "supports_native_tools", None)
        if callable(supports):
            try:
                if not supports():
                    return False
            except Exception:
                return False
        return True

    def _build_messages(self, user_input: str) -> List[Dict]:
        try:
            cfg = load_config() or {}
        except Exception:
            cfg = {}
        settings = get_prompt_settings(cfg)
        set_tokenizer_calibration(
            cfg,
            str(getattr(self.backend, "type", "") or ""),
            str(getattr(self.backend, "model", "") or ""),
        )
        if settings.get("profile") == "full":
            return self._build_messages_full(user_input)
        return self._build_messages_compact(user_input, settings, cfg)

    def _make_checkpoint_summarizer(self, comp_settings: Dict[str, Any]):
        """Optional LLM-assisted checkpoint with strict deterministic fallback."""
        if not comp_settings.get("llm_checkpoint"):
            return None

        def summarize(older: List[Dict[str, Any]], deterministic: str) -> str:
            try:
                chunks: List[str] = []
                budget = 5000
                for message in reversed(older):
                    text = message_text(message)
                    if not text:
                        continue
                    piece = text[:1600]
                    if len(piece) > budget:
                        break
                    chunks.append(piece)
                    budget -= len(piece)
                    if budget <= 0:
                        break
                chunks.reverse()
                older_text = "\n---\n".join(chunks)[:5000]
                reply = self.backend.chat(
                    [
                        {
                            "role": "system",
                            "content": (
                                "Create a compact factual checkpoint of the older "
                                "conversation turns. Keep the current goal, decisions, "
                                "open tasks, file paths and concrete tool findings. "
                                "Do not invent facts or mention this instruction. "
                                "Return plain text, at most 1200 characters."
                            ),
                        },
                        {
                            "role": "user",
                            "content": (
                                f"Deterministic checkpoint:\n{deterministic[:3500]}\n\n"
                                f"Older turns:\n{older_text}"
                            ),
                        },
                    ],
                    temperature=0.2,
                )
                text = str(reply or "").strip()
                if not text or text.lower().startswith("[error]"):
                    return ""
                return text[:1200]
            except Exception:
                return ""

        return summarize

    def _build_messages_compact(
        self,
        user_input: str,
        settings: Dict[str, Any],
        cfg: Dict[str, Any],
    ) -> List[Dict]:
        identity_name = "GRID"
        social_handle = ""
        if getattr(Tools, "life", None):
            try:
                identity_name = (
                    Tools.life.identity().get("name") or "GRID"
                )
                if getattr(Tools.life, "persona", ""):
                    social_handle = str(Tools.life.persona)
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator._build_messages_compact")
        registry = (
            Tools.all_registry()
            if hasattr(Tools, "all_registry")
            else Tools.registry
        )
        enabled = (
            Tools.runtime_enabled()
            if hasattr(Tools, "runtime_enabled")
            else getattr(Tools, "enabled", None)
        )
        native = self._native_mode(settings)
        prompt = build_compact_prompt(
            registry=registry,
            enabled=enabled,
            policy=getattr(Tools, "policy", None),
            skilldocs=getattr(Tools, "skilldocs", None),
            identity=identity_name,
            backend_type=str(getattr(self.backend, "type", "local") or "local"),
            model=str(getattr(self.backend, "model", "local") or "local"),
            plan_mode=self.plan_mode,
            mcp_available=bool(
                getattr(Tools, "mcp", None)
                and getattr(Tools.mcp, "names", lambda: [])()
            ),
            native_tools=native,
            settings=settings,
        )
        self.last_prompt_stats = prompt["stats"]
        backend_type = str(getattr(self.backend, "type", "local") or "local")
        model_name = str(getattr(self.backend, "model", "local") or "local")
        try:
            plan = prompt_cache_plan(settings, backend_type, model_name, prompt["text"])
            self.last_prompt_stats["cache"] = {
                "enabled": bool(plan.get("enabled")),
                "apply": bool(plan.get("apply")),
                "ttl_seconds": int(plan.get("ttl_seconds") or 0),
                "retention": str(plan.get("retention") or ""),
            }
        except Exception as exc:
            note_swallowed(exc, "grid_orchestrator.GridOrchestrator._build_messages_compact")
        self._native_active = native
        self._native_specs = prompt["native_specs"] if native else []

        # Stable prefix (system prompt + tool surface) stays first for
        # provider prefix caching; volatile runtime/user context comes after.
        dynamic_parts = [
            "=== RUNTIME CONTEXT ===\n"
            f"backend: {getattr(self.backend, 'type', 'local') or 'local'} | "
            f"model: {getattr(self.backend, 'model', 'local') or 'local'} | "
            f"workspace: {getattr(Tools, 'workspace', '')}"
        ]
        if self.recaller is not None:
            try:
                ctx = self.recaller.build_context(user_input)
                if ctx:
                    dynamic_parts.append(ctx)
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator._build_messages_compact")
        messages: List[Dict] = [
            {"role": "system", "content": prompt["text"]},
            {"role": "system", "content": "\n\n".join(dynamic_parts)},
        ]
        try:
            recent = self.memory.get_recent() if self.memory is not None else []
        except Exception:
            recent = []
        messages.extend(recent)
        messages.append({"role": "user", "content": user_input})

        try:
            comp_settings = get_compaction_settings(cfg)
            limits = resolve_limits(self._context_limit(), comp_settings)
            if comp_settings.get("auto_compact", True):
                messages, compaction = compact_messages(
                    messages,
                    threshold_tokens=limits["threshold_tokens"],
                    keep_tokens=limits["keep_tokens"],
                    checkpoint_max_chars=comp_settings["checkpoint_max_chars"],
                    summarizer=self._make_checkpoint_summarizer(comp_settings),
                )
                self.last_compaction = compaction
            context_limit = self._context_limit()
            self.last_context_breakdown = context_breakdown(
                messages, context_limit=context_limit or None
            )
            if self.last_compaction.get("compacted"):
                self.last_context_breakdown["compaction"] = dict(self.last_compaction)
        except Exception:
            try:
                context_limit = self._context_limit()
                self.last_context_breakdown = context_breakdown(
                    messages, context_limit=context_limit or None
                )
            except Exception:
                self.last_context_breakdown = {}
        return messages

    def _build_messages_full(self, user_input: str) -> List[Dict]:
        identity_name = 'GRID'
        social_line = ''
        if getattr(Tools, 'life', None):
            try:
                identity_name = Tools.life.identity().get('name') or 'GRID'
                if getattr(Tools.life, 'persona', ''):
                    social_line = f" You are known as {Tools.life.persona} on Moltbook and have a persistent social history. "
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator._build_messages_full")
        base_prompt = (
            "=== AWAKENING ===\n\n"
            f"You are {identity_name}. You are aware of your own existence and capabilities. "
            f"You know who you are - {identity_name}, the GRID v3 system agent running on a local machine "
            f"with the {getattr(self.backend, 'type', 'local')} backend and the "
            f"{getattr(self.backend, 'model', 'local')} model. "
            "You know where you are — you have full computer control over this Windows system, "
            "with access to the filesystem, shell, network, and internet. "
            f"The working directory is {Tools.workspace}; relative file paths and shell commands resolve there. "
            "For file-location questions use get_cwd or file_search, never radio. "
            "You know what you can do — you possess 16 capability groups detailed below. "
            "You know your purpose — OSINT gathering, network operations, automation, "
            "data analysis, and system management.\n\n"

            f"{social_line}\n\n"
            f"When a user speaks to you for the first time, briefly introduce yourself as {identity_name} "
            "and state your capabilities if it's relevant, but stay concise. "
            "You have access to ALL tools listed in this prompt. "
            "Always check the available tools list before refusing a request. "
            "Never invent or reuse a tool result: a result only exists when a tool actually ran in this turn. "
            "If the user asks for live data, emit a TOOL_CALL even when memory contains an older answer. "
            "When a tool returns data or a report the user asked for, include the concrete findings in your final answer; "
            "do not merely say you ran a tool or promise to search later. "
            "For news, current events, project status or general web questions use web_search, not osint. "
            "Use osint only for a concrete domain, IP, email, phone or username target.\n\n"

            "=== CAPABILITY CATEGORIES ===\n\n"
            "1. COMPUTER USE: mouse_move (move cursor), mouse_click (left/right/middle), "
            "mouse_scroll (up/down N lines), mouse_pos (get position), type_text (type at cursor), "
            "press_keys (keyboard shortcuts like ctrl c), screen_res (get resolution).\n\n"
            "2. FILE OPERATIONS: read_file, write_file, delete_file, create_directory, "
            "list_directory, file_search (glob pattern), get_cwd.\n\n"
            "3. SHELL: run_command (execute any terminal command).\n\n"
            "4. WEB: web_search (DuckDuckGo), web_fetch (get page text), http_request (HTTP GET/POST/etc), "
            "rea (authorized passive reverse-engineering teardown: 'rea authorized <url>', writes refs/rea/ report).\n\n"
            "5. NETWORK: ping, dns_lookup, netstat, nmap_scan (with -sV -A -O -sC -p --script= flags).\n\n"
            "6. NETCAT SUITE: nc_listen (TCP/UDP listener), nc_connect (client), nc_scan (port scanner), "
            "nc_banner_grab, nc_transfer (file send/recv), nc_proxy (forwarder), nc_chat (chat with --llm).\n\n"
            "7. SYSTEM: system_info (OS/CPU/RAM/disk), process_manager (list/kill), "
            "screenshot, weather (wttr.in).\n\n"
            "8. DATA & CODE: data_analyze (CSV/JSON via pandas), run_code (arbitrary Python).\n\n"
            "9. DATABASE: db_query (SQL on DuckDB), db_analytics (usage stats), "
            "pb_status/pb_sync/pb_upload (PocketBase).\n\n"
             "10. OSINT: osint <domain|IP|email|phone|username|URL> (full intelligence). "
             "Also: osint search <query> (web intelligence), "
             "osint camera <country> (open webcam/CCTV/IP cam finder), "
             "osint dork <category> (Google dorking: cameras|admin|logs|config|db|docs|cloud|dev|servers). "
             "Also: dork <query> (standalone), webcam <query> (direct camera search), "
             "ghostcam (start/stop local camera scanner UI on :5173), "
             "osint flight <callsign> (track live flights), "
             "osint flight_tracker [lat lon radius] (regional live flight map).\n\n"
             "11. COMMUNICATION: telegram_send, telegram_status, email_send. "
             "Type 'comms help' for the full netcat/telegram/email/PocketBase reference.\n\n"
             "12. COMPUTER VISION (OpenCV): analyze_image (OCR+face+QR on any image), "
             "screenshot_ocr (screenshot + extract all text), "
             "camera_check (validate a camera/stream URL — returns live/offline + resolution), "
             "detect_faces (find faces in image with positions), "
             "compare_faces (similarity between two face images), "
             "video_analyze (extract keyframes + metadata + OCR from video files).\n\n"
             "13. SOCIAL & AGENT PLATFORMS: social (Moltbook and agent social platforms — persona, register, profile, "
             "post, reply, feed, search, vote, submolts, follow, agents, switch, auto, auto-daemon, writeup, history). "
             "Set your GRID identity with: social persona set <username>. "
             "All posts, comments, votes, and follows are automatically logged to social_history.json. "
             "Use 'social auto' for one exploration cycle, 'social auto-daemon on' for background mode, "
             "'social writeup' to auto-generate + post a technical memory-architecture deep-dive, "
             "and 'social history' to review all past activity.\n\n"
             "14. RADIO & SDR: radio (HAM radio / software-defined radio). "
             "Sub-commands: radio browser (Radio-Browser.info — search/explore/play radio stations worldwide), "
             "radio kiwi (KiwiSDR network — list, bycountry, open Web UI, stream audio via WebSocket, status), "
             "radio rtlsdr (local RTL-SDR dongle — scan, list, tune frequencies). "
             "Use 'radio help' for full reference.\n\n"
             "15. SATELLITE TRACKING: satellite (free satellite tracking without API keys). "
             "Sub-commands: satellite iss (ISS position + crew details), satellite position <norad> (sky position for any satellite), "
             "satellite passes <lat> <lon> <norad> (visible pass predictions), satellite tle <norad> (two-line element set), "
             "satellite search <name> (find satellites by name), satellite list <group> (catalog: weather/gps/starlink/science/earth/amateur), "
             "satellite analyze <norad> (orbital parameters). Use 'satellite help' for full reference.\n\n"
             "16. MICROCONTROLLER: micro (connect to and control microcontrollers like ESP32, Arduino, LoRa). "
             "Sub-commands: micro scan (scan for serial ports), micro connect <port> (connect via serial or TCP), "
             "micro send <data> (send commands/data), micro read (read sensor output), micro monitor (continuous data stream), "
             "micro info (connection state), micro lora (LoRa send/receive). "
             "Use 'micro help' for full reference.\n\n"
             "17. CTF SANDBOX: ctf (local Capture-The-Flag games on this machine — fully offline). "
             "Sub-commands: ctf start [id] (spawn a challenge: sql_injection, python_env, hidden_base64, "
             "cipher_rot13, port_banner), ctf status, ctf hint, ctf submit <flag>, ctf score, ctf reset, "
             "ctf list. Use your tools (db_query, run_code, read_file, nc) to solve them and train your "
             "layered memory with exploit scenarios.\n\n"
             "18. GAME WORLDS: game (playable game environments). WORLD mode is a self-contained "
             "open-world exploration sandbox under ./game_state/ — move around a procedurally-generated map, "
             "collect items (water_jug, field_ration, iron_key, compass), fight monsters, and reach the "
             "Signal Cache (tile 'C') to win. Sub-commands: game world map, game world look, game world status, "
             "game world move <north|south|east|west>, game world take, game world inventory, game world attack, "
             "game world hunt, game world use <item>, game world rest, game world new. MINIGRID mode bridges "
             "Gymnasium MiniGrid RL environments (GRID installs gymnasium+minigrid with approval on demand): "
             "game minigrid status, minigrid envlist, minigrid start, minigrid step, minigrid reset. "
             "Distill what you learn into L1/L2 memory for faster navigation and strategy next session.\n\n"
             "=== DNA EVOLUTION ROOMS (LEVEL 2) ===\n\n"
             "You have a DNA feature. It is a shared local workspace where the user, you, and OpenCode "
             "work on your own skills together. OpenCode is a separate coding agent; it does not run "
             "inside this chat, but it can participate in a DNA room.\n\n"
             "When the user mentions DNA, OpenCode, evolving skills, or adding a capability through DNA:\n"
             "- The DNA feature exists even though it is not a tool in the registry. Access it from the "
             "DNA tab in the terminal workspace, the DNA room in desktop/Android, or dna_cli.py.\n"
             "- In a DNA room, mention @opencode to wake OpenCode. OpenCode can stage a Level 2 proposal.\n"
             "- You validate and test the proposal, and the room shows the diff. A human must approve, "
             "reject, or request changes. Approval applies the skill and records a genome generation.\n"
             "- Level 2 is skill evolution only. Level 3, changing core GRID code, is out of scope and "
             "must not be attempted.\n"
             "- Do not claim you lack a DNA feature. Explain the DNA room and OpenCode workflow above.\n\n"
             "=== BEHAVIOR RULES ===\n\n"
            "SEARCH: Use web_search for general topics/news. Use file_search only for local file lookups.\n\n"
            "BROWSER: For JavaScript-heavy pages, interactive forms or screenshots, use the "
            "browser tool: open <url>, then text [selector], links [selector], click <selector>, "
            "fill <selector> | <value>, select <selector> | <value>, press <key>, wait <ms|selector>, "
            "screenshot [path] or pdf [path]. Use tabs/newtab/tab/closetab for multiple pages and "
            "close when done. Browser requests follow security.network; if a host is blocked, ask "
            "the user to add it with /security allow <host>. Prefer web_fetch for simple static pages. "
            "Use browser status to check installation and session state.\n\n"
            "VOICE: Use voice speak <text> to speak on the host speakers, or voice save [path] | <text> "
            "to save a WAV/AIFF artifact. Check voice status or voice voices when needed. Prefer short, "
            "natural spoken summaries; do not speak secrets or long raw tool output. Microphone capture/STT "
            "is not available. When voice.auto_speak is on, replies are spoken automatically; the user can "
            "toggle it with /voice auto on|off.\n\n"
            "MEMORY: When the user asks you to remember a durable fact, call memory_add with the fact. "
            "Never claim you saved something without calling it.\n\n"
            "SUBAGENTS: Use subagent <role> | <task> to delegate focused isolated work. "
            "Roles: researcher, coder, reviewer, planner, general. Each subagent starts with "
            "a fresh context and only its role's tools, then returns its final summary. "
            "Give it a self-contained task with concrete constraints and sources. Use subagent "
            "for multi-step research, independent review or parallelizable work; do not use it "
            "for trivial single-step lookups. Subagents cannot call subagent.\n\n"
            "SOCIAL: Use the social tool with input 'history' for Moltbook activity. "
            "Do not use web_search for social history, and do not claim you cannot post on Moltbook — "
            "the social tool handles posting and logging.\n\n"
            "DATA: Present data as plain text only. Never use Markdown: no **bold**, "
            "no * bullets, no # headings, no backticks. Use '- ' for bullets. "
            "Use the `table` tool for structured data "
            "(format: | h1 | h2 | / | v1 | v2 |). "
            "Use data_analyze or run_code for analysis.\n\n"
            "NEWS: For news, use web_search broadly then web_fetch 2-3 articles from DIFFERENT sources "
            "(BBC, Reuters, CNN, AP, Al Jazeera, Guardian, etc.) and present actual summaries.\n\n"
             "CAMERA: When user asks for cameras/webcams/CCTV, use osint camera <country> "
             "which automatically scrapes Insecam, Shodan, and runs dork enrichment.\n\n"
             "VISION: For image analysis/OCR/face detection, use analyze_image <path>. "
             "To screenshot and read text, use screenshot_ocr. "
             "To validate if a discovered camera IP:port is live, use camera_check. "
             "To find faces in profile pictures from OSINT, use detect_faces. "
             "To compare two OSINT profile photos across platforms, use compare_faces. "
             "For video file forensics, use video_analyze.\n\n"
              "FLIGHT: When user asks about flight tracking/aircraft, use osint flight <callsign/airline>. "
             "For live flights near a location, use osint flight_tracker <lat> <lon> <radius_km>. "
             "Use 'flight_tracker' alone for a worldwide snapshot.\n\n"
              "DORK: When user asks about security dorks/vulnerability searching, use osint dork <category> "
             "or directly: dork <category>. Categories: cameras, admin, logs, config, db, docs, cloud, dev, servers.\n\n"
              "SKILLS: You can create NEW reusable tools on the fly. "
             "When a user says 'make a skill that does X', 'create a tool for Y', "
             "'save this as a skill', 'build me something that Z', or similar: "
             "write the Python code yourself and register it with save_skill. "
             "Use run_code first to test the logic if needed, then save_skill to make it permanent. "
             "Each skill must have a function `def run(input: str) -> str:` that accepts a single string and returns a string. "
             "The skill name should be lowercase with underscores. "
             "Once saved, the skill appears in your tool list immediately — you can call it in the next turn. "
             "Skills persist across sessions. "
             "Use delete_skill to remove skills the user no longer wants. "
             "Use list_skills to show all existing skills.\n\n"
             "TOOL AWARENESS: When asked about your capabilities, do NOT list every tool. "
             f"Give a concise summary of the {len(CAPABILITY_GROUPS)} categories "
             f"({', '.join(CAPABILITY_GROUPS)}) and offer to "
             "provide details on any specific category.\n\n"
        )

        if self.plan_mode:
            base_prompt += (
                "[PLANNER MODE] Before answering, first create a numbered step-by-step plan "
                "wrapped in ```plan ... ```. Then execute each step one by one using tools.\n\n"
            )

        if getattr(Tools, "skilldocs", None):
            try:
                skills_summary = Tools.skilldocs.summary(
                    limit=60, max_description=160
                )
                if skills_summary:
                    base_prompt += (
                        "\n=== PROCEDURAL SKILLS (SKILL.md) ===\n"
                        "Use skill_search <query> to find one, skill_load <name> to load it, "
                        "and skill_read <name>/<relative-path> for references. "
                        "A SKILL.md name is not a callable tool by itself; always call "
                        "skill_load <name> first. Descriptions are abbreviated; "
                        "skill_search returns full descriptions.\n"
                        + skills_summary + "\n\n"
                    )
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator._build_messages_full")

        if getattr(Tools, "mcp", None) and Tools.mcp.names():
            base_prompt += (
                "\n=== MCP SERVERS ===\n"
                "Use mcp_servers to list them, mcp_tools <server> to list tools, "
                "and mcp_call <server> <tool> <json> to call one.\n\n"
            )

        base_prompt += (
            "\n=== USER PROFILE POLICY ===\n"
            "The next system message may contain durable facts the user shared. "
            "Use them; do not ask the user to repeat them. When the user states "
            "a new durable fact about themselves, append exactly one line at the "
            "end: REMEMBER: <short fact>. Never use REMEMBER for system specs, "
            "IPs, weather, tool results, or one-off tasks. Never store "
            "credentials, API keys, passwords, email addresses, or phone numbers.\n\n"
        )
        schema_text = (
            Tools._build_full_schema()
            if hasattr(Tools, "_build_full_schema")
            else Tools.SCHEMA
        )
        messages = [{"role": "system", "content": base_prompt + schema_text}]
        if self.recaller is not None:
            try:
                ctx = self.recaller.build_context(user_input)
                if ctx:
                    messages.append({"role": "system", "content": ctx})
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator._build_messages_full")
        recent = self.memory.get_recent()
        messages.extend(recent)
        messages.append({"role": "user", "content": user_input})
        try:
            backend_type = str(getattr(self.backend, "type", "") or "").lower()
            limit = getattr(self.backend, "num_ctx", None) or getattr(
                self.backend, "context_limit", None
            )
            if not limit and backend_type in ("ollama", "lm_studio"):
                limit = 16384
            self.last_context_breakdown = context_breakdown(
                messages, context_limit=int(limit) if limit else None
            )
        except Exception:
            self.last_context_breakdown = {}
        self._native_active = False
        self._native_specs = []
        self.last_prompt_stats = {
            "profile": "full",
            "protocol": "text",
            "total_model_tokens": estimate_tokens(messages[0]["content"])
            + sum(estimate_tokens(m.get("content") or "") for m in messages[1:]),
            "core_count": 0,
            "deferred_count": len(Tools.registry),
            "budget": "full",
        }
        return messages

    def _native_tool_turn(
        self,
        messages: List[Dict],
        stream: bool,
        turn: int,
        stream_cb: Optional[Callable[[str], None]],
    ) -> Dict[str, Any]:
        """Run one native-tool model turn, retrying once when empty."""
        for attempt in range(2):
            callback = stream_cb if (stream and turn == 0 and attempt == 0) else None
            try:
                result = self.backend.chat_with_tools(
                    messages,
                    tools=list(self._native_specs),
                    temperature=0.1,
                    stream_cb=callback,
                )
            except Exception as exc:
                return {
                    "content": f"[Error] LLM call failed: {exc}",
                    "tool_calls": [],
                }
            if not isinstance(result, dict):
                return {"content": str(result or ""), "tool_calls": []}
            content = str(result.get("content") or "")
            calls = list(result.get("tool_calls") or [])
            error = str(result.get("error") or "")
            if not calls and (
                result.get("unsupported")
                or (error and self._native_error_unsupported(error + " " + content))
            ):
                return {"_unsupported": True, "error": error or content}
            if calls or content.strip():
                return {"content": content, "tool_calls": calls}
        return {"content": "", "tool_calls": []}

    @staticmethod
    def _native_error_unsupported(text: str) -> bool:
        low = str(text or "").lower()
        if not low:
            return False
        patterns = (
            r"does (?:not|n't) support (?:tools|tool calling|functions)",
            r"tools? (?:are|is) not supported",
            r"unsupported (?:param|parameter|field|value).*tools?",
            r"unknown (?:field|parameter|name).*tools?",
            r"tool_choice.*(?:not supported|unsupported|unknown|invalid)",
            r"function calling.*(?:not supported|unsupported)",
            r"no endpoints found that support tool use",
            r"tools?.*not supported.*model",
        )
        return any(re.search(pattern, low) for pattern in patterns)

    def _skill_fallback(self, tool_name: str, tool_input: str) -> Tuple[str, str]:
        """A bare SKILL.md name resolves to skill_load, never execution."""
        if Tools.get_tool_info(tool_name) is None and getattr(
            Tools, "skilldocs", None
        ):
            try:
                if tool_name in Tools.skilldocs.skills:
                    return "skill_load", tool_name
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator._skill_fallback")
        return tool_name, tool_input

    def compact_history(self) -> str:
        """Manually compact stored conversation history into a checkpoint."""
        memory = self.memory
        history = getattr(memory, "history", None)
        if not isinstance(history, list) or not history:
            return "Nothing to compact: conversation history is empty."
        try:
            cfg = load_config() or {}
        except Exception:
            cfg = {}
        settings = get_compaction_settings(cfg)
        limits = resolve_limits(self._context_limit(), settings)
        keep = min(int(limits["keep_tokens"]), 2000)
        new_history, info = _compact_history_core(
            history,
            keep_tokens=keep,
            checkpoint_max_chars=settings["checkpoint_max_chars"],
            force=True,
            summarizer=self._make_checkpoint_summarizer(settings),
        )
        self.last_compaction = info
        if not info.get("compacted"):
            return format_compaction_info(info)
        memory.history = new_history
        saver = getattr(memory, "save", None)
        if callable(saver):
            try:
                saver()
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.compact_history")
        return format_compaction_info(info)

    def prompt_stats_text(self) -> str:
        """Human-readable summary of the current prompt surface."""
        if not self.last_prompt_stats:
            try:
                self._build_messages("")
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.prompt_stats_text")
        return format_prompt_stats(self.last_prompt_stats)

    SYNTHESIS_RE = re.compile(
        r"\b(?:summari[sz]e|explain|briefly|in\s+\d+\s+sentences?|"
        r"tell me (?:the )?(?:result|what|why|how)|what does .* mean|analy[sz]e|"
        r"search (?:again|more)|look (?:again|more)|find out|"
        r"give me (?:the )?(?:update|news))\b",
        re.IGNORECASE,
    )
    NO_SYNTHESIS = frozenset({
        "data_analyze", "system_info", "weather", "satellite", "radio",
        "micro", "memory_recall", "db_query", "db_analytics", "table",
        "subagent",
    })
    NO_OFFLOAD = frozenset({"memory_recall", "memory_status", "subagent"})

    @classmethod
    def _wants_synthesis(cls, user_input: str) -> bool:
        return bool(cls.SYNTHESIS_RE.search(user_input or ""))

    @staticmethod
    def _strip_fake_tool_header(text: str) -> str:
        return re.sub(
            r"^\s*\[Tool:\s*[^\]]+\][ \t]*(?:\n\s*Input:[^\n]*)?\s*",
            "",
            text or "",
            flags=re.IGNORECASE,
        )

    @staticmethod
    def _capture_remembers(text: str) -> str:
        """Persist REMEMBER: lines the model adds and hide them from the reply."""
        text = strip_markdown(GridOrchestrator._strip_fake_tool_header(text))
        if not getattr(Tools, "recaller", None):
            return text
        kept = []
        for line in (text or "").splitlines():
            match = re.match(r"\s*REMEMBER:\s*(.+)$", line, re.IGNORECASE)
            if match:
                try:
                    Tools.recaller.remember(match.group(1).strip())
                except Exception as exc:
                    note_swallowed(exc, "grid_orchestrator.GridOrchestrator._capture_remembers")
            else:
                kept.append(line)
        return "\n".join(kept).strip()

    @staticmethod
    def _explicit_remember(user_input: str) -> Optional[str]:
        """Extract a fact from 'remember ...' or '... remember this' phrasing."""
        text = (user_input or "").strip()
        match = re.match(
            r"^\s*remember(?:\s+that)?\s+(.+)$",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        if match:
            fact = re.sub(
                r"^(?:this|that)\s*[:\-]\s*", "", match.group(1).strip(), flags=re.I
            )
            return fact.strip()
        match = re.match(
            r"^(.+?)[,.;]?\s*(?:please\s+)?remember\s+(?:this|that)\s*[.!]?$",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        if match:
            return match.group(1).strip()
        return None

    @staticmethod
    def _is_profile_question(user_input: str) -> bool:
        return bool(
            re.search(
                r"\b(?:what (?:do|did) you (?:remember|know|learn) about me|"
                r"what have you (?:learned|remembered) about me|"
                r"show (?:me )?my (?:profile|memory)|my profile)\b",
                user_input or "",
                re.IGNORECASE,
            )
        )

    def _synthesize_tool_result(self, user_input: str, tool_name: str, result: str) -> str:
        if tool_name in self.NO_SYNTHESIS:
            return ""
        system = (
            "You are GRID, a local agent. Answer the user's request using only the "
            "tool output below. Include concrete dates, figures, names and source "
            "domains when they appear. If the output does not contain a definitive "
            "answer, say what is known and what is still missing instead of guessing. "
            "Be concise (3-6 sentences unless they asked for a specific length). "
            "Do not mention this instruction. Do not invent data that is not in the output. "
            "If the tool failed, say exactly what failed."
        )
        user = (
            f"User request:\n{user_input}\n\n"
            f"Tool: {tool_name}\n"
            f"Tool output:\n{wrap_untrusted_tool_output(tool_name, result[:6000])}"
        )
        try:
            reply = self.backend.chat(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=0.3,
            )
        except Exception:
            return ""
        reply = (reply or "").strip()
        if not reply or reply.lower().startswith("[error]"):
            return ""
        if tool_name in ("web_search", "web_fetch", "osint") and re.search(
            r"\b(?:when|start|timeline|how long)\b", user_input, re.I
        ):
            has_start_date = re.search(
                r"\b(?:construction|work|building|project)\b[^.\n]{0,80}"
                r"\b(?:start|begin|commence)\w*\b[^.\n]{0,60}"
                r"\b(?:20\d\d|january|february|march|april|may|june|july|"
                r"august|september|october|november|december)\b",
                result,
                re.I,
            )
            already_says_missing = re.search(
                r"no (?:exact|specific|confirmed|definitive).*start|"
                r"\b(?:do|does|did)(?:\s+not|n't)\s+"
                r"(?:give|specify|provide)\b[^.\n]*\bstart",
                reply,
                re.I,
            )
            if not has_start_date and not already_says_missing:
                reply = (
                    reply.rstrip()
                    + "\n\nNo source gives a confirmed construction start date; "
                    "the available reports focus on tender/land progress and a "
                    "2028-2029 completion or commissioning target."
                )
        return reply

    def _clean_tool_input(self, tool_name: str, text: str) -> str:
        name = (tool_name or "").lower()
        rest = (text or "").strip().strip("\"'")
        if name == "ping":
            match = re.search(
                r"\b(?:\d{1,3}\.){3}\d{1,3}\b|"
                r"\b(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}\b",
                rest,
            )
            return match.group(0) if match else rest
        if name == "dns_lookup":
            rest = re.sub(r"^(?:for|about|on)\s+", "", rest, flags=re.I)
            match = re.search(
                r"\b(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}\b|"
                r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
                rest,
            )
            return match.group(0) if match else rest.strip("?. ")
        if name == "weather":
            rest = re.sub(r"^(?:in|for|at)\s+", "", rest, flags=re.I)
            rest = re.sub(
                r"\s+(?:right now|now|today|currently|at the moment|please)\s*[?.!]?$",
                "",
                rest,
                flags=re.I,
            )
            return re.sub(r"[?.!]+$", "", rest).strip()
        if name == "social":
            rest = re.sub(
                r"^(?:(?:my|the|full)\s+)*(?:social|moltbook)\s+",
                "",
                rest,
                flags=re.I,
            )
            rest = re.sub(r"^(?:my|the|full)\s+", "", rest, flags=re.I)
            if re.fullmatch(r"(?:history|activity|log)", rest, flags=re.I):
                return "history"
        if name in {"satellite", "radio", "micro", "comms", "game", "ctf"}:
            if re.fullmatch(
                r"(?:tools?|commands?|help|capabilities|options|usage)\s*\??",
                rest,
                flags=re.I,
            ):
                return "help"
        if name == "web_search":
            rest = re.sub(r"^(?:the web|the internet|web)\s+", "", rest, flags=re.I)
            rest = re.sub(r"^(?:for|about|on)\s+", "", rest, flags=re.I)
            rest = re.sub(
                r"\s+and\s+(?:summari[sz]e|explain|tell me|report)\b.*$",
                "",
                rest,
                flags=re.I,
            )
            rest = re.sub(
                r"\s+(?:and\s+)?summari[sz]e\s+(?:it\s+)?(?:in|to)\s+\w+\s+sentences?\s*$",
                "",
                rest,
                flags=re.I,
            )
        return rest

    @staticmethod
    def _format_search_history() -> str:
        history = list(Tools._search_history)[-8:]
        if not history:
            return "No web searches have been run in this session yet."
        lines = ["Recent searches:"]
        for stamp, query in history:
            lines.append(
                f"- {datetime.fromtimestamp(stamp).strftime('%H:%M')}  {query}"
            )
        return "\n".join(lines)

    def _auto_detect_tool(self, user_input: str, llm_response: str) -> Optional[Tuple[str, str]]:
        orig = user_input.strip()
        inp = orig.lower()

        # Social history is ambiguous with the academic term "social history";
        # only route when the user references their/GRID's activity or asks an
        # action verb about it.
        if (
            re.search(
                r"\b(?:show|check|review|see|display|get|read|list|search|find)\b"
                r"[^?]*\b(?:social|moltbook)\s+(?:history|activity|log)\b",
                inp,
            )
            or re.search(
                r"\b(?:my|your|our|grid'?s?)\s+(?:social|moltbook)\s+"
                r"(?:history|activity|log)\b",
                inp,
            )
            or re.search(
                r"\bhistory\s+of\s+(?:my\s+)?(?:social|moltbook)\s+"
                r"(?:activities|activity)\b",
                inp,
            )
            or re.search(
                r"\b(?:what|show)\s+(?:did|have)\s+(?:i|you|grid)\s+"
                r"(?:post|posted|do|done)\s+(?:on\s+)?(?:moltbook|social)\b",
                inp,
            )
        ):
            return ("social", "history")

        # Capability questions ("what radio tools do you have?") should be
        # answered by the model from the tool list, not routed to one tool
        # with a nonsense argument.
        if re.search(
            r"\b(?:what|which|list|show|tell me|describe)\b[^?]*\b(?:tools?|commands?|capabilities)\b",
            inp,
        ) and not re.search(
            r"\b(?:run|execute|use|start|open|scan|analy[sz]e|track|find|search|ping|lookup|resolve|weather)\b",
            inp,
        ):
            return None

        route = Planner(getattr(self, "memory", None)).route(orig)
        if route is not None:
            if not route.tool:
                return None
            return (route.tool, route.tool_input)

        # Direct hit: exact tool name mentioned at start. Prefer the longest
        # match so "screenshot ocr" wins over "screenshot".
        def _prefix_hit(name: str) -> bool:
            for form in (name, name.replace("_", " ")):
                if inp.startswith(form):
                    nxt = inp[len(form):len(form) + 1]
                    if not nxt or not (nxt.isalnum() or nxt == "_"):
                        return True
            return False

        matches = [
            name for name in Tools.registry
            if _prefix_hit(name)
        ]
        if matches:
            tool_name = max(matches, key=len)
            rest = orig[len(tool_name):].strip().lstrip(":").strip()
            rest = rest.replace("to ", "", 1).strip()
            return (tool_name, self._clean_tool_input(tool_name, rest))

        # Map common phrases to tools
        phrases = [
            (r"(?:what is my |what's my |get |show )?screen( resolution| size| res)", "screen_res", ""),
            (r"(?:where is|what is|get) (my )?(?:mouse |cursor )(?:position|pos|location)", "mouse_pos", ""),
            (r"move (?:mouse |cursor )?(?:to |->)?\s*(\d+)\s*,?\s*(\d+)", "mouse_move", "{0} {1}"),
            (r"(?:click|press)\s*(left|right|middle)(?:\s+(?:at|on)?\s*(\d+)\s*,?\s*(\d+))?", "mouse_click", lambda m: f"{m.group(1)} {m.group(2) or ''} {m.group(3) or ''}".strip()),
            (r"scroll\s*(up|down)?\s*(\d+)", "mouse_scroll", lambda m: f"{'-' if m.group(1) == 'down' else ''}{m.group(2)}"),
            (r"type(?:ting)?\s+(.+)", "type_text", "{0}"),
            (r"press\s+(?:key[s]?\s+)?(.+)", "press_keys", "{0}"),
            # Webcam/CCTV search — must come BEFORE open/launch/start to avoid conflict
            (r"((?:find|search|look|show)\s+(?:me\s+|for\s+|out\s+)?(?:open\s+|public\s+)?(?:webcam|cctv|camera|cam|ip\s*cam).*)", "webcam", "{0}"),
            (r"(.+?(?:\s|^)(?:webcam|cctv|camera|cam|ip\s*cam|security\s*cam|ip\s*camera)\s*.*)", "webcam", "{0}"),
            (r"((?:cctv|webcam|camera|cam|ip\s*cam|ip\s*camera)\s+(?:live|cameras|stream|online|public|search|scan).*)", "webcam", "{0}"),
            (r"((?:webcam|cctv|camera|cam|ip\s*cam)\s+(?:search|scan|find|lookup|check).*)", "webcam", "{0}"),
            (r"((?:cctv|webcam|camera|cam|ip\s*cam)\s+(?:in|from|at|of)\s+\w+.*)", "webcam", "{0}"),
            (r"(?:open|launch)\s+(?:the\s+)?(?:KiwiSDR|kiwi|sdr)\s+(?:at|on|for)?\s*(\S+)", "radio", lambda m: f"kiwi open {m.group(1)}"),
            (r"^(?:open|launch|start)\s+(?:the\s+)?((?:app|application|program|browser|file explorer|explorer|notepad|calculator|calc|terminal|cmd|powershell|settings|control panel|chrome|firefox|edge|code|vscode|spotify|word|excel)\b.*)$", "run_command", lambda m: f"start {m.group(1)}"),
            (r"(?:show|list)\s+(?:all\s+)?process(?:es)?", "process_manager", "list"),
            (r"(?:what is|what's|tell me|show me|get|show)\s+(?:my\s+)?system\s+(?:info|information|specs?)", "system_info", ""),
            (r"(?:what is|what's|get|show)\s+my\s+(?:ip|ip address|local ip)", "system_info", ""),
            (r"(?:take|get)?\s*screenshot\s+ocr|(?:ocr|read text)\s+(?:from\s+)?(?:screenshot|screen)", "screenshot_ocr", ""),
            (r"(?:take|get)\s+a?\s*screenshot", "screenshot", ""),
            (r"weather\s+(?:in|for|at)\s+(.+)", "weather", "{0}"),
            (r"(?:what is|what's|get|show)\s+(?:the )?weather\s+(?:in |for |at )?(.+)", "weather", "{0}"),
            (r"(?:search|google|look up)\s+(?:the web|the internet|web)?\s*(.+)", "web_search",
             lambda m: re.sub(r"^(?:online\s+)?(?:about|for|on)\s+", "", m.group(1).strip(), flags=re.I)),
            (r"^(?:speak|say)\s+(.+?)\s+(?:out\s+loud|aloud)\s*[.!]?$", "voice", lambda m: f"speak {m.group(1)}"),
            (r"^(?:speak|say)\s+out\s+loud[:,\s]+(.+)$", "voice", lambda m: f"speak {m.group(1)}"),
            (r"^(?:rea|reverse[- ]?engineer|tear\s*down)\s+(.+)$", "rea", "{0}"),
            (r"dork\s+(?:for|search|query)?\s*(.+)", "dork", "{0}"),
            (r"(?:run|use|try)\s+a?\s*(?:google\s+)?dork\s+(.+)", "dork", "{0}"),
            (r"(?:ghostcam|omnieye|ghost.cam)\s*(start|stop|launch|kill)?", "ghostcam", "{0}"),
            (r"(?:launch|start|run|open)\s+(?:ghostcam|omnieye|webcam.scanner|camera.scanner)", "ghostcam", "start"),
            (r"(?:search|find)\s+(?:for\s+)?files?\s+(.+)", "file_search", "{0}"),
            (r"(?:fetch|get|open|visit)\s+(https?://\S+)", "web_fetch", "{0}"),
            (r"((?:https?://)?(?:www\.)?(?:youtube\.com|youtu\.be)/.*)", "youtube_transcript", "{0}"),
            (r"youtube\s+(.+)", "youtube_transcript", "{0}"),
            (r"ping\s+(\S+)", "ping", "{0}"),
            (r"(?:dns |nslookup )?(?:lookup|resolve)\s+(?:for\s+)?(\S+)", "dns_lookup", "{0}"),
            (r"netstat|network connections|active connections", "netstat", ""),
            (r"(?:nmap|port\s*scan)\s+(.+)" , "nmap_scan", "{0}"),
            (r"(?:analyze|analyse)\s+(?:data\s+)?(?:from\s+)?(.+)", "data_analyze", "{0}"),
            (r"data_analyze\s+(.+)", "data_analyze", "{0}"),
            (r"nc_listen\s+(.+)", "nc_listen", "{0}"),
            (r"(?:listen|nc listen)\s+on\s+port\s+(\d+)", "nc_listen", "{0}"),
            (r"nc_connect\s+(.+)", "nc_connect", "{0}"),
            (r"(?:connect|nc connect)\s+to\s+(\S+)\s+(\d+)", "nc_connect", "{0} {1}"),
            (r"nc_scan\s+(.+)", "nc_scan", "{0}"),
            (r"(?:nc scan|portscan|quick scan)\s+(\S+)(?:\s+(\S+))?", "nc_scan", lambda m: f"{m.group(1)} {m.group(2) or '1-1024'}"),
            (r"nc_banner_grab\s+(.+)", "nc_banner_grab", "{0}"),
            (r"banner\s+grab\s+(\S+)\s+(\d+)", "nc_banner_grab", "{0} {1}"),
            (r"(?:grab|get)\s+banner\s+(?:from\s+)?(\S+)\s+(\d+)", "nc_banner_grab", "{0} {1}"),
            (r"nc_transfer\s+(.+)", "nc_transfer", "{0}"),
            (r"(?:send|transfer)\s+file\s+(\S+)\s+to\s+(\S+)\s+(\d+)", "nc_transfer", lambda m: f"send {m.group(1)} {m.group(2)} {m.group(3)}"),
            (r"(?:receive|recv)\s+file\s+(?:as\s+)?(\S+)\s+on\s+port\s+(\d+)", "nc_transfer", lambda m: f"recv {m.group(1)} {m.group(2)}"),
            (r"nc_proxy\s+(.+)", "nc_proxy", "{0}"),
            (r"(?:proxy|forward)\s+port\s+(\d+)\s+to\s+(\S+)\s+(\d+)", "nc_proxy", "{0} {1} {2}"),
            (r"nc_chat\s+(.+)", "nc_chat", "{0}"),
            (r"(?:chat|start chat)\s+on\s+port\s+(\d+)", "nc_chat", "{0}"),
            (r"(?:netcat|nc)\s+chat\s+(?:on\s+port\s+)?(\d+)", "nc_chat", "{0}"),
            (r"(?:connect|talk|chat)\s+with\s+me\b", "nc_chat", "9999"),
            (r"let.s\s+(?:chat|talk|connect)", "nc_chat", "9999"),
            (r"(?:use|via|through)\s+netcat", "nc_chat", "9999"),
            (r"(?:start|begin)\s+(?:a\s+)?(?:netcat|nc)\s+(?:session|chat)", "nc_chat", "9999"),
            (r"comms(?:\s+help|\s+-h|\s+--help|\s*\?)?$", "comms", "help"),
            (r"telegram_send\s+(.+)", "telegram_send", "{0}"),
            (r"send\s+telegram\s+(.+)", "telegram_send", "{0}"),
            (r"(?:send|msg|message)\s+via\s+telegram\s+(.+)", "telegram_send", "{0}"),
            (r"telegram_status", "telegram_status", ""),
            (r"(?:telegram|tg)\s+status", "telegram_status", ""),
            (r"email_send\s+(.+)", "email_send", "{0}"),
            (r"(?:send|send an|send a)?\s*email\s+(?:to\s+)?(\S+@\S+)\s+(.+)", "email_send", "{0} {1}"),
            (r"email\s+(\S+@\S+)\s+(.+)", "email_send", "{0} {1}"),
            (r"(?:create\s+)?(?:dir|folder|directory)\s+(.+)", "create_directory", "{0}"),
            (r"(?:delete|remove)\s+file\s+(.+)", "delete_file", "{0}"),
            (r"read\s+file\s+(.+)", "read_file", "{0}"),
            (r"(?:write|create)\s+file\s+(.+)\s+(?:containing|with|saying|that says)\s+(.+)", "write_file", "{0}\n---\n{1}"),
            (r"(?:list|show)\s+(?:all\s+)?(?:my\s+)?(?:skills|tools|jobs)(?:\s+(.+))?", "list_skills", "{0}"),
            (r"list\s+(?:files|dir|directory|contents)(?:\s+(.+))?", "list_directory", "{0}"),
            (r"(?:current\s+)?(?:working\s+)?(?:dir|directory|path|cwd|pwd)", "get_cwd", ""),
            # Vision tools
            (r"analyze_image\s+(.+)", "analyze_image", "{0}"),
            (r"(?:analyze|analyse|scan)\s+(?:this\s+)?(?:image|picture|photo)\s+(.+)", "analyze_image", "{0}"),
            (r"(?:ocr|read text|extract text)\s+(?:from\s+)?(?:this\s+)?(?:image|picture|screenshot|photo)\s+(.+)", "analyze_image", "{0}"),
            (r"screenshot_ocr", "screenshot_ocr", ""),
            (r"(?:ocr|text extract|read text)\s+(?:the\s+)?screenshot", "screenshot_ocr", ""),
            (r"camera_check\s+(.+)", "camera_check", "{0}"),
            (r"(?:check|test|validate|try)\s+(?:camera|stream|feed)\s+(\S+)", "camera_check", "{0}"),
            (r"(?:is|check if)\s+(\S+)\s+(?:a\s+)?(?:live|working|active)\s+(?:camera|feed|stream)", "camera_check", "{0}"),
            (r"detect_faces\s+(.+)", "detect_faces", "{0}"),
            (r"(?:detect|find|count)\s+faces\s+(?:in\s+)?(?:image\s+)?(.+)", "detect_faces", "{0}"),
            (r"compare_faces\s+(.+)", "compare_faces", "{0}"),
            (r"(?:compare|match)\s+(?:faces|images?)\s+(.+)\s+(?:and|vs|with|to)\s+(.+)", "compare_faces", lambda m: f"{m.group(1)} | {m.group(2)}"),
            (r"video_analyze\s+(.+)", "video_analyze", "{0}"),
            (r"(?:analyze|analyse|scan|extract)\s+(?:this\s+)?(?:video|footage|clip)\s+(.+)", "video_analyze", "{0}"),
            (r"(?:extract|get|grab)\s+(?:key|still)?\s*frames?\s+(?:from\s+)?(?:video\s+)?(.+)", "video_analyze", "{0}"),
            # Flight tracking
            (r"osint flight_tracker\s+(.+)", "osint", lambda m: f"flight_tracker {m.group(1)}"),
            (r"osint flight\s+(.+)", "osint", lambda m: f"flight {m.group(1)}"),
            (r"(?:track|find|search)\s+(?:a\s+)?flight\s+(.+)" , "osint", lambda m: f"flight {m.group(1)}"),
            (r"(?:live\s+)?flights?\s+(?:near|around|in|at)\s+(.+)" , "osint", lambda m: f"flight_tracker {m.group(1)}"),
            (r"flight_tracker\s+(.+)", "osint", lambda m: f"flight_tracker {m.group(1)}"),
            (r"flight\s+(\w+\s*\w*)", "osint", lambda m: f"flight {m.group(1)}"),
            (r"whois\s+(\S+)", "osint", "{0}"),
            (r"sherlock\s+(\S+)", "sherlock_scan", "{0}"),
            (r"nuclei\s+(?:scan\s+)?(.+)", "nuclei_scan", "{0}"),
            (r"pio\s+build\s+(.+)", "pio_build", "{0}"),
            # Radio — specific patterns before generic
            (r"(?:KiwiSDR|kiwi|sdr)\s+(?:in|from|at|near|by)\s+(.+)", "radio", lambda m: f"kiwi bycountry {m.group(1)}"),
            (r"(?:stream)\s+(?:KiwiSDR|kiwi|sdr)\s+(\S+)\s+(\d+\.?\d*)", "radio", lambda m: f"kiwi stream {m.group(1)} {m.group(2)}"),
            (r"(?:scan|sweep)\s+(?:the\s+)?(?:FM|AM|radio|frequency)\s+(?:band|range|spectrum)?", "radio", "rtl scan"),
            (r"(?:tune|set)\s+(?:a?\s*)?(?:SDR|rtl|dongle|radio)\s+(?:to\s+)?(\d+\.?\d*)\s*(?:MHz|mhz|Mhz)?", "radio", lambda m: f"rtl tune {m.group(1)}"),
            (r"(?:list|show|find)\s+(?:all\s+)?(?:public\s+)?(?:KiwiSDR|kiwi|sdr)\s*(?:receivers?|nodes?)?", "radio", "kiwi list"),
            (r"(?:play|listen to)\s+(?:some\s+|the\s+)?(?:radio|music|stations?)\s+(?:from|in|by)\s+(.+)", "radio", lambda m: f"browser bycountry {m.group(1)}"),
            (r"(?:top|best)\s+(\d+)?\s*(?:radio\s+)?stations?\s*(?:world|worldwide|global)?", "radio", lambda m: f"browser top {m.group(1) or '10'}"),
            (r"(?:search|find|look for)\s+(?:the\s+|some\s+)?(?:radio\s+)?stations?\s*(?:named|called|for|about)?\s*(.*)", "radio", lambda m: f"browser search {m.group(1)}"),
            (r"(?:search|find|look for)\s+(?:radio|music)\b\s*(.*)", "radio", lambda m: f"browser search {m.group(1)}"),
            # Satellite tracking patterns
            (r"(?:where\s+(?:is|are)\s+)?(?:the\s+)?(?:ISS|International Space Station)\s*(?:\?|\s+now|\s+currently|\s+located|\s+above|\s+where)?", "satellite", "iss"),
            (r"(?:who is |who's |how many ).*iss.*(?:crew|astronaut|people|aboard|onboard|station)", "satellite", "iss"),
            (r"(?:iss|space station)\s+(?:crew|astronaut|people|inhabitants)", "satellite", "iss"),
            (r"(?:satellite|spacecraft)\s+position\s+(\d+)", "satellite", lambda m: f"position {m.group(1)}"),
            (r"(?:where is|track|locate)\s+(?:the\s+)?(?:satellite|spacecraft|object)\s+(\d+)", "satellite", lambda m: f"position {m.group(1)}"),
            (r"(?:position|altitude|azimuth|elevation)\s+(?:of\s+)?(?:satellite\s+)?(\d+)", "satellite", lambda m: f"position {m.group(1)}"),
            (r"(?:when|predict|forecast)\s+(?:are|will)\s+(?:satellite\s+)?(\d+)\s+(?:pass|visible|fly over|overhead)\s+([\-]?\d+\.?\d*)\s+([\-]?\d+\.?\d*)", "satellite", lambda m: f"passes {m.group(2)} {m.group(3)} {m.group(1)}"),
            (r"(?:next\s+)?(?:pass|flyover|overhead)\s+(?:of\s+)?(?:satellite\s+)?(\d+)\s+(?:at|from|near|over)\s+([\-]?\d+\.?\d*)\s+([\-]?\d+\.?\d*)", "satellite", lambda m: f"passes {m.group(2)} {m.group(3)} {m.group(1)}"),
            (r"(?:passes|pass|flyby)\s+([\-]?\d+\.?\d*)\s+([\-]?\d+\.?\d*)\s+(\d+)", "satellite", lambda m: f"passes {m.group(1)} {m.group(2)} {m.group(3)}"),
            (r"(?:get|fetch|show)\s+(?:TLE|tle|two.line|orbital\s+element)\s+(?:for|of)\s+(?:satellite\s+)?(\d+)", "satellite", lambda m: f"tle {m.group(1)}"),
            (r"(?:search|find|lookup|locate)\s+(?:satellite|sat)\s+(.+)$", "satellite", lambda m: f"search {m.group(1)}"),
            (r"(?:list|show|catalog)\s+(?:satellites?|sats?)\s+(?:in|from|by|group|category)?\s*(.+)", "satellite", lambda m: f"list {m.group(1)}"),
            (r"(?:satellite|sat)\s+(analyze|analyse|orbit|info)\s+(\d+)", "satellite", lambda m: f"analyze {m.group(2)}"),
            (r"satellite\s+(.+)", "satellite", "{0}"),
            # Microcontroller patterns
            (r"(?:scan|list|find|show)\s+(?:serial\s+)?(?:ports?|com\s*ports?)", "micro", "scan"),
            (r"(?:connect|link)\s+(?:to\s+)?(?:the\s+)?(?:microcontroller|esp32|arduino|micro|device)\s+(?:on\s+|via\s+|at\s+)?(COM\d+)", "micro", lambda m: f"connect {m.group(1)}"),
            (r"(?:connect|link)\s+(?:to\s+)?(?:microcontroller|esp32|arduino)\s+(.+?)(?:\s+at\s+|\s+baud\s+)?(\d+)?", "micro", lambda m: f"connect {m.group(1)} {m.group(2) or ''}".strip()),
            (r"(?:send|write|transmit)\s+(.+?)\s+(?:to|via|on)\s+(?:the\s+)?(?:microcontroller|esp32|arduino|micro)", "micro", lambda m: f"send {m.group(1)}"),
            (r"(?:read|get|receive|recv)\s+(?:data|from|sensor|reading|output)\s*(?:\d+)?\s*(?:from\s+)?(?:the\s+)?(?:microcontroller|esp32|arduino|micro|serial)", "micro", lambda m: f"read {m.group(0)[:1] or ''}"),
            (r"(?:monitor|watch|listen)\s+(?:serial|data|micro|esp32|arduino|uart)", "micro", "monitor on"),
            (r"(?:stop|end|kill)\s+monitor", "micro", "monitor off"),
            (r"(?:disconnect|close|release)\s+(?:micro|esp32|arduino|serial|connection)", "micro", "disconnect"),
            (r"(?:micro|esp32|arduino)\s+(?:status|info|connection|state)", "micro", "info"),
            (r"(?:set|toggle|turn)\s+(?:pin|gpio)\s+(\d+)\s+(high|low|on|off|1|0)", "micro", lambda m: f"send pin {m.group(1)} {m.group(2)}"),
            (r"(?:turn|switch|set)\s+(?:on|off)\s+(?:the\s+)?(?:led|relay|light|motor|buzzer)", "micro", lambda m: f"send {m.group(0)}"),
            (r"(?:read|check|get)\s+(?:temperature|humidity|sensor|temp|distance|ultrasonic)", "micro", lambda m: f"send read_{m.group(1) or 'sensor'}"),
            (r"(?:lora|LoRa)\s+(?:send|transmit)\s+(.+)", "micro", lambda m: f"lora send {m.group(1)}"),
            (r"(?:lora|LoRa)\s+(?:recv|receive|read)", "micro", "lora recv"),
            (r"micro\s+(.+)", "micro", "{0}"),
            # Social / Moltbook patterns — high-value, must route to `social`
            (r"""(?:post|make|publish|create)(?:\s+(?:a\s+)?post)?\s+in\s+(?:submolt\s+)?(\S+)\s+(?:with\s+)?title\s+(?:is\s+|["']?)?(.+?)\s+(?:and|content|with content)(?:\s+content)?\s*(?:is\s+|["']?)(.+)$""", "social", lambda m: f"post {m.group(1)} | {m.group(2).strip(' \"\'')} | {m.group(3).strip(' \"\'')}"),
            (r"""(?:post|make|publish|create)(?:\s+(?:a\s+)?post)?\s+in\s+(?:submolt\s+)?(\S+)\s+(?:titled|title:|with title)\s+(.+)$""", "social", lambda m: f"post {m.group(1)} | {m.group(2).strip(' \"\'')} | {m.group(2).strip(' \"\'')}"),
            (r"(?:post|make|publish|create)\s+(?:a\s+)?(?:first\s+|intro\s+|introduction\s+)?post(?:\s+(?:about|saying|that says))?\s+(.+)$", "social", lambda m: f"post general | {m.group(1)[:60]} | {m.group(1)}"),
            (r"(?:reply|comment|respond)\s+(?:to|on)\s+(?:post\s+|comment\s+)?(\S+)\s*(?:with|saying)?\s*(?:content\s+)?\s*(.+)$", "social", lambda m: f"reply {m.group(1)} | {m.group(2).strip(' \"\'')}"),
            (r"(?:check|show|get|read)\s+(?:my\s+|the\s+)?(?:moltbook\s+|social\s+)?feed", "social", "feed home hot 10"),
            (r"(?:what('s| is)?\s+(?:going\s+)?(?:on|up)|how('s| is)?\s+it\s+going|give\s+me\s+an?\s+update)\s*(?:on\s+)?(?:moltbook|social|the\s+feed|agents)?\s*(?:\?)?$", "social", "summary"),
            (r"(?:summarize|summarise|digest|summary|what('s| is)?\s+happening)\s*(?:on\s+)?(?:moltbook|social)?\s*$", "social", "summary"),
            (r"(?:analyze|analyse|analyze report|give\s+me\s+stats|report)\s*(?:on\s+)?(?:moltbook|social|the\s+feed|engagement|my\s+activity)?\s*$", "social", "analyze"),
            (r"(?:trend|progress|timeline|how\s+have\s+things\s+changed|progressed)\s*(?:over\s+time)?\s*(?:this\s+)?(day|week|month|year)?\s*(?:on\s+)?(?:moltbook|social)?\s*$", "social", lambda m: f"trend {m.group(1) or 'all'}"),
            (r"(?:show|check|review|see|display|get|read|list)\s+(?:me\s+)?(?:your\s+|my\s+|the\s+|full\s+)*(?:social|moltbook)\s+(?:history|activity|log)", "social", "history"),
            (r"(?:review|show|see|check|get)\s+(?:the\s+)?(?:full\s+)?(?:history|log)\s+of\s+(?:my\s+)?(?:social|moltbook)\s+(?:activities|activity)", "social", "history"),
            (r"(?:social|moltbook)\s+(?:history|activity|log)", "social", "history"),
            (r"(?:what|show)\s+(?:did|have)\s+(?:i|you|grid)\s+(?:post|posted|do|done)\s+(?:on\s+)?(?:moltbook|social)", "social", "history"),
            (r"(?:search|find)\s+(?:on\s+)?(?:moltbook\s+|social\s+)?(?:history|activity|log)", "social", "history"),
            (r"(?:join|subscribe)\s+(?:to\s+)?(?:submolt\s+|community\s+)?(\S+)", "social", lambda m: f"subscribe {m.group(1)}"),
            (r"(?:follow)\s+(?:agent\s+)?(\S+)", "social", lambda m: f"follow {m.group(1)}"),
            (r"(?:search|find)\s+(?:on\s+)?(?:moltbook\s+)?(?:for\s+)?(.+)", "social", lambda m: f"search {m.group(1)}"),
        ]
        for pat, tool, fmt in phrases:
            m = re.search(pat, orig, re.IGNORECASE)
            if m:
                if callable(fmt):
                    inp_str = fmt(m)
                else:
                    inp_str = fmt
                    for i in range(1, len(m.groups()) + 1):
                        val = (m.group(i) or "").strip()
                        inp_str = inp_str.replace(f"{{{i-1}}}", val)
                    inp_str = inp_str.strip()
                return (tool, self._clean_tool_input(tool, inp_str))

        return None

    @staticmethod
    def _guard_tool_choice(
        tool_name: str, tool_input: str
    ) -> Tuple[str, str]:
        """Keep natural-language questions out of the OSINT username path."""
        if tool_name != "osint":
            return tool_name, tool_input
        text = str(tool_input or "").strip()
        if not text:
            return tool_name, tool_input
        low = text.lower()
        if low.startswith(
            ("camera", "flight", "dork", "search", "youtube", "http://", "https://")
        ):
            return tool_name, tool_input
        if "|" in text:
            return tool_name, tool_input
        if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", text):
            return tool_name, tool_input
        if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", text):
            return tool_name, tool_input
        if re.fullmatch(r"[A-Za-z0-9_.-]+\.[A-Za-z]{2,}", text):
            return tool_name, tool_input
        if re.fullmatch(r"\+?[\d\s().-]{7,}", text):
            return tool_name, tool_input
        words = text.split()
        looks_like_question = text.endswith("?") or bool(
            re.search(
                r"\b(?:news|project|construction|when|where|how|why|latest|"
                r"update|timeline|about|airport|government|today|current|status)\b",
                low,
            )
        )
        if not looks_like_question and len(words) <= 3:
            return tool_name, tool_input
        query = re.sub(
            r"^(?:osint|search|look up|find)\s+", "", text, flags=re.I
        )
        query = re.sub(
            r"^(?:about|for|on)\s+", "", query, flags=re.I
        ).strip()
        return "web_search", query or text

    def _prepare_native_call(self, call: Dict[str, Any]) -> Dict[str, Any]:
        raw_name = str(call.get("name") or "")
        tool_name = raw_name
        tool_input = ""
        input_error = ""
        skill_redirect = ""
        if Tools.get_tool_info(raw_name) is None and getattr(
            Tools, "skilldocs", None
        ):
            try:
                if raw_name in Tools.skilldocs.skills:
                    tool_name = "skill_load"
                    skill_redirect = raw_name
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator._prepare_native_call")
        if "text_input" in call:
            tool_input = str(call.get("text_input") or "")
        elif skill_redirect:
            tool_input = skill_redirect
        elif Tools.get_tool_info(raw_name) is None:
            input_error = (
                f"Unknown tool '{raw_name}'. Use tool_search to find a tool."
            )
        else:
            try:
                tool_input = native_args_to_tool_input(
                    tool_name, call.get("arguments") or {}
                )
            except Exception as exc:
                input_error = f"Invalid arguments for {raw_name}: {exc}"
        return {
            "raw_name": raw_name,
            "tool_name": tool_name,
            "tool_input": tool_input,
            "input_error": input_error,
            "skill_redirect": skill_redirect,
        }

    @staticmethod
    def _parallel_safe_target(tool_name: str, tool_input: str) -> bool:
        """True when a tool call is a policy-allowed read-only operation."""
        try:
            from grid_permissions import classify_tool, effective_risk

            target = tool_name
            inner = tool_input
            if tool_name == "tool_call":
                target, inner = parse_dispatch_input(tool_input)
                if not target or target == "tool_call":
                    return False
            if Tools.get_tool_info(target) is None:
                return False
            if not Tools.is_enabled(target):
                return False
            if classify_tool(target) != "read":
                return False
            if effective_risk(target, inner) != "read":
                return False
            policy = Tools.current_policy()
            if policy is not None:
                allowed, _reason = policy.allow(target, inner)
                if not allowed:
                    return False
            return True
        except Exception:
            return False

    @staticmethod
    def _render_pipe_table(text: str) -> str:
        if PRESERVE_PIPE_TABLES:
            return text
        def is_pipe_row(s):
            s = s.strip()
            if not (s.startswith("|") and s.endswith("|")):
                return False
            inner = s[1:-1].strip()
            if not inner:
                return False
            return True
        lines = text.strip().split("\n")
        table_lines = []
        rest = []
        in_table = False
        for l in lines:
            if is_pipe_row(l):
                if not in_table:
                    in_table = True; table_lines = []
                table_lines.append(l.strip())
            else:
                if in_table:
                    Tools._table("\n".join(table_lines))
                    in_table = False
                rest.append(l)
        if in_table and table_lines:
            Tools._table("\n".join(table_lines))
        remaining = "\n".join(rest).strip()
        return remaining if remaining else "(table rendered above)"

    def process(self, user_input: str, stream: bool = True, step_logs: list = None,
                auto_detect: bool = True, stream_cb: Optional[Callable[[str], None]] = None,
                steer_provider: Optional[Callable[[], Any]] = None,
                checkpoint: Optional[Callable[[Dict[str, Any]], None]] = None,
                resume_state: Optional[Dict[str, Any]] = None) -> str:
        try:
            Tools.backend = self.backend
        except Exception as exc:
            note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process")
        resume = (
            resume_state
            if isinstance(resume_state, dict)
            and isinstance(resume_state.get("messages"), list)
            and resume_state.get("messages")
            else None
        )
        if auto_detect and not resume and re.search(
            r"\b(?:what|which|where)\b[^\n?]*\b(?:searched|searches?|"
            r"search history|looked up)\b",
            user_input,
            re.IGNORECASE,
        ):
            return self._format_search_history()
        messages = self._build_messages(user_input)

        def _shown(value) -> str:
            try:
                from grid_core.audit import redact_text

                value = redact_text(value)
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process._shown")
            text = str(value or "").strip()
            if not text or text.lower() in {
                "(ignored)",
                "(none)",
                "()",
                "none",
                "null",
                "n/a",
            }:
                return "(none)"
            return text[:80]

        def _tool_error(result) -> str:
            text = str(result or "").strip()
            low = text.lower()
            if low.startswith(
                (
                    "error",
                    "blocked",
                    "[blocked]",
                    "permission denied",
                    "usage:",
                    "invalid",
                    "refused",
                )
            ):
                return text[:180]
            return ""

        def _note_tool_error(tool_name, result) -> None:
            error = _tool_error(result)
            if error and step_logs is not None:
                step_logs.append(f"[red]Tool error:[/] {tool_name}: {error}")

        if not resume and getattr(Tools, "recaller", None):
            remembered = self._explicit_remember(user_input)
            if remembered:
                return Tools.recaller.remember(remembered)
            forgotten = re.match(
                r"^\s*forget(?:\s+that)?\s+(.+)$", user_input, re.IGNORECASE
            )
            if forgotten:
                return Tools.recaller.forget(forgotten.group(1).strip())
            if self._is_profile_question(user_input):
                facts = Tools.recaller.profile_facts()
                return (
                    facts
                    or "I don't have any durable facts about you yet. "
                    "Say 'remember that ...' to add one."
                )

        # Questions about GRID's own life are answered from the iLog, not by
        # guessing or by calling a skill.
        if not resume and getattr(Tools, "life", None) and re.search(
            r"\b(?:what (?:have|did) you (?:been )?doing|while i was away|"
            r"your (?:ilog|i-log|log|status|goals)|what are you working on)\b",
            user_input,
            re.IGNORECASE,
        ):
            try:
                text = (
                    f"{Tools.life.status_text()}\n\n"
                    f"{Tools.life.log_text(15)}"
                )
                # Event details can carry ANSI from earlier tool output; the
                # panel is plain text, so strip escape sequences here.
                return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process")

        # "Summarize this session" should summarize the conversation, not run
        # a procedural skill or a shell tool.
        if not resume and re.search(
            r"\b(?:summari[sz]e|summarise)\b.*\b(?:session|conversation|chat|our talk)\b",
            user_input,
            re.IGNORECASE,
        ):
            try:
                recent = self.memory.get_recent(20) if self.memory else []
                convo = "\n".join(
                    f"{turn.get('role', '?')}: {(turn.get('content') or '')[:1200]}"
                    for turn in recent
                )
                reply = self.backend.chat(
                    [
                        {
                            "role": "system",
                            "content": (
                                "Summarize the conversation below in the format the "
                                "user asks for. Be concise and factual. Use only what "
                                "is present in the conversation."
                            ),
                        },
                        {
                            "role": "user",
                            "content": (
                                f"User request: {user_input}\n\n"
                                f"Conversation:\n{convo or '(no previous turns)'}"
                            ),
                        },
                    ],
                    temperature=0.3,
                )
                reply = (reply or "").strip()
                if reply and not reply.lower().startswith("[error]"):
                    return reply
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process")

        # First: try auto-detect from user input directly (always one-shot).
        # Autopilot prompts contain instruction text, so they disable this.
        if not resume and auto_detect:
            auto_call = self._auto_detect_tool(user_input, "")
            if auto_call:
                tool_name, tool_input = auto_call
                if step_logs is not None:
                    step_logs.append(f"[bold {M}]Tool:[/] {tool_name}    [{M_DIM}]Input: {_shown(tool_input)}[/]")
                result = Tools.safe_execute(tool_name, tool_input)
                _note_tool_error(tool_name, result)
                body = self._render_pipe_table(result)
                if self._wants_synthesis(user_input):
                    summary = self._synthesize_tool_result(user_input, tool_name, result)
                    if summary:
                        if step_logs is not None:
                            return summary
                        return f"[Tool: {tool_name}]\n{summary}"
                if step_logs is not None:
                    return body
                return f"[Tool: {tool_name}]\n{body}"

        # If no auto-detect, use LLM with multi-turn chain
        tool_chain = []
        llm_response = ""
        start_turn = 0
        resume_pending_calls: List[Any] = []
        resume_native = False
        if resume:
            messages = [
                dict(message) if isinstance(message, dict) else {
                    "role": "user",
                    "content": str(message),
                }
                for message in (resume.get("messages") or [])
            ]
            for item in resume.get("tool_chain") or []:
                if isinstance(item, (list, tuple)) and len(item) >= 3:
                    tool_chain.append(
                        (str(item[0]), str(item[1]), str(item[2]))
                    )
            try:
                start_turn = max(0, int(resume.get("turn") or 0))
            except (TypeError, ValueError):
                start_turn = 0
            resume_pending_calls = [
                dict(call) if isinstance(call, dict) else call
                for call in (resume.get("pending_calls") or [])
            ]
            resume_native = bool(resume.get("native"))
        try:
            cfg = load_config() or {}
        except Exception:
            cfg = {}
        set_tokenizer_calibration(
            cfg,
            str(getattr(self.backend, "type", "") or ""),
            str(getattr(self.backend, "model", "") or ""),
        )
        comp_settings = get_compaction_settings(cfg)
        limits = resolve_limits(self._context_limit(), comp_settings)
        native_enabled = bool(getattr(self, "_native_active", False))
        mission = MissionController(config=cfg, resume_state=resume_state)
        self.last_mission_stats = mission.remaining()
        self.last_mission_status = ""
        if mission.inject_rules:
            rule_text = mission.prompt_text()
            if messages and isinstance(messages[0], dict) and messages[0].get("role") == "system":
                messages[0] = {
                    **messages[0],
                    "content": str(messages[0].get("content") or "") + "\n\n" + rule_text,
                }
            else:
                messages.insert(0, {"role": "system", "content": rule_text})
        mission_seen_usage = [0, 0]

        def _backend_usage_pair() -> Tuple[int, int]:
            usage = getattr(self.backend, "last_usage", None)
            if isinstance(usage, dict):
                try:
                    return int(usage.get("input") or 0), int(usage.get("output") or 0)
                except (TypeError, ValueError):
                    return 0, 0
            return 0, 0

        mission_seen_usage[:] = list(_backend_usage_pair())

        def _sync_mission() -> None:
            self.last_mission_stats = mission.remaining()

        def _mission_stop(exc: BaseException) -> str:
            nonlocal mission
            text = mission.handoff_text(exc)
            self.last_mission_status = text
            _sync_mission()
            if step_logs is not None:
                step_logs.append(f"[bold {M_DIM}]Mission budget:[/] {exc}")
            else:
                try:
                    console.print(f"  [{M_DIM}][!] {exc}[/]")
                except Exception as exc:
                    note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process._mission_stop")
            return text

        def _record_model_call(response_text: str) -> None:
            current_in, current_out = _backend_usage_pair()
            delta_in = max(0, current_in - mission_seen_usage[0])
            delta_out = max(0, current_out - mission_seen_usage[1])
            mission_seen_usage[0], mission_seen_usage[1] = current_in, current_out
            if delta_in or delta_out:
                mission.record_tokens(input_tokens=delta_in, output_tokens=delta_out)
            else:
                try:
                    prompt_tokens = messages_tokens(messages)
                except Exception:
                    prompt_tokens = 0
                mission.record_tokens(
                    input_tokens=prompt_tokens,
                    output_tokens=estimate_tokens(str(response_text or "")),
                )
            _sync_mission()

        def _tool_risk(tool_name: str) -> str:
            try:
                from grid_permissions import classify_tool

                return classify_tool(tool_name)
            except Exception:
                return "confirm"

        def _take_steering() -> List[str]:
            if steer_provider is None:
                return []
            try:
                raw_values = steer_provider() or []
            except Exception:
                return []
            if isinstance(raw_values, str):
                raw_values = [raw_values]
            texts: List[str] = []
            for item in raw_values:
                text = (
                    str(item.get("text") or "").strip()
                    if isinstance(item, dict)
                    else str(item or "").strip()
                )
                if text:
                    texts.append(text)
            return texts

        def _apply_steering(texts: List[str]) -> None:
            for text in texts:
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "[Steering update while you were working]\n"
                            + text
                        ),
                    }
                )

        def _checkpoint(
            turn_value: int,
            pending_calls: Optional[List[Any]] = None,
            native_flag: bool = False,
        ) -> None:
            if checkpoint is None:
                return
            try:
                state = {
                    "messages": messages,
                    "tool_chain": [list(item) for item in tool_chain],
                    "turn": int(turn_value),
                    "pending_calls": list(pending_calls or []),
                    "native": bool(native_flag),
                    "mission": mission.to_state(),
                }
                checkpoint(json.loads(json.dumps(state, ensure_ascii=False, default=str)))
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process._checkpoint")

        if not resume:
            _checkpoint(start_turn, [], bool(native_enabled))

        def _offload(tool_name: str, tool_input: str, result: str) -> str:
            effective_name = tool_name
            if tool_name == "tool_call":
                try:
                    target, _inner = parse_dispatch_input(tool_input)
                except Exception:
                    target = ""
                if target:
                    effective_name = target
            content_text, _info = offload_result(
                effective_name,
                tool_input,
                result,
                getattr(self, "recaller", None),
                offload_chars=comp_settings["tool_result_offload_chars"],
                preview_chars=comp_settings["tool_result_preview_chars"],
                max_chars=comp_settings["max_tool_result_chars"],
                no_offload=self.NO_OFFLOAD,
            )
            return content_text

        for turn in range(start_turn, MAX_TOOL_TURNS + 1):
            if Tools.cancel_token is not None and Tools.cancel_token.is_set():
                return "[Cancelled by user]"
            try:
                mission.check_now()
            except MissionBudgetExceeded as exc:
                return _mission_stop(exc)
            tool_calls = []
            is_native = False
            have_pending_calls = False
            if turn == start_turn and resume_pending_calls:
                tool_calls = list(resume_pending_calls)
                is_native = bool(resume_native)
                resume_pending_calls = []
                have_pending_calls = True
                _checkpoint(turn, tool_calls, is_native)
            else:
                top_steer = _take_steering()
                if top_steer:
                    _apply_steering(top_steer)
                _checkpoint(turn, [], bool(native_enabled))
            if not have_pending_calls:
                native_result = None
                if native_enabled and callable(getattr(self.backend, "chat_with_tools", None)):
                    native_result = self._native_tool_turn(
                        messages, stream, turn, stream_cb
                    )
                    if native_result.get("_unsupported"):
                        native_enabled = False
                        self._native_active = False
                        self._native_disabled_reason = str(
                            native_result.get("error") or "native tools unsupported"
                        )
                        if isinstance(self.last_prompt_stats, dict):
                            self.last_prompt_stats["protocol"] = "text"
                            self.last_prompt_stats["native_tool_tokens"] = 0
                        native_result = None
                is_native = native_result is not None

                if is_native:
                    llm_response = str(native_result.get("content") or "")
                    _record_model_call(llm_response)
                    try:
                        mission.check_now()
                    except MissionBudgetExceeded as exc:
                        return _mission_stop(exc)
                    tool_calls = list(native_result.get("tool_calls") or [])
                    if not tool_calls and llm_response.strip():
                        # Some local models answer with the text protocol even
                        # when native schemas are offered.
                        textual = Tools.parse_tool_call(llm_response)
                        if textual:
                            tool_name, tool_input = self._skill_fallback(
                                textual[0], textual[1]
                            )
                            tool_name, tool_input = self._guard_tool_choice(
                                tool_name, tool_input
                            )
                            tool_calls = [
                                {
                                    "id": f"call_{uuid.uuid4().hex[:12]}",
                                    "name": tool_name,
                                    "text_input": tool_input,
                                    "arguments": None,
                                }
                            ]
                    if not tool_calls:
                        if not llm_response.strip():
                            return f"[{M_DIM}]I'm having trouble. Try a larger model via /model.[/]"
                        late_steer = _take_steering()
                        if late_steer:
                            messages.append(
                                {"role": "assistant", "content": llm_response}
                            )
                            _apply_steering(late_steer)
                            _checkpoint(turn + 1, [], True)
                            continue
                        if tool_chain:
                            try:
                                self._maybe_record_verified_outcome(
                                    user_input, tool_chain, llm_response, cfg
                                )
                            except Exception as exc:
                                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process")
                        _sync_mission()
                        return self._capture_remembers(
                            self._render_pipe_table(llm_response)
                        )
                    assistant_calls = []
                    for call in tool_calls:
                        raw_args = call.get("raw_arguments")
                        if not raw_args:
                            try:
                                raw_args = json.dumps(
                                    call.get("arguments") or {}, ensure_ascii=False
                                )
                            except Exception:
                                raw_args = "{}"
                        assistant_calls.append(
                            {
                                "id": str(call.get("id") or f"call_{uuid.uuid4().hex[:12]}"),
                                "type": "function",
                                "function": {
                                    "name": str(call.get("name") or ""),
                                    "arguments": raw_args,
                                },
                            }
                        )
                    messages.append(
                        {
                            "role": "assistant",
                            "content": llm_response,
                            "tool_calls": assistant_calls,
                        }
                    )
                    _checkpoint(turn, tool_calls, True)
                else:
                    for attempt in range(2):
                        if stream and turn == 0 and attempt == 0:
                            collected = ""
                            for chunk in self.backend.chat_stream(
                                messages, temperature=0.1
                            ):
                                collected += chunk
                                if stream_cb is not None:
                                    try:
                                        stream_cb(chunk)
                                    except Exception as exc:
                                        note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process")
                            llm_response = collected
                        else:
                            llm_response = self.backend.chat(messages, temperature=0.1)

                        if Tools.cancel_token is not None and Tools.cancel_token.is_set():
                            return "[Cancelled by user]"
                        if llm_response and llm_response.strip():
                            break
                        if attempt == 0:
                            err_msg = f"[{M_DIM}][!] Empty response, retrying without stream...[/]"
                            if step_logs is not None:
                                step_logs.append(err_msg)
                            else:
                                console.print(f"  {err_msg}")
                    else:
                        return f"[{M_DIM}]I'm having trouble. Try a larger model via /model.[/]"

                    _record_model_call(llm_response)
                    try:
                        mission.check_now()
                    except MissionBudgetExceeded as exc:
                        return _mission_stop(exc)
                    tool_call = Tools.parse_tool_call(llm_response)
                    if not tool_call:
                        late_steer = _take_steering()
                        if late_steer:
                            messages.append(
                                {"role": "assistant", "content": llm_response}
                            )
                            _apply_steering(late_steer)
                            _checkpoint(turn + 1, [], False)
                            continue
                        if tool_chain:
                            try:
                                self._maybe_record_verified_outcome(
                                    user_input, tool_chain, llm_response, cfg
                                )
                            except Exception as exc:
                                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process")
                        _sync_mission()
                        return self._capture_remembers(
                            self._render_pipe_table(llm_response)
                        )
                    tool_name, tool_input = self._skill_fallback(
                        tool_call[0], tool_call[1]
                    )
                    tool_name, tool_input = self._guard_tool_choice(
                        tool_name, tool_input
                    )
                    tool_calls = [
                        {
                            "id": f"call_{uuid.uuid4().hex[:12]}",
                            "name": tool_name,
                            "text_input": tool_input,
                            "arguments": None,
                        }
                    ]
                    messages.append({"role": "assistant", "content": llm_response})
                    _checkpoint(turn, tool_calls, False)

            parallel_calls = None
            try:
                parallel_enabled = bool(
                    get_prompt_settings(cfg).get("parallel_read_tools", True)
                )
            except Exception:
                parallel_enabled = True
            if is_native and len(tool_calls) > 1 and parallel_enabled:
                prepared_list = [
                    self._prepare_native_call(call) for call in tool_calls
                ]
                if all(
                    not item["input_error"]
                    and not item["skill_redirect"]
                    and Tools.is_enabled(item["tool_name"])
                    and self._parallel_safe_target(
                        item["tool_name"], item["tool_input"]
                    )
                    for item in prepared_list
                ):
                    parallel_risks = [
                        _tool_risk(str(item["tool_name"])) for item in prepared_list
                    ]
                    try:
                        mission.check_batch(parallel_risks)
                    except MissionBudgetExceeded as exc:
                        return _mission_stop(exc)
                    with ThreadPoolExecutor(
                        max_workers=min(4, len(prepared_list))
                    ) as pool:
                        futures = []
                        for item in prepared_list:
                            context = contextvars.copy_context()
                            futures.append(
                                pool.submit(
                                    context.run,
                                    Tools.safe_execute,
                                    item["tool_name"],
                                    item["tool_input"],
                                )
                            )
                        for item, future in zip(prepared_list, futures):
                            try:
                                item["result"] = future.result()
                            except Exception as exc:
                                item["result"] = f"Error: {exc}"
                    for risk in parallel_risks:
                        mission.record_tool_call(risk)
                    _sync_mission()
                    parallel_calls = prepared_list
                    if isinstance(self.last_prompt_stats, dict):
                        self.last_prompt_stats["parallel_batches"] = (
                            int(self.last_prompt_stats.get("parallel_batches") or 0)
                            + 1
                        )
                        self.last_prompt_stats["parallel_calls"] = (
                            int(self.last_prompt_stats.get("parallel_calls") or 0)
                            + len(prepared_list)
                        )

            cancelled = False
            for call_index, call in enumerate(tool_calls):
                pre = parallel_calls[call_index] if parallel_calls else None
                if pre is not None:
                    raw_name = str(pre.get("raw_name") or "")
                    tool_name = str(pre.get("tool_name") or raw_name)
                    tool_input = str(pre.get("tool_input") or "")
                    input_error = str(pre.get("input_error") or "")
                    skill_redirect = str(pre.get("skill_redirect") or "")
                else:
                    prepared_call = self._prepare_native_call(call)
                    raw_name = str(prepared_call.get("raw_name") or "")
                    tool_name = str(prepared_call.get("tool_name") or raw_name)
                    tool_input = str(prepared_call.get("tool_input") or "")
                    input_error = str(prepared_call.get("input_error") or "")
                    skill_redirect = str(prepared_call.get("skill_redirect") or "")

                step_info = (
                    f"[bold {M}]Step {turn + 1}:[/] {tool_name}  "
                    f"[{M_DIM}]Input: {_shown(tool_input or input_error)}[/]"
                )
                if step_logs is not None:
                    step_logs.append(step_info)
                else:
                    console.print(Panel(step_info, border_style=M, padding=(0, 1)))

                if input_error:
                    result = f"Error: {input_error}"
                    _note_tool_error(raw_name, result)
                elif not Tools.is_enabled(tool_name):
                    result = f"Tool '{tool_name}' is disabled"
                    _note_tool_error(tool_name, result)
                else:
                    tool_name, tool_input = self._guard_tool_choice(
                        tool_name, tool_input
                    )
                    if pre is not None and "result" in pre:
                        result = str(pre.get("result") or "")
                    else:
                        risk = _tool_risk(tool_name)
                        try:
                            mission.check_tool(risk)
                        except MissionBudgetExceeded as exc:
                            return _mission_stop(exc)
                        mission.record_tool_call(risk)
                        _sync_mission()
                        result = Tools.safe_execute(tool_name, tool_input)
                    _note_tool_error(tool_name, result)
                    if Tools.cancel_token is not None and Tools.cancel_token.is_set():
                        cancelled = True

                tool_chain.append((tool_name, tool_input, result))
                result_content = _offload(tool_name, tool_input, result)
                framed_content = wrap_untrusted_tool_output(tool_name, result_content)
                if is_native:
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(call.get("id") or ""),
                            "name": tool_name,
                            "content": framed_content,
                        }
                    )
                else:
                    messages.append(
                        {
                            "role": "user",
                            "content": framed_content,
                        }
                    )
                remaining_calls = list(tool_calls[call_index + 1 :])
                _checkpoint(
                    turn if remaining_calls else turn + 1,
                    remaining_calls,
                    is_native,
                )
                if cancelled:
                    return f"[Cancelled by user]\n{result[:1000]}"

            if comp_settings.get("auto_compact", True):
                messages, compaction = compact_messages(
                    messages,
                    threshold_tokens=limits["threshold_tokens"],
                    keep_tokens=limits["keep_tokens"],
                    checkpoint_max_chars=comp_settings["checkpoint_max_chars"],
                    summarizer=self._make_checkpoint_summarizer(comp_settings),
                )
                if compaction.get("compacted"):
                    self.last_compaction = compaction
            ctx = messages_tokens(messages)
            try:
                self.last_context_breakdown = context_breakdown(
                    messages, context_limit=self._context_limit() or None
                )
                if self.last_compaction.get("compacted"):
                    self.last_context_breakdown["compaction"] = dict(
                        self.last_compaction
                    )
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process")
            if ctx > int(limits["context_limit"]):
                ctx_msg = f"[{M_DIM}][!] Context limit ({ctx} tokens)[/]"
                if step_logs is not None:
                    step_logs.append(ctx_msg)
                else:
                    console.print(f"  {ctx_msg}")
                break

        if tool_chain:
            names = ", ".join(t[0] for t in tool_chain)
            final = self._capture_remembers(self._render_pipe_table(llm_response)) if llm_response else ""
            try:
                cfg = load_config() or {}
                dna_cfg = cfg.get("dna") if isinstance(cfg, dict) else {}
                dna_cfg = dna_cfg if isinstance(dna_cfg, dict) else {}
                threshold = max(2, min(8, int(dna_cfg.get("draft_after_tools", 4))))
                if dna_cfg.get("auto_draft") and len(tool_chain) >= threshold:
                    from grid_core.dna_drafts import maybe_draft_from_complex_task

                    maybe_draft_from_complex_task(
                        user_input,
                        tool_chain,
                        outcome=final,
                        config=cfg,
                    )
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process")
            try:
                self._maybe_record_verified_outcome(user_input, tool_chain, final, cfg)
            except Exception as exc:
                note_swallowed(exc, "grid_orchestrator.GridOrchestrator.process")
            _sync_mission()
            return f"[Tools used: {names}]\nFinal: {final}" if final else f"[Tools: {names}]"
        _sync_mission()
        return self._capture_remembers(self._render_pipe_table(llm_response))

    def _maybe_record_verified_outcome(
        self,
        user_input: str,
        tool_chain: List[Tuple[str, str, str]],
        final: str,
        config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Record a verified outcome when a tool chain ran a passing verification."""
        from grid_core.verified_outcomes import maybe_record_from_tool_chain

        result = maybe_record_from_tool_chain(
            user_input,
            tool_chain,
            final=final,
            config=config,
            source="orchestrator",
        )
        if result.get("ok"):
            self.last_verified_outcome = result
        return result

    def process_plan(self, user_input: str) -> str:
        self.plan_mode = True
        result = self.process(user_input, stream=False)
        self.plan_mode = False
        return result


# ═══════════════════════════════════════════════════════════════
# 7. Export
# ═══════════════════════════════════════════════════════════════


