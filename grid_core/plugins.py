"""Fail-closed local plugin runtime.

Plugins are local folders with ``grid-plugin.json`` adding prompts/skills
(content plugins) or a single pure-computation Python tool entry (tool
plugins). Installs are disabled by default, hash-verified and audited.
Tool plugins run in an isolated worker with an audit hook and no approval for
filesystem/network/subprocess access. Enabled tool plugins are exposed to the
normal agent tool registry under ``plugin_<id>``.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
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
ALLOWED_PERMISSIONS = {"prompts", "skills", "tool"}
ALLOWED_SUFFIXES = {".md", ".txt", ".json", ".yaml", ".yml"}
MAX_FILES = 100
MAX_FILE_BYTES = 1_000_000
MAX_TOOL_BYTES = 256_000
MAX_TOTAL_BYTES = 5_000_000
DEFAULT_TOOL_TIMEOUT_SECONDS = 10.0
MAX_TOOL_OUTPUT_BYTES = 64_000

# The worker compiles the plugin before installing an audit hook that blocks
# filesystem, network, subprocess and ctypes escape hatches. Tool plugins in
# this runtime slice are pure-computation plugins with declared permission "tool".
_TOOL_RUNNER = r'''
import json
import sys
import types

plugin_file = sys.argv[1]
payload = json.loads(sys.stdin.read() or "{}")
plugin_source = open(plugin_file, "r", encoding="utf-8").read()
code = compile(plugin_source, plugin_file, "exec")

BLOCKED_IMPORTS = {
    "ctypes", "_ctypes", "cffi", "subprocess", "multiprocessing", "socket",
    "http", "urllib", "requests", "ftplib", "smtplib", "telnetlib",
    "webbrowser", "pty", "fcntl", "signal", "shutil", "tempfile",
}
BLOCKED_EVENTS = {
    "open", "os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.chmod",
    "os.chown", "os.system", "os.spawn", "os.exec", "os.fork", "os.posix_spawn",
    "subprocess.Popen", "socket.connect", "socket.bind", "socket.getaddrinfo",
    "socket.gethostbyname", "http.client.connect", "urllib.Request",
}

def _hook(event, args):
    if event in BLOCKED_EVENTS or event.startswith("socket."):
        raise PermissionError("plugin permission denied: " + event)
    if event == "import" and args and str(args[0]).split(".")[0] in BLOCKED_IMPORTS:
        raise PermissionError("plugin import denied: " + str(args[0]))

real_stdout = sys.stdout
sys.stdout = sys.stderr
try:
    sys.addaudithook(_hook)
    module = types.ModuleType("grid_plugin")
    module.__file__ = plugin_file
    exec(code, module.__dict__)
    run = getattr(module, "run", None)
    if not callable(run):
        raise RuntimeError("plugin must define run(input: str) -> str")
    result = run(str(payload.get("input") or ""))
    if not isinstance(result, str):
        result = json.dumps(result, ensure_ascii=False, default=str)
    real_stdout.write(json.dumps({"ok": True, "result": result[:200000]}, ensure_ascii=False))
finally:
    sys.stdout = real_stdout
'''


class PluginError(ValueError):
    pass


def plugin_root_from_config(config: Any = None) -> Path:
    """Resolve the configured plugin storage directory (default refs/plugins)."""
    cfg = config if isinstance(config, dict) else {}
    section = cfg.get("plugins") if isinstance(cfg.get("plugins"), dict) else {}
    raw = str(section.get("dir") or "refs/plugins").strip() or "refs/plugins"
    return Path(raw).expanduser()


def _is_generated_bytecode(relative: Path) -> bool:
    """Ignore Python bytecode caches created by compileall/tests."""
    return "__pycache__" in relative.parts or relative.suffix.lower() in (".pyc", ".pyo")


def _sha256_tree(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root)
        if _is_generated_bytecode(rel):
            continue
        rel_posix = rel.as_posix()
        digest.update(rel_posix.encode("utf-8"))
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
    if kind not in ("content", "tool"):
        raise PluginError(f"unsupported plugin kind: {kind}")
    permissions = manifest.get("permissions") or (["prompts"] if kind == "content" else ["tool"])
    if not isinstance(permissions, list) or not permissions or any(
        str(item) not in ALLOWED_PERMISSIONS for item in permissions
    ):
        raise PluginError("unsupported plugin permission")
    if kind == "tool" and "tool" not in permissions:
        raise PluginError("tool plugins require the 'tool' permission")
    if kind == "content" and "tool" in permissions:
        raise PluginError("content plugins may not request the 'tool' permission")
    entry = ""
    if kind == "tool":
        if set(permissions) - {"tool"}:
            raise PluginError("tool plugins may only declare the 'tool' permission")
        raw_entry = str(manifest.get("entry") or "").strip()
        if not raw_entry:
            raise PluginError("tool plugins require an entry script")
        entry_path = (folder / raw_entry).resolve()
        try:
            entry_rel = entry_path.relative_to(folder.resolve()).as_posix()
        except ValueError as exc:
            raise PluginError("entry must stay inside the plugin folder") from exc
        if not entry_rel.endswith(".py"):
            raise PluginError("tool plugin entry must be a .py file")
        if not entry_path.is_file() or entry_path.is_symlink():
            raise PluginError("tool plugin entry file is missing")
        entry = entry_rel
    files = []
    total = 0
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if _is_generated_bytecode(rel):
            continue
        if path.is_symlink():
            raise PluginError("plugin folders may not contain symlinks")
        if path.is_dir():
            continue
        rel_posix = rel.as_posix()
        if rel_posix == "grid-plugin.json":
            continue
        is_entry = bool(entry and rel_posix == entry)
        if is_entry:
            if path.stat().st_size > MAX_TOOL_BYTES:
                raise PluginError(f"plugin entry too large: {rel_posix}")
        elif rel.suffix.lower() not in ALLOWED_SUFFIXES or path.suffix.lower() == ".py":
            raise PluginError(f"file type not allowed in plugin: {rel_posix}")
        if path.stat().st_size > MAX_FILE_BYTES and not is_entry:
            raise PluginError(f"plugin file too large: {rel_posix}")
        total += path.stat().st_size
        if total > MAX_TOTAL_BYTES:
            raise PluginError("plugin exceeds total size limit")
        files.append(rel_posix)
        if len(files) > MAX_FILES:
            raise PluginError("plugin has too many files")
    if not files:
        raise PluginError("plugin contains no content files")
    if kind == "tool" and entry not in files:
        raise PluginError("tool plugin entry not found")
    return {
        "id": plugin_id,
        "name": str(manifest["name"]).strip(),
        "version": str(manifest["version"]).strip(),
        "description": str(manifest["description"]).strip(),
        "author": str(manifest["author"]).strip(),
        "license": license_name,
        "api_version": API_VERSION,
        "kind": kind,
        "entry": entry,
        "tool_name": f"plugin_{plugin_id.replace('-', '_')}" if kind == "tool" else "",
        "permissions": list(dict.fromkeys(str(item) for item in permissions)),
        "files": files,
    }


class PluginManager:
    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root) if root else Path("refs/plugins")
        self.installed_dir = self.root / "installed"
        self.state_file = self.root / "state.json"
        self._state_sig: Optional[tuple] = None
        self._state: Dict[str, Any] = self._load()

    def _state_signature(self) -> Optional[tuple]:
        try:
            stat = self.state_file.stat()
            return (stat.st_mtime_ns, stat.st_size)
        except OSError:
            return None

    def _load(self) -> Dict[str, Any]:
        self._state_sig = self._state_signature()
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("plugins"), dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"plugins": {}}

    def _refresh_state(self) -> None:
        sig = self._state_signature()
        if sig != self._state_sig:
            self._state = self._load()

    def _save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temp = self.state_file.with_suffix(".tmp")
        temp.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
        temp.replace(self.state_file)
        self._state_sig = self._state_signature()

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
        self._refresh_state()
        rows = []
        for plugin_id in sorted(self._state.get("plugins", {})):
            row = dict(self._state["plugins"][plugin_id])
            row["integrity_ok"] = self._integrity_ok(row)
            row["enabled"] = bool(row.get("enabled")) and row["integrity_ok"]
            rows.append(row)
        return rows

    def info(self, plugin_id: str) -> Optional[Dict[str, Any]]:
        self._refresh_state()
        row = self._state.get("plugins", {}).get(plugin_id)
        if not isinstance(row, dict):
            return None
        item = dict(row)
        item["integrity_ok"] = self._integrity_ok(item)
        item["enabled"] = bool(item.get("enabled")) and item["integrity_ok"]
        return item

    def install(self, source_dir: Path) -> Dict[str, Any]:
        self._refresh_state()
        source = Path(source_dir).expanduser().resolve()
        manifest = validate_manifest(source)
        plugin_id = manifest["id"]
        if plugin_id in self._state.get("plugins", {}):
            raise PluginError(f"plugin already installed: {plugin_id}")
        self.installed_dir.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix=f".{plugin_id}-", dir=str(self.installed_dir)))
        try:
            target = temp / plugin_id
            shutil.copytree(
                source,
                target,
                symlinks=False,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
            )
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

    def plugin_dir(self, plugin_id: str) -> Path:
        return self._dir(plugin_id)

    def set_enabled(self, plugin_id: str, enabled: bool) -> Dict[str, Any]:
        self._refresh_state()
        row = self._state.get("plugins", {}).get(plugin_id)
        if not isinstance(row, dict):
            raise PluginError("plugin not found")
        if enabled and not self._integrity_ok(row):
            raise PluginError("plugin integrity check failed; reinstall required")
        row["enabled"] = bool(enabled)
        self._save()
        return self.info(plugin_id) or row

    def remove(self, plugin_id: str) -> bool:
        self._refresh_state()
        if plugin_id not in self._state.get("plugins", {}):
            raise PluginError("plugin not found")
        folder = self._dir(plugin_id)
        if folder.exists():
            shutil.rmtree(folder)
        self._state["plugins"].pop(plugin_id, None)
        self._save()
        return True

    def active_tools(self) -> List[Dict[str, Any]]:
        rows = []
        for row in self.list_plugins():
            if not row.get("enabled") or row.get("kind") != "tool":
                continue
            rows.append({
                "id": row["id"],
                "name": row["name"],
                "version": row.get("version", ""),
                "tool_name": row.get("tool_name") or f"plugin_{str(row['id']).replace('-', '_')}",
                "description": row.get("description", ""),
                "permissions": row.get("permissions", []),
            })
        return rows

    def run_tool(
        self,
        plugin_id: str,
        input_text: str = "",
        timeout: float = DEFAULT_TOOL_TIMEOUT_SECONDS,
    ) -> str:
        info = self.info(plugin_id)
        if info is None:
            raise PluginError("plugin not found")
        if info.get("kind") != "tool":
            raise PluginError("plugin is not a tool plugin")
        if not info.get("integrity_ok"):
            raise PluginError("plugin integrity check failed; reinstall required")
        if not info.get("enabled"):
            raise PluginError("plugin is disabled")
        entry_rel = str(info.get("entry") or "")
        folder = self._dir(plugin_id)
        entry_path = (folder / entry_rel).resolve()
        try:
            entry_path.relative_to(folder.resolve())
        except ValueError as exc:
            raise PluginError("plugin entry escaped its folder") from exc
        if not entry_path.is_file():
            raise PluginError("plugin entry file is missing")
        timeout = max(0.2, min(float(timeout or DEFAULT_TOOL_TIMEOUT_SECONDS), 30.0))
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-c", _TOOL_RUNNER, str(entry_path)],
                input=json.dumps({"input": str(input_text or "")}),
                text=True,
                capture_output=True,
                timeout=timeout,
                cwd=str(folder),
                env={
                    "PYTHONIOENCODING": "utf-8",
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
            )
        except subprocess.TimeoutExpired as exc:
            raise PluginError(f"plugin timed out after {timeout:g}s") from exc
        except OSError as exc:
            raise PluginError(f"plugin worker failed to start: {exc}") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            message = detail[-1][:300] if detail else f"exit {proc.returncode}"
            raise PluginError(f"plugin failed: {message}")
        raw = (proc.stdout or "").strip()
        if len(raw.encode("utf-8", errors="replace")) > MAX_TOOL_OUTPUT_BYTES:
            raise PluginError("plugin output exceeds size limit")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PluginError("plugin returned invalid output") from exc
        if not isinstance(payload, dict) or not payload.get("ok"):
            raise PluginError(str(payload.get("error") or "plugin failed") if isinstance(payload, dict) else "plugin failed")
        result = str(payload.get("result") or "")
        if len(result.encode("utf-8", errors="replace")) > MAX_TOOL_OUTPUT_BYTES:
            raise PluginError("plugin output exceeds size limit")
        return result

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
