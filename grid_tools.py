"""GRID tool registry and tool implementations.

Tools are bound to the live agent runtime by grid_agent at import time. The
binding keeps the class testable in isolation while moving the 3,500-line tool
implementation out of the main module.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed
from grid_core.tool_data import _LOCATIONS, _WMO_CODES
from grid_core import tool_comms as _tool_comms
from grid_core import tool_osint_tools as _tool_osint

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
from grid_core.deps import (
    install_missing_package,
    module_available,
    normalize_package_spec,
    package_for_module,
    pip_install as pip_install_package,
)
from grid_core.paths import user_packages_dir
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
from grid_meetings import meetings_main
from grid_core.pilot import PilotEngine, pilot_main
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


def _ensure_package(
    import_name: str,
    pip_name: str = "",
    purpose: str = "",
    tool_name: str = "",
) -> tuple[bool, str]:
    """Install one missing optional dependency with approval, then refresh."""
    if module_available(import_name):
        return True, f"{import_name} is already available"
    ok, message = install_missing_package(
        import_name,
        pip_name or package_for_module(import_name),
        console=console,
        policy=Tools.current_policy(),
        purpose=purpose,
        tool_name=tool_name,
    )
    if ok:
        try:
            refresh_optional_imports()
        except Exception as exc:
            note_swallowed(exc)
    return ok, message


def _pip_install(pip_name: str) -> bool:
    """Approval-gated package install into GRID's persistent user runtime."""
    try:
        ok, message = install_missing_package(
            "",
            pip_name,
            console=console,
            policy=Tools.current_policy(),
        )
    except Exception as exc:
        console.print(f"  [red][x] Could not install {pip_name}: {exc}[/red]")
        return False
    if ok:
        try:
            refresh_optional_imports()
        except Exception as exc:
            note_swallowed(exc)
    else:
        console.print(f"  [yellow][!] {message}[/yellow]")
    return ok


def _ensure_pyautogui(tool_name: str) -> tuple[bool, str]:
    if HAS_PYAUTOGUI:
        return True, ""
    ok, message = _ensure_package(
        "pyautogui",
        "pyautogui",
        purpose="desktop control",
        tool_name=tool_name,
    )
    return bool(ok and HAS_PYAUTOGUI), message


def refresh_optional_imports() -> None:
    """Re-attempt optional imports after packages are installed."""
    global HAS_REQUESTS, HAS_BEAUTIFULSOUP, HAS_DUCKDUCKGO
    global HAS_PYAUTOGUI, HAS_OLLAMA
    global _requests, _BeautifulSoup, _DDGS, _pag, _ollama

    import importlib

    importlib.invalidate_caches()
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
            if pkg and pkg.split(".")[0] not in (
                "os", "sys", "json", "re", "time", "datetime", "subprocess",
                "shutil", "socket", "shlex", "pathlib", "importlib", "typing",
            ):
                console.print(
                    f"  [yellow][!] Missing module '{pkg}', requesting approval to install...[/yellow]"
                )
                ok, message = _ensure_package(
                    pkg,
                    package_for_module(pkg),
                    purpose=f"running {tool_name}",
                    tool_name=tool_name,
                )
                if ok:
                    try:
                        return Tools.execute(tool_name, tool_input)
                    except ImportError as retry_exc:
                        return f"Error: {retry_exc} after installing {pkg}"
                return f"Error: {e} ({message})"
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
            ok, message = _ensure_package(
                "requests",
                "requests",
                purpose="fetching web pages",
                tool_name="web_fetch",
            )
            if not ok or not HAS_REQUESTS:
                return f"Error: 'requests' is required to fetch web pages: {message}"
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
        return _tool_comms._nc_listen(params)

    @staticmethod
    def _nc_connect(params: str) -> str:
        return _tool_comms._nc_connect(params)

    @staticmethod
    def _nc_scan(params: str) -> str:
        return _tool_comms._nc_scan(params)

    @staticmethod
    def _nc_banner_grab(params: str) -> str:
        return _tool_comms._nc_banner_grab(params)

    @staticmethod
    def _nc_transfer(params: str) -> str:
        return _tool_comms._nc_transfer(params)

    @staticmethod
    def _nc_proxy(params: str) -> str:
        return _tool_comms._nc_proxy(params)

    @staticmethod
    def _nc_chat(params: str) -> str:
        return _tool_comms._nc_chat(params)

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
            ok, message = _ensure_package(
                "PIL",
                "pillow",
                purpose="capturing screenshots",
                tool_name="screenshot",
            )
            if not ok:
                return f"Error: 'pillow' is required for screenshots: {message}"
            try:
                from PIL import ImageGrab
            except ImportError as exc:
                return f"Error: 'pillow' could not be imported after install: {exc}"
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
        except ImportError:
            ok, message = _ensure_package(
                "youtube_transcript_api",
                "youtube-transcript-api",
                purpose="fetching YouTube transcripts",
                tool_name="youtube_transcript",
            )
            if not ok:
                return (
                    "Error: 'youtube-transcript-api' is required to fetch YouTube "
                    f"transcripts and could not be installed automatically: {message}"
                )
            try:
                from youtube_transcript_api import YouTubeTranscriptApi
            except ImportError as exc:
                return (
                    "Error: 'youtube-transcript-api' was installed but could not "
                    f"be imported: {exc}"
                )
        try:
            transcript_list = YouTubeTranscriptApi().fetch(video_id)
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
            ok, message = _ensure_package(
                "requests",
                "requests",
                purpose="making HTTP requests",
                tool_name="http_request",
            )
            if not ok or not HAS_REQUESTS:
                return f"Error: 'requests' is required for HTTP requests: {message}"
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
            for module_name, pip_name in (("pandas", "pandas"), ("numpy", "numpy")):
                ok, message = _ensure_package(
                    module_name,
                    pip_name,
                    purpose="data analysis",
                    tool_name="data_analyze",
                )
                if not ok:
                    return f"Error: '{pip_name}' is required for data analysis: {message}"
            try:
                import pandas as pd
                import numpy as np
            except ImportError as exc:
                return f"Error: data analysis packages could not be imported after install: {exc}"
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
        return _tool_osint._webcam_search(query)

    @staticmethod
    def _country_to_code(name: str) -> str:
        return _tool_osint._country_to_code(name)

    _ghostcam_process = None

    @staticmethod
    def _ghostcam_scan(action: str) -> str:
        return _tool_osint._ghostcam_scan(action)

    @staticmethod
    @staticmethod
    def _result_relevant(title: str, href: str, query_words: list) -> str:
        return _tool_osint._result_relevant(title, href, query_words)

    @staticmethod
    def _extract_significant_words(text: str) -> str:
        return _tool_osint._extract_significant_words(text)

    @staticmethod
    def _dork_search(query: str) -> str:
        return _tool_osint._dork_search(query)

    @staticmethod
    def _osint(query: str) -> str:
        return _tool_osint._osint(query)

    @staticmethod
    def _osint_impl(query: str) -> str:
        return _tool_osint._osint_impl(query)

    @staticmethod
    def _comms(query: str) -> str:
        return _tool_comms._comms(query)

    # ── computer use tools ─────────────────────────────────

    @staticmethod
    def _mouse_move(coords: str) -> str:
        if not HAS_PYAUTOGUI:
            ok, message = _ensure_pyautogui("mouse_move")
            if not ok:
                return f"Error: 'pyautogui' is required for mouse control: {message}"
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
            ok, message = _ensure_pyautogui("mouse_click")
            if not ok:
                return f"Error: 'pyautogui' is required for mouse control: {message}"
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
            ok, message = _ensure_pyautogui("mouse_scroll")
            if not ok:
                return f"Error: 'pyautogui' is required for mouse control: {message}"
        try:
            amount = int(amount.strip())
            _pag.scroll(amount)
            return f"Scrolled {amount} clicks"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _mouse_pos(_unused: str = "") -> str:
        if not HAS_PYAUTOGUI:
            ok, message = _ensure_pyautogui("mouse_pos")
            if not ok:
                return f"Error: 'pyautogui' is required for mouse control: {message}"
        try:
            x, y = _pag.position()
            return f"Mouse position: ({x}, {y})"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _type_text(text: str) -> str:
        if not HAS_PYAUTOGUI:
            ok, message = _ensure_pyautogui("type_text")
            if not ok:
                return f"Error: 'pyautogui' is required for keyboard/typing control: {message}"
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
            ok, message = _ensure_pyautogui("press_keys")
            if ok and HAS_PYAUTOGUI:
                if len(parts) == 1:
                    _pag.press(parts[0])
                    return f"Pressed: {parts[0]}"
                _pag.hotkey(*parts)
                return f"Hotkey: {'+'.join(parts)}"
            return (
                "Error: key presses need 'keyboard' or 'pyautogui': "
                f"{message}"
            )
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _screen_res(_unused: str = "") -> str:
        if not HAS_PYAUTOGUI:
            ok, message = _ensure_pyautogui("screen_res")
            if not ok:
                return f"Error: 'pyautogui' is required for screen resolution: {message}"
        try:
            w, h = _pag.size()
            return f"Screen resolution: {w}x{h}"
        except Exception as e:
            return f"Error: {e}"

    @staticmethod
    def _install_package(spec: str) -> str:
        """Install one optional PyPI package into GRID's persistent user runtime."""
        try:
            package = normalize_package_spec(spec)
        except ValueError as exc:
            return f"Error: {exc}"
        if pip_install_package(package, console=console):
            try:
                refresh_optional_imports()
            except Exception as exc:
                note_swallowed(exc)
            return (
                f"Installed '{package}' into GRID's persistent user runtime "
                f"({user_packages_dir()}). It is importable now and will "
                "survive GRID updates."
            )
        return (
            f"Error: could not install '{package}'. Check the package name and "
            "network connection, then try again."
        )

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
    def _meetings(spec: str = "") -> str:
        return meetings_main(
            spec,
            config=load_config() or {},
            life=getattr(Tools, "life", None),
        )

    @staticmethod
    def _pilot(spec: str = "") -> str:
        cfg = load_config() or {}
        engine = getattr(Tools, "pilot", None)
        if engine is None:
            engine = PilotEngine(config=cfg)
            Tools.pilot = engine
        return pilot_main(spec, engine=engine, config=cfg)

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
    Tools._reg("install_package", Tools._install_package, "Install an optional Python package (PyPI requirement) into GRID's persistent user runtime. Approval required; installed packages are importable immediately and survive GRID updates.", "PyPI package name (e.g. youtube-transcript-api or markitdown[pdf,docx])")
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
    Tools._reg("ops",               ops_main,                "GRID operations & hygiene: security/config audit, storage usage, read-only storage briefing with disk free space/trend, prune, redacted diagnostics bundle. Commands: audit [--fix], storage, briefing [--no-record] [--days N] [--json] [--path DIR], prune, diagnostics [output_path], help. Approval required for changes.", "'audit' or 'audit --fix' or 'storage' or 'briefing' or 'briefing --json --no-record' or 'prune' or 'diagnostics' or 'help'")
    Tools._reg("save_skill",         Tools._save_skill,       "Create a new reusable skill from Python code. Input format: name: <name>\\ndescription: <desc>\\ninput_desc: <input_desc>\\ncode: <Python code with def run(input):>. The code must have a `def run(input: str) -> str:` function. Optionally add `schema: <JSON>` for typed parameters.", "'name: my_skill\\ndescription: ...\\ninput_desc: ...\\ncode: ...'")
    Tools._reg("delete_skill",       Tools._delete_skill,     "Delete a skill by name. Input: the skill name to remove.", "skill_name")
    Tools._reg("list_skills",        Tools._list_skills,      "List all user-created skills with status.", "(ignored)")
    Tools._reg("skill_search",       Tools._skill_search,     "Search procedural SKILL.md skills by name or description. Use before a specialized workflow.", "query text")
    Tools._reg("skill_load",         Tools._skill_load,       "Load a SKILL.md procedure by name. Returns its instructions and metadata.", "skill name")
    Tools._reg("skill_read",         Tools._skill_read,       "Read a reference or script inside a SKILL.md skill. Input: skill-name/relative/path.", "skill-name/references/file.md")
    Tools._reg("mcp_servers",        Tools._mcp_servers,      "List configured Model Context Protocol servers and their status.", "(ignored)")
    Tools._reg("mcp_tools",          Tools._mcp_tools,        "List tools exposed by a configured MCP server. Input: server name.", "server name")
    Tools._reg("mcp_call",           Tools._mcp_call,         "Call a tool on a configured MCP server. Input: server tool [json-arguments].", "server tool {\"key\": \"value\"}")
    Tools._reg("meetings",           Tools._meetings,         "Local-first meeting notes: transcribe audio locally (optional installed Whisper), extract summary/decisions/actions/risks/quotes, store JSON+Markdown under refs/meetings/, search FTS5, export .ics and explicitly link action items to GRID Life commitments. No bot, no cloud fallback. Commands: new/import/transcribe/list/show/search/apply/calendar/delete/doctor/help.", "'new Weekly sync | Alice: We decided to ship Friday...' or 'import notes.srt --title Sync' or 'transcribe meeting.wav --title Sync' or 'search pricing' or 'show mtg-...' or 'apply mtg-... life' or 'calendar mtg-... out.ics' or 'doctor'")
    Tools._reg("pilot",              Tools._pilot,            "Approval-first local desktop Pilot Mode. Agent-safe commands: plan (dry-run only) / preview / status / list / request approval / run (dry-run simulates; live runs only human-approved actions) / pause / stop / cancel. Cannot approve, deny, resume or undo (human CLI/API only). Sensitive actions use a 3s cancel countdown; credentials refused; PII redacted; blocked apps enforced; no cloud/auto-install.", "'plan Sync notes | {\"actions\":[{\"kind\":\"observe\"}]}' or 'preview pilot-...' or 'request pilot-... all --sequence' or 'run pilot-...' or 'status pilot-...' or 'stop pilot-...' or 'help'")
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
    Tools._reg("game",               game_tool,               "Playable game environments for GRID. Two modes: WORLD — an open-world exploration sandbox (GRADDR) where you move (north/south/east/west), look, take items, hunt monsters, and must reach the Signal Cache (tile 'C') to win; no dependencies, state persists under ./game_state/. Commands: world map, world look, world status, world move <dir>, world take, world inventory, world attack, world hunt, world rest, world use <item>, world new, world help. MINIGRID — bridge to Gymnasium MiniGrid RL benchmarks (GRID installs gymnasium+minigrid with approval on demand): minigrid status, minigrid envlist, minigrid start <env>, minigrid step [action], minigrid reset. Use for autonomous play and to distill memory with strategy scenarios.", "'game world map' or 'game world move north' or 'game world attack' or 'game minigrid start MiniGrid-Empty-8x8-v0' or 'game minigrid step forward' or 'game help'")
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
