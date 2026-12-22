"""Headless tests for the Textual terminal workspace.

Textual is optional at runtime, so the whole module is skipped when it is not
installed. The tests drive the real widgets through Textual's pilot; they never
start a model, open the database or touch the network.
"""

import asyncio
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    from textual.widgets import Input

    from grid_tui import (
        ApprovalScreen,
        ConfirmScreen,
        GridPalette,
        GridTuiApp,
        PromptScreen,
        ReviewsPane,
        TextViewerScreen,
        ToolsPane,
        WorkflowFormScreen,
    )

    HAS_TEXTUAL = True
except (ImportError, SystemExit):
    Input = None
    ApprovalScreen = ConfirmScreen = GridPalette = None
    GridTuiApp = PromptScreen = ToolsPane = None
    ReviewsPane = TextViewerScreen = WorkflowFormScreen = None
    HAS_TEXTUAL = False


class FakeBackend:
    type = "fake"
    model = "fake-model"
    base_url = "http://localhost:11434"
    last_usage = {"input": 10, "output": 20}


class FakeOrchestrator:
    def __init__(self):
        self.prompts = []
        self.started = threading.Event()
        self.release = threading.Event()

    def process(self, prompt, stream=True, step_logs=None, stream_cb=None):
        self.prompts.append(prompt)
        if stream_cb is not None:
            stream_cb("Hel")
        self.started.set()
        self.release.wait(timeout=5)
        for chunk in ("lo ", "grid"):
            if stream_cb is not None:
                stream_cb(chunk)
            time.sleep(0.02)
        if step_logs is not None:
            step_logs.append("[tool] demo_tool")
        return f"echo: {prompt}"


def log_text(widget):
    return "\n".join(getattr(line, "text", str(line)) for line in widget.lines)


def static_text(widget):
    return str(widget.render())


class FakeLife:
    def __init__(self):
        self.paused = False
        self.ticks = 0

    def is_paused(self):
        return self.paused

    def set_paused(self, paused):
        self.paused = bool(paused)
        return f"Life {'paused' if self.paused else 'resumed'}."

    def status_text(self):
        return "GRID Life - status\n  State: awake"

    def goals_text(self):
        return "No active goals."

    def diary_text(self, limit=10):
        return "GRID Life - diary\n(empty)"

    def tick(self, manual=False, work_goals=True):
        self.ticks += 1
        return {"summary": "Heartbeat complete.", "detail": "Checked messages."}


class FakeTools:
    def __init__(self):
        self.life = FakeLife()
        self.cancel_token = None
        self.policy = None
        self.registry = {
            "echo_tool": {
                "fn": lambda value: value,
                "desc": "Echo the input back",
                "input_desc": "text to echo",
            }
        }

    def safe_execute(self, name, tool_input):
        return f"{name}:{tool_input}"


class FakeToken:
    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class FakeLifeRunner:
    instances = []

    def __init__(self, *args, **kwargs):
        self.stop_event = kwargs.get("stop_event")
        self.token = FakeToken()
        self.started = threading.Event()
        FakeLifeRunner.instances.append(self)

    def run(self, focus=None):
        self.started.set()
        if self.stop_event is not None:
            self.stop_event.wait(timeout=5)


class FakeHost:
    base_url = "http://host"

    def __init__(self, approval=False):
        self.approval = approval
        self.life_running = False
        self.life_paused = False
        self.life_calls = []
        self.actions = []
        self.decisions = []
        self.approvals = []
        self.commands = []
        self.runs = []
        self.model = "host-model"
        self.provider = "ollama"
        self.provider_switches = []
        self.dna_sent = []
        self.dna_asked = []
        self.dna_proposed = []
        self.dna_gaps = []
        self.tool_runs = []
        self.dna_messages = [
            {
                "id": 1,
                "timestamp": "2026-12-11T09:00:00",
                "sender": "user",
                "kind": "chat",
                "content": "hello from the host room",
                "meta": {},
            },
            {
                "id": 2,
                "timestamp": "2026-12-11T09:01:00",
                "sender": "opencode",
                "kind": "proposal",
                "content": "staged a skill",
                "meta": {
                    "proposal_id": "prop-abcdef123456",
                    "name": "host-skill",
                    "kind": "skill",
                    "files": 2,
                    "tests": "pass",
                },
            },
        ]
        self.cancelled = False
        self.meeting_creates = []
        self.meeting_life = []
        self.meeting_ics = []
        self.pilot_creates = []
        self.pilot_actions_log = []
        self.design_creates = []
        self.design_actions_log = []
        self.fleet_creates = []
        self.fleet_actions_log = []
        self.meetings_data = [
            {
                "id": "meet-1",
                "title": "Weekly sync",
                "created_at": "2026-12-11T09:00:00",
                "summary": "Ship Friday.",
                "decisions": 1,
                "action_items": 1,
                "open_actions": 1,
                "snippet": "Ship Friday.",
            }
        ]
        self.meeting_records = {
            "meet-1": {
                "id": "meet-1",
                "title": "Weekly sync",
                "source": "transcript",
                "created_at": "2026-12-11T09:00:00",
                "participants": ["Alice", "Bob"],
                "tags": ["planning"],
                "summary": "Ship Friday.",
                "decisions": [{"text": "Ship Friday."}],
                "action_items": [
                    {"text": "Update pricing", "owner": "Bob", "due": "2026-12-24"}
                ],
                "linked": {},
            }
        }
        self.pilot_sessions_data = [
            {
                "id": "pilot-1",
                "title": "Demo plan",
                "status": "awaiting_approval",
                "dry_run": True,
                "created_at": "2026-12-11T09:00:00",
                "updated_at": "2026-12-11T09:05:00",
                "expires_at": "2026-12-18T09:00:00",
            }
        ]
        self.pilot_detail_data = {
            "pilot-1": {
                "id": "pilot-1",
                "title": "Demo plan",
                "goal": "Observe the window",
                "status": "awaiting_approval",
                "paused": False,
                "stopped": False,
                "dry_run": True,
                "driver": "none",
                "created_at": "2026-12-11T09:00:00",
                "updated_at": "2026-12-11T09:05:00",
                "expires_at": "2026-12-18T09:00:00",
                "ttl_days": 7,
                "blocked_apps": [],
                "halted_reason": "",
                "actions": [
                    {
                        "id": "act-1",
                        "kind": "observe",
                        "description": "Observe the screen",
                        "risk": "low",
                        "requires_countdown": False,
                        "approval": {
                            "status": "requested",
                            "approval_id": "apr-1",
                            "requested_at": "",
                            "requested_by": "user",
                            "approved_at": "",
                            "approved_by": "",
                            "execute_after": 0,
                            "cancel_seconds": 0,
                            "notes": "",
                        },
                        "execution": {
                            "status": "pending",
                            "dry_run": True,
                            "at": "",
                            "result": {},
                            "undo_available": False,
                            "undo_at": "",
                        },
                    }
                ],
                "approvals": [
                    {
                        "id": "apr-1",
                        "scope": "action",
                        "action_ids": ["act-1"],
                        "status": "requested",
                        "requested_at": "",
                        "requested_by": "user",
                        "approved_at": "",
                        "approved_by": "",
                        "execute_after": 0,
                        "cancel_seconds": 0,
                        "countdown_required": False,
                        "notes": "",
                        "summary": [],
                    }
                ],
                "counts": {
                    "actions": 1,
                    "executed": 0,
                    "dry_run": 0,
                    "cancelled": 0,
                    "awaiting_approval": 1,
                },
            }
        }
        self.pilot_audit_data = {
            "pilot-1": [
                {
                    "ts": "2026-12-11T09:01:00",
                    "event": "session.created",
                    "actor": "user",
                    "detail": {"dry_run": True},
                }
            ]
        }
        self.design_sessions_data = [
            {
                "id": "design-1",
                "title": "Hero review",
                "status": "open",
                "created_at": "2026-12-11T09:00:00",
                "updated_at": "2026-12-11T09:05:00",
                "variants": 2,
                "comments": 1,
                "selected_variant": "",
            }
        ]
        self.design_detail_data = {
            "design-1": {
                "version": 1,
                "id": "design-1",
                "title": "Hero review",
                "brief": "Two directions",
                "context": "",
                "status": "open",
                "created_at": "2026-12-11T09:00:00",
                "updated_at": "2026-12-11T09:05:00",
                "selected_variant": "",
                "variants": [
                    {
                        "id": "var-a",
                        "name": "Compact hero",
                        "description": "Tight headline",
                        "notes": "Use in chat",
                        "html": "<h1>Compact</h1>",
                        "revision": 1,
                        "created_at": "2026-12-11T09:00:00",
                        "updated_at": "2026-12-11T09:00:00",
                    },
                    {
                        "id": "var-b",
                        "name": "Bold hero",
                        "description": "Bold headline",
                        "notes": "Landing page",
                        "html": "<h1>Bold</h1>",
                        "revision": 1,
                        "created_at": "2026-12-11T09:00:00",
                        "updated_at": "2026-12-11T09:00:00",
                    },
                ],
                "comments": [
                    {
                        "id": "comment-1",
                        "variant_id": "var-a",
                        "author": "user",
                        "text": "Looks good",
                        "created_at": "2026-12-11T09:03:00",
                    }
                ],
                "history": [],
            }
        }
        self.fleet_sessions_data = [
            {
                "id": "fleet-1",
                "title": "Fix cache",
                "agent": "opencode",
                "status": "review",
                "approval": "pending",
                "changed_files": 2,
                "tests_passed": True,
                "created_at": "2026-12-11T09:00:00",
                "updated_at": "2026-12-11T09:05:00",
            }
        ]
        self.fleet_detail_data = {
            "fleet-1": {
                "id": "fleet-1",
                "title": "Fix cache",
                "agent": "opencode",
                "prompt": "Fix the cache key",
                "repo_root": "C:/repo",
                "base_ref": "HEAD",
                "base_commit": "abcdef1234567890",
                "worktree": "run/fleet/fleet-1",
                "status": "review",
                "created_at": "2026-12-11T09:00:00",
                "updated_at": "2026-12-11T09:05:00",
                "approval": {"status": "pending"},
                "review": {
                    "card": {
                        "title": "Fix cache",
                        "agent": "opencode",
                        "changed_files": ["a.py", "b.py"],
                        "diff_stat": "2 files changed",
                        "tests": {"passed": True, "exit_code": 0},
                    },
                    "tests": {"passed": True, "exit_code": 0},
                    "screenshots": [],
                },
                "audit": [],
            }
        }

    def meetings(self, query="", limit=50):
        rows = list(self.meetings_data)
        if query:
            needle = str(query).lower()
            rows = [row for row in rows if needle in str(row).lower()]
        return {"ok": True, "meetings": rows, "local_only": True, "query": query}

    def meeting(self, meeting_id):
        record = self.meeting_records[meeting_id]
        markdown = f"# {record.get('title')}\n\n{record.get('summary', '')}\n\n" + "\n".join(
            f"- {item.get('text')}" for item in record.get("action_items") or []
        )
        return {"ok": True, "meeting": record, "markdown": markdown}

    def create_meeting(self, body):
        self.meeting_creates.append(body)
        meeting_id = f"meet-{len(self.meeting_records) + 1}"
        record = {
            "id": meeting_id,
            "title": body.get("title") or "Untitled meeting",
            "source": "api",
            "created_at": "2026-12-11T10:00:00",
            "participants": list(body.get("attendees") or []),
            "tags": list(body.get("tags") or []),
            "summary": body.get("transcript", "")[:80],
            "decisions": [],
            "action_items": [],
            "linked": {},
        }
        self.meeting_records[meeting_id] = record
        self.meetings_data.insert(
            0,
            {
                "id": meeting_id,
                "title": record["title"],
                "created_at": record["created_at"],
                "summary": record["summary"],
                "decisions": 0,
                "action_items": 0,
                "open_actions": 0,
                "snippet": record["summary"],
            },
        )
        return {"ok": True, "meeting": record}

    def apply_meeting_to_life(self, meeting_id, goal=False):
        self.meeting_life.append((meeting_id, goal))
        return {
            "ok": True,
            "meeting_id": meeting_id,
            "commitments_created": ["commitment-1"],
            "commitments_skipped": 0,
            "goal_created": "goal-1" if goal else "",
            "commitment_ids": ["commitment-1"],
            "goal_id": "goal-1" if goal else "",
        }

    def export_meeting_calendar(self, meeting_id):
        self.meeting_ics.append(meeting_id)
        return {
            "ok": True,
            "path": f"refs/meetings/{meeting_id}.ics",
            "events": 1,
            "bytes": 120,
            "ics": "BEGIN:VCALENDAR",
        }

    def pilot_sessions(self, limit=50):
        return {
            "ok": True,
            "sessions": list(self.pilot_sessions_data),
            "local_only": True,
            "driver_available": False,
        }

    def pilot_session(self, session_id):
        return dict(self.pilot_detail_data[session_id])

    def create_pilot_session(self, body):
        self.pilot_creates.append(body)
        session_id = f"pilot-{len(self.pilot_sessions_data) + 1}"
        actions = []
        for index, item in enumerate(body.get("actions") or [], 1):
            action = dict(item) if isinstance(item, dict) else {"kind": str(item)}
            action.update(
                {
                    "id": f"act-{index}",
                    "description": action.get("description") or action.get("kind", "action"),
                    "risk": action.get("risk") or "low",
                    "requires_countdown": False,
                    "approval": {"status": "idle", "approval_id": ""},
                    "execution": {"status": "pending", "dry_run": bool(body.get("dry_run", True))},
                }
            )
            actions.append(action)
        session = {
            "id": session_id,
            "title": body.get("title") or "Pilot plan",
            "goal": body.get("goal") or "",
            "status": "preview",
            "paused": False,
            "stopped": False,
            "dry_run": bool(body.get("dry_run", True)),
            "driver": body.get("driver") or "none",
            "created_at": "2026-12-11T10:00:00",
            "updated_at": "2026-12-11T10:00:00",
            "expires_at": "2026-12-18T10:00:00",
            "ttl_days": 7,
            "blocked_apps": [],
            "halted_reason": "",
            "actions": actions,
            "approvals": [],
            "counts": {
                "actions": len(actions),
                "executed": 0,
                "dry_run": 0,
                "cancelled": 0,
                "awaiting_approval": 0,
            },
        }
        self.pilot_detail_data[session_id] = session
        self.pilot_sessions_data.insert(
            0,
            {
                "id": session_id,
                "title": session["title"],
                "status": session["status"],
                "dry_run": session["dry_run"],
                "created_at": session["created_at"],
                "updated_at": session["updated_at"],
                "expires_at": session["expires_at"],
            },
        )
        return {"ok": True, "session": session}

    def pilot_action(self, session_id, body):
        self.pilot_actions_log.append((session_id, body))
        session = self.pilot_detail_data[session_id]
        action = str(body.get("action") or "")
        if action == "pause":
            session["paused"] = True
        elif action == "resume":
            session["paused"] = False
        elif action == "stop":
            session["stopped"] = True
            session["status"] = "stopped"
        elif action in ("approve", "deny") and body.get("approval_id"):
            for approval in session.get("approvals") or []:
                if approval.get("id") == body.get("approval_id"):
                    approval["status"] = "approved" if action == "approve" else "denied"
            for item in session.get("actions") or []:
                approval = item.get("approval") or {}
                if approval.get("approval_id") == body.get("approval_id"):
                    approval["status"] = "approved" if action == "approve" else "denied"
        return {"ok": True, "message": f"Pilot {action} done."}

    def pilot_audit(self, session_id):
        return {
            "ok": True,
            "session_id": session_id,
            "events": list(self.pilot_audit_data.get(session_id) or []),
        }

    def design_reviews(self, limit=30):
        return {"ok": True, "sessions": list(self.design_sessions_data), "local_only": True}

    def design_review(self, session_id):
        session = self.design_detail_data[session_id]
        decision = None
        if session.get("status") == "approved":
            decision = {
                "selected_variant": session.get("selected_variant"),
                "selected": {
                    "name": next(
                        (
                            variant.get("name")
                            for variant in session.get("variants") or []
                            if variant.get("id") == session.get("selected_variant")
                        ),
                        "",
                    )
                },
                "approved_by": "user",
                "approved_at": "2026-12-11T10:00:00",
                "notes": "",
            }
        return {"ok": True, "session": session, "decision": decision, "local_only": True}

    def create_design_review(self, body):
        self.design_creates.append(body)
        session_id = f"design-{len(self.design_detail_data) + 1}"
        variants = []
        for index, item in enumerate(body.get("variants") or [], 1):
            source = item if isinstance(item, dict) else {"html": str(item)}
            variants.append(
                {
                    "id": f"var-{index}",
                    "name": source.get("name") or f"Variant {index}",
                    "description": source.get("description") or "",
                    "notes": source.get("notes") or "",
                    "html": source.get("html") or "",
                    "revision": 1,
                    "created_at": "2026-12-11T10:00:00",
                    "updated_at": "2026-12-11T10:00:00",
                }
            )
        session = {
            "version": 1,
            "id": session_id,
            "title": body.get("title") or "Design review",
            "brief": body.get("brief") or "",
            "context": body.get("context") or "",
            "status": "open",
            "created_at": "2026-12-11T10:00:00",
            "updated_at": "2026-12-11T10:00:00",
            "selected_variant": "",
            "variants": variants,
            "comments": [],
            "history": [],
        }
        self.design_detail_data[session_id] = session
        self.design_sessions_data.insert(
            0,
            {
                "id": session_id,
                "title": session["title"],
                "status": "open",
                "created_at": session["created_at"],
                "updated_at": session["updated_at"],
                "variants": len(variants),
                "comments": 0,
                "selected_variant": "",
            },
        )
        return {"ok": True, "session": session}

    def design_review_action(self, session_id, body):
        self.design_actions_log.append((session_id, body))
        session = self.design_detail_data[session_id]
        action = str(body.get("action") or "")
        decision = None
        if action == "approve":
            session["status"] = "approved"
            session["selected_variant"] = body.get("variant_id") or ""
            decision = {
                "selected_variant": session["selected_variant"],
                "selected": {
                    "name": next(
                        (
                            variant.get("name")
                            for variant in session.get("variants") or []
                            if variant.get("id") == session.get("selected_variant")
                        ),
                        "",
                    )
                },
                "approved_by": "user",
                "approved_at": "2026-12-11T10:00:00",
                "notes": body.get("notes") or "",
            }
        elif action == "comment":
            session.setdefault("comments", []).append(
                {
                    "id": f"comment-{len(session.get('comments') or []) + 1}",
                    "variant_id": body.get("variant_id") or "",
                    "author": "user",
                    "text": body.get("text") or "",
                    "created_at": "2026-12-11T10:00:00",
                }
            )
        return {"ok": True, "session": session, "decision": decision}

    def fleet_sessions(self, limit=50):
        return {
            "ok": True,
            "sessions": list(self.fleet_sessions_data),
            "doctor": {"ok": True, "repo_root": "C:/repo"},
            "local_only": True,
        }

    def fleet_session(self, session_id):
        session = self.fleet_detail_data[session_id]
        card_md = (
            f"# {session.get('title')}\n\n2 files changed\nTests: pass"
            if session.get("review", {}).get("card")
            else ""
        )
        return {"ok": True, "session": session, "card_md": card_md, "local_only": True}

    def create_fleet_session(self, body):
        self.fleet_creates.append(body)
        session_id = f"fleet-{len(self.fleet_detail_data) + 1}"
        session = {
            "id": session_id,
            "title": body.get("title") or "Fleet session",
            "agent": body.get("agent") or "opencode",
            "prompt": body.get("prompt") or "",
            "repo_root": "C:/repo",
            "base_ref": body.get("base_ref") or "HEAD",
            "base_commit": "abcdef1234567890",
            "worktree": f"run/fleet/{session_id}",
            "status": "created",
            "created_at": "2026-12-11T10:00:00",
            "updated_at": "2026-12-11T10:00:00",
            "approval": {"status": "pending"},
            "review": {"card": None, "tests": None, "screenshots": []},
            "audit": [],
        }
        self.fleet_detail_data[session_id] = session
        self.fleet_sessions_data.insert(
            0,
            {
                "id": session_id,
                "title": session["title"],
                "agent": session["agent"],
                "status": session["status"],
                "approval": "pending",
                "changed_files": 0,
                "tests_passed": None,
                "created_at": session["created_at"],
                "updated_at": session["updated_at"],
            },
        )
        return {"ok": True, "session": session}

    def fleet_action(self, session_id, body):
        self.fleet_actions_log.append((session_id, body))
        action = str(body.get("action") or "")
        session = self.fleet_detail_data.get(session_id)
        if session is not None:
            if action == "approve":
                session["approval"] = {"status": "approved"}
            elif action == "deny":
                session["approval"] = {"status": "denied"}
            elif action == "card":
                session["review"]["card"] = {
                    "title": session.get("title"),
                    "agent": session.get("agent"),
                    "changed_files": ["a.py", "b.py"],
                    "diff_stat": "2 files changed",
                    "tests": {"passed": True, "exit_code": 0},
                }
                session["review"]["tests"] = {"passed": True, "exit_code": 0}
            elif action == "apply":
                session["apply"] = {"applied_at": "2026-12-11T10:05:00", "files": ["a.py", "b.py"]}
            elif action == "cleanup":
                self.fleet_detail_data.pop(session_id, None)
                self.fleet_sessions_data[:] = [
                    row for row in self.fleet_sessions_data if row.get("id") != session_id
                ]
        return {
            "ok": True,
            "message": f"Fleet {action} done.",
            "session": session,
        }

    def provider_models(self, provider, base_url="", api_key=""):
        return {
            "ok": True,
            "provider": provider,
            "base_url": base_url,
            "models": ["host-a", "host-b"],
        }

    def set_provider(self, provider, model, base_url="", api_key=""):
        self.provider = provider
        self.model = model
        self.provider_switches.append((provider, model, base_url))
        return {
            "ok": True,
            "provider": provider,
            "model": model,
            "base_url": base_url,
            "message": f"Switched to {provider} · {model}",
        }

    def health(self):
        return {"ok": True, "backend": "ollama", "model": self.model}

    def model_info(self):
        return {
            "ok": True,
            "model": self.model,
            "backend": "ollama",
            "models": [self.model, "other-model"],
        }

    def tools(self):
        return {
            "ok": True,
            "count": 1,
            "tools": [
                {
                    "name": "echo_tool",
                    "description": "Echo from the host",
                    "enabled": True,
                }
            ],
        }

    def life_status(self):
        return {
            "ok": True,
            "running": self.life_running,
            "paused": self.life_paused,
            "status": "paused" if self.life_paused else (
                "running" if self.life_running else "idle"
            ),
            "started_at": "2026-12-11T09:00:00" if self.life_running else "",
            "goal": "Review the DNA room" if self.life_running else "",
            "events": ["Life started"] if self.life_running else [],
            "status_text": "GRID Life - status\n  State: awake",
            "goals_text": "No active goals.",
            "diary_text": "GRID Life - diary\n(empty)",
            "error": "",
        }

    def life_action(self, action):
        self.life_calls.append(action)
        if action == "start":
            self.life_running = True
        elif action == "stop":
            self.life_running = False
        elif action == "pause":
            self.life_paused = True
        elif action == "resume":
            self.life_paused = False
        return {"ok": True, "message": f"Life {action} requested."}

    def dna_rooms(self):
        return {
            "ok": True,
            "rooms": [
                {"id": "dna-1", "title": "Host DNA room", "status": "idle"}
            ],
        }

    def dna_room(self, room_id, after=0):
        return {
            "ok": True,
            "room": {"id": room_id, "title": "Host DNA room", "status": "idle"},
            "messages": list(self.dna_messages),
        }

    def dna_add_message(self, room_id, sender="user", kind="chat", content="", meta=None):
        self.dna_sent.append((room_id, sender, kind, content))
        message = {
            "id": (max((m["id"] for m in self.dna_messages), default=0) + 1),
            "timestamp": "2026-12-11T09:02:00",
            "sender": sender,
            "kind": kind,
            "content": content,
            "meta": meta or {},
        }
        self.dna_messages.append(message)
        return {"ok": True, "message": message}

    def dna_ask(self, room_id, prompt):
        self.dna_asked.append((room_id, prompt))
        self.dna_add_message(room_id, "user", "chat", prompt)
        return {"ok": True, "status": "thinking"}

    def dna_propose(self, room_id, request):
        self.dna_proposed.append((room_id, request))
        return {"ok": True, "status": "proposing"}

    def dna_gap(self, room_id, body):
        self.dna_gaps.append((room_id, body))
        return {"ok": True, "status": "gap"}

    def dna_diff(self, proposal_id):
        return {
            "ok": True,
            "name": "host-skill",
            "files": [
                {
                    "path": "SKILL.md",
                    "new": True,
                    "diff": "+# host-skill\n+hello",
                }
            ],
        }

    def run_tool(self, name, tool_input, approve=False):
        self.tool_runs.append((name, tool_input, approve))
        return {"ok": True, "result": f"{name}:{tool_input}"}

    def dna_create(self, title):
        self.actions.append(("create", title))
        return {"ok": True, "room": {"id": "dna-2", "title": title}}

    def dna_archive(self, room_id):
        self.actions.append(("archive", room_id))
        return {"ok": True}

    def dna_decision(self, proposal_id, decision, notes=""):
        self.decisions.append((proposal_id, decision, notes))
        return {"ok": True, "status": "rejected"}

    def command(self, command):
        self.commands.append(command)
        return {"ok": True, "output": "host command output"}

    def threads(self):
        return {
            "threads": [
                {
                    "id": "thr-old",
                    "title": "Previous session",
                    "message_count": 3,
                    "updated_at": "2026-12-11T09:00:00",
                }
            ]
        }

    def thread(self, thread_id):
        return {
            "thread": {
                "id": thread_id,
                "messages": [
                    {"role": "user", "content": "old question"},
                    {"role": "assistant", "content": "old answer"},
                ],
            }
        }

    def approve(self, approval_id, decision):
        self.approvals.append((approval_id, decision))
        return {"ok": True}

    def cancel(self):
        self.cancelled = True

    def set_model(self, model):
        self.model = model
        return {"ok": True, "model": model}

    def run(self, prompt, thread_id, on_event):
        self.runs.append((prompt, thread_id))
        if self.approval:
            on_event(
                {
                    "type": "CUSTOM",
                    "name": "grid.approval_required",
                    "value": {
                        "approvalId": "apr-1",
                        "tool": "delete_file",
                        "input": "C:/tmp/x",
                        "risk": "high",
                    },
                }
            )
        on_event({"type": "TEXT_MESSAGE_CONTENT", "delta": f"host reply: {prompt}"})
        on_event(
            {
                "type": "CUSTOM",
                "name": "grid.stats",
                "value": {
                    "inputTokens": 12,
                    "outputTokens": 7,
                    "totalTokens": 19,
                    "model": self.model,
                },
            }
        )
        on_event({"type": "RUN_FINISHED", "threadId": thread_id})


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class TerminalUiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = GridTuiApp(auto_start=False)
        self.pilot_context = self.app.run_test(size=(110, 34))
        self.pilot = await self.pilot_context.__aenter__()
        await self.pilot.pause()
        self.app.ready = True
        self.app.backend = FakeBackend()
        self.app.orchestrator = FakeOrchestrator()
        self.app.refresh_status()
        FakeLifeRunner.instances.clear()

    async def asyncTearDown(self):
        release = getattr(self.app.orchestrator, "release", None)
        if release is not None:
            release.set()
        await self.pilot_context.__aexit__(None, None, None)

    async def _wait(self, pilot, predicate, loops=500):
        for _ in range(loops):
            await pilot.pause()
            await asyncio.sleep(0.01)
            if predicate():
                return True
        return bool(predicate())

    async def test_layout_and_status(self):
        self.assertIsNotNone(self.app.query_one("#chat"))
        self.assertIsNotNone(self.app.query_one("#activity"))
        self.assertIsNotNone(self.app.query_one("#composer"))
        status = str(self.app.query_one("#status").render())
        self.assertIn("fake-model", status)
        self.assertIn("30 tok", status)

    async def test_prompt_streams_and_prints_answer(self):
        composer = self.app.query_one("#composer")
        composer.focus()
        composer.value = "hello grid"
        await self.pilot.press("enter")

        live = self.app.query_one("#live")
        saw_live = False
        for _ in range(100):
            await self.pilot.pause()
            await asyncio.sleep(0.01)
            rendered = str(live.render())
            if live.styles.display != "none" and "Hel" in rendered:
                saw_live = True
                break
        self.app.orchestrator.release.set()
        for _ in range(120):
            await self.pilot.pause()
            await asyncio.sleep(0.02)
            if not self.app.busy:
                break

        self.assertFalse(self.app.busy)
        self.assertTrue(saw_live, "live stream pane never appeared")
        self.assertEqual(live.styles.display, "none")
        self.assertIn("echo: hello grid", log_text(self.app.query_one("#chat")))
        for _ in range(100):
            await self.pilot.pause()
            await asyncio.sleep(0.01)
            if "demo_tool" in log_text(self.app.query_one("#activity")):
                break
        self.assertIn("demo_tool", log_text(self.app.query_one("#activity")))
        self.assertEqual(self.app.orchestrator.prompts, ["hello grid"])

    async def test_busy_prompt_is_queued(self):
        self.app.busy = True
        composer = self.app.query_one("#composer")
        composer.value = "second"
        await self.pilot.press("enter")
        self.assertEqual(self.app.queue, ["second"])

    async def test_help_and_clear_commands(self):
        composer = self.app.query_one("#composer")
        composer.value = "/?"
        await self.pilot.press("enter")
        await self.pilot.pause()
        self.assertIn("/status", log_text(self.app.query_one("#chat")))

        self.app.action_clear()
        await self.pilot.pause()
        self.assertNotIn("/status", log_text(self.app.query_one("#chat")))

    async def test_local_dna_propose_and_gap(self):
        class Runtime:
            def __init__(self):
                self.proposals = []
                self.gaps = []

            def _dna_propose(self, room_id, body):
                self.proposals.append((room_id, body))
                return 202, {"ok": True}

            def _dna_gap(self, room_id, body):
                self.gaps.append((room_id, body))
                return 202, {"ok": True}

        runtime = Runtime()
        self.app.dna_waker = runtime
        self.app.dna_room_id = "room-local"
        seen = []
        self.app._dna_after_send = lambda room_id, error: seen.append(
            (room_id, error)
        )

        self.app.prompt_dna_propose()
        self.assertTrue(
            await self._wait(
                self.pilot, lambda: isinstance(self.app.screen, PromptScreen)
            )
        )
        self.app.screen.query_one("#prompt-input").value = "build a parser"
        await self.pilot.press("enter")
        self.assertTrue(
            await self._wait(self.pilot, lambda: bool(runtime.proposals))
        )
        self.assertEqual(runtime.proposals[0][0], "room-local")
        self.assertEqual(runtime.proposals[0][1]["request"], "build a parser")

        self.app.prompt_dna_gap()
        self.assertTrue(
            await self._wait(
                self.pilot,
                lambda: bool(self.app.screen.query("#gap-task")),
            )
        )
        self.app.screen.query_one("#gap-task").value = "parse a file"
        self.app.screen.query_one("#gap-expected").value = "structured output"
        self.app.screen.query_one("#gap-actual").value = "plain text"
        self.app.screen.query_one("#gap-help").value = "add a parser"
        await self.pilot.click("#gap-submit")
        self.assertTrue(
            await self._wait(self.pilot, lambda: bool(runtime.gaps))
        )
        self.assertEqual(runtime.gaps[0][1]["task"], "parse a file")
        self.assertEqual(runtime.gaps[0][1]["suggested_help"], "add a parser")
        self.assertTrue(
            await self._wait(
                self.pilot, lambda: len(seen) >= 2 and all(not e for _, e in seen)
            )
        )

    async def test_grid_ui_without_artifact_skips_artifact_card(self):
        self.app._tool_event(
            {
                "type": "CUSTOM",
                "name": "grid.ui",
                "value": {"root": {"type": "card", "title": "ping"}},
            }
        )
        self.assertEqual(len(self.app.activity_buffer), 0)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.txt"
            path.write_text("artifact body", encoding="utf-8")
            self.app._tool_event(
                {
                    "type": "CUSTOM",
                    "name": "grid.artifact",
                    "value": {"path": str(path), "kind": "report"},
                }
            )
            self.assertTrue(self.app.activity_buffer)

    async def test_cd_changes_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.app.handle_command(f'/cd "{tmp}"')
            self.assertEqual(self.app.workspace, str(Path(tmp).resolve()))
            self.app.handle_command("/cwd")
            self.assertIn(
                str(Path(tmp).resolve()),
                log_text(self.app.query_one("#chat")),
            )

    async def test_answer_markdown_table_renders_in_chat(self):
        self.app.finish_prompt(
            "Here is the summary:\n\n"
            "| Aspect | Detail |\n"
            "| --- | --- |\n"
            "| Land | 139 acres handed to AAI |\n\n"
            "My analysis follows."
        )
        text = log_text(self.app.query_one("#chat"))
        self.assertIn("Aspect", text)
        self.assertIn("139 acres handed to AAI", text)
        self.assertIn("My analysis follows.", text)
        self.assertNotIn("| --- | --- |", text)

    async def test_tool_contract_is_stored_for_cards(self):
        self.app._tool_event(
            {
                "type": "CUSTOM",
                "name": "grid.tool",
                "value": {
                    "toolCallId": "call-contract",
                    "tool": "web_search",
                    "ok": True,
                    "error": "",
                    "sources": [
                        {
                            "title": "Raxaul",
                            "url": "https://patnapress.com/x",
                            "domain": "patnapress.com",
                        }
                    ],
                    "artifacts": [],
                },
            }
        )
        self.assertIn("call-contract", self.app._tool_contracts)
        self.assertEqual(
            self.app._tool_contracts["call-contract"]["sources"][0]["domain"],
            "patnapress.com",
        )

    async def test_substantive_summary_does_not_add_raw_preview(self):
        self.app._run_tool_results = [
            {
                "name": "web_search",
                "input": "Raxaul airport construction",
                "result": (
                    "Search results:\n"
                    "1. Bihar Airports: Raxaul airport targeted for "
                    "commissioning by April 2029.\n"
                    "2. Land acquisition completed, work orders issued."
                ),
            }
        ]
        self.app.finish_prompt(
            "According to timesofindia.indiatimes.com, land acquisition is "
            "complete and Raxaul Airport is targeted for commissioning by April 2029."
        )
        text = log_text(self.app.query_one("#chat"))
        self.assertIn("April 2029", text)
        self.assertNotIn("Tool result · web_search", text)

    async def test_missing_content_tool_result_is_visible_in_chat(self):
        self.app.busy = True
        self.app._begin_run_stats()
        report = (
            "OSINT REPORT\n"
            "Target: raxual airport\n"
            "Domain intelligence: no matching domain records were found.\n"
            "Username checks: social profiles for the phrase were not relevant.\n"
            "Analyst note: this target looks like a news topic, not a username."
        )
        self.app._tool_event(
            {
                "type": "TOOL_CALL_START",
                "toolCallId": "call-osint",
                "toolCallName": "osint",
            }
        )
        self.app._tool_event(
            {
                "type": "TOOL_CALL_ARGS",
                "toolCallId": "call-osint",
                "delta": json.dumps({"input": "raxual airport"}),
            }
        )
        self.app._tool_event(
            {
                "type": "TOOL_CALL_RESULT",
                "toolCallId": "call-osint",
                "content": report,
            }
        )
        self.app.finish_prompt(
            "I ran OSINT, but I should search news instead. I will try again."
        )
        text = log_text(self.app.query_one("#chat"))
        self.assertIn("Tool result · osint", text)
        self.assertIn("OSINT REPORT", text)
        self.assertIn("news topic, not a username", text)

    async def test_tool_result_is_not_duplicated_when_answer_uses_it(self):
        report = (
            "OSINT REPORT\n"
            "Target: example.com\n"
            "Registrar: Example Registrar with a distinctive line for matching."
        )
        self.app._run_tool_results = [
            {"name": "osint", "input": "example.com", "result": report}
        ]
        self.app.finish_prompt(report)
        text = log_text(self.app.query_one("#chat"))
        self.assertNotIn("Tool result · osint", text)
        self.assertIn("distinctive line for matching", text)

    async def test_live_stream_is_scrollable(self):
        self.app.show_live("\n".join(f"line {i}" for i in range(60)))
        await self.pilot.pause()
        scroll = self.app.query_one("#live-scroll")
        self.assertEqual(scroll.styles.display, "block")
        self.assertGreater(scroll.max_scroll_y, 0)
        scroll.scroll_to(y=0, animate=False)
        await self.pilot.pause()
        self.assertEqual(scroll.scroll_offset.y, 0)
        self.app.hide_live()
        await self.pilot.pause()
        self.assertEqual(scroll.styles.display, "none")

    async def test_table_tool_renders_in_chat(self):
        self.app.busy = True
        self.app._begin_run_stats()
        self.app._tool_event(
            {
                "type": "TOOL_CALL_START",
                "toolCallId": "call-table",
                "toolCallName": "table",
            }
        )
        table_input = (
            "| Aspect | Summary Detail | Takeaway |\n"
            "| --- | --- | --- |\n"
            "| Land | 139 acres handed to AAI | Expansion advances |"
        )
        self.app._tool_event(
            {
                "type": "TOOL_CALL_ARGS",
                "toolCallId": "call-table",
                "delta": json.dumps({"input": table_input}),
            }
        )
        self.app._tool_event(
            {
                "type": "TOOL_CALL_RESULT",
                "toolCallId": "call-table",
                "content": "Rendered 1 row(s) table.",
            }
        )
        self.assertEqual(self.app._pending_tables, [table_input])
        self.app.finish_prompt("Here is the summary table.")
        text = log_text(self.app.query_one("#chat"))
        self.assertIn("Aspect", text)
        self.assertIn("Summary Detail", text)
        self.assertIn("Takeaway", text)
        self.assertIn("139 acres handed to AAI", text)
        self.assertIn("Here is the summary table.", text)

    async def test_activity_cards_shorten_long_urls(self):
        long_url = "https://example.com/" + "a" * 300
        shortened = self.app._shorten_urls(f"URL: {long_url}")
        self.assertIn("https://example.com/", shortened)
        self.assertIn("…", shortened)
        self.assertLess(len(shortened), 160)
        self.assertIn(
            "/go/v1/…", self.app._shorten_urls("/go/v1/" + "b" * 200)
        )

    async def test_run_stats_and_thinking_animation(self):
        self.app.busy = True
        self.app._begin_run_stats()
        for name in ("run_command", "write_file", "read_file", "weather"):
            self.app._tool_event(
                {
                    "type": "TOOL_CALL_START",
                    "toolCallId": f"call-{name}",
                    "toolCallName": name,
                }
            )
        self.assertEqual(self.app.run_stats["commands"], 1)
        self.assertEqual(self.app.run_stats["edits"], 1)
        self.assertEqual(self.app.run_stats["reads"], 1)
        self.assertEqual(self.app.run_stats["tools"], 1)
        self.assertEqual(self.app.run_stats["thoughts"], 4)
        stats = str(self.app.query_one("#run-stats").render())
        self.assertIn("1 command", stats)
        self.assertIn("1 edit", stats)
        self.assertIn("4 thoughts", stats)
        self.assertIn("1 read", stats)
        self.assertIn("1 tool", stats)
        self.assertEqual(
            self.app.query_one("#run-stats").styles.display, "block"
        )

        self.app._animate_run_stats()
        first = str(self.app.query_one("#live").render())
        self.app._animate_run_stats()
        second = str(self.app.query_one("#live").render())
        self.assertNotEqual(first, second)
        self.assertIn("GRID working", second)

        self.app.busy = False
        self.app.run_active = False
        self.app._run_finished = True
        self.app._run_elapsed = 12
        self.app._render_run_stats()
        done = str(self.app.query_one("#run-stats").render())
        self.assertIn("Done in 12s", done)
        self.assertIn("4 thoughts", done)

    async def test_start_and_stop_api_host(self):
        with mock.patch("grid_api.GridAPIServer") as server_cls:
            server = server_cls.return_value
            server.start.return_value = True
            server.port = 9999
            self.app.start_api_host()
            for _ in range(150):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if self.app.api_server is server:
                    break
            self.assertIs(self.app.api_server, server)
            self.assertIn(
                "API:9999", str(self.app.query_one("#status").render())
            )
            self.app.stop_api_host()
            server.stop.assert_called_once_with()
            self.assertIsNone(self.app.api_server)

    async def test_theme_toggle(self):
        self.app.action_toggle_theme()
        await self.pilot.pause()
        self.assertTrue(self.app.screen.has_class("light"))
        self.app.action_toggle_theme()
        await self.pilot.pause()
        self.assertFalse(self.app.screen.has_class("light"))

    async def test_activity_toggle_works_on_life_tab(self):
        self.app.switch_tab("life")
        await self.pilot.pause()
        self.app.action_toggle_activity()
        await self.pilot.pause()
        self.assertEqual(
            self.app.query_one("#activity").styles.display, "block"
        )
        self.app.action_toggle_activity()
        await self.pilot.pause()
        self.assertEqual(
            self.app.query_one("#activity").styles.display, "none"
        )

    async def test_slash_command_completion(self):
        composer = self.app.query_one("#composer")
        composer.focus()
        composer.value = "/li"
        await self.pilot.pause()
        completion = self.app.query_one("#completion")
        self.assertEqual(completion.styles.display, "block")
        self.assertIn("/life", static_text(completion))
        for _ in range(100):
            await self.pilot.pause()
            await asyncio.sleep(0.01)
            if getattr(composer, "_suggestion", ""):
                break
        self.assertTrue(getattr(composer, "_suggestion", ""))
        await self.pilot.press("tab")
        await self.pilot.pause()
        self.assertEqual(composer.value, "/life")

        self.app.dna_waker = object()
        composer.value = "/me"
        await self.pilot.pause()
        self.assertIn(
            "/memory", static_text(self.app.query_one("#completion"))
        )
        composer.value = "/sec"
        await self.pilot.pause()
        self.assertIn(
            "/security", static_text(self.app.query_one("#completion"))
        )

    async def test_subcommand_completion(self):
        composer = self.app.query_one("#composer")
        composer.value = "/life "
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        self.assertIn("start", completion)
        self.assertIn("tick", completion)
        composer.value = "/provider o"
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        self.assertIn("ollama", completion)
        self.assertIn("openai", completion)
        self.app.dna_waker = object()
        composer.value = "/memory "
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        for expected in (
            "status", "list", "search", "profile", "add", "forget",
            "forget-item", "edit", "tombstones", "build-profile",
            "clear-profile", "clear",
        ):
            self.assertIn(f"/memory {expected}", completion)
        composer.value = "/memory forget-i"
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        self.assertIn("/memory forget-item", completion)
        composer.value = "/security "
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        for expected in ("status", "safe", "trusted_local", "allow", "deny", "remove"):
            self.assertIn(expected, completion)
        composer.value = "/security tru"
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        self.assertIn("/security trusted_local", completion)
        self.assertNotIn("/security allow", completion)
        composer.value = "/subagents "
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        for expected in ("status", "roles", "history", "run"):
            self.assertIn(f"/subagents {expected}", completion)
        composer.value = "/subagents ro"
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        self.assertIn("/subagents roles", completion)
        from grid_core.browser import BROWSER_COMMANDS

        composer.value = "/browser "
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        for expected in BROWSER_COMMANDS:
            self.assertIn(f"/browser {expected}", completion)
        composer.value = "/browser scre"
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        self.assertIn("/browser screenshot", completion)
        self.assertNotIn("/browser fill", completion)
        composer.value = "/voice "
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        for expected in (
            "status", "voices", "speak", "save", "stop", "auto",
            "gender", "set", "help",
        ):
            self.assertIn(f"/voice {expected}", completion)
        composer.value = "/voice spe"
        await self.pilot.pause()
        completion = static_text(self.app.query_one("#completion"))
        self.assertIn("/voice speak", completion)
        self.assertNotIn("/voice save", completion)

    async def test_turn_is_persisted(self):
        class FakeMemory:
            def __init__(self):
                self.history = []
                self.saved = 0

            def add_turn(self, prompt, answer):
                self.history.append((prompt, answer))

            def save(self):
                self.saved += 1

        memory = FakeMemory()
        self.app.memory = memory
        self.app._after_turn("question", "answer")
        self.assertEqual(memory.history, [("question", "answer")])
        self.assertEqual(memory.saved, 1)

    async def test_model_switch_by_unique_substring(self):
        models = ["gemma4:12b-it-qat", "gemma4:e4b", "gemma4:e2b"]
        with mock.patch(
            "grid_agent.LLMBackend.fetch_models", return_value=models
        ), mock.patch(
            "grid_agent.load_config", return_value={}
        ), mock.patch(
            "grid_agent.save_config"
        ) as save_config:
            self.app.switch_model("12b")
            for _ in range(120):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if self.app.backend.model == "gemma4:12b-it-qat":
                    break
        self.assertEqual(self.app.backend.model, "gemma4:12b-it-qat")
        save_config.assert_called_once_with({"model": "gemma4:12b-it-qat"})
        self.assertIn(
            "Model changed to", log_text(self.app.query_one("#chat"))
        )

    async def test_tabs_switch(self):
        from textual.widgets import TabbedContent

        tabs = self.app.query_one("#tabs", TabbedContent)
        self.assertEqual(tabs.active, "tab-chat")
        self.app.switch_tab("life")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-life")
        self.assertEqual(self.app.current_tab(), "life")
        self.app.switch_tab("dna")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-dna")
        self.app.switch_tab("tools")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-tools")
        self.app.switch_tab("chat")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-chat")
        await self.pilot.press("ctrl+2")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-life")
        await self.pilot.press("ctrl+1")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-chat")

    async def test_command_palette_filters_and_switches(self):
        from textual.widgets import OptionList

        await self.pilot.press("ctrl+p")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, GridPalette)
        await self.pilot.press("d", "n", "a")
        await self.pilot.pause()
        options = self.app.screen.query_one("#palette-options", OptionList)
        self.assertGreater(options.option_count, 0)
        self.assertEqual(options.highlighted_option.id, "tab-dna")
        await self.pilot.press("enter")
        await self.pilot.pause()
        from textual.widgets import TabbedContent

        self.assertEqual(
            self.app.query_one("#tabs", TabbedContent).active, "tab-dna"
        )

    async def test_command_palette_escape_closes(self):
        await self.pilot.press("ctrl+p")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, GridPalette)
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertNotIsInstance(self.app.screen, GridPalette)

    async def test_life_start_pause_and_stop(self):
        self.app.tools = FakeTools()
        with mock.patch("grid_awake.ResidentAutopilot", FakeLifeRunner):
            self.app.start_life()
            runner = FakeLifeRunner.instances[-1]
            for _ in range(120):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if runner.started.is_set():
                    break
            self.assertTrue(runner.started.is_set())
            self.assertTrue(self.app._life_running())
            self.app.switch_tab("life")
            await self.pilot.pause()
            self.assertIn(
                "running", static_text(self.app.query_one("#life-summary"))
            )
            self.assertIn(
                "Life started", static_text(self.app.query_one("#life-feed"))
            )

            self.app.toggle_life_pause()
            await self.pilot.pause()
            self.assertTrue(self.app.tools.life.paused)
            self.assertEqual(
                self.app.query_one("#life-pause").label, "Resume"
            )

            self.app.toggle_life_pause()
            await self.pilot.pause()
            self.assertFalse(self.app.tools.life.paused)

            self.app.stop_life()
            for _ in range(150):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if not self.app._life_running():
                    break
            self.assertFalse(self.app._life_running())
            self.assertTrue(runner.token.cancelled)
            self.assertIn(
                "Life stopped", static_text(self.app.query_one("#life-feed"))
            )

    async def test_life_tick_command(self):
        from textual.widgets import TabbedContent

        self.app.tools = FakeTools()
        composer = self.app.query_one("#composer")
        composer.value = "/life"
        await self.pilot.press("enter")
        await self.pilot.pause()
        self.assertEqual(
            self.app.query_one("#tabs", TabbedContent).active, "tab-life"
        )

        composer.value = "/life tick"
        await self.pilot.press("enter")
        for _ in range(150):
            await self.pilot.pause()
            await asyncio.sleep(0.01)
            if not self.app.life_ticking and self.app.tools.life.ticks:
                break
        self.assertEqual(self.app.tools.life.ticks, 1)
        self.assertFalse(self.app.life_ticking)
        self.assertIn(
            "Heartbeat complete",
            static_text(self.app.query_one("#life-feed")),
        )

    async def test_life_blocks_chat_while_running(self):
        self.app.tools = FakeTools()
        with mock.patch("grid_awake.ResidentAutopilot", FakeLifeRunner):
            self.app.start_life()
            runner = FakeLifeRunner.instances[-1]
            for _ in range(120):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if runner.started.is_set():
                    break
            composer = self.app.query_one("#composer")
            self.app.action_toggle_activity()
            composer.value = "hello while life runs"
            await self.pilot.press("enter")
            await self.pilot.pause()
            self.assertEqual(self.app.orchestrator.prompts, [])
            self.assertIn(
                "Life is running",
                log_text(self.app.query_one("#activity")),
            )
            self.app.stop_life()
            for _ in range(150):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if not self.app._life_running():
                    break

    async def test_dna_room_browser(self):
        from grid_dna import DnaStore

        with tempfile.TemporaryDirectory() as tmp:
            store = DnaStore(Path(tmp) / "dna")
            room = store.create_room("Terminal DNA room")
            store.add_message(
                room["id"], "user", "chat", "hello from the DNA transcript"
            )
            self.app.dna_store = store
            self.app.dna_room_id = room["id"]
            self.app.switch_tab("dna")
            await self.pilot.pause()
            self.assertIn(
                "Terminal DNA room",
                static_text(self.app.query_one("#dna-room-title")),
            )
            self.assertIn(
                "hello from the DNA transcript",
                log_text(self.app.query_one("#dna-transcript")),
            )

    async def test_dna_reject_proposal(self):
        from grid_dna import DnaStore
        from grid_dna_skills import load_proposal, save_proposal

        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / "staging"
            staging.mkdir()
            store = DnaStore(Path(tmp) / "dna")
            room = store.create_room("Proposal room")
            proposal_id = "prop-abcdef123456"
            with mock.patch("grid_dna_skills.STAGING_DIR", staging):
                save_proposal(
                    {
                        "id": proposal_id,
                        "room_id": room["id"],
                        "status": "proposed",
                        "report": {
                            "name": "demo-skill",
                            "tests": {"ok": True},
                            "files": {},
                        },
                    }
                )
                self.app.dna_store = store
                self.app.dna_room_id = room["id"]
                self.app.dna_selected_proposal = proposal_id
                self.app.refresh_dna_rooms()
                await self.pilot.pause()
                self.app.select_dna_proposal(proposal_id)
                self.app.decide_dna("reject")
                await self.pilot.pause()
                self.assertIsInstance(self.app.screen, ConfirmScreen)
                await self.pilot.press("y")
                for _ in range(200):
                    await self.pilot.pause()
                    await asyncio.sleep(0.01)
                    if not self.app.dna_decision_busy:
                        break
                self.assertFalse(self.app.dna_decision_busy)
                self.assertEqual(load_proposal(proposal_id)["status"], "rejected")

    async def test_tools_filter_and_run(self):
        from textual.widgets import OptionList

        self.app.tools = FakeTools()
        self.app.switch_tab("tools")
        await self.pilot.pause()
        options = self.app.query_one("#tool-list", OptionList)
        self.assertEqual(options.option_count, 1)
        self.app.query_one("#tool-filter", Input).value = "echo"
        await self.pilot.pause()
        self.assertIn(
            "Echo the input back",
            log_text(self.app.query_one("#tool-detail")),
        )
        self.app.query_one(ToolsPane).run_selected()
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen)
        prompt = self.app.screen.query_one("#prompt-input", Input)
        prompt.value = "hello tool"
        await self.pilot.press("enter")
        for _ in range(150):
            await self.pilot.pause()
            await asyncio.sleep(0.01)
            if "echo_tool:hello tool" in log_text(
                self.app.query_one("#tool-detail")
            ):
                break
        self.assertIn(
            "echo_tool:hello tool",
            log_text(self.app.query_one("#tool-detail")),
        )

    async def test_copy_last_answer(self):
        self.app.last_answer = "copy this answer"
        with mock.patch.object(self.app, "copy_text") as copy_text:
            self.app.copy_last("answer")
        copy_text.assert_called_once_with("copy this answer")

    async def test_copy_selection_wires_to_clipboard(self):
        with mock.patch.object(
            self.app.screen, "get_selected_text", return_value="selected text"
        ), mock.patch.object(self.app, "copy_text") as copy_text:
            self.app.action_copy_selection()
        copy_text.assert_called_once_with("selected text")

    async def test_copy_command(self):
        self.app.last_answer = "command copy"
        composer = self.app.query_one("#composer")
        with mock.patch.object(self.app, "copy_text") as copy_text:
            composer.value = "/copy"
            await self.pilot.press("enter")
            await self.pilot.pause()
        copy_text.assert_called_once_with("command copy")

    async def test_copy_text_uses_windows_clip(self):
        if sys.platform != "win32":
            self.skipTest("Windows clipboard path")
        with mock.patch("grid_tui.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertTrue(self.app.copy_text("hello", announce=False))
        self.assertEqual(run.call_args.args[0], ["clip.exe"])

    async def test_dna_local_composer(self):
        from grid_dna import DnaStore

        with tempfile.TemporaryDirectory() as tmp:
            store = DnaStore(Path(tmp) / "dna")
            room = store.create_room("Local composer room")
            self.app.dna_store = store
            self.app.dna_room_id = room["id"]
            self.app.open_dna_room(room["id"])
            self.app.switch_tab("dna")
            self.assertTrue(
                await self._wait(
                    self.pilot,
                    lambda: self.app.current_tab() == "dna"
                    and self.app.dna_room_id == room["id"],
                )
            )
            composer = self.app.query_one("#composer")
            self.assertTrue(composer.has_focus)
            asked = []
            self.app.ask_dna_room = lambda text: asked.append(text)
            composer.value = "hello from the local composer"
            await self.pilot.press("enter")
            await self.pilot.pause()
            _room, messages = store.get_room(room["id"], 0)
            self.assertIn(
                "hello from the local composer",
                [message.get("content") for message in messages],
            )
            self.assertEqual(self.app.current_tab(), "dna")
            self.assertEqual(asked, [])
            self.assertEqual(self.app.orchestrator.prompts, [])

    async def test_dna_grid_mention_asks_grid(self):
        from grid_dna import DnaStore

        with tempfile.TemporaryDirectory() as tmp:
            store = DnaStore(Path(tmp) / "dna")
            room = store.create_room("Mention room")
            self.app.dna_store = store
            self.app.dna_room_id = room["id"]
            self.app.open_dna_room(room["id"])
            self.app.switch_tab("dna")
            self.assertTrue(
                await self._wait(
                    self.pilot,
                    lambda: self.app.current_tab() == "dna"
                    and self.app.dna_room_id == room["id"],
                )
            )
            asked = []
            self.app.ask_dna_room = lambda text: asked.append(text)
            composer = self.app.query_one("#composer")
            composer.focus()
            composer.value = "@grid explain the gap"
            await self.pilot.press("enter")
            self.assertTrue(await self._wait(self.pilot, lambda: bool(asked)))
            self.assertEqual(asked, ["@grid explain the gap"])
            self.assertEqual(self.app.current_tab(), "dna")
            self.assertEqual(self.app.orchestrator.prompts, [])

    async def test_dropped_path_becomes_attachment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dropped.txt"
            path.write_text("drop-marker", encoding="utf-8")
            composer = self.app.query_one("#composer")
            composer.value = str(path)
            await self.pilot.press("enter")
            await self.pilot.pause()
            self.assertEqual(self.app.attachment_path, str(path))
            self.assertFalse(self.app.busy)

    async def test_dna_attach_file_to_next_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.txt"
            path.write_text("attachment-body-marker", encoding="utf-8")
            self.app.attach_file(str(path))
            composer = self.app.query_one("#composer")
            composer.value = "summarize the attachment"
            await self.pilot.press("enter")
            for _ in range(100):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if self.app.orchestrator.prompts:
                    break
            self.assertTrue(self.app.orchestrator.prompts)
            prompt = self.app.orchestrator.prompts[0]
            self.assertIn("attachment-body-marker", prompt)
            self.assertIn("summarize the attachment", prompt)
            self.app.orchestrator.release.set()

    async def test_approval_modal_allow(self):
        result = {}
        self.app.push_screen(
            ApprovalScreen("delete_file", "C:/tmp/x.txt", "high"),
            lambda value: result.setdefault("value", value),
        )
        await self.pilot.pause()
        await self.pilot.press("a")
        await self.pilot.pause()
        self.assertEqual(result.get("value"), "y")

    async def test_approval_modal_deny(self):
        result = {}
        self.app.push_screen(
            ApprovalScreen("format_disk", "D:", "critical"),
            lambda value: result.setdefault("value", value),
        )
        await self.pilot.pause()
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertEqual(result.get("value"), "n")


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class HostModeTests(unittest.IsolatedAsyncioTestCase):
    async def _wait(self, pilot, predicate, loops=500):
        for _ in range(loops):
            await pilot.pause()
            await asyncio.sleep(0.01)
            if predicate():
                return True
        return bool(predicate())

    async def test_host_startup_chat_and_stats(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            status = str(app.query_one("#status").render())
            self.assertIn("host", status)
            self.assertIn("host-model", status)
            self.assertIn("1 tools", status)
            self.assertFalse(app.query_one("#tool-run").disabled)

            composer = app.query_one("#composer")
            composer.value = "hello host"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: not app.busy
                    and "host reply: hello host"
                    in log_text(app.query_one("#chat")),
                )
            )
            self.assertEqual(app.backend.last_usage, {"input": 12, "output": 7})
            self.assertEqual(host.runs[0][1], app.host_thread_id)
            self.assertIn(
                "19 tok", str(app.query_one("#status").render())
            )

    async def test_host_command_and_new_thread(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            composer = app.query_one("#composer")
            composer.value = "/memory"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "host command output"
                    in log_text(app.query_one("#chat")),
                )
            )
            self.assertEqual(host.commands, ["/memory"])

            old_thread = app.host_thread_id
            composer.value = "/new"
            await pilot.press("enter")
            await pilot.pause()
            self.assertNotEqual(app.host_thread_id, old_thread)

    async def test_host_subcommand_completion(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            composer = app.query_one("#composer")
            composer.value = "/memory "
            await pilot.pause()
            completion = static_text(app.query_one("#completion"))
            self.assertIn("status", completion)
            self.assertIn("clear", completion)
            composer.value = "/life goal "
            await pilot.pause()
            completion = static_text(app.query_one("#completion"))
            self.assertIn("add", completion)
            self.assertIn("done", completion)

    async def test_host_dna_composer_and_polling(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 44)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.switch_tab("dna")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "hello from the host room"
                    in log_text(app.query_one("#dna-transcript")),
                )
            )
            composer = app.query_one("#composer")
            composer.value = "@opencode please add a skill"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(host.dna_sent))
            )
            self.assertEqual(host.dna_sent[0][3], "@opencode please add a skill")
            self.assertEqual(app.current_tab(), "dna")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "@opencode please add a skill"
                    in log_text(app.query_one("#dna-transcript")),
                )
            )

            host.dna_messages.append(
                {
                    "id": 99,
                    "timestamp": "2026-12-11T09:03:00",
                    "sender": "opencode",
                    "kind": "answer",
                    "content": "opencode replied",
                    "meta": {},
                }
            )
            app._poll_dna_room()
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "opencode replied"
                    in log_text(app.query_one("#dna-transcript")),
                )
            )

            app.ask_dna_room("explain the proposal")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(host.dna_asked))
            )
            self.assertEqual(host.dna_asked[0][1], "explain the proposal")

    async def test_host_dna_propose_and_gap(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 44)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.switch_tab("dna")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(app.dna_room_id))
            )
            app.prompt_dna_propose()
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, PromptScreen)
                )
            )
            field = app.screen.query_one("#prompt-input")
            field.value = "build a parser skill"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(host.dna_proposed))
            )
            self.assertEqual(host.dna_proposed[0][1], "build a parser skill")

            app.prompt_dna_gap()
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: bool(app.screen.query("#gap-task")),
                )
            )
            app.screen.query_one("#gap-task").value = "parse a file"
            app.screen.query_one("#gap-expected").value = "structured output"
            app.screen.query_one("#gap-actual").value = "plain text"
            app.screen.query_one("#gap-help").value = "add a parser"
            await pilot.click("#gap-submit")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(host.dna_gaps))
            )
            body = host.dna_gaps[0][1]
            self.assertEqual(body["task"], "parse a file")
            self.assertEqual(body["suggested_help"], "add a parser")

    async def test_host_dna_diff_viewer(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 44)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.switch_tab("dna")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(app.dna_proposals))
            )
            app.show_dna_diff()
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, TextViewerScreen)
                )
            )
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "+hello"
                    in log_text(app.screen.query_one("#viewer-log")),
                )
            )

    async def test_host_tool_run_with_approval(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.switch_tab("tools")
            await pilot.pause()
            app.run_tool("echo_tool", "hello tool")
            await pilot.pause()
            self.assertIsInstance(app.screen, ConfirmScreen)
            await pilot.press("y")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(host.tool_runs))
            )
            self.assertEqual(host.tool_runs[0], ("echo_tool", "hello tool", True))
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "echo_tool:hello tool"
                    in log_text(app.query_one("#tool-detail")),
                )
            )

    async def test_host_provider_picker(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.open_provider_picker()
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: isinstance(app.screen, GridPalette)
                    and "Choose a provider"
                    in str(app.screen.query_one("#palette-title").render()),
                )
            )
            await pilot.press("down")
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: isinstance(app.screen, GridPalette)
                    and "LM Studio models"
                    in str(app.screen.query_one("#palette-title").render()),
                )
            )
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(host.provider_switches))
            )
            self.assertEqual(host.provider_switches[0][0], "lm_studio")
            self.assertEqual(host.provider_switches[0][1], "host-a")
            self.assertEqual(app.backend.model, "host-a")
            self.assertEqual(app.backend.type, "lm_studio")

    async def test_host_thread_picker(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.prompt_thread_picker()
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: isinstance(app.screen, GridPalette)
                    and "Resume a host thread"
                    in str(app.screen.query_one("#palette-title").render()),
                )
            )
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: app.host_thread_id == "thr-old"
                    and "old answer" in log_text(app.query_one("#chat")),
                )
            )

    async def test_host_threads_and_resume(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            composer = app.query_one("#composer")
            composer.value = "/threads"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "thr-old" in log_text(app.query_one("#chat"))
                    and "Previous session" in log_text(app.query_one("#chat")),
                )
            )
            composer.value = "/thread thr-old"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "old answer" in log_text(app.query_one("#chat")),
                )
            )
            self.assertEqual(app.host_thread_id, "thr-old")
            self.assertIn("thr-old", str(app.query_one("#status").render()))

    async def test_host_life_controls(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.switch_tab("life")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "State: idle"
                    in static_text(app.query_one("#life-summary")),
                )
            )
            app.start_life()
            self.assertTrue(
                await self._wait(pilot, lambda: "start" in host.life_calls)
            )
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "running"
                    in static_text(app.query_one("#life-summary")),
                )
            )
            app.toggle_life_pause()
            self.assertTrue(
                await self._wait(pilot, lambda: "pause" in host.life_calls)
            )
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "paused"
                    in static_text(app.query_one("#life-summary")),
                )
            )
            app.stop_life()
            self.assertTrue(
                await self._wait(pilot, lambda: "stop" in host.life_calls)
            )

    async def test_host_dna_room_and_reject(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.switch_tab("dna")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "hello from the host room"
                    in log_text(app.query_one("#dna-transcript")),
                )
            )
            self.assertEqual(len(app.dna_proposals), 1)
            proposal_id = app.dna_proposals[0]["id"]
            self.assertEqual(proposal_id, "prop-abcdef123456")

            app.decide_dna("reject")
            await pilot.pause()
            self.assertIsInstance(app.screen, ConfirmScreen)
            await pilot.press("y")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(host.decisions))
            )
            self.assertEqual(host.decisions[0][0], proposal_id)
            self.assertEqual(host.decisions[0][1], "reject")

    async def test_host_approval_modal(self):
        host = FakeHost(approval=True)
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            composer = app.query_one("#composer")
            composer.value = "needs approval"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, ApprovalScreen)
                )
            )
            self.assertEqual(
                len(list(app.screen.query("#always"))), 1
            )
            await pilot.click("#always")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: not app.busy
                    and "host reply: needs approval"
                    in log_text(app.query_one("#chat")),
                )
            )
            self.assertEqual(host.approvals, [("apr-1", "always")])

    async def test_host_model_switch(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.switch_model("other")
            self.assertTrue(
                await self._wait(pilot, lambda: host.model == "other-model")
            )
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "other-model"
                    in str(app.query_one("#status").render()),
                )
            )


    async def test_host_meetings_workspace(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 44)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.switch_tab("meetings")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "Weekly sync"
                    in static_text(app.query_one("#meetings-title"))
                    and "Update pricing"
                    in log_text(app.query_one("#meetings-detail")),
                )
            )
            self.assertFalse(app.query_one("#meetings-life").disabled)
            self.assertFalse(app.query_one("#meetings-ics").disabled)

            await pilot.click("#meetings-life")
            self.assertTrue(
                await self._wait(pilot, lambda: isinstance(app.screen, ConfirmScreen))
            )
            await pilot.press("y")
            self.assertTrue(await self._wait(pilot, lambda: bool(host.meeting_life)))
            self.assertEqual(host.meeting_life[0], ("meet-1", False))

            await pilot.click("#meetings-ics")
            self.assertTrue(await self._wait(pilot, lambda: bool(host.meeting_ics)))
            self.assertEqual(host.meeting_ics, ["meet-1"])

            app.prompt_new_meeting()
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, WorkflowFormScreen)
                )
            )
            app.screen.query_one("#wf-title", Input).value = "Launch sync"
            app.screen.query_one("#wf-transcript").load_text(
                "[00:00] Alice: We decided to launch Friday."
            )
            await pilot.click("#wf-submit")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(host.meeting_creates))
            )
            self.assertEqual(host.meeting_creates[0]["title"], "Launch sync")
            self.assertIn("launch Friday", host.meeting_creates[0]["transcript"])
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "Launch sync"
                    in static_text(app.query_one("#meetings-title")),
                )
            )

    async def test_host_pilot_workspace_actions_and_audit(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 44)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.switch_tab("pilot")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "Demo plan"
                    in static_text(app.query_one("#pilot-title"))
                    and "act-1" in log_text(app.query_one("#pilot-detail"))
                    and "apr-1" in log_text(app.query_one("#pilot-detail")),
                )
            )
            self.assertFalse(app.query_one("#pilot-approve").disabled)

            await pilot.click("#pilot-pause")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: any(
                        body.get("action") == "pause"
                        for _sid, body in host.pilot_actions_log
                    ),
                )
            )

            await pilot.click("#pilot-approve")
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, GridPalette)
                )
            )
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: any(
                        body.get("action") == "approve"
                        and body.get("approval_id") == "apr-1"
                        for _sid, body in host.pilot_actions_log
                    ),
                )
            )

            await pilot.click("#pilot-audit")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: isinstance(app.screen, TextViewerScreen),
                )
            )
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "session.created"
                    in log_text(app.screen.query_one("#viewer-log")),
                )
            )
            await pilot.press("escape")

            await pilot.click("#pilot-stop")
            self.assertTrue(
                await self._wait(pilot, lambda: isinstance(app.screen, ConfirmScreen))
            )
            await pilot.press("y")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: any(
                        body.get("action") == "stop"
                        for _sid, body in host.pilot_actions_log
                    ),
                )
            )

            app.prompt_new_pilot_plan()
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, WorkflowFormScreen)
                )
            )
            app.screen.query_one("#wf-title", Input).value = "Staging review"
            await pilot.click("#wf-submit")
            self.assertTrue(
                await self._wait(pilot, lambda: bool(host.pilot_creates))
            )
            self.assertEqual(host.pilot_creates[0]["title"], "Staging review")
            self.assertTrue(host.pilot_creates[0]["dry_run"])

    async def test_host_reviews_design_and_fleet(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 44)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            app.switch_tab("reviews")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "Hero review"
                    in static_text(app.query_one("#design-title"))
                    and "Compact hero"
                    in log_text(app.query_one("#design-detail"))
                    and "Looks good"
                    in log_text(app.query_one("#design-detail")),
                )
            )

            await pilot.click("#design-comment")
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, GridPalette)
                )
            )
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(pilot, lambda: isinstance(app.screen, PromptScreen))
            )
            app.screen.query_one("#prompt-input", Input).value = "Tighten spacing"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: any(
                        body.get("action") == "comment"
                        and body.get("text") == "Tighten spacing"
                        for _sid, body in host.design_actions_log
                    ),
                )
            )

            await pilot.click("#design-approve")
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, GridPalette)
                )
            )
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(pilot, lambda: isinstance(app.screen, ConfirmScreen))
            )
            await pilot.press("y")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: any(
                        body.get("action") == "approve"
                        and body.get("variant_id") == "var-a"
                        for _sid, body in host.design_actions_log
                    ),
                )
            )

            await pilot.click("#design-html")
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, GridPalette)
                )
            )
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, TextViewerScreen)
                )
            )
            self.assertIn(
                "<h1>Compact</h1>",
                log_text(app.screen.query_one("#viewer-log")),
            )
            await pilot.click("#viewer-close")
            self.assertTrue(
                await self._wait(
                    pilot, lambda: not isinstance(app.screen, TextViewerScreen)
                )
            )

            pane = app.query_one(ReviewsPane)
            pane.show_mode("fleet")
            app.refresh_fleet_sessions()
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: "Fix cache"
                    in static_text(app.query_one("#fleet-title"))
                    and "2 files changed"
                    in log_text(app.query_one("#fleet-detail")),
                )
            )

            await pilot.click("#fleet-card")
            self.assertTrue(
                await self._wait(
                    pilot, lambda: isinstance(app.screen, WorkflowFormScreen)
                )
            )
            await pilot.click("#wf-submit")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: any(
                        body.get("action") == "card"
                        for _sid, body in host.fleet_actions_log
                    ),
                )
            )

            await pilot.click("#fleet-approve")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: any(
                        body.get("action") == "approve"
                        for _sid, body in host.fleet_actions_log
                    ),
                )
            )
            self.assertTrue(
                await self._wait(
                    pilot, lambda: not app.query_one("#fleet-apply").disabled
                )
            )
            await pilot.click("#fleet-apply")
            self.assertTrue(
                await self._wait(pilot, lambda: isinstance(app.screen, ConfirmScreen))
            )
            await pilot.press("y")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: any(
                        body.get("action") == "apply"
                        and body.get("confirm") is True
                        for _sid, body in host.fleet_actions_log
                    ),
                )
            )

    async def test_host_workflow_slash_commands_switch_tabs(self):
        host = FakeHost()
        app = GridTuiApp(host=host)
        async with app.run_test(size=(120, 44)) as pilot:
            self.assertTrue(await self._wait(pilot, lambda: app.ready))
            composer = app.query_one("#composer", Input)
            composer.value = "/meetings"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(pilot, lambda: app.current_tab() == "meetings")
            )
            composer.value = "/pilot"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(pilot, lambda: app.current_tab() == "pilot")
            )
            composer.value = "/reviews fleet"
            await pilot.press("enter")
            self.assertTrue(
                await self._wait(
                    pilot,
                    lambda: app.current_tab() == "reviews"
                    and app.query_one(ReviewsPane).active_mode() == "fleet",
                )
            )


class WorkflowApiLocalTests(unittest.TestCase):
    def test_local_facade_uses_in_process_endpoint_mixins(self):
        from grid_core.tui_workflows import WorkflowApi, WorkflowApiError

        calls = []

        class FakeServer:
            def _meetings_list_endpoint(self, query):
                calls.append(("meetings", query))
                return 200, {"ok": True, "meetings": [{"id": "m-1"}]}

            def _pilot_action_endpoint(self, session_id, body):
                calls.append(("pilot_action", session_id, body))
                return 200, {"ok": True, "message": "Pilot approve done."}

            def _fleet_action_endpoint(self, session_id, body):
                calls.append(("fleet_action", session_id, body))
                return 400, {"ok": False, "error": "confirm=true is required"}

        api = WorkflowApi(server=FakeServer())
        meetings = api.meetings(query="sync")
        self.assertEqual(meetings["meetings"][0]["id"], "m-1")
        result = api.pilot_action(
            "pilot-1", {"action": "approve", "approval_id": "apr-1"}
        )
        self.assertEqual(result["message"], "Pilot approve done.")
        with self.assertRaises(WorkflowApiError):
            api.fleet_action("fleet-1", {"action": "apply"})
        self.assertEqual(calls[0], ("meetings", {"q": "sync", "limit": 50}))
        self.assertEqual(
            calls[1],
            (
                "pilot_action",
                "pilot-1",
                {"action": "approve", "approval_id": "apr-1"},
            ),
        )

    def test_facade_requires_host_or_local_server(self):
        from grid_core.tui_workflows import WorkflowApi, WorkflowApiError

        with self.assertRaises(WorkflowApiError):
            WorkflowApi()


class ProviderMetadataTests(unittest.TestCase):
    def test_magnitude_provider_in_tui_definition_and_subcommands(self):
        from grid_tui import TUI_SUBCOMMANDS, provider_definitions

        providers = {row["id"]: row for row in provider_definitions()}
        self.assertIn("magnitude", providers)
        self.assertFalse(providers["magnitude"]["needs_key"])
        self.assertTrue(providers["magnitude"].get("key_optional"))
        self.assertEqual(
            providers["magnitude"]["default_url"],
            "http://127.0.0.1:10100/inference/v1",
        )
        self.assertIn(
            "magnitude",
            [row[0] for row in TUI_SUBCOMMANDS["/provider"]],
        )


if __name__ == "__main__":
    unittest.main()
