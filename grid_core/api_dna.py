"""DNA rooms, proposals, drafts and OpenCode wake endpoints for the host API."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from grid_core.api_data import HERE
from grid_core.errors import note_swallowed
from grid_dna import DnaBudgetExceeded, DnaError, DnaNotFound
from grid_dna_skills import (
    apply_package,
    load_proposal as _load_proposal,
    proposal_dir as _proposal_dir,
    remove_applied,
    save_proposal as _save_proposal,
    validate_package,
    verify_applied,
    write_genome,
)


def _runtime_attr(name: str, fallback):
    import sys

    module = sys.modules.get("grid_api")
    return getattr(module, name, fallback) if module is not None else fallback


def load_proposal(*args, **kwargs):
    return _runtime_attr("load_proposal", _load_proposal)(*args, **kwargs)


def save_proposal(*args, **kwargs):
    return _runtime_attr("save_proposal", _save_proposal)(*args, **kwargs)


def proposal_dir(*args, **kwargs):
    return _runtime_attr("proposal_dir", _proposal_dir)(*args, **kwargs)

DNA_WAKE_COOLDOWN_SECONDS = 15
DNA_WAKE_PER_HOUR = 10
DNA_WAKE_TIMEOUT_SECONDS = 120
DNA_PROPOSAL_TIMEOUT_SECONDS = 240
DNA_PROPOSAL_PER_HOUR = 5
OPENCODE_BIN = os.environ.get("OPENCODE_BIN", "opencode")


def _path(value: Optional[str], default: Path) -> Path:
    if not value:
        return default
    candidate = Path(str(value)).expanduser()
    if not candidate.is_absolute():
        candidate = HERE / candidate
    return candidate


class DnaEndpointsMixin:
    def _dna_create(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        try:
            return 200, {
                "ok": True,
                "room": self.dna.create_room(
                    str(body.get("title") or "DNA room"),
                    turn_budget=self.dna_turn_budget,
                    token_budget=self.dna_token_budget,
                ),
            }
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

    def _dna_add(
        self,
        room_id: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        try:
            message = self.dna.add_message(
                room_id,
                str(body.get("sender") or "user"),
                str(body.get("kind") or "chat"),
                str(body.get("content") or ""),
                body.get("meta") if isinstance(body.get("meta"), dict) else {},
            )
            return 200, {"ok": True, "message": message}
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

    def _dna_status(
        self,
        room_id: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        try:
            room = self.dna.set_status(
                room_id,
                str(body.get("status") or ""),
                body.get("generation") if "generation" in body else None,
            )
            return 200, {"ok": True, "room": room}
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

    def _dna_ask(
        self,
        room_id: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return 400, {"ok": False, "error": "prompt is required"}
        if len(prompt) > 8_000:
            return 400, {"ok": False, "error": "prompt is too large"}
        try:
            self.dna.get_room(room_id, 0)
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}
        with self._dna_ask_lock:
            if room_id in self._dna_asks:
                return 409, {"ok": False, "error": "GRID is already replying in this room"}
            try:
                self.dna.consume_budget(
                    room_id,
                    turns=1,
                    tokens=self._estimate_tokens(prompt, 2000),
                )
            except DnaBudgetExceeded as exc:
                return 429, {"ok": False, "error": str(exc)}
            try:
                self.dna.add_message(room_id, "user", "chat", prompt)
                self.dna.set_status(room_id, "thinking")
            except (DnaError, DnaNotFound) as exc:
                return 400, {"ok": False, "error": str(exc)}
            stop_event = self._dna_stop_event(room_id, reset=True)
            self._dna_asks.add(room_id)
        threading.Thread(
            target=self._dna_ask_worker,
            args=(room_id, stop_event),
            name=f"grid-dna-{room_id}",
            daemon=True,
        ).start()
        return 202, {"ok": True, "status": "thinking"}

    def _dna_ask_worker(
        self,
        room_id: str,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        try:
            if stop_event is not None and stop_event.is_set():
                self.dna.add_message(
                    room_id, "system", "status", "Stopped before GRID replied."
                )
                return
            _room, messages = self.dna.get_room(room_id, 0)
            conversation = [
                message
                for message in messages
                if message.get("kind") in ("chat", "question", "answer")
            ][-12:]
            lines = "\n".join(
                f"{str(message.get('sender') or '?').upper()}: "
                f"{message.get('content') or ''}"
                for message in conversation
            )
            system = (
                "You are GRID in a DNA room with OpenCode and the user. "
                "Reply briefly (2-4 sentences), plain text only, no Markdown, "
                "and do not call tools. The room is for supervised evolution; "
                "do not claim you changed files."
            )
            backend = getattr(self.orchestrator, "backend", None)
            if backend is None or not hasattr(backend, "chat"):
                raise RuntimeError("no chat backend is active")
            with self._dna_chat_lock:
                if self.run_lock is None:
                    reply = backend.chat(
                        [
                            {"role": "system", "content": system},
                            {
                                "role": "user",
                                "content": (
                                    f"Room conversation:\n{lines}\n\n"
                                    "Reply as GRID to the latest USER message."
                                ),
                            },
                        ],
                        temperature=0.3,
                    )
                else:
                    with self.run_lock:
                        reply = backend.chat(
                            [
                                {"role": "system", "content": system},
                                {
                                    "role": "user",
                                    "content": (
                                        f"Room conversation:\n{lines}\n\n"
                                        "Reply as GRID to the latest USER message."
                                    ),
                                },
                            ],
                            temperature=0.3,
                        )
            reply = str(reply or "").strip()
            if stop_event is not None and stop_event.is_set():
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    "Stopped; GRID's reply was discarded.",
                )
                return
            cleaner = getattr(self.runtime, "strip_markdown", None)
            if callable(cleaner):
                reply = cleaner(reply)
            if not reply:
                reply = "(GRID returned no text.)"
            self.dna.add_message(room_id, "grid", "answer", reply)
        except Exception as exc:
            try:
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    f"GRID reply failed: {exc}",
                )
            except Exception as exc:
                note_swallowed(exc)
        finally:
            with self._dna_ask_lock:
                self._dna_asks.discard(room_id)
            self._set_idle_if_free(room_id)

    @staticmethod
    def _should_wake_opencode(message: Dict[str, Any]) -> bool:
        if message.get("sender") != "user":
            return False
        if message.get("kind") not in ("chat", "question"):
            return False
        return bool(
            re.search(
                r"@?opencode\b",
                str(message.get("content") or ""),
                re.IGNORECASE,
            )
        )

    def _on_dna_message(self, room_id: str, message: Dict[str, Any]) -> None:
        if not self.dna_wake_enabled:
            return
        if not self._should_wake_opencode(message):
            return
        meta = message.get("meta") or {}
        if isinstance(meta, dict) and meta.get("proposal_request"):
            return
        text = str(message.get("content") or "")
        if re.search(r"\bpropose\b", text, re.IGNORECASE) and re.search(
            r"\bskill\b", text, re.IGNORECASE
        ):
            code, payload = self._dna_propose(
                room_id,
                {"request": text},
                post_user=False,
            )
            if code not in (200, 202):
                try:
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        str(payload.get("error") or "could not start proposal"),
                    )
                except Exception as exc:
                    note_swallowed(exc)
            return
        self._wake_opencode(room_id)

    def _wake_opencode(self, room_id: str, prompt: str = "") -> bool:
        if not prompt:
            try:
                _room, messages = self.dna.get_room(room_id, 0)
            except Exception:
                return False
            latest = next(
                (
                    message
                    for message in reversed(messages)
                    if message.get("sender") in ("user", "grid")
                    and message.get("kind") in ("chat", "question")
                ),
                None,
            )
            prompt = str((latest or {}).get("content") or "").strip()
        prompt = prompt.strip()
        if not prompt:
            return False
        now = time.time()
        with self._dna_wake_lock:
            if room_id in self._dna_wake_rooms:
                return False
            last = self._dna_wake_last.get(room_id, 0)
            if now - last < DNA_WAKE_COOLDOWN_SECONDS:
                return False
            times = [
                value
                for value in self._dna_wake_times.get(room_id, [])
                if now - value < 3600
            ]
            if len(times) >= DNA_WAKE_PER_HOUR:
                self._dna_wake_times[room_id] = times
                try:
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        "OpenCode wake limit reached for this hour.",
                    )
                except Exception as exc:
                    note_swallowed(exc)
                return False
            try:
                self.dna.consume_budget(
                    room_id,
                    turns=1,
                    tokens=self._estimate_tokens(prompt, 1200),
                )
            except DnaBudgetExceeded as exc:
                try:
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        f"OpenCode wake blocked: {exc}",
                    )
                except Exception as exc:
                    note_swallowed(exc)
                return False
            times.append(now)
            self._dna_wake_times[room_id] = times
            self._dna_wake_last[room_id] = now
            self._dna_wake_rooms.add(room_id)
            stop_event = self._dna_stop_event(room_id, reset=True)
        try:
            self.dna.set_status(room_id, "thinking")
        except Exception as exc:
            note_swallowed(exc)
        threading.Thread(
            target=self._opencode_wake_worker,
            args=(room_id, prompt, stop_event),
            name=f"grid-dna-opencode-{room_id}",
            daemon=True,
        ).start()
        return True

    def _opencode_command(
        self,
        room_id: str,
        prompt: str,
        builder: bool = False,
    ) -> List[str]:
        binary = shutil.which(OPENCODE_BIN) or OPENCODE_BIN
        args = [
            "run",
            "--agent",
            "dna-builder" if builder else "dna",
            "--archived",
            "--title",
            f"DNA {room_id}",
        ]
        if self.dna_opencode_model:
            args.extend(["--model", self.dna_opencode_model])
        args.extend(["--format", "json", prompt])
        return [binary, *args]

    @staticmethod
    def _parse_opencode_reply(output: str) -> str:
        texts: List[str] = []
        for line in str(output or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict) or event.get("type") != "text":
                continue
            part = event.get("part") or {}
            if isinstance(part, dict) and part.get("text"):
                texts.append(str(part["text"]))
        return "".join(texts).strip()

    @staticmethod
    def _opencode_error(output: str) -> str:
        for line in str(output or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict) or event.get("type") != "error":
                continue
            error = event.get("error") or {}
            if isinstance(error, dict):
                return str(
                    error.get("message")
                    or error.get("type")
                    or "OpenCode error"
                )
            return str(error)
        return ""

    def _set_idle_if_free(self, room_id: str) -> None:
        with self._dna_ask_lock:
            grid_busy = room_id in self._dna_asks
        with self._dna_wake_lock:
            opencode_busy = room_id in self._dna_wake_rooms
        with self._dna_proposal_lock:
            proposal_busy = room_id in self._dna_proposals
        if not grid_busy and not opencode_busy and not proposal_busy:
            try:
                room, _messages = self.dna.get_room(room_id, 0)
                if room.get("archived"):
                    return
                self.dna.set_status(room_id, "idle")
            except Exception as exc:
                note_swallowed(exc)
            with self._dna_stop_lock:
                self._dna_stops.pop(room_id, None)

    def _dna_room_busy(self, room_id: str) -> bool:
        with self._dna_ask_lock:
            if room_id in self._dna_asks:
                return True
        with self._dna_wake_lock:
            if room_id in self._dna_wake_rooms:
                return True
        with self._dna_proposal_lock:
            if room_id in self._dna_proposals:
                return True
        return False

    def _dna_stop_event(self, room_id: str, reset: bool = False) -> threading.Event:
        with self._dna_stop_lock:
            event = self._dna_stops.get(room_id)
            if event is None or reset:
                event = threading.Event()
                self._dna_stops[room_id] = event
            return event

    def _dna_stop(self, room_id: str) -> Tuple[int, Dict[str, Any]]:
        try:
            self.dna.get_room(room_id, 0)
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}
        if not self._dna_room_busy(room_id):
            return 200, {"ok": True, "status": "idle"}
        event = self._dna_stop_event(room_id)
        already = event.is_set()
        event.set()
        try:
            self.dna.set_status(room_id, "stopping")
            if not already:
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    "Stop requested; waiting for the current turn to finish.",
                )
        except Exception as exc:
            note_swallowed(exc)
        return 202, {"ok": True, "status": "stopping"}

    def _dna_archive(
        self,
        room_id: str,
        archived: bool,
    ) -> Tuple[int, Dict[str, Any]]:
        try:
            if self._dna_room_busy(room_id):
                return 409, {
                    "ok": False,
                    "error": "room is busy; stop it first",
                }
            room = self.dna.archive_room(room_id, archived)
            return 200, {"ok": True, "room": room}
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

    def _dna_delete(self, room_id: str) -> Tuple[int, Dict[str, Any]]:
        try:
            if self._dna_room_busy(room_id):
                return 409, {
                    "ok": False,
                    "error": "room is busy; stop it first",
                }
            self.dna.delete_room(room_id)
            return 200, {"ok": True, "status": "deleted"}
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

    @staticmethod
    def _estimate_tokens(*texts: Any) -> int:
        size = sum(len(str(text or "")) for text in texts)
        return max(1, size // 4)

    def _dna_drafts_list(self) -> Tuple[int, Dict[str, Any]]:
        from grid_core.dna_drafts import list_drafts

        drafts = list_drafts(dna_root=self.dna.root, config=self.config)
        return 200, {"ok": True, "drafts": drafts}

    def _dna_draft_detail(self, draft_id: str) -> Tuple[int, Dict[str, Any]]:
        from grid_core.dna_drafts import drafts_root, get_draft

        draft = get_draft(draft_id, dna_root=self.dna.root, config=self.config)
        if draft is None:
            return 404, {"ok": False, "error": "draft not found"}
        preview = ""
        try:
            skill_file = Path(drafts_root(self.dna.root, self.config)) / draft_id / draft["name"] / "SKILL.md"
            preview = skill_file.read_text(encoding="utf-8")[:12_000]
        except Exception:
            preview = ""
        return 200, {"ok": True, "draft": draft, "skill_md": preview}

    def _dna_draft_decision(
        self, draft_id: str, decision: str, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        from grid_core.dna_drafts import approve_draft, reject_draft

        if decision == "reject":
            result = reject_draft(
                draft_id,
                str(body.get("notes") or "").strip(),
                dna_root=self.dna.root,
                config=self.config,
            )
            return (200 if result.get("ok") else 400), result
        tools = getattr(self.runtime, "Tools", None)
        result = approve_draft(
            draft_id,
            tools,
            approver=str(body.get("approver") or "user"),
            dna_root=self.dna.root,
            config=self.config,
        )
        return (200 if result.get("ok") else 400), result

    def _dna_generations(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        root = HERE / "refs" / "dna" / "generations"
        if not root.exists():
            return rows
        for path in root.glob("*/genome.json"):
            try:
                genome = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(genome, dict):
                continue
            skill = genome.get("skill") or {}
            tests = genome.get("tests") or {}
            verification = genome.get("verification") or {}
            rows.append(
                {
                    "generation": genome.get("generation"),
                    "name": skill.get("name"),
                    "kind": skill.get("kind"),
                    "created_at": genome.get("created_at"),
                    "approver": genome.get("approver"),
                    "proposal_id": genome.get("proposal_id"),
                    "room_id": genome.get("room_id"),
                    "verification_ok": bool(verification.get("ok")),
                    "tests_ok": bool(tests.get("ok")),
                    "rolled_back": bool(genome.get("rolled_back")),
                    "parent": genome.get("parent", ""),
                    "path": str(path),
                }
            )
        rows.sort(key=lambda row: int(row.get("generation") or 0), reverse=True)
        return rows

    def _dna_diff(self, proposal_id: str) -> Tuple[int, Dict[str, Any]]:
        try:
            proposal = load_proposal(proposal_id)
        except Exception as exc:
            return 404, {"ok": False, "error": str(exc)}
        report = proposal.get("report") or {}
        if not isinstance(report, dict) or not report.get("ok"):
            return 400, {"ok": False, "error": "proposal has no valid report"}
        name = str(report.get("name") or "")
        package_root = Path(str(report.get("package_root") or ""))
        staging = proposal_dir(proposal_id)
        skills_root = HERE / "skills"
        files = report.get("files") or {}
        entries: List[Dict[str, Any]] = []
        total = 0
        for key in sorted(files):
            key = str(key)
            if key.startswith(f"{name}/"):
                rel = key.split("/", 1)[1]
                staged_path = package_root / rel
                applied_path = skills_root / name / rel
            elif key.startswith("../"):
                rel = key.split("/", 1)[1]
                staged_path = staging / rel
                applied_path = skills_root / rel
            else:
                continue
            try:
                new_text = staged_path.read_text(encoding="utf-8")
            except OSError:
                continue
            try:
                old_text = applied_path.read_text(encoding="utf-8")
            except OSError:
                old_text = ""
            diff = list(
                difflib.unified_diff(
                    old_text.splitlines(),
                    new_text.splitlines(),
                    fromfile=str(applied_path) if old_text else "/dev/null",
                    tofile=str(staged_path),
                    lineterm="",
                )
            )
            text = "\n".join(diff)
            total += len(text)
            if total > 240_000:
                entries.append(
                    {
                        "path": key,
                        "new": not bool(old_text),
                        "diff": "(diff truncated; package is large)",
                    }
                )
                break
            entries.append(
                {
                    "path": key,
                    "new": not bool(old_text),
                    "diff": text or "(no changes)",
                }
            )
        return 200, {
            "ok": True,
            "proposal_id": proposal_id,
            "name": name,
            "files": entries,
        }

    def _dna_events(self, handler, room_id: str, after: int) -> None:
        try:
            room, messages = self.dna.get_room(room_id, after)
        except DnaNotFound as exc:
            self._json(handler, 404, {"ok": False, "error": str(exc)})
            return
        except DnaError as exc:
            self._json(handler, 400, {"ok": False, "error": str(exc)})
            return
        handler.close_connection = True
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("Connection", "close")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()
        pending: "queue.Queue" = queue.Queue()

        def on_message(rid: str, message: Dict[str, Any]) -> None:
            if rid == room_id:
                pending.put(("message", message))

        def on_room(rid: str, value: Dict[str, Any]) -> None:
            if rid == room_id:
                pending.put(("room", value))

        self.dna.add_listener(on_message)
        self.dna.add_room_listener(on_room)
        try:
            self._sse_send(handler, "room", json.dumps({"room": room}))
            for message in messages:
                self._sse_send(handler, "message", json.dumps(message))
            last_ping = time.time()
            while not self.shutdown_event.is_set():
                try:
                    kind, payload = pending.get(timeout=5)
                except queue.Empty:
                    if time.time() - last_ping >= 15:
                        handler.wfile.write(b": ping\n\n")
                        handler.wfile.flush()
                        last_ping = time.time()
                    continue
                self._sse_send(
                    handler,
                    kind,
                    json.dumps(payload, ensure_ascii=False),
                )
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.dna.remove_listener(on_message)
            self.dna.remove_room_listener(on_room)

    @staticmethod
    def _sse_send(handler, event: str, data: str) -> None:
        raw = f"event: {event}\ndata: {data}\n\n".encode("utf-8")
        handler.wfile.write(raw)
        handler.wfile.flush()

    @staticmethod
    def _extract_propose(reply: str) -> str:
        match = re.search(r"(?im)\bPROPOSE:\s*([^\n]+)", str(reply or ""))
        return match.group(1).strip()[:1000] if match else ""

    @staticmethod
    def _gap_proposal_request(gap, proposal: str = "") -> str:
        meta = (gap or {}).get("meta") or {}
        fields = (
            ("Task", meta.get("task") or meta.get("trigger") or ""),
            ("Expected", meta.get("expected") or ""),
            ("Actual", meta.get("actual") or meta.get("evidence") or ""),
            ("Tool/command", meta.get("tool") or ""),
            ("Attempts", meta.get("attempts") or ""),
            ("Evidence", meta.get("evidence") or ""),
            (
                "Suggested help",
                meta.get("suggested_help") or meta.get("request") or "",
            ),
        )
        lines = ["Build a small skill to close this capability gap."]
        for label, value in fields:
            if value:
                lines.append(f"{label}: {value}")
        if proposal:
            lines.append(f"OpenCode's proposed skill: {proposal}")
        lines.append(
            "Keep the package small and testable. For a tool, include a "
            "passing test. Do not touch GRID core."
        )
        return "\n".join(lines)[:4000]

    def _run_opencode(
        self,
        command: List[str],
        timeout: int,
        stop_event: Optional[threading.Event] = None,
    ) -> subprocess.CompletedProcess:
        process = subprocess.Popen(
            command,
            cwd=str(HERE),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.time() + max(1, int(timeout))
        try:
            while process.poll() is None:
                if stop_event is not None and stop_event.is_set():
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    raise DnaError("stopped")
                if time.time() > deadline:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    raise subprocess.TimeoutExpired(command, timeout)
                time.sleep(0.2)
            stdout, stderr = process.communicate()
            return subprocess.CompletedProcess(
                command,
                process.returncode,
                stdout,
                stderr,
            )
        finally:
            if process.poll() is None:
                try:
                    process.kill()
                except Exception as exc:
                    note_swallowed(exc)

    def _opencode_wake_worker(
        self,
        room_id: str,
        prompt: str = "",
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        try:
            if stop_event is not None and stop_event.is_set():
                self.dna.add_message(
                    room_id, "system", "status", "Stopped before OpenCode started."
                )
                return
            _room, messages = self.dna.get_room(room_id, 0)
            if not prompt:
                latest = next(
                    (
                        message
                        for message in reversed(messages)
                        if message.get("sender") in ("user", "grid")
                        and message.get("kind") in ("chat", "question")
                    ),
                    None,
                )
                prompt = str((latest or {}).get("content") or "").strip()
            prompt = prompt.strip()
            if not prompt:
                raise RuntimeError("no room message to answer")
            completed = self._run_opencode(
                self._opencode_command(room_id, prompt),
                DNA_WAKE_TIMEOUT_SECONDS,
                stop_event,
            )
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout or "").strip()[-600:]
                raise RuntimeError(detail or f"opencode exited {completed.returncode}")
            reply = self._parse_opencode_reply(completed.stdout)
            if not reply:
                error_text = self._opencode_error(completed.stdout)
                raise RuntimeError(error_text or "OpenCode returned no text")
            if stop_event is not None and stop_event.is_set():
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    "Stopped; OpenCode's reply was discarded.",
                )
                return
            cleaner = getattr(self.runtime, "strip_markdown", None)
            if callable(cleaner):
                reply = cleaner(reply)
            self.dna.add_message(room_id, "opencode", "answer", reply)
            proposal_text = self._extract_propose(reply)
            if proposal_text:
                gap = next(
                    (
                        message
                        for message in reversed(messages)
                        if message.get("kind") == "gap"
                    ),
                    None,
                )
                meta = (gap or {}).get("meta") or {}
                if gap and not meta.get("complete", False):
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        "OpenCode proposed a skill from an incomplete gap; "
                        "ignored. Complete the gap report first.",
                    )
                else:
                    detailed = (
                        self._gap_proposal_request(gap, proposal_text)
                        if gap
                        else proposal_text
                    )
                    if gap:
                        self.dna.add_message(
                            room_id,
                            "grid",
                            "request",
                            "PROPOSAL REQUEST\n" + detailed[:4000],
                            {
                                "correlation": meta.get("correlation", ""),
                                "source": "gap",
                            },
                        )
                    code, payload = self._dna_propose(
                        room_id, {"request": detailed}, post_user=False
                    )
                    if code not in (200, 202):
                        self.dna.add_message(
                            room_id,
                            "system",
                            "status",
                            "OpenCode proposed a skill, but GRID could not "
                            "start it: "
                            + str(payload.get("error") or "unknown error"),
                        )
        except Exception as exc:
            try:
                if stop_event is not None and stop_event.is_set():
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        "OpenCode wake stopped.",
                    )
                else:
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        f"OpenCode wake failed: {exc}",
                    )
            except Exception as exc:
                note_swallowed(exc)
        finally:
            with self._dna_wake_lock:
                self._dna_wake_rooms.discard(room_id)
            self._set_idle_if_free(room_id)

    def _dna_gap(
        self,
        room_id: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        task = str(body.get("task") or body.get("trigger") or "").strip()[:500]
        expected = str(body.get("expected") or "").strip()[:2000]
        actual = str(
            body.get("actual") or body.get("evidence") or ""
        ).strip()[:4000]
        tool = str(body.get("tool") or "").strip()[:300]
        evidence = str(body.get("evidence") or actual).strip()[:4000]
        suggested = str(
            body.get("suggested_help") or body.get("request") or ""
        ).strip()[:2000]
        try:
            attempts = max(0, int(body.get("attempts") or 0))
        except (TypeError, ValueError):
            attempts = 0
        auto = bool(body.get("auto", False))
        wake = bool(body.get("wake", True))
        if not task:
            return 400, {
                "ok": False,
                "error": "task is required",
            }
        if auto and not self.dna_auto_gaps:
            return 200, {"ok": True, "skipped": "dna.auto_gaps is disabled"}
        try:
            self.dna.get_room(room_id, 0)
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

        missing = [
            label
            for label, value in (
                ("expected", expected),
                ("actual", actual),
                ("suggested help", suggested),
            )
            if not value
        ]
        complete = not missing

        now = time.time()
        key = hashlib.sha256(
            f"{room_id}\n{task}\n{expected}\n{actual}\n{tool}\n"
            f"{attempts}\n{evidence}\n{suggested}".lower().encode("utf-8")
        ).hexdigest()[:16]
        with self._dna_gap_lock:
            last = self._dna_gap_keys.get(key, 0)
            if now - last < self.dna_gap_cooldown:
                return 200, {
                    "ok": True,
                    "skipped": "duplicate gap within cooldown",
                    "correlation": key,
                }
            hourly = [
                value
                for value in self._dna_gap_times.get(room_id, [])
                if now - value < 3600
            ]
            if len(hourly) >= self.dna_gap_per_hour:
                self._dna_gap_times[room_id] = hourly
                return 200, {
                    "ok": True,
                    "skipped": "hourly gap budget reached",
                }
            daily = [
                value
                for value in self._dna_gap_day.get(room_id, [])
                if now - value < 86400
            ]
            if self.dna_gap_per_day and len(daily) >= self.dna_gap_per_day:
                self._dna_gap_day[room_id] = daily
                return 200, {
                    "ok": True,
                    "skipped": "daily gap budget reached",
                }
            hourly.append(now)
            daily.append(now)
            self._dna_gap_times[room_id] = hourly
            self._dna_gap_day[room_id] = daily
            self._dna_gap_keys[key] = now

        content = (
            f"CAPABILITY GAP\n"
            f"Task: {task}\n"
            f"Expected: {expected or '(missing)'}\n"
            f"Actual: {actual or '(missing)'}\n"
            f"Tool/command: {tool or '(not supplied)'}\n"
            f"Attempts: {attempts or '(not supplied)'}\n"
            f"Evidence: {evidence or '(missing)'}\n"
            f"Suggested help: {suggested or '(missing)'}"
        )
        message = self.dna.add_message(
            room_id,
            "grid",
            "gap",
            content,
            {
                "task": task,
                "expected": expected,
                "actual": actual,
                "tool": tool,
                "attempts": attempts,
                "evidence": evidence,
                "suggested_help": suggested,
                "complete": complete,
                "correlation": key,
                "auto": auto,
            },
        )
        draft_info = None
        if self.dna_auto_draft and complete:
            try:
                from grid_core.dna_drafts import maybe_draft_from_gaps

                draft = maybe_draft_from_gaps(
                    self.dna,
                    room_id,
                    message,
                    threshold=self.dna_draft_threshold,
                    config=self.config,
                )
                if draft and draft.get("status") == "pending_review":
                    draft_info = {
                        "id": draft.get("id"),
                        "name": draft.get("name"),
                        "status": draft.get("status"),
                    }
                    if draft.get("id") not in self._dna_notified_drafts:
                        self._dna_notified_drafts.add(draft["id"])
                        self.dna.add_message(
                            room_id,
                            "grid",
                            "status",
                            f"Auto-drafted DNA proposal {draft['id']} ({draft['name']}) "
                            "from repeated gaps — review and approve before adoption.",
                            {"draft_id": draft["id"], "draft_name": draft["name"]},
                        )
            except Exception:
                draft_info = None
        woke = False
        if wake and self.dna_wake_enabled:
            if complete:
                prompt = (
                    "CAPABILITY GAP | "
                    f"Task: {task} | Expected: {expected} | "
                    f"Actual: {actual} | "
                    f"Tool/command: {tool or '(not supplied)'} | "
                    f"Attempts: {attempts or '(not supplied)'} | "
                    f"Evidence: {evidence or '(missing)'} | "
                    f"Suggested help: {suggested} | "
                    "This is the structured gap report. Diagnose it now. "
                    "Do not ask for fields that are present. If an existing "
                    "tool or skill covers it, say which. If a new skill is "
                    "needed, include exactly one line: "
                    "PROPOSE: <short skill request>"
                )
            else:
                prompt = (
                    "CAPABILITY GAP (incomplete) | "
                    f"Task: {task} | "
                    f"Missing fields: {', '.join(missing)} | "
                    "This is an incomplete gap report. Ask for only the "
                    "missing fields. Do not propose a skill until the report "
                    "includes task, expected result, actual result and "
                    "suggested help."
                )
            woke = self._wake_opencode(room_id, prompt)
        if draft_info:
            return 202 if woke else 200, {
                "ok": True,
                "message_id": message.get("id"),
                "correlation": key,
                "complete": complete,
                "woke": woke,
                "draft": draft_info,
            }
        return 202 if woke else 200, {
            "ok": True,
            "message_id": message.get("id"),
            "correlation": key,
            "complete": complete,
            "woke": woke,
        }

    def _dna_propose(
        self,
        room_id: str,
        body: Dict[str, Any],
        post_user: bool = True,
    ) -> Tuple[int, Dict[str, Any]]:
        request = str(body.get("request") or "").strip()
        if not request:
            return 400, {"ok": False, "error": "request is required"}
        if len(request) > 4_000:
            return 400, {"ok": False, "error": "request is too large"}
        try:
            self.dna.get_room(room_id, 0)
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

        now = time.time()
        with self._dna_proposal_lock:
            if room_id in self._dna_proposals:
                return 409, {"ok": False, "error": "a proposal is already building in this room"}
            times = [
                value
                for value in self._dna_proposal_times.get(room_id, [])
                if now - value < 3600
            ]
            if len(times) >= DNA_PROPOSAL_PER_HOUR:
                return 429, {
                    "ok": False,
                    "error": "Level 2 proposal limit reached for this hour",
                }
            try:
                self.dna.consume_budget(
                    room_id,
                    turns=1,
                    tokens=self._estimate_tokens(request, 3000),
                )
            except DnaBudgetExceeded as exc:
                return 429, {"ok": False, "error": str(exc)}
            proposal_id = "prop-" + uuid.uuid4().hex[:12]
            staging = proposal_dir(proposal_id)
            staging.mkdir(parents=True, exist_ok=True)
            (staging / "REQUEST.md").write_text(
                f"# DNA Level 2 request\n\n{request}\n",
                encoding="utf-8",
            )
            save_proposal(
                {
                    "id": proposal_id,
                    "room_id": room_id,
                    "request": request,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "status": "building",
                    "report": None,
                }
            )
            times.append(now)
            self._dna_proposal_times[room_id] = times
            self._dna_proposals.add(room_id)
            stop_event = self._dna_stop_event(room_id, reset=True)

        if post_user:
            try:
                self.dna.add_message(
                    room_id,
                    "user",
                    "chat",
                    request,
                    {"proposal_request": proposal_id},
                )
            except Exception as exc:
                note_swallowed(exc)
        try:
            self.dna.set_status(room_id, "proposing")
        except Exception as exc:
            note_swallowed(exc)
        threading.Thread(
            target=self._dna_propose_worker,
            args=(room_id, proposal_id, request, stop_event),
            name=f"grid-dna-proposal-{proposal_id}",
            daemon=True,
        ).start()
        return 202, {
            "ok": True,
            "proposal_id": proposal_id,
            "status": "proposing",
        }

    def _dna_propose_worker(
        self,
        room_id: str,
        proposal_id: str,
        request: str,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        try:
            if stop_event is not None and stop_event.is_set():
                raise DnaError("stopped")
            staging = proposal_dir(proposal_id)
            base_prompt = (
                "Build a Level 2 GRID skill package in this staging directory:\n"
                f"{staging}\n\n"
                f"User request:\n{request}\n\n"
                "Create <name>/SKILL.md and <name>/manifest.json. Use "
                "kind=procedure unless executable code is required. For a tool, "
                "also create <name>.py with def run(input: str) -> str and "
                "<name>/tests/test_skill.py with a passing test. Tool names must "
                "use underscores; procedure names may use hyphens. Write only "
                "inside staging, do not touch GRID core, and do not run shell "
                "commands. Reply with the name and kind."
            )
            report = {"ok": False, "errors": ["builder did not run"]}
            attempts = 2
            for attempt in range(attempts):
                prompt = base_prompt
                if attempt:
                    errors = "; ".join(report.get("errors") or [])[:900]
                    tests = report.get("tests") or {}
                    output = str(tests.get("output") or "")[-1800:]
                    prompt = (
                        f"The package in {staging} failed GRID validation.\n"
                        f"Errors:\n{errors}\n\n"
                        f"Test output:\n{output}\n\n"
                        "Fix the existing files in place. Keep the same skill "
                        "name and kind. Make the tests correct and passing; do "
                        "not weaken them. Write only inside staging and do not "
                        "touch GRID core. Reply briefly."
                    )
                command = self._opencode_command(room_id, prompt, builder=True)
                completed = self._run_opencode(
                    command,
                    DNA_PROPOSAL_TIMEOUT_SECONDS,
                    stop_event,
                )
                if stop_event is not None and stop_event.is_set():
                    raise DnaError("stopped")
                if completed.returncode != 0:
                    detail = (
                        completed.stderr or completed.stdout or ""
                    ).strip()[-800:]
                    raise RuntimeError(
                        detail or f"opencode exited {completed.returncode}"
                    )
                error_text = self._opencode_error(completed.stdout)
                if error_text:
                    raise RuntimeError(error_text)
                report = validate_package(staging)
                report["attempts"] = attempt + 1
                if report.get("ok"):
                    break
                if attempt + 1 < attempts:
                    errors = "; ".join(report.get("errors") or [])[:500]
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        "Level 2 validation failed; asking OpenCode to repair: "
                        + (errors or "unknown error"),
                    )

            proposal = load_proposal(proposal_id)
            proposal["report"] = report
            proposal["validated_at"] = datetime.now().isoformat(timespec="seconds")
            if not report.get("ok"):
                proposal["status"] = "invalid"
                save_proposal(proposal)
                errors = "; ".join(report.get("errors") or [])[:900]
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    f"Level 2 proposal invalid: {errors}",
                )
                self.dna.set_status(room_id, "idle")
                return
            proposal["status"] = "proposed"
            save_proposal(proposal)
            tests = report.get("tests") or {}
            files = report.get("files") or {}
            file_list = sorted(str(path) for path in files)
            preview = ""
            package_root = report.get("package_root")
            if package_root:
                try:
                    preview = (
                        Path(package_root) / "SKILL.md"
                    ).read_text(encoding="utf-8")[:2500]
                except Exception:
                    preview = ""
            tests_label = (
                "pass"
                if tests.get("ok") and tests.get("ran")
                else ("none" if not tests.get("ran") else "fail")
            )
            repaired = int(report.get("attempts") or 1) > 1
            summary = (
                f"Level 2 proposal: {report['name']} ({report['kind']})\n"
                f"{report.get('description') or 'No description'}\n"
                f"Files: {len(files)} · tests: {tests_label}"
                + (" · repaired" if repaired else "")
            )
            self.dna.add_message(
                room_id,
                "opencode",
                "proposal",
                summary,
                {
                    "proposal_id": proposal_id,
                    "name": report.get("name"),
                    "kind": report.get("kind"),
                    "files": len(files),
                    "file_list": file_list,
                    "preview": preview,
                    "tests_ok": bool(tests.get("ok")),
                    "tests_ran": bool(tests.get("ran")),
                    "tests_output": str(tests.get("output") or "")[-4000:],
                    "errors": report.get("errors") or [],
                    "attempts": int(report.get("attempts") or 1),
                },
            )
            self.dna.set_status(room_id, "review")
        except Exception as exc:
            stopped = stop_event is not None and stop_event.is_set()
            try:
                proposal = load_proposal(proposal_id)
                proposal["status"] = "stopped" if stopped else "failed"
                proposal["error"] = str(exc)
                save_proposal(proposal)
            except Exception as exc:
                note_swallowed(exc)
            try:
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    "Level 2 builder stopped."
                    if stopped
                    else f"Level 2 builder failed: {exc}",
                )
                self.dna.set_status(room_id, "idle")
            except Exception as exc:
                note_swallowed(exc)
        finally:
            with self._dna_proposal_lock:
                self._dna_proposals.discard(room_id)
            with self._dna_stop_lock:
                self._dna_stops.pop(room_id, None)

    def _dna_decision(
        self,
        proposal_id: str,
        decision: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        decision = str(decision or "").strip().lower()
        if decision not in ("approve", "reject", "changes"):
            return 400, {"ok": False, "error": "invalid decision"}
        try:
            proposal = load_proposal(proposal_id)
        except Exception as exc:
            return 404, {"ok": False, "error": str(exc)}
        room_id = str(proposal.get("room_id") or "")
        if proposal.get("status") != "proposed":
            return 409, {
                "ok": False,
                "error": f"proposal is {proposal.get('status') or 'not ready'}",
            }
        if decision == "changes":
            notes = str(body.get("notes") or "").strip()[:4000]
            proposal["status"] = "changes_requested"
            proposal["decided_at"] = datetime.now().isoformat(timespec="seconds")
            proposal["change_notes"] = notes
            save_proposal(proposal)
            detail = "Changes requested for Level 2 proposal " + proposal_id
            if notes:
                detail += ":\n" + notes
            self.dna.add_message(
                room_id,
                "system",
                "changes",
                detail,
                {
                    "proposal_id": proposal_id,
                    "approved": False,
                    "changes_requested": True,
                    "notes": notes,
                },
            )
            self.dna.set_status(room_id, "changes_requested")
            return 200, {
                "ok": True,
                "status": "changes_requested",
                "proposal_id": proposal_id,
            }
        if decision == "reject":
            proposal["status"] = "rejected"
            proposal["decided_at"] = datetime.now().isoformat(timespec="seconds")
            save_proposal(proposal)
            self.dna.add_message(
                room_id,
                "system",
                "approval",
                f"Rejected Level 2 proposal {proposal_id}.",
                {"proposal_id": proposal_id, "approved": False},
            )
            self.dna.set_status(room_id, "rejected")
            return 200, {"ok": True, "status": "rejected"}

        report = proposal.get("report") or {}
        if not report.get("ok"):
            return 400, {"ok": False, "error": "proposal report is missing or invalid"}
        tools = getattr(self.runtime, "Tools", None)
        try:
            applied = apply_package(report, tools)
        except Exception as exc:
            return 400, {"ok": False, "error": f"apply failed: {exc}"}
        verification = verify_applied(report, tools)
        if not verification.get("ok"):
            remove_applied(report.get("name", ""), tools)
            proposal["status"] = "failed"
            proposal["verification"] = verification
            save_proposal(proposal)
            self.dna.add_message(
                room_id,
                "grid",
                "verification",
                "Verification failed; the skill was rolled back.\n"
                + "\n".join(verification.get("errors") or []),
                {"ok": False, "proposal_id": proposal_id},
            )
            self.dna.set_status(room_id, "failed")
            return 500, {"ok": False, "error": "verification failed"}
        approver = str(body.get("approver") or "user").strip() or "user"
        try:
            genome = write_genome(
                report,
                proposal_id,
                room_id,
                approver,
                applied,
                verification,
                tools=tools,
            )
        except Exception as exc:
            remove_applied(report.get("name", ""), tools)
            return 500, {"ok": False, "error": f"genome record failed: {exc}"}
        proposal["status"] = "adopted"
        proposal["decided_at"] = datetime.now().isoformat(timespec="seconds")
        proposal["approver"] = approver
        proposal["applied"] = applied
        proposal["verification"] = verification
        proposal["genome"] = genome
        save_proposal(proposal)
        self.dna.add_message(
            room_id,
            "system",
            "approval",
            f"Approved Level 2 proposal {proposal_id} ({report.get('name')}).",
            {"proposal_id": proposal_id, "approved": True},
        )
        self.dna.add_message(
            room_id,
            "grid",
            "verification",
            f"Verification passed. Generation {genome['generation']} recorded.",
            {
                "ok": True,
                "proposal_id": proposal_id,
                "generation": genome["generation"],
                "genome": genome.get("path"),
            },
        )
        self.dna.set_status(room_id, "adopted", genome["generation"])
        return 200, {
            "ok": True,
            "status": "adopted",
            "generation": genome["generation"],
            "genome": genome.get("path"),
        }
