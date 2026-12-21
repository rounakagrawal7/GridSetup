"""Plugin/skill catalog tool for GRID.

Browse curated, license-vetted skills/plugins in the bundled catalog and
import optional pinned skills into ``skill_library/external/`` after approval.
Importing never runs scripts from the repository and refuses non-permissive or
reference-only entries.
"""

from __future__ import annotations

import sys
from typing import Optional

from grid_core.plugin_catalog import (
    catalog_info_text,
    catalog_list_text,
    default_plugin_manager,
    import_catalog_entry,
    is_entry_installed,
)
from grid_core.plugin_catalog_data import catalog_entries

HELP_TEXT = """GRID plugin/skill catalog (license-vetted, human-approved imports)

Usage:
  catalog list [query]       Browse catalog entries
  catalog info <id>          Show license, pinned commit and import details
  catalog installed          Show installed/bundled entries
  catalog import <id>        Import a pinned skill into skill_library/external/
                             or a local catalog plugin folder (approval required)
  catalog import-bundle <dir> Import only SKILL.md skills from a local
                             .codex/.cursor/.claude-plugin bundle (no scripts/
                             MCP/hooks executed; reference files listed only)
  catalog help               Show this help

Import safety:
  - Only catalog entries marked importable with a pinned commit (skills) or a
    local_path inside this checkout (plugins) can be imported.
  - Licenses must be permissive (MIT / Apache-2.0 / CC-BY-4.0).
  - SKILL.md, folder name, size and symlink rules are validated with GRID's
    Agent Skills validator; scripts shipped in a skill are NEVER executed.
  - Local catalog plugins are manifest-validated, hash-verified and installed
    disabled by default; no remote plugin download or auto-enable happens.
  - AGPL-3.0 / Elastic License / unlicensed entries are reference-only and
    cannot be imported (for example worldmonitor, context-mode, anthropics-skills).

Examples:
  catalog list security
  catalog info bughunter-hunt-csrf
  catalog info grid-text-stats
  catalog installed
  catalog import superpowers-using-git-worktrees
  catalog import grid-text-stats
"""


def catalog_main(input_str: str = "") -> str:
    raw = str(input_str or "").strip()
    if not raw or raw.lower() in ("help", "--help", "-h", "?"):
        return HELP_TEXT
    parts = raw.split(maxsplit=1)
    command = parts[0].lower()
    rest = parts[1].strip() if len(parts) > 1 else ""
    manager = default_plugin_manager()
    if command in ("list", "search", "ls"):
        return catalog_list_text(rest, plugin_manager=manager)
    if command in ("info", "show"):
        if not rest:
            return "Usage: catalog info <id>"
        return catalog_info_text(rest.split()[0], plugin_manager=manager)
    if command == "installed":
        lines = []
        entries = []
        for entry in catalog_entries():
            if is_entry_installed(entry, plugin_manager=manager):
                entries.append(entry)
        if not entries:
            return "No bundled or imported catalog entries found."
        lines.append(f"Installed catalog entries ({len(entries)}):")
        for entry in entries:
            if str(entry.get("kind") or "") == "plugin":
                kind = "plugin"
            else:
                kind = "bundled" if entry.get("bundled") else "imported"
            lines.append(f"  {str(entry.get('id')):<34} [{kind}] {entry.get('name')}")
        return "\n".join(lines)
    if command == "import-bundle":
        from pathlib import Path

        from grid_core.plugin_bundle import import_plugin_bundle

        if not rest:
            return "Usage: catalog import-bundle <local-bundle-folder>"
        result = import_plugin_bundle(Path(rest.split(maxsplit=1)[0]))
        if not result.get("ok"):
            lines = [f"Bundle import failed: {result.get('error')}"]
            for item in result.get("skipped") or []:
                lines.append(f"  skipped {item.get('path')}: {item.get('error')}")
            return "\n".join(lines)
        bundle = result.get("bundle") or {}
        lines = [
            f"Imported {result.get('count', 0)} skill(s) from "
            f"{bundle.get('name') or rest} ({bundle.get('format')} bundle):"
        ]
        for item in result.get("imported") or []:
            lines.append(f"  - {item.get('name')} -> {item.get('path')}")
            scripts = item.get("scripts_not_executed") or []
            if scripts:
                lines.append(
                    "    scripts present (NOT executed; review before use): "
                    + ", ".join(scripts[:8])
                )
        refs = bundle.get("reference_only") or []
        if refs:
            lines.append("  reference only (not imported/executed): " + ", ".join(refs))
        lines.append("  " + str(result.get("note") or ""))
        return "\n".join(lines)
    if command == "import":
        if not rest:
            return "Usage: catalog import <id>"
        result = import_catalog_entry(rest.split()[0], plugin_manager=manager)
        if not result.get("ok"):
            return f"Import refused/failed: {result.get('error')}"
        if result.get("kind") == "plugin":
            lines = [
                f"Imported plugin {result.get('name')} ({result.get('plugin_id')}) -> {result.get('path')}",
                f"  license: {result.get('license')} (version {result.get('version')})",
                f"  enabled: {result.get('enabled')}",
                "  " + str(result.get("note") or ""),
                f"  Use /plugins enable {result.get('plugin_id')} to activate it.",
            ]
            return "\n".join(lines)
        lines = [
            f"Imported {result.get('name')} -> {result.get('path')}",
            f"  license: {result.get('license')} (commit {str(result.get('commit') or '')[:12]})",
            f"  discovered: {result.get('discovered')}",
        ]
        scripts = result.get("scripts_not_executed") or []
        if scripts:
            lines.append(
                "  scripts present (NOT executed; review before use): " + ", ".join(scripts[:12])
            )
        lines.append("  " + str(result.get("note") or ""))
        return "\n".join(lines)
    return f"Unknown catalog command '{parts[0]}'. Use `catalog help`."


if __name__ == "__main__":  # pragma: no cover - manual helper
    print(catalog_main(" ".join(sys.argv[1:]) or "help"))
