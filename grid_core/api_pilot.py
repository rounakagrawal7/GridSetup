"""Pilot Mode HTTP endpoints for the authenticated GRID host API.

These endpoints are the human control surface used by Desktop/Web/local UI:
create plans, preview, request/approve/deny, pause/resume/stop, run approved
actions and undo. All responses are redacted public views.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Tuple

from grid_core.pilot import LocalDesktopDriver, PilotEngine, PilotError


class PilotEndpointsMixin:
    def _pilot_root(self):
        config = getattr(self, "config", None)
        config = config if isinstance(config, dict) else {}
        pilot_cfg = config.get("pilot") if isinstance(config.get("pilot"), dict) else {}
        if str(pilot_cfg.get("dir") or "").strip():
            return None  # let PilotEngine read config.pilot.dir
        refs = Path(getattr(self, "refs_dir", Path.cwd() / "refs" / "rea"))
        base = refs.parent if refs.name == "rea" else refs
        if base.name == "refs":
            base = base.parent
        return base / "run" / "pilot"

    def _pilot_engine(self) -> PilotEngine:
        config = getattr(self, "config", None)
        return PilotEngine(root=self._pilot_root(), config=config if isinstance(config, dict) else {})

    @staticmethod
    def _pilot_error_code(exc: PilotError) -> int:
        text = str(exc).lower()
        return 404 if "not found" in text else 400

    def _pilot_list_endpoint(self, query: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        try:
            limit = int(query.get("limit") or 50)
        except (TypeError, ValueError):
            limit = 50
        engine = self._pilot_engine()
        rows = engine.list_sessions(limit=limit)
        return 200, {
            "ok": True,
            "sessions": rows,
            "local_only": True,
            "driver_available": LocalDesktopDriver().is_available(),
        }

    def _pilot_create_endpoint(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        source = body if isinstance(body, dict) else {}
        actions = source.get("actions")
        if actions is None and isinstance(source.get("plan"), dict):
            actions = source["plan"].get("actions")
        if not isinstance(actions, list) or not actions:
            return 400, {"ok": False, "error": "actions list is required"}
        try:
            session = self._pilot_engine().create_session(
                actions,
                title=str(source.get("title") or ""),
                goal=str(source.get("goal") or ""),
                dry_run=bool(source.get("dry_run", True)),
                blocked_apps=source.get("blocked_apps") if isinstance(source.get("blocked_apps"), list) else None,
                driver_name=str(source.get("driver") or "none"),
                ttl_days=source.get("ttl_days"),
                actor="user",
            )
        except PilotError as exc:
            return self._pilot_error_code(exc), {"ok": False, "error": str(exc)}
        engine = self._pilot_engine()
        return 200, {"ok": True, "session": engine.public_status(session)}

    def _pilot_detail_endpoint(self, session_id: str) -> Tuple[int, Dict[str, Any]]:
        engine = self._pilot_engine()
        try:
            session = engine.require(session_id)
        except PilotError as exc:
            return self._pilot_error_code(exc), {"ok": False, "error": str(exc)}
        return 200, engine.public_status(session)

    def _pilot_audit_endpoint(self, session_id: str) -> Tuple[int, Dict[str, Any]]:
        engine = self._pilot_engine()
        try:
            engine.require(session_id)
            entries = engine.read_audit(session_id, limit=200)
        except PilotError as exc:
            return self._pilot_error_code(exc), {"ok": False, "error": str(exc)}
        return 200, {"ok": True, "session_id": session_id, "events": entries}

    def _pilot_action_endpoint(
        self, session_id: str, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        source = body if isinstance(body, dict) else {}
        action = str(source.get("action") or "").strip().lower()
        engine = self._pilot_engine()
        try:
            if action == "preview":
                return 200, engine.preview(session_id, actor="user")
            if action == "request":
                result = engine.request_approval(
                    session_id,
                    source.get("action_id"),
                    sequence=bool(source.get("sequence")),
                    actor="user",
                    notes=str(source.get("notes") or ""),
                )
                return 200, result
            if action == "approve":
                approval_id = str(source.get("approval_id") or "").strip()
                if not approval_id:
                    return 400, {"ok": False, "error": "approval_id is required"}
                result = engine.approve(
                    session_id,
                    approval_id,
                    approver=str(source.get("approver") or "user"),
                    notes=str(source.get("notes") or ""),
                )
                return 200, result
            if action == "deny":
                approval_id = str(source.get("approval_id") or "").strip()
                if not approval_id:
                    return 400, {"ok": False, "error": "approval_id is required"}
                result = engine.deny(
                    session_id,
                    approval_id,
                    approver=str(source.get("approver") or "user"),
                    notes=str(source.get("notes") or ""),
                )
                return 200, result
            if action == "cancel":
                approval_id = str(source.get("approval_id") or "").strip()
                if approval_id:
                    return 200, engine.cancel_approval(
                        session_id,
                        approval_id,
                        actor="user",
                        reason=str(source.get("reason") or "cancelled by user"),
                    )
                action_id = str(source.get("action_id") or "").strip()
                if action_id:
                    return 200, engine.cancel_action(session_id, action_id, actor="user")
                return 400, {"ok": False, "error": "approval_id or action_id is required"}
            if action == "pause":
                return 200, {"ok": True, "session": engine.pause(session_id, actor="user")}
            if action == "resume":
                return 200, {"ok": True, "session": engine.resume(session_id, actor="user")}
            if action == "stop":
                return 200, {
                    "ok": True,
                    "session": engine.stop(
                        session_id,
                        actor="user",
                        reason=str(source.get("reason") or "emergency stop"),
                    ),
                }
            if action == "run":
                return 200, engine.run_pending(session_id, actor="user")
            if action == "undo":
                return 200, engine.undo_last(
                    session_id,
                    action_id=str(source.get("action_id") or "") or None,
                    actor="user",
                )
            return 400, {"ok": False, "error": f"unknown pilot action: {action}"}
        except PilotError as exc:
            return self._pilot_error_code(exc), {"ok": False, "error": str(exc)}
