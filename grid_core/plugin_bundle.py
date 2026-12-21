"""Safe skills-only importer for common agent plugin-bundle layouts.

Supported manifests:
  * ``.codex-plugin/plugin.json``
  * ``.cursor-plugin/plugin.json``
  * ``.claude-plugin/plugin.json``
  * root ``plugin.json``

Only ``SKILL.md`` folders are imported (into ``skill_library/external`` by
default). MCP configs, commands, hooks, rules and agents are surfaced as
reference-only metadata and are never executed or enabled. This is an explicit
local import, not an auto-install path.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from grid_skill_portability import (
    EXTERNAL_ROOT,
    SkillPortabilityError,
    import_skill,
    is_agent_skill_name,
    validate_agent_skill,
)

MANIFEST_CANDIDATES: Tuple[Tuple[str, str], ...] = (
    (".codex-plugin/plugin.json", "codex"),
    (".cursor-plugin/plugin.json", "cursor"),
    (".claude-plugin/plugin.json", "claude"),
    ("plugin.json", "generic"),
)
MAX_MANIFEST_BYTES = 500_000
MAX_BUNDLE_SKILLS = 80
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}
REFERENCE_ONLY_CANDIDATES = (
    ".mcp.json",
    "mcp.json",
    ".app.json",
    "hooks.json",
    "commands",
    "rules",
    "agents",
    ".claude-plugin/hooks",
    ".claude-plugin/commands",
)
SCRIPT_SUFFIXES = {".py", ".sh", ".bash", ".js", ".mjs", ".ts", ".ps1", ".bat", ".cmd"}


class PluginBundleError(ValueError):
    pass


def _read_manifest(path: Path) -> Dict[str, Any]:
    try:
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            raise PluginBundleError(f"manifest is too large: {path.name}")
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except PluginBundleError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PluginBundleError(f"invalid plugin manifest {path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise PluginBundleError("plugin manifest must be a JSON object")
    return data


def inspect_plugin_bundle(root: Path | str) -> Dict[str, Any]:
    """Detect a plugin bundle manifest and return safe metadata."""
    root_path = Path(root).expanduser().resolve()
    if not root_path.is_dir():
        raise PluginBundleError(f"plugin bundle folder not found: {root_path}")
    manifest_path: Optional[Path] = None
    fmt = ""
    for rel, kind in MANIFEST_CANDIDATES:
        candidate = root_path / rel
        if candidate.is_symlink():
            raise PluginBundleError(f"plugin manifest may not be a symlink: {rel}")
        if candidate.is_file():
            manifest_path = candidate
            fmt = kind
            break
    if manifest_path is None:
        raise PluginBundleError(
            "no plugin manifest found (.codex-plugin/plugin.json, "
            ".cursor-plugin/plugin.json, .claude-plugin/plugin.json or plugin.json)"
        )
    data = _read_manifest(manifest_path)
    reference: List[str] = []
    for rel in REFERENCE_ONLY_CANDIDATES:
        candidate = root_path / rel
        if candidate.exists() or candidate.is_symlink():
            reference.append(rel)
    return {
        "root": str(root_path),
        "format": fmt,
        "manifest": str(manifest_path.relative_to(root_path)).replace("\\", "/"),
        "name": str(data.get("name") or root_path.name).strip()[:160],
        "version": str(data.get("version") or "").strip()[:80],
        "description": str(data.get("description") or "").strip()[:500],
        "reference_only": reference,
    }


def _discover_skill_dirs(root: Path) -> List[Path]:
    found: List[Path] = []
    for current, dirnames, filenames in os.walk(root):
        current_path = Path(current)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in SKIP_DIRS and not (current_path / name).is_symlink()
        )
        if "SKILL.md" in filenames:
            found.append(current_path)
            if len(found) > MAX_BUNDLE_SKILLS:
                raise PluginBundleError(
                    f"bundle contains too many skills (limit {MAX_BUNDLE_SKILLS})"
                )
    found.sort(key=lambda p: str(p.relative_to(root)).lower())
    return found


def _frontmatter_parts(text: str) -> Optional[Tuple[str, str]]:
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    return parts[1], parts[2]


def _normalize_prefixed_skill_name(stage: Path) -> bool:
    """Rewrite ``prefix::folder-name`` skill frontmatter to the folder name.

    Some upstream plugin ecosystems namespace skill names with ``::`` which is
    not valid in the Agent Skills folder/name format. Only a pure namespace
    prefix is removed when the suffix already matches the package folder.
    """
    skill_file = stage / "SKILL.md"
    folder = stage.name
    if not is_agent_skill_name(folder):
        return False
    try:
        text = skill_file.read_text(encoding="utf-8")
    except OSError:
        return False
    parts = _frontmatter_parts(text)
    if parts is None:
        return False
    front, body = parts
    match = re.search(r"(?m)^name:\s*([^\r\n#]+?)\s*$", front)
    if not match:
        return False
    raw_name = match.group(1).strip().strip('"').strip("'")
    if "::" not in raw_name:
        return False
    suffix = raw_name.rsplit("::", 1)[-1].strip()
    if suffix != folder:
        return False
    new_front = (
        front[: match.start()]
        + f"name: {folder}"
        + front[match.end() :]
    )
    skill_file.write_text(f"---{new_front}---{body}", encoding="utf-8")
    return True


def _copy_root_notices(root: Path, stage: Path) -> List[str]:
    copied: List[str] = []
    for pattern in ("LICENSE*", "NOTICE*", "COPYING*"):
        for source in sorted(root.glob(pattern)):
            if not source.is_file() or source.is_symlink():
                continue
            target = stage / source.name
            if target.exists():
                continue
            try:
                shutil.copy2(source, target)
            except OSError:
                continue
            copied.append(source.name)
    return copied


def _skill_scripts(stage: Path) -> List[str]:
    scripts = []
    for path in sorted(stage.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        if path.name == "SKILL.md" or path.suffix.lower() not in SCRIPT_SUFFIXES:
            continue
        scripts.append(str(path.relative_to(stage)).replace("\\", "/"))
    return scripts[:80]


def import_plugin_bundle(
    source: Path | str,
    *,
    dest_root: Optional[Path | str] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Import only the SKILL.md skills from a local plugin bundle."""
    try:
        info = inspect_plugin_bundle(source)
    except PluginBundleError as exc:
        return {"ok": False, "error": str(exc), "imported": [], "skipped": []}
    root = Path(info["root"])
    try:
        skill_dirs = _discover_skill_dirs(root)
    except PluginBundleError as exc:
        return {"ok": False, "error": str(exc), "bundle": info, "imported": [], "skipped": []}
    if not skill_dirs:
        return {
            "ok": False,
            "error": "bundle has no SKILL.md skills to import",
            "bundle": info,
            "imported": [],
            "skipped": [],
        }
    target_root = Path(dest_root or EXTERNAL_ROOT).expanduser().resolve()
    imported: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="grid-bundle-") as tmp:
        temp_root = Path(tmp)
        for index, skill_dir in enumerate(skill_dirs):
            relative = str(skill_dir.relative_to(root)).replace("\\", "/") or "."
            stage_parent = temp_root / f"{index:03d}"
            stage = stage_parent / skill_dir.name
            stage_parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copytree(
                    skill_dir,
                    stage,
                    symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__", ".git", ".DS_Store"),
                )
            except OSError as exc:
                skipped.append({"path": relative, "error": f"copy failed: {exc}"})
                continue
            normalized = _normalize_prefixed_skill_name(stage)
            notices = _copy_root_notices(root, stage)
            try:
                validate_agent_skill(stage, require_agent_name=True)
                result = import_skill(stage, dest_root=target_root, force=force)
            except SkillPortabilityError as exc:
                skipped.append(
                    {"path": relative, "error": str(exc), "normalized_name": normalized}
                )
                continue
            imported.append(
                {
                    **result,
                    "bundle_path": relative,
                    "normalized_name": bool(normalized),
                    "notices_copied": notices,
                    "scripts_not_executed": _skill_scripts(stage),
                }
            )
    result = {
        "ok": bool(imported),
        "bundle": info,
        "imported": imported,
        "skipped": skipped,
        "count": len(imported),
        "skipped_count": len(skipped),
        "note": (
            "Imported SKILL.md folders only. MCP configs, commands, hooks, rules, "
            "agents and scripts were not executed or enabled; review imported "
            "scripts before running them."
        ),
    }
    if not imported:
        result["error"] = "no skills imported"
    return result
