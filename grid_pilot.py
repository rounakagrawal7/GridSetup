"""Human CLI for GRID approval-first Pilot Mode.

The agent-facing ``pilot`` tool can only plan dry-run sessions, preview,
request approval, run already-approved actions and stop/pause/cancel. This CLI
and the authenticated host API are the human surfaces for ``approve``,
``deny``, ``resume``, ``undo`` and creating live sessions.

Examples:
  python grid_pilot.py plan --title "Fill demo form" --actions plan.json --live --driver local
  python grid_pilot.py preview pilot-20261222-...
  python grid_pilot.py request pilot-20261222-... all --sequence
  python grid_pilot.py approve pilot-20261222-... ap1   # prompts y/N in the terminal
  python grid_pilot.py run pilot-20261222-...
  python grid_pilot.py stop pilot-20261222-...
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from grid_core.config import load_config
from grid_core.pilot import (
    PilotEngine,
    PilotError,
    LocalDesktopDriver,
    _parse_iso,
)


def _load_actions(value: str):
    candidate = value.strip()
    if not candidate.startswith(("{", "[")):
        path = Path(candidate).expanduser()
        if len(candidate) <= 240 and path.is_file():
            candidate = path.read_text(encoding="utf-8")
    try:
        return json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise PilotError(f"actions must be valid JSON or a JSON file: {exc}") from exc


def _human_session(engine: PilotEngine, session_id: str) -> str:
    return engine.status_text(engine.require(session_id))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grid_pilot.py",
        description="GRID approval-first Pilot Mode (human controls)",
    )
    parser.add_argument("--root", default="", help="pilot storage folder (default run/pilot)")
    parser.add_argument("--config", default="config.json", help="GRID config file")
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser("plan", help="create a dry-run or live pilot plan")
    plan.add_argument("--title", default="")
    plan.add_argument("--goal", default="")
    plan.add_argument("--actions", required=True, help="actions JSON string or file")
    plan.add_argument("--live", action="store_true", help="allow approved actions to execute")
    plan.add_argument("--driver", choices=["none", "local"], default="none")
    plan.add_argument("--blocked-apps", default="")
    plan.add_argument("--ttl-days", type=int, default=0)
    plan.add_argument("--json", action="store_true")

    sub.add_parser("list")
    for name in ("status", "preview", "run"):
        cmd = sub.add_parser(name)
        cmd.add_argument("session_id")
        cmd.add_argument("--json", action="store_true")

    request = sub.add_parser("request", help="create an approval request for a human")
    request.add_argument("session_id")
    request.add_argument("action_id", nargs="?", default=None)
    request.add_argument("--sequence", action="store_true")
    request.add_argument("--notes", default="")
    request.add_argument("--json", action="store_true")

    approve = sub.add_parser("approve", help="approve a pending request (interactive y/N)")
    approve.add_argument("session_id")
    approve.add_argument("approval_id")
    approve.add_argument("--notes", default="")

    deny = sub.add_parser("deny")
    deny.add_argument("session_id")
    deny.add_argument("approval_id")
    deny.add_argument("--notes", default="")

    cancel = sub.add_parser("cancel")
    cancel.add_argument("session_id")
    cancel.add_argument("approval_id")
    cancel.add_argument("--reason", default="cancelled by human")

    cancel_action = sub.add_parser("cancel-action")
    cancel_action.add_argument("session_id")
    cancel_action.add_argument("action_id")

    pause = sub.add_parser("pause")
    pause.add_argument("session_id")
    resume = sub.add_parser("resume")
    resume.add_argument("session_id")
    stop = sub.add_parser("stop")
    stop.add_argument("session_id")
    stop.add_argument("--reason", default="emergency stop")

    undo = sub.add_parser("undo", help="undo the last (or a specific) executed action")
    undo.add_argument("session_id")
    undo.add_argument("--action", default="")
    undo.add_argument("--json", action="store_true")

    cleanup = sub.add_parser("cleanup", help="remove expired pilot sessions")
    cleanup.add_argument("--yes", action="store_true")
    cleanup.add_argument("--json", action="store_true")

    doctor = sub.add_parser("doctor")
    doctor.add_argument("--json", action="store_true")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    cfg = load_config(args.config) or {}
    engine = PilotEngine(root=args.root or None, config=cfg)
    try:
        if args.command == "plan":
            blocked = [item.strip() for item in args.blocked_apps.split(",") if item.strip()]
            session = engine.create_session(
                _load_actions(args.actions),
                title=args.title,
                goal=args.goal,
                dry_run=not bool(args.live),
                driver_name=args.driver,
                blocked_apps=blocked,
                ttl_days=args.ttl_days or None,
                actor="user",
            )
            view = engine.public_status(session)
            if args.json:
                print(json.dumps(view, indent=2, ensure_ascii=False))
            else:
                print(f"Created {'LIVE' if args.live else 'dry-run'} Pilot session {session['id']}")
                print(engine.status_text(session))
                if args.live:
                    print("Live session: every action still requires human approval before execution.")
            return 0
        if args.command == "list":
            rows = engine.list_sessions()
            if not rows:
                print("No Pilot sessions.")
                return 0
            print(f"Pilot sessions ({len(rows)}):")
            for row in rows:
                print(
                    f"- {row['id']}  [{'dry-run' if row['dry_run'] else 'live'}] "
                    f"{row['status']}  {row['title']}  (expires {row['expires_at']})"
                )
            return 0
        if args.command == "status":
            session = engine.require(args.session_id)
            print(
                json.dumps(engine.public_status(session), indent=2, ensure_ascii=False)
                if args.json
                else engine.status_text(session)
            )
            return 0
        if args.command == "preview":
            result = engine.preview(args.session_id, actor="user")
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(f"Preview {result['session_id']} ({'dry-run' if result['dry_run'] else 'live'}):")
                for action in result["actions"]:
                    flag = " [3s cancel after approval]" if action["requires_countdown"] else ""
                    print(f"  {action['id']} [{action['risk']}] {action['description']}{flag}")
                for warning in result["warnings"]:
                    print(f"  warning: {warning}")
            return 0
        if args.command == "request":
            result = engine.request_approval(
                args.session_id,
                args.action_id,
                sequence=bool(args.sequence),
                actor="user",
                notes=args.notes,
            )
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(
                    f"Approval request {result['id']} ({result['scope']}) for "
                    f"{', '.join(result['action_ids'])} -> {result['status']}"
                )
            return 0
        if args.command == "approve":
            session = engine.require(args.session_id)
            approval = None
            for item in session.get("approvals") or []:
                if item.get("id") == args.approval_id:
                    approval = item
                    break
            if approval is None or approval.get("status") != "requested":
                raise PilotError(f"approval {args.approval_id} is not pending")
            print(f"Approval {approval['id']} ({approval['scope']}) covers:")
            for item in approval.get("summary") or []:
                print(f"  {item.get('action_id')} [{item.get('risk')}] {item.get('description')}")
            if approval.get("countdown_required"):
                print(
                    f"Sensitive actions: after approval there is a {engine.cancel_seconds}s "
                    "cancel window before execution."
                )
            try:
                answer = input("Approve these actions? [y/N] ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                answer = ""
            if answer not in ("y", "yes"):
                print("Not approved.")
                return 1
            result = engine.approve(
                args.session_id,
                args.approval_id,
                approver="user",
                notes=args.notes,
            )
            print(result["message"])
            if result.get("remaining_seconds"):
                print(
                    f"Cancel window: {result['remaining_seconds']}s. "
                    f"Cancel with: python grid_pilot.py cancel {args.session_id} {args.approval_id}"
                )
            return 0
        if args.command == "deny":
            result = engine.deny(args.session_id, args.approval_id, approver="user", notes=args.notes)
            print(f"Approval {result['id']} denied.")
            return 0
        if args.command == "cancel":
            result = engine.cancel_approval(
                args.session_id, args.approval_id, actor="user", reason=args.reason
            )
            print(f"Approval {result['id']} -> {result['status']}")
            return 0
        if args.command == "cancel-action":
            result = engine.cancel_action(args.session_id, args.action_id, actor="user")
            print(f"Action {result['action_id']} -> {result['status']}")
            return 0
        if args.command == "pause":
            engine.pause(args.session_id, actor="user")
            print(_human_session(engine, args.session_id))
            return 0
        if args.command == "resume":
            engine.resume(args.session_id, actor="user")
            print(_human_session(engine, args.session_id))
            return 0
        if args.command == "stop":
            view = engine.stop(args.session_id, actor="user", reason=args.reason)
            print(f"Pilot session {view['id']} stopped; active approvals/countdowns cancelled.")
            return 0
        if args.command == "run":
            result = engine.run_pending(args.session_id, actor="user")
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(result["message"])
                for item in result.get("executed") or []:
                    print(f"  {item['action_id']}: {item['status']}")
                for item in result.get("waiting") or []:
                    remaining = (
                        f" ({item['remaining_seconds']}s)" if "remaining_seconds" in item else ""
                    )
                    print(f"  waiting {item['action_id']}: {item['reason']}{remaining}")
                for item in result.get("skipped") or []:
                    print(f"  skipped {item['action_id']}: {item['reason']}")
            return 0
        if args.command == "undo":
            result = engine.undo_last(
                args.session_id, action_id=args.action or None, actor="user"
            )
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(f"Undid action {result['action_id']}: {result.get('result')}")
            return 0
        if args.command == "cleanup":
            if not args.yes:
                sessions = engine.list_sessions(limit=200)
                expired = []
                now_ts = engine.clock()
                for row in sessions:
                    expires = _parse_iso(row.get("expires_at"))
                    if expires is not None and expires <= now_ts:
                        expired.append(row["id"])
                print(f"{len(expired)} expired session(s): {', '.join(expired) or '(none)'}")
                print("Re-run with --yes to delete them.")
                return 0
            result = engine.cleanup_expired()
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(
                    f"Removed {len(result['removed'])} expired session(s); kept {result['kept']}."
                )
            return 0
        if args.command == "doctor":
            driver = LocalDesktopDriver()
            info = {
                "ok": True,
                "root": str(engine.root),
                "default_driver": engine.default_driver,
                "local_driver_available": driver.is_available(),
                "default_blocked_apps": list(engine.blocked_apps),
                "cancel_seconds": engine.cancel_seconds,
                "retention_days": engine.ttl_days,
                "sessions": len(engine.list_sessions(limit=200)),
                "local_only": True,
                "cloud_fallback": False,
                "mcp_endpoint": "preview/request/status only; no approve/execute",
            }
            if args.json:
                print(json.dumps(info, indent=2, ensure_ascii=False))
            else:
                print("GRID Pilot Mode - doctor")
                print(f"  Root:             {info['root']}")
                print(f"  Local driver:     {'available' if info['local_driver_available'] else 'unavailable'}")
                print(f"  Default driver:   {info['default_driver']}")
                print(f"  Cancel window:    {info['cancel_seconds']}s for sensitive actions")
                print(f"  Retention TTL:    {info['retention_days']} days")
                print(f"  Sessions:         {info['sessions']}")
                print("  Blocked apps:     " + ", ".join(info["default_blocked_apps"][:8]) + ", ...")
                print("  MCP endpoint:     preview/request/status only; human approval required")
                print("  Privacy:          local-only; no cloud calls or auto-install")
            return 0
    except PilotError as exc:
        print(f"Pilot error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
