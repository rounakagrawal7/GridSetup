"""Local plugin management endpoints for the GRID host API."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from grid_core.plugins import (
    PluginError,
    PluginManager,
    plugin_root_from_config,
)


class PluginEndpointsMixin:
    def _plugin_manager(self) -> PluginManager:
        manager = getattr(self, "_plugins_manager", None)
        root = plugin_root_from_config(getattr(self, "config", {}) or {})
        if manager is None or Path(manager.root) != root:
            manager = PluginManager(root)
            self._plugins_manager = manager
        return manager

    def _plugins_info(self) -> Dict[str, Any]:
        manager = self._plugin_manager()
        plugins = manager.list_plugins()
        return {
            "ok": True,
            "count": len(plugins),
            "plugins": plugins,
            "active_content": manager.active_content(),
            "active_tools": manager.active_tools(),
        }

    def _plugin_install(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        path = str(body.get("path") or "").strip()
        if not path:
            return 400, {"ok": False, "error": "path is required"}
        try:
            row = self._plugin_manager().install(path)
        except PluginError as exc:
            self._audit(f"plugin install rejected path={path}: {exc}")
            return 400, {"ok": False, "error": str(exc)}
        self._audit(f"plugin installed id={row.get('id')} version={row.get('version')}")
        return 200, {"ok": True, "plugin": row}

    def _plugin_catalog_info(self) -> Dict[str, Any]:
        from grid_core.plugin_catalog import plugin_catalog_entries

        manager = self._plugin_manager()
        entries = plugin_catalog_entries(plugin_manager=manager)
        return {"ok": True, "count": len(entries), "entries": entries}

    def _plugin_catalog_import(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        from grid_core.plugin_catalog import import_catalog_entry

        entry_id = str(body.get("id") or "").strip()
        if not entry_id:
            return 400, {"ok": False, "error": "id is required"}
        manager = self._plugin_manager()
        result = import_catalog_entry(entry_id, plugin_manager=manager)
        if not result.get("ok"):
            self._audit(f"plugin catalog import rejected id={entry_id}: {result.get('error')}")
            return 400, {"ok": False, "error": str(result.get("error") or "import failed")}
        plugin_row = result.get("plugin") or {
            "id": result.get("plugin_id"),
            "name": result.get("name"),
            "version": result.get("version"),
            "license": result.get("license"),
            "enabled": False,
        }
        self._audit(
            f"plugin catalog import id={entry_id} plugin={result.get('plugin_id')}"
        )
        return 200, {"ok": True, **result, "plugin": plugin_row}

    def _plugin_tool_run(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        plugin_id = str(body.get("id") or "").strip()
        if not plugin_id:
            return 400, {"ok": False, "error": "id is required"}
        try:
            result = self._plugin_manager().run_tool(
                plugin_id,
                str(body.get("input") or ""),
                timeout=float(body.get("timeout") or 10),
            )
        except PluginError as exc:
            self._audit(f"plugin tool run failed id={plugin_id}: {exc}")
            return 400, {"ok": False, "error": str(exc)}
        except (TypeError, ValueError) as exc:
            return 400, {"ok": False, "error": f"invalid timeout: {exc}"}
        self._audit(f"plugin tool run id={plugin_id}")
        return 200, {"ok": True, "id": plugin_id, "result": result}

    def _plugin_action(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        plugin_id = str(body.get("id") or "").strip()
        action = str(body.get("action") or "").strip().lower()
        if not plugin_id or action not in ("enable", "disable", "remove"):
            return 400, {"ok": False, "error": "id and action (enable|disable|remove) are required"}
        manager = self._plugin_manager()
        try:
            if action == "remove":
                manager.remove(plugin_id)
                self._audit(f"plugin removed id={plugin_id}")
                return 200, {"ok": True, "id": plugin_id, "removed": True}
            row = manager.set_enabled(plugin_id, action == "enable")
        except PluginError as exc:
            self._audit(f"plugin {action} rejected id={plugin_id}: {exc}")
            return 400, {"ok": False, "error": str(exc)}
        self._audit(f"plugin {action} id={plugin_id}")
        return 200, {"ok": True, "plugin": row}
