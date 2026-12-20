"""Fail-closed local content plugin runtime.

Plugins are local folders with ``grid-plugin.json`` adding prompts/skills only.
Executable code plugins are deliberately rejected in this first runtime slice.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

API_VERSION = "1"
PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
ALLOWED_LICENSES = {
    "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC",
    "MPL-2.0", "CC-BY-4.0", "CC0-1.0",
}
ALLOWED_PERMISSIONS = {"prompts", "skills"}
ALLOWED_SUFFIXES = {".md", ".txt", ".json", ".yaml", ".yml"}
MAX_FILES = 100
MAX_FILE_BYTES = 1_000_000
MAX_TOTAL_BYTES = 5_000_000


class PluginError(ValueError):
    pass


def _sha256_tree(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def validate_manifest(folder: Path) -> Dict[str, Any]:
    folder = Path(folder)
    if not folder.is_dir():
        raise PluginError("plugin source folder not found")
    manifest_path = folder / "grid-plugin.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise PluginError("missing grid-plugin.json")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PluginError(f"invalid grid-plugin.json: {exc}") from exc
    if not isinstance(manifest, dict):
        raise PluginError("manifest must be a JSON object")
    plugin_id = str(manifest.get("id") or "").strip()
    if not PLUGIN_ID_RE.fullmatch(plugin_id):
        raise PluginError("invalid plugin id")
    for field in ("name", "description", "author"):
        value = str(manifest.get(field) or "").strip()
        if not value or len(value) > 200:
            raise PluginError(f"invalid or missing field: {field}")
    if not VERSION_RE.fullmatch(str(manifest.get("version") or "").strip()):
        raise PluginError("version must be x.y.z")
    if str(manifest.get("api_version") or "") != API_VERSION:
        raise PluginError("unsupported plugin api_version")
    license_name = str(manifest.get("license") or "").strip()
    if license_name not in ALLOWED_LICENSES:
        raise PluginError(f"license not allowed: {license_name or '(missing)'}")
    kind = str(manifest.get("kind") or "content").strip().lower()
    if kind != "content":
        raise PluginError("code/tool plugins are not supported by this runtime")
    permissions = manifest.get("permissions") or ["prompts"]
    if not isinstance(permissions, list) or any(
        str(item) not in ALLOWED_PERMISSIONS for item in permissions
    ):
        raise PluginError("unsupported plugin permission")
    if not permissions:
        raise PluginError("at least one plugin permission is required")
    files = []
    total = 0
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise PluginError("plugin folders may not contain symlinks")
        if path.is_dir():
            continue
        rel = path.relative_to(folder)
        if rel.as_posix() == "grid-plugin.json":
            continue
        if path.suffix.lower() not in ALLOWED_SUFFIXES:
            raise PluginError(f"file type not allowed in content plugin: {rel.as_posix()}")
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            raise PluginError(f"plugin file too large: {rel.as_posix()}")
        total += size
        if total > MAX_TOTAL_BYTES:
            raise PluginError("plugin exceeds total size limit")
        files.append(rel.as_posix())
        if len(files) > MAX_FILES:
            raise PluginError("plugin has too many files")
    if not files:
        raise PluginError("plugin contains no content files")
    return {
        "id": plugin_id,
        "name": str(manifest["name"]).strip(),
        "version": str(manifest["version"]).strip(),
        "description": str(manifest["description"]).strip(),
        "author": str(manifest["author"]).strip(),
        "license": license_name,
        "api_version": API_VERSION,
        "kind": "content",
        "permissions": list(dict.fromkeys(str(item) for item in permissions)),
        "files": files,
    }


class PluginManager:
    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root) if root else Path("refs/plugins")
        self.installed_dir = self.root / "installed"
        self.state_file = self.root / "state.json"
        self._state: Dict[str, Any] = self._load()

    def _load(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("plugins"), dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"plugins": {}}

    def _save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temp = self.state_file.with_suffix(".tmp")
        temp.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
        temp.replace(self.state_file)

    def _dir(self, plugin_id: str) -> Path:
        return self.installed_dir / plugin_id

    def _integrity_ok(self, row: Dict[str, Any]) -> bool:
        folder = self._dir(str(row.get("id") or ""))
        if not folder.is_dir():
            return False
        try:
            return _sha256_tree(folder) == row.get("sha256")
        except OSError:
            return False

    def list_plugins(self) -> List[Dict[str, Any]]:
        rows = []
        for plugin_id in sorted(self._state.get("plugins", {})):
            row = dict(self._state["plugins"][plugin_id])
            row["integrity_ok"] = self._integrity_ok(row)
            row["enabled"] = bool(row.get("enabled")) and row["integrity_ok"]
            rows.append(row)
        return rows

    def info(self, plugin_id: str) -> Optional[Dict[str, Any]]:
        row = self._state.get("plugins", {}).get(plugin_id)
        if not isinstance(row, dict):
            return None
        item = dict(row)
        item["integrity_ok"] = self._integrity_ok(item)
        item["enabled"] = bool(item.get("enabled")) and item["integrity_ok"]
        return item

    def install(self, source_dir: Path) -> Dict[str, Any]:
        source = Path(source_dir).expanduser().resolve()
        manifest = validate_manifest(source)
        plugin_id = manifest["id"]
        if plugin_id in self._state.get("plugins", {}):
            raise PluginError(f"plugin already installed: {plugin_id}")
        self.installed_dir.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix=f".{plugin_id}-", dir=str(self.installed_dir)))
        try:
            target = temp / plugin_id
            shutil.copytree(source, target, symlinks=False)
            sha = _sha256_tree(target)
            final = self._dir(plugin_id)
            if final.exists():
                raise PluginError(f"plugin directory already exists: {plugin_id}")
            target.replace(final)
            row = {
                **manifest,
                "sha256": sha,
                "enabled": False,
                "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            self._state.setdefault("plugins", {})[plugin_id] = row
            self._save()
        finally:
            shutil.rmtree(temp, ignore_errors=True)
        return self.info(plugin_id) or row

    def set_enabled(self, plugin_id: str, enabled: bool) -> Dict[str, Any]:
        row = self._state.get("plugins", {}).get(plugin_id)
        if not isinstance(row, dict):
            raise PluginError("plugin not found")
        if enabled and not self._integrity_ok(row):
            raise PluginError("plugin integrity check failed; reinstall required")
        row["enabled"] = bool(enabled)
        self._save()
        return self.info(plugin_id) or row

    def remove(self, plugin_id: str) -> bool:
        if plugin_id not in self._state.get("plugins", {}):
            raise PluginError("plugin not found")
        folder = self._dir(plugin_id)
        if folder.exists():
            shutil.rmtree(folder)
        self._state["plugins"].pop(plugin_id, None)
        self._save()
        return True

    def active_content(self) -> List[Dict[str, Any]]:
        rows = []
        for row in self.list_plugins():
            if not row.get("enabled"):
                continue
            folder = self._dir(row["id"])
            prompts: Dict[str, str] = {}
            for rel in row.get("files", []):
                if not rel.endswith(".md"):
                    continue
                try:
                    text = (folder / rel).read_text(encoding="utf-8")[:8000]
                except OSError:
                    continue
                prompts[rel] = text
            rows.append({
                "id": row["id"],
                "name": row["name"],
                "permissions": row.get("permissions", []),
                "files": prompts,
            })
        return rows
