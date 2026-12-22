"""CLI-Anything catalog and harness runner for GRID.

Uses bundled registry snapshots under ``third_party/cli_anything/`` (Apache-2.0)
to discover CLI harnesses for desktop apps (GIMP, Blender, Inkscape,
LibreOffice, Audacity, OBS, ...) and public CLIs. Installation is always
user-approved (this module prints the exact command; it never installs), and
running a harness executes the installed local executable without a shell.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import json
import os
import shlex
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent
REGISTRY_FILES = (
    ("harness", "registry.json"),
    ("public", "public_registry.json"),
)
MAX_OUTPUT_CHARS = 60_000
DEFAULT_TIMEOUT = 300.0


def _vendor_dir() -> Path:
    """Locate bundled CLI-Anything registry snapshots in a clone, installer or wheel."""
    local = ROOT / "third_party" / "cli_anything"
    if local.exists():
        return local
    try:
        from grid_core import paths as grid_paths

        for candidate in (
            grid_paths._bundled_source() / "third_party" / "cli_anything",
            grid_paths.runtime_home() / "third_party" / "cli_anything",
        ):
            if candidate.exists():
                return candidate
    except Exception as exc:
        note_swallowed(exc, "grid_cli_harness._vendor_dir")
    return local

HELP_TEXT = """CLI-Anything harnesses — drive desktop apps and public CLIs from the command line

Usage:
  cli_harness list [filter]          List all available harnesses/CLIs (optional filter)
  cli_harness search <query>         Search by name, category or description
  cli_harness categories             Show categories with counts
  cli_harness info <name>            Details + exact install command for one CLI
  cli_harness installed              Show which harnesses are installed on PATH
  cli_harness install <name>         Show how to install (does not run installs)
  cli_harness run <name> [args...]   Run an installed harness (passes args through)
  cli_harness help                   Show this help

Examples:
  cli_harness search image
  cli_harness info gimp
  cli_harness run gimp --json project list
  cli_harness list --json
  cli_harness info feishu

Install with user approval:
  pip install cli-anything-hub
  cli-hub install <name>
  (or run the `install_cmd` shown by `cli_harness info <name>`)

Catalog: bundled snapshots of the HKUDS/CLI-Anything harness registry and public
CLI registry (Apache-2.0). Run tools only against software/data you own or are
authorized to control; `cli_harness` is classified as a dangerous tool in GRID.
"""


def _workspace() -> Path:
    mod = sys.modules.get("grid_tools")
    tools = getattr(mod, "Tools", None)
    ws = getattr(tools, "workspace", None)
    if ws:
        return Path(str(ws)).expanduser()
    return Path(os.environ.get("GRID_WORKDIR") or os.getcwd()).expanduser()


def _clean(text: str) -> str:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def _cap(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + f"\n\n[Output truncated at {limit:,} characters.]"


def _split_args(text: str) -> List[str]:
    raw = str(text or "").strip()
    if not raw:
        return []
    lexer = shlex.shlex(raw, posix=False)
    lexer.whitespace_split = True
    lexer.commenters = ""
    out: List[str] = []
    for token in lexer:
        if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
            token = token[1:-1]
        out.append(token)
    return out


@lru_cache(maxsize=1)
def _entries() -> tuple[Dict[str, Any], ...]:
    merged: List[Dict[str, Any]] = []
    vendor_dir = _vendor_dir()
    for source, filename in REGISTRY_FILES:
        path = vendor_dir / filename
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for raw in data.get("clis") or []:
            if not isinstance(raw, dict):
                continue
            entry = dict(raw)
            name = str(entry.get("name") or "").strip()
            if not name:
                continue
            entry["name"] = name
            entry["_source"] = source
            merged.append(entry)
    merged.sort(key=lambda item: (str(item.get("category") or "uncategorized"), item["name"].lower()))
    return tuple(merged)


def _find(name: str) -> Optional[Dict[str, Any]]:
    query = str(name or "").strip().lower()
    if not query:
        return None
    for entry in _entries():
        candidates = {
            str(entry.get("name") or "").lower(),
            str(entry.get("entry_point") or "").lower(),
            str(entry.get("display_name") or "").lower(),
        }
        if query in candidates:
            return entry
    for entry in _entries():
        if query == str(entry.get("name") or "").lower().removeprefix("cli-anything-"):
            return entry
    return None


def _entry_point(entry: Dict[str, Any]) -> str:
    point = str(entry.get("entry_point") or entry.get("name") or "").strip()
    return point


def _executable(entry: Dict[str, Any]) -> Optional[str]:
    point = _entry_point(entry)
    if not point:
        return None
    path = shutil.which(point)
    if path:
        return path
    first = point.split()[0]
    if first != point:
        return shutil.which(first)
    return None


def _short(text: Any, width: int = 120) -> str:
    value = " ".join(str(text or "").split())
    if len(value) <= width:
        return value
    return value[: width - 3].rstrip() + "..."


def _entry_dict(entry: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": entry.get("name"),
        "display_name": entry.get("display_name") or entry.get("name"),
        "category": entry.get("category") or "uncategorized",
        "description": entry.get("description") or "",
        "entry_point": entry.get("entry_point") or "",
        "source": entry.get("_source") or "",
        "version": entry.get("version") or "",
        "requires": entry.get("requires") or "",
        "install_cmd": entry.get("install_cmd") or "",
        "homepage": entry.get("homepage") or entry.get("source_url") or "",
        "installed": bool(_executable(entry)),
    }


def _matches(entry: Dict[str, Any], query: str) -> bool:
    if not query:
        return True
    haystack = " ".join(
        str(entry.get(key) or "")
        for key in ("name", "display_name", "description", "category", "entry_point")
    ).lower()
    return all(part in haystack for part in query.lower().split())


def _list_text(args: List[str]) -> str:
    as_json = "--json" in args
    tokens = [token for token in args if token != "--json"]
    query = " ".join(tokens).strip()
    entries = _entries()
    if not entries:
        return (
            f"CLI-Anything registry snapshots are missing under {_vendor_dir()}. "
            "Reinstall GRID or check third_party/cli_anything/."
        )
    matches = [entry for entry in entries if _matches(entry, query)]
    if as_json:
        return json.dumps([_entry_dict(entry) for entry in matches], indent=2)
    if not matches:
        return f"No CLI harnesses matched '{query}'. Try `cli_harness list` or `cli_harness categories`."
    harness_count = sum(1 for entry in entries if entry.get("_source") == "harness")
    public_count = len(entries) - harness_count
    lines = [
        f"CLI-Anything catalog: {len(entries)} entries "
        f"({harness_count} harnesses, {public_count} public CLIs)"
        + (f" - filter '{query}'" if query else ""),
    ]
    for entry in matches:
        name = str(entry.get("name") or "")
        category = str(entry.get("category") or "uncategorized")
        installed = "*" if _executable(entry) else " "
        lines.append(
            f"{installed} {name:<24} [{category}] {_short(entry.get('description'), 110)}"
        )
    lines.append("")
    lines.append(
        "`*` = installed on PATH. Use `cli_harness info <name>` for install details; "
        "`cli_harness search <query>` to narrow."
    )
    return "\n".join(lines)


def _categories_text() -> str:
    counts: Dict[str, int] = {}
    for entry in _entries():
        category = str(entry.get("category") or "uncategorized")
        counts[category] = counts.get(category, 0) + 1
    lines = ["CLI-Anything categories:"]
    for category in sorted(counts):
        lines.append(f"  {category:<16} {counts[category]}")
    return "\n".join(lines)


def _info_text(name: str) -> str:
    entry = _find(name)
    if entry is None:
        return (
            f"No CLI harness named '{name}' found in the catalog. "
            "Use `cli_harness search <query>` or `cli_harness list`."
        )
    exe = _executable(entry)
    lines = [
        f"{entry.get('display_name') or entry.get('name')} ({entry.get('name')})",
        f"  category:    {entry.get('category') or 'uncategorized'}",
        f"  source:      {entry.get('_source')} registry",
        f"  description: {entry.get('description') or '(none)'}",
        f"  entry point: {_entry_point(entry)}",
        f"  status:      {'installed at ' + exe if exe else 'not installed'}",
    ]
    if entry.get("version"):
        lines.append(f"  version:     {entry.get('version')}")
    if entry.get("requires"):
        lines.append(f"  requires:    {entry.get('requires')}")
    if entry.get("install_cmd"):
        lines.append(f"  install:     {entry.get('install_cmd')}")
    if entry.get("homepage") or entry.get("source_url"):
        lines.append(f"  homepage:    {entry.get('homepage') or entry.get('source_url')}")
    if entry.get("skill_md"):
        lines.append(f"  skill:       {entry.get('skill_md')}")
    lines.append("")
    if exe:
        lines.append(f"Run it: cli_harness run {entry.get('name')} --json <args>")
    else:
        lines.append(
            "Install with approval: `pip install cli-anything-hub` then "
            f"`cli-hub install {entry.get('name')}`, or run the install command above. "
            "GRID does not auto-install packages."
        )
    return "\n".join(lines)


def _installed_text() -> str:
    installed = [entry for entry in _entries() if _executable(entry)]
    hub = shutil.which("cli-hub")
    lines: List[str] = []
    if installed:
        lines.append(f"Installed CLI-Anything entries ({len(installed)}):")
        for entry in installed:
            lines.append(
                f"  {str(entry.get('name')):<24} {_executable(entry)}"
            )
    else:
        lines.append("No CLI-Anything harnesses found on PATH.")
    lines.append(f"cli-hub: {hub or 'not installed'}")
    if not installed:
        lines.append("")
        lines.append(
            "Install the hub with `pip install cli-anything-hub`, then "
            "`cli-hub install <name>` (or use the install command from "
            "`cli_harness info <name>`). Restart the shell/GRID after installs."
        )
    return "\n".join(lines)


def _install_text(name: str) -> str:
    entry = _find(name)
    if entry is None:
        return (
            f"No CLI harness named '{name}' found. Use `cli_harness search <query>` first."
        )
    exe = _executable(entry)
    if exe:
        return f"{entry.get('name')} is already installed at {exe}. Run: cli_harness run {entry.get('name')} --json <args>"
    lines = [
        f"Install instructions for {entry.get('name')} (GRID does not run installs automatically):",
        "  1. Ask the user to approve one of:",
        "     - pip install cli-anything-hub && cli-hub install " + str(entry.get("name")),
    ]
    if entry.get("install_cmd"):
        lines.append(f"     - {entry.get('install_cmd')}")
    if entry.get("requires"):
        lines.append(f"  Requirements: {entry.get('requires')}")
    lines.append(
        "  2. After install, verify with `cli_harness installed` and run with "
        f"`cli_harness run {entry.get('name')} --json ...`."
    )
    return "\n".join(lines)


def _run_text(args: List[str]) -> str:
    if not args:
        return "Usage: cli_harness run <name> [args...] — see `cli_harness help`."
    name, rest = args[0], args[1:]
    entry = _find(name)
    if entry is None:
        return (
            f"No CLI harness named '{name}' found. Use `cli_harness search <query>` "
            "or `cli_harness list`."
        )
    exe = _executable(entry)
    if not exe:
        return (
            f"CLI harness '{entry.get('name')}' is not installed on PATH.\n"
            + _install_text(name)
        )
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        timeout = float(os.environ.get("GRID_CLI_HARNESS_TIMEOUT") or DEFAULT_TIMEOUT)
    except ValueError:
        timeout = DEFAULT_TIMEOUT
    try:
        result = subprocess.run(
            [exe, *rest],
            cwd=str(_workspace()),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return (
            f"cli_harness {entry.get('name')} timed out after {int(timeout)}s. "
            "Raise GRID_CLI_HARNESS_TIMEOUT or break the task into smaller commands."
        )
    except OSError as exc:
        return f"Could not run {exe}: {exc}"
    stdout = _clean(result.stdout)
    stderr = _clean(result.stderr)
    if result.returncode != 0:
        body = "\n".join(part for part in (stdout, stderr) if part).strip()
        if not body:
            body = f"(no output, exit code {result.returncode})"
        return _cap(f"{entry.get('name')} failed (exit {result.returncode}):\n{body}")
    text = stdout or stderr or f"{entry.get('name')}: done (no output)"
    return _cap(text)


def cli_harness_main(input_str: str = "") -> str:
    """GRID tool entrypoint for CLI-Anything catalog discovery and execution."""
    raw = str(input_str or "").strip()
    if not raw:
        return HELP_TEXT
    try:
        args = _split_args(raw)
    except ValueError as exc:
        return f"Could not parse cli_harness arguments: {exc}"
    if not args:
        return HELP_TEXT
    command = args[0].lower()
    rest = args[1:]
    if command in ("help", "--help", "-h", "?"):
        return HELP_TEXT
    if command in ("list", "ls"):
        return _list_text(rest)
    if command == "search":
        if not rest:
            return "Usage: cli_harness search <query>"
        return _list_text(rest)
    if command == "categories":
        return _categories_text()
    if command in ("info", "show"):
        if not rest:
            return "Usage: cli_harness info <name>"
        return _info_text(rest[0])
    if command == "installed":
        return _installed_text()
    if command in ("install", "install-cmd"):
        if not rest:
            return "Usage: cli_harness install <name>"
        return _install_text(rest[0])
    if command == "run":
        return _run_text(rest)
    return (
        f"Unknown cli_harness command '{args[0]}'. "
        "Use `cli_harness help` for list, search, info, installed, install, run."
    )


if __name__ == "__main__":  # pragma: no cover - manual helper
    print(cli_harness_main(" ".join(sys.argv[1:]) or "help"))
