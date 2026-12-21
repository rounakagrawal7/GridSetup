"""Human CLI for GRID coding-fleet worktree review sessions.

Examples:
  python grid_fleet.py create --title "Fix cache invalidation" --agent opencode
  python grid_fleet.py card fleet-20261222-... --test-command "python -m unittest" --screenshot shot.png
  python grid_fleet.py approve fleet-20261222-...   # interactive y/N after passing tests
  python grid_fleet.py apply fleet-20261222-...
  python grid_fleet.py stop fleet-20261222-...

No coding agent is launched automatically; work in the printed worktree path or
hand it to an existing agent, then capture a card, approve and apply.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from grid_core.coding_fleet import FleetError, FleetManager
from grid_core.config import load_config


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grid_fleet.py",
        description="GRID worktree-isolated coding fleet reviewer (human approval)",
    )
    parser.add_argument("--root", default="", help="fleet storage root (default <repo>/run/fleet)")
    parser.add_argument("--repo", default="", help="git repository root")
    parser.add_argument("--config", default="config.json")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="create an isolated git worktree session")
    create.add_argument("--title", required=True)
    create.add_argument("--base", default="HEAD")
    create.add_argument("--agent", default="opencode")
    create.add_argument("--prompt", default="")
    create.add_argument("--json", action="store_true")

    sub.add_parser("list")
    status = sub.add_parser("status")
    status.add_argument("session_id")
    status.add_argument("--json", action="store_true")

    card = sub.add_parser("card", help="capture diff/test/screenshot review card")
    card.add_argument("session_id")
    card.add_argument("--test-command", default="")
    card.add_argument("--test-timeout", type=int, default=120)
    card.add_argument("--screenshot", action="append", default=[])
    card.add_argument("--json", action="store_true")

    shot = sub.add_parser("screenshot", help="attach a local screenshot to a session card")
    shot.add_argument("session_id")
    shot.add_argument("path")
    shot.add_argument("--caption", default="")

    approve = sub.add_parser("approve", help="approve a card after passing tests (interactive y/N)")
    approve.add_argument("session_id")
    approve.add_argument("--notes", default="")

    deny = sub.add_parser("deny")
    deny.add_argument("session_id")
    deny.add_argument("--notes", default="")

    apply_cmd = sub.add_parser("apply", help="apply the exact approved diff to a clean repo")
    apply_cmd.add_argument("session_id")
    apply_cmd.add_argument("--json", action="store_true")

    stop = sub.add_parser("stop")
    stop.add_argument("session_id")
    stop.add_argument("--reason", default="stopped by human")

    cleanup = sub.add_parser("cleanup", help="remove a non-applied session worktree")
    cleanup.add_argument("session_id")
    cleanup.add_argument("--yes", action="store_true")

    doctor = sub.add_parser("doctor")
    doctor.add_argument("--json", action="store_true")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    cfg = load_config(args.config) or {}
    try:
        manager = FleetManager(
            repo_root=args.repo or None,
            root=args.root or None,
            config=cfg,
        )
        if args.command == "create":
            session = manager.create_session(
                args.title,
                base_ref=args.base,
                agent=args.agent,
                prompt=args.prompt,
            )
            if args.json:
                print(json.dumps(session, indent=2, ensure_ascii=False))
            else:
                print(f"Created fleet session {session['id']} - {session['title']}")
                print(f"  worktree: {session['worktree']}")
                print(f"  base:     {session['base_commit'][:12]} ({session['base_ref']})")
                print("  Work in this worktree with your coding agent, then capture a review card.")
            return 0
        if args.command == "list":
            rows = manager.list_sessions()
            if not rows:
                print("No fleet sessions.")
                return 0
            print(f"Fleet sessions ({len(rows)}):")
            for row in rows:
                print(
                    f"- {row['id']}  [{row['status']}]  approval={row['approval']}  "
                    f"files={row['changed_files']}  tests={row['tests_passed']}  {row['title']}"
                )
            return 0
        if args.command == "status":
            session = manager.require(args.session_id)
            if args.json:
                print(json.dumps(session, indent=2, ensure_ascii=False))
            else:
                print(f"{session['id']} - {session['title']} [{session['status']}]")
                print(f"  worktree: {session['worktree']}")
                print(f"  base:     {session['base_commit'][:12]}")
                print(f"  approval: {session['approval']}")
                tests = (session.get("review") or {}).get("tests")
                if isinstance(tests, dict):
                    print(
                        f"  tests:    {tests.get('command_text')} -> exit {tests.get('exit_code')} "
                        f"(passed={tests.get('passed')})"
                    )
            return 0
        if args.command == "card":
            card = manager.capture_card(
                args.session_id,
                test_command=args.test_command or None,
                test_timeout=args.test_timeout,
                screenshot_paths=args.screenshot or None,
            )
            if args.json:
                print(json.dumps(card, indent=2, ensure_ascii=False))
            else:
                print(
                    f"Captured review card for {args.session_id}: "
                    f"{len(card.get('changed_files') or [])} changed file(s), "
                    f"tests_passed={card.get('test_passed')}, diff_sha256={card.get('diff_sha256')[:12]}"
                )
                print(f"  card: {manager._session_dir(args.session_id) / 'review' / 'card.md'}")
            return 0
        if args.command == "screenshot":
            entry = manager.attach_screenshot(args.session_id, args.path, caption=args.caption)
            print(f"Attached screenshot {entry['file']} ({entry['bytes']} bytes)")
            return 0
        if args.command == "approve":
            session = manager.require(args.session_id)
            card = (session.get("review") or {}).get("card") or {}
            tests = card.get("tests") or {}
            print(f"Review {session['id']}: {session.get('title')}")
            print(f"  changed files: {len(card.get('changed_files') or [])}")
            print(f"  tests: {tests.get('command_text') or '(none)'} -> passed={tests.get('passed')}")
            if not tests.get("passed"):
                print("Refusing approval: capture a card with passing tests first.", file=sys.stderr)
                return 1
            try:
                answer = input("Approve this exact diff for later apply? [y/N] ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                answer = ""
            if answer not in ("y", "yes"):
                print("Not approved.")
                return 1
            approval = manager.approve(args.session_id, approver="user", notes=args.notes)
            print(f"Approved by {approval['approver']} at {approval['approved_at']}.")
            return 0
        if args.command == "deny":
            approval = manager.deny(args.session_id, approver="user", notes=args.notes)
            print(f"Session {args.session_id} denied.")
            return 0
        if args.command == "apply":
            result = manager.apply(args.session_id, approver="user")
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(
                    f"Applied {result['session_id']} to {manager.repo_root} "
                    f"({len(result['files'])} file(s), diff {result['diff_sha256'][:12]})."
                )
                print(f"  patch: {result['patch']}")
                print("  " + result["note"])
            return 0
        if args.command == "stop":
            manager.stop(args.session_id, actor="user", reason=args.reason)
            print(f"Stopped fleet session {args.session_id}.")
            return 0
        if args.command == "cleanup":
            if not args.yes:
                print("Re-run with --yes to remove the session worktree and metadata.")
                return 0
            result = manager.cleanup(args.session_id)
            if not result.get("ok"):
                print(f"Cleanup failed: {result.get('error')}", file=sys.stderr)
                return 1
            print(f"Removed fleet session {args.session_id}.")
            return 0
        if args.command == "doctor":
            info = manager.doctor()
            if args.json:
                print(json.dumps(info, indent=2, ensure_ascii=False))
            else:
                print("GRID fleet doctor")
                print(f"  git:        {info['git'] or 'not found'}")
                print(f"  repo:       {info['repo_root']}")
                print(f"  fleets:     {info['fleets_root']}")
                print(f"  sessions:   {info['sessions']}")
                print(f"  note:       {info['note']}")
            return 0
    except FleetError as exc:
        print(f"Fleet error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
