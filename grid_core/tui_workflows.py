"""Meetings, Pilot Mode and Reviews workspaces for the GRID TUI.

The terminal uses the same host API handlers as Web/Desktop/Android. In host
mode calls go over HTTP through :class:`HostClient`; in the local TUI they call
the in-process ``GridAPIServer`` endpoint mixins on ``dna_waker`` directly.
"""

from __future__ import annotations

import json
import time
from typing import Any, Optional

from rich.markup import escape
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Checkbox,
    Input,
    OptionList,
    RichLog,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
)
from textual.widgets.option_list import Option

from grid_core.errors import note_swallowed
from grid_core.tui_theme import (
    M_BLUE,
    M_BRIGHT,
    M_CYAN,
    M_DIM,
    M_ERROR,
    M_MUTED,
    M_PURPLE,
    M_TEXT,
    M_WARN,
)
from grid_core.tui_widgets import (
    ConfirmScreen,
    GridPalette,
    PromptScreen,
    TextViewerScreen,
)


DEFAULT_PILOT_ACTIONS = json.dumps(
    [{"kind": "observe"}, {"kind": "wait", "params": {"seconds": 1}}],
    indent=2,
)

SAMPLE_DESIGN_VARIANTS = json.dumps(
    {
        "variants": [
            {
                "name": "Compact hero",
                "description": "Tighter headline with one primary action.",
                "notes": "Use in chat-first layout.",
                "html": (
                    "<!doctype html><html><body style=\"font-family:system-ui;"
                    "background:#0c0c0e;color:#f5f5f7;padding:24px\">"
                    "<h1>Compact hero</h1><p>One focused action.</p>"
                    "<button>Start</button></body></html>"
                ),
            },
            {
                "name": "Bold hero",
                "description": "Larger statement copy.",
                "notes": "Better for landing pages.",
                "html": (
                    "<!doctype html><html><body style=\"font-family:system-ui;"
                    "background:#141416;color:#f5f5f7;padding:24px\">"
                    "<h1 style=\"font-size:40px\">Bold hero</h1>"
                    "<p>Say it with confidence.</p></body></html>"
                ),
            },
        ]
    },
    indent=2,
)


class WorkflowApiError(RuntimeError):
    pass


class WorkflowApi:
    """One facade over HostClient and the in-process host API server."""

    def __init__(self, host=None, server=None):
        if host is None and server is None:
            raise WorkflowApiError(
                "Workflow API is unavailable. Restart GRID or start the host."
            )
        self.host = host
        self.server = server

    def _local(self, method: str, *args) -> dict:
        handler = getattr(self.server, method, None)
        if handler is None:
            raise WorkflowApiError(f"Local API handler missing: {method}")
        result = handler(*args)
        if not isinstance(result, tuple) or len(result) != 2:
            raise WorkflowApiError(f"Local API handler {method} returned bad data")
        code, payload = result
        if int(code) >= 400 or (
            isinstance(payload, dict) and payload.get("ok") is False
        ):
            detail = ""
            if isinstance(payload, dict):
                detail = str(payload.get("error") or "")
            raise WorkflowApiError(detail or f"HTTP {code}")
        return payload if isinstance(payload, dict) else {"ok": True, "data": payload}

    def meetings(self, query: str = "", limit: int = 50) -> dict:
        if self.host is not None:
            return self.host.meetings(query=query, limit=limit)
        return self._local(
            "_meetings_list_endpoint", {"q": query, "limit": limit}
        )

    def meeting(self, meeting_id: str) -> dict:
        if self.host is not None:
            return self.host.meeting(meeting_id)
        return self._local("_meetings_detail_endpoint", meeting_id)

    def create_meeting(self, body: dict) -> dict:
        if self.host is not None:
            return self.host.create_meeting(body)
        return self._local("_meetings_create_endpoint", body)

    def apply_meeting_to_life(self, meeting_id: str, goal: bool = False) -> dict:
        if self.host is not None:
            return self.host.apply_meeting_to_life(meeting_id, goal=goal)
        return self._local(
            "_meetings_life_endpoint", meeting_id, {"goal": bool(goal)}
        )

    def export_meeting_calendar(self, meeting_id: str) -> dict:
        if self.host is not None:
            return self.host.export_meeting_calendar(meeting_id)
        return self._local("_meetings_calendar_endpoint", meeting_id)

    def pilot_sessions(self, limit: int = 50) -> dict:
        if self.host is not None:
            return self.host.pilot_sessions(limit=limit)
        return self._local("_pilot_list_endpoint", {"limit": limit})

    def pilot_session(self, session_id: str) -> dict:
        if self.host is not None:
            return self.host.pilot_session(session_id)
        return self._local("_pilot_detail_endpoint", session_id)

    def create_pilot_session(self, body: dict) -> dict:
        if self.host is not None:
            return self.host.create_pilot_session(body)
        return self._local("_pilot_create_endpoint", body)

    def pilot_action(self, session_id: str, body: dict) -> dict:
        if self.host is not None:
            return self.host.pilot_action(session_id, body)
        return self._local("_pilot_action_endpoint", session_id, body)

    def pilot_audit(self, session_id: str) -> dict:
        if self.host is not None:
            return self.host.pilot_audit(session_id)
        return self._local("_pilot_audit_endpoint", session_id)

    def design_reviews(self, limit: int = 30) -> dict:
        if self.host is not None:
            return self.host.design_reviews(limit=limit)
        return self._local("_design_reviews_list_endpoint", {"limit": limit})

    def design_review(self, session_id: str) -> dict:
        if self.host is not None:
            return self.host.design_review(session_id)
        return self._local("_design_reviews_detail_endpoint", session_id)

    def create_design_review(self, body: dict) -> dict:
        if self.host is not None:
            return self.host.create_design_review(body)
        return self._local("_design_reviews_create_endpoint", body)

    def design_review_action(self, session_id: str, body: dict) -> dict:
        if self.host is not None:
            return self.host.design_review_action(session_id, body)
        return self._local("_design_reviews_action_endpoint", session_id, body)

    def fleet_sessions(self, limit: int = 50) -> dict:
        if self.host is not None:
            return self.host.fleet_sessions(limit=limit)
        return self._local("_fleet_list_endpoint", {"limit": limit})

    def fleet_session(self, session_id: str) -> dict:
        if self.host is not None:
            return self.host.fleet_session(session_id)
        return self._local("_fleet_detail_endpoint", session_id)

    def create_fleet_session(self, body: dict) -> dict:
        if self.host is not None:
            return self.host.create_fleet_session(body)
        return self._local("_fleet_create_endpoint", body)

    def fleet_action(self, session_id: str, body: dict) -> dict:
        if self.host is not None:
            return self.host.fleet_action(session_id, body)
        return self._local("_fleet_action_endpoint", session_id, body)


# -- formatting helpers ----------------------------------------------------


def _text(value: Any) -> str:
    return str(value or "").strip()


def _when(value: Any) -> str:
    raw = _text(value)
    if not raw:
        return ""
    return raw[:19].replace("T", " ")


def _status_style(value: Any) -> str:
    low = _text(value).lower()
    if low in ("approved", "executed", "dry_run", "done", "completed", "passed", "pass", "ready"):
        return M_BRIGHT
    if low in ("requested", "countdown", "paused", "pending", "running", "applied"):
        return M_WARN
    if low in ("denied", "stopped", "failed", "error", "blocked", "cancelled"):
        return M_ERROR
    if low in ("open", "idle", "proposed"):
        return M_BLUE
    return M_MUTED


def _format_attribution(title: str, items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return []
    lines = [f"{title} ({len(items)})"]
    for item in items:
        if not isinstance(item, dict):
            lines.append(f"  - {item}")
            continue
        bits = []
        if item.get("speaker"):
            bits.append(_text(item.get("speaker")))
        if item.get("owner"):
            bits.append(f"owner: {_text(item.get('owner'))}")
        if item.get("due"):
            bits.append(f"due: {_text(item.get('due'))}")
        if item.get("status"):
            bits.append(f"status: {_text(item.get('status'))}")
        if item.get("life_commitment_id"):
            bits.append(f"Life: {_text(item.get('life_commitment_id'))}")
        suffix = f"  [{'; '.join(bits)}]" if bits else ""
        lines.append(f"  - {_text(item.get('text')) or '(empty)'}{suffix}")
    return lines


def format_meeting_detail(payload: dict) -> tuple[str, Text]:
    meeting = payload.get("meeting") if isinstance(payload.get("meeting"), dict) else {}
    title = _text(meeting.get("title")) or "Untitled meeting"
    markdown = _text(payload.get("markdown"))
    out = Text()
    out.append(title + "\n", style=f"bold {M_BRIGHT}")
    meta = [
        _text(meeting.get("source")) or "transcript",
        _when(meeting.get("started_at") or meeting.get("created_at")),
    ]
    participants = meeting.get("participants") or []
    if participants:
        meta.append(", ".join(str(p) for p in participants))
    out.append(" · ".join(part for part in meta if part) + "\n", style=M_DIM)
    tags = meeting.get("tags") or []
    if tags:
        out.append(" ".join(f"#{tag}" for tag in tags) + "\n", style=M_PURPLE)
    links = meeting.get("linked") if isinstance(meeting.get("linked"), dict) else {}
    linked_ids = links.get("life_commitment_ids") or []
    if linked_ids or links.get("life_goal_id"):
        out.append(
            f"Life linked: {len(linked_ids)} commitment(s)"
            + (" + follow-up goal" if links.get("life_goal_id") else "")
            + "\n",
            style=M_CYAN,
        )
    out.append("\n")
    if markdown:
        out.append(markdown, style=M_TEXT)
    else:
        summary = _text(meeting.get("summary"))
        if summary:
            out.append("Summary\n" + summary + "\n\n", style=M_TEXT)
        for field, label in (
            ("decisions", "Decisions"),
            ("action_items", "Action items"),
            ("follow_ups", "Follow-ups"),
            ("risks", "Risks"),
            ("quotes", "Quotes"),
        ):
            lines = _format_attribution(label, meeting.get(field))
            if lines:
                out.append("\n".join(lines) + "\n\n", style=M_TEXT)
    header = (
        f"{title} · {len(meeting.get('action_items') or [])} action(s) · "
        f"{len(meeting.get('decisions') or [])} decision(s)"
    )
    return header, out


def format_pilot_detail(payload: dict) -> tuple[str, Text]:
    session = payload.get("session") if isinstance(payload.get("session"), dict) else payload
    title = _text(session.get("title")) or "Untitled plan"
    status = _text(session.get("status")) or "unknown"
    out = Text()
    out.append(title + "\n", style=f"bold {M_BRIGHT}")
    chips = [
        status,
        "DRY-RUN" if session.get("dry_run") else "LIVE",
        f"driver: {_text(session.get('driver')) or 'none'}",
    ]
    if session.get("paused"):
        chips.append("PAUSED")
    if session.get("stopped"):
        chips.append("STOPPED")
    if session.get("expires_at"):
        chips.append(f"expires {_when(session.get('expires_at'))}")
    out.append(" · ".join(chips) + "\n", style=_status_style(status))
    out.append(f"id: {_text(session.get('id'))}\n", style=M_MUTED)
    if session.get("goal"):
        out.append(f"goal: {_text(session.get('goal'))}\n", style=M_TEXT)
    if session.get("halted_reason"):
        out.append(f"halted: {_text(session.get('halted_reason'))}\n", style=M_ERROR)
    counts = session.get("counts") if isinstance(session.get("counts"), dict) else {}
    if counts:
        out.append(
            "actions {actions} · awaiting {awaiting_approval} · executed {executed} "
            "· dry-run {dry_run} · cancelled {cancelled}\n".format(
                actions=counts.get("actions", 0),
                awaiting_approval=counts.get("awaiting_approval", 0),
                executed=counts.get("executed", 0),
                dry_run=counts.get("dry_run", 0),
                cancelled=counts.get("cancelled", 0),
            ),
            style=M_DIM,
        )
    approvals = session.get("approvals") or []
    out.append(f"\nApprovals ({len(approvals)})\n", style=f"bold {M_BLUE}")
    if not approvals:
        out.append("  No approval requests yet.\n", style=M_MUTED)
    now = time.time()
    for approval in approvals:
        if not isinstance(approval, dict):
            continue
        status_value = _text(approval.get("status")) or "?"
        line = (
            f"  [{_text(approval.get('id'))}] {status_value} · "
            f"{_text(approval.get('scope')) or 'plan'} · "
            f"actions: {', '.join(approval.get('action_ids') or []) or '-'}"
        )
        out.append(line, style=_status_style(status_value))
        if status_value == "countdown":
            try:
                remaining = max(
                    0.0,
                    float(approval.get("execute_after") or 0) - now,
                )
            except (TypeError, ValueError):
                remaining = 0.0
            out.append(f" · cancel window {remaining:.1f}s", style=M_WARN)
        out.append("\n")
        if approval.get("notes"):
            out.append(f"    notes: {_text(approval.get('notes'))}\n", style=M_DIM)
    actions = session.get("actions") or []
    out.append(f"\nActions ({len(actions)})\n", style=f"bold {M_BLUE}")
    if not actions:
        out.append("  No actions in this plan.\n", style=M_MUTED)
    for action in actions:
        if not isinstance(action, dict):
            continue
        approval = action.get("approval") if isinstance(action.get("approval"), dict) else {}
        execution = action.get("execution") if isinstance(action.get("execution"), dict) else {}
        approval_status = _text(approval.get("status")) or "?"
        execution_status = _text(execution.get("status")) or "?"
        out.append(
            f"  {_text(action.get('id'))} · {_text(action.get('kind'))} · "
            f"risk={_text(action.get('risk')) or 'unknown'}",
            style=M_TEXT,
        )
        if action.get("requires_countdown"):
            out.append(" · 3s cancel", style=M_WARN)
        out.append(" · approval: ", style=M_MUTED)
        out.append(approval_status, style=_status_style(approval_status))
        out.append(" · execution: ", style=M_MUTED)
        out.append(execution_status, style=_status_style(execution_status))
        out.append("\n")
        if action.get("description"):
            out.append(f"    {_text(action.get('description'))}\n", style=M_DIM)
        if execution.get("undo_available"):
            out.append("    undo available\n", style=M_DIM)
    header = f"{title} · {status} · {'dry-run' if session.get('dry_run') else 'live'}"
    return header, out


def format_pilot_audit(payload: dict) -> str:
    events = payload.get("events") or []
    if not events:
        return "No audit events yet."
    lines = []
    for event in events:
        if not isinstance(event, dict):
            continue
        stamp = _when(event.get("ts") or event.get("at"))
        actor = _text(event.get("actor")) or "system"
        detail = event.get("detail")
        detail_text = ""
        if isinstance(detail, dict) and detail:
            try:
                detail_text = " " + json.dumps(detail, ensure_ascii=False)
            except (TypeError, ValueError):
                detail_text = " " + str(detail)
        lines.append(
            f"{stamp}  {_text(event.get('event')) or '?'}  {actor}{detail_text}"
        )
    return "\n".join(lines)


def format_design_detail(payload: dict) -> tuple[str, Text]:
    session = payload.get("session") if isinstance(payload.get("session"), dict) else {}
    decision = payload.get("decision") if isinstance(payload.get("decision"), dict) else None
    title = _text(session.get("title")) or "Untitled review"
    status = _text(session.get("status")) or "open"
    out = Text()
    out.append(title + "\n", style=f"bold {M_BRIGHT}")
    out.append(
        f"{status} · id: {_text(session.get('id'))} · "
        f"updated {_when(session.get('updated_at'))}\n",
        style=_status_style(status),
    )
    if session.get("brief"):
        out.append(f"brief: {_text(session.get('brief'))}\n", style=M_TEXT)
    if session.get("context"):
        out.append(f"context: {_text(session.get('context'))}\n", style=M_DIM)
    if status == "approved":
        selected = (
            _text((decision or {}).get("selected", {}).get("name"))
            if isinstance((decision or {}).get("selected"), dict)
            else ""
        ) or _text(session.get("selected_variant"))
        out.append(
            f"\nApproved: {selected} · by {_text((decision or {}).get('approved_by')) or 'user'}"
            f" at {_when((decision or {}).get('approved_at'))}\n",
            style=M_BRIGHT,
        )
        if (decision or {}).get("notes"):
            out.append(f"notes: {_text(decision.get('notes'))}\n", style=M_DIM)
    comments = session.get("comments") or []
    comments_by_variant: dict[str, list[dict]] = {}
    for comment in comments:
        if isinstance(comment, dict):
            comments_by_variant.setdefault(
                _text(comment.get("variant_id")), []
            ).append(comment)
    variants = session.get("variants") or []
    out.append(f"\nVariants ({len(variants)})\n", style=f"bold {M_BLUE}")
    if not variants:
        out.append("  No variants.\n", style=M_MUTED)
    selected_id = _text(session.get("selected_variant"))
    for variant in variants:
        if not isinstance(variant, dict):
            continue
        variant_id = _text(variant.get("id"))
        marker = " [selected]" if variant_id and variant_id == selected_id else ""
        out.append(
            f"  {_text(variant.get('name')) or 'Variant'}{marker} · "
            f"{variant_id} · rev {variant.get('revision', 1)}\n",
            style=M_BRIGHT if marker else M_TEXT,
        )
        if variant.get("description"):
            out.append(f"    {_text(variant.get('description'))}\n", style=M_DIM)
        if variant.get("notes"):
            out.append(f"    notes: {_text(variant.get('notes'))}\n", style=M_DIM)
        out.append(
            f"    html: {len(_text(variant.get('html'))):,} chars\n", style=M_MUTED
        )
        for comment in comments_by_variant.get(variant_id, []):
            out.append(
                f"    - {_text(comment.get('author')) or 'user'}: "
                f"{_text(comment.get('text'))}\n",
                style=M_TEXT,
            )
    header = f"{title} · {status} · {len(variants)} variant(s)"
    return header, out


def format_fleet_detail(payload: dict) -> tuple[str, Text]:
    session = payload.get("session") if isinstance(payload.get("session"), dict) else {}
    title = _text(session.get("title")) or "Untitled session"
    approval = session.get("approval") if isinstance(session.get("approval"), dict) else {}
    approval_status = _text(approval.get("status")) or "pending"
    out = Text()
    out.append(title + "\n", style=f"bold {M_BRIGHT}")
    out.append(
        f"{_text(session.get('status')) or '?'} · approval: "
        f"{approval_status} · agent: {_text(session.get('agent')) or 'opencode'} · "
        f"id: {_text(session.get('id'))}\n",
        style=_status_style(approval_status),
    )
    if session.get("base_commit") or session.get("worktree"):
        out.append(
            f"base: {_text(session.get('base_commit'))[:12]} · "
            f"worktree: {_text(session.get('worktree')) or '-'}\n",
            style=M_DIM,
        )
    card_md = _text(payload.get("card_md"))
    out.append("\n")
    if card_md:
        out.append(card_md, style=M_TEXT)
    else:
        review = session.get("review") if isinstance(session.get("review"), dict) else {}
        card = review.get("card") if isinstance(review.get("card"), dict) else {}
        files = card.get("changed_files") or []
        out.append(f"changed files ({len(files)})\n", style=f"bold {M_BLUE}")
        for path in files[:80]:
            out.append(f"  {path}\n", style=M_TEXT)
        tests = review.get("tests") if isinstance(review.get("tests"), dict) else card.get("tests")
        if isinstance(tests, dict):
            out.append(
                f"\ntests: {'pass' if tests.get('passed') else 'fail/none'}"
                f" · exit {tests.get('exit_code', '-')}\n",
                style=_status_style("pass" if tests.get("passed") else "fail"),
            )
        if card.get("diff_stat"):
            out.append(f"\n{_text(card.get('diff_stat'))}\n", style=M_DIM)
        out.append("\nNo review card captured yet.\n", style=M_MUTED)
    header = f"{title} · approval: {approval_status}"
    return header, out


# -- panes -----------------------------------------------------------------


class MeetingsPane(Vertical):
    def compose(self) -> ComposeResult:
        with Horizontal(id="meetings-controls", classes="wf-controls"):
            yield Button("Refresh", id="meetings-refresh")
            yield Button("New note", id="meetings-new", variant="primary")
            yield Button("Apply to Life", id="meetings-life")
            yield Button("Export .ics", id="meetings-ics")
        with Horizontal(id="meetings-body", classes="wf-body"):
            with Vertical(id="meetings-list-col", classes="wf-list-col"):
                yield Input(
                    placeholder="Search notes, decisions, actions...",
                    id="meeting-search",
                )
                yield OptionList(id="meetings-list")
            with Vertical(id="meetings-detail-col", classes="wf-detail-col"):
                yield Static("Select a meeting.", id="meetings-title", markup=False)
                yield RichLog(
                    id="meetings-detail", wrap=True, markup=True, highlight=False
                )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        actions = {
            "meetings-refresh": lambda: self.app.refresh_meetings(
                self.query_one("#meeting-search", Input).value
            ),
            "meetings-new": self.app.prompt_new_meeting,
            "meetings-life": lambda: self.app.prompt_apply_meeting_to_life(False),
            "meetings-ics": self.app.export_selected_meeting_calendar,
        }
        fn = actions.get(event.button.id or "")
        if fn is not None:
            fn()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "meeting-search":
            self.app.refresh_meetings(event.value)

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        option_id = event.option.id or ""
        if option_id.startswith("meeting:"):
            self.app.open_meeting(option_id[len("meeting:"):])

    def set_meetings(
        self, rows: list[tuple[str, str]], selected: str = ""
    ) -> None:
        try:
            option_list = self.query_one("#meetings-list", OptionList)
            option_list.clear_options()
            for meeting_id, label in rows:
                option_list.add_option(
                    Option(label, id=f"meeting:{meeting_id}")
                )
            if selected:
                for index, (meeting_id, _label) in enumerate(rows):
                    if meeting_id == selected:
                        option_list.highlighted = index
                        break
            self.set_actions_enabled(bool(selected), False)
        except Exception as exc:
            note_swallowed(exc)

    def set_detail(self, title: str, content: Any) -> None:
        try:
            self.query_one("#meetings-title", Static).update(title)
            log = self.query_one("#meetings-detail", RichLog)
            log.clear()
            if isinstance(content, Text):
                log.write(content)
            elif content:
                log.write(Text(str(content)))
        except Exception as exc:
            note_swallowed(exc)

    def set_actions_enabled(self, selected: bool, can_life: bool) -> None:
        try:
            self.query_one("#meetings-life", Button).disabled = not (
                selected and can_life
            )
            self.query_one("#meetings-ics", Button).disabled = not selected
        except Exception as exc:
            note_swallowed(exc)


class PilotPane(Vertical):
    def compose(self) -> ComposeResult:
        with Horizontal(id="pilot-controls-1", classes="wf-controls"):
            yield Button("Refresh", id="pilot-refresh")
            yield Button("New plan", id="pilot-new", variant="primary")
            yield Button("Pause", id="pilot-pause")
            yield Button("Stop", id="pilot-stop", variant="error")
            yield Button("Preview", id="pilot-preview")
            yield Button("Run", id="pilot-run", variant="primary")
            yield Button("Undo", id="pilot-undo")
            yield Button("Audit", id="pilot-audit")
        with Horizontal(id="pilot-controls-2", classes="wf-controls"):
            yield Button("Approve...", id="pilot-approve", variant="success")
            yield Button("Deny...", id="pilot-deny", variant="error")
            yield Button("Cancel...", id="pilot-cancel", variant="warning")
            yield Button("Request...", id="pilot-request")
        with Horizontal(id="pilot-body", classes="wf-body"):
            with Vertical(id="pilot-list-col", classes="wf-list-col"):
                yield OptionList(id="pilot-list")
            with Vertical(id="pilot-detail-col", classes="wf-detail-col"):
                yield Static("Select a Pilot session.", id="pilot-title", markup=False)
                yield RichLog(
                    id="pilot-detail", wrap=True, markup=True, highlight=False
                )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        actions = {
            "pilot-refresh": self.app.refresh_pilot_sessions,
            "pilot-new": self.app.prompt_new_pilot_plan,
            "pilot-pause": self.app.toggle_pilot_pause,
            "pilot-stop": self.app.prompt_stop_pilot_session,
            "pilot-preview": self.app.pilot_preview,
            "pilot-run": self.app.prompt_pilot_run,
            "pilot-undo": self.app.pilot_undo,
            "pilot-audit": self.app.show_pilot_audit,
            "pilot-approve": self.app.prompt_pilot_approve,
            "pilot-deny": self.app.prompt_pilot_deny,
            "pilot-cancel": self.app.prompt_pilot_cancel,
            "pilot-request": self.app.prompt_pilot_request,
        }
        fn = actions.get(event.button.id or "")
        if fn is not None:
            fn()

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        option_id = event.option.id or ""
        if option_id.startswith("pilot:"):
            self.app.open_pilot_session(option_id[len("pilot:"):])

    def set_sessions(
        self, rows: list[tuple[str, str]], selected: str = ""
    ) -> None:
        try:
            option_list = self.query_one("#pilot-list", OptionList)
            option_list.clear_options()
            for session_id, label in rows:
                option_list.add_option(Option(label, id=f"pilot:{session_id}"))
            if selected:
                for index, (session_id, _label) in enumerate(rows):
                    if session_id == selected:
                        option_list.highlighted = index
                        break
            if not selected:
                self.set_detail("No Pilot sessions.", "Create a dry-run plan to start.")
                self.set_controls({})
        except Exception as exc:
            note_swallowed(exc)

    def set_detail(self, title: str, content: Any) -> None:
        try:
            self.query_one("#pilot-title", Static).update(title)
            log = self.query_one("#pilot-detail", RichLog)
            log.clear()
            if isinstance(content, Text):
                log.write(content)
            elif content:
                log.write(Text(str(content)))
        except Exception as exc:
            note_swallowed(exc)

    def set_controls(self, session: dict) -> None:
        try:
            has_detail = bool(session)
            stopped = bool(session.get("stopped"))
            paused = bool(session.get("paused"))
            self.query_one("#pilot-pause", Button).disabled = not has_detail or stopped
            self.query_one("#pilot-pause", Button).label = "Resume" if paused else "Pause"
            self.query_one("#pilot-stop", Button).disabled = not has_detail or stopped
            self.query_one("#pilot-preview", Button).disabled = not has_detail
            self.query_one("#pilot-run", Button).disabled = (
                not has_detail or stopped or paused
            )
            self.query_one("#pilot-undo", Button).disabled = not has_detail
            self.query_one("#pilot-audit", Button).disabled = not has_detail
            for button_id in (
                "pilot-approve",
                "pilot-deny",
                "pilot-cancel",
                "pilot-request",
            ):
                self.query_one(f"#{button_id}", Button).disabled = not has_detail
        except Exception as exc:
            note_swallowed(exc)


class ReviewsPane(Vertical):
    def compose(self) -> ComposeResult:
        with TabbedContent(initial="reviews-design-tab", id="reviews-tabs"):
            with TabPane("Design Review", id="reviews-design-tab"):
                with Horizontal(id="design-controls", classes="wf-controls"):
                    yield Button("Refresh", id="design-refresh")
                    yield Button("New review", id="design-new", variant="primary")
                    yield Button("Approve...", id="design-approve", variant="success")
                    yield Button("Comment...", id="design-comment")
                    yield Button("View HTML...", id="design-html")
                with Horizontal(id="design-body", classes="wf-body"):
                    with Vertical(id="design-list-col", classes="wf-list-col"):
                        yield OptionList(id="design-list")
                    with Vertical(id="design-detail-col", classes="wf-detail-col"):
                        yield Static(
                            "Select a design review.",
                            id="design-title",
                            markup=False,
                        )
                        yield RichLog(
                            id="design-detail",
                            wrap=True,
                            markup=True,
                            highlight=False,
                        )
            with TabPane("Coding Fleet", id="reviews-fleet-tab"):
                with Horizontal(id="fleet-controls", classes="wf-controls"):
                    yield Button("Refresh", id="fleet-refresh")
                    yield Button("New session", id="fleet-new", variant="primary")
                    yield Button("Capture card", id="fleet-card")
                    yield Button("Approve", id="fleet-approve", variant="success")
                    yield Button("Deny", id="fleet-deny", variant="error")
                    yield Button("Apply", id="fleet-apply", variant="warning")
                    yield Button("Stop", id="fleet-stop", variant="error")
                    yield Button("Cleanup", id="fleet-cleanup", variant="error")
                with Horizontal(id="fleet-body", classes="wf-body"):
                    with Vertical(id="fleet-list-col", classes="wf-list-col"):
                        yield OptionList(id="fleet-list")
                    with Vertical(id="fleet-detail-col", classes="wf-detail-col"):
                        yield Static(
                            "Select a fleet session.",
                            id="fleet-title",
                            markup=False,
                        )
                        yield RichLog(
                            id="fleet-detail",
                            wrap=True,
                            markup=True,
                            highlight=False,
                        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        actions = {
            "design-refresh": self.app.refresh_design_reviews,
            "design-new": self.app.prompt_new_design_review,
            "design-approve": self.app.prompt_design_approve,
            "design-comment": self.app.prompt_design_comment,
            "design-html": self.app.prompt_design_html,
            "fleet-refresh": self.app.refresh_fleet_sessions,
            "fleet-new": self.app.prompt_new_fleet_session,
            "fleet-card": self.app.prompt_fleet_capture_card,
            "fleet-approve": self.app.fleet_approve,
            "fleet-deny": self.app.fleet_deny,
            "fleet-apply": self.app.prompt_fleet_apply,
            "fleet-stop": self.app.prompt_fleet_stop,
            "fleet-cleanup": self.app.prompt_fleet_cleanup,
        }
        fn = actions.get(event.button.id or "")
        if fn is not None:
            fn()

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        option_id = event.option.id or ""
        if option_id.startswith("design:"):
            self.app.open_design_review(option_id[len("design:"):])
        elif option_id.startswith("fleet:"):
            self.app.open_fleet_session(option_id[len("fleet:"):])

    def show_mode(self, mode: str) -> None:
        try:
            tabs = self.query_one("#reviews-tabs", TabbedContent)
            fleet = mode == "fleet"
            tabs.active = "reviews-fleet-tab" if fleet else "reviews-design-tab"
            target = "#fleet-refresh" if fleet else "#design-refresh"
            self.query_one(target, Button).focus()
        except Exception as exc:
            note_swallowed(exc)

    def active_mode(self) -> str:
        try:
            tabs = self.query_one("#reviews-tabs", TabbedContent)
            return "fleet" if tabs.active == "reviews-fleet-tab" else "design"
        except Exception:
            return "design"

    def set_design_sessions(
        self, rows: list[tuple[str, str]], selected: str = ""
    ) -> None:
        try:
            option_list = self.query_one("#design-list", OptionList)
            option_list.clear_options()
            for session_id, label in rows:
                option_list.add_option(
                    Option(label, id=f"design:{session_id}")
                )
            if selected:
                for index, (session_id, _label) in enumerate(rows):
                    if session_id == selected:
                        option_list.highlighted = index
                        break
            if not selected:
                self.set_design_detail(
                    "No design reviews.", "Create a review from 2-6 HTML variants."
                )
                self.set_design_controls({})
        except Exception as exc:
            note_swallowed(exc)

    def set_design_detail(self, title: str, content: Any) -> None:
        try:
            self.query_one("#design-title", Static).update(title)
            log = self.query_one("#design-detail", RichLog)
            log.clear()
            if isinstance(content, Text):
                log.write(content)
            elif content:
                log.write(Text(str(content)))
        except Exception as exc:
            note_swallowed(exc)

    def set_design_controls(self, session: dict) -> None:
        try:
            has_detail = bool(session)
            open_session = has_detail and _text(session.get("status")) == "open"
            self.query_one("#design-approve", Button).disabled = not open_session
            self.query_one("#design-comment", Button).disabled = not open_session
            self.query_one("#design-html", Button).disabled = not has_detail
        except Exception as exc:
            note_swallowed(exc)

    def set_fleet_sessions(
        self, rows: list[tuple[str, str]], selected: str = ""
    ) -> None:
        try:
            option_list = self.query_one("#fleet-list", OptionList)
            option_list.clear_options()
            for session_id, label in rows:
                option_list.add_option(Option(label, id=f"fleet:{session_id}"))
            if selected:
                for index, (session_id, _label) in enumerate(rows):
                    if session_id == selected:
                        option_list.highlighted = index
                        break
            if not selected:
                self.set_fleet_detail(
                    "No coding-fleet sessions.",
                    "Create a session to get an isolated git worktree review card.",
                )
                self.set_fleet_controls({})
        except Exception as exc:
            note_swallowed(exc)

    def set_fleet_detail(self, title: str, content: Any) -> None:
        try:
            self.query_one("#fleet-title", Static).update(title)
            log = self.query_one("#fleet-detail", RichLog)
            log.clear()
            if isinstance(content, Text):
                log.write(content)
            elif content:
                log.write(Text(str(content)))
        except Exception as exc:
            note_swallowed(exc)

    def set_fleet_controls(self, session: dict) -> None:
        try:
            has_detail = bool(session)
            stopped = _text(session.get("status")) == "stopped"
            approval = (
                session.get("approval")
                if isinstance(session.get("approval"), dict)
                else {}
            )
            approval_status = _text(approval.get("status")) or "pending"
            approved = approval_status == "approved"
            for button_id in (
                "fleet-card",
                "fleet-approve",
                "fleet-deny",
                "fleet-stop",
                "fleet-cleanup",
            ):
                self.query_one(f"#{button_id}", Button).disabled = (
                    not has_detail or (stopped and button_id != "fleet-cleanup")
                )
            self.query_one("#fleet-apply", Button).disabled = not (
                has_detail and approved and not stopped
            )
        except Exception as exc:
            note_swallowed(exc)


# -- generic modal form ----------------------------------------------------


class WorkflowFormScreen(ModalScreen[Optional[dict]]):
    """Compact modal form for creating meetings, Pilot plans and reviews."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(
        self,
        title: str,
        fields: list[dict],
        submit_label: str = "Save",
        hint: str = "",
    ):
        super().__init__()
        self.title_text = title
        self.fields = fields
        self.submit_label = submit_label
        self.hint_text = hint

    def compose(self) -> ComposeResult:
        with Vertical(id="wf-form-dialog"):
            yield Static(self.title_text, id="wf-form-title", markup=False)
            if self.hint_text:
                yield Static(self.hint_text, id="wf-form-hint", markup=False)
            with VerticalScroll(id="wf-form-scroll"):
                for field in self.fields:
                    name = str(field.get("name") or "")
                    kind = str(field.get("kind") or "input")
                    label = str(field.get("label") or "")
                    if kind == "checkbox":
                        yield Checkbox(
                            label,
                            value=bool(field.get("default")),
                            id=f"wf-{name}",
                        )
                        continue
                    yield Static(label, classes="wf-field-label", markup=False)
                    if kind == "textarea":
                        yield TextArea(
                            str(field.get("default") or ""),
                            id=f"wf-{name}",
                            placeholder=str(field.get("placeholder") or ""),
                        )
                    else:
                        yield Input(
                            placeholder=str(field.get("placeholder") or ""),
                            value=str(field.get("default") or ""),
                            id=f"wf-{name}",
                        )
            with Horizontal(id="wf-form-actions"):
                yield Button("Cancel", id="wf-cancel")
                yield Button(self.submit_label, id="wf-submit", variant="primary")

    def on_mount(self) -> None:
        for field in self.fields:
            if str(field.get("kind") or "input") == "checkbox":
                continue
            try:
                self.query_one(f"#wf-{field.get('name')}").focus()
                break
            except Exception:
                continue

    def collect(self) -> dict:
        result: dict[str, Any] = {}
        for field in self.fields:
            name = str(field.get("name") or "")
            try:
                widget = self.query_one(f"#wf-{name}")
            except Exception:
                result[name] = ""
                continue
            if isinstance(widget, TextArea):
                result[name] = widget.text
            elif isinstance(widget, Checkbox):
                result[name] = bool(widget.value)
            elif isinstance(widget, Input):
                result[name] = widget.value
            else:
                result[name] = getattr(widget, "value", "")
        return result

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "wf-submit":
            self.dismiss(self.collect())
        elif event.button.id == "wf-cancel":
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


# -- workflow mixin --------------------------------------------------------


class WorkflowTuiMixin:
    def _workflow_api(self) -> WorkflowApi:
        return WorkflowApi(host=self.host, server=self.dna_waker)

    def _workflow_notice(self, message: str, error: bool = False) -> None:
        color = M_ERROR if error else M_BRIGHT
        self.write_activity(f"[{color}]{escape(message)}[/]")
        try:
            self.notify(message, severity="error" if error else "information")
        except Exception as exc:
            note_swallowed(exc)

    def _show_workflow_viewer(self, title: str, text: str) -> None:
        try:
            self.push_screen(TextViewerScreen(title, text))
        except Exception as exc:
            note_swallowed(exc)

    # -- Meetings ------------------------------------------------------

    def refresh_meetings(self, query: str = "") -> None:
        try:
            pane = self.query_one(MeetingsPane)
        except Exception:
            return
        pane.set_detail("Meetings", Text("Loading meetings...", style=M_DIM))
        self._meetings_list_worker(query)

    @work(thread=True, group="wf-meetings")
    def _meetings_list_worker(self, query: str) -> None:
        try:
            payload = self._workflow_api().meetings(query=query)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._meetings_list_ready, payload, error, query)
        except RuntimeError:
            pass

    def _meetings_list_ready(
        self, payload: dict, error: str, query: str
    ) -> None:
        if error:
            self._workflow_notice(f"Meetings: {error}", error=True)
            return
        rows = [row for row in (payload.get("meetings") or []) if isinstance(row, dict)]
        self.meetings_rows = rows
        ids = [_text(row.get("id")) for row in rows]
        selected = self.meeting_id if self.meeting_id in ids else (ids[0] if ids else "")
        try:
            pane = self.query_one(MeetingsPane)
        except Exception:
            return
        options = []
        for row in rows:
            meeting_id = _text(row.get("id"))
            title = _text(row.get("title")) or "Untitled meeting"
            meta = " · ".join(
                part
                for part in (
                    _when(row.get("created_at")),
                    f"decisions {row.get('decisions', 0)}",
                    f"open actions {row.get('open_actions', 0)}",
                )
                if part
            )
            snippet = _text(row.get("snippet") or row.get("summary"))[:60]
            label = f"[bold]{escape(title[:38])}[/]  [dim]{escape(meta)}[/]"
            if snippet:
                label += f"\n  [dim]{escape(snippet)}[/]"
            options.append((meeting_id, label))
        pane.set_meetings(options, selected)
        if selected:
            self.open_meeting(selected)
        else:
            self.meeting_id = ""
            self.meeting_detail = None
            pane.set_detail(
                "Meetings",
                "No meetings yet. Use New note or /meetings new to import a transcript.",
            )
            pane.set_actions_enabled(False, False)
        if query:
            self.write_activity(f"[{M_DIM}]Meeting search:[/] {escape(query)}")

    def open_meeting(self, meeting_id: str) -> None:
        if not meeting_id:
            return
        self.meeting_id = meeting_id
        self._meeting_detail_worker(meeting_id)

    @work(thread=True, group="wf-meeting-detail")
    def _meeting_detail_worker(self, meeting_id: str) -> None:
        try:
            payload = self._workflow_api().meeting(meeting_id)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._meeting_detail_ready, payload, error)
        except RuntimeError:
            pass

    def _meeting_detail_ready(self, payload: dict, error: str) -> None:
        if error:
            self._workflow_notice(f"Meeting: {error}", error=True)
            return
        try:
            pane = self.query_one(MeetingsPane)
        except Exception:
            return
        meeting = payload.get("meeting") if isinstance(payload.get("meeting"), dict) else {}
        self.meeting_detail = meeting
        header, content = format_meeting_detail(payload)
        pane.set_detail(header, content)
        pane.set_actions_enabled(
            bool(meeting),
            bool(meeting.get("action_items")),
        )

    def prompt_new_meeting(self) -> None:
        fields = [
            {
                "name": "title",
                "label": "TITLE",
                "placeholder": "Weekly sync",
            },
            {
                "name": "attendees",
                "label": "ATTENDEES (comma separated)",
                "placeholder": "Alice, Bob",
            },
            {
                "name": "tags",
                "label": "TAGS (comma separated)",
                "placeholder": "planning, launch",
            },
            {
                "name": "transcript",
                "label": "TRANSCRIPT",
                "kind": "textarea",
                "placeholder": (
                    "[00:00] Alice: We decided to ship Friday.\n"
                    "[00:10] Bob: Action: update pricing by 2026-12-24."
                ),
            },
        ]
        self.push_screen(
            WorkflowFormScreen(
                "New meeting note",
                fields,
                submit_label="Save meeting notes",
                hint="Paste or type a local transcript. Nothing is uploaded.",
            ),
            lambda payload: self._create_meeting_from_form(payload)
            if payload
            else None,
        )

    @staticmethod
    def _split_csv(value: Any) -> list[str]:
        return [part.strip() for part in str(value or "").split(",") if part.strip()]

    def _create_meeting_from_form(self, payload: dict) -> None:
        transcript = str(payload.get("transcript") or "").strip()
        if not transcript:
            self._workflow_notice("Meeting transcript is required.", error=True)
            return
        body = {
            "title": str(payload.get("title") or "").strip(),
            "attendees": self._split_csv(payload.get("attendees")),
            "tags": self._split_csv(payload.get("tags")),
            "transcript": transcript,
        }
        self._create_meeting_worker(body)

    @work(thread=True, group="wf-meeting-save")
    def _create_meeting_worker(self, body: dict) -> None:
        try:
            payload = self._workflow_api().create_meeting(body)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._meeting_created, payload, error)
        except RuntimeError:
            pass

    def _meeting_created(self, payload: dict, error: str) -> None:
        if error:
            self._workflow_notice(f"Meeting: {error}", error=True)
            return
        meeting = payload.get("meeting") if isinstance(payload.get("meeting"), dict) else {}
        self.meeting_id = _text(meeting.get("id"))
        self._workflow_notice("Meeting notes saved locally.")
        self.refresh_meetings("")

    def prompt_apply_meeting_to_life(self, create_goal: bool = False) -> None:
        if not self.meeting_id:
            self._workflow_notice("Select a meeting first.", error=True)
            return
        title = _text((self.meeting_detail or {}).get("title")) or self.meeting_id
        goal_line = " A follow-up goal will also be created." if create_goal else ""
        self.push_screen(
            ConfirmScreen(
                f"Apply open action items from '{title}' to GRID Life?{goal_line}",
            ),
            lambda ok: self.apply_meeting_to_life(create_goal) if ok else None,
        )

    def apply_meeting_to_life(self, create_goal: bool = False) -> None:
        if not self.meeting_id:
            self._workflow_notice("Select a meeting first.", error=True)
            return
        self._meeting_life_worker(self.meeting_id, bool(create_goal))

    @work(thread=True, group="wf-meeting-life")
    def _meeting_life_worker(self, meeting_id: str, create_goal: bool) -> None:
        try:
            payload = self._workflow_api().apply_meeting_to_life(
                meeting_id, goal=create_goal
            )
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._meeting_life_ready, payload, error)
        except RuntimeError:
            pass

    def _meeting_life_ready(self, payload: dict, error: str) -> None:
        if error:
            self._workflow_notice(f"Meeting to Life: {error}", error=True)
            return
        created = payload.get("commitments_created") or []
        skipped = int(payload.get("commitments_skipped") or 0)
        goal = payload.get("goal_created") or ""
        parts = [f"{len(created)} commitment(s) added"]
        if skipped:
            parts.append(f"{skipped} already linked")
        if goal:
            parts.append("follow-up goal added")
        self._workflow_notice("Life updated: " + ", ".join(parts) + ".")
        if self.meeting_id:
            self.open_meeting(self.meeting_id)

    def export_selected_meeting_calendar(self) -> None:
        if not self.meeting_id:
            self._workflow_notice("Select a meeting first.", error=True)
            return
        self._meeting_ics_worker(self.meeting_id)

    @work(thread=True, group="wf-meeting-ics")
    def _meeting_ics_worker(self, meeting_id: str) -> None:
        try:
            payload = self._workflow_api().export_meeting_calendar(meeting_id)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._meeting_ics_ready, payload, error)
        except RuntimeError:
            pass

    def _meeting_ics_ready(self, payload: dict, error: str) -> None:
        if error:
            self._workflow_notice(f"Meeting calendar: {error}", error=True)
            return
        events = payload.get("events", 0)
        path = _text(payload.get("path"))
        self._workflow_notice(
            f"Calendar exported ({events} event(s))"
            + (f": {path}" if path else ".")
        )

    # -- Pilot Mode ----------------------------------------------------

    def refresh_pilot_sessions(self, reopen: bool = True) -> None:
        self._pilot_list_worker(reopen)

    @work(thread=True, group="wf-pilot")
    def _pilot_list_worker(self, reopen: bool = True) -> None:
        try:
            payload = self._workflow_api().pilot_sessions()
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._pilot_list_ready, payload, error, reopen)
        except RuntimeError:
            pass

    def _pilot_list_ready(
        self, payload: dict, error: str, reopen: bool = True
    ) -> None:
        if error:
            self._workflow_notice(f"Pilot: {error}", error=True)
            return
        rows = [row for row in (payload.get("sessions") or []) if isinstance(row, dict)]
        self.pilot_rows = rows
        ids = [_text(row.get("id")) for row in rows]
        selected = self.pilot_id if self.pilot_id in ids else (ids[0] if ids else "")
        try:
            pane = self.query_one(PilotPane)
        except Exception:
            return
        options = []
        for row in rows:
            session_id = _text(row.get("id"))
            title = _text(row.get("title")) or "Untitled plan"
            status = _text(row.get("status")) or "?"
            mode = "dry-run" if row.get("dry_run") else "live"
            label = (
                f"[{_status_style(status)}]{escape(status)}[/] · "
                f"{escape(title[:30])}\n  [dim]{mode} · "
                f"{escape(_when(row.get('updated_at') or row.get('created_at')))}[/]"
            )
            options.append((session_id, label))
        pane.set_sessions(options, selected)
        if selected and (
            reopen or selected != self.pilot_id or not self.pilot_detail
        ):
            self.open_pilot_session(selected)
        else:
            self.pilot_id = selected

    def open_pilot_session(self, session_id: str, silent: bool = False) -> None:
        if not session_id:
            return
        self.pilot_id = session_id
        self._pilot_detail_worker(session_id, silent)

    @work(thread=True, group="wf-pilot-detail")
    def _pilot_detail_worker(self, session_id: str, silent: bool = False) -> None:
        try:
            payload = self._workflow_api().pilot_session(session_id)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(
                self._pilot_detail_ready, payload, error, silent
            )
        except RuntimeError:
            pass

    def _pilot_detail_ready(
        self, payload: dict, error: str, silent: bool = False
    ) -> None:
        if silent:
            self.pilot_polling = False
        if error:
            if not silent:
                self._workflow_notice(f"Pilot session: {error}", error=True)
            return
        session = payload.get("session") if isinstance(payload.get("session"), dict) else payload
        if not isinstance(session, dict) or not session:
            return
        incoming = _text(session.get("id"))
        if incoming and self.pilot_id and incoming != self.pilot_id:
            return
        self.pilot_detail = session
        if incoming:
            self.pilot_id = incoming
        try:
            pane = self.query_one(PilotPane)
        except Exception:
            return
        header, content = format_pilot_detail(session)
        pane.set_detail(header, content)
        pane.set_controls(session)

    def poll_pilot_detail(self) -> None:
        if self.pilot_polling or not self.pilot_id:
            return
        self.pilot_polling = True
        self._pilot_detail_worker(self.pilot_id, silent=True)

    def prompt_new_pilot_plan(self) -> None:
        fields = [
            {
                "name": "title",
                "label": "TITLE",
                "placeholder": "Review staging form",
            },
            {
                "name": "goal",
                "label": "GOAL",
                "placeholder": "Observe the browser window and fill the draft form",
            },
            {
                "name": "actions",
                "label": "ACTIONS JSON",
                "kind": "textarea",
                "default": DEFAULT_PILOT_ACTIONS,
            },
            {
                "name": "live",
                "label": "Live mode (local driver; every action still needs human approval)",
                "kind": "checkbox",
                "default": False,
            },
        ]
        self.push_screen(
            WorkflowFormScreen(
                "New Pilot plan",
                fields,
                submit_label="Create plan",
                hint=(
                    "Dry-run by default. Credential-like values and blocked apps are refused; "
                    "screenshots stay local with PII redaction."
                ),
            ),
            lambda payload: self._create_pilot_from_form(payload)
            if payload
            else None,
        )

    def _create_pilot_from_form(self, payload: dict) -> None:
        raw_actions = str(payload.get("actions") or "").strip()
        try:
            actions = json.loads(raw_actions)
        except (TypeError, ValueError) as exc:
            self._workflow_notice(f"Actions JSON is invalid: {exc}", error=True)
            return
        if not isinstance(actions, list) or not actions:
            self._workflow_notice(
                "Actions must be a non-empty JSON list.", error=True
            )
            return
        live = bool(payload.get("live"))
        body = {
            "title": str(payload.get("title") or "").strip() or "Pilot plan",
            "goal": str(payload.get("goal") or "").strip(),
            "actions": actions,
            "dry_run": not live,
            "driver": "local" if live else "none",
        }
        self._create_pilot_worker(body)

    @work(thread=True, group="wf-pilot-create")
    def _create_pilot_worker(self, body: dict) -> None:
        try:
            payload = self._workflow_api().create_pilot_session(body)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._pilot_created, payload, error)
        except RuntimeError:
            pass

    def _pilot_created(self, payload: dict, error: str) -> None:
        if error:
            self._workflow_notice(f"Pilot plan: {error}", error=True)
            return
        session = payload.get("session") if isinstance(payload.get("session"), dict) else {}
        self.pilot_id = _text(session.get("id"))
        self._workflow_notice(
            "Dry-run plan created. Nothing can touch the desktop until a human approves."
            if session.get("dry_run")
            else "Live plan created. Every action still needs human approval."
        )
        self.refresh_pilot_sessions()

    def _pilot_action(self, body: dict, label: str) -> None:
        if not self.pilot_id:
            self._workflow_notice("Select a Pilot session first.", error=True)
            return
        self._pilot_action_worker(self.pilot_id, body, label)

    @work(thread=True, group="wf-pilot-action")
    def _pilot_action_worker(
        self, session_id: str, body: dict, label: str
    ) -> None:
        try:
            payload = self._workflow_api().pilot_action(session_id, body)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(
                self._pilot_action_ready, label, payload, error
            )
        except RuntimeError:
            pass

    def _pilot_action_ready(
        self, label: str, payload: dict, error: str
    ) -> None:
        if error:
            self._workflow_notice(f"Pilot {label}: {error}", error=True)
            return
        message = _text(payload.get("message")) or _text(payload.get("status"))
        warnings = payload.get("warnings")
        if isinstance(warnings, list) and warnings:
            joined = " ".join(str(item) for item in warnings)
            message = f"{message} {joined}".strip()
        self._workflow_notice(message or f"Pilot {label} completed.")
        if self.pilot_id:
            self.open_pilot_session(self.pilot_id)
            self.refresh_pilot_sessions(reopen=False)

    def toggle_pilot_pause(self) -> None:
        detail = self.pilot_detail if isinstance(self.pilot_detail, dict) else {}
        if not detail:
            self._workflow_notice("Select a Pilot session first.", error=True)
            return
        if detail.get("stopped"):
            self._workflow_notice("Session is stopped.", error=True)
            return
        action = "resume" if detail.get("paused") else "pause"
        self._pilot_action({"action": action}, action)

    def pilot_preview(self) -> None:
        self._pilot_action({"action": "preview"}, "preview")

    def prompt_pilot_run(self) -> None:
        detail = self.pilot_detail if isinstance(self.pilot_detail, dict) else {}
        if not detail:
            self._workflow_notice("Select a Pilot session first.", error=True)
            return
        if not detail.get("dry_run"):
            self.push_screen(
                ConfirmScreen(
                    "Run approved actions in live mode?\n\n"
                    "Only actions with human approval are executed; sensitive actions "
                    "still wait for their cancel window.",
                    danger=True,
                ),
                lambda ok: self._pilot_action({"action": "run"}, "run")
                if ok
                else None,
            )
            return
        self._pilot_action({"action": "run"}, "run")

    def pilot_undo(self) -> None:
        self._pilot_action({"action": "undo"}, "undo")

    def prompt_stop_pilot_session(self) -> None:
        if not self.pilot_detail:
            self._workflow_notice("Select a Pilot session first.", error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "Emergency stop this Pilot session?\n\n"
                "Pending approvals and countdowns are cancelled.",
                danger=True,
            ),
            lambda ok: self._pilot_action({"action": "stop"}, "stop")
            if ok
            else None,
        )

    def show_pilot_audit(self) -> None:
        if not self.pilot_id:
            self._workflow_notice("Select a Pilot session first.", error=True)
            return
        self._pilot_audit_worker(self.pilot_id)

    @work(thread=True, group="wf-pilot-audit")
    def _pilot_audit_worker(self, session_id: str) -> None:
        try:
            payload = self._workflow_api().pilot_audit(session_id)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._pilot_audit_ready, payload, error)
        except RuntimeError:
            pass

    def _pilot_audit_ready(self, payload: dict, error: str) -> None:
        if error:
            self._workflow_notice(f"Pilot audit: {error}", error=True)
            return
        self._show_workflow_viewer(
            f"Pilot audit — {self.pilot_id}",
            format_pilot_audit(payload),
        )

    def _choose_pilot_item(
        self,
        title: str,
        choices: list[tuple[str, str, str]],
        callback,
        hint: str = "",
    ) -> None:
        if not choices:
            self._workflow_notice("Nothing to choose for that Pilot action.")
            return
        self.push_screen(
            GridPalette(choices, title=title, hint=hint or "↑↓ move · Enter select · Esc close"),
            callback,
        )

    def prompt_pilot_approve(self) -> None:
        detail = self.pilot_detail if isinstance(self.pilot_detail, dict) else {}
        approvals = [
            item
            for item in (detail.get("approvals") or [])
            if isinstance(item, dict) and _text(item.get("status")) == "requested"
        ]
        choices = [
            (
                _text(item.get("id")),
                f"Approve {_text(item.get('id'))} · {_text(item.get('scope')) or 'plan'} · "
                f"{', '.join(item.get('action_ids') or []) or '-'}",
                "pilot approve requested",
            )
            for item in approvals
        ]
        self._choose_pilot_item(
            "Approve Pilot request",
            choices,
            lambda approval_id: self._pilot_action(
                {
                    "action": "approve",
                    "approval_id": approval_id,
                    "approver": "user",
                    "notes": "",
                },
                "approve",
            )
            if approval_id
            else None,
        )

    def prompt_pilot_deny(self) -> None:
        detail = self.pilot_detail if isinstance(self.pilot_detail, dict) else {}
        approvals = [
            item
            for item in (detail.get("approvals") or [])
            if isinstance(item, dict) and _text(item.get("status")) == "requested"
        ]
        choices = [
            (
                _text(item.get("id")),
                f"Deny {_text(item.get('id'))} · {_text(item.get('scope')) or 'plan'} · "
                f"{', '.join(item.get('action_ids') or []) or '-'}",
                "pilot deny requested",
            )
            for item in approvals
        ]
        self._choose_pilot_item(
            "Deny Pilot request",
            choices,
            lambda approval_id: self._pilot_action(
                {
                    "action": "deny",
                    "approval_id": approval_id,
                    "approver": "user",
                    "notes": "",
                },
                "deny",
            )
            if approval_id
            else None,
        )

    def prompt_pilot_cancel(self) -> None:
        detail = self.pilot_detail if isinstance(self.pilot_detail, dict) else {}
        approvals = [
            item
            for item in (detail.get("approvals") or [])
            if isinstance(item, dict)
            and _text(item.get("status")) in ("requested", "approved", "countdown")
        ]
        choices = [
            (
                _text(item.get("id")),
                f"Cancel {_text(item.get('id'))} · {_text(item.get('status'))}",
                "pilot cancel approval countdown",
            )
            for item in approvals
        ]
        self._choose_pilot_item(
            "Cancel Pilot approval",
            choices,
            lambda approval_id: self._pilot_action(
                {
                    "action": "cancel",
                    "approval_id": approval_id,
                    "reason": "cancelled from TUI",
                },
                "cancel",
            )
            if approval_id
            else None,
        )

    def prompt_pilot_request(self) -> None:
        detail = self.pilot_detail if isinstance(self.pilot_detail, dict) else {}
        actions = detail.get("actions") or []
        choices = [
            (
                "__sequence__",
                "Request sequence approval (whole plan)",
                "pilot request sequence",
            )
        ]
        for action in actions:
            if not isinstance(action, dict):
                continue
            approval = action.get("approval") if isinstance(action.get("approval"), dict) else {}
            execution = action.get("execution") if isinstance(action.get("execution"), dict) else {}
            approval_status = _text(approval.get("status"))
            execution_status = _text(execution.get("status"))
            if approval_status in ("requested", "approved", "countdown"):
                continue
            if execution_status in ("executed", "dry_run", "undone"):
                continue
            choices.append(
                (
                    _text(action.get("id")),
                    f"Request {_text(action.get('id'))} · {_text(action.get('kind'))} · "
                    f"risk {_text(action.get('risk')) or 'unknown'}",
                    "pilot request approval action",
                )
            )
        self._choose_pilot_item(
            "Request Pilot approval",
            choices,
            lambda choice: self._pilot_action(
                {
                    "action": "request",
                    "sequence": True,
                    "notes": "",
                }
                if choice == "__sequence__"
                else {
                    "action": "request",
                    "action_id": choice,
                    "notes": "",
                },
                "request",
            )
            if choice
            else None,
        )

    # -- Reviews: Design Review ---------------------------------------

    def refresh_design_reviews(self, reopen: bool = True) -> None:
        self._design_list_worker(reopen)

    @work(thread=True, group="wf-design")
    def _design_list_worker(self, reopen: bool = True) -> None:
        try:
            payload = self._workflow_api().design_reviews(limit=30)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._design_list_ready, payload, error, reopen)
        except RuntimeError:
            pass

    def _design_list_ready(
        self, payload: dict, error: str, reopen: bool = True
    ) -> None:
        if error:
            self._workflow_notice(f"Design reviews: {error}", error=True)
            return
        rows = [row for row in (payload.get("sessions") or []) if isinstance(row, dict)]
        self.design_rows = rows
        ids = [_text(row.get("id")) for row in rows]
        selected = (
            self.design_id if self.design_id in ids else (ids[0] if ids else "")
        )
        try:
            pane = self.query_one(ReviewsPane)
        except Exception:
            return
        options = []
        for row in rows:
            session_id = _text(row.get("id"))
            title = _text(row.get("title")) or "Untitled review"
            status = _text(row.get("status")) or "open"
            meta = (
                f"{row.get('variants', 0)} variant(s) · "
                f"{row.get('comments', 0)} comment(s)"
            )
            label = (
                f"[{_status_style(status)}]{escape(status)}[/] · "
                f"{escape(title[:32])}\n  [dim]{escape(meta)}[/]"
            )
            options.append((session_id, label))
        pane.set_design_sessions(options, selected)
        if selected and (
            reopen or selected != self.design_id or not self.design_detail
        ):
            self.open_design_review(selected)
        else:
            self.design_id = selected

    def open_design_review(self, session_id: str) -> None:
        if not session_id:
            return
        self.design_id = session_id
        self._design_detail_worker(session_id)

    @work(thread=True, group="wf-design-detail")
    def _design_detail_worker(self, session_id: str) -> None:
        try:
            payload = self._workflow_api().design_review(session_id)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._design_detail_ready, payload, error)
        except RuntimeError:
            pass

    def _design_detail_ready(self, payload: dict, error: str) -> None:
        if error:
            self._workflow_notice(f"Design review: {error}", error=True)
            return
        session = payload.get("session") if isinstance(payload.get("session"), dict) else {}
        if not session:
            return
        if self.design_id and _text(session.get("id")) != self.design_id:
            return
        self.design_detail = session
        self.design_decision = (
            payload.get("decision")
            if isinstance(payload.get("decision"), dict)
            else None
        )
        try:
            pane = self.query_one(ReviewsPane)
        except Exception:
            return
        header, content = format_design_detail(payload)
        pane.set_design_detail(header, content)
        pane.set_design_controls(session)

    def prompt_new_design_review(self) -> None:
        fields = [
            {
                "name": "title",
                "label": "TITLE",
                "placeholder": "Landing hero",
            },
            {
                "name": "brief",
                "label": "BRIEF",
                "placeholder": "Two directions for the new hero",
            },
            {
                "name": "variants",
                "label": "VARIANTS JSON (2-6 HTML variants)",
                "kind": "textarea",
                "default": SAMPLE_DESIGN_VARIANTS,
            },
        ]
        self.push_screen(
            WorkflowFormScreen(
                "New design review",
                fields,
                submit_label="Create review",
                hint="Variants are stored locally; Web/Desktop render them in sandboxed iframes.",
            ),
            lambda payload: self._create_design_from_form(payload)
            if payload
            else None,
        )

    def _create_design_from_form(self, payload: dict) -> None:
        raw = str(payload.get("variants") or "").strip()
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError) as exc:
            self._workflow_notice(f"Variants JSON is invalid: {exc}", error=True)
            return
        if isinstance(parsed, list):
            variants = parsed
        elif isinstance(parsed, dict) and isinstance(parsed.get("variants"), list):
            variants = parsed["variants"]
        else:
            self._workflow_notice(
                "Variants JSON must be a list or an object with a variants list.",
                error=True,
            )
            return
        if not variants:
            self._workflow_notice("At least one variant is required.", error=True)
            return
        body = {
            "title": str(payload.get("title") or "").strip() or "Design review",
            "brief": str(payload.get("brief") or "").strip(),
            "variants": variants,
        }
        self._create_design_worker(body)

    @work(thread=True, group="wf-design-create")
    def _create_design_worker(self, body: dict) -> None:
        try:
            payload = self._workflow_api().create_design_review(body)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._design_created, payload, error)
        except RuntimeError:
            pass

    def _design_created(self, payload: dict, error: str) -> None:
        if error:
            self._workflow_notice(f"Design review: {error}", error=True)
            return
        session = payload.get("session") if isinstance(payload.get("session"), dict) else {}
        self.design_id = _text(session.get("id"))
        self._workflow_notice(
            "Design review created. Compare variants in Web/Desktop and approve here or there."
        )
        self.refresh_design_reviews()

    def _design_variant_choices(self) -> list[tuple[str, str, str]]:
        session = self.design_detail if isinstance(self.design_detail, dict) else {}
        choices = []
        for variant in session.get("variants") or []:
            if not isinstance(variant, dict):
                continue
            variant_id = _text(variant.get("id"))
            name = _text(variant.get("name")) or variant_id
            choices.append(
                (
                    variant_id,
                    f"{name} · rev {variant.get('revision', 1)} · {variant_id}",
                    "design variant select",
                )
            )
        return choices

    def _choose_design_variant(self, title: str, callback, hint: str = "") -> None:
        choices = self._design_variant_choices()
        if not choices:
            self._workflow_notice("No design variants are available.", error=True)
            return
        self.push_screen(
            GridPalette(
                choices,
                title=title,
                hint=hint or "↑↓ move · Enter select · Esc close",
            ),
            callback,
        )

    def _design_action(self, body: dict, label: str) -> None:
        if not self.design_id:
            self._workflow_notice("Select a design review first.", error=True)
            return
        self._design_action_worker(self.design_id, body, label)

    @work(thread=True, group="wf-design-action")
    def _design_action_worker(
        self, session_id: str, body: dict, label: str
    ) -> None:
        try:
            payload = self._workflow_api().design_review_action(session_id, body)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(
                self._design_action_ready, label, payload, error
            )
        except RuntimeError:
            pass

    def _design_action_ready(
        self, label: str, payload: dict, error: str
    ) -> None:
        if error:
            self._workflow_notice(f"Design {label}: {error}", error=True)
            return
        if label == "approve":
            decision = payload.get("decision") if isinstance(payload.get("decision"), dict) else {}
            selected = (
                decision.get("selected") if isinstance(decision.get("selected"), dict) else {}
            )
            name = _text(selected.get("name")) or _text(self.design_id)
            self._workflow_notice(
                f"Approved {name}. decision.json written and review locked."
            )
        else:
            self._workflow_notice(f"Design review {label} saved.")
        if self.design_id:
            self.open_design_review(self.design_id)
            self.refresh_design_reviews(reopen=False)

    def prompt_design_approve(self) -> None:
        session = self.design_detail if isinstance(self.design_detail, dict) else {}
        if not session:
            self._workflow_notice("Select a design review first.", error=True)
            return
        if _text(session.get("status")) != "open":
            self._workflow_notice("This design review is already locked.", error=True)
            return

        def approve(variant_id: Optional[str]) -> None:
            if not variant_id:
                return
            variant = next(
                (
                    item
                    for item in (session.get("variants") or [])
                    if isinstance(item, dict)
                    and _text(item.get("id")) == variant_id
                ),
                {},
            )
            name = _text(variant.get("name")) or variant_id
            self.push_screen(
                ConfirmScreen(
                    f"Approve variant '{name}'?\n\n"
                    "This writes decision.json and locks the review.",
                ),
                lambda ok: self._design_action(
                    {
                        "action": "approve",
                        "variant_id": variant_id,
                        "notes": "",
                    },
                    "approve",
                )
                if ok
                else None,
            )

        self._choose_design_variant("Approve design variant", approve)

    def prompt_design_comment(self) -> None:
        session = self.design_detail if isinstance(self.design_detail, dict) else {}
        if not session:
            self._workflow_notice("Select a design review first.", error=True)
            return
        if _text(session.get("status")) != "open":
            self._workflow_notice("This design review is locked.", error=True)
            return

        def comment(variant_id: Optional[str]) -> None:
            if not variant_id:
                return
            self.push_screen(
                PromptScreen("Comment on design variant", "Comment text"),
                lambda text: self._design_action(
                    {
                        "action": "comment",
                        "variant_id": variant_id,
                        "text": text,
                    },
                    "comment",
                )
                if text
                else None,
            )

        self._choose_design_variant("Comment on design variant", comment)

    def prompt_design_html(self) -> None:
        session = self.design_detail if isinstance(self.design_detail, dict) else {}
        if not session:
            self._workflow_notice("Select a design review first.", error=True)
            return

        def view(variant_id: Optional[str]) -> None:
            if not variant_id:
                return
            variant = next(
                (
                    item
                    for item in (session.get("variants") or [])
                    if isinstance(item, dict)
                    and _text(item.get("id")) == variant_id
                ),
                {},
            )
            name = _text(variant.get("name")) or variant_id
            self._show_workflow_viewer(
                f"HTML source — {name}",
                _text(variant.get("html")) or "(empty)",
            )

        self._choose_design_variant("View variant HTML source", view)

    # -- Reviews: Coding Fleet ----------------------------------------

    def refresh_fleet_sessions(self, reopen: bool = True) -> None:
        self._fleet_list_worker(reopen)

    @work(thread=True, group="wf-fleet")
    def _fleet_list_worker(self, reopen: bool = True) -> None:
        try:
            payload = self._workflow_api().fleet_sessions(limit=50)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._fleet_list_ready, payload, error, reopen)
        except RuntimeError:
            pass

    def _fleet_list_ready(
        self, payload: dict, error: str, reopen: bool = True
    ) -> None:
        if error:
            self._workflow_notice(f"Coding Fleet: {error}", error=True)
            return
        rows = [row for row in (payload.get("sessions") or []) if isinstance(row, dict)]
        self.fleet_rows = rows
        self.fleet_doctor = payload.get("doctor") if isinstance(payload.get("doctor"), dict) else {}
        ids = [_text(row.get("id")) for row in rows]
        selected = (
            self.fleet_id if self.fleet_id in ids else (ids[0] if ids else "")
        )
        try:
            pane = self.query_one(ReviewsPane)
        except Exception:
            return
        options = []
        for row in rows:
            session_id = _text(row.get("id"))
            title = _text(row.get("title")) or "Untitled session"
            approval = _text(row.get("approval")) or "pending"
            tests = row.get("tests_passed")
            tests_text = "pass" if tests is True else ("fail" if tests is False else "none")
            label = (
                f"[{_status_style(approval)}]{escape(approval)}[/] · "
                f"{escape(title[:30])}\n  [dim]{escape(_text(row.get('agent')) or 'opencode')} · "
                f"files {row.get('changed_files', 0)} · tests {tests_text}[/]"
            )
            options.append((session_id, label))
        pane.set_fleet_sessions(options, selected)
        if selected and (
            reopen or selected != self.fleet_id or not self.fleet_detail
        ):
            self.open_fleet_session(selected)
        else:
            self.fleet_id = selected

    def open_fleet_session(self, session_id: str) -> None:
        if not session_id:
            return
        self.fleet_id = session_id
        self._fleet_detail_worker(session_id)

    @work(thread=True, group="wf-fleet-detail")
    def _fleet_detail_worker(self, session_id: str) -> None:
        try:
            payload = self._workflow_api().fleet_session(session_id)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._fleet_detail_ready, payload, error)
        except RuntimeError:
            pass

    def _fleet_detail_ready(self, payload: dict, error: str) -> None:
        if error:
            self._workflow_notice(f"Fleet session: {error}", error=True)
            return
        session = payload.get("session") if isinstance(payload.get("session"), dict) else {}
        if not session:
            return
        if self.fleet_id and _text(session.get("id")) != self.fleet_id:
            return
        self.fleet_detail = session
        try:
            pane = self.query_one(ReviewsPane)
        except Exception:
            return
        header, content = format_fleet_detail(payload)
        pane.set_fleet_detail(header, content)
        pane.set_fleet_controls(session)

    def prompt_new_fleet_session(self) -> None:
        fields = [
            {
                "name": "title",
                "label": "TITLE",
                "placeholder": "Fix cache invalidation",
            },
            {
                "name": "agent",
                "label": "AGENT",
                "default": "opencode",
            },
            {
                "name": "base_ref",
                "label": "BASE REF",
                "default": "HEAD",
            },
            {
                "name": "prompt",
                "label": "HANDOFF PROMPT",
                "kind": "textarea",
                "placeholder": "What should the coding agent do in this worktree?",
            },
        ]
        self.push_screen(
            WorkflowFormScreen(
                "New fleet session",
                fields,
                submit_label="Create worktree session",
                hint="Creates an isolated git worktree; GRID does not launch the coding agent.",
            ),
            lambda payload: self._create_fleet_from_form(payload)
            if payload
            else None,
        )

    def _create_fleet_from_form(self, payload: dict) -> None:
        title = str(payload.get("title") or "").strip()
        if not title:
            self._workflow_notice("Fleet session title is required.", error=True)
            return
        body = {
            "title": title,
            "agent": str(payload.get("agent") or "").strip() or "opencode",
            "base_ref": str(payload.get("base_ref") or "").strip() or "HEAD",
            "prompt": str(payload.get("prompt") or "").strip(),
        }
        self._create_fleet_worker(body)

    @work(thread=True, group="wf-fleet-create")
    def _create_fleet_worker(self, body: dict) -> None:
        try:
            payload = self._workflow_api().create_fleet_session(body)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(self._fleet_created, payload, error)
        except RuntimeError:
            pass

    def _fleet_created(self, payload: dict, error: str) -> None:
        if error:
            self._workflow_notice(f"Fleet session: {error}", error=True)
            return
        session = payload.get("session") if isinstance(payload.get("session"), dict) else {}
        self.fleet_id = _text(session.get("id"))
        self._workflow_notice(
            "Fleet worktree session created. Work there with your coding agent, then capture a card."
        )
        self.refresh_fleet_sessions()

    def _fleet_action(self, body: dict, label: str, clear: bool = False) -> None:
        if not self.fleet_id:
            self._workflow_notice("Select a fleet session first.", error=True)
            return
        self._fleet_action_worker(self.fleet_id, body, label, clear)

    @work(thread=True, group="wf-fleet-action")
    def _fleet_action_worker(
        self, session_id: str, body: dict, label: str, clear: bool = False
    ) -> None:
        try:
            payload = self._workflow_api().fleet_action(session_id, body)
            error = ""
        except Exception as exc:
            payload = {}
            error = str(exc)
        try:
            self.call_from_thread(
                self._fleet_action_ready, label, payload, error, clear
            )
        except RuntimeError:
            pass

    def _fleet_action_ready(
        self,
        label: str,
        payload: dict,
        error: str,
        clear: bool = False,
    ) -> None:
        if error:
            self._workflow_notice(f"Fleet {label}: {error}", error=True)
            return
        self._workflow_notice(
            _text(payload.get("message")) or f"Fleet {label} completed."
        )
        if clear:
            self.fleet_id = ""
            self.fleet_detail = None
            self.refresh_fleet_sessions(reopen=False)
            return
        if self.fleet_id:
            self.open_fleet_session(self.fleet_id)
            self.refresh_fleet_sessions(reopen=False)

    def fleet_approve(self) -> None:
        self._fleet_action({"action": "approve", "approver": "user"}, "approve")

    def fleet_deny(self) -> None:
        self._fleet_action({"action": "deny", "approver": "user"}, "deny")

    def prompt_fleet_capture_card(self) -> None:
        if not self.fleet_id:
            self._workflow_notice("Select a fleet session first.", error=True)
            return

        def capture(payload: Optional[dict]) -> None:
            if payload is None:
                return
            command = str(payload.get("test_command") or "").strip()
            body: dict[str, Any] = {"action": "card"}
            if command:
                body["test_command"] = command
            self._fleet_action(body, "card")

        self.push_screen(
            WorkflowFormScreen(
                "Capture review card",
                [
                    {
                        "name": "test_command",
                        "label": "TEST COMMAND (optional)",
                        "placeholder": "Leave blank to skip tests, e.g. pytest -q",
                    }
                ],
                submit_label="Capture card",
            ),
            capture,
        )

    def prompt_fleet_apply(self) -> None:
        if not self.fleet_detail:
            self._workflow_notice("Select a fleet session first.", error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "Apply the approved fleet diff to the main working tree?\n\n"
                "This runs git apply --index. Review and commit manually.",
                danger=True,
            ),
            lambda ok: self._fleet_action(
                {"action": "apply", "confirm": True, "approver": "user"},
                "apply",
            )
            if ok
            else None,
        )

    def prompt_fleet_stop(self) -> None:
        if not self.fleet_detail:
            self._workflow_notice("Select a fleet session first.", error=True)
            return
        self.push_screen(
            ConfirmScreen("Stop this fleet session?", danger=True),
            lambda ok: self._fleet_action({"action": "stop"}, "stop")
            if ok
            else None,
        )

    def prompt_fleet_cleanup(self) -> None:
        if not self.fleet_detail:
            self._workflow_notice("Select a fleet session first.", error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "Remove this fleet session and its worktree?\n\n"
                "Unapplied changes in the worktree will be lost.",
                danger=True,
            ),
            lambda ok: self._fleet_action(
                {"action": "cleanup", "confirm": True},
                "cleanup",
                clear=True,
            )
            if ok
            else None,
        )

    # -- slash command routing ----------------------------------------

    def handle_meetings_command(self, command: str) -> None:
        rest = command.partition(" ")[2].strip()
        sub, _, arg = rest.partition(" ")
        sub = sub.lower()
        if sub in ("", "open"):
            self.switch_tab("meetings")
        elif sub in ("new", "create"):
            self.switch_tab("meetings")
            self.prompt_new_meeting()
        elif sub in ("refresh", "reload"):
            self.switch_tab("meetings")
            self.refresh_meetings(arg)
        elif sub == "search":
            self.switch_tab("meetings")
            self.refresh_meetings(arg)
        elif sub == "life":
            self.switch_tab("meetings")
            self.prompt_apply_meeting_to_life(arg.lower() in ("goal", "goals", "true"))
        elif sub in ("ics", "calendar"):
            self.switch_tab("meetings")
            self.export_selected_meeting_calendar()
        else:
            self.write_activity(
                f"[{M_WARN}]Unknown /meetings subcommand:[/] {escape(sub)}"
            )

    def handle_pilot_command(self, command: str) -> None:
        rest = command.partition(" ")[2].strip()
        parts = rest.split(None, 1)
        sub = parts[0].lower() if parts else ""
        arg = parts[1].strip() if len(parts) > 1 else ""
        if sub in ("", "open"):
            self.switch_tab("pilot")
        elif sub in ("new", "create"):
            self.switch_tab("pilot")
            self.prompt_new_pilot_plan()
        elif sub in ("refresh", "reload"):
            self.switch_tab("pilot")
            self.refresh_pilot_sessions()
        elif sub in ("pause", "resume"):
            self.switch_tab("pilot")
            self._pilot_action({"action": sub}, sub)
        elif sub == "preview":
            self.switch_tab("pilot")
            self.pilot_preview()
        elif sub == "run":
            self.switch_tab("pilot")
            self.prompt_pilot_run()
        elif sub == "undo":
            self.switch_tab("pilot")
            self.pilot_undo()
        elif sub == "stop":
            self.switch_tab("pilot")
            self.prompt_stop_pilot_session()
        elif sub == "audit":
            self.switch_tab("pilot")
            self.show_pilot_audit()
        elif sub in ("approve", "deny", "cancel"):
            self.switch_tab("pilot")
            if arg:
                body: dict[str, Any] = {
                    "action": sub,
                    "approver": "user",
                    "notes": "",
                }
                if sub == "approve":
                    body["approval_id"] = arg
                elif sub == "deny":
                    body["approval_id"] = arg
                else:
                    body = {
                        "action": "cancel",
                        "approval_id": arg,
                        "reason": "cancelled from TUI",
                    }
                self._pilot_action(body, sub)
            elif sub == "approve":
                self.prompt_pilot_approve()
            elif sub == "deny":
                self.prompt_pilot_deny()
            else:
                self.prompt_pilot_cancel()
        elif sub == "request":
            self.switch_tab("pilot")
            if arg in ("sequence", "all"):
                self._pilot_action(
                    {"action": "request", "sequence": True, "notes": ""},
                    "request",
                )
            elif arg:
                self._pilot_action(
                    {"action": "request", "action_id": arg, "notes": ""},
                    "request",
                )
            else:
                self.prompt_pilot_request()
        else:
            self.write_activity(
                f"[{M_WARN}]Unknown /pilot subcommand:[/] {escape(sub)}"
            )

    def handle_reviews_command(self, command: str) -> None:
        rest = command.partition(" ")[2].strip()
        parts = rest.split(None, 1)
        sub = parts[0].lower() if parts else ""
        arg = parts[1].strip() if len(parts) > 1 else ""
        try:
            pane = self.query_one(ReviewsPane)
        except Exception:
            return
        if sub in ("", "open"):
            self.switch_tab("reviews")
        elif sub == "design":
            self.switch_tab("reviews")
            pane.show_mode("design")
            self.refresh_design_reviews()
        elif sub == "fleet":
            self.switch_tab("reviews")
            pane.show_mode("fleet")
            self.refresh_fleet_sessions()
        elif sub in ("refresh", "reload"):
            self.switch_tab("reviews")
            self.refresh_design_reviews()
            self.refresh_fleet_sessions()
        elif sub in ("new", "new-design"):
            self.switch_tab("reviews")
            pane.show_mode("design")
            self.prompt_new_design_review()
        elif sub == "new-fleet":
            self.switch_tab("reviews")
            pane.show_mode("fleet")
            self.prompt_new_fleet_session()
        elif sub == "approve":
            self.switch_tab("reviews")
            pane.show_mode("design")
            self.prompt_design_approve()
        elif sub == "comment":
            self.switch_tab("reviews")
            pane.show_mode("design")
            self.prompt_design_comment()
        elif sub in ("html", "source"):
            self.switch_tab("reviews")
            pane.show_mode("design")
            self.prompt_design_html()
        elif sub == "capture":
            self.switch_tab("reviews")
            pane.show_mode("fleet")
            self.prompt_fleet_capture_card()
        elif sub == "apply":
            self.switch_tab("reviews")
            pane.show_mode("fleet")
            self.prompt_fleet_apply()
        elif sub == "cleanup":
            self.switch_tab("reviews")
            pane.show_mode("fleet")
            self.prompt_fleet_cleanup()
        elif sub == "stop":
            self.switch_tab("reviews")
            pane.show_mode("fleet")
            self.prompt_fleet_stop()
        elif sub in ("fleet-approve", "fleet-deny"):
            self.switch_tab("reviews")
            pane.show_mode("fleet")
            if sub == "fleet-approve":
                self.fleet_approve()
            else:
                self.fleet_deny()
        else:
            self.write_activity(
                f"[{M_WARN}]Unknown /reviews subcommand:[/] {escape(sub)}"
            )
