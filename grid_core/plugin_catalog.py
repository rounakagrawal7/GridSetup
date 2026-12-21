"""Plugin/skill catalog browser + pinned, license-checked importer.

Import rules (human approval is required because the tool is classified as an
external action):

* only catalog entries marked ``importable`` with a pinned commit are fetched;
* permissive licenses only (MIT / Apache-2.0 / CC-BY-4.0 markers must be
  present in the declared license files);
* git clone/fetch runs with argv (no shell), in a temporary directory;
* the skill folder is validated with GRID's Agent Skills validator and size /
  symlink limits before copying into the gitignored external skills folder;
* scripts shipped with an imported skill are never executed.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from grid_core.plugin_catalog_data import catalog_entries
from grid_core.plugins import PluginError, PluginManager, plugin_root_from_config
from grid_skilldocs import SkillDocManager
from grid_skill_portability import (
    EXTERNAL_ROOT,
    SkillPortabilityError,
    import_skill,
    validate_agent_skill,
)

SAFE_LICENSE_MARKERS = (
    "mit license",
    "apache license",
    "attribution 4.0 international",
)
ALLOWED_SOURCE_PREFIXES = ("https://github.com/", "file://", "http://127.0.0.1", "https://127.0.0.1")
MAX_REPO_FILES = 5000


def _entries(extra_entries: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    merged = catalog_entries()
    if extra_entries:
        merged.extend(dict(item) for item in extra_entries if isinstance(item, dict))
    return merged


def find_entry(
    entry_id: str,
    extra_entries: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    clean = str(entry_id or "").strip().lower()
    for entry in _entries(extra_entries):
        if str(entry.get("id") or "").lower() == clean:
            return entry
    return None


def _external_root(dest_root: Optional[Path | str] = None) -> Path:
    return Path(dest_root).expanduser() if dest_root else EXTERNAL_ROOT


def _is_plugin_entry(entry: Dict[str, Any]) -> bool:
    kind = str(entry.get("kind") or "").strip().lower()
    return kind in ("plugin", "tool-plugin") or bool(entry.get("local_path"))


def default_plugin_manager(plugin_manager: Optional[PluginManager] = None) -> PluginManager:
    if plugin_manager is not None:
        return plugin_manager
    try:
        from grid_core.config import load_config

        config = load_config() or {}
    except Exception:
        config = {}
    return PluginManager(plugin_root_from_config(config))


def _plugin_id_for(entry: Dict[str, Any]) -> str:
    return str(
        entry.get("plugin_id")
        or entry.get("install_as")
        or entry.get("id")
        or ""
    ).strip()


def plugin_catalog_entries(
    plugin_manager: Optional[PluginManager] = None,
) -> List[Dict[str, Any]]:
    """Return catalog plugin entries annotated with local install status."""
    manager = default_plugin_manager(plugin_manager)
    rows: List[Dict[str, Any]] = []
    for entry in _entries():
        if not _is_plugin_entry(entry):
            continue
        row = dict(entry)
        plugin_id = _plugin_id_for(row)
        installed = bool(plugin_id and manager.info(plugin_id) is not None)
        row["plugin_id"] = plugin_id
        row["installed"] = installed
        if installed:
            status = "installed"
        elif row.get("importable") and row.get("local_path"):
            status = "importable"
        else:
            status = str(row.get("risk") or "reference-only")
        row["status"] = status
        rows.append(row)
    return rows


def is_entry_installed(
    entry: Dict[str, Any],
    dest_root: Optional[Path | str] = None,
    repo_root: Optional[Path | str] = None,
    plugin_manager: Optional[PluginManager] = None,
) -> bool:
    root = Path(repo_root) if repo_root else Path(__file__).resolve().parent.parent
    if _is_plugin_entry(entry):
        plugin_id = _plugin_id_for(entry)
        if not plugin_id:
            return False
        manager = default_plugin_manager(plugin_manager)
        return manager.info(plugin_id) is not None
    if entry.get("bundled"):
        installed_path = str(entry.get("installed_path") or "").strip()
        if installed_path:
            return (root / installed_path).exists()
        return False
    install_as = str(entry.get("install_as") or entry.get("id") or "").strip()
    if entry.get("importable"):
        return (_external_root(dest_root) / install_as / "SKILL.md").is_file()
    return False


def catalog_list_text(
    query: str = "",
    *,
    dest_root: Optional[Path | str] = None,
    extra_entries: Optional[List[Dict[str, Any]]] = None,
    plugin_manager: Optional[PluginManager] = None,
) -> str:
    entries = _entries(extra_entries)
    manager = default_plugin_manager(plugin_manager)
    tokens = [token for token in re.split(r"\s+", str(query or "").lower().strip()) if token]
    matches = []
    for entry in entries:
        haystack = " ".join(
            str(entry.get(key) or "")
            for key in ("id", "name", "description", "category", "license", "kind")
        ).lower()
        if all(token in haystack for token in tokens):
            matches.append(entry)
    if not matches:
        return f"No catalog entries matched '{query}'."
    lines = [f"GRID catalog ({len(matches)} of {len(entries)} entries):"]
    for entry in matches:
        installed = is_entry_installed(entry, dest_root, plugin_manager=manager)
        if _is_plugin_entry(entry):
            if installed:
                status = "installed"
            elif entry.get("importable") and entry.get("local_path"):
                status = "importable-local"
            else:
                status = str(entry.get("risk") or "reference-only")
        elif entry.get("bundled"):
            status = "bundled" if installed else "missing"
        elif entry.get("importable"):
            status = "installed" if installed else "importable"
        else:
            status = str(entry.get("risk") or "reference-only")
        lines.append(
            f"- {entry.get('id')} [{entry.get('category', '?')}] ({status}) — "
            f"{entry.get('name')}: {entry.get('description')}"
        )
    lines.append("")
    lines.append(
        "Use `catalog_info <id>` for license/commit details and `catalog_import <id>` "
        "(approval required) to install an importable pinned skill or local plugin."
    )
    return "\n".join(lines)


def catalog_info_text(
    entry_id: str,
    *,
    dest_root: Optional[Path | str] = None,
    extra_entries: Optional[List[Dict[str, Any]]] = None,
    plugin_manager: Optional[PluginManager] = None,
) -> str:
    entry = find_entry(entry_id, extra_entries)
    if entry is None:
        return f"No catalog entry with id '{entry_id}'. Use `catalog_list`."
    manager = default_plugin_manager(plugin_manager)
    installed = is_entry_installed(entry, dest_root, plugin_manager=manager)
    lines = [
        f"{entry.get('name')} ({entry.get('id')})",
        f"  kind:        {entry.get('kind', 'skill')}",
        f"  category:    {entry.get('category', 'uncategorized')}",
        f"  license:     {entry.get('license', 'unknown')}",
        f"  status:      {'installed' if installed else 'not installed'}"
        + (" (bundled)" if entry.get("bundled") else ""),
        f"  description: {entry.get('description', '')}",
    ]
    if entry.get("source_url"):
        lines.append(f"  source:      {entry.get('source_url')}")
    if entry.get("commit"):
        lines.append(f"  commit:      {entry.get('commit')}")
    if entry.get("skill_path"):
        lines.append(f"  skill path:  {entry.get('skill_path')}")
    if _is_plugin_entry(entry):
        if entry.get("plugin_id"):
            lines.append(f"  plugin id:   {entry.get('plugin_id')}")
        if entry.get("local_path"):
            lines.append(f"  local path:  {entry.get('local_path')}")
    if entry.get("install_as"):
        lines.append(f"  installs as: {entry.get('install_as')}")
    if entry.get("notes"):
        lines.append(f"  notes:       {entry.get('notes')}")
    if _is_plugin_entry(entry):
        if entry.get("importable") and entry.get("local_path"):
            lines.append(
                "Import: `catalog_import "
                + str(entry.get("id"))
                + "` (approval required; installs the local plugin folder, "
                "disabled until enabled, hash-verified; imports are local-only)."
            )
        else:
            lines.append("Import: not importable by GRID (reference-only/license-gated).")
    elif entry.get("importable"):
        lines.append(
            "Import: `catalog_import "
            + str(entry.get("id"))
            + "` (external action, needs approval; clones the pinned commit and "
            "validates SKILL.md + license; scripts are never executed)."
        )
    else:
        lines.append("Import: not importable by GRID (bundled, reference-only, or license-gated).")
    return "\n".join(lines)


def _run_git(args: List[str], cwd: Path, timeout: float = 90.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _validate_license(root: Path, entry: Dict[str, Any]) -> Tuple[bool, str]:
    markers = [
        str(marker)
        for marker in (entry.get("license_markers") or [])
        if str(marker).strip()
    ]
    if not markers:
        return False, "catalog entry has no expected license marker"
    for marker in markers:
        if not any(safe in marker.lower() for safe in SAFE_LICENSE_MARKERS):
            return False, f"license marker '{marker}' is not on the permissive allowlist"
    files = entry.get("license_files") or ["LICENSE"]
    if isinstance(files, str):
        files = [files]
    combined = ""
    for name in files:
        candidate = (root / str(name)).resolve()
        try:
            candidate.relative_to(root.resolve())
        except ValueError:
            return False, f"invalid license file path: {name}"
        if not candidate.is_file():
            return False, f"missing license file: {name}"
        try:
            combined += "\n" + candidate.read_text(encoding="utf-8", errors="replace")[:200_000]
        except OSError:
            return False, f"could not read license file: {name}"
    lowered = combined.lower()
    for marker in markers:
        if marker.lower() not in lowered:
            return False, f"license marker not found: {marker}"
    return True, ""


def _symlink_in_tree(root: Path) -> Optional[str]:
    for path in root.rglob("*"):
        if path.is_symlink():
            return str(path.relative_to(root))
    return None


def _import_local_plugin(
    entry: Dict[str, Any],
    *,
    plugin_manager: Optional[PluginManager] = None,
    repo_root: Optional[Path | str] = None,
) -> Dict[str, Any]:
    clean_id = str(entry.get("id") or "")
    if not entry.get("importable"):
        reason = str(entry.get("risk") or "reference-only/bundled")
        return {
            "ok": False,
            "error": (
                f"entry '{clean_id}' is not importable ({reason}); "
                f"license/notes: {entry.get('license')} — {entry.get('notes') or ''}"
            ).strip(),
        }
    local_path = str(entry.get("local_path") or "").strip()
    if not local_path:
        return {
            "ok": False,
            "error": "plugin catalog imports are local-only (local_path required; no remote downloads)",
        }
    rel = Path(local_path)
    if rel.is_absolute() or ".." in rel.parts:
        return {"ok": False, "error": "invalid plugin local_path"}
    root = Path(repo_root) if repo_root else Path(__file__).resolve().parent.parent
    source = (root / rel).resolve()
    try:
        source.relative_to(root.resolve())
    except ValueError:
        return {"ok": False, "error": "plugin local_path escapes the checkout"}
    if not source.is_dir():
        return {"ok": False, "error": f"local plugin folder not found: {local_path}"}
    manager = default_plugin_manager(plugin_manager)
    try:
        row = manager.install(source)
    except PluginError as exc:
        return {"ok": False, "error": str(exc)}
    expected_id = str(entry.get("plugin_id") or "").strip()
    if expected_id and row.get("id") != expected_id:
        try:
            manager.remove(str(row.get("id")))
        except PluginError:
            pass
        return {
            "ok": False,
            "error": f"plugin id mismatch: expected {expected_id}, manifest declared {row.get('id')}",
        }
    return {
        "ok": True,
        "kind": "plugin",
        "id": clean_id,
        "plugin_id": row.get("id"),
        "name": row.get("name"),
        "version": row.get("version"),
        "path": str(manager.plugin_dir(str(row.get("id")))),
        "license": row.get("license"),
        "plugin": row,
        "enabled": False,
        "note": (
            "Installed from a local catalog folder, disabled by default; "
            "review and enable it explicitly."
        ),
    }


def import_catalog_entry(
    entry_id: str,
    *,
    dest_root: Optional[Path | str] = None,
    work_dir: Optional[Path | str] = None,
    extra_entries: Optional[List[Dict[str, Any]]] = None,
    timeout: float = 90.0,
    plugin_manager: Optional[PluginManager] = None,
    repo_root: Optional[Path | str] = None,
) -> Dict[str, Any]:
    entry = find_entry(entry_id, extra_entries)
    if entry is None:
        return {"ok": False, "error": f"catalog entry not found: {entry_id}"}
    if _is_plugin_entry(entry):
        return _import_local_plugin(
            entry, plugin_manager=plugin_manager, repo_root=repo_root
        )
    clean_id = str(entry.get("id"))
    if not entry.get("importable"):
        reason = str(entry.get("risk") or "reference-only/bundled")
        return {
            "ok": False,
            "error": (
                f"entry '{clean_id}' is not importable ({reason}); "
                f"license/notes: {entry.get('license')} — {entry.get('notes') or ''}"
            ).strip(),
        }
    source = str(entry.get("source_url") or "").strip()
    commit = str(entry.get("commit") or "").strip()
    if not commit or not re.fullmatch(r"[a-f0-9]{7,40}", commit):
        return {"ok": False, "error": "importable entries must be pinned to a commit"}
    if not source.startswith(ALLOWED_SOURCE_PREFIXES):
        return {"ok": False, "error": "source URL must be an https GitHub URL or local file URL"}
    if shutil.which("git") is None:
        return {"ok": False, "error": "git is not installed or not on PATH"}
    install_as = str(entry.get("install_as") or clean_id).strip()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", install_as):
        return {"ok": False, "error": "catalog install_as must be a hyphenated skill name"}
    target_root = _external_root(dest_root)
    if (target_root / install_as).exists():
        return {"ok": False, "error": f"skill '{install_as}' is already installed"}
    if dest_root is None and not source.startswith("https://github.com/"):
        # Non-GitHub/test sources must provide an explicit destination in tests.
        return {"ok": False, "error": "only https://github.com sources are allowed"}
    temp_parent = Path(work_dir).expanduser() if work_dir else None
    temp = tempfile.mkdtemp(prefix="grid-catalog-", dir=str(temp_parent) if temp_parent else None)
    repo = Path(temp) / "repo"
    try:
        is_local = not source.startswith("https://")
        if is_local:
            clone = _run_git(["clone", "--no-checkout", source, str(repo)], Path(temp), timeout)
        else:
            clone = _run_git(
                ["clone", "--depth", "1", "--no-checkout", source, str(repo)],
                Path(temp),
                timeout,
            )
        if clone.returncode != 0:
            detail = (clone.stderr or clone.stdout or "").strip()[-300:]
            return {"ok": False, "error": f"git clone failed: {detail or 'unknown error'}"}
        if not commit:
            return {"ok": False, "error": "commit is required"}
        if not is_local:
            fetch = _run_git(["fetch", "--depth", "1", "origin", commit], repo, timeout)
            if fetch.returncode != 0:
                detail = (fetch.stderr or fetch.stdout or "").strip()[-300:]
                return {
                    "ok": False,
                    "error": f"could not fetch pinned commit {commit}: {detail}",
                }
        checkout = _run_git(["checkout", "--detach", commit], repo, timeout)
        if checkout.returncode != 0:
            detail = (checkout.stderr or checkout.stdout or "").strip()[-300:]
            return {"ok": False, "error": f"git checkout failed: {detail}"}
        head = _run_git(["rev-parse", "HEAD"], repo, 20)
        actual_commit = (head.stdout or "").strip()
        if head.returncode != 0 or not actual_commit.startswith(commit):
            return {
                "ok": False,
                "error": f"commit mismatch: expected {commit}, got {actual_commit[:40] or '?'}",
            }
        total_files = 0
        for path in repo.rglob("*"):
            if ".git" in path.parts:
                continue
            if path.is_file() or path.is_symlink():
                total_files += 1
                if total_files > MAX_REPO_FILES:
                    return {"ok": False, "error": "repository has too many files"}
        symlink = _symlink_in_tree(repo)
        if symlink:
            return {"ok": False, "error": f"repository contains a symlink: {symlink}"}
        rel_skill = str(entry.get("skill_path") or ".").strip().strip("/") or "."
        if ".." in Path(rel_skill).parts:
            return {"ok": False, "error": "invalid skill_path"}
        skill_src = (
            repo.resolve()
            if rel_skill == "."
            else (repo / rel_skill).resolve()
        )
        try:
            skill_src.relative_to(repo.resolve())
        except ValueError:
            return {"ok": False, "error": "skill_path escapes the repository"}
        if not (skill_src / "SKILL.md").is_file():
            return {"ok": False, "error": f"missing SKILL.md in {rel_skill}"}
        license_ok, license_error = _validate_license(repo, entry)
        if not license_ok:
            return {"ok": False, "error": license_error}
        staged = Path(temp) / "package" / install_as
        staged.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            skill_src,
            staged,
            symlinks=True,
            ignore=shutil.ignore_patterns(".git", "__pycache__", ".DS_Store"),
        )
        if entry.get("normalize_prefixed_name"):
            from grid_core.plugin_bundle import _normalize_prefixed_skill_name

            _normalize_prefixed_skill_name(staged)
        try:
            validate_agent_skill(staged, require_agent_name=True)
            imported = import_skill(staged, dest_root=target_root, force=False)
        except SkillPortabilityError as exc:
            return {"ok": False, "error": f"import failed: {exc}"}
        scripts = [
            str(path.relative_to(staged)).replace("\\", "/")
            for path in staged.rglob("*")
            if path.is_file() and path.suffix.lower() in (".py", ".sh", ".js", ".ps1", ".bat", ".cmd")
        ]
        discovered = SkillDocManager([target_root]).skills.get(install_as)
        return {
            "ok": True,
            "id": clean_id,
            "name": imported.get("name"),
            "path": imported.get("path"),
            "commit": actual_commit,
            "license": entry.get("license"),
            "scripts_not_executed": scripts,
            "discovered": bool(discovered and not discovered.error),
            "note": (
                "Installed into skill_library/external/ (gitignored). Scripts were "
                "not executed; review them before enabling if any are present."
            ),
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "git operation timed out"}
    except Exception as exc:
        return {"ok": False, "error": f"import failed: {exc}"}
    finally:
        shutil.rmtree(temp, ignore_errors=True)
