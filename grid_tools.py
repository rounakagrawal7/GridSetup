"""GRID tool registry and tool implementations.

Tools are bound to the live agent runtime by grid_agent at import time. The
binding keeps the class testable in isolation while moving the 3,500-line tool
implementation out of the main module.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import contextlib
import contextvars
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from rich.console import Console

from grid_agent_social import moltbook_social
from grid_core.config import PERSONA_FILE, load_config
from grid_core.deps import pip_install as _pip_install_core
from grid_core.input import prompt_input
from grid_core.prompt import (
    annotate_entry,
    describe_tool_text,
    parse_dispatch_input,
    render_compact_tool_schema,
    search_tools_text,
    visible_tool_names,
)
from grid_core.refs import RefIndex
from grid_core.sandbox import (
    docker_unavailable_error,
    run_sandboxed,
    sandbox_policy,
)
from grid_core.security import (
    EgressError,
    egress_allowed,
    extra_egress_hosts,
    safe_request,
)
from grid_core.text import strip_markdown_compact as _strip_markdown
from grid_cli_harness import cli_harness_main
from grid_ctf import ctf_main as ctf_tool
from grid_docs import document_read as document_read_tool
from grid_flight import flight_search, flight_tracker
from grid_game import game_main as game_tool
from grid_google import google_calendar
from grid_machines import machines_main
from grid_mcp import parse_mcp_tool_id
from grid_micro import micro_main
from grid_optional import nuclei_scan, pio_build, sherlock_scan
from grid_ops import ops_main
from grid_osint import OSINT
from grid_plugin_catalog import catalog_main
from grid_radio import radio_main
from grid_research30 import research30_main
from grid_satellite import satellite_main
from grid_sheets import google_sheets
from grid_video import video_main
from grid_vision import Vision

HAS_REQUESTS = False
HAS_BEAUTIFULSOUP = False
HAS_DUCKDUCKGO = False
HAS_PYAUTOGUI = False
HAS_OLLAMA = False

try:
    import requests as _requests

    HAS_REQUESTS = True
except ImportError:
    _requests = None

try:
    from bs4 import BeautifulSoup as _BeautifulSoup

    HAS_BEAUTIFULSOUP = True
except ImportError:
    _BeautifulSoup = None

try:
    from ddgs import DDGS as _DDGS

    HAS_DUCKDUCKGO = True
except ImportError:
    try:
        from duckduckgo_search import DDGS as _DDGS

        HAS_DUCKDUCKGO = True
    except ImportError:
        _DDGS = None

try:
    import pyautogui as _pag

    HAS_PYAUTOGUI = True
except ImportError:
    _pag = None

try:
    import ollama as _ollama

    HAS_OLLAMA = True
except ImportError:
    _ollama = None

console = Console()
emit_event = lambda event: None
REFS_DIR = "refs"
LIFE_NOTES_DIR = "refs/life"
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
M = "#00FF00"
M_DIM = "green"
_POLICY_OVERRIDE = contextvars.ContextVar(
    "grid_policy_override", default=None
)

# Live runtime state that must follow the CLI/TUI process. Everything else is
# imported directly so this module can be loaded and tested on its own.
_BIND_NAMES = (
    "_POLICY_OVERRIDE",
    "console",
    "emit_event",
    "REFS_DIR",
    "LIFE_NOTES_DIR",
    "M",
    "M_DIM",
)


def bind_runtime(namespace: dict) -> None:
    """Inject live agent globals into this module without an import cycle."""
    module = sys.modules[__name__]
    for key in _BIND_NAMES:
        if key in namespace:
            setattr(module, key, namespace[key])


def _pip_install(pip_name: str) -> bool:
    return _pip_install_core(pip_name, console=console)


def refresh_optional_imports() -> None:
    """Re-attempt optional imports after ``--install-missing`` installs them."""
    global HAS_REQUESTS, HAS_BEAUTIFULSOUP, HAS_DUCKDUCKGO
    global HAS_PYAUTOGUI, HAS_OLLAMA
    global _requests, _BeautifulSoup, _DDGS, _pag, _ollama

    try:
        import requests as _requests_module

        _requests = _requests_module
        HAS_REQUESTS = True
    except ImportError:
        pass
    try:
        from bs4 import BeautifulSoup as _soup

        _BeautifulSoup = _soup
        HAS_BEAUTIFULSOUP = True
    except ImportError:
        pass
    try:
        from ddgs import DDGS as _ddgs

        _DDGS = _ddgs
        HAS_DUCKDUCKGO = True
    except ImportError:
        try:
            from duckduckgo_search import DDGS as _ddgs

            _DDGS = _ddgs
            HAS_DUCKDUCKGO = True
        except ImportError:
            pass
    try:
        import pyautogui as _pag_module

        _pag = _pag_module
        HAS_PYAUTOGUI = True
    except ImportError:
        pass
    try:
        import ollama as _ollama_module

        _ollama = _ollama_module
        HAS_OLLAMA = True
    except ImportError:
        pass


def read_input(prompt: str) -> str:
    return prompt_input(prompt)


_WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

_LOCATIONS = {
    # Countries
    "nepal", "india", "usa", "uk", "australia", "canada", "germany", "france",
    "japan", "china", "brazil", "russia", "italy", "spain", "mexico", "korea",
    "singapore", "malaysia", "indonesia", "thailand", "vietnam", "philippines",
    "pakistan", "bangladesh", "sri_lanka", "afghanistan", "iran", "iraq",
    "turkey", "egypt", "nigeria", "south_africa", "argentina", "chile",
    "colombia", "peru", "netherlands", "sweden", "norway", "denmark",
    "finland", "poland", "portugal", "belgium", "switzerland", "austria",
    "new_zealand", "dubai", "uae", "qatar", "saudi_arabia", "oman",
    "kuwait", "bahrain", "jordan", "israel", "lebanon", "myanmar",
    "cambodia", "laos", "taiwan", "mongolia", "kazakhstan", "uzbekistan",
    "ukraine", "romania", "hungary", "czech", "slovakia", "croatia",
    "serbia", "bulgaria", "greece", "portugal_",
    # Major cities
    "london", "new_york", "los_angeles", "chicago", "san_francisco",
    "washington", "mumbai", "delhi", "bangalore", "kathmandu", "pokhara",
    "kolkata", "chennai", "hyderabad", "pune", "ahmedabad", "jaipur",
    "lucknow", "surat", "bhopal", "chandigarh", "goa", "shillong",
    "dhaka", "colombo", "kuala_lumpur", "bangkok", "manila", "jakarta",
    "hanoi", "seoul", "tokyo", "shanghai", "beijing", "hong_kong",
    "shenzhen", "guangzhou", "moscow", "st_petersburg",
    "paris", "berlin", "rome", "madrid", "barcelona", "lisbon",
    "amsterdam", "brussels", "vienna", "prague", "budapest", "warsaw",
    "stockholm", "oslo", "helsinki", "copenhagen", "dublin",
    "toronto", "vancouver", "montreal", "sydney", "melbourne", "brisbane",
    "perth", "adelaide", "auckland", "wellington",
    "cairo", "casablanca", "nairobi", "lagos", "addis_ababa",
    "riyadh", "doha", "muscat", "dubai", "abu_dhabi",
    "santiago", "lima", "bogota", "caracas", "buenos_aires",
}

class Tools:
    registry: Dict[str, Dict] = {}
    # Discovery helpers (tool_search/tool_describe/tool_call) are meta-tools:
    # callable like tools but kept out of ``registry`` so the 92-tool catalogue
    # and every client count stay stable.
    meta_registry: Dict[str, Dict] = {}
    enabled: set = set()
    db = None
    pb = None
    backend = None
    memory_ref = None
    recaller = None
    skills = None
    skilldocs = None
    mcp = None
    ref_index = None
    life = None
    cancel_token = None
    policy = None
    _last_tool: str | None = None
    _last_input: str = ""
    workspace: Path = Path(os.environ.get("GRID_WORKDIR") or os.getcwd()).expanduser()
    _search_cache: Dict[str, Tuple[float, str]] = {}
    _search_history: List[Tuple[float, str]] = []
    plugin_manager = None
    _dynamic_plugin_manager_cache = None

    @staticmethod
    def _resolve_path(path: str) -> str:
        """Resolve a user path against the launch/workspace directory."""
        raw = os.path.expanduser(str(path or "").strip())
        if not raw:
            return str(Tools.workspace)
        if os.path.isabs(raw):
            return raw
        return os.path.join(str(Tools.workspace), raw)

    _VAGUE_RE = re.compile(r"^(do\s+)?(it|that|same|again|repeat|once more)\b.*", re.IGNORECASE)

    @staticmethod
    def _reg(name: str, fn, desc: str, input_desc: str):
        entry = {"fn": fn, "desc": desc, "input_desc": input_desc}
        annotate_entry(name, entry)
        Tools.registry[name] = entry
        Tools.enabled.add(name)

    @staticmethod
    def _reg_meta(name: str, fn, desc: str, input_desc: str):
        entry = {"fn": fn, "desc": desc, "input_desc": input_desc}
        annotate_entry(name, entry)
        Tools.meta_registry[name] = entry
        Tools.enabled.add(name)

    @staticmethod
    def _resolve_plugin_manager():
        injected = getattr(Tools, "plugin_manager", None)
        if injected is not None:
            return injected
        from grid_core.plugins import PluginManager, plugin_root_from_config

        try:
            root = plugin_root_from_config(load_config() or {})
        except Exception as exc:
            note_swallowed(exc)
            root = Path("refs/plugins")
        cached = getattr(Tools, "_dynamic_plugin_manager_cache", None)
        if cached is None or Path(cached.root) != Path(root):
            cached = PluginManager(root)
            Tools._dynamic_plugin_manager_cache = cached
        return cached

    @staticmethod
    def plugin_registry() -> Dict[str, Dict]:
        """Return tool entries for enabled local tool plugins (plugin_<id>)."""
        try:
            manager = Tools._resolve_plugin_manager()
            rows = manager.active_tools()
        except Exception as exc:
            note_swallowed(exc)
            return {}
        entries: Dict[str, Dict] = {}
        for row in rows:
            name = str(row.get("tool_name") or "").strip()
            plugin_id = str(row.get("id") or "").strip()
            if not name or not plugin_id:
                continue
            # Built-in, meta and dynamic skill tools can never be shadowed.
            if name in Tools.registry or name in Tools.meta_registry:
                continue

            def _runner(tool_input: str, _plugin_id: str = plugin_id, _manager=manager) -> str:
                from grid_core.plugins import PluginError

                try:
                    return _manager.run_tool(_plugin_id, str(tool_input or ""))
                except PluginError as exc:
                    return f"Error: plugin '{_plugin_id}' failed: {exc}"
                except Exception as exc:  # pragma: no cover - defensive
                    note_swallowed(exc)
                    return f"Error: plugin '{_plugin_id}' failed: {exc.__class__.__name__}"

            label = str(row.get("name") or plugin_id)
            description = str(row.get("description") or "").strip()
            entries[name] = {
                "fn": _runner,
                "desc": f"{label}: {description} (local plugin tool)".strip(),
                "input_desc": "text input for this plugin tool",
                "group": "plugins",
                "group_label": "Plugins",
                "plugin_id": plugin_id,
                "plugin_tool": True,
            }
        return entries

    @staticmethod
    def all_registry() -> Dict[str, Dict]:
        merged: Dict[str, Dict] = dict(Tools.registry)
        merged.update(Tools.meta_registry)
        merged.update(Tools.plugin_registry())
        return merged

    @staticmethod
    def runtime_enabled() -> set:
        return set(Tools.enabled) | set(Tools.plugin_registry().keys())

    @staticmethod
    def is_enabled(tool_name: str) -> bool:
        name = str(tool_name or "").strip()
        if not name:
            return False
        if name in Tools.enabled:
            return True
        return name in Tools.plugin_registry()

    @staticmethod
    def get_tool_info(name: str):
        info = Tools.meta_registry.get(name) or Tools.registry.get(name)
        if info is not None:
            return info
        return Tools.plugin_registry().get(name)

    @staticmethod
    def _mcp_manager():
        mcp = getattr(Tools, "mcp", None)
        if not mcp or not callable(getattr(mcp, "names", None)):
            return None
        try:
            if not mcp.names():
                return None
        except Exception:
            return None
        return mcp

    @staticmethod
    def _mcp_catalog(servers=None, refresh: bool = False):
        mcp = Tools._mcp_manager()
        if mcp is None or not callable(getattr(mcp, "catalog_entries", None)):
            return {}
        try:
            entries = mcp.catalog_entries(servers=servers, refresh=refresh)
        except TypeError:
            try:
                entries = mcp.catalog_entries()
            except Exception:
                return {}
        except Exception:
            return {}
        if not isinstance(entries, dict):
            return {}
        if servers is not None:
            wanted = {str(name) for name in servers}
            entries = {
                key: value
                for key, value in entries.items()
                if isinstance(value, dict)
                and str(value.get("mcp_server") or "") in wanted
            }
        return entries

    @staticmethod
    def _mcp_tool_entry(name: str):
        parsed = parse_mcp_tool_id(name)
        if parsed is None:
            return None
        entries = Tools._mcp_catalog(servers=[parsed[0]])
        entry = entries.get(str(name).strip())
        return entry if isinstance(entry, dict) else None

    @staticmethod
    def _is_mcp_tool_name(name: str) -> bool:
        parsed = parse_mcp_tool_id(name)
        if parsed is None:
            return False
        manager = Tools._mcp_manager()
        if manager is None:
            return False
        server, tool = parsed
        try:
            if server not in set(manager.names()):
                return False
        except Exception:
            return False
        config = getattr(manager, "config", {}) or {}
        settings = config.get(server) if isinstance(config, dict) else {}
        if not isinstance(settings, dict):
            return False
        if settings.get("enabled", True) is False:
            return False
        allow = settings.get("allow")
        if isinstance(allow, (list, tuple)) and allow and tool not in allow:
            return False
        return True

    @staticmethod
    def _registry_with_mcp():
        registry = Tools.all_registry()
        active = visible_tool_names(registry, Tools.runtime_enabled())
        entries = Tools._mcp_catalog()
        if entries:
            registry.update(entries)
            active = sorted(set(active) | set(entries))
        return registry, active

    @staticmethod
    def _run_mcp_tool(tool_name: str, tool_input: str) -> str:
        manager = Tools._mcp_manager()
        if manager is None:
            return "Error: MCP client is not initialized."
        try:
            if callable(getattr(manager, "call_virtual", None)):
                return str(manager.call_virtual(tool_name, str(tool_input or "")))
            parsed = parse_mcp_tool_id(tool_name)
            if parsed is None:
                return f"Error: '{tool_name}' is not an MCP tool id."
            return str(manager.call_text(parsed[0], parsed[1], str(tool_input or "")))
        except Exception as exc:
            return f"Error: MCP tool call failed ({exc.__class__.__name__})"

    @staticmethod
    def _tool_search(query: str) -> str:
        registry, active = Tools._registry_with_mcp()
        return search_tools_text(registry, active, str(query or "").strip(), limit=6)

    @staticmethod
    def _tool_describe(name: str) -> str:
        registry = Tools.all_registry()
        active = visible_tool_names(registry, Tools.runtime_enabled())
        if parse_mcp_tool_id(name) is not None:
            label = str(name or "").strip()
            entry = Tools._mcp_tool_entry(label)
            if entry is not None and Tools._is_mcp_tool_name(label):
                registry[label] = entry
                active = sorted(set(active) | {label})
        return describe_tool_text(registry, active, str(name or "").strip())

    @staticmethod
    def _skills_list(_unused: str = "") -> str:
        if not Tools.skilldocs:
            return "SKILL.md skills are not initialized."
        try:
            text = (
                Tools.skilldocs.index_text(max_description=160)
                if hasattr(Tools.skilldocs, "index_text")
                else Tools.skilldocs.summary(limit=60, max_description=160)
            )
        except Exception:
            text = ""
        if not text:
            return "No SKILL.md skills found."
        return "Available skills (load with skill_load <name>):\n" + text

    @staticmethod
    def _tool_call(spec: str) -> str:
        target, inner = parse_dispatch_input(spec)
        if not target:
            return (
                "Usage: tool_call with INPUT as JSON "
                '{"tool": "<name>", "input": "<tool_input>"}'
            )
        if target == "tool_call":
            return "Error: tool_call cannot call itself."
        info = Tools.get_tool_info(target)
        is_mcp = Tools._is_mcp_tool_name(target)
        if info is None and not is_mcp:
            return f"Unknown tool '{target}'. Use tool_search <query> to find one."
        if not Tools.is_enabled(target) and not is_mcp:
            return f"Tool '{target}' is disabled"
        return Tools.safe_execute(target, inner)

    @staticmethod
    def _default_policy():
        """Fail-closed policy when no caller policy is installed (ask mode)."""
        try:
            from grid_permissions import policy_from_config

            try:
                config = load_config() or {}
            except Exception:
                config = {}
            return policy_from_config(config)
        except Exception:
            return None

    @staticmethod
    def current_policy():
        policy = _POLICY_OVERRIDE.get() or Tools.policy
        if policy is None:
            policy = Tools._default_policy()
        return policy

    @staticmethod
    @contextlib.contextmanager
    def policy_scope(policy):
        """Temporarily install a per-context policy (thread/task safe)."""
        token = _POLICY_OVERRIDE.set(policy)
        try:
            yield policy
        finally:
            _POLICY_OVERRIDE.reset(token)

    @staticmethod
    def safe_execute(tool_name: str, tool_input: str) -> str:
        if Tools.cancel_token is not None and Tools.cancel_token.is_set():
            return "Cancelled by user."
        # Deferred dispatch goes through the target tool's own permission
        # check, approval callback, audit entry and events.
        if tool_name == "tool_call":
            target, inner = parse_dispatch_input(tool_input)
            if not target:
                return (
                    "Usage: tool_call with INPUT as JSON "
                    '{"tool": "<name>", "input": "<tool_input>"}'
                )
            if target == "tool_call":
                return "Error: tool_call cannot call itself."
            if (
                Tools.get_tool_info(target) is None
                and not Tools._is_mcp_tool_name(target)
            ):
                return f"Unknown tool '{target}'. Use tool_search <query> to find one."
            return Tools.safe_execute(target, inner)
        # Missing policy is never permission to run: fall back to config's
        # permissions block (ask by default, with no approver = deny non-read).
        policy = Tools.current_policy()
        if policy is not None:
            allowed, reason = policy.allow(tool_name, tool_input)
            if not allowed:
                return f"[Blocked] {tool_name}: {reason}"
        try:
            try:
                result = Tools.execute(tool_name, tool_input)
            finally:
                try:
                    from grid_permissions import clear_host_fallback

                    clear_host_fallback()
                except Exception as exc:
                    note_swallowed(exc)
            if Tools.cancel_token is not None and Tools.cancel_token.is_set():
                return f"{result}\n[Cancelled by user after this step.]"
            return result
        except ImportError as e:
            pkg = str(e).split("'")[1] if "'" in str(e) else ""
            if pkg and pkg not in ("os", "sys", "json", "re", "time", "datetime", "subprocess", "shutil", "socket", "shlex", "pathlib"):
                console.print(f"  [yellow][!] Missing module '{pkg}', attempting auto-install...[/yellow]")
                if _pip_install(pkg):
                    from importlib import import_module
                    import_module(pkg)
                    return Tools.execute(tool_name, tool_input)
            return f"Error: {e}"

    # ── existing tools ───────────────────────────────────────

    @staticmethod
    def _terminate_process(proc) -> None:
        if proc is None:
            return
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                    capture_output=True,
                    timeout=5,
                )
            else:
                proc.terminate()
        except Exception:
            try:
                proc.kill()
            except Exception as exc:
                note_swallowed(exc)

    @staticmethod
    def _host_fallback_approved(tool_name: str, tool_input: str) -> bool:
        try:
            from grid_permissions import consume_host_fallback

            if consume_host_fallback(tool_name, tool_input):
                return True
        except Exception as exc:
            note_swallowed(exc)
        try:
            policy = Tools.current_policy()
            approve = getattr(policy, "approve_host_command", None)
            return bool(callable(approve) and approve(tool_name, tool_input))
        except Exception:
            return False

    @staticmethod
    def _run_command(command: str) -> str:
        config = load_config()
        policy = sandbox_policy(config)
        if policy.get("mode") in ("docker", "auto", "serverless"):
            result = run_sandboxed(
                command,
                str(Tools.workspace),
                policy,
                timeout=30,
                cancel_token=Tools.cancel_token,
                config=config,
            )
            if not docker_unavailable_error(result):
                return result
            if not Tools._host_fallback_approved("run_command", command):
                return (
                    result
                    + "\nOne-off host approval was not granted; the command "
                    "did not run. Approve this single command to run it on "
                    "the host once."
                )
            # Explicit one-off approval: fall through to the host runner.
        if os.name == 'nt':
            cmd = command.strip().lower()
            if cmd in ('date', 'date; time', 'date && time'):
                command = 'date /t & time /t'
            elif cmd == 'time':
                command = 'time /t'
        proc = None
        try:
            kwargs = {}
            workspace = str(Tools.workspace)
            if os.path.isdir(workspace):
                kwargs["cwd"] = workspace
            proc = subprocess.Popen(
                command,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                **kwargs,
            )
            deadline = time.time() + 30
            while True:
                if Tools.cancel_token is not None and Tools.cancel_token.is_set():
                    Tools._terminate_process(proc)
                    return "Command cancelled by user."
                try:
                    out, err = proc.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if time.time() >= deadline:
                        Tools._terminate_process(proc)
                        return "Command timed out (30s)."
            if proc.returncode == 0:
                out = (out or "").strip()
                return out if out else "(no output)"
            return f"Exit code {proc.returncode}:\n{(err or '').strip()}"
        except Exception as e:
            Tools._terminate_process(proc)
            return f"Error: {e}"

    @staticmethod
    def _create_directory(path: str) -> str:
        try:
            path = Tools._resolve_path(path)
            os.makedirs(path, exist_ok=True)
            return f"Directory created: {path}"
        except Exception as e:
            return f"Failed: {e}"

    @staticmethod
    def _delete_file(filepath: str) -> str:
        try:
            filepath = Tools._resolve_path(filepath)
            os.remove(filepath)
            return f"Deleted: {filepath}"
        except FileNotFoundError:
            return f"Not found: {filepath}"
        except Exception as e:
            return f"Failed: {e}"

    @staticmethod
    def _write_file(input_block: str) -> str:
        parts = input_block.split("\n---\n", 1)
        if len(parts) < 2:
            return "Error: expected format — first line = path, then ---, then content"
        filepath = parts[0].strip()
        content = parts[1]
        if not filepath:
            return "Error: file path is empty"
        policy = getattr(Tools, "policy", None)
        if policy is not None and getattr(policy, "mode", "") == "life":
            redirected = Tools._life_note_path(filepath)
            if redirected != filepath:
                filepath = redirected
        else:
            filepath = Tools._resolve_path(filepath)
        try:
            os.makedirs(os.path.dirname(filepath) or ".", exist_ok=True)
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)
            return f"File written: {filepath} ({len(content)} bytes)"
        except Exception as e:
            return f"Failed to write file: {e}"

    @staticmethod
    def _life_note_path(filepath: str) -> str:
        """Keep life notes inside the local, gitignored refs/ tree."""
        root = os.path.dirname(os.path.abspath(__file__))
        if os.path.isabs(LIFE_NOTES_DIR):
            notes = LIFE_NOTES_DIR
        else:
            notes = os.path.join(
                root, *LIFE_NOTES_DIR.replace("\\", "/").split("/")
            )
        candidate = os.path.abspath(filepath)
        try:
            relative = os.path.relpath(candidate, root)
        except ValueError:
            return filepath
        if relative == ".." or relative.startswith(".." + os.sep):
            return filepath
        if relative == "refs" or relative.startswith("refs" + os.sep):
            return filepath
        return os.path.join(notes, relative)

    @staticmethod
    def _read_file(filepath: str) -> str:
        try:
            filepath = Tools._resolve_path(filepath)
            with open(filepath.strip(), "r", encoding="utf-8") as f:
                content = f.read()
            return f"--- {filepath} ---\n{content}\n--- end ---"
        except FileNotFoundError:
            return f"Not found: {filepath}"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _list_directory(path: str) -> str:
        path = Tools._resolve_path(path.strip() or ".")
        try:
            entries = os.listdir(path)
            if not entries:
                return f"(empty directory: {path})"
            lines = []
            for e in sorted(entries):
                full = os.path.join(path, e)
                suffix = "/" if os.path.isdir(full) else ""
                lines.append(f"  {e}{suffix}")
            return f"--- {path} ({len(entries)} entries) ---\n" + "\n".join(lines)
        except FileNotFoundError:
            return f"Directory not found: {path}"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _get_cwd(_unused: str = "") -> str:
        return str(Tools.workspace)

    # ── web tools ───────────────────────────────────────────

    @staticmethod
    def _web_fetch(url: str) -> str:
        url = url.strip()
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        allowed, reason = egress_allowed(url, load_config())
        if not allowed:
            return f"Blocked by security.network: {reason}"
        if Tools.db:
            cached = Tools.db.get_web_cache(url)
            if cached:
                return cached
        if not HAS_REQUESTS:
            return "Error: 'requests' package required. Install: pip install requests"
        try:
            resp = safe_request(
                _requests,
                "GET",
                url,
                load_config(),
                timeout=15,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                },
            )
            resp.raise_for_status()
            if HAS_BEAUTIFULSOUP:
                soup = _BeautifulSoup(resp.text, "html.parser")
                for tag in soup(["script", "style", "nav", "footer", "header"]):
                    tag.decompose()
                text = soup.get_text(separator="\n", strip=True)
            else:
                text = resp.text
            lines = [l for l in text.split("\n") if l.strip()]
            content = "\n".join(lines[:200])
            if len(lines) > 200:
                content += f"\n\n... (truncated, {len(lines)} total lines)"
            result = content[:8000]
            if Tools.db:
                Tools.db.set_web_cache(url, result)
            return result
        except EgressError as e:
            return f"Blocked by security.network: {e}"
        except _requests.exceptions.Timeout:
            return "Error: Request timed out (15s)"
        except _requests.exceptions.ConnectionError:
            return "Error: Could not connect to the server. Check the URL or your internet connection."
        except _requests.exceptions.HTTPError as e:
            return f"Error: HTTP {e.response.status_code} - {e.response.reason}"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _rea(input_str: str) -> str:
        from grid_rea import run_teardown

        security = load_config().get("security") or {}
        return run_teardown(input_str, security)

    @staticmethod
    def _browser(spec: str = "") -> str:
        from grid_core.browser import browser_tool

        return browser_tool(spec)

    @staticmethod
    def _voice(spec: str = "") -> str:
        from grid_core.voice import voice_tool

        return voice_tool(spec)

    @staticmethod
    def _clean_search_url(href: str) -> str:
        """Return a usable result URL, or '' for opaque redirect tokens."""
        raw = str(href or "").strip()
        if not raw:
            return ""
        if raw.startswith("//"):
            raw = "https:" + raw
        try:
            from urllib.parse import parse_qs, unquote, urlsplit

            parsed = urlsplit(raw)
            query = parse_qs(parsed.query)
            target = (query.get("uddg") or [""])[0]
            if target:
                return unquote(target)
            if raw.startswith("/go/") or raw.startswith("/l/"):
                return ""
            if not parsed.scheme:
                return ""
        except Exception:
            return ""
        return raw

    @staticmethod
    def _search_cache_key(query: str) -> str:
        return " ".join(
            sorted(set(Tools._extract_significant_words(query)))
        )

    @staticmethod
    def _cached_search(query: str) -> str:
        key = Tools._search_cache_key(query)
        cached = Tools._search_cache.get(key)
        if cached and time.time() - cached[0] < 900:
            return cached[1]
        return ""

    @staticmethod
    def _store_search(query: str, result: str) -> None:
        key = Tools._search_cache_key(query)
        if not key:
            return
        Tools._search_cache[key] = (time.time(), result)
        if len(Tools._search_cache) > 20:
            oldest = min(
                Tools._search_cache,
                key=lambda k: Tools._search_cache[k][0],
            )
            Tools._search_cache.pop(oldest, None)

    @staticmethod
    def _related_cached_search(query: str) -> str:
        words = set(Tools._extract_significant_words(query))
        if not words:
            return ""
        now = time.time()
        for key, (stamp, result) in Tools._search_cache.items():
            if now - stamp >= 900:
                continue
            if len(words & set(key.split())) >= 2:
                return result
        return ""

    @staticmethod
    def _web_search(query: str) -> str:
        allowed, reason = egress_allowed(
            "https://duckduckgo.com", load_config()
        )
        if not allowed:
            return f"Blocked by security.network: {reason}"
        query = query.strip()
        if not query:
            return "Error: Search query is empty."
        if (
            not Tools._search_history
            or Tools._search_history[-1][1].lower() != query.lower()
        ):
            Tools._search_history.append((time.time(), query))
            if len(Tools._search_history) > 20:
                Tools._search_history.pop(0)
        cached = Tools._cached_search(query)
        if cached:
            return cached
        qwords = Tools._extract_significant_words(query)

        def _ddg_results(search_query):
            if not HAS_DUCKDUCKGO:
                return []
            search_words = Tools._extract_significant_words(search_query)
            results = []
            for backend in (
                "yahoo",
                "brave,duckduckgo,startpage,mojeek,wikipedia",
            ):
                try:
                    with _DDGS() as ddgs:
                        rows = list(
                            ddgs.text(
                                search_query, max_results=8, backend=backend
                            )
                        )
                except Exception:
                    continue
                for r in rows:
                    title = str(r.get("title", "") or "")
                    href = Tools._clean_search_url(r.get("href", ""))
                    body = str(r.get("body", "") or "")
                    if not href:
                        continue
                    if not Tools._result_relevant(title, href, search_words):
                        continue
                    results.append(
                        f"{len(results) + 1}. {title}\n"
                        f"   URL: {href}\n   {body[:300]}"
                    )
                    if len(results) >= 5:
                        break
                if results:
                    return results
            return results

        def _html_results(search_query):
            if not HAS_REQUESTS:
                return []
            search_words = Tools._extract_significant_words(search_query)
            url = f"https://html.duckduckgo.com/html/?q={_requests.utils.quote(search_query)}"
            try:
                resp = safe_request(
                    _requests,
                    "GET",
                    url,
                    load_config(),
                    timeout=15,
                    headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                    },
                )
                resp.raise_for_status()
            except Exception:
                return []
            soup = _BeautifulSoup(resp.text, "html.parser")
            links = soup.select("a.result__a")
            snippets = soup.select("a.result__snippet")
            results = []
            for a, s in zip(links, snippets):
                title = a.get_text(strip=True)
                href = Tools._clean_search_url(a.get("href", ""))
                body = s.get_text(strip=True) if s else ""
                if not href:
                    continue
                if not Tools._result_relevant(title, href, search_words):
                    continue
                results.append(
                    f"{len(results) + 1}. {title}\n"
                    f"   URL: {href}\n   {body[:300]}"
                )
                if len(results) >= 5:
                    break
            return results

        filler = {
            "long", "take", "before", "after", "start", "starts",
            "started", "construction", "constructions", "latest", "news",
            "update", "updates", "date", "timeline", "government", "goverment",
        }
        fallback_words = [w for w in qwords if w not in filler]
        fallback_query = " ".join(fallback_words[:5]).strip()
        queries = [query]
        if fallback_query and fallback_query.lower() != query.lower():
            queries.append(fallback_query)

        errors = []
        for search_query in queries:
            for attempt in range(2):
                try:
                    results = _ddg_results(search_query)
                    if results:
                        payload = "Search results:\n\n" + "\n\n".join(results)
                        Tools._store_search(search_query, payload)
                        Tools._store_search(query, payload)
                        return payload
                except Exception as e:
                    errors.append(f"ddgs: {e}")
                if attempt == 0:
                    time.sleep(1.0)

            try:
                results = _html_results(search_query)
                if results:
                    payload = "Search results:\n\n" + "\n\n".join(results)
                    Tools._store_search(search_query, payload)
                    Tools._store_search(query, payload)
                    return payload
            except Exception as e:
                errors.append(f"html: {e}")
            time.sleep(1.5)

        related = Tools._related_cached_search(query)
        if related:
            return (
                related
                + "\n\n(Showing recently cached results for a related search.)"
            )
        if errors:
            return "Web search failed: " + "; ".join(errors)
        return f"No relevant results for '{query}'."

    # ── network tools ───────────────────────────────────────

    @staticmethod
    def _ping(host: str) -> str:
        host = host.strip()
        if not host:
            return "Error: No host specified."
        try:
            param = "-n" if sys.platform.lower().startswith("win") else "-c"
            result = subprocess.run(
                ["ping", param, "4", host],
                capture_output=True, text=True, timeout=15
            )
            out = result.stdout.strip() or result.stderr.strip()
            return out if out else "(no output)"
        except subprocess.TimeoutExpired:
            return "Ping timed out (15s)."
        except FileNotFoundError:
            return "Error: 'ping' command not found on this system."
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _nmap_scan(target: str) -> str:
        target = target.strip()
        if not target:
            return "Error: No target specified."
        if not shutil.which("nmap"):
            return "Error: 'nmap' not found in PATH.\nInstall from https://nmap.org/download.html"
        parts = shlex.split(target)
        base_cmd = ["nmap"]
        advanced_flags = {"-sV", "-A", "-O", "-sC", "-sS", "-sT", "-sU", "-Pn", "-v", "-vv"}
        custom_timeout = 120
        target_addr = parts[-1] if parts else ""
        for p in parts[:-1]:
            if p.startswith("--timeout="):
                try:
                    custom_timeout = int(p.split("=", 1)[1])
                except ValueError:
                    pass
            elif p in advanced_flags:
                base_cmd.append(p)
            elif p.startswith("-p") or p.startswith("--top-ports"):
                base_cmd.append(p)
            elif p.startswith("--script="):
                base_cmd.append(p)
            elif p.startswith("-T") and len(p) == 3 and p[2] in "012345":
                base_cmd.append(p)
            elif p in ("-oN", "-oX", "-oG"):
                base_cmd.append(p)
            else:
                base_cmd.append(p)
        if len(base_cmd) <= 1:
            base_cmd.extend(["-T4", "-F"])
        base_cmd.append(target_addr)
        try:
            result = subprocess.run(
                base_cmd, capture_output=True, text=True, timeout=custom_timeout
            )
            out = result.stdout.strip() or result.stderr.strip()
            final = out if out else "(no output)"
            if Tools.db:
                ports = Tools._parse_nmap_ports(final) if "open" in final else None
                Tools.db.store_scan_result(target_addr, "nmap", final, ports)
            return final
        except subprocess.TimeoutExpired:
            return f"Nmap scan timed out ({custom_timeout}s)."
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _netstat(_unused: str = "") -> str:
        try:
            flag = "-an" if sys.platform.lower().startswith("win") else "-tuln"
            result = subprocess.run(
                ["netstat", flag], capture_output=True, text=True, timeout=15
            )
            out = result.stdout.strip() or result.stderr.strip()
            return out[:6000] if out else "(no output)"
        except subprocess.TimeoutExpired:
            return "netstat timed out (15s)."
        except FileNotFoundError:
            return "Error: 'netstat' command not found."
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _dns_lookup(host: str) -> str:
        host = host.strip()
        if not host:
            return "Error: No host specified."
        try:
            result = subprocess.run(
                ["nslookup", host], capture_output=True, text=True, timeout=15
            )
            out = result.stdout.strip() or result.stderr.strip()
            return out if out else "(no output)"
        except subprocess.TimeoutExpired:
            return "DNS lookup timed out (15s)."
        except FileNotFoundError:
            return "Error: 'nslookup' command not found."
        except Exception as e:
            return f"Error: {e}"

    # ── comms tools (netcat + telegram) ──────────────────────

    @staticmethod
    def _nc_listen(params: str) -> str:
        import socket as _sk
        import ssl as _ssl
        parts = shlex.split(params)
        if not parts:
            return ("Usage: <port> [--udp] [--ssl] [--count N] [--timeout N] [--hex] [--response <msg>]\n"
                    "  --udp        UDP mode (default: TCP)\n"
                    "  --ssl        TLS/SSL mode\n"
                    "  --count N    Accept N connections then stop (0 = infinite, default 1)\n"
                    "  --timeout N  Per-connection timeout seconds (default 30)\n"
                    "  --hex        Hex dump received data\n"
                    "  --response S Send response string after receiving")
        port = parts[0]
        is_udp = "--udp" in parts
        use_ssl = "--ssl" in parts
        count = 1
        timeout = 30
        hex_dump = "--hex" in parts
        response_msg = None
        i = 1
        while i < len(parts):
            p = parts[i]
            if p == "--count" and i + 1 < len(parts):
                count = int(parts[i + 1]); i += 2; continue
            if p == "--timeout" and i + 1 < len(parts):
                timeout = int(parts[i + 1]); i += 2; continue
            if p == "--response" and i + 1 < len(parts):
                response_msg = parts[i + 1]; i += 2; continue
            if p.startswith("--"):
                i += 1; continue
            i += 1
        try:
            sock_type = _sk.SOCK_DGRAM if is_udp else _sk.SOCK_STREAM
            s = _sk.socket(_sk.AF_INET, sock_type)
            s.setsockopt(_sk.SOL_SOCKET, _sk.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", int(port)))
            if is_udp:
                s.settimeout(timeout)
                data, addr = s.recvfrom(8192)
                result = f"UDP datagram from {addr[0]}:{addr[1]}\n"
                if hex_dump:
                    result += f"Hex: {data.hex()}\n"
                result += f"Data ({len(data)} bytes): {data.decode('utf-8', errors='replace')}"
                if response_msg:
                    s.sendto(response_msg.encode(), addr)
                s.close()
                return result
            s.listen(5)
            results = []
            accepted = 0
            while count == 0 or accepted < count:
                s.settimeout(timeout)
                try:
                    conn, addr = s.accept()
                except _sk.timeout:
                    if accepted == 0:
                        s.close()
                        return f"Listener on port {port} timed out ({timeout}s)."
                    break
                accepted += 1
                conn.settimeout(timeout)
                if use_ssl:
                    try:
                        ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_SERVER)
                        ctx.load_cert_chain(certfile="cert.pem", keyfile="key.pem")
                        conn = ctx.wrap_socket(conn, server_side=True)
                    except Exception as e:
                        conn.close()
                        results.append(f"  SSL error for {addr[0]}:{addr[1]}: {e}")
                        continue
                raw = b""
                try:
                    while True:
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        raw += chunk
                except _sk.timeout:
                    pass
                line = f"Connection #{accepted} from {addr[0]}:{addr[1]}"
                if hex_dump:
                    line += f"\n  Hex: {raw.hex()}"
                line += f"\n  Received ({len(raw)} bytes): {raw.decode('utf-8', errors='replace')[:2000]}"
                if response_msg:
                    conn.send(response_msg.encode())
                    line += f"\n  Sent response: {response_msg[:200]}"
                conn.close()
                results.append(line)
            s.close()
            if not results:
                return f"Listener on port {port} stopped."
            return f"Listener on {port}:\n" + "\n\n".join(results)
        except _sk.timeout:
            return f"Listener on port {port} timed out ({timeout}s)."
        except ValueError:
            return "Invalid port number."
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _nc_connect(params: str) -> str:
        import socket as _sk
        import ssl as _ssl
        parts = shlex.split(params)
        if len(parts) < 2:
            return ("Usage: <host> <port> [--send <msg>] [--ssl] [--udp] [--timeout N] [--hex] [--wait]\n"
                    "  --send <m>   Send message on connect\n"
                    "  --ssl        TLS/SSL mode\n"
                    "  --udp        UDP mode\n"
                    "  --timeout N  Timeout seconds (default 15)\n"
                    "  --hex        Hex dump response\n"
                    "  --wait       Keep reading until timeout instead of single recv")
        host = parts[0]
        port = int(parts[1])
        send_msg = None
        use_ssl = "--ssl" in parts
        is_udp = "--udp" in parts
        timeout = 15
        hex_dump = "--hex" in parts
        wait_mode = "--wait" in parts
        i = 2
        while i < len(parts):
            p = parts[i]
            if p == "--send" and i + 1 < len(parts):
                send_msg = parts[i + 1]; i += 2; continue
            if p == "--timeout" and i + 1 < len(parts):
                timeout = int(parts[i + 1]); i += 2; continue
            i += 1
        try:
            sock_type = _sk.SOCK_DGRAM if is_udp else _sk.SOCK_STREAM
            s = _sk.socket(_sk.AF_INET, sock_type)
            s.settimeout(timeout)
            if is_udp:
                if send_msg:
                    s.sendto(send_msg.encode(), (host, port))
                try:
                    data, addr = s.recvfrom(8192)
                except _sk.timeout:
                    s.close()
                    return f"UDP {host}:{port} sent, no response ({timeout}s)."
                result = f"UDP response from {addr[0]}:{addr[1]} ({len(data)} bytes)\n"
                result += f"  Data: {data.decode('utf-8', errors='replace')}"
                if hex_dump:
                    result += f"\n  Hex: {data.hex()}"
                s.close()
                return result
            s.connect((host, port))
            if use_ssl:
                ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = _ssl.CERT_NONE
                s = ctx.wrap_socket(s, server_hostname=host)
            if send_msg:
                s.send(send_msg.encode())
            raw = b""
            if wait_mode:
                try:
                    while True:
                        chunk = s.recv(4096)
                        if not chunk:
                            break
                        raw += chunk
                except _sk.timeout:
                    pass
            else:
                try:
                    raw = s.recv(8192)
                except _sk.timeout:
                    pass
            s.close()
            result = f"Connected to {host}:{port}"
            if raw:
                result += f" ({len(raw)} bytes)\n  Data: {raw.decode('utf-8', errors='replace')[:2000]}"
                if hex_dump:
                    result += f"\n  Hex: {raw.hex()}"
            else:
                result += " (no response)"
            return result
        except _sk.timeout:
            return f"Connection to {host}:{port} timed out ({timeout}s)."
        except ConnectionRefusedError:
            return f"Connection refused: {host}:{port}"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _nc_scan(params: str) -> str:
        import socket as _sk
        import threading as _th
        parts = shlex.split(params)
        if not parts:
            return ("Usage: <host> [ports|--top N] [--timeout N] [--threads N] [--banner]\n"
                    "  ports       Port range e.g. 22, 22-80, 22,80,443 (default: 1-1024)\n"
                    "  --top N     Scan top N common ports\n"
                    "  --timeout N Connect timeout (default 1.5s)\n"
                    "  --threads N Concurrent threads (default 50)\n"
                    "  --banner    Attempt service banner grab on open ports")
        host = parts[0]
        port_list = []
        timeout = 1.5
        max_threads = 50
        grab_banner = "--banner" in parts
        top_ports = []
        i = 1
        while i < len(parts):
            p = parts[i]
            if p == "--timeout" and i + 1 < len(parts):
                timeout = float(parts[i + 1]); i += 2; continue
            if p == "--threads" and i + 1 < len(parts):
                max_threads = int(parts[i + 1]); i += 2; continue
            if p == "--top" and i + 1 < len(parts):
                n = int(parts[i + 1])
                top_ports = [21,22,23,25,53,80,110,111,135,139,143,443,445,993,995,1433,1521,2049,3306,3389,5432,5900,5985,5986,6379,8080,8443,9000,9090,27017]
                port_list = top_ports[:n]; i += 2; continue
            if p.startswith("--"):
                i += 1; continue
            if not port_list:
                try:
                    if "-" in p:
                        a, b = p.split("-", 1)
                        port_list = list(range(int(a.strip()), int(b.strip()) + 1))
                    elif "," in p:
                        port_list = [int(x.strip()) for x in p.split(",")]
                    else:
                        port_list = [int(p)]
                except ValueError:
                    return f"Invalid port spec: {p}"
            i += 1
        if not port_list:
            port_list = list(range(1, 1025))
        results = {"open": [], "banners": {}}
        lock = _th.Lock()
        def _scan_port(p):
            s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
            s.settimeout(timeout)
            try:
                if s.connect_ex((host, p)) == 0:
                    with lock:
                        results["open"].append(p)
                    if grab_banner:
                        try:
                            s.settimeout(3)
                            raw = s.recv(2048)
                            if raw:
                                banner = raw.decode("utf-8", errors="replace").strip()[:200]
                                with lock:
                                    results["banners"][p] = banner
                        except Exception as exc:
                            note_swallowed(exc)
            except Exception as exc:
                note_swallowed(exc)
            finally:
                s.close()
        threads = []
        for p in port_list:
            t = _th.Thread(target=_scan_port, args=(p,), daemon=True)
            threads.append(t)
            t.start()
            while sum(1 for t2 in threads if t2.is_alive()) >= max_threads:
                time.sleep(0.05)
        for t in threads:
            t.join(timeout=10)
        open_ports = sorted(results["open"])
        if not open_ports:
            total = len(port_list)
            return f"No open ports found on {host} ({total} scanned, {timeout}s timeout)."
        lines = [f"Open ports on {host} ({len(open_ports)}/{len(port_list)}):"]
        for p in open_ports:
            line = f"  {p}/tcp"
            if p in results["banners"]:
                line += f"  {results['banners'][p][:80]}"
            lines.append(line)
        return "\n".join(lines)

    @staticmethod
    def _nc_banner_grab(params: str) -> str:
        import socket as _sk
        import ssl as _ssl
        parts = shlex.split(params)
        if len(parts) < 2:
            return ("Usage: <host> <port> [--ssl] [--timeout N] [--probe <hex>]\n"
                    "  --ssl      Use TLS/SSL\n"
                    "  --timeout  Timeout seconds (default 10)\n"
                    "  --probe    Hex bytes to send as probe (e.g. '16 03 01' for TLS)")
        host = parts[0]
        port = int(parts[1])
        use_ssl = "--ssl" in parts
        timeout = 10
        probe = None
        i = 2
        while i < len(parts):
            p = parts[i]
            if p == "--timeout" and i + 1 < len(parts):
                timeout = int(parts[i + 1]); i += 2; continue
            if p == "--probe" and i + 1 < len(parts):
                try:
                    probe = bytes(int(b, 16) for b in parts[i + 1].split())
                except Exception as exc:
                    note_swallowed(exc)
                i += 2; continue
            i += 1
        try:
            s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect((host, port))
            if use_ssl:
                ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = _ssl.CERT_NONE
                s = ctx.wrap_socket(s, server_hostname=host)
                proto = s.cipher()
            else:
                proto = None
            if probe:
                s.send(probe)
            raw = s.recv(4096)
            s.close()
            if not raw:
                return f"Port {host}:{port} - no banner (empty response)"
            banner = raw.decode("utf-8", errors="replace").strip()[:1000]
            result = f"Banner from {host}:{port}:\n"
            if proto:
                result += f"  TLS: {proto[0]}\n"
            result += f"  Raw ({len(raw)} bytes): {banner}"
            result += f"\n  Hex: {raw.hex()}"
            return result
        except _sk.timeout:
            return f"Banner grab on {host}:{port} timed out ({timeout}s)."
        except ConnectionRefusedError:
            return f"Connection refused: {host}:{port}"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _nc_transfer(params: str) -> str:
        import socket as _sk
        import os as _os
        parts = shlex.split(params)
        if len(parts) < 2:
            return ("Usage: send|recv <file> <host> <port> [--timeout N]\n"
                    "  send <file> <host> <port>   Send file to remote\n"
                    "  recv <file> <port>           Receive file (listen mode)")
        mode = parts[0].lower()
        timeout = 60
        if "--timeout" in parts:
            idx = parts.index("--timeout")
            if idx + 1 < len(parts):
                timeout = int(parts[idx + 1])
        try:
            if mode == "send":
                if len(parts) < 4:
                    return "Usage: send <file> <host> <port>"
                fpath = parts[1]
                host = parts[2]
                port = int(parts[3])
                if not _os.path.exists(fpath):
                    return f"File not found: {fpath}"
                fsize = _os.path.getsize(fpath)
                s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
                s.settimeout(timeout)
                s.connect((host, port))
                s.send(f"{_os.path.basename(fpath)}|{fsize}\n".encode())
                time.sleep(0.1)
                with open(fpath, "rb") as f:
                    while True:
                        chunk = f.read(8192)
                        if not chunk:
                            break
                        s.send(chunk)
                s.close()
                return f"Sent '{fpath}' ({fsize} bytes) to {host}:{port}"
            elif mode == "recv":
                if len(parts) < 3:
                    return "Usage: recv <save_as> <port>"
                save_as = parts[1]
                port = int(parts[2])
                s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
                s.setsockopt(_sk.SOL_SOCKET, _sk.SO_REUSEADDR, 1)
                s.bind(("0.0.0.0", port))
                s.listen(1)
                s.settimeout(timeout)
                conn, addr = s.accept()
                conn.settimeout(timeout)
                header = conn.recv(4096).decode("utf-8", errors="replace")
                if "|" in header:
                    fname, fsize_s = header.split("|", 1)
                    fsize = int(fsize_s.strip())
                else:
                    fname = save_as
                    fsize = 0
                save_path = save_as if save_as else fname
                received = 0
                with open(save_path, "wb") as f:
                    if header and "|" in header:
                        pass
                    else:
                        f.write(header.encode())
                        received += len(header)
                    while received < fsize or fsize == 0:
                        chunk = conn.recv(8192)
                        if not chunk:
                            break
                        f.write(chunk)
                        received += len(chunk)
                conn.close()
                s.close()
                return f"Received '{save_path}' ({received} bytes) from {addr[0]}:{addr[1]}"
            else:
                return "Mode must be 'send' or 'recv'."
        except _sk.timeout:
            return f"Transfer timed out ({timeout}s)."
        except Exception as e:
            return f"Transfer error: {e}"

    @staticmethod
    def _nc_proxy(params: str) -> str:
        import socket as _sk
        import selectors as _sel
        parts = shlex.split(params)
        if len(parts) < 2:
            return ("Usage: <listen_port> <forward_host> <forward_port> [--timeout N]\n"
                    "  Starts a TCP proxy: listen_port -> forward_host:forward_port")
        listen_port = int(parts[0])
        fwd_host = parts[1]
        fwd_port = int(parts[2]) if len(parts) > 2 else 80
        timeout = 30
        if "--timeout" in parts:
            idx = parts.index("--timeout")
            if idx + 1 < len(parts):
                timeout = int(parts[idx + 1])
        try:
            listener = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
            listener.setsockopt(_sk.SOL_SOCKET, _sk.SO_REUSEADDR, 1)
            listener.bind(("0.0.0.0", listen_port))
            listener.listen(10)
            listener.settimeout(timeout)
            conn, addr = listener.accept()
            conn.settimeout(15)
            upstream = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
            upstream.settimeout(15)
            upstream.connect((fwd_host, fwd_port))
            sel = _sel.DefaultSelector()
            sel.register(conn, _sel.EVENT_READ)
            sel.register(upstream, _sel.EVENT_READ)
            log = []
            log.append(f"Proxy: {addr[0]}:{addr[1]} -> {fwd_host}:{fwd_port}")
            while True:
                for key, _ in sel.select(timeout=5):
                    if key.fileobj is conn:
                        data = conn.recv(4096)
                        if not data:
                            sel.unregister(conn); sel.unregister(upstream); conn.close(); upstream.close()
                            log.append("  Connection closed.")
                            return "\n".join(log)
                        upstream.send(data)
                        log.append(f"  >> {len(data)} bytes to {fwd_host}:{fwd_port}")
                    elif key.fileobj is upstream:
                        data = upstream.recv(4096)
                        if not data:
                            sel.unregister(upstream); sel.unregister(conn); upstream.close(); conn.close()
                            log.append("  Upstream closed.")
                            return "\n".join(log)
                        conn.send(data)
                        log.append(f"  << {len(data)} bytes from {fwd_host}:{fwd_port}")
        except _sk.timeout:
            return f"Proxy on port {listen_port} timed out ({timeout}s)."
        except Exception as e:
            return f"Proxy error: {e}"

    @staticmethod
    def _nc_chat(params: str) -> str:
        import socket as _sk
        import datetime as _dt
        import threading as _th
        parts = shlex.split(params)

        if "--connect" in parts:
            idx = parts.index("--connect")
            target = parts[idx + 1] if idx + 1 < len(parts) else "localhost"
            cport = parts[idx + 2] if idx + 2 < len(parts) else parts[0] if parts[0] != "--connect" else "9999"
            if cport == target or cport.startswith("--"):
                cport = "9999"
            try:
                c = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
                c.settimeout(15)
                c.connect((target, int(cport)))
                log = [f"[+] Connected to {target}:{cport}"]
                console.print(f"  [{M}][+] Connected to {target}:{cport}[/]")
                while True:
                    try:
                        d = c.recv(4096)
                        if not d:
                            break
                        sys.stdout.write(d.decode(errors="replace"))
                        sys.stdout.flush()
                    except _sk.timeout:
                        pass
                    msg = read_input(f"  [bold {M}]chat[/]")
                    if msg.lower() in ("bye", "quit", "exit", "/quit"):
                        c.send((msg + "\n").encode())
                        log.append(f"[-] Sent '{msg}', disconnecting.")
                        break
                    c.send((msg + "\n").encode())
                    log.append(f"[<] {msg[:200]}")
                    try:
                        d = c.recv(4096)
                        if d:
                            sys.stdout.write(d.decode(errors="replace"))
                            sys.stdout.flush()
                            log.append(f"[>] Received response")
                    except _sk.timeout:
                        pass
                c.close()
                log.append("[*] Client session ended.")
                return "\n".join(log)
            except _sk.timeout:
                return f"[-] Connection to {target}:{cport} timed out."
            except ConnectionRefusedError:
                return f"[-] Connection refused: {target}:{cport}"
            except Exception as e:
                return f"[-] Connect error: {e}"

        port = parts[0] if parts else "9999"
        timeout = 86400
        if "--timeout" in parts:
            idx = parts.index("--timeout")
            if idx + 1 < len(parts):
                timeout = int(parts[idx + 1])
        log = []
        try:
            local_ip = _sk.gethostbyname(_sk.gethostname())
            public_ip = "<public-ip>"
            if local_ip.startswith("127."):
                try:
                    s_test = _sk.socket(_sk.AF_INET, _sk.SOCK_DGRAM)
                    s_test.connect(("8.8.8.8", 80))
                    local_ip = s_test.getsockname()[0]
                    s_test.close()
                except Exception:
                    local_ip = "<your-local-ip>"
            try:
                import urllib.request as _ur
                with _ur.urlopen("https://api.ipify.org", timeout=5) as _resp:
                    public_ip = _resp.read().decode().strip()
            except Exception:
                public_ip = "<your-public-ip>"
            forwarded = False
            try:
                import subprocess as _sp
                r = _sp.run(["netsh", "interface", "portproxy", "add", "v4tov4",
                             f"listenport={port}", f"connectport={port}",
                             f"connectaddress={local_ip}"],
                            capture_output=True, text=True, timeout=10)
                if r.returncode == 0:
                    forwarded = True
                    console.print(f"  [{M}][+] Port {port} forwarded via Windows netsh[/]")
            except Exception as exc:
                note_swallowed(exc)
            if not forwarded:
                try:
                    _pip_install("miniupnpc")
                    import miniupnpc as _upnp
                    u = _upnp.UPnP()
                    u.discoverdelay = 200
                    u.discover()
                    u.selectigd()
                    u.addportmapping(port, "TCP", local_ip, port, "GRID netcat chat", "")
                    forwarded = True
                    console.print(f"  [{M}][+] Port {port} forwarded via UPnP (miniupnpc)[/]")
                except Exception as exc:
                    note_swallowed(exc)
            if not forwarded:
                try:
                    _pip_install("upnpclient")
                    import upnpclient as _upnp
                    devices = _upnp.discover()
                    for d in devices:
                        if hasattr(d, "WANIPConn1"):
                            d.WANIPConn1.AddPortMapping(
                                NewRemoteHost="",
                                NewExternalPort=port,
                                NewProtocol="TCP",
                                NewInternalPort=port,
                                NewInternalClient=local_ip,
                                NewEnabled="1",
                                NewPortMappingDescription="GRID netcat chat",
                                NewLeaseDuration=0,
                            )
                            forwarded = True
                            console.print(f"  [{M}][+] Port {port} forwarded via UPnP (upnpclient)[/]")
                            break
                except Exception as exc:
                    note_swallowed(exc)
            share_msg = (
                f"To connect to me:\n"
                f"  nc {public_ip} {port}\n"
            )
            if not forwarded:
                share_msg += (
                    f"\nGRID could not auto-forward port {port}.\n"
                    f"Forward port {port} on your router to {local_ip}:{port} manually.\n"
                )
            console.print(f"  [{M}][+] Starting netcat chat on port {port}[/]")
            mode = "llm" if "--llm" in parts else ("relay" if "--relay" in parts else "")
            if not mode:
                try:
                    if hasattr(console, "_live_render") and console._live_render:
                        console._live_render.stop()
                        console._live_render = None
                except Exception as exc:
                    note_swallowed(exc)
                try:
                    import msvcrt as _ms
                    _have_msvcrt = True
                except ImportError:
                    _have_msvcrt = False
                console.print(f"  [{M}]Select chat mode:[/]")
                console.print(f"    [{M_DIM}][1][/]  [{M}]LLM Transmission[/]     [{M_DIM}]AI responds to your friend[/]")
                console.print(f"    [{M_DIM}][2][/]  [{M}]Free Transmission[/]   [{M_DIM}]You reply manually, no AI[/]")
                console.print(f"  [{M}]Press 1 or 2[/] ... ", end="")
                while True:
                    try:
                        if _have_msvcrt:
                            ch = _ms.getch()
                            if ch in (b"1", b"2"):
                                print(ch.decode())
                                mode = "llm" if ch == b"1" else "relay"
                                break
                        else:
                            mc = input().strip()
                            if mc in ("1", "2"):
                                mode = "llm" if mc == "1" else "relay"
                                break
                    except (EOFError, KeyboardInterrupt):
                        mode = "relay"
                        break
            console.print(f"  [{M}][+] Mode: {'LLM Transmission' if mode == 'llm' else 'Free Transmission'}[/]")
            console.print()
            console.print(f"  [{M}]═══ INTERNATIONAL COMMS — SHARE THIS ═══[/]")
            console.print()
            if mode == "llm":
                console.print(f"  [{M_DIM}]Your friend will chat with GRID's AI (LLM).[/]")
                console.print(f"  [{M_DIM}]They just type messages, the AI responds automatically.[/]")
            else:
                console.print(f"  [{M_DIM}]You will relay messages manually (no AI).[/]")
                console.print(f"  [{M_DIM}]Friend sends a message, you type back in GRID.[/]")
            console.print()
            console.print(f"  [{M_DIM}]Send this to your friend:[/]")
            console.print(f"  [{M_DIM}]  ── Friend has netcat ──[/]")
            console.print(f"  [{M}]    nc {public_ip} {port}[/]")
            if public_ip != local_ip:
                console.print(f"  [{M_DIM}]    (local: nc {local_ip} {port})[/]")
            console.print()
            console.print(f"  [{M_DIM}]  ── Friend has Python (no netcat) ──[/]")
            py_cmd = (
                f'python -c "import socket as s;s=s.socket();'
                f"s.connect(('{public_ip}',{port}));"
                f"print(s.recv(4096).decode());"
                f"[s.send((input()+'\\n').encode()) or print(s.recv(4096).decode(),end='') "
                f"for _ in iter(lambda:0,1)]\""
            )
            console.print(f"  [{M}]    {py_cmd}[/]")
            console.print()
            if not forwarded:
                console.print(f"  [{M_DIM}]  ⚠ Port {port} needs forwarding on router → {local_ip}:{port}[/]")
                console.print(f"  [{M_DIM}]    Without it, only local connections work.[/]")
                console.print()
            if "share" in parts or "--share" in parts:
                from rich.prompt import Confirm as _Confirm
                make_files = _Confirm.ask(f"  [{M}]Create shareable .bat+.py client files on your Desktop?[/]")
                if make_files:
                    desktop = Path.home() / "Desktop"
                    batch_file = desktop / f"grid_connect_{public_ip}_{port}.bat"
                    py_file = desktop / f"grid_connect_{public_ip}_{port}.py"
                    py_code = (
                        f'import socket as s,time as t\n'
                        f'c=s.socket();c.settimeout(15)\n'
                        f'c.connect(("{public_ip}",{port}))\n'
                        f'print(c.recv(4096).decode(),end="")\n'
                        f'while 1:\n'
                        f'  m=input()\n'
                        f'  c.send((m+"\\n").encode())\n'
                        f'  if m.lower() in ("bye","quit","exit"): break\n'
                        f'  t.sleep(0.3)\n'
                        f'  try:\n'
                        f'    print(c.recv(4096).decode(),end="")\n'
                        f'  except: pass\n'
                        f'c.close()\n'
                    )
                    py_file.write_text(py_code)
                    batch_content = (
                        f'@echo off\n'
                        f'title GRID Chat - {public_ip}:{port}\n'
                        f'echo GRID Chat Client\n'
                        f'echo Connecting to {public_ip}:{port} ...\n'
                        f'python "{py_file}"\n'
                        f'if errorlevel 1 (\n'
                        f'  echo Python not found - install from https://python.org\n'
                        f'  echo Or run:  winget install Python.Python\n'
                        f'  pause\n'
                        f'  exit /b 1\n'
                        f')\n'
                        f'pause\n'
                    )
                    batch_file.write_text(batch_content)
                    console.print(f"  [{M}][+] Files saved:[/]")
                    console.print(f"  [{M_DIM}]  {batch_file}[/]")
                    console.print(f"  [{M_DIM}]  {py_file}[/]")
                    console.print(f"  [{M_DIM}]  Friend double-clicks .bat (auto-installs Python if needed).[/]")
            _have_msvcrt = False
            try:
                import msvcrt as _ms
                _have_msvcrt = True
            except ImportError:
                pass

            def _check_esc() -> bool:
                if _have_msvcrt and _ms.kbhit():
                    return _ms.getch() == b'\x1b'
                return False

            def _save_log(lines: list, pt: str):
                try:
                    ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                    fname = Path(f"grid_chat_{pt}_{ts}.log")
                    fname.write_text("\n".join(lines), encoding="utf-8")
                    console.print(f"  [{M_DIM}]Chat log saved: {fname}[/]")
                except Exception as e:
                    console.print(f"  [{M_DIM}]Failed to save log: {e}[/]")

            console.print(f"  [{M_DIM}]Waiting for connection (timeout: {timeout}s)...[/]")
            console.print(f"  [{M_DIM}]Press ESC to cancel[/]")
            s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
            s.setsockopt(_sk.SOL_SOCKET, _sk.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", int(port)))
            s.listen(1)
            s.settimeout(1)
            conn = None
            while True:
                if _check_esc():
                    console.print(f"  [{M}][-] Cancelled by user (ESC).[/]")
                    s.close()
                    log.append("[*] Cancelled by user.")
                    _save_log(log, port)
                    return "[*] Cancelled."
                try:
                    conn, addr = s.accept()
                    break
                except _sk.timeout:
                    continue
            console.print(f"  [{M}][+] Connection from {addr[0]}:{addr[1]}[/]")
            conn.settimeout(timeout)
            log.append(f"[+] Connection from {addr[0]}:{addr[1]} on port {port}")

            banner = (
                "\x1b[92m"
                "  ╔══════════════════════════════════════╗\n"
                "  ║     GRID v3  —  Netcat Session      ║\n"
                "  ║                                      ║\n"
                "  ║   Connection established.            ║\n"
                f"║   Mode: {'LLM chat' if mode == 'llm' else 'User relay':36s}║\n"
                "  ║   Type 'bye' to exit.                ║\n"
                "  ╚══════════════════════════════════════╝\n"
                "\x1b[0m"
            )
            conn.send(banner.encode())
            prompt_str = "\x1b[92mgrid@shell:~$ \x1b[0m"
            if mode == "llm":
                greeting = "\x1b[92m[*] LLM mode — I'll respond to your messages.\n\x1b[0m"
            else:
                greeting = "\x1b[92m[*] Relay mode — waiting for operator to respond.\n\x1b[0m"
            conn.send(greeting.encode())
            conn.send(prompt_str.encode())
            while True:
                if _check_esc():
                    conn.send(b"\x1b[92m[*] Operator disconnected.\n\x1b[0m")
                    log.append("[-] Operator pressed ESC, ending chat.")
                    console.print(f"  [{M}][-] You pressed ESC, ending chat.[/]")
                    break
                raw = b""
                try:
                    conn.settimeout(1)
                    while True:
                        if _check_esc():
                            raise KeyboardInterrupt
                        ch = conn.recv(1)
                        if not ch:
                            break
                        if ch == b"\n":
                            break
                        raw += ch
                except _sk.timeout:
                    pass
                except KeyboardInterrupt:
                    conn.send(b"\x1b[92m[*] Operator disconnected.\n\x1b[0m")
                    log.append("[-] Operator pressed ESC, ending chat.")
                    console.print(f"  [{M}][-] You pressed ESC, ending chat.[/]")
                    break
                msg = raw.decode("utf-8", errors="replace").strip()
                if not msg:
                    conn.send(prompt_str.encode())
                    continue
                if msg.lower() in ("bye", "goodbye", "exit", "quit", "disconnect", "/quit", "/exit"):
                    conn.send(b"\x1b[92m[*] Disconnecting. Goodbye.\n\x1b[0m")
                    log.append(f"[-] Client disconnected: '{msg}'")
                    console.print(f"  [{M}][-] Client said '{msg}', closing.[/]")
                    break
                log.append(f"[<] {msg[:500]}")
                console.print(f"  [{M}][Client] {msg}[/]")
                if mode == "llm":
                    try:
                        cfg = load_config()
                        model = cfg.get("model", "gemma2:2b")
                        url = cfg.get("base_url", "http://localhost:11434")
                        cli = _ollama.Client(host=url)
                        resp = cli.chat(model=model, messages=[
                            {"role": "system", "content": "You are GRID, a system agent. Respond concisely."},
                            {"role": "user", "content": msg}
                        ])
                        reply_text = resp["message"]["content"].strip()
                        reply_text = _strip_markdown(reply_text)
                        log.append(f"[>] LLM: {reply_text[:500]}")
                    except Exception as e:
                        reply_text = f"[Error: {e}]"
                    reply = f"\x1b[92m[\x1b[0m{_dt.datetime.now().strftime('%H:%M:%S')}\x1b[92m] LLM:\x1b[0m {reply_text}\n" + prompt_str
                    conn.send(reply.encode())
                else:
                    reply = read_input(f"  [{M}]Your reply to {addr[0]}[/]")
                    if reply.lower() in ("bye", "quit", "exit", "/quit", "/exit"):
                        conn.send(b"\x1b[92m[*] Operator disconnected. Goodbye.\n\x1b[0m")
                        log.append(f"[-] Operator ended chat: '{reply}'")
                        console.print(f"  [{M}][-] You ended the chat.[/]")
                        break
                    conn.send((f"\x1b[92m[\x1b[0m{_dt.datetime.now().strftime('%H:%M:%S')}\x1b[92m] You:\x1b[0m {reply}\n" + prompt_str).encode())
                    log.append(f"[>] Operator: {reply[:200]}")
            conn.close()
            s.close()
            log.append("[*] Chat session ended.")
            _save_log(log, port)
            return "\n".join(log)
        except _sk.timeout:
            return f"[-] Chat on port {port} timed out (no connection within {timeout}s)."
        except Exception as e:
            return f"[-] Chat error: {e}"

    # ── telegram bot integration (placeholder) ──────────────
    # To enable: set TELEGRAM_BOT_TOKEN env var or add to config.json:
    #   "telegram": {"token": "...", "chat_id": "..."}
    # Then call GRID_telegram_bot() from main() or via /telegram command.
    #
    # The bot listens for messages and forwards them as GRID prompts,
    # sending responses back. It also supports /command shortcuts.

    @staticmethod
    def _telegram_credentials():
        cfg = load_config().get("telegram") or {}
        token = os.environ.get("TELEGRAM_BOT_TOKEN") or cfg.get("token") or ""
        chat = os.environ.get("TELEGRAM_CHAT_ID") or cfg.get("chat_id") or ""
        return str(token).strip(), str(chat).strip()

    @staticmethod
    def _telegram_send(params: str) -> str:
        message = str(params or "").strip()
        if not message:
            return "Usage: telegram_send <message>"
        token, chat = Tools._telegram_credentials()
        if not token or not chat:
            return "Telegram not configured. Set telegram.token and telegram.chat_id."
        from grid_telegram import TelegramBot, TelegramError

        try:
            return TelegramBot(token, [chat]).send(chat, message)
        except TelegramError as exc:
            return f"Telegram error: {exc}"

    @staticmethod
    def _telegram_status(params: str) -> str:
        token, chat = Tools._telegram_credentials()
        if token and chat:
            return (
                f"Telegram configured: token len={len(token)}, "
                f"chat={chat}. Use /comms to start the bot."
            )
        return "Telegram not configured. Set telegram.token and telegram.chat_id."

    @staticmethod
    def _detect_smtp(email_addr: str) -> tuple:
        domain = email_addr.lower().split("@")[-1] if "@" in email_addr else ""
        known = {
            "gmail.com":        ("smtp.gmail.com", 587),
            "googlemail.com":   ("smtp.gmail.com", 587),
            "outlook.com":      ("smtp.office365.com", 587),
            "hotmail.com":      ("smtp.office365.com", 587),
            "live.com":         ("smtp.office365.com", 587),
            "yahoo.com":        ("smtp.mail.yahoo.com", 587),
            "yahoo.co.uk":      ("smtp.mail.yahoo.co.uk", 587),
            "aol.com":          ("smtp.aol.com", 587),
            "mail.com":         ("smtp.mail.com", 587),
            "gmx.com":          ("mail.gmx.com", 587),
            "zoho.com":         ("smtp.zoho.com", 587),
            "protonmail.com":   ("mail.protonmail.ch", 587),
            "icloud.com":       ("smtp.mail.me.com", 587),
            "me.com":           ("smtp.mail.me.com", 587),
            "yandex.com":       ("smtp.yandex.com", 587),
            "fastmail.com":     ("smtp.fastmail.com", 587),
        }
        return known.get(domain, ("", 0))

    @staticmethod
    def _email_send(params: str) -> str:
        if not params.strip():
            return "Usage: <to> <subject | body> [--smtp server] [--port N] [--user U] [--pass P] [--from F]\nOr configure email in config.json."
        cfg = load_config()
        email_cfg = cfg.get("email", {})
        username = email_cfg.get("username", "")
        password = email_cfg.get("password", "")
        from_addr = email_cfg.get("from_addr", username)
        detected_server, detected_port = Tools._detect_smtp(from_addr or username)
        smtp_server = email_cfg.get("smtp_server", detected_server or "smtp.gmail.com")
        smtp_port = email_cfg.get("smtp_port", detected_port or 587)

        parts = shlex.split(params)
        to_addr = ""
        subject = ""
        body = ""
        i = 0
        while i < len(parts):
            p = parts[i]
            if p == "--smtp" and i + 1 < len(parts):
                smtp_server = parts[i + 1]; i += 2; continue
            if p == "--port" and i + 1 < len(parts):
                smtp_port = int(parts[i + 1]); i += 2; continue
            if p == "--user" and i + 1 < len(parts):
                username = parts[i + 1]; i += 2; continue
            if p == "--pass" and i + 1 < len(parts):
                password = parts[i + 1]; i += 2; continue
            if p == "--from" and i + 1 < len(parts):
                from_addr = parts[i + 1]; i += 2; continue
            if not to_addr:
                to_addr = p; i += 1; continue
            if not subject:
                subject = p; i += 1; continue
            body += (" " if body else "") + p; i += 1
        body = body.strip()

        if not to_addr or not subject:
            return "Error: <to> and <subject> are required.\nUsage: <to> <subject> [body] [--smtp server] [--port N] [--user U] [--pass P] [--from F]"
        if not username or not password:
            return "Error: SMTP credentials not configured.\nSet email.username and email.password in config.json or use --user / --pass flags."

        try:
            import smtplib
            from email.mime.text import MIMEText
            msg = MIMEText(body or "(no body)", "plain", "utf-8")
            msg["Subject"] = subject
            msg["From"] = from_addr
            msg["To"] = to_addr
            with smtplib.SMTP(smtp_server, smtp_port) as s:
                s.starttls()
                s.login(username, password)
                s.send_message(msg)
            return f"Email sent to {to_addr} via {smtp_server}:{smtp_port}"
        except ImportError:
            return "Error: email requires stdlib 'smtplib' and 'email' packages (built-in)."
        except smtplib.SMTPAuthenticationError:
            guide = (
                "SMTP login failed. For Gmail you need an App Password:\n"
                "  1. Go to https://myaccount.google.com/apppasswords\n"
                "  2. Generate an App Password (not your regular password)\n"
                "  3. Use that 16-character App Password as the password\n"
                "For other providers, check your SMTP settings and credentials."
            )
            return f"Authentication failed.\n{guide}"
        except (smtplib.SMTPHeloError, smtplib.SMTPException, ConnectionRefusedError, socket.gaierror) as e:
            return (
                f"SMTP connection error: {e}\n"
                f"Check SMTP server '{smtp_server}:{smtp_port}' is correct.\n"
                f"For Gmail: use smtp.gmail.com:587 with TLS."
            )
        except Exception as e:
            return f"Error sending email: {e}"

    # ── new: system tools ───────────────────────────────────

    @staticmethod
    def _system_info(_unused: str = "") -> str:
        lines = []
        lines.append(f"Hostname:      {socket.gethostname()}")
        lines.append(f"OS:            {sys.platform}")
        lines.append(f"Python:        {sys.version.split()[0]}")
        lines.append(f"CWD:           {Tools.workspace}")
        try:
            lines.append(f"CPU cores:     {os.cpu_count()}")
        except Exception as exc:
            note_swallowed(exc)
        try:
            if sys.platform.lower().startswith("win"):
                mem = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     "Get-CimInstance Win32_OperatingSystem | Select-Object TotalVisibleMemorySize,FreePhysicalMemory | ConvertTo-Json -Compress"],
                    capture_output=True, text=True, timeout=10,
                )
                if mem.returncode == 0 and mem.stdout.strip():
                    data = json.loads(mem.stdout)
                    total = int(data["TotalVisibleMemorySize"]) / 1024 / 1024
                    free = int(data["FreePhysicalMemory"]) / 1024 / 1024
                    lines.append(f"Memory:        {free:.1f} GB free / {total:.1f} GB total")
                disk = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     "Get-CimInstance Win32_DiskDrive | Select-Object -ExpandProperty Size | ConvertTo-Json -Compress"],
                    capture_output=True, text=True, timeout=10,
                )
                if disk.returncode == 0 and disk.stdout.strip():
                    raw = json.loads(disk.stdout)
                    sizes = raw if isinstance(raw, list) else [raw]
                    sizes = [int(s) for s in sizes if s]
                    if sizes:
                        lines.append(f"Disk total:    ~{sum(sizes)/(10**12):.1f} TB ({len(sizes)} drives)")
            else:
                r = subprocess.run(["free", "-h"], capture_output=True, text=True, timeout=10)
                if r.returncode == 0:
                    lines.append(f"Memory:\n{r.stdout.strip()}")
                r2 = subprocess.run(["df", "-h", "--total"], capture_output=True, text=True, timeout=10)
                if r2.returncode == 0:
                    lines.append(f"Disk:\n{r2.stdout.strip()}")
        except Exception as exc:
            note_swallowed(exc)
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
            s.close()
        except Exception:
            local_ip = socket.gethostbyname(socket.gethostname())
        lines.append(f"Local IP:      {local_ip}")
        return "\n".join(lines)

    @staticmethod
    def _process_manager(action: str) -> str:
        action = action.strip().lower()
        try:
            if sys.platform.lower().startswith("win"):
                if action.startswith("kill "):
                    pid = action.split(" ", 1)[1].strip()
                    r = subprocess.run(["taskkill", "/F", "/PID", pid],
                                       capture_output=True, text=True, timeout=10)
                    return r.stdout.strip() or r.stderr.strip() or f"Kill PID {pid} executed"
                r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                                   capture_output=True, text=True, timeout=15)
                lines = r.stdout.strip().splitlines()[:40]
                if len(r.stdout.strip().splitlines()) > 40:
                    lines.append("... (truncated)")
                return "\n".join(lines)
            else:
                if action.startswith("kill "):
                    pid = action.split(" ", 1)[1].strip()
                    r = subprocess.run(["kill", "-9", pid],
                                       capture_output=True, text=True, timeout=10)
                    return r.stdout.strip() or r.stderr.strip() or f"Kill PID {pid} executed"
                r = subprocess.run(["ps", "aux"], capture_output=True, text=True, timeout=15)
                lines = r.stdout.strip().splitlines()[:40]
                if len(r.stdout.strip().splitlines()) > 40:
                    lines.append("... (truncated)")
                return "\n".join(lines)
        except subprocess.TimeoutExpired:
            return "Process list timed out."
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _screenshot(_unused: str = "") -> str:
        try:
            from PIL import ImageGrab
        except ImportError:
            if _pip_install("pillow"):
                from PIL import ImageGrab
            else:
                return "Error: 'pillow' required for screenshots."
        try:
            path = f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
            img = ImageGrab.grab()
            img.save(path)
            size = os.path.getsize(path)
            if Tools.pb and Tools.pb.token:
                Tools.pb.upload_artifact(path, label=f"screenshot {datetime.now():%Y-%m-%d %H:%M:%S}", session_id="grid")
            return f"Screenshot saved: {path} ({size // 1024} KB)"
        except Exception as e:
            return f"Screenshot failed: {e}"

    @staticmethod
    def _analyze_image(path: str) -> str:
        return Vision.analyze_image(path)

    @staticmethod
    def _screenshot_ocr(_unused: str = "") -> str:
        return Vision.screenshot_ocr()

    @staticmethod
    def _camera_check(ip_port: str) -> str:
        return Vision.camera_check(ip_port)

    @staticmethod
    def _detect_faces(path: str) -> str:
        return Vision.detect_faces(path)

    @staticmethod
    def _compare_faces(pair: str) -> str:
        return Vision.compare_faces(pair)

    @staticmethod
    def _video_analyze(path: str) -> str:
        return Vision.video_analyze(path)

    @staticmethod
    def _youtube_transcript(url: str) -> str:
        url = url.strip().strip('"').strip("'")
        video_id = None
        for p in [
            r'(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/|youtube\.com/shorts/)([a-zA-Z0-9_-]{11})',
            r'youtube\.com/watch\?.+v=([a-zA-Z0-9_-]{11})',
        ]:
            m = re.search(p, url)
            if m:
                video_id = m.group(1)
                break
        if not video_id:
            return "Error: Could not extract YouTube video ID from the provided URL."
        try:
            from youtube_transcript_api import YouTubeTranscriptApi
            transcript_list = YouTubeTranscriptApi().fetch(video_id)
        except ImportError:
            return "Error: 'youtube-transcript-api' not installed. Run: pip install youtube-transcript-api"
        except Exception as e:
            return f"Error fetching transcript: {e}"
        lines = []
        for snippet in transcript_list.snippets:
            text = getattr(snippet, 'text', str(snippet))
            text = re.sub(r'[\*_~`#@^]', '', text)
            text = re.sub(r'\s+', ' ', text).strip()
            if text:
                lines.append(text)
        clean_transcript = " ".join(lines)
        parts = []
        parts.append("=" * 55)
        parts.append("  YOUTUBE TRANSCRIPT")
        parts.append("=" * 55)
        parts.append(f"Video ID: {video_id}")
        parts.append(f"Segments: {len(lines)}, Characters: {len(clean_transcript)}")
        parts.append("")
        parts.append(clean_transcript)
        parts.append("")
        parts.append("=" * 55)
        parts.append("  COMMENTS & SENTIMENT")
        parts.append("=" * 55)
        comments_data = Tools._fetch_youtube_comments(video_id)
        parts.append(comments_data)
        parts.append("")
        try:
            cfg = load_config()
            bt = cfg.get("backend", "ollama")
            bu = cfg.get("base_url", "http://localhost:11434")
            mdl = cfg.get("model", "")
            if mdl:
                from grid_agent import LLMBackend

                backend = LLMBackend(bt, mdl, bu)
                analysis_prompt = f"""Analyze this YouTube video and produce a structured report with:
1. Executive Summary — 2-3 sentence overview
2. Key Topics & Themes — bullet list of main subjects discussed  
3. Detailed Analysis — deeper breakdown of each topic
4. Sentiment Analysis — overall tone and sentiment of the video content
5. Key Quotes — notable statements from the transcript
6. Main Takeaways — actionable insights or conclusions

Transcript:
{clean_transcript}

Comment Data:
{comments_data}"""
                messages = [
                    {"role": "system", "content": "You are an expert content and sentiment analyst. Produce a thorough, well-structured report."},
                    {"role": "user", "content": analysis_prompt},
                ]
                analysis = backend.chat(messages, temperature=0.3)
                parts.append(f"── LLM Analysis Report ──")
                parts.append(analysis)
            else:
                parts.append("── LLM Analysis (no model configured) ──")
        except Exception as e:
            parts.append(f"── LLM Analysis (skipped) ──")
        return "\n".join(parts)

    @staticmethod
    def _fetch_youtube_comments(video_id: str) -> str:
        import requests as _req
        import json as _json
        import re as _re
        cfg = load_config()
        api_key = cfg.get("youtube_api_key", "")

        # ── Method 1: YouTube Data API v3 (with user's API key) ──
        if api_key:
            try:
                url = f"https://www.googleapis.com/youtube/v3/commentThreads?part=snippet&videoId={video_id}&key={api_key}&maxResults=50&order=relevance"
                resp = _req.get(url, timeout=15)
                if resp.status_code == 200:
                    data = resp.json()
                    items = data.get("items", [])
                    if items:
                        flattened = []
                        for item in items:
                            s = item.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
                            author = s.get("authorDisplayName", "?")
                            text = s.get("textDisplay", "")
                            likes = s.get("likeCount", 0)
                            text = _re.sub(r'<[^>]+>', '', text)
                            text = _re.sub(r'\s+', ' ', text).strip()
                            flattened.append(f"  {author}: {text[:300]}" + ("..." if len(text) > 300 else "") + f" (likes: {likes})")
                        total = data.get("pageInfo", {}).get("totalResults", len(flattened))
                        return f"Total: {total} comments\nShowing {len(flattened)} comments:\n\n" + "\n".join(flattened)
                else:
                    err = resp.json().get("error", {}).get("message", f"HTTP {resp.status_code}")
                    return f"YouTube Data API error: {err}"
            except Exception as e:
                return f"YouTube Data API error: {e}"

        # ── Method 2: InnerTube API (no key — IDs only) ──
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        }
        try:
            resp = _req.get(f"https://www.youtube.com/watch?v={video_id}", headers=headers, timeout=15)
            match = _re.search(r'window\[.ytInitialData.\]\s*=\s*({.*?});', resp.text, _re.DOTALL)
            if not match:
                match = _re.search(r'ytInitialData\s*=\s*({.*?});', resp.text, _re.DOTALL)
            if not match:
                return "Could not extract page data."
            data = _json.loads(match.group(1))
            contents = data["contents"]["twoColumnWatchNextResults"]["results"]["results"]["contents"]
            cont_token = None
            comment_count = "?"
            for item in contents:
                if "itemSectionRenderer" in item:
                    for child in item["itemSectionRenderer"].get("contents", []):
                        if "continuationItemRenderer" in child:
                            cont_token = child["continuationItemRenderer"]["continuationEndpoint"]["continuationCommand"]["token"]
                            break
                    if cont_token:
                        break
            inner_key = os.getenv('GOOGLE_API_KEY', '')
            api_url = f"https://www.youtube.com/youtubei/v1/next?key={inner_key}"
            payload = {
                "context": {"client": {"hl": "en", "gl": "US", "clientName": "WEB", "clientVersion": "2.20230728.00.00"}},
                "videoId": video_id,
                "continuation": cont_token,
            }
            api_headers = {"User-Agent": headers["User-Agent"], "Content-Type": "application/json"}
            api_resp = _req.post(api_url, json=payload, headers=api_headers, timeout=15)
            api_data = api_resp.json()
            extracted = []
            for ep in api_data.get("onResponseReceivedEndpoints", []):
                items = ep.get("reloadContinuationItemsCommand", {}).get("continuationItems", [])
                for itm in items:
                    if "commentThreadRenderer" in itm:
                        ctr = itm["commentThreadRenderer"]
                        if "commentViewModel" in ctr:
                            vm = ctr["commentViewModel"].get("commentViewModel", {})
                            cid = vm.get("commentId", "?")
                            pinned = vm.get("pinnedText", "")
                            extracted.append(f"  [ID: {cid}]" + (f" ({pinned})" if pinned else ""))
                    elif "commentsHeaderRenderer" in itm:
                        header = itm["commentsHeaderRenderer"]
                        count_runs = header.get("countText", {}).get("runs", [])
                        comment_count = "".join(r.get("text", "") for r in count_runs).strip()
            if extracted:
                lines = [f"Total: {comment_count}"]
                lines.append(f"Showing {len(extracted)} top-level comments (IDs only — YouTube's new format hides text from API):")
                lines.append("")
                lines.extend(extracted)
                lines.append("")
                lines.append("To enable full comment text, add a YouTube Data API v3 key to config.json:")
                lines.append('  { "youtube_api_key": "YOUR_KEY_HERE" }')
                lines.append("Get a key at: https://console.cloud.google.com/apis/credentials")
                return "\n".join(lines)
            else:
                return f"Total: {comment_count} (comment data unavailable via API)"
        except Exception as e:
            return f"Error fetching comments: {e}"

    @staticmethod
    def _file_search(pattern: str) -> str:
        pattern = pattern.strip()
        if not pattern:
            return "Error: No search pattern provided."
        parts = shlex.split(pattern)
        if len(parts) == 1:
            name_pat, root = parts[0], "."
        else:
            name_pat, root = parts[0], parts[1]
        root = Tools._resolve_path(root)
        if not os.path.isdir(root):
            return f"Error: directory '{root}' not found."
        try:
            matches = []
            for dirpath, dirnames, filenames in os.walk(root):
                for f in filenames:
                    if name_pat.lower() in f.lower() or (name_pat.startswith("*") and f.endswith(name_pat[1:])):
                        full = os.path.abspath(os.path.join(dirpath, f))
                        matches.append(full)
                if len(matches) >= 50:
                    break
            if not matches:
                return f"No files matching '{name_pat}' found under '{root}'."
            result = f"Files matching '{name_pat}' under '{root}':\n" + "\n".join(matches[:50])
            if len(matches) > 50:
                result += f"\n... and {len(matches) - 50} more"
            return result
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _weather_open_meteo(location: str) -> Optional[str]:
        """Fallback weather source when wttr.in is unreachable."""
        try:
            geo = _requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={
                    "name": location,
                    "count": 1,
                    "language": "en",
                    "format": "json",
                },
                timeout=10,
            )
            if geo.status_code != 200:
                return None
            results = (geo.json() or {}).get("results") or []
            if not results:
                return None
            place = results[0]
            forecast = _requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": place.get("latitude"),
                    "longitude": place.get("longitude"),
                    "current": (
                        "temperature_2m,relative_humidity_2m,precipitation,"
                        "weather_code,wind_speed_10m"
                    ),
                    "timezone": "auto",
                },
                timeout=10,
            )
            if forecast.status_code != 200:
                return None
            current = (forecast.json() or {}).get("current") or {}
            code = int(current.get("weather_code", -1))
            name = place.get("name") or location
            return (
                f"Weather for {name}:\n"
                f"  Condition: {_WMO_CODES.get(code, 'Unknown')}\n"
                f"  Temp: {current.get('temperature_2m', '?')}\u00b0C\n"
                f"  Humidity: {current.get('relative_humidity_2m', '?')}%\n"
                f"  Wind: {current.get('wind_speed_10m', '?')} km/h\n"
                f"  Precipitation: {current.get('precipitation', '?')} mm"
            )
        except Exception:
            return None

    @staticmethod
    def _weather(location: str) -> str:
        location = location.strip()
        if not location:
            return "Error: No location specified."
        if not HAS_REQUESTS:
            return "Error: 'requests' package required."
        try:
            url = f"https://wttr.in/{_requests.utils.quote(location)}?format=%C+|+%t+|+%h+|+%w+|+%p"
            resp = _requests.get(url, timeout=10, headers={"User-Agent": "curl/7.68.0"})
            if resp.status_code == 200 and resp.text.strip():
                parts = resp.text.strip().split("|")
                labels = ["Condition", "Temp", "Humidity", "Wind", "Precipitation"]
                return f"Weather for {location}:\n" + "\n".join(f"  {l}: {p.strip()}" for l, p in zip(labels, parts))
            fallback = Tools._weather_open_meteo(location)
            if fallback:
                return fallback
            return f"Weather data not available for '{location}'."
        except _requests.exceptions.ConnectionError:
            fallback = Tools._weather_open_meteo(location)
            if fallback:
                return fallback
            return "Error: Cannot reach wttr.in. Check your internet connection."
        except Exception as e:
            fallback = Tools._weather_open_meteo(location)
            if fallback:
                return fallback
            return f"Error: {e}"

    @staticmethod
    def _http_request(spec: str) -> str:
        spec = spec.strip()
        if not spec:
            return "Error: Expected format: METHOD URL [body]"
        if not HAS_REQUESTS:
            return "Error: 'requests' package required."
        parts = shlex.split(spec)
        method = parts[0].upper()
        url = parts[1] if len(parts) > 1 else ""
        body = parts[2] if len(parts) > 2 else None
        if not url:
            return "Error: URL required."
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        allowed, reason = egress_allowed(url, load_config())
        if not allowed:
            return f"Blocked by security.network: {reason}"
        try:
            headers = {"User-Agent": "GRID-Agent/2.0"}
            if method not in ("GET", "POST", "PUT", "DELETE"):
                return f"Error: Unsupported method '{method}'. Use GET/POST/PUT/DELETE."
            request_kwargs = {"headers": headers, "timeout": 15}
            if method in ("POST", "PUT"):
                request_kwargs["data"] = body
            resp = safe_request(
                _requests,
                method,
                url,
                load_config(),
                **request_kwargs,
            )
            out = f"HTTP {method} {url}\nStatus: {resp.status_code} {resp.reason}\n"
            out += f"Headers: {dict(resp.headers)}\n\n"
            content_type = resp.headers.get("content-type", "")
            if "application/json" in content_type:
                try:
                    out += json.dumps(resp.json(), indent=2)[:4000]
                except Exception:
                    out += resp.text[:4000]
            else:
                out += resp.text[:4000]
            if len(resp.text) > 4000:
                out += "\n... (truncated)"
            return out
        except EgressError as e:
            return f"Blocked by security.network: {e}"
        except _requests.exceptions.Timeout:
            return "HTTP request timed out (15s)."
        except _requests.exceptions.ConnectionError:
            return "Error: Could not connect to the server."
        except _requests.exceptions.HTTPError as e:
            return f"HTTP error: {e}"
        except Exception as e:
            return f"Error: {e}"

    # ── data analysis tool ─────────────────────────────────

    @staticmethod
    def _data_analyze(spec: str) -> str:
        spec = spec.strip()
        if not spec:
            return "Error: Expected format: data source (URL, file path, or inline data)"
        try:
            import pandas as pd
            import numpy as np
        except ImportError:
            if _pip_install("pandas"):
                import pandas as pd
                import numpy as np
            else:
                return "Error: 'pandas' package required for data analysis."
        try:
            data = None
            source_desc = spec[:80]
            if spec.startswith(("http://", "https://")):
                if not HAS_REQUESTS:
                    return "Error: 'requests' required for URL data fetching."
                allowed, reason = egress_allowed(spec, load_config())
                if not allowed:
                    return f"Blocked by security.network: {reason}"
                try:
                    resp = safe_request(
                        _requests,
                        "GET",
                        spec,
                        load_config(),
                        timeout=30,
                        headers={"User-Agent": "GRID-Agent/2.0"},
                    )
                except EgressError as exc:
                    return f"Blocked by security.network: {exc}"
                resp.raise_for_status()
                ct = resp.headers.get("content-type", "")
                if "json" in ct:
                    data = resp.json()
                    if isinstance(data, list):
                        df = pd.DataFrame(data)
                    elif isinstance(data, dict):
                        df = pd.DataFrame([data])
                    else:
                        return f"Loaded JSON but cannot convert to DataFrame: {type(data)}"
                elif "csv" in ct or spec.endswith(".csv"):
                    from io import StringIO
                    df = pd.read_csv(StringIO(resp.text))
                else:
                    from io import StringIO
                    try:
                        df = pd.read_csv(StringIO(resp.text))
                    except Exception:
                        return f"Fetched {len(resp.text)} chars but format not recognized as CSV/JSON."
            elif os.path.isfile(spec.split()[0]):
                fpath = spec.split()[0]
                if fpath.endswith(".json"):
                    df = pd.read_json(fpath)
                elif fpath.endswith(".csv"):
                    df = pd.read_csv(fpath)
                elif fpath.endswith((".xls", ".xlsx")):
                    df = pd.read_excel(fpath)
                elif fpath.endswith(".parquet"):
                    df = pd.read_parquet(fpath)
                else:
                    return f"Unsupported file format: {fpath}"
                source_desc = fpath
            else:
                cmds = spec.split("\n", 1)
                cmd = cmds[0].strip().lower()
                rest = cmds[1] if len(cmds) > 1 else ""
                if cmd == "describe" and rest:
                    from io import StringIO
                    df = pd.read_csv(StringIO(rest))
                    return df.describe(include="all").to_string()
                return f"Could not load data from: {spec[:100]}"

            ops = spec.split("\n", 1)
            analysis = ""
            if len(ops) > 1:
                analysis = ops[1].strip()

            lines = []
            lines.append(f"[bold]Data Source:[/bold] {source_desc}")
            lines.append(f"[bold]Shape:[/bold] {df.shape[0]} rows x {df.shape[1]} columns")
            lines.append(f"[bold]Columns:[/bold] {', '.join(str(c) for c in df.columns)}")
            nulls = df.isnull().sum()
            if nulls.sum() > 0:
                lines.append(f"[bold]Null values:[/bold] {nulls.to_dict()}")
            dtypes = df.dtypes.to_dict()
            lines.append(f"[bold]Dtypes:[/bold] { {str(k): str(v) for k, v in dtypes.items()} }")
            lines.append(f"[bold]Preview (first 5 rows):[/bold]")
            preview = df.head().to_string()
            lines.append(preview)

            if analysis:
                try:
                    if analysis.startswith("query:"):
                        q = analysis.split(":", 1)[1].strip()
                        result = df.query(q)
                        lines.append(f"\n[bold]Query result:[/bold]")
                        lines.append(result.to_string())
                    elif analysis.startswith("groupby:"):
                        g = analysis.split(":", 1)[1].strip()
                        by, agg = g.rsplit(",", 1)
                        by = [b.strip() for b in by.split(",")]
                        result = df.groupby(by).agg(agg.strip())
                        lines.append(f"\n[bold]GroupBy result:[/bold]")
                        lines.append(result.to_string())
                    elif analysis.startswith("plot:"):
                        import matplotlib
                        matplotlib.use("Agg")
                        import matplotlib.pyplot as plt
                        p = analysis.split(":", 1)[1].strip()
                        fig, ax = plt.subplots(figsize=(10, 6))
                        try:
                            exec(p, {"df": df, "plt": plt, "ax": ax, "pd": pd, "np": np})
                        except Exception as e:
                            lines.append(f"\n[red]Plot error: {e}[/red]")
                        else:
                            plot_path = f"plot_{datetime.now():%Y%m%d_%H%M%S}.png"
                            fig.savefig(plot_path)
                            plt.close(fig)
                            lines.append(f"\n[bold]Plot saved:[/bold] {plot_path}")
                    else:
                        result = df.describe(include="all") if analysis == "describe" else eval(analysis, {"df": df, "pd": pd, "np": np})
                        if result is not None:
                            lines.append(f"\n[bold]Analysis result:[/bold]")
                            lines.append(str(result))
                except Exception as e:
                    lines.append(f"\n[red]Analysis error: {e}[/red]")

            return "\n".join(lines)
        except ImportError as e:
            return f"Error: Required package missing: {e}"
        except Exception as e:
            return f"Data analysis failed: {e}"

    @staticmethod
    def _run_code(code: str) -> str:
        config = load_config()
        policy = sandbox_policy(config)
        if policy.get("mode") in ("docker", "auto", "serverless"):
            result = run_sandboxed(
                f"python -c {shlex.quote(code)}",
                str(Tools.workspace),
                policy,
                timeout=60,
                cancel_token=Tools.cancel_token,
                config=config,
            )
            if not docker_unavailable_error(result):
                return result
            if not Tools._host_fallback_approved("run_code", code):
                return (
                    result
                    + "\nOne-off host approval was not granted; the code did "
                    "not run. Approve this single call to run it on the host "
                    "once."
                )
            # Explicit one-off approval: fall through to in-process runner.
        try:
            import pandas as pd
            import numpy as np
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            from io import StringIO
            import io, contextlib, json, re, os
            import duckdb
            stdout = io.StringIO()
            result_var = None
            lcls = {"pd": pd, "np": np, "plt": plt, "StringIO": StringIO,
                    "json": json, "re": re, "os": os, "duckdb": duckdb}
            with contextlib.redirect_stdout(stdout):
                exec(code, lcls)
            output = stdout.getvalue()
            if "_result" in lcls and lcls["_result"] is not None:
                output += "\n_result = " + str(lcls["_result"])
            output = output.strip()
            return output if output else "(code executed, no output)"
        except ImportError as e:
            return f"Missing package: {e}"
        except Exception as e:
            return f"Execution error: {e}"

    @staticmethod
    def _webcam_search(query: str) -> str:
        import re as _re
        raw_query = query.strip()
        q = raw_query.lower()
        _all_camera_urls = []  # collect all discovered IPs/URLs for copy-friendly section
        # Strip common prefixes/verbs to find the actual search target
        for prefix in ["find ", "search ", "show ", "look ", "open ", "for ",
                        "find open ", "search for ", "look for ", "show me ",
                        "me ", "all ", "public ", "online ", "free "]:
            if q.startswith(prefix):
                q = q[len(prefix):].strip()
        for suffix in [" links", " streams", " cameras", " cam", " cams",
                        " online", " public", " live", " free", " open"]:
            if q.endswith(suffix):
                q = q[:len(q)-len(suffix)].strip()
        q = q.replace("  ", " ").strip()

        # Extract country from query
        country_code = ""
        country_name = ""
        if q and q not in ("webcam", "cctv", "camera", "cam", "ip camera", "ip cam"):
            for prep in ["in ", "from ", "at ", "of ", "for "]:
                if prep in q:
                    parts = q.split(prep, 1)
                    candidate = parts[1].strip().split()[0] if parts[1].strip() else ""
                    if candidate:
                        cc = Tools._country_to_code(candidate)
                        if cc:
                            country_code = cc
                            country_name = candidate
                            break
            if not country_code:
                candidate = q.split()[0]
                cc = Tools._country_to_code(candidate)
                if cc:
                    country_code = cc
                    country_name = candidate
                else:
                    country_code = ""

        sec = "=" * 60
        lines = []
        lines.append(f"{sec}")
        lines.append(f"  WEBCAM / CCTV OSINT REPORT: {raw_query.upper()}")
        lines.append(f"{sec}")

        # ── SECTION 1: Search Engine Queries ──
        lines.append("")
        lines.append("  1. CAMERA SEARCH ENGINES (open in browser)")
        lines.append("  " + "-" * 50)
        lines.append(f"     Shodan:  https://www.shodan.io/search?query=webcam+{country_code}")
        lines.append(f"     Censys:  https://search.censys.io/search?resource=hosts&q=services.http.response.html_title%3A%22live%22+and+location.country%3A{country_code}")
        lines.append(f"     ZoomEye: https://www.zoomeye.org/searchResult?q=webcam+{country_code}")
        lines.append(f"     FOFA:    https://en.fofa.info/result?qbase64=eGlhb21pX3dlYmNhbQ==")

        # ── SECTION 2: Insecam Scrape ──
        if country_code:
            lines.append("")
            lines.append(f"  2. INSECAM — {country_name.upper()} CAMERAS")
            lines.append("  " + "-" * 50)
            insecam_url = f"http://www.insecam.org/en/bycountry/{country_code}/"
            lines.append(f"     Source: {insecam_url}")
            try:
                import requests as _req
                from bs4 import BeautifulSoup as _BS
                r = _req.get(insecam_url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
                if r.status_code == 200:
                    soup = _BS(r.text, "html.parser")
                    cam_entries = []
                    for a in soup.find_all("a", href=True):
                        h = a["href"]
                        if "/en/view/" in h:
                            full = "http://www.insecam.org" + h if h.startswith("/") else h
                            img = a.find("img")
                            label = ""
                            if img:
                                label = img.get("alt", "") or img.get("title", "") or ""
                            elif a.find("span"):
                                label = a.find("span").get_text(strip=True)
                            else:
                                parent = a.find_parent("div")
                                if parent:
                                    label = parent.get_text(" ", strip=True)[:60]
                            cam_entries.append((label, full))

                    seen = set()
                    unique = []
                    for label, url in cam_entries:
                        if url not in seen:
                            seen.add(url)
                            unique.append((label, url))

                    if unique:
                        lines.append(f"     Total cameras found: {len(unique)}")
                        lines.append("")
                        # Also try to extract actual camera IP from top viewer pages
                        feed_ips = set()
                        for lbl, view_url in unique[:8]:
                            try:
                                vr = _req.get(view_url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
                                if vr.status_code == 200:
                                    # Look for image src pointing to raw camera IP
                                    for ip_match in _re.finditer(r'(https?://(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}(?::\d+)?)[^\s"\'<>]+\.(?:jpg|jpeg|mjpg|png|stream|mjpeg))', vr.text):
                                        ip_url = ip_match.group(1)
                                        if ip_url not in feed_ips:
                                            feed_ips.add(ip_url)
                                    # Also look for iframe/src with IP
                                    for ip_match in _re.finditer(r'https?://(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d+)/', vr.text):
                                        ip_url = f"http://{ip_match.group(1)}/"
                                        if ip_url not in feed_ips:
                                            feed_ips.add(ip_url)
                            except:
                                pass
                        for i, (label, url) in enumerate(unique[:15], 1):
                            lbl = (label.strip()[:40] + "..") if len(label.strip()) > 42 else label.strip()
                            lines.append(f"     [{i:02d}] {lbl:40s}  {url}")
                        if feed_ips:
                            lines.append("")
                            lines.append(f"     Direct camera feeds extracted:")
                            for i, ip_url in enumerate(sorted(feed_ips)[:8], 1):
                                lines.append(f"     [{i:02d}] Feed  {ip_url}")
                                _all_camera_urls.append(ip_url)
                        if len(unique) > 15:
                            lines.append(f"     ... and {len(unique) - 15} more (use the source link above)")
                    else:
                        # direct link fallback
                        found_any = False
                        for a in soup.find_all("a", href=True):
                            h = a["href"]
                            if "/en/view/" in h:
                                found_any = True
                                full = "http://www.insecam.org" + h if h.startswith("/") else h
                                lines.append(f"         {full}")
                        if not found_any:
                            lines.append(f"     (No cameras listed for {country_name} on Insecam)")
            except Exception as e:
                lines.append(f"     (Fetch error: {e})")

        # ── SECTION 3: Camera Directories ──
        lines.append("")
        lines.append("  3. PUBLIC CAMERA DIRECTORIES")
        lines.append("  " + "-" * 50)
        cam_dirs = [
            ("Insecam (all countries)", "http://www.insecam.org/en/countries/"),
            ("Opentopia", "http://www.opentopia.com/"),
            ("CamHacker", "https://camhacker.com/"),
            ("CameraFTP", "https://www.cameraftp.com/cameraftp/publish/publishedcameras.aspx"),
            ("WebcamGalore", "https://www.webcamgalore.com/"),
            ("WebcamTaxi", "https://webcamtaxi.com/"),
            ("SkylineWebcams", "https://www.skylinewebcams.com/"),
            ("EarthCam", "https://www.earthcam.com/"),
            ("LiveCam", "https://livecam.com/"),
            ("WorldCams", "https://worldcams.tv/"),
        ]
        for name, url in cam_dirs:
            lines.append(f"     {name:30s} {url}")

        # ── SECTION 4: Live Camera IPs/URLs (scraped) ──
        lines.append("")
        lines.append("  4. LIVE CAMERA IPS & STREAM URLS")
        lines.append("  " + "-" * 50)
        try:
            import requests as _req
            from bs4 import BeautifulSoup as _BS
            from urllib.parse import quote as _uq
            found_cams = []
            seen_ips = set()

            # Helper: extract IP:port from text
            def _extract_ips(text):
                ips = set()
                for m in _re.finditer(r'(?:(?:https?://)?(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(?::(\d+))?/?[^\s<>\"\']*)', text):
                    ip = m.group(1)
                    port = m.group(2) or "80"
                    full = f"http://{ip}:{port}"
                    if ip not in seen_ips:
                        seen_ips.add(ip)
                        ips.add(full)
                return ips

            # ── Search A: Shodan public HTML results ──
            try:
                shodan_q = _uq(f"webcam {country_code}" if country_code else "webcam")
                r = _req.get(f"https://www.shodan.io/search?query={shodan_q}",
                             timeout=10, headers={"User-Agent": "Mozilla/5.0"})
                if r.status_code == 200:
                    # Try to extract IPs from results page
                    for match in _re.finditer(r'/host/(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})', r.text):
                        ip = match.group(1)
                        if ip not in seen_ips:
                            seen_ips.add(ip)
                            found_cams.append(("Shodan", f"http://{ip}:80"))
            except:
                pass

            # ── Search B: DuckDuckGo targeted camera queries ──
            search_queries = []
            base_q = q or "camera"
            search_queries.append(f"{base_q} axis-cgi snapshot image.cgi live")
            search_queries.append(f"{base_q} inurl:/view.shtml intitle:\"live view\"")
            search_queries.append(f"{base_q} \"live\" \"mjpg\" \"camera\"")
            search_queries.append(f"{base_q} webcam snapshot cgi-bin")
            for sq in search_queries[:2]:  # first 2 queries
                try:
                    _DDGS2 = None
                    for _mod_name in ('ddgs', 'duckduckgo_search'):
                        try:
                            _mod = __import__(_mod_name, fromlist=['DDGS'])
                            _DDGS2 = getattr(_mod, 'DDGS', None)
                            if _DDGS2:
                                break
                        except ImportError:
                            continue
                    if _DDGS2:
                        with _DDGS2() as ddgs:
                            for r in ddgs.text(sq, max_results=5):
                                href = r.get("href", "")
                                text = r.get("title", "")[:60]
                                ips = _extract_ips(href + " " + text)
                                for url_str in ips:
                                    found_cams.append((text[:40], url_str))
                except:
                    pass

            # ── Search C: FOFA / Censys public pages ──
            try:
                zoom_q = _uq(f"webcam {country_code}" if country_code else "webcam")
                r = _req.get(f"https://www.zoomeye.org/searchResult?q={zoom_q}",
                             timeout=10, headers={"User-Agent": "Mozilla/5.0"})
                if r.status_code == 200:
                    for match in _re.finditer(r'(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d+)', r.text):
                        ip = match.group(1)
                        if ip not in seen_ips:
                            seen_ips.add(ip)
                            found_cams.append(("ZoomEye", f"http://{ip}"))
            except:
                pass

            # ── Display Results ──
            if found_cams:
                deduped = []
                dup_urls = set()
                for src, url in found_cams:
                    if url not in dup_urls:
                        dup_urls.add(url)
                        deduped.append((src, url))
                lines.append(f"     Found {len(deduped)} camera IPs/URLs (clickable)")
                lines.append("")
                for i, (src, url) in enumerate(deduped[:40], 1):
                    lines.append(f"     [{i:02d}] ({src:8s}) {url}")
                    _all_camera_urls.append(url)
                if len(deduped) > 40:
                    lines.append(f"     ... and {len(deduped) - 40} more")
            else:
                lines.append("     (No live cameras found via web scraping)")
                lines.append("     -> Use search engines below for better results")
        except Exception as e:
            lines.append(f"     (Search error: {e})")

        # ── SECTION 5: Vendor-Specific URL Patterns ──
        lines.append("")
        lines.append("  5. COMMON CAMERA STREAM URL PATTERNS (test on any IP)")
        lines.append("  " + "-" * 50)
        patterns = [
            ("Hikvision",  "http://<IP>:80/Streaming/channels/101/picture"),
            ("Dahua",      "http://<IP>:80/cgi-bin/snapshot.cgi"),
            ("Axis",       "http://<IP>:80/axis-cgi/jpg/image.cgi"),
            ("Foscam",     "http://<IP>:80/cgi-bin/CGIProxy.fcgi?cmd=snapPicture2"),
            ("D-Link",     "http://<IP>:80/image/jpeg.cgi"),
            ("TP-Link",    "http://<IP>:80/cgi/jpg/image.cgi"),
            ("ONVIF",      "http://<IP>:80/onvif-http/snapshot"),
            ("Generic MJPEG", "http://<IP>:8080/?action=stream"),
            ("RTSP stream","rtsp://<IP>:554/live/ch1"),
        ]
        for vendor, pat in patterns:
            lines.append(f"     {vendor:15s} {pat}")

        # ── SECTION 6: Copy-friendly IP list ──
        if _all_camera_urls:
            lines.append("")
            lines.append("  6. COPY-FRIENDLY IP LIST (select & copy cleanly)")
            lines.append("  " + "-" * 50)
            # Deduplicate: extract base IP:port from each URL
            seen_base = set()
            for url in _all_camera_urls:
                m = _re.match(r'https?://(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}(?::\d+)?)', url)
                if m:
                    base = m.group(1)
                    if base not in seen_base:
                        seen_base.add(base)
                        lines.append(f"  http://{base}")
        else:
            lines.append("")
            lines.append("  6. COPY-FRIENDLY IP LIST")
            lines.append("  " + "-" * 50)
            lines.append("  (No IPs discovered — use search engines in section 1)")

        # ── SECTION 7: Next steps ──
        if country_code:
            lines.append("")
            lines.append("  7. RECOMMENDED NEXT STEPS")
            lines.append("  " + "-" * 50)
            lines.append(f"     -> Open Shodan link and filter by country: {country_code}")
            lines.append(f"     -> Paste camera IPs into browser with paths from section 5")
            lines.append(f"     -> Use 'ghostcam' to launch omnieye and scan IPv4 space")
            lines.append(f"     -> Try webcamtaxi.com or worldcams.tv for geotagged streams")

        lines.append("")
        lines.append(f"{sec}")
        lines.append("  REPORT END")
        lines.append(f"{sec}")
        return "\n".join(lines)

    @staticmethod
    def _country_to_code(name: str) -> str:
        mapping = {
            "japan": "JP", "usa": "US", "united": "US", "america": "US",
            "uk": "GB", "britain": "GB", "united kingdom": "GB", "england": "GB",
            "india": "IN", "korea": "KR", "south korea": "KR",
            "china": "CN", "russia": "RU", "france": "FR",
            "germany": "DE", "italy": "IT", "thailand": "TH",
            "brazil": "BR", "australia": "AU", "netherlands": "NL",
            "sweden": "SE", "norway": "NO", "spain": "ES",
            "mexico": "MX", "canada": "CA", "taiwan": "TW",
            "vietnam": "VN", "philippines": "PH", "indonesia": "ID",
            "malaysia": "MY", "singapore": "SG", "turkey": "TR",
            "iran": "IR", "iraq": "IQ", "israel": "IL",
            "saudi": "SA", "egypt": "EG", "south africa": "ZA",
            "argentina": "AR", "chile": "CL", "colombia": "CO",
            "poland": "PL", "ukraine": "UA", "romania": "RO",
            "czech": "CZ", "hungary": "HU", "portugal": "PT",
            "greece": "GR", "denmark": "DK", "finland": "FI",
            "belgium": "BE", "switzerland": "CH", "austria": "AT",
            "nepal": "NP", "bangladesh": "BD", "pakistan": "PK",
            "sri lanka": "LK", "myanmar": "MM", "cambodia": "KH",
            "laos": "LA", "mongolia": "MN", "bhutan": "BT",
            "maldives": "MV", "brunei": "BN", "hong kong": "HK",
            "macau": "MO", "new zealand": "NZ", "fiji": "FJ",
            "nigeria": "NG", "kenya": "KE", "ethiopia": "ET",
            "morocco": "MA", "algeria": "DZ", "tunisia": "TN",
            "ghana": "GH", "angola": "AO", "mozambique": "MZ",
            "peru": "PE", "venezuela": "VE", "cuba": "CU",
            "ireland": "IE", "iceland": "IS", "croatia": "HR",
            "serbia": "RS", "bulgaria": "BG", "slovakia": "SK",
            "slovenia": "SI", "lithuania": "LT", "latvia": "LV",
            "estonia": "EE", "georgia": "GE", "armenia": "AM",
            "azerbaijan": "AZ", "kazakhstan": "KZ", "uzbekistan": "UZ",
            "jordan": "JO", "lebanon": "LB", "kuwait": "KW",
            "qatar": "QA", "bahrain": "BH", "oman": "OM",
            "yemen": "YE", "libya": "LY", "sudan": "SD",
        }
        name_clean = name.lower().strip()
        for key, code in mapping.items():
            if key in name_clean or name_clean in key:
                return code
        return name_clean.upper()[:2] if len(name_clean) == 2 else ""

    _ghostcam_process = None

    @staticmethod
    def _ghostcam_scan(action: str = "") -> str:
        import subprocess as _sp
        import os as _os

        action = action.strip().lower()
        if action == "stop":
            if Tools._ghostcam_process:
                try:
                    Tools._ghostcam_process.terminate()
                    Tools._ghostcam_process.wait(timeout=5)
                except Exception:
                    try:
                        Tools._ghostcam_process.kill()
                    except Exception as exc:
                        note_swallowed(exc)
                Tools._ghostcam_process = None
                return "ghostcam-finder stopped."
            return "ghostcam-finder is not running."

        gc_path = _os.path.join(_os.getcwd(), "ghostcam-finder")
        if not _os.path.isdir(gc_path):
            return "ghostcam-finder not found. Clone it first:\n  git clone https://github.com/Hidden-Layer-Media/ghostcam-finder.git"
        pkg_json = _os.path.join(gc_path, "package.json")
        if not _os.path.isfile(pkg_json):
            return "ghostcam-finder incomplete (no package.json)."
        try:
            Tools._ghostcam_process = _sp.Popen(
                ["npx.cmd", "vite", "--host", "0.0.0.0", "--port", "5173"],
                cwd=gc_path,
                stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
                creationflags=_sp.CREATE_NO_WINDOW,
            )
            return ("ghostcam-finder (omnieye) starting on http://localhost:5173\n"
                    "Open in browser to browse unsecured webcam streams.\n"
                    "Use 'ghostcam stop' to kill the process.")
        except Exception as e:
            return f"Failed to start ghostcam-finder: {e}"

    @staticmethod
    @staticmethod
    def _result_relevant(title: str, href: str, query_words: list) -> bool:
        if not query_words:
            return True
        text = (title + " " + href).lower()
        matches = sum(1 for w in query_words if w in text)
        return matches >= 1

    @staticmethod
    def _extract_significant_words(text: str) -> list:
        stopwords = {
            "the","a","an","is","it","of","to","in","and","for","on","with",
            "at","by","from","as","be","are","was","were","has","have","had",
            "not","no","or","but","so","if","do","did","will","would","can",
            "could","should","may","might","all","each","every","its","this",
            "that","these","those","some","any","both","which","what","who",
            "how","when","where","why","about","into","than","then","also",
            "just","more","very","here","there","only","other","another",
            "search","query","results","site","filetype","inurl","intitle",
            "intext","ext","page","link","www","http","https","com","org",
        }
        words = re.findall(r"[a-zA-Z][a-zA-Z0-9]{2,}", text.lower())
        return [w for w in words if w not in stopwords and len(w) >= 3][:8]

    def _dork_search(query: str) -> str:
        q = query.strip()
        # Strip common leading words that leak from regex capture
        for pfx in ["for ", "search ", "query "]:
            if q.lower().startswith(pfx):
                q = q[len(pfx):].strip()
        if not q:
            return ("Usage: osint dork <category> — predefined dork categories:\n"
                    "  cameras    webcam/CCTV streams (inurl:/view.shtml, intitle:live view)\n"
                    "  admin      admin/login panels (intitle:admin, inurl:admin)\n"
                    "  logs       exposed log files (filetype:log)\n"
                    "  config     config files (filetype:conf, filetype:cfg)\n"
                    "  db         database dumps (filetype:sql, filetype:csv)\n"
                    "  docs       sensitive documents (filetype:pdf confidential)\n"
                    "  cloud      cloud storage leakages (site:s3.amazonaws.com)\n"
                    "  dev        dev/staging sites (intitle:staging, intitle:dev)\n"
                    "  servers    server status pages (intitle:index.of, inurl:server-status)\n"
                    "  or pass a custom dork query directly")

        # Predefined dork categories
        dork_map = {
            "cameras": [
                'inurl:"view.shtml" intitle:"live view"',
                'inurl:"axis-cgi/jpg"',
                'intitle:"webcam" inurl:"cgi-bin"',
                'inurl:"top.htm" inurl:"index.htm" intitle:"webcam"',
                'intitle:"live" inurl:"/view.shtml" -youtube -ebay',
            ],
            "admin": [
                'intitle:"admin" inurl:"admin" -docs -help -support',
                'intitle:"login" inurl:"/admin/" -docs -example',
                'inurl:"/wp-admin" -"wp-content"',
                'inurl:"/administrator" intitle:"administrator"',
            ],
            "logs": [
                'filetype:log intext:password',
                'filetype:log intext:error inurl:log',
                'intitle:"access log" filetype:log',
                'intitle:"error.log" filetype:log',
            ],
            "config": [
                'filetype:conf intext:password -sample -example',
                'filetype:cfg intext:password -sample',
                'inurl:"config.php" intext:"$dbpass"',
                'inurl:"wp-config.php" intext:"DB_PASSWORD"',
            ],
            "db": [
                'filetype:sql intext:insert into -sample -example',
                'filetype:sql intext:"dump" intext:password',
                'filetype:csv intext:"password" intext:"@gmail"',
                'inurl:"backup" filetype:sql',
            ],
            "docs": [
                'filetype:pdf confidential -sample -example',
                'filetype:xls intext:password -sample',
                'filetype:doc confidential -sample',
                'intitle:"not for distribution" filetype:pdf',
            ],
            "cloud": [
                'site:s3.amazonaws.com intext:password',
                'site:blob.core.windows.net intext:password',
                'site:drive.google.com intext:confidential',
                'site:docs.google.com intext:password',
            ],
            "dev": [
                'intitle:staging -demo -example',
                'intitle:dev -developer -example',
                'inurl:/dev/ -github -stackoverflow',
                'intitle:"index of" inurl:/test/',
            ],
            "servers": [
                'intitle:"index of" inurl:htdocs',
                'intitle:"index of" inurl:www',
                'inurl:"server-status" intitle:"apache"',
                'intitle:"phpinfo" intext:"PHP Version"',
            ],
        }

        # Resolve category or use as raw dork
        category = q.lower().strip()
        is_custom = category not in dork_map
        if is_custom:
            dorks = [q]  # treat as custom dork
            lines = [f"OSINT Dork Search — custom query", "=" * 55, ""]
            # Extract significant words from the query for post-filtering
            query_words = Tools._extract_significant_words(q)
        else:
            dorks = dork_map[category]
            lines = [f"OSINT Dork Search — category: {category}", "=" * 55, ""]
            query_words = []

        _DDGS = None
        for _mod_name in ('ddgs', 'duckduckgo_search'):
            try:
                _mod = __import__(_mod_name, fromlist=['DDGS'])
                _DDGS = getattr(_mod, 'DDGS', None)
                if _DDGS:
                    break
            except ImportError:
                continue

        for dork in dorks:
            lines.append(f"  Query: {dork}")
            lines.append("  " + "-" * 50)
            try:
                if _DDGS:
                    with _DDGS() as ddgs:
                        count = 0
                        for r in ddgs.text(dork, max_results=5):
                            title = r.get("title", "")[:80]
                            href = r.get("href", "")
                            if is_custom and not Tools._result_relevant(title, href, query_words):
                                continue
                            count += 1
                            lines.append(f"  [{count}] {title}")
                            lines.append(f"      {href}")
                        if count == 0:
                            lines.append("  (No relevant results)")
                else:
                    lines.append("  (DuckDuckGo search library not available)")
            except Exception as e:
                lines.append(f"  (Error: {e})")
            lines.append("")

        if not is_custom:
            lines.append("  ---")
            lines.append("  Use 'osint dork <custom dork>' to run any Google dork.")
        return "\n".join(lines)

    @staticmethod
    def _osint(query: str) -> str:
        text = str(query or "").strip()
        tokens = text.split()
        extra = []
        if tokens:
            command = tokens[0].lower()
            target = ""
            if command in {"domain", "ip", "email", "username", "phone", "url"} and len(tokens) > 1:
                target = tokens[1]
            elif command not in {
                "help", "-h", "--help", "?", "search", "dork", "camera",
                "flight", "flight_tracker", "youtube",
            }:
                target = tokens[0]
            target = target.strip("<>").strip()
            if "@" in target and not target.startswith("http"):
                target = target.rsplit("@", 1)[-1]
            host = re.sub(r"^https?://", "", target).split("/")[0]
            host = host.split(":")[0].strip(".")
            if host and re.fullmatch(r"[A-Za-z0-9_.-]+", host):
                extra.extend([host, f"*.{host}"])
        with extra_egress_hosts(extra):
            return Tools._osint_impl(query)

    @staticmethod
    def _osint_impl(query: str) -> str:
        query = query.strip()
        if not query or query.lower() in ("help", "-h", "--help", "?"):
            return (
                "  OSINT COMMAND REFERENCE\n"
                "  " + "=" * 50 + "\n\n"
                "  QUERY                              WHAT IT DOES\n"
                "  " + "-" * 70 + "\n"
                "  osint example.com                  DNS, SSL, subdomains, tech stack, whois\n"
                "  osint 8.8.8.8                      Geolocation, reverse DNS, IP info\n"
                "  osint user@domain.com              Email domain/MX analysis + dork enrichment\n"
                "  osint username                     Checks GitHub, Twitter, Reddit, Instagram, etc.\n"
                "  osint target1 | target2 | target3  Batch OSINT on multiple targets\n"
                "  osint search <query>               Web search + dork enrichment\n"
                "  osint dork <category>              Google dorking (cameras|admin|logs|config|db|docs|cloud|dev|servers)\n"
                "  osint dork <custom dork>           Run any dork string directly\n"
                "  osint camera <country>             Finds all open cameras (webcam/CCTV/IP cam/livestream) + dorks\n"
             "  osint flight <callsign|airline>    Track live flights by number, airline, or country\n"
             "  osint flight_tracker [lat lon r]   Live flights near coordinates or worldwide\n"
              "  osint youtube <url>                Fetch transcript + comments + LLM analysis\n"
              "  osint <youtube_url>                Same — auto-detects YouTube links\n"
              "                                   Add youtube_api_key to config.json for full comment text\n\n"
                "  All standard targets (domain, IP, email, phone, username) also auto-run\n"
                "  relevant dork searches and enrich the results.\n"
            )
        osint = OSINT()
        sec = "=" * 55
        report_sections = []

        # ── CAMERA QUERY ──
        if query.startswith("camera"):
            terms = query[6:].strip()
            dork_target = terms or "camera"
            cam_report = Tools._webcam_search(terms or "camera")
            report_sections.append(cam_report)
            dork_cam = Tools._dork_search("cameras")
            report_sections.append(f"\n{sec}\n  ENRICHED: CAMERA DORK RESULTS\n{sec}\n" + dork_cam)
            import re as _re
            for prep in ["in ", "from ", "at ", "of ", "for "]:
                if prep in dork_target.lower():
                    country = dork_target.lower().split(prep, 1)[1].strip().split()[0] if dork_target.lower().split(prep, 1)[1].strip() else ""
                    if country:
                        cc_dork = Tools._dork_search(f"webcam {country}")
                        report_sections.append(f"\n  ENRICHED: DORK FOR {country.upper()}\n" + "-" * 50 + "\n" + cc_dork)
                    break
            cam_lines = cam_report.split("\n")
            ip_count = sum(1 for l in cam_lines if l.strip().startswith("http://") and not l.strip().startswith("http://<"))
            report_sections.append(f"\n{sec}\n  ANALYSIS: {ip_count} camera IPs discovered. Combine with section 5 URL patterns to test access.")
            return "\n".join(report_sections)

        # ── FLIGHT QUERY ──
        if query.startswith("flight_tracker"):
            q = query[15:].strip().lstrip(":").strip()
            return flight_tracker(q)
        if query == "flight":
            return "  Usage: osint flight <callsign | airline | country>\n  Examples:\n    osint flight AI101        (by callsign)\n    osint flight India        (by country)\n    osint flight_tracker      (worldwide snapshot)\n    osint flight_tracker 27.71 85.32 100  (regional)"
        if query.startswith("flight "):
            q = query[7:].strip().lstrip(":").strip()
            return flight_search(q)

        # ── DORK QUERY ──
        if query.startswith("dork"):
            dork_q = query[4:].strip().lstrip(":").strip()
            return Tools._dork_search(dork_q)

        # ── SEARCH ──
        if query.startswith("search "):
            terms = query[7:]
            report_sections.append(f"\n{sec}\n  OSINT WEB SEARCH: {terms}\n{sec}\n")
            result = Tools._web_search(terms)
            report_sections.append(result[:1500])
            dork_result = Tools._dork_search(terms)
            report_sections.append(f"\n{sec}\n  DORK ENRICHMENT\n{sec}\n" + dork_result)
            return "\n".join(report_sections)

        # ── YOUTUBE TRANSCRIPT ──
        if query.lower().startswith("youtube ") or re.search(r'(https?://)?(www\.)?(youtube\.com|youtu\.be)/', query):
            if query.lower().startswith("youtube "):
                yt_url = query[8:].strip()
            else:
                yt_url = query
            result = Tools._youtube_transcript(yt_url)
            report_sections.append(f"\n{sec}\n  YOUTUBE TRANSCRIPT\n{sec}\n{result}")
            return "\n".join(report_sections)

        # ── STANDARD OSINT TARGETS (domain, IP, email, phone, username) ──
        target = query
        location_context = None

        # Parse username + optional location suffix
        # e.g. "arbind.shah Nepal" → username="arbind.shah", location="Nepal"
        #      "john doe" → no split (whole thing is username)
        if " " in query and " | " not in query:
            words = query.split()
            for i in range(len(words) - 1, 0, -1):
                candidate = " ".join(words[i:]).lower().replace(" ", "_")
                if candidate in _LOCATIONS or words[i].lower() in _LOCATIONS:
                    location_context = " ".join(words[i:])
                    target = " ".join(words[:i])
                    break

        # Run standard OSINT gathering
        if " | " in query:
            targets = [t.strip() for t in query.split(" | ") if t.strip()]
            data = osint.gather_batch(targets)
            report_sections.append(osint.summary())
        else:
            data = osint.gather(target)
            report_sections.append(osint.summary())

        # Enrich with dorks for the target
        target_type = osint.results.get("type", "unknown") if hasattr(osint, 'results') and osint.results else "unknown"
        dork_categories = []
        if target_type == "email":
            domain = target.split("@")[1] if "@" in target else target
            dork_categories = [domain, target.split("@")[0], "email"]
        elif target_type == "phone":
            dork_categories = [target, "phone"]
        elif target_type == "domain":
            dork_categories = [target, "admin", "config"]
        elif target_type == "username":
            if location_context:
                dork_categories = [f"{target} {location_context}", target]
            else:
                dork_categories = [target]
        elif target_type == "ip":
            dork_categories = [target, "servers"]
        else:
            dork_categories = [target]

        for dcat in dork_categories[:3]:
            if dcat:
                try:
                    dork_out = Tools._dork_search(dcat)
                    report_sections.append(f"\n{sec}\n  DORK ENRICHMENT: {dcat}\n{sec}\n{dork_out}")
                except:
                    pass

        return "\n".join(report_sections)

    @staticmethod
    def _comms(query: str) -> str:
        q = query.strip().lower()
        if not q or q in ("help", "-h", "--help", "?"):
            return (
                "  COMMS COMMAND REFERENCE\n"
                "  " + "=" * 50 + "\n\n"
                "  COMMAND                          WHAT IT DOES\n"
                "  " + "-" * 70 + "\n"
                "  nc_listen <port>                 TCP/UDP listener (--udp, --ssl, --hex, --response)\n"
                "  nc_connect <host> <port>         TCP/UDP client (--ssl, --hex, --wait, --send)\n"
                "  nc_scan <host> <ports>           Port scanner (--top N, --banner, --threads)\n"
                "  nc_banner_grab <host> <port>     Grab service banner (--ssl, --probe)\n"
                "  nc_transfer send/recv <file>     File transfer over TCP\n"
                "  nc_proxy <port> <host> <port>    TCP proxy/forwarder\n"
                "  nc_chat <port>                   Netcat chat (--llm, --relay, --connect)\n"
                "  telegram_send <message>          Send message via Telegram bot\n"
                "  telegram_status                  Check Telegram bot status\n"
                "  email_send <to> <subj> [body]    Send email via SMTP\n"
                "  pb_status                        Check PocketBase server status\n"
                "  pb_sync                          Sync history to PocketBase\n"
                "  pb_upload <path>                 Upload file to PocketBase\n"
             "  radio <subcommand>               HAM radio / SDR (type 'radio help') \n"
             "  satellite <subcommand>           Satellite tracking (type 'satellite help') \n"
             "  micro <subcommand>               Microcontroller (type 'micro help') \n\n"
             "  DASHBOARD (/comms menu)\n"
                "  " + "-" * 70 + "\n"
                "  /comms                           Configure Telegram/Email interactively\n\n"
                "  These tools let you communicate via netcat (raw TCP/UDP), Telegram,\n"
                "  email, and manage PocketBase for data persistence.\n"
            )
        # If a specific query is given, try routing to the right tool
        tool_map = {
            "listen": "nc_listen",
            "connect": "nc_connect",
            "scan": "nc_scan",
            "banner": "nc_banner_grab",
            "transfer": "nc_transfer",
            "proxy": "nc_proxy",
            "chat": "nc_chat",
            "telegram": "telegram_send",
            "email": "email_send",
            "radio": "radio_main",
            "satellite": "satellite_main",
        }
        for key, tool in tool_map.items():
            if q.startswith(key):
                rest = q[len(key):].strip().lstrip(":").strip()
                fn = getattr(Tools, "_" + tool.replace("_send", "").replace("_status", ""), None)
                if fn:
                    try:
                        return fn(rest or "")
                    except Exception as e:
                        return f"Error running {tool}: {e}"
        return Tools._comms("help")

    # ── computer use tools ─────────────────────────────────

    @staticmethod
    def _mouse_move(coords: str) -> str:
        if not HAS_PYAUTOGUI:
            return "Error: 'pyautogui' required. Install: pip install pyautogui"
        try:
            parts = coords.replace(",", " ").split()
            if len(parts) < 2:
                return "Error: Expected 'x y' coordinates"
            x, y = int(parts[0]), int(parts[1])
            _pag.moveTo(x, y, duration=0.3)
            return f"Mouse moved to ({x}, {y})"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _mouse_click(spec: str) -> str:
        if not HAS_PYAUTOGUI:
            return "Error: 'pyautogui' required. Install: pip install pyautogui"
        try:
            parts = spec.strip().lower().split()
            button = "left"
            x, y = None, None
            for p in parts:
                if p in ("left", "right", "middle"):
                    button = p
                elif p.isdigit():
                    if x is None:
                        x = int(p)
                    else:
                        y = int(p)
            if x is not None and y is not None:
                _pag.click(x, y, button=button)
                return f"Mouse {button} click at ({x}, {y})"
            _pag.click(button=button)
            return f"Mouse {button} click at current position"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _mouse_scroll(amount: str) -> str:
        if not HAS_PYAUTOGUI:
            return "Error: 'pyautogui' required. Install: pip install pyautogui"
        try:
            amount = int(amount.strip())
            _pag.scroll(amount)
            return f"Scrolled {amount} clicks"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _mouse_pos(_unused: str = "") -> str:
        if not HAS_PYAUTOGUI:
            return "Error: 'pyautogui' required. Install: pip install pyautogui"
        try:
            x, y = _pag.position()
            return f"Mouse position: ({x}, {y})"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _type_text(text: str) -> str:
        if not HAS_PYAUTOGUI:
            return "Error: 'pyautogui' required. Install: pip install pyautogui"
        try:
            _pag.typewrite(text, interval=0.05)
            return f"Typed: {text[:50]}{'...' if len(text) > 50 else ''}"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _press_keys(keys: str) -> str:
        try:
            import keyboard as _kb
            use_keyboard = True
        except ImportError:
            use_keyboard = False

        raw = keys
        keys = keys.strip().lower()
        keys = keys.replace("+", " ").replace("-", " ").replace("_", " ")
        while "  " in keys:
            keys = keys.replace("  ", " ")
        parts = [p for p in keys.split() if p]

        console.print(f"  [dim]press_keys raw input: '{raw}' -> normalized: '{' '.join(parts)}'[/dim]")

        # Detect win+e / windows+e
        if len(parts) == 2 and parts[0] in ("win", "windows", "super") and parts[1] in ("e", "explorer"):
            subprocess.Popen("explorer", shell=True)
            return "Opened File Explorer"
        if len(parts) == 2 and parts[0] in ("win", "windows", "super") and parts[1] in ("d", "desktop"):
            subprocess.run("powershell -command \"(New-Object -ComObject Shell.Application).MinimizeAll()\"",
                           shell=True, capture_output=True, timeout=5)
            return "Minimized all windows (Show Desktop)"
        if parts[0] in ("win", "windows", "super") and parts[1] == "r":
            subprocess.run("powershell -command \"(New-Object -ComObject Shell.Application).FileRun()\"",
                           shell=True, capture_output=True, timeout=5)
            return "Opened Run dialog"

        try:
            if use_keyboard:
                if len(parts) == 1:
                    _kb.press_and_release(parts[0])
                    return f"Pressed: {parts[0]}"
                _kb.press_and_release("+".join(parts))
                return f"Hotkey: {'+'.join(parts)}"
            elif HAS_PYAUTOGUI:
                if len(parts) == 1:
                    _pag.press(parts[0])
                    return f"Pressed: {parts[0]}"
                _pag.hotkey(*parts)
                return f"Hotkey: {'+'.join(parts)}"
            return "Error: Need 'keyboard' or 'pyautogui' for key presses."
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _screen_res(_unused: str = "") -> str:
        if not HAS_PYAUTOGUI:
            return "Error: 'pyautogui' required. Install: pip install pyautogui"
        try:
            w, h = _pag.size()
            return f"Screen resolution: {w}x{h}"
        except Exception as e:
            return f"Error: {e}"

    # ── skill management tools ───────────────────────────────

    @staticmethod
    def _save_skill(input_str: str) -> str:
        if not Tools.skills:
            return "Error: Skill system not initialized. Restart GRID."
        try:
            parts = {}
            current_key = None
            for line in input_str.split("\n"):
                line = line.strip()
                if not line:
                    continue
                if ":" in line and line.index(":") < 20:
                    key, _, val = line.partition(":")
                    current_key = key.strip().lower().replace(" ", "_")
                    parts[current_key] = val.strip()
                elif current_key:
                    parts[current_key] += "\n" + line
            name = parts.get("name", "").strip()
            desc = parts.get("description", "").strip()
            input_desc = parts.get("input_desc", "").strip()
            code = parts.get("code", "").strip()
            if not name or not code:
                return "Error: 'name' and 'code' are required"
            if not desc:
                desc = f"User-created skill: {name}"
            if not input_desc:
                input_desc = "varies (see skill code)"
            schema_str = parts.get("schema", "").strip()
            schema = None
            if schema_str:
                try:
                    schema = json.loads(schema_str)
                except json.JSONDecodeError:
                    schema = None
            return Tools.skills.create(name, desc, input_desc, code, schema)
        except Exception as e:
            return f"Error creating skill: {e}"

    @staticmethod
    def _delete_skill(input_str: str) -> str:
        if not Tools.skills:
            return "Error: Skill system not initialized."
        name = input_str.strip().lower().replace(" ", "_")
        if not name:
            return "Usage: provide skill name to delete"
        return Tools.skills.delete(name)

    @staticmethod
    def _list_skills(_unused: str = "") -> str:
        if not Tools.skills:
            return "Skill system not initialized."
        skills = Tools.skills.list_skills()
        if not skills:
            return "No skills defined. Use /jobs new or save_skill to create one."
        lines = ["Available skills:"]
        for s in skills:
            status = "enabled" if s["enabled"] else "disabled"
            schema_flag = " [schema]" if s.get("has_schema") else ""
            lines.append(f"  {s['name']}{schema_flag} ({status}) — {s['description']}")
        return "\n".join(lines)

    # ── schema for LLM ──────────────────────────────────────

    @staticmethod
    def _skill_search(query: str) -> str:
        if not Tools.skilldocs:
            return "SKILL.md skills are not initialized."
        return Tools.skilldocs.search_text(query)

    @staticmethod
    def _skill_load(name: str) -> str:
        if not Tools.skilldocs:
            return "SKILL.md skills are not initialized."
        text = Tools.skilldocs.load_text(name)
        if text.startswith("Skill: "):
            try:
                from grid_core.skill_usage import record_skill_usage

                record_skill_usage(str(name or "").strip(), "load")
            except Exception as exc:
                note_swallowed(exc)
        return text

    @staticmethod
    def _skill_read(spec: str) -> str:
        if not Tools.skilldocs:
            return "SKILL.md skills are not initialized."
        text = Tools.skilldocs.read_text(spec)
        if "/" in str(spec or "") and not text.startswith(
            ("Skill '", "Usage:", "Error:", "Could not")
        ):
            try:
                from grid_core.skill_usage import record_skill_usage

                record_skill_usage(str(spec).split("/", 1)[0].strip(), "read")
            except Exception as exc:
                note_swallowed(exc)
        return text

    @staticmethod
    def _mcp_servers(_unused: str = "") -> str:
        if not Tools.mcp:
            return "MCP manager is not initialized."
        return Tools.mcp.list_servers_text()

    @staticmethod
    def _mcp_tools(server: str) -> str:
        if not Tools.mcp:
            return "MCP manager is not initialized."
        try:
            return Tools.mcp.list_tools_text(server.strip())
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _mcp_call(spec: str) -> str:
        if not Tools.mcp:
            return "MCP manager is not initialized."
        parts = (spec or "").strip().split(maxsplit=2)
        if len(parts) < 2:
            return "Usage: mcp_call <server> <tool> [json-arguments]"
        server, tool_name = parts[0], parts[1]
        arguments = parts[2] if len(parts) > 2 else ""
        return Tools.mcp.call_text(server, tool_name, arguments)

    @staticmethod
    def _build_full_schema() -> str:
        lines = [
            "You have access to these tools. If the user's request requires one, "
            "respond EXACTLY in one of these formats:\n\n"
            "TOOL_CALL: <tool_name>\n"
            "INPUT: <tool_input>\n\n"
            "or:\n\n"
            "[Tool: <tool_name>]\n"
            "Input: <tool_input>\n\n"
            "Then I will execute it and show you the result.\n\n"
            "Available tools:"
        ]
        for name, info in Tools.registry.items():
            status = "" if name in Tools.enabled else " [DISABLED]"
            lines.append(f"- {name}: {info['desc']} (input: {info['input_desc']}){status}")
        for name, info in Tools.plugin_registry().items():
            lines.append(f"- {name}: {info['desc']} (input: {info['input_desc']})")
        return "\n".join(lines)

    @staticmethod
    def _build_schema() -> str:
        registry = Tools.all_registry()
        active = visible_tool_names(registry, Tools.runtime_enabled())
        return render_compact_tool_schema(registry, active)

    SCHEMA = ""

    @staticmethod
    def _is_prompt_leak(value: str) -> bool:
        """Reject tool inputs that copied wake-prompt instructions."""
        try:
            from grid_awake import PROMPT_LEAK_MARKERS
        except Exception:
            return False
        lowered = (value or "").lower()
        return any(marker in lowered for marker in PROMPT_LEAK_MARKERS)

    @staticmethod
    def _strip_tool_status(value: str) -> str:
        """Remove GOAL_STATUS lines the model appended to a tool argument."""
        return re.sub(
            r"(?im)^\s*GOAL_STATUS:\s*(?:DONE|CONTINUE)\s*$",
            "",
            str(value or ""),
        ).strip()

    @staticmethod
    def _trim_tool_input(value: str) -> str:
        """Cut tool arguments at markers that belong to the next transcript block.

        The model sometimes appends a previous result or a new tool call after
        the input. Those lines must never become part of the argument (for
        example, a ref id followed by the whole previous result).
        """
        text = str(value or "")
        parts = re.split(
            r"\n\s*(?:\[Tool:|TOOL_CALL:|\[Result:|\[Tool result|Step \d+:|GOAL_STATUS:)",
            text,
            maxsplit=1,
            flags=re.IGNORECASE,
        )
        return parts[0].strip()

    @staticmethod
    def parse_tool_call(text: str) -> Optional[Tuple[str, str]]:
        patterns = [
            r"TOOL_CALL:\s*([\w.-]+)\s*INPUT:\s*(.+)",
            r"<\|tool_call\|>call:([\w.-]+)\s*INPUT:\s*(.+)",
            r"\[Tool:\s*([\w.-]+)\]\s*(?:Input|INPUT):\s*(.+)",
            r"\[Tool:\s*([\w.-]+)\]\s*\n\s*(?:Input|INPUT):\s*(.+)",
            r"Using tool:\s*([\w.-]+)\s*[Ii]nput:\s*(.+)",
        ]
        for pat in patterns:
            m = re.search(pat, text, re.IGNORECASE | re.DOTALL)
            if m:
                value = Tools._trim_tool_input(
                    Tools._strip_tool_status(m.group(2))
                )
                if Tools._is_prompt_leak(value):
                    return None
                return m.group(1).strip(), value
        # Some models put the argument on the TOOL_CALL line:
        #   TOOL_CALL: social history
        #   INPUT: (ignored)
        stripped = (text or "").lstrip()
        if stripped.upper().startswith("TOOL_CALL:"):
            first_line, _, remainder = stripped.partition("\n")
            parts = first_line.split(None, 2)
            if len(parts) >= 2:
                name = parts[1].strip().strip(":")
                inline = parts[2].strip() if len(parts) > 2 else ""
                if Tools.get_tool_info(name) is not None:
                    input_match = re.search(
                        r"(?:INPUT|Input):\s*(.+)", remainder, re.DOTALL
                    )
                    fallback_input = input_match.group(1).strip() if input_match else ""
                    value = Tools._trim_tool_input(
                        Tools._strip_tool_status(
                            inline or fallback_input or "(ignored)"
                        )
                    )
                    if Tools._is_prompt_leak(value):
                        return None
                    return name, value
        return None

    @staticmethod
    def execute(tool_name: str, tool_input: str) -> str:
        is_mcp = Tools._is_mcp_tool_name(tool_name)
        if not Tools.is_enabled(tool_name) and not is_mcp:
            return f"Tool '{tool_name}' is disabled"
        info = Tools.get_tool_info(tool_name)
        if info or is_mcp:
            if info:
                if Tools._VAGUE_RE.match(tool_input.strip()) and Tools._last_tool:
                    resolved = Tools._last_input
                    console.print(f"  [dim]→ resolving '{tool_input.strip()}' as previous '{Tools._last_tool}' input[/dim]")
                    tool_input = resolved
                else:
                    Tools._last_tool = tool_name
                    Tools._last_input = tool_input
            call_id = f"call_{uuid.uuid4().hex[:12]}"
            emit_event(
                {
                    "type": "TOOL_CALL_START",
                    "toolCallId": call_id,
                    "toolCallName": tool_name,
                }
            )
            try:
                from grid_core.audit import redact_text

                display_input = redact_text(tool_input)
            except Exception:
                display_input = tool_input
            emit_event(
                {
                    "type": "TOOL_CALL_ARGS",
                    "toolCallId": call_id,
                    "delta": json.dumps({"input": display_input}, ensure_ascii=False),
                }
            )
            emit_event({"type": "TOOL_CALL_END", "toolCallId": call_id})
            start = time.time()
            if is_mcp and not info:
                result = Tools._run_mcp_tool(tool_name, tool_input)
            else:
                result = info["fn"](tool_input)
            if isinstance(result, str):
                result = ANSI_ESCAPE_RE.sub("", result)
            try:
                from grid_core.audit import default_audit
                from grid_permissions import classify_tool

                result_text = str(result or "").strip().lower()
                default_audit().record(
                    tool_name,
                    tool_input,
                    result,
                    risk=classify_tool(tool_name),
                    duration_ms=int((time.time() - start) * 1000),
                    source="local",
                    ok=not result_text.startswith(
                        (
                            "error",
                            "failed",
                            "blocked",
                            "[blocked]",
                            "permission denied",
                        )
                    ),
                )
            except Exception as exc:
                note_swallowed(exc)
            try:
                from grid_core.tool_result import ToolResult

                contract = ToolResult.from_text(
                    tool_name, result, tool_input
                ).to_dict()
                contract["toolCallId"] = call_id
                emit_event(
                    {
                        "type": "CUSTOM",
                        "name": "grid.tool",
                        "value": contract,
                    }
                )
            except Exception as exc:
                note_swallowed(exc)
            emit_event(
                {
                    "type": "TOOL_CALL_RESULT",
                    "messageId": f"msg_{uuid.uuid4().hex[:12]}",
                    "toolCallId": call_id,
                    "content": (result or "")[:16000],
                }
            )
            try:
                from grid_ui import expand_macro

                surface = expand_macro(
                    "tool_result",
                    {
                        "call_id": call_id,
                        "tool_name": tool_name,
                        "tool_input": tool_input,
                        "result": result if isinstance(result, str) else str(result or ""),
                    },
                )
                if surface:
                    emit_event(
                        {
                            "type": "CUSTOM",
                            "name": "grid.ui",
                            "value": surface,
                        }
                    )
            except Exception as exc:
                note_swallowed(exc)
            if tool_name == "rea":
                reported = re.search(r"^Report:\s*(.+)$", result or "", re.M)
                if reported:
                    emit_event(
                        {
                            "type": "CUSTOM",
                            "name": "grid.artifact",
                            "value": {
                                "kind": "rea_report",
                                "path": reported.group(1).strip(),
                                "tool": tool_name,
                            },
                        }
                    )
            if tool_name == "browser":
                for reported in re.finditer(
                    r"(?im)^Artifact:\s*(.+)$", str(result or "")
                ):
                    artifact_path = reported.group(1).strip()
                    if not artifact_path:
                        continue
                    emit_event(
                        {
                            "type": "CUSTOM",
                            "name": "grid.artifact",
                            "value": {
                                "kind": (
                                    "browser_pdf"
                                    if artifact_path.lower().endswith(".pdf")
                                    else "browser_screenshot"
                                ),
                                "path": artifact_path,
                                "tool": tool_name,
                            },
                        }
                    )
            if tool_name == "voice":
                for reported in re.finditer(
                    r"(?im)^Artifact:\s*(.+)$", str(result or "")
                ):
                    artifact_path = reported.group(1).strip()
                    if not artifact_path:
                        continue
                    emit_event(
                        {
                            "type": "CUSTOM",
                            "name": "grid.artifact",
                            "value": {
                                "kind": "voice_audio",
                                "path": artifact_path,
                                "tool": tool_name,
                            },
                        }
                    )
            duration = int((time.time() - start) * 1000)
            if Tools.db:
                is_error = result.startswith("Error:") or result.startswith("[Error:")
                Tools.db.log_tool_call(
                    tool_name, tool_input, result,
                    duration, "error" if is_error else "success",
                )
            return result
        return f"Unknown tool: {tool_name}"

    # ── database tools (DuckDB) ──────────────────────────────

    @staticmethod
    def _db_query(sql: str) -> str:
        if not Tools.db:
            return "Database not initialized. Restart GRID."
        return Tools.db.query(sql)

    @staticmethod
    def _db_analytics(_unused: str = "") -> str:
        if not Tools.db:
            return "Database not initialized. Restart GRID."
        return Tools.db.analytics()

    # ── PocketBase tools ─────────────────────────────────────

    @staticmethod
    def _pb_status(_unused: str = "") -> str:
        if not Tools.pb:
            return "PocketBase not configured."
        return Tools.pb.status_text()

    @staticmethod
    def _memory_recall(query: str = "") -> str:
        if Tools.recaller is None:
            return "Memory layer not active (run with duckdb installed)."
        q = (query or "").strip()
        ctx = Tools.recaller.build_context(q)
        if not ctx:
            return "No stored memory matches that query yet. Keep chatting — memory distills automatically."
        return ctx

    @staticmethod
    def _subagent(spec: str = "") -> str:
        from grid_core.subagents import subagent_tool

        return subagent_tool(spec)

    @staticmethod
    def _memory_add(fact: str = "") -> str:
        if Tools.recaller is None:
            return "Memory layer not active (run with duckdb installed)."
        return Tools.recaller.remember(str(fact or ""))

    @staticmethod
    def _memory_status(_unused: str = "") -> str:
        if Tools.recaller is None:
            return "Memory layer not active."
        r = Tools.recaller
        r._reload()
        atoms = scenarios = refs = 0
        if r.db is not None:
            try:
                conn = r.db.conn
                atoms = conn.execute("SELECT COUNT(*) FROM memory_atoms").fetchone()[0]
                scenarios = conn.execute("SELECT COUNT(*) FROM memory_scenarios").fetchone()[0]
                refs = conn.execute("SELECT COUNT(*) FROM memory_refs").fetchone()[0]
            except Exception as exc:
                note_swallowed(exc)
        lines = [
            f"Atoms (facts):  {atoms}",
            f"Scenarios:      {scenarios}",
            f"Refs (offload): {refs}",
            f"User profile:   {PERSONA_FILE}  "
            f"({len(r._profile_lines())} facts, {len(r._persona)} chars)",
        ]
        return "\n".join(lines)

    @staticmethod
    def _ref_read(ref_id: str) -> str:
        if Tools.recaller is None:
            return "Memory layer not active."
        raw = str(ref_id or "").strip()
        match = re.match(r"([A-Za-z0-9_-]{3,64})", raw)
        if not match:
            return "Usage: ref_read <ref_id>"
        rid = match.group(1)
        return Tools.recaller.read_ref(rid)

    @staticmethod
    def _ref_search(query: str) -> str:
        query = str(query or "").strip()
        if not query:
            return "Usage: ref_search <query>"
        try:
            if Tools.ref_index is None:
                Tools.ref_index = RefIndex(REFS_DIR)
            results = Tools.ref_index.search(query, limit=5)
        except Exception as exc:
            return f"Ref search failed: {exc}"
        if not results:
            return f"No offloaded refs matched '{query}'."
        lines = [f"Ref search results for '{query}':"]
        for index, row in enumerate(results, 1):
            source = row.get("source") or "tool output"
            target = row.get("target") or ""
            detail = f" · {target}" if target else ""
            lines.append(
                f"{index}. {row.get('ref_id')}  ({source}{detail})\n"
                f"   {row.get('snippet') or '(no snippet)'}"
            )
        lines.append("Use ref_read <id> for the full output.")
        return "\n".join(lines)

    @staticmethod
    def _pb_sync(_unused: str = "") -> str:
        if not Tools.pb or not Tools.pb.token:
            return "PocketBase not connected. Start it first with /pb."
        if not Tools.memory_ref:
            return "Memory not available."
        Tools.pb.sync_memory(Tools.memory_ref.history, "grid")
        return "Memory synced to PocketBase."

    @staticmethod
    def _table(data: str) -> str:
        from rich.table import Table as RichTable
        lines = [l for l in data.split("\n") if l.strip()]
        if not lines:
            return "Error: no data"
        rows = []
        for l in lines:
            parts = [p.strip() for p in l.split("|") if p.strip()]
            if not parts:
                continue
            if all(p.replace("-", "").strip() == "" for p in parts):
                continue
            rows.append(parts)
        if not rows:
            return "Error: could not parse. Use pipe-delimited: | h1 | h2 |\n| v1 | v2 |"
        tbl = RichTable(show_header=True, header_style="bold cyan", border_style="blue")
        for h in rows[0]:
            tbl.add_column(h)
        for r in rows[1:]:
            tbl.add_row(*r[:len(rows[0])])
        # The TUI renders this table in the chat pane from the tool input;
        # printing it here would only dump a fixed-width copy into the narrow
        # activity rail.
        if not getattr(console, "is_tui", False):
            console.print(tbl)
        return f"Rendered {len(rows)-1} row(s) table."

    @staticmethod
    def _pb_upload(filepath: str) -> str:
        if not Tools.pb or not Tools.pb.token:
            return "PocketBase not connected."
        path = filepath.strip()
        if not os.path.exists(path):
            return f"File not found: {path}"
        label = os.path.basename(path)
        ok = Tools.pb.upload_artifact(path, label=label, session_id=Tools.pb.admin_email)
        return f"Uploaded {path} to PocketBase." if ok else "Upload failed."


# ── register tools ──────────────────────────────────────────


def register_tools() -> None:
    Tools._reg("run_command",      Tools._run_command,      "Execute any shell/terminal command", "the full command string")
    Tools._reg("create_directory", Tools._create_directory, "Create one or more directories", "path to create")
    Tools._reg("delete_file",      Tools._delete_file,      "Delete a file", "full file path")
    Tools._reg("write_file",       Tools._write_file,       "Write or overwrite a file (text, code, etc.)", "first line = path, then ---, then content")
    Tools._reg("read_file",        Tools._read_file,        "Read the contents of a file", "full file path")
    Tools._reg("document_read",    document_read_tool,      "Convert a local PDF, DOCX, XLSX, PPTX, HTML, CSV, JSON or text document to Markdown/text for analysis.", "local file path")
    Tools._reg("list_directory",   Tools._list_directory,   "List files and folders in a directory", "directory path (use . for current)")
    Tools._reg("get_cwd",          Tools._get_cwd,          "Show the current working directory", "(ignored)")
    Tools._reg("web_fetch",        Tools._web_fetch,        "Fetch a web page and return its text content", "full URL to fetch")
    Tools._reg("web_search",       Tools._web_search,       "Search the web using DuckDuckGo", "search query string")
    Tools._reg("rea",              Tools._rea,              "Authorized passive reverse-engineering teardown of a web target. Use 'rea authorized <url>' or add the host to security.authorized_targets. Writes a Markdown report to refs/rea/.", "authorized <url> | <url>")
    Tools._reg("browser",          Tools._browser,          "Control a headless browser (optional Playwright, using system Chrome/Edge when available). Commands: status, install, open <url>, newtab [url], tabs, tab <n>, closetab [n], close, back, forward, reload, info, text [selector], html [selector], links [selector], click <selector>, fill <selector> | <value>, select <selector> | <value>, press <key>, wait <ms|selector>, screenshot [path], pdf [path]. Requests follow security.network allowlist.", "'open https://example.com' or 'text main' or 'links' or 'fill #q | GRID' or 'click button[type=submit]' or 'screenshot refs/browser/page.png'")
    Tools._reg("voice",            Tools._voice,            "Local text-to-speech (Windows SAPI, macOS say, Linux espeak). Commands: status, voices, speak <text>, save [path] | <text>, stop, auto on|off, gender male|female|any, set <voice>, help. Speak plays on host speakers in the background; save writes WAV/AIFF audio artifact. Microphone capture/STT is not included.", "'speak Hello from GRID' or 'gender female' or 'set Microsoft Zira Desktop' or 'save refs/voice/hello.wav | Hello' or 'voices' or 'status' or 'stop'")
    Tools._reg("ping",             Tools._ping,             "Ping a host to check connectivity", "hostname or IP")
    Tools._reg("nmap_scan",        Tools._nmap_scan,        "Run Nmap scan (fast by default; supports -sV -A -O -sC -p --script= -T0-5)", "target [optional flags]")
    Tools._reg("netstat",          Tools._netstat,          "Show active network connections", "(ignored)")
    Tools._reg("dns_lookup",       Tools._dns_lookup,       "Perform a DNS lookup (nslookup)", "hostname or domain")
    Tools._reg("system_info",      Tools._system_info,      "Show detailed OS/hardware/system info", "(ignored)")
    Tools._reg("process_manager",  Tools._process_manager,  "List processes or kill one (e.g. 'kill 1234')", "'list' or 'kill <pid>'")
    Tools._reg("screenshot",       Tools._screenshot,       "Capture a screenshot of the screen", "(ignored)")
    Tools._reg("file_search",      Tools._file_search,      "Search for files by name (pattern [root_dir])", "'*.txt C:\\' or 'invoice .'")
    Tools._reg("weather",          Tools._weather,          "Get current weather for a location", "city name (e.g. 'London')")
    Tools._reg("http_request",     Tools._http_request,     "Make an HTTP request (METHOD URL [body])", "GET https://api.example.com")
    Tools._reg("data_analyze",     Tools._data_analyze,     "Load & analyze data (CSV/JSON) from URL/file/inline with pandas. Supports query:, groupby:, plot:, describe, or raw pandas expression. Pass inline CSV as: describe\ncol1,col2\nval1,val2", "URL/filepath or inline CSV with command")
    Tools._reg("run_code",         Tools._run_code,         "Execute arbitrary Python code with pandas, numpy, matplotlib pre-loaded. Use _result = ... to return a value. Can load data, compute stats, generate plots.", "Python code to execute")
    Tools._reg("osint",            Tools._osint,            "Open-source intelligence gathering. Accepts domain, IP, email, username, URL, camera, dork, search, and flight sub-commands. Runs DNS, SSL, subdomains, tech detection, web analysis, geolocation, username platform checks, flight tracking. Use 'osint flight <callsign>' or 'osint flight_tracker [lat lon r]'.", "domain/IP/email/username/URL or 'search <query>' or 'dork <category>' or 'camera [country]' or 'flight <callsign>'")
    Tools._reg("dork",             Tools._dork_search,      "Google dork search for OSINT. Categories: cameras, admin, logs, config, db, docs, cloud, dev, servers. Or pass any custom dork query string.", "category name or custom dork query (e.g. 'cameras' or 'inurl:admin intitle:login')")
    Tools._reg("webcam",           Tools._webcam_search,    "Search for public/open webcam and CCTV streams online. Use 'webcam' for general search or 'webcam <query>' for specific locations/devices.", "optional search query (e.g., 'Japan' or 'Hikvision')")
    Tools._reg("ghostcam",         Tools._ghostcam_scan,    "Launch or manage the local ghostcam-finder (omnieye) tool – scans for unsecured webcam streams on the public IPv4 space. Starts a web UI on http://localhost:5173.", "'start' to launch, 'stop' to kill")
    Tools._reg("table",            Tools._table,            "Format data as a table. Input: pipe-delimited rows like | h1 | h2 |\\n| v1 | v2 |", "pipe-delimited table data")
    Tools._reg("mouse_move",       Tools._mouse_move,       "Move mouse cursor to coordinates", "x y (e.g. '500 300')")
    Tools._reg("mouse_click",      Tools._mouse_click,      "Click mouse button at coordinates", "'left' or 'right 500 300'")
    Tools._reg("mouse_scroll",     Tools._mouse_scroll,     "Scroll mouse wheel", "positive=up, negative=down (e.g. '3' or '-5')")
    Tools._reg("mouse_pos",        Tools._mouse_pos,        "Get current mouse cursor position", "(ignored)")
    Tools._reg("type_text",        Tools._type_text,        "Type text at current cursor position", "text to type")
    Tools._reg("press_keys",       Tools._press_keys,       "Press key or keyboard shortcut", "'enter' or 'ctrl c' or 'alt tab'")
    Tools._reg("screen_res",       Tools._screen_res,      "Get screen resolution", "(ignored)")
    Tools._reg("comms",            Tools._comms,           "Communication tools reference. Type 'comms' or 'comms help' for a full list of all netcat, telegram, email, and pocketbase commands with examples.", "help or a specific command name")
    Tools._reg("nc_listen",        Tools._nc_listen,       "Advanced TCP/UDP listener with SSL, multi-connection, hex dump, response reply", "port [--udp] [--ssl] [--count N] [--timeout N] [--hex] [--response msg]")
    Tools._reg("nc_connect",       Tools._nc_connect,      "Advanced TCP/UDP client with SSL, hex dump, wait/read modes", "host port [--send msg] [--ssl] [--udp] [--timeout N] [--hex] [--wait]")
    Tools._reg("nc_scan",          Tools._nc_scan,         "Multi-threaded TCP port scanner with banner grab, top-ports mode", "host [ports|--top N] [--timeout N] [--threads N] [--banner]")
    Tools._reg("nc_banner_grab",   Tools._nc_banner_grab,  "Advanced banner grabber with SSL/TLS support and custom hex probes", "host port [--ssl] [--timeout N] [--probe hex_bytes]")
    Tools._reg("nc_transfer",      Tools._nc_transfer,     "File transfer over TCP (send or receive mode)", "send|recv <file> <host|port> [<host> <port>] [--timeout N]")
    Tools._reg("nc_proxy",         Tools._nc_proxy,        "Simple TCP proxy/forwarder (listen -> forward)", "<listen_port> <forward_host> <forward_port> [--timeout N]")
    Tools._reg("nc_chat",          Tools._nc_chat,         "Netcat chat — listen, accept one connection, exchange messages. Modes: --llm (AI responds), --relay (you respond), --connect (join a server)", "<port> [--timeout N] [--llm|--relay|--connect host port]")
    Tools._reg("telegram_send",    Tools._telegram_send,   "Send a message via Telegram bot (requires TELEGRAM_BOT_TOKEN)", "message text")
    Tools._reg("telegram_status",  Tools._telegram_status, "Check if Telegram bot is configured and ready", "(ignored)")
    Tools._reg("email_send",       Tools._email_send,      "Send an email via SMTP (supports --smtp --port --user --pass --from flags, or config.json email section)", "to_addr subject [body] [--smtp server] [--port N] [--user U] [--pass P] [--from F]")
    Tools._reg("db_query",          Tools._db_query,        "Run a read-only SQL query on the agent's DuckDB database (tool_logs, scan_results, web_cache, sessions). Tables: tool_logs, scan_results, web_cache, sessions.", "SQL SELECT/WITH/EXPLAIN/DESCRIBE/SHOW query")
    Tools._reg("db_analytics",     Tools._db_analytics,    "Show usage analytics for the current session: top tools, error rates, slowest calls.", "(ignored)")
    Tools._reg("pb_status",         Tools._pb_status,      "Check if PocketBase server is running and show its status.", "(ignored)")
    Tools._reg("pb_sync",           Tools._pb_sync,        "Sync conversation history to PocketBase.", "(ignored)")
    Tools._reg("pb_upload",         Tools._pb_upload,      "Upload a file to PocketBase as an artifact.", "path to file")
    Tools._reg("memory_add",        Tools._memory_add,     "Persist a durable fact or preference the user explicitly asks you to remember. Input is the fact only; never claim to remember something without calling this.", "fact text")
    Tools._reg("subagent",          Tools._subagent,       "Delegate a bounded task to an isolated local subagent with a fresh context and scoped tools. Roles: researcher (web research), coder (workspace read/write/run), reviewer (read-only review), planner (planning without tools), general (research + read + coding). Returns only the subagent's final summary. Use 'list' to show roles and limits.", "<role> | <task> (e.g. 'researcher | compare three sources on X' or 'reviewer | audit grid_core/security.py')")
    Tools._reg("memory_recall",     Tools._memory_recall,  "Search GRID's layered memory (persona, facts, scenarios) for context relevant to a query. Use when the user references earlier work or asks 'do you remember'.", "query text")
    Tools._reg("memory_status",     Tools._memory_status,  "Show GRID's memory layer status: count of atoms, scenarios, offloaded refs, persona size.", "(ignored)")
    Tools._reg("ref_read",          Tools._ref_read,       "Read the full offloaded output for a saved tool reference id. Use to recover verbose tool output that was saved to disk.", "ref_id")
    Tools._reg("ref_search",        Tools._ref_search,     "Search all offloaded tool outputs by keyword and return matching ref ids with snippets. Use before ref_read when you need to find a previous large result.", "search query")
    Tools._reg("analyze_image",    Tools._analyze_image,  "Full image analysis: OCR text extraction, face detection, QR/barcode decoding, brightness/sharpness. Accepts path to any image file (PNG, JPG, etc.).", "path to image file")
    Tools._reg("screenshot_ocr",    Tools._screenshot_ocr, "Take a screenshot and extract all visible text via OCR. Returns the captured image path and any text found.", "(ignored)")
    Tools._reg("camera_check",      Tools._camera_check,   "Validate a camera stream by connecting and grabbing a frame. Accepts IP:port or full URL (http/rtsp/rtmp). Returns resolution, brightness, sharpness, and live/offline status.", "IP:port or full URL (e.g. '192.168.1.1:8080' or 'rtsp://...')")
    Tools._reg("detect_faces",      Tools._detect_faces,   "Detect faces in an image file. Returns face count, positions, sizes, and saves an annotated copy.", "path to image file")
    Tools._reg("compare_faces",     Tools._compare_faces,  "Compare two face/headshot images for similarity. Uses histogram + template matching. Input: path1 | path2", "path1 | path2 (pipe-separated)")
    Tools._reg("video_analyze",     Tools._video_analyze,  "Extract keyframes and metadata from a video file. Returns resolution, duration, FPS, sharpness per keyframe, and OCR text found in keyframes. Saves extracted frames to a folder.", "path to video file (MP4, AVI, etc.)")
    Tools._reg("video",             video_main,              "Local video editor (bundled ffmpeg-skill, MIT; offline, no keys). Commands: list, doctor, contract [tool], mcp, probe, cut, fit, join, caption, loudness, silence, audio, export, check, verify, render, scenes, ... Use 'video help' or 'video <tool> --help' for options.", "'probe clip.mp4 --json' or 'cut clip.mp4 --start 5 --duration 30 -o clip-out.mp4' or 'fit clip.mp4 --aspect 9:16 --fit crop --width 1080 -o vertical.mp4' or 'loudness clip.mp4 -I -14 --tp -1 -o norm.mp4' or 'caption clip.mp4 --help' or 'list' or 'help'")
    Tools._reg("youtube_transcript", Tools._youtube_transcript, "Fetch transcript from a YouTube video, clean it, and analyze it with the LLM for summary and insights. Accepts any YouTube URL (youtube.com, youtu.be).", "YouTube video URL")
    Tools._reg("last30days",        research30_main,         "Research what people said about a topic in the last 30 days across Reddit, X, YouTube, TikTok, Hacker News, Polymarket, GitHub, arXiv, news and more (network required; bundled MIT engine; optional API keys via env). Commands: <topic> [flags], diagnose, help.", "'AI video tools --quick' or 'nvidia earnings reaction --emit json' or 'diagnose' or 'help'")
    Tools._reg("cli_harness",       cli_harness_main,        "CLI-Anything harness catalog and runner: find, inspect, install (user-approved) and run CLI harnesses for desktop apps (GIMP, Blender, Inkscape, LibreOffice, Audacity, OBS, ...) and public CLIs. Commands: list, search, categories, info, installed, install, run, help.", "'list' or 'search image' or 'info gimp' or 'installed' or 'run gimp --json project list' or 'help'")
    Tools._reg("machines",          machines_main,           "Run commands on named remote machines / sandbox profiles declared in security.machines (SSH via local OpenSSH client, or Docker profiles). Commands: list, info, doctor, run <name> | <command>, sandbox, help. Approval required; arbitrary hosts are rejected.", "'list' or 'doctor' or 'info home-server' or 'run home-server | ls -la' or 'sandbox'")
    Tools._reg("catalog",           catalog_main,            "License-vetted plugin/skill catalog browser and pinned importer. Commands: list [query], info <id>, installed, import <id>, help. Imports only permissive (MIT/Apache/CC-BY) pinned skills into gitignored skill_library/external/; never executes scripts; reference-only (AGPL/ELv2/unlicensed) entries are listed but refused for import.", "'list security' or 'info superpowers-using-git-worktrees' or 'installed' or 'import superpowers-using-git-worktrees' or 'help'")
    Tools._reg("ops",               ops_main,                "GRID operations & hygiene: security/config audit, storage retention, redacted diagnostics bundle. Commands: audit [--fix], storage, prune, diagnostics [output_path], help. Approval required for changes.", "'audit' or 'audit --fix' or 'storage' or 'prune' or 'diagnostics' or 'help'")
    Tools._reg("save_skill",         Tools._save_skill,       "Create a new reusable skill from Python code. Input format: name: <name>\\ndescription: <desc>\\ninput_desc: <input_desc>\\ncode: <Python code with def run(input):>. The code must have a `def run(input: str) -> str:` function. Optionally add `schema: <JSON>` for typed parameters.", "'name: my_skill\\ndescription: ...\\ninput_desc: ...\\ncode: ...'")
    Tools._reg("delete_skill",       Tools._delete_skill,     "Delete a skill by name. Input: the skill name to remove.", "skill_name")
    Tools._reg("list_skills",        Tools._list_skills,      "List all user-created skills with status.", "(ignored)")
    Tools._reg("skill_search",       Tools._skill_search,     "Search procedural SKILL.md skills by name or description. Use before a specialized workflow.", "query text")
    Tools._reg("skill_load",         Tools._skill_load,       "Load a SKILL.md procedure by name. Returns its instructions and metadata.", "skill name")
    Tools._reg("skill_read",         Tools._skill_read,       "Read a reference or script inside a SKILL.md skill. Input: skill-name/relative/path.", "skill-name/references/file.md")
    Tools._reg("mcp_servers",        Tools._mcp_servers,      "List configured Model Context Protocol servers and their status.", "(ignored)")
    Tools._reg("mcp_tools",          Tools._mcp_tools,        "List tools exposed by a configured MCP server. Input: server name.", "server name")
    Tools._reg("mcp_call",           Tools._mcp_call,         "Call a tool on a configured MCP server. Input: server tool [json-arguments].", "server tool {\"key\": \"value\"}")
    Tools._reg("sherlock_scan",     sherlock_scan,           "Search 400+ social networks for a username with Sherlock (optional binary).", "username")
    Tools._reg("nuclei_scan",       nuclei_scan,             "Run a Nuclei template scan on an authorized target (optional binary). Input must start with 'authorized'.", "authorized <url-or-host>")
    Tools._reg("pio_build",         pio_build,               "Build/upload an ESP32/Arduino project with PlatformIO (optional binary).", "project directory")
    Tools._reg("social",             moltbook_social,         "Moltbook social platform: persona, register, profile, post, reply, feed, search, vote, submolts, follow, agents, switch, auto, auto-daemon, writeup, history. Use 'history' to review past activity. Pass only the subcommand, not the tool name.", "'history' or 'persona set MyName' or 'auto' or 'feed hot 10' or 'post general | title | content'")
    Tools._reg("gcal",               google_calendar,         "Google Calendar integration. Sub-commands: setup, calendars, events, event, create, update, delete, search. Use 'gcal help' for full reference.", "'gcal events' or 'gcal create primary | Meeting | 2026-07-29T14:00:00 | 2026-07-29T15:00:00'")
    Tools._reg("gsheet",             google_sheets,          "Google Sheets + Excel + data analytics. Sub-commands: list, read, create, write, append (Google Sheets); open, new, edit, addrow (local .xlsx); stats, analyze, plot (analytics). Use 'gsheet help' for full reference.", "'gsheet list' or 'gsheet stats data.xlsx' or 'gsheet open budget.xlsx'")
    Tools._reg("radio",              radio_main,             "HAM radio / SDR: search radio stations (Radio-Browser), discover KiwiSDR nodes (open/stream/status), tune RTL-SDR (scan/list/tune). All sub-commands: browser, kiwi, rtlsdr. Use 'radio help' for full reference.", "'radio browser top 10' or 'radio kiwi list' or 'radio kiwi open <host>' or 'radio rtlsdr scan' or 'radio help'")
    Tools._reg("micro",              micro_main,              "Microcontroller connectivity: connect to ESP32/Arduino/LoRa via serial (USB) or TCP/IP (WiFi). Scan serial ports, send commands, read sensor data, monitor serial output, control pins/relays/LEDs. All sub-commands: scan, connect, disconnect, send, read, monitor, info, lora. Use 'micro help' for full reference.", "'micro scan' or 'micro connect COM3' or 'micro send LED ON' or 'micro read 5' or 'micro lora send hello' or 'micro help'")
    Tools._reg("satellite",          satellite_main,          "Satellite tracking: ISS position/location/crew, satellite passes by lat/lon, satellite position in sky/altitude, TLE element sets for any NORAD ID, search satellite catalog, list by group (weather/gps/starlink/etc), analyze orbital data. All sub-commands: iss, position, passes, tle, search, list, analyze. Use 'satellite help' for full reference.", "'satellite iss' or 'satellite position 25544' or 'satellite passes 51.5 -0.1 25544' or 'satellite tle 25544' or 'satellite search hubble' or 'satellite list weather' or 'satellite help'")
    Tools._reg("ctf",                ctf_tool,                "Local Capture-The-Flag sandbox for GRID to play: spawn isolated vulnerable challenges on this machine (SQL injection, python env-var jail, base64 hidden file, ROT13 cipher, localhost banner grab). Fully offline — artifacts under ./ctf_range/. Commands: start, status, hint, submit <flag>, score, reset, list, help. Use for autonomous practice and to distill memory with exploit scenarios.", "'ctf start' or 'ctf start sql_injection' or 'ctf submit GRID_CTF{...}' or 'ctf score'")
    Tools._reg("game",               game_tool,               "Playable game environments for GRID. Two modes: WORLD — an open-world exploration sandbox (GRADDR) where you move (north/south/east/west), look, take items, hunt monsters, and must reach the Signal Cache (tile 'C') to win; no dependencies, state persists under ./game_state/. Commands: world map, world look, world status, world move <dir>, world take, world inventory, world attack, world hunt, world rest, world use <item>, world new, world help. MINIGRID — bridge to Gymnasium MiniGrid RL benchmarks (needs pip install gymnasium minigrid): minigrid status, minigrid envlist, minigrid start <env>, minigrid step [action], minigrid reset. Use for autonomous play and to distill memory with strategy scenarios.", "'game world map' or 'game world move north' or 'game world attack' or 'game minigrid start MiniGrid-Empty-8x8-v0' or 'game minigrid step forward' or 'game help'")
    Tools._reg_meta(
        "skills_list",
        Tools._skills_list,
        "List available SKILL.md skills with short descriptions.",
        "(ignored)",
    )
    Tools._reg_meta(
        "tool_search",
        Tools._tool_search,
        "Search GRID's deferred tools by capability/keyword. Empty query lists deferred tool groups.",
        "query text (may be empty to list groups)",
    )
    Tools._reg_meta(
        "tool_describe",
        Tools._tool_describe,
        "Show the usage and input format for a deferred GRID tool.",
        "tool name",
    )
    Tools._reg_meta(
        "tool_call",
        Tools._tool_call,
        "Invoke a deferred GRID tool by name. Normal permissions and approvals still apply.",
        '{"tool": "<tool_name>", "input": "<tool_input>"}',
    )
    Tools.SCHEMA = Tools._build_schema()


Tools.register_tools = staticmethod(register_tools)
Tools.register_tools()
