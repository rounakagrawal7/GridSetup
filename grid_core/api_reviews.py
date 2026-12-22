"""Client review endpoints for the GRID host API.

This mixin exposes the local Design Review store and the coding-fleet worktree
reviewer to authenticated clients (Web, Desktop, Android). Design Review
approval and fleet approve/apply remain explicit human actions on the
authenticated host control surface; fleet apply/cleanup also require
``confirm: true`` so a stray POST cannot apply a patch by accident.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from grid_core.coding_fleet import FleetError, FleetManager
from grid_core.design_review import DesignReviewError, DesignReviewStore


class ReviewEndpointsMixin:
    # -- Design Review -------------------------------------------------
    def _design_review_root(self) -> Path:
        refs = Path(getattr(self, "refs_dir", Path.cwd() / "refs" / "rea"))
        base = refs.parent if refs.name == "rea" else refs
        return base / "design_reviews"

    def _design_review_store(self) -> DesignReviewStore:
        config = getattr(self, "config", None)
        config = config if isinstance(config, dict) else {}
        section = config.get("design_review")
        configured = str(section.get("dir") or "").strip() if isinstance(section, dict) else ""
        root = None if configured else self._design_review_root()
        return DesignReviewStore(root=root, config=config)

    @staticmethod
    def _design_review_error_code(exc: DesignReviewError) -> int:
        return 404 if "not found" in str(exc).lower() else 400

    def _design_reviews_list_endpoint(
        self, query: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        try:
            limit = int(query.get("limit") or 30)
        except (TypeError, ValueError):
            limit = 30
        store = self._design_review_store()
        return 200, {
            "ok": True,
            "sessions": store.list(limit=limit),
            "local_only": True,
        }

    def _design_reviews_create_endpoint(
        self, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        source = body if isinstance(body, dict) else {}
        try:
            session = self._design_review_store().create(
                title=str(source.get("title") or "Design review"),
                brief=str(source.get("brief") or ""),
                context=str(source.get("context") or ""),
                variants=source.get("variants"),
            )
        except DesignReviewError as exc:
            return self._design_review_error_code(exc), {"ok": False, "error": str(exc)}
        return 200, {"ok": True, "session": session}

    def _design_reviews_detail_endpoint(
        self, session_id: str
    ) -> Tuple[int, Dict[str, Any]]:
        store = self._design_review_store()
        try:
            session = store.require(session_id)
            decision = store.decision(session_id)
        except DesignReviewError as exc:
            return self._design_review_error_code(exc), {"ok": False, "error": str(exc)}
        return 200, {
            "ok": True,
            "session": session,
            "decision": decision,
            "local_only": True,
        }

    def _design_reviews_action_endpoint(
        self, session_id: str, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        source = body if isinstance(body, dict) else {}
        action = str(source.get("action") or "").strip().lower()
        store = self._design_review_store()
        try:
            if action == "comment":
                comment = store.add_comment(
                    session_id,
                    str(source.get("variant_id") or ""),
                    str(source.get("text") or ""),
                    author=str(source.get("author") or "user"),
                )
                return 200, {
                    "ok": True,
                    "comment": comment,
                    "session": store.require(session_id),
                }
            if action == "edit":
                variant = store.edit_variant(
                    session_id,
                    str(source.get("variant_id") or ""),
                    html=source.get("html") if "html" in source else None,
                    name=source.get("name") if "name" in source else None,
                    description=source.get("description")
                    if "description" in source
                    else None,
                    notes=source.get("notes") if "notes" in source else None,
                    actor=str(source.get("actor") or "user"),
                )
                return 200, {
                    "ok": True,
                    "variant": variant,
                    "session": store.require(session_id),
                }
            if action == "approve":
                decision = store.approve(
                    session_id,
                    str(source.get("variant_id") or ""),
                    notes=str(source.get("notes") or ""),
                    approved_by=str(source.get("approved_by") or "user"),
                )
                return 200, {
                    "ok": True,
                    "decision": decision,
                    "session": store.require(session_id),
                }
            return 400, {"ok": False, "error": f"unknown design review action: {action}"}
        except DesignReviewError as exc:
            return self._design_review_error_code(exc), {"ok": False, "error": str(exc)}

    # -- Coding fleet ------------------------------------------------
    def _fleet_base(self) -> Path:
        refs = Path(getattr(self, "refs_dir", Path.cwd() / "refs" / "rea"))
        return refs.parent if refs.name == "rea" else refs

    def _fleet_config(self) -> Dict[str, Any]:
        config = getattr(self, "config", None)
        return dict(config) if isinstance(config, dict) else {}

    def _fleet_manager(self) -> FleetManager:
        config = self._fleet_config()
        fleet_cfg = config.get("fleet") if isinstance(config.get("fleet"), dict) else {}
        repo_value = str(fleet_cfg.get("repo") or "").strip()
        if repo_value:
            repo_root: Optional[Path] = Path(repo_value).expanduser()
        else:
            repo_root = Path(__file__).resolve().parent.parent
        dir_value = str(fleet_cfg.get("dir") or "").strip()
        root = None if dir_value else self._fleet_base() / "run" / "fleet"
        return FleetManager(repo_root=repo_root, root=root, config=config)

    @staticmethod
    def _fleet_error_code(exc: FleetError) -> int:
        return 404 if "not found" in str(exc).lower() else 400

    def _fleet_list_endpoint(self, query: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        try:
            limit = int(query.get("limit") or 50)
        except (TypeError, ValueError):
            limit = 50
        try:
            manager = self._fleet_manager()
            rows = manager.list_sessions(limit=limit)
            doctor = manager.doctor()
        except FleetError as exc:
            return self._fleet_error_code(exc), {"ok": False, "error": str(exc)}
        return 200, {
            "ok": True,
            "sessions": rows,
            "doctor": doctor,
            "local_only": True,
        }

    def _fleet_create_endpoint(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        source = body if isinstance(body, dict) else {}
        title = str(source.get("title") or "").strip()
        if not title:
            return 400, {"ok": False, "error": "title is required"}
        try:
            session = self._fleet_manager().create_session(
                title,
                base_ref=str(source.get("base_ref") or "HEAD"),
                agent=str(source.get("agent") or "opencode"),
                prompt=str(source.get("prompt") or ""),
            )
        except FleetError as exc:
            return self._fleet_error_code(exc), {"ok": False, "error": str(exc)}
        return 200, {"ok": True, "session": session}

    def _fleet_detail_endpoint(self, session_id: str) -> Tuple[int, Dict[str, Any]]:
        try:
            manager = self._fleet_manager()
            session = manager.require(session_id)
            card_md = manager.render_card(session)
        except FleetError as exc:
            return self._fleet_error_code(exc), {"ok": False, "error": str(exc)}
        return 200, {
            "ok": True,
            "session": session,
            "card_md": card_md,
            "local_only": True,
        }

    def _fleet_screenshot_path(
        self, session_id: str, name: str
    ) -> Optional[Path]:
        clean = str(name or "").strip()
        if not clean or "/" in clean or "\\" in clean or ".." in clean:
            return None
        try:
            manager = self._fleet_manager()
            session = manager.require(session_id)
        except FleetError:
            return None
        review = session.get("review") if isinstance(session.get("review"), dict) else {}
        for entry in review.get("screenshots") or []:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("name") or "") != clean:
                continue
            file_value = str(entry.get("file") or "")
            candidate = (manager._session_dir(session_id) / file_value).resolve()
            try:
                candidate.relative_to(manager._session_dir(session_id))
            except ValueError:
                return None
            return candidate if candidate.is_file() else None
        return None

    def _fleet_action_endpoint(
        self, session_id: str, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        source = body if isinstance(body, dict) else {}
        action = str(source.get("action") or "").strip().lower()
        try:
            manager = self._fleet_manager()
            if action == "card":
                timeout = source.get("test_timeout")
                card = manager.capture_card(
                    session_id,
                    test_command=source.get("test_command") or None,
                    test_timeout=int(timeout) if timeout else 120,
                    screenshot_paths=source.get("screenshot_paths")
                    if isinstance(source.get("screenshot_paths"), list)
                    else None,
                )
                return 200, {
                    "ok": True,
                    "card": card,
                    "session": manager.require(session_id),
                }
            if action == "approve":
                approval = manager.approve(
                    session_id,
                    approver=str(source.get("approver") or "user"),
                    notes=str(source.get("notes") or ""),
                )
                return 200, {
                    "ok": True,
                    "approval": approval,
                    "session": manager.require(session_id),
                }
            if action == "deny":
                approval = manager.deny(
                    session_id,
                    approver=str(source.get("approver") or "user"),
                    notes=str(source.get("notes") or ""),
                )
                return 200, {
                    "ok": True,
                    "approval": approval,
                    "session": manager.require(session_id),
                }
            if action == "apply":
                if source.get("confirm") is not True:
                    return 400, {
                        "ok": False,
                        "error": "confirm=true is required to apply an approved fleet diff",
                    }
                result = manager.apply(
                    session_id, approver=str(source.get("approver") or "user")
                )
                return 200, {
                    "ok": True,
                    "result": result,
                    "session": manager.require(session_id),
                }
            if action == "stop":
                session = manager.stop(
                    session_id,
                    actor=str(source.get("actor") or "user"),
                    reason=str(source.get("reason") or "stopped from client"),
                )
                return 200, {"ok": True, "session": session}
            if action == "screenshot":
                entry = manager.attach_screenshot(
                    session_id,
                    str(source.get("path") or ""),
                    caption=str(source.get("caption") or ""),
                )
                return 200, {
                    "ok": True,
                    "screenshot": entry,
                    "session": manager.require(session_id),
                }
            if action == "cleanup":
                if source.get("confirm") is not True:
                    return 400, {
                        "ok": False,
                        "error": "confirm=true is required to remove a fleet session",
                    }
                result = manager.cleanup(
                    session_id,
                    remove_worktree=bool(source.get("remove_worktree", True)),
                )
                return 200, {"ok": True, "result": result}
            return 400, {"ok": False, "error": f"unknown fleet action: {action}"}
        except FleetError as exc:
            return self._fleet_error_code(exc), {"ok": False, "error": str(exc)}
        except (TypeError, ValueError) as exc:
            return 400, {"ok": False, "error": str(exc)}
