#!/usr/bin/env python3
"""Small CLI for the local DNA bus.

Examples:
  python dna_cli.py rooms
  python dna_cli.py create --title "GRID x OpenCode"
  python dna_cli.py send --room dna-abc123 --from opencode --content "hello"
  python dna_cli.py read --room dna-abc123 --after 0
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import requests

ROOT = Path(__file__).resolve().parent
DNA_TOKEN_FILE = ROOT / "run" / "dna_token"
TOKEN_FILE = ROOT / "run" / "api_token"
CONFIG_FILE = ROOT / "config.json"


def _base_url(override: str = "") -> str:
    if override:
        return override.rstrip("/")
    host = "127.0.0.1"
    port = 8771
    try:
        cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        api = cfg.get("api") or {}
        host = str(api.get("host") or host)
        port = int(api.get("port") or port)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    if host in ("0.0.0.0", "::", "::0"):
        host = "127.0.0.1"
    return f"http://{host}:{port}"


def _token(override: str = "") -> str:
    if override:
        return override.strip()
    for env_name in ("GRID_DNA_TOKEN", "GRID_API_TOKEN"):
        value = os.environ.get(env_name)
        if value:
            return value.strip()
    for path in (DNA_TOKEN_FILE, TOKEN_FILE):
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
    return ""


def _request(
    method: str,
    path: str,
    base_url: str,
    token: str,
    body: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if not token:
        raise SystemExit(
            f"DNA token not found at {DNA_TOKEN_FILE} or {TOKEN_FILE}"
        )
    response = requests.request(
        method,
        f"{base_url}{path}",
        headers={"Authorization": f"Bearer {token}"},
        json=body,
        timeout=15,
    )
    try:
        payload = response.json()
    except ValueError:
        payload = {"ok": False, "error": response.text[:500]}
    if response.status_code >= 400 or not payload.get("ok", True):
        raise SystemExit(
            f"DNA request failed ({response.status_code}): "
            f"{payload.get('error', 'unknown error')}"
        )
    return payload


def _print_message(message: Dict[str, Any]) -> None:
    print(
        f"[{message.get('id')}] {message.get('sender')} / "
        f"{message.get('kind')} · {message.get('timestamp')}"
    )
    content = str(message.get("content") or "")
    for line in content.splitlines() or [""]:
        print(f"  {line}")
    meta = message.get("meta") or {}
    if meta:
        print(f"  meta: {json.dumps(meta, ensure_ascii=False)}")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description="GRID DNA bus CLI")
    parser.add_argument("--base-url", default="", help="override API base URL")
    parser.add_argument("--token", default="", help="override API token")
    parser.add_argument("--json", action="store_true", help="print raw JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    rooms = sub.add_parser("rooms", help="list DNA rooms")
    rooms.add_argument("--include-archived", action="store_true")

    create = sub.add_parser("create", help="create a room")
    create.add_argument("--title", default="GRID x OpenCode")

    read = sub.add_parser("read", help="read room messages")
    read.add_argument("--room", required=True)
    read.add_argument("--after", type=int, default=0)

    sub.add_parser("generations", help="list recorded generations")

    sub.add_parser("drafts", help="list auto-drafted DNA proposals (human review)")

    draft = sub.add_parser("draft", help="show one auto-drafted DNA proposal")
    draft.add_argument("--id", required=True)

    draft_approve = sub.add_parser(
        "draft-approve", help="approve and apply a reviewed auto-draft"
    )
    draft_approve.add_argument("--id", required=True)
    draft_approve.add_argument("--approver", default="user")

    draft_reject = sub.add_parser("draft-reject", help="reject an auto-drafted proposal")
    draft_reject.add_argument("--id", required=True)
    draft_reject.add_argument("--notes", default="")

    diff = sub.add_parser("diff", help="show a proposal's file diff")
    diff.add_argument("--proposal", required=True)

    stop = sub.add_parser("stop", help="stop the current room turn")
    stop.add_argument("--room", required=True)

    archive = sub.add_parser("archive", help="archive a room")
    archive.add_argument("--room", required=True)

    unarchive = sub.add_parser("unarchive", help="restore an archived room")
    unarchive.add_argument("--room", required=True)

    delete = sub.add_parser("delete", help="delete a room and its messages")
    delete.add_argument("--room", required=True)
    delete.add_argument("--yes", action="store_true", help="confirm deletion")

    send = sub.add_parser("send", help="send a message")
    send.add_argument("--room", required=True)
    send.add_argument(
        "--from",
        dest="sender",
        default="opencode",
        choices=["user", "grid", "opencode", "system"],
    )
    send.add_argument(
        "--kind",
        default="chat",
        choices=[
            "chat",
            "question",
            "answer",
            "gap",
            "request",
            "proposal",
            "verification",
            "approval",
            "changes",
            "status",
        ],
    )
    send.add_argument("--content", default="", help="message text; stdin if omitted")
    send.add_argument("--meta", default="", help="JSON object")

    ask = sub.add_parser("ask", help="ask GRID to reply into the room")
    ask.add_argument("--room", required=True)
    ask.add_argument("--prompt", default="", help="message text; stdin if omitted")

    propose = sub.add_parser("propose", help="build a Level 2 skill proposal")
    propose.add_argument("--room", required=True)
    propose.add_argument("--request", default="", help="skill request; stdin if omitted")

    gap = sub.add_parser("gap", help="post a structured capability gap")
    gap.add_argument("--room", required=True)
    gap.add_argument("--task", required=True)
    gap.add_argument("--expected", required=True)
    gap.add_argument("--actual", required=True)
    gap.add_argument("--suggested-help", required=True)
    gap.add_argument("--tool", default="")
    gap.add_argument("--attempts", type=int, default=0)
    gap.add_argument("--evidence", default="")
    gap.add_argument("--auto", action="store_true")
    gap.add_argument("--no-wake", action="store_true")

    approve = sub.add_parser("approve", help="approve and apply a proposal")
    approve.add_argument("--proposal", required=True)

    reject = sub.add_parser("reject", help="reject a proposal")
    reject.add_argument("--proposal", required=True)

    changes = sub.add_parser(
        "request-changes",
        help="send a proposal back for changes",
    )
    changes.add_argument("--proposal", required=True)
    changes.add_argument("--notes", default="", help="what must change")

    status = sub.add_parser("status", help="set room status")
    status.add_argument("--room", required=True)
    status.add_argument("--status", required=True)
    status.add_argument("--generation", type=int, default=None)

    args = parser.parse_args()
    base_url = _base_url(args.base_url)
    token = _token(args.token)

    if args.command == "rooms":
        suffix = "?include_archived=1" if args.include_archived else ""
        payload = _request(
            "GET", f"/api/v1/dna/rooms{suffix}", base_url, token
        )
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            for room in payload.get("rooms", []):
                print(
                    f"{room.get('id')}  {room.get('status'):<10} "
                    f"gen {room.get('generation')}  "
                    f"{room.get('message_count')} msg  {room.get('title')}"
                )
        return 0

    if args.command == "generations":
        payload = _request(
            "GET", "/api/v1/dna/generations", base_url, token
        )
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            for row in payload.get("generations", []):
                mark = "rolled-back" if row.get("rolled_back") else "active"
                print(
                    f"gen {row.get('generation')}  {row.get('name')} "
                    f"({row.get('kind')})  {mark}  "
                    f"tests={'ok' if row.get('tests_ok') else 'fail'}"
                )
        return 0

    if args.command == "diff":
        payload = _request(
            "GET",
            f"/api/v1/dna/proposals/{args.proposal}/diff",
            base_url,
            token,
        )
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            for entry in payload.get("files", []):
                print(entry.get("diff", ""))
                print()
        return 0

    if args.command == "stop":
        payload = _request(
            "POST",
            f"/api/v1/dna/rooms/{args.room}/stop",
            base_url,
            token,
            {},
        )
        print(payload.get("status", "stopping"))
        return 0

    if args.command in ("archive", "unarchive"):
        payload = _request(
            "POST",
            f"/api/v1/dna/rooms/{args.room}/{args.command}",
            base_url,
            token,
            {},
        )
        room = payload.get("room") or {}
        print(f"{room.get('id')} archived={room.get('archived')}")
        return 0

    if args.command == "delete":
        if not args.yes:
            raise SystemExit("Refusing to delete a room without --yes")
        payload = _request(
            "POST",
            f"/api/v1/dna/rooms/{args.room}/delete",
            base_url,
            token,
            {},
        )
        print(payload.get("status", "deleted"))
        return 0

    if args.command == "create":
        payload = _request(
            "POST",
            "/api/v1/dna/rooms",
            base_url,
            token,
            {"title": args.title},
        )
        room = payload["room"]
        print(json.dumps(room, indent=2) if args.json else room["id"])
        return 0

    if args.command == "read":
        payload = _request(
            "GET",
            f"/api/v1/dna/rooms/{args.room}?after={max(0, args.after)}",
            base_url,
            token,
        )
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            room = payload.get("room") or {}
            print(
                f"{room.get('title')} · {room.get('status')} · "
                f"generation {room.get('generation')}"
            )
            print()
            for message in payload.get("messages", []):
                _print_message(message)
        return 0

    if args.command == "send":
        content = args.content
        if not content:
            content = sys.stdin.read()
        meta = {}
        if args.meta:
            try:
                meta = json.loads(args.meta)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"--meta must be JSON: {exc}")
        payload = _request(
            "POST",
            f"/api/v1/dna/rooms/{args.room}/messages",
            base_url,
            token,
            {
                "sender": args.sender,
                "kind": args.kind,
                "content": content,
                "meta": meta if isinstance(meta, dict) else {},
            },
        )
        message = payload["message"]
        print(
            f"sent #{message.get('id')} {message.get('sender')}/"
            f"{message.get('kind')} to {args.room}"
        )
        return 0

    if args.command == "ask":
        prompt = args.prompt
        if not prompt:
            prompt = sys.stdin.read()
        payload = _request(
            "POST",
            f"/api/v1/dna/rooms/{args.room}/ask",
            base_url,
            token,
            {"prompt": prompt},
        )
        print(payload.get("status", "thinking"))
        return 0

    if args.command == "propose":
        request = args.request or sys.stdin.read()
        payload = _request(
            "POST",
            f"/api/v1/dna/rooms/{args.room}/propose",
            base_url,
            token,
            {"request": request},
        )
        print(payload.get("proposal_id", ""))
        return 0

    if args.command == "gap":
        payload = _request(
            "POST",
            f"/api/v1/dna/rooms/{args.room}/gap",
            base_url,
            token,
            {
                "task": args.task,
                "expected": args.expected,
                "actual": args.actual,
                "tool": args.tool,
                "attempts": args.attempts,
                "evidence": args.evidence or sys.stdin.read(),
                "suggested_help": args.suggested_help,
                "auto": args.auto,
                "wake": not args.no_wake,
            },
        )
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(
                payload.get("correlation", "")
                + (" woke" if payload.get("woke") else " queued")
                + (
                    " draft=" + str((payload.get("draft") or {}).get("id"))
                    if payload.get("draft")
                    else ""
                )
            )
        return 0

    if args.command == "drafts":
        payload = _request("GET", "/api/v1/dna/drafts", base_url, token)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            drafts = payload.get("drafts") or []
            if not drafts:
                print("No auto-drafted DNA proposals yet.")
            for row in drafts:
                print(
                    f"{row.get('id')}  {str(row.get('status', '?')):<15} "
                    f"{row.get('source', '?'):<12} {row.get('name', '?')} — "
                    f"{row.get('description', '')[:100]}"
                )
        return 0

    if args.command == "draft":
        payload = _request(
            "GET", f"/api/v1/dna/drafts/{args.id}", base_url, token
        )
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            row = payload.get("draft") or {}
            print(
                f"{row.get('id')} [{row.get('status')}] {row.get('name')} "
                f"({row.get('source')})"
            )
            print(row.get("description", ""))
            if row.get("errors"):
                print("Errors:", "; ".join(row["errors"]))
            if payload.get("skill_md"):
                print()
                print(payload["skill_md"])
        return 0

    if args.command in ("draft-approve", "draft-reject"):
        action = "approve" if args.command == "draft-approve" else "reject"
        body = (
            {"approver": args.approver}
            if action == "approve"
            else {"notes": args.notes}
        )
        payload = _request(
            "POST",
            f"/api/v1/dna/drafts/{args.id}/{action}",
            base_url,
            token,
            body,
        )
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            row = payload.get("draft") or {}
            print(f"{row.get('id', args.id)} -> {row.get('status', payload.get('ok'))}")
        return 0

    if args.command in ("approve", "reject", "request-changes"):
        if args.command == "request-changes":
            action = "request-changes"
            body = {"notes": args.notes}
        else:
            action = args.command
            body = {"approver": "user"}
        payload = _request(
            "POST",
            f"/api/v1/dna/proposals/{args.proposal}/{action}",
            base_url,
            token,
            body,
        )
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(payload.get("status", "ok"))
        return 0

    if args.command == "status":
        body: Dict[str, Any] = {"status": args.status}
        if args.generation is not None:
            body["generation"] = args.generation
        payload = _request(
            "POST",
            f"/api/v1/dna/rooms/{args.room}/status",
            base_url,
            token,
            body,
        )
        room = payload["room"]
        print(
            f"{room.get('id')} -> {room.get('status')} "
            f"(generation {room.get('generation')})"
        )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
