"""DNA room/bus mixin for GridTuiApp.

Extracted from grid_tui.py; owns DNA room browsing, proposals, gap reports,
diffs and approval decisions for both local and host modes.
"""

from __future__ import annotations

import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from textual import work

from rich.markup import escape

from grid_core.errors import note_swallowed
from grid_core.tui_theme import (
    M,
    M_BRIGHT,
    M_DIM,
    M_MUTED,
    M_BG,
    M_PANEL,
    M_SURFACE,
    M_BORDER,
    M_TEXT,
    M_ERROR,
    M_WARN,
    M_BLUE,
    M_PURPLE,
    M_CYAN,
    STATUS_COLORS,
    _status_color,
    _plain_markup,
)
from grid_core.tui_widgets import (
    ConfirmScreen,
    DnaPane,
    GapScreen,
    PromptScreen,
    TextViewerScreen,
    ToolsPane,
    _format_dna_messages,
)


class DnaTuiMixin:

    def _ensure_dna_store(self):
        if self.dna_store is None:
            try:
                from grid_dna import DnaStore
                self.dna_store = DnaStore()
            except Exception as exc:
                self.write_activity(f"[{M_ERROR}]DNA unavailable:[/] {exc}")
        return self.dna_store

    @work(thread=True, group="host-dna")
    def _host_refresh_dna_rooms(self) -> None:
        try:
            payload = self.host.dna_rooms()
            rooms = list(payload.get("rooms") or [])
            selected = self.dna_room_id
            ids = [str(room.get("id") or "") for room in rooms]
            if selected not in ids:
                selected = ids[0] if ids else ""
            self.call_from_thread(self._host_rooms_ready, rooms, selected)
        except Exception as exc:
            try:
                self.call_from_thread(
                    self._host_dna_error, f"Could not load DNA rooms: {exc}"
                )
            except RuntimeError:
                pass

    def _host_rooms_ready(self, rooms: list[dict], selected: str) -> None:
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        self.dna_rooms = rooms
        self.dna_label = f"{len(rooms)} rooms"
        options = [
            (
                str(room.get("id") or ""),
                f"[{_status_color(room.get('status'))}]"
                f"{escape(room.get('status') or 'idle')}[/] · "
                f"{escape((room.get('title') or 'room')[:22])}",
            )
            for room in rooms
        ]
        pane.set_rooms(options, selected)
        if selected:
            self.open_dna_room(selected)
        else:
            self.dna_room_id = ""
            self.dna_room = None
            self.dna_messages = []
            pane.set_room_title("No DNA rooms on the host.")
            pane.set_transcript("Create a room to start a DNA conversation.")
            self._host_sync_proposals()
        self.refresh_status()

    @work(thread=True, group="host-dna")
    def _host_open_dna_room(self, room_id: str) -> None:
        try:
            payload = self.host.dna_room(room_id)
            room = payload.get("room") or {}
            messages = list(payload.get("messages") or [])
            self.call_from_thread(self._host_room_ready, room, messages)
        except Exception as exc:
            try:
                self.call_from_thread(
                    self._host_dna_error, f"Could not open the DNA room: {exc}"
                )
            except RuntimeError:
                pass

    def _host_room_ready(self, room: dict, messages: list[dict]) -> None:
        self._apply_dna_room(room, messages)
        self._host_sync_proposals()

    def _apply_dna_room(self, room: dict, messages: list[dict]) -> None:
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        incoming_id = str(room.get("id") or self.dna_room_id)
        if incoming_id != self.dna_room_id:
            self.dna_last_message_id = 0
        self.dna_room_id = incoming_id
        self.dna_room = room
        self.dna_messages = messages
        if messages:
            try:
                self.dna_last_message_id = max(
                    self.dna_last_message_id,
                    max(int(message.get("id") or 0) for message in messages),
                )
            except Exception as exc:
                note_swallowed(exc)
        pane.set_room_title(
            f"{room.get('title') or self.dna_room_id} · "
            f"{room.get('status') or 'idle'} · {len(messages)} message(s)"
        )
        transcript = _format_dna_messages(messages)
        pane.set_transcript(
            transcript if transcript.plain else "No messages in this room yet."
        )
        self.refresh_status()

    def _host_sync_proposals(self) -> None:
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        proposals: dict[str, dict] = {}
        for message in self.dna_messages:
            meta = message.get("meta") or {}
            if not isinstance(meta, dict):
                continue
            proposal_id = str(meta.get("proposal_id") or "")
            if not proposal_id:
                continue
            entry = proposals.setdefault(
                proposal_id,
                {
                    "id": proposal_id,
                    "room_id": self.dna_room_id,
                    "status": "proposed",
                    "report": {},
                },
            )
            kind = str(message.get("kind") or "")
            if kind == "proposal":
                files = meta.get("files")
                tests = meta.get("tests")
                tests_text = str(tests).strip().lower() if tests is not None else ""
                entry["report"] = {
                    "name": str(meta.get("name") or proposal_id),
                    "kind": str(meta.get("kind") or "skill"),
                    "tests": {
                        "ok": tests is True
                        or tests_text in ("pass", "passed", "ok")
                        or tests_text.startswith("pass")
                    },
                    "files": files if isinstance(files, dict) else {},
                    "file_count": files if isinstance(files, int) else 0,
                }
            elif kind == "changes":
                entry["status"] = "changes_requested"
            elif kind == "approval":
                entry["status"] = "adopted" if meta.get("approved") else "rejected"
            elif kind == "verification" and not meta.get("ok"):
                entry["status"] = "failed"
        rows = sorted(
            proposals.values(),
            key=lambda item: (
                0 if item.get("status") == "proposed" else 1,
                item.get("id") or "",
            ),
        )
        self.dna_proposals = rows
        options = [
            (
                str(item.get("id") or ""),
                f"[{_status_color(item.get('status'))}]"
                f"{escape(item.get('status') or '?')}[/] · "
                f"{escape(((item.get('report') or {}).get('name') or item.get('id') or '')[:24])}",
            )
            for item in rows
        ]
        selected = self.dna_selected_proposal
        if not any(pid == selected for pid, _label in options):
            selected = options[0][0] if options else ""
        pane.set_proposals(options, selected)
        if selected:
            self.select_dna_proposal(selected)
        else:
            self.dna_selected_proposal = ""
            pane.set_proposal_detail("No proposals in this room.")
            pane.set_proposal_actions(False)

    def _host_dna_error(self, message: str) -> None:
        self.write_activity(f"[{M_ERROR}]{message}[/]")
        try:
            self.query_one(DnaPane).set_room_title(message[:160])
        except Exception as exc:
            note_swallowed(exc)

    def refresh_dna_rooms(self) -> None:
        if self.host is not None:
            self._host_refresh_dna_rooms()
            return
        store = self._ensure_dna_store()
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        if store is None:
            pane.set_room_title("DNA is unavailable.")
            return
        try:
            rooms = store.list_rooms(include_archived=False)
        except Exception as exc:
            pane.set_room_title(f"DNA error: {exc}")
            return
        self.dna_rooms = rooms
        self.dna_label = f"{len(rooms)} rooms"
        options = [
            (
                str(room.get("id") or ""),
                f"[{_status_color(room.get('status'))}]"
                f"{escape(room.get('status') or 'idle')}[/] · "
                f"{escape((room.get('title') or 'room')[:22])}",
            )
            for room in rooms
        ]
        selected = self.dna_room_id
        if not any(room_id == selected for room_id, _label in options):
            selected = options[0][0] if options else ""
        pane.set_rooms(options, selected)
        if selected:
            self.open_dna_room(selected)
        else:
            self.dna_room_id = ""
            self.dna_room = None
            self.dna_messages = []
            pane.set_room_title("No DNA rooms yet.")
            pane.set_transcript("Create a room to start a DNA conversation.")
        self.refresh_dna_proposals()
        self.refresh_status()

    def open_dna_room(self, room_id: str) -> None:
        if self.host is not None:
            self._host_open_dna_room(room_id)
            return
        store = self._ensure_dna_store()
        if store is None or not room_id:
            return
        try:
            room, messages = store.get_room(room_id, 0)
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]DNA room:[/] {exc}")
            return
        self._apply_dna_room(room, messages)

    def prompt_dna_propose(self) -> None:
        if not self.dna_room_id:
            self.write_activity(
                f"[{M_WARN}]Open a DNA room before proposing a skill.[/]"
            )
            return
        if self.host is not None:
            worker = self._host_dna_propose_worker
        elif self.dna_waker is not None:
            worker = self._local_dna_propose_worker
        else:
            self.write_activity(
                f"[{M_WARN}]DNA propose is unavailable; restart GRID or use /host start.[/]"
            )
            return
        self.push_screen(
            PromptScreen(
                "Propose a skill",
                "What should OpenCode build or improve?",
            ),
            lambda request: worker(self.dna_room_id, request)
            if request
            else None,
        )

    @work(thread=True, group="local-dna-propose")
    def _local_dna_propose_worker(self, room_id: str, request: str) -> None:
        try:
            code, payload = self.dna_waker._dna_propose(
                room_id, {"request": request}
            )
            if code not in (200, 202):
                raise RuntimeError(
                    str(payload.get("error") or f"HTTP {code}")
                )
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    @work(thread=True, group="host-dna-propose")
    def _host_dna_propose_worker(self, room_id: str, request: str) -> None:
        try:
            self.host.dna_propose(room_id, request)
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    def prompt_dna_gap(self) -> None:
        if not self.dna_room_id:
            self.write_activity(
                f"[{M_WARN}]Open a DNA room before posting a gap.[/]"
            )
            return
        if self.host is not None:
            worker = self._host_dna_gap_worker
        elif self.dna_waker is not None:
            worker = self._local_dna_gap_worker
        else:
            self.write_activity(
                f"[{M_WARN}]DNA gaps are unavailable; restart GRID or use /host start.[/]"
            )
            return
        self.push_screen(
            GapScreen(),
            lambda payload: worker(self.dna_room_id, payload)
            if payload
            else None,
        )

    @work(thread=True, group="local-dna-gap")
    def _local_dna_gap_worker(self, room_id: str, payload: Optional[dict]) -> None:
        if not payload:
            return
        try:
            code, response = self.dna_waker._dna_gap(
                room_id,
                {
                    "task": payload.get("task", ""),
                    "expected": payload.get("expected", ""),
                    "actual": payload.get("actual", ""),
                    "suggested_help": payload.get("suggested_help", ""),
                    "tool": payload.get("tool_name", ""),
                    "attempts": 0,
                    "evidence": "",
                    "auto": False,
                    "wake": True,
                },
            )
            if code not in (200, 202):
                raise RuntimeError(
                    str(response.get("error") or f"HTTP {code}")
                )
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    @work(thread=True, group="host-dna-gap")
    def _host_dna_gap_worker(self, room_id: str, payload: Optional[dict]) -> None:
        if not payload:
            return
        try:
            self.host.dna_gap(
                room_id,
                {
                    "task": payload.get("task", ""),
                    "expected": payload.get("expected", ""),
                    "actual": payload.get("actual", ""),
                    "suggested_help": payload.get("suggested_help", ""),
                    "tool": payload.get("tool_name", ""),
                    "attempts": 0,
                    "evidence": "",
                    "auto": False,
                    "wake": True,
                },
            )
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    def send_dna_message(self, text: str) -> None:
        text = str(text or "").strip()
        room_id = self.dna_room_id
        if not room_id:
            self.write_activity(f"[{M_WARN}]Select a DNA room first.[/]")
            return
        if not text:
            return
        if re.search(r"@grid\b", text, re.IGNORECASE):
            self.ask_dna_room(text)
            return
        if self.host is not None:
            self._host_dna_send_worker(room_id, text)
            return
        store = self._ensure_dna_store()
        if store is None:
            return
        try:
            store.add_message(room_id, "user", "chat", text)
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]DNA send:[/] {exc}")
            return
        if re.search(r"@?opencode\b", text, re.IGNORECASE):
            if self.dna_waker is None:
                self.write_activity(
                    f"[{M_WARN}]OpenCode wake is unavailable. "
                    "Start it with /host start or use host mode.[/]"
                )
            else:
                self.write_activity(f"[{M_DIM}]OpenCode wake requested.[/]")
        self.open_dna_room(room_id)

    @work(thread=True, group="host-dna-send")
    def _host_dna_send_worker(self, room_id: str, text: str) -> None:
        try:
            self.host.dna_add_message(
                room_id, "user", "chat", text
            )
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    def _dna_after_send(self, room_id: str, error: str) -> None:
        if error:
            self.write_activity(f"[{M_ERROR}]DNA send:[/] {error}")
            return
        self.open_dna_room(room_id)
        self.write_activity(f"[{M_DIM}]DNA message sent.[/]")

    def ask_dna_room(self, text: str) -> None:
        text = str(text or "").strip()
        if not self.dna_room_id or not text:
            return
        if self.host is not None:
            self._host_dna_ask_worker(self.dna_room_id, text)
            return
        if self.dna_waker is None:
            self.write_activity(
                f"[{M_WARN}]Ask GRID is unavailable; restart GRID or start /host.[/]"
            )
            return
        self._local_dna_ask_worker(self.dna_room_id, text)

    @work(thread=True, group="local-dna-ask")
    def _local_dna_ask_worker(self, room_id: str, text: str) -> None:
        try:
            code, payload = self.dna_waker._dna_ask(
                room_id, {"prompt": text}
            )
            if code not in (200, 202):
                raise RuntimeError(
                    str(payload.get("error") or f"HTTP {code}")
                )
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    @work(thread=True, group="host-dna-ask")
    def _host_dna_ask_worker(self, room_id: str, text: str) -> None:
        try:
            self.host.dna_ask(room_id, text)
            error = ""
        except Exception as exc:
            error = str(exc)
        try:
            self.call_from_thread(self._dna_after_send, room_id, error)
        except RuntimeError:
            pass

    def _poll_dna_room(self) -> None:
        if self.dna_polling or not self.dna_room_id:
            return
        self.dna_polling = True
        self._dna_poll_worker(self.dna_room_id)

    @work(thread=True, group="dna-poll")
    def _dna_poll_worker(self, room_id: str) -> None:
        room = None
        messages = []
        try:
            if self.host is not None:
                payload = self.host.dna_room(room_id)
                room = payload.get("room") or {}
                messages = list(payload.get("messages") or [])
            else:
                store = self._ensure_dna_store()
                if store is not None:
                    room, messages = store.get_room(room_id, 0)
        except Exception:
            room = None
        finally:
            self.dna_polling = False
        if not room or room_id != self.dna_room_id:
            return
        latest = 0
        try:
            latest = max(int(message.get("id") or 0) for message in messages)
        except ValueError:
            latest = 0
        if latest <= self.dna_last_message_id:
            return
        try:
            self.call_from_thread(self._dna_poll_ready, room, messages)
        except RuntimeError:
            pass

    def _dna_poll_ready(self, room: dict, messages: list[dict]) -> None:
        self._apply_dna_room(room, messages)
        if self.host is not None:
            self._host_sync_proposals()
        else:
            self.refresh_dna_proposals()

    def _poll_dna_room_list(self) -> None:
        self._dna_room_list_worker()

    @work(thread=True, group="dna-room-list")
    def _dna_room_list_worker(self) -> None:
        try:
            if self.host is not None:
                payload = self.host.dna_rooms()
                rooms = list(payload.get("rooms") or [])
            else:
                store = self._ensure_dna_store()
                rooms = store.list_rooms(include_archived=False) if store else []
        except Exception:
            return
        try:
            self.call_from_thread(self._dna_room_list_ready, rooms)
        except RuntimeError:
            pass

    def _dna_room_list_ready(self, rooms: list[dict]) -> None:
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        self.dna_rooms = rooms
        self.dna_label = f"{len(rooms)} rooms"
        options = [
            (
                str(room.get("id") or ""),
                f"[{_status_color(room.get('status'))}]"
                f"{escape(room.get('status') or 'idle')}[/] · "
                f"{escape((room.get('title') or 'room')[:22])}",
            )
            for room in rooms
        ]
        selected = self.dna_room_id
        if not any(room_id == selected for room_id, _label in options):
            selected = ""
        pane.set_rooms(options, selected)
        self.refresh_status()

    def new_dna_room(self) -> None:
        default = f"DNA room {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        self.push_screen(
            PromptScreen("New DNA room", "Room title", default=default),
            self._create_dna_room,
        )

    def _create_dna_room(self, title: Optional[str]) -> None:
        if not title:
            return
        if self.host is not None:
            self._host_create_dna_room(title)
            return
        store = self._ensure_dna_store()
        if store is None:
            return
        try:
            room = store.create_room(title)
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]DNA create:[/] {exc}")
            return
        self.dna_room_id = room.get("id", "")
        self.write_activity(f"[{M_DIM}]DNA room created:[/] {room.get('title')}")
        self.refresh_dna_rooms()

    def archive_dna_room(self) -> None:
        room_id = self.dna_room_id
        if not room_id:
            self.write_activity(f"[{M_DIM}]Select a DNA room first.[/]")
            return
        title = (self.dna_room or {}).get("title") or room_id
        self.push_screen(
            ConfirmScreen(
                f"Archive DNA room '{title}'?\n"
                "It will be hidden from the room list; files stay on disk.",
                danger=False,
            ),
            lambda confirmed: self._archive_dna_room(room_id) if confirmed else None,
        )

    def _archive_dna_room(self, room_id: str) -> None:
        if self.host is not None:
            self._host_archive_dna_room(room_id)
            return
        store = self._ensure_dna_store()
        if store is None:
            return
        try:
            store.archive_room(room_id, True)
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]DNA archive:[/] {exc}")
            return
        if self.dna_room_id == room_id:
            self.dna_room_id = ""
        self.write_activity(f"[{M_DIM}]DNA room archived.[/]")
        self.refresh_dna_rooms()

    def refresh_dna_proposals(self) -> None:
        if self.host is not None:
            self._host_sync_proposals()
            return
        try:
            pane = self.query_one(DnaPane)
        except Exception:
            return
        try:
            from grid_dna_skills import STAGING_DIR, load_proposal

            proposals = []
            for path in STAGING_DIR.glob("prop-*/proposal.json"):
                try:
                    proposals.append(load_proposal(path.parent.name))
                except Exception:
                    continue
        except Exception:
            proposals = []
        proposals.sort(
            key=lambda item: (
                0 if item.get("status") == "proposed" else 1,
                str(item.get("decided_at") or ""),
            )
        )
        self.dna_proposals = proposals
        options = []
        for proposal in proposals:
            report = proposal.get("report") or {}
            name = report.get("name") or proposal.get("id")
            options.append(
                (
                    str(proposal.get("id") or ""),
                    f"[{_status_color(proposal.get('status'))}]"
                    f"{escape(proposal.get('status') or '?')}[/] · "
                    f"{escape(name[:24])}",
                )
            )
        selected = self.dna_selected_proposal
        if not any(pid == selected for pid, _label in options):
            selected = options[0][0] if options else ""
        pane.set_proposals(options, selected)
        if selected:
            self.select_dna_proposal(selected)
        else:
            self.dna_selected_proposal = ""
            pane.set_proposal_detail("No Level 2 proposals in staging.")
            pane.set_proposal_actions(False)

    def select_dna_proposal(self, proposal_id: str) -> None:
        proposal = next(
            (item for item in self.dna_proposals if item.get("id") == proposal_id),
            None,
        )
        pane = self.query_one(DnaPane)
        if proposal is None:
            self.dna_selected_proposal = ""
            pane.set_proposal_detail("Proposal not found.")
            pane.set_proposal_actions(False)
            return
        self.dna_selected_proposal = proposal_id
        report = proposal.get("report") or {}
        tests = report.get("tests") or {}
        files = report.get("files") or {}
        detail = (
            f"{report.get('name') or proposal_id} · "
            f"{proposal.get('status') or '?'}"
        )
        if tests:
            detail += f" · tests {'pass' if tests.get('ok') else 'fail'}"
        file_count = report.get("file_count") or len(files)
        if file_count:
            detail += f" · {file_count} file(s)"
        pane.set_proposal_detail(detail)
        pane.set_proposal_actions(proposal.get("status") == "proposed")

    def show_dna_diff(self) -> None:
        proposal_id = self.dna_selected_proposal
        if not proposal_id:
            self.write_activity(f"[{M_DIM}]Select a proposal first.[/]")
            return
        self.write_activity(f"[{M_DIM}]Loading diff:[/] {proposal_id}")
        self._dna_diff_worker(proposal_id)

    @work(thread=True, group="dna-diff")
    def _dna_diff_worker(self, proposal_id: str) -> None:
        try:
            if self.host is not None:
                payload = self.host.dna_diff(proposal_id)
            else:
                from types import SimpleNamespace

                from grid_api import GridAPIServer

                code, payload = GridAPIServer._dna_diff(
                    SimpleNamespace(), proposal_id
                )
                if code != 200:
                    raise RuntimeError(
                        str(payload.get("error") or "diff failed")
                    )
            files = list(payload.get("files") or [])
            chunks = []
            for entry in files:
                path = str(entry.get("path") or "file")
                diff = str(entry.get("diff") or "(no changes)")
                marker = "new" if entry.get("new") else "modified"
                chunks.append(f"=== {path} ({marker}) ===\n{diff}")
            text = "\n\n".join(chunks) or "No diff entries."
            title = f"Diff · {payload.get('name') or proposal_id}"
        except Exception as exc:
            text = f"Could not load diff: {exc}"
            title = f"Diff · {proposal_id}"
        try:
            self.call_from_thread(self._show_diff_screen, title, text)
        except RuntimeError:
            pass

    def _show_diff_screen(self, title: str, text: str) -> None:
        self.push_screen(TextViewerScreen(title, text))

    def decide_dna(self, decision: str) -> None:
        if self._life_running() or (
            self.host is not None and self.host_life.get("running")
        ):
            self.write_activity(
                f"[{M_WARN}]Stop Life before approving or rejecting DNA changes.[/]"
            )
            return
        proposal_id = self.dna_selected_proposal
        if not proposal_id or self.dna_decision_busy:
            self.write_activity(f"[{M_DIM}]Select a proposed DNA change first.[/]")
            return
        proposal = next(
            (item for item in self.dna_proposals if item.get("id") == proposal_id),
            None,
        )
        if proposal is None or proposal.get("status") != "proposed":
            self.write_activity(f"[{M_DIM}]That proposal is not pending.[/]")
            return
        report = proposal.get("report") or {}
        name = report.get("name") or proposal_id
        if decision == "changes":
            self.push_screen(
                PromptScreen(
                    f"Request changes for {name}",
                    "Notes for the next iteration (optional)",
                ),
                lambda notes: self._start_dna_decision(proposal_id, decision, notes or ""),
            )
            return
        if decision == "approve":
            message = (
                f"Approve '{name}' and apply it as a Level 2 skill?\n\n"
                f"Tests: {'pass' if (report.get('tests') or {}).get('ok') else 'unknown'}\n"
                "This writes skill files and records a genome generation."
            )
        else:
            message = f"Reject '{name}'? The proposal will not be applied."
        self.push_screen(
            ConfirmScreen(message, danger=decision == "approve"),
            lambda confirmed: self._start_dna_decision(proposal_id, decision, "")
            if confirmed
            else None,
        )

    def _start_dna_decision(
        self, proposal_id: str, decision: str, notes: str
    ) -> None:
        if self.dna_decision_busy:
            return
        self.dna_decision_busy = True
        self.write_activity(
            f"[{M_DIM}]DNA {decision}:[/] {proposal_id}"
        )
        if self.host is not None:
            self._host_decision_worker(proposal_id, decision, notes)
        else:
            self._dna_decision_worker(proposal_id, decision, notes)

    @work(thread=True, group="host-dna")
    def _host_create_dna_room(self, title: str) -> None:
        try:
            payload = self.host.dna_create(title)
            room = payload.get("room") or {}
            message = f"DNA room created: {room.get('title') or title}"
            self.dna_room_id = str(room.get("id") or "")
        except Exception as exc:
            message = f"[DNA error] {exc}"
        try:
            self.call_from_thread(self._host_dna_created, message)
        except RuntimeError:
            pass

    def _host_dna_created(self, message: str) -> None:
        self.write_activity(f"[{M_DIM}]{message}[/]")
        self._host_refresh_dna_rooms()

    @work(thread=True, group="host-dna")
    def _host_archive_dna_room(self, room_id: str) -> None:
        try:
            self.host.dna_archive(room_id)
            message = "DNA room archived."
            self.dna_room_id = ""
        except Exception as exc:
            message = f"[DNA error] {exc}"
        try:
            self.call_from_thread(self._host_dna_created, message)
        except RuntimeError:
            pass

    @work(thread=True, group="host-dna-decision")
    def _host_decision_worker(
        self, proposal_id: str, decision: str, notes: str
    ) -> None:
        try:
            payload = self.host.dna_decision(proposal_id, decision, notes)
            result = str(
                payload.get("status")
                or payload.get("generation")
                or payload.get("error")
                or "done"
            )
        except Exception as exc:
            result = f"error: {exc}"
        try:
            self.call_from_thread(
                self._host_decision_done, proposal_id, result
            )
        except RuntimeError:
            pass

    def _host_decision_done(self, proposal_id: str, result: str) -> None:
        self.dna_decision_busy = False
        self.write_activity(f"[{M_DIM}]DNA decision:[/] {proposal_id} → {result}")
        self._host_refresh_dna_rooms()

    @work(thread=True, group="dna-decision")
    def _dna_decision_worker(
        self, proposal_id: str, decision: str, notes: str
    ) -> None:
        try:
            from types import SimpleNamespace

            from grid_api import GridAPIServer

            # Reuse the API's decision path so the TUI and desktop cannot
            # drift. That method only needs the DNA store and the live Tools.
            stub = SimpleNamespace(
                dna=self.dna_store,
                runtime=SimpleNamespace(Tools=self.tools),
            )
            code, payload = GridAPIServer._dna_decision(
                stub,
                proposal_id,
                decision,
                {"notes": notes, "approver": "tui"},
            )
            result = str(payload.get("status") or payload.get("error") or code)
        except Exception as exc:
            result = f"error: {exc}"
        try:
            self.call_from_thread(self._dna_decision_done, proposal_id, result)
        except RuntimeError:
            pass

    def _dna_decision_done(self, proposal_id: str, result: str) -> None:
        self.dna_decision_busy = False
        self.write_activity(f"[{M_DIM}]DNA decision:[/] {proposal_id} → {result}")
        self.refresh_dna_rooms()
        self.query_one(ToolsPane).refresh_tools()
