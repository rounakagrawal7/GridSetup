"""Durable main-chat runs: persistence, replay, steering and approvals.

A main turn is stored as one JSON file under the API run directory. The
coordinator emits AG-UI events into the run ledger; reconnecting clients replay
missed events from their last sequence number and then follow live events.
Approval requests, queued steering and orchestrator checkpoints are persisted
with the run so a restarted host can resume waiting or interrupted work.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import copy
import json
import os
import queue
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
TERMINAL_STATUSES = {"completed", "error", "failed", "cancelled", "timeout"}
ACTIVE_STATUSES = {"queued", "running", "resuming", "waiting_approval"}
DEFAULT_MAX_EVENTS = 5000
DEFAULT_APPROVAL_TIMEOUT = 300.0


class MainRunError(RuntimeError):
    pass


def _now_ts() -> float:
    return time.time()


def _iso(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(float(ts)))
    except (TypeError, ValueError, OSError):
        return ""


def _json_copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def validate_run_id(run_id: str) -> str:
    clean = str(run_id or "").strip()
    if not RUN_ID_RE.match(clean):
        raise MainRunError(f"invalid runId: {run_id!r}")
    return clean


class MainRunStore:
    """Per-run JSON files with atomic writes and a process lock."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def path(self, run_id: str) -> Path:
        clean = validate_run_id(run_id)
        return self.directory / f"{clean}.json"

    def _read(self, path: Path) -> Optional[Dict[str, Any]]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict) or not data.get("run_id"):
            return None
        return data

    def _write(self, path: Path, data: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f"{path.name}.tmp-{uuid.uuid4().hex[:8]}")
        temp.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temp.replace(path)

    def create(self, run: Dict[str, Any]) -> Dict[str, Any]:
        run_id = validate_run_id(str(run.get("run_id") or ""))
        path = self.path(run_id)
        with self._lock:
            if path.exists() and self._read(path) is not None:
                raise MainRunError(f"run already exists: {run_id}")
            data = _json_copy(run)
            data["run_id"] = run_id
            self._write(path, data)
            return copy.deepcopy(data)

    def get(self, run_id: str) -> Optional[Dict[str, Any]]:
        try:
            path = self.path(run_id)
        except MainRunError:
            return None
        with self._lock:
            data = self._read(path)
            return copy.deepcopy(data) if data else None

    def mutate(
        self,
        run_id: str,
        mutator: Callable[[Dict[str, Any]], Any],
    ) -> Optional[Dict[str, Any]]:
        try:
            path = self.path(run_id)
        except MainRunError:
            return None
        with self._lock:
            data = self._read(path)
            if data is None:
                return None
            result = mutator(data)
            if result is False:
                return copy.deepcopy(data)
            now = _now_ts()
            data["updated_at"] = now
            data["updated_at_iso"] = _iso(now)
            self._write(path, data)
            return copy.deepcopy(data)

    def list(self, limit: int = 200) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        with self._lock:
            try:
                paths = sorted(self.directory.glob("*.json"))
            except OSError:
                return []
            for path in paths:
                data = self._read(path)
                if data:
                    rows.append(data)
        rows.sort(
            key=lambda row: float(row.get("updated_at") or 0),
            reverse=True,
        )
        return rows[: max(1, int(limit))]


def new_run_record(
    *,
    run_id: str,
    thread_id: str,
    prompt: str,
    display_prompt: str = "",
    incoming: Optional[List[Dict[str, Any]]] = None,
    client: str = "",
    model: str = "",
    backend: str = "",
) -> Dict[str, Any]:
    now = _now_ts()
    return {
        "run_id": run_id,
        "thread_id": thread_id,
        "prompt": str(prompt or ""),
        "display_prompt": str(display_prompt or prompt or ""),
        "incoming": _json_copy(incoming or []),
        "client": str(client or ""),
        "model": str(model or ""),
        "backend": str(backend or ""),
        "status": "queued",
        "created_at": now,
        "updated_at": now,
        "created_at_iso": _iso(now),
        "updated_at_iso": _iso(now),
        "started_at": 0.0,
        "finished_at": 0.0,
        "resume_count": 0,
        "seq": 0,
        "events": [],
        "steering": [],
        "steering_applied": [],
        "checkpoint": None,
        "approvals": {},
        "active_approval": "",
        "cancel_requested": False,
        "result": "",
        "display_text": "",
        "error": "",
    }


class MainRunManager:
    """Coordinates persistent run workers, event fan-out and approvals."""

    def __init__(
        self,
        directory: Path,
        runner: Callable[[str, threading.Event, bool], None],
        *,
        max_events: int = DEFAULT_MAX_EVENTS,
        approval_timeout: float = DEFAULT_APPROVAL_TIMEOUT,
    ):
        self.store = MainRunStore(Path(directory))
        self.runner = runner
        self.max_events = max(20, int(max_events))
        self.approval_timeout = max(1.0, float(approval_timeout))
        self._lock = threading.RLock()
        self._active: Dict[str, Dict[str, Any]] = {}
        self._subscribers: Dict[str, List[queue.Queue]] = {}
        self._waiters: Dict[str, threading.Event] = {}
        self._approval_index: Dict[str, str] = {}
        self._load_approval_index()

    # -- bookkeeping ---------------------------------------------------

    def _load_approval_index(self) -> None:
        for run in self.store.list(limit=10000):
            run_id = str(run.get("run_id") or "")
            approvals = run.get("approvals")
            if not run_id or not isinstance(approvals, dict):
                continue
            for approval_id in approvals:
                self._approval_index[str(approval_id)] = run_id

    def is_active(self, run_id: str) -> bool:
        with self._lock:
            active = self._active.get(run_id)
            return bool(active and active.get("thread") and active["thread"].is_alive())

    def summary(self, run: Dict[str, Any]) -> Dict[str, Any]:
        run_id = str(run.get("run_id") or "")
        steering = run.get("steering") if isinstance(run.get("steering"), list) else []
        approvals = run.get("approvals") if isinstance(run.get("approvals"), dict) else {}
        pending_approvals = [
            {
                "approvalId": aid,
                "tool": rec.get("tool", ""),
                "risk": rec.get("risk", ""),
                "input": rec.get("input", ""),
                "created_at": rec.get("created_at", 0),
            }
            for aid, rec in approvals.items()
            if isinstance(rec, dict) and rec.get("status") == "pending"
        ]
        return {
            "runId": run_id,
            "run_id": run_id,
            "threadId": str(run.get("thread_id") or ""),
            "thread_id": str(run.get("thread_id") or ""),
            "status": str(run.get("status") or ""),
            "active": self.is_active(run_id),
            "prompt": str(run.get("prompt") or "")[:4000],
            "displayPrompt": str(run.get("display_prompt") or "")[:4000],
            "display_prompt": str(run.get("display_prompt") or "")[:4000],
            "created_at": float(run.get("created_at") or 0),
            "updated_at": float(run.get("updated_at") or 0),
            "started_at": float(run.get("started_at") or 0),
            "finished_at": float(run.get("finished_at") or 0),
            "created_at_iso": str(run.get("created_at_iso") or ""),
            "updated_at_iso": str(run.get("updated_at_iso") or ""),
            "seq": int(run.get("seq") or 0),
            "steering_count": len(steering),
            "steering": [
                {
                    "id": str(item.get("id") or ""),
                    "text": str(item.get("text") or "")[:2000],
                    "created_at": item.get("created_at", 0),
                }
                for item in steering
                if isinstance(item, dict)
            ],
            "pending_approvals": pending_approvals,
            "active_approval": str(run.get("active_approval") or ""),
            "cancel_requested": bool(run.get("cancel_requested")),
            "resume_count": int(run.get("resume_count") or 0),
            "result": str(run.get("result") or "")[:4000],
            "display_text": str(run.get("display_text") or "")[:4000],
            "error": str(run.get("error") or "")[:2000],
            "model": str(run.get("model") or ""),
            "backend": str(run.get("backend") or ""),
        }

    def list_runs(
        self,
        *,
        active_only: bool = False,
        thread_id: str = "",
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        rows = []
        clean_thread = str(thread_id or "").strip()
        for run in self.store.list(limit=max(limit * 4, 200)):
            if clean_thread and str(run.get("thread_id") or "") != clean_thread:
                continue
            if active_only and (
                str(run.get("status") or "") in TERMINAL_STATUSES
                or str(run.get("status") or "") not in ACTIVE_STATUSES
            ):
                continue
            rows.append(self.summary(run))
            if len(rows) >= max(1, int(limit)):
                break
        return rows

    def latest_run_id(
        self,
        *,
        thread_id: str = "",
        active_only: bool = False,
    ) -> str:
        rows = self.list_runs(
            active_only=active_only,
            thread_id=thread_id,
            limit=1,
        )
        if rows:
            return str(rows[0].get("runId") or "")
        if active_only:
            rows = self.list_runs(active_only=False, thread_id=thread_id, limit=20)
            for row in rows:
                if row.get("active"):
                    return str(row.get("runId") or "")
        return ""

    # -- event fan-out -------------------------------------------------

    def _append_event_locked(
        self, run: Dict[str, Any], run_id: str, event: Dict[str, Any]
    ) -> Dict[str, Any]:
        seq = int(run.get("seq") or 0) + 1
        payload = _json_copy(event)
        payload["seq"] = seq
        payload.setdefault("timestamp", int(time.time() * 1000))
        events = list(run.get("events") or [])
        events.append(payload)
        if len(events) > self.max_events:
            events = events[-self.max_events :]
        run["events"] = events
        run["seq"] = seq
        now = _now_ts()
        run["updated_at"] = now
        run["updated_at_iso"] = _iso(now)
        return payload

    def _broadcast_locked(self, run_id: str, event: Dict[str, Any]) -> None:
        for subscriber in list(self._subscribers.get(run_id, [])):
            try:
                subscriber.put_nowait(copy.deepcopy(event))
            except Exception as exc:
                note_swallowed(exc, "main_runs.MainRunManager._broadcast_locked")

    def emit(self, run_id: str, event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            captured: Dict[str, Any] = {}

            def mutate(run: Dict[str, Any]) -> None:
                captured["event"] = self._append_event_locked(run, run_id, event)

            updated = self.store.mutate(run_id, mutate)
            if updated is None:
                return None
            payload = captured.get("event")
            if isinstance(payload, dict):
                self._broadcast_locked(run_id, payload)
                return copy.deepcopy(payload)
            return None

    def subscribe(
        self, run_id: str, after_seq: int = 0
    ) -> Tuple[Optional[queue.Queue], Optional[Dict[str, Any]], str]:
        with self._lock:
            run = self.store.get(run_id)
            if run is None:
                return None, None, "run not found"
            q: queue.Queue = queue.Queue()
            for event in run.get("events") or []:
                if not isinstance(event, dict):
                    continue
                try:
                    seq = int(event.get("seq") or 0)
                except (TypeError, ValueError):
                    seq = 0
                if seq > int(after_seq or 0):
                    q.put(copy.deepcopy(event))
            self._subscribers.setdefault(run_id, []).append(q)
            return q, self.summary(run), ""

    def unsubscribe(self, run_id: str, q: Optional[queue.Queue]) -> None:
        if q is None:
            return
        with self._lock:
            subscribers = self._subscribers.get(run_id)
            if not subscribers:
                return
            try:
                subscribers.remove(q)
            except ValueError:
                pass
            if not subscribers:
                self._subscribers.pop(run_id, None)

    # -- lifecycle -----------------------------------------------------

    def create_run(self, run: Dict[str, Any]) -> Dict[str, Any]:
        return self.store.create(run)

    def start_run(self, run_id: str, *, resume: bool = False) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        try:
            clean = validate_run_id(run_id)
        except MainRunError as exc:
            return False, str(exc), None
        with self._lock:
            existing = self.store.get(clean)
            if existing is None:
                return False, f"run not found: {clean}", None
            if clean in self._active and self._active[clean]["thread"].is_alive():
                return True, "", self.summary(existing)
            if str(existing.get("status") or "") in TERMINAL_STATUSES and not resume:
                return False, f"run is already {existing.get('status')}", self.summary(existing)
            cancel_event = threading.Event()
            active = {
                "cancel": cancel_event,
                "thread": None,
                "started_at": _now_ts(),
            }
            self._active[clean] = active

            def mutate(run: Dict[str, Any]) -> None:
                if run.get("cancel_requested"):
                    cancel_event.set()
                if resume:
                    run["resume_count"] = int(run.get("resume_count") or 0) + 1
                    run["status"] = "resuming"
                elif str(run.get("status") or "") in ("", "queued"):
                    run["status"] = "queued"
                if not float(run.get("started_at") or 0):
                    run["started_at"] = _now_ts()
                run["finished_at"] = 0.0

            updated = self.store.mutate(clean, mutate) or existing
            thread = threading.Thread(
                target=self._worker,
                args=(clean, cancel_event, bool(resume)),
                name=f"grid-main-run-{clean[-12:]}",
                daemon=True,
            )
            active["thread"] = thread
            thread.start()
            return True, "", self.summary(updated)

    def _worker(self, run_id: str, cancel_event: threading.Event, resume: bool) -> None:
        try:
            self.runner(run_id, cancel_event, resume)
        except Exception as exc:  # pragma: no cover - defensive
            run = self.store.get(run_id)
            if run is not None and str(run.get("status") or "") not in TERMINAL_STATUSES:
                try:
                    self.emit(
                        run_id,
                        {"type": "STEP_FINISHED", "stepName": "agent"},
                    )
                except Exception as exc:
                    note_swallowed(exc, "main_runs.MainRunManager._worker")
                self.finish_run(
                    run_id,
                    status="error",
                    error=f"{type(exc).__name__}: {exc}",
                    terminal_event={
                        "type": "RUN_ERROR",
                        "message": f"{type(exc).__name__}: {exc}",
                        "code": "grid_run_failed",
                    },
                )
        finally:
            with self._lock:
                active = self._active.get(run_id)
                if active and active.get("cancel") is cancel_event:
                    self._active.pop(run_id, None)
                # Wake any subscribers waiting on a run that disappeared.
                for q in list(self._subscribers.get(run_id, [])):
                    try:
                        q.put_nowait({"type": "_WAKE", "internal": True})
                    except Exception as exc:
                        note_swallowed(exc, "main_runs.MainRunManager._worker")

    def set_status(self, run_id: str, status: str, **fields: Any) -> Optional[Dict[str, Any]]:
        def mutate(run: Dict[str, Any]) -> None:
            run["status"] = str(status)
            for key, value in fields.items():
                run[key] = value

        with self._lock:
            return self.store.mutate(run_id, mutate)

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        result: str = "",
        display_text: str = "",
        error: str = "",
        terminal_event: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            captured: Dict[str, Any] = {}

            def mutate(run: Dict[str, Any]) -> None:
                run["status"] = str(status)
                if result:
                    run["result"] = str(result)[:20000]
                if display_text:
                    run["display_text"] = str(display_text)[:20000]
                if error:
                    run["error"] = str(error)[:4000]
                if status in ("completed", "cancelled", "timeout"):
                    run["error"] = str(error or "")
                run["finished_at"] = _now_ts()
                run["cancel_requested"] = False if status in TERMINAL_STATUSES else run.get("cancel_requested", False)
                run["active_approval"] = ""
                if terminal_event is not None:
                    captured["event"] = self._append_event_locked(
                        run, run_id, terminal_event
                    )
                else:
                    captured["event"] = None

            updated = self.store.mutate(run_id, mutate)
            if updated is None:
                return None
            event = captured.get("event")
            if isinstance(event, dict):
                self._broadcast_locked(run_id, event)
            return self.summary(updated)

    def save_checkpoint(self, run_id: str, state: Dict[str, Any]) -> bool:
        try:
            snapshot = _json_copy(state)
        except Exception:
            return False

        def mutate(run: Dict[str, Any]) -> None:
            run["checkpoint"] = snapshot

        with self._lock:
            updated = self.store.mutate(run_id, mutate)
            return updated is not None

    # -- steering ------------------------------------------------------

    def steer(self, run_id: str, text: str) -> Tuple[int, Dict[str, Any]]:
        clean = str(text or "").strip()
        if not clean:
            return 400, {"ok": False, "error": "steering text is required"}
        if len(clean) > 4000:
            return 400, {"ok": False, "error": "steering text is too long (max 4000 chars)"}
        try:
            rid = validate_run_id(run_id)
        except MainRunError as exc:
            return 400, {"ok": False, "error": str(exc)}
        with self._lock:
            run = self.store.get(rid)
            if run is None:
                return 404, {"ok": False, "error": f"run not found: {rid}"}
            if str(run.get("status") or "") in TERMINAL_STATUSES:
                return 409, {
                    "ok": False,
                    "error": f"run is already {run.get('status')}",
                    "runId": rid,
                    "status": run.get("status"),
                }
            item = {
                "id": f"steer_{uuid.uuid4().hex[:10]}",
                "text": clean,
                "created_at": _now_ts(),
            }

            def mutate(current: Dict[str, Any]) -> None:
                steering = current.get("steering")
                steering = list(steering) if isinstance(steering, list) else []
                steering.append(item)
                current["steering"] = steering

            updated = self.store.mutate(rid, mutate)
            if updated is None:
                return 404, {"ok": False, "error": f"run not found: {rid}"}
            from grid_core.audit import redact_text

            self.emit(
                rid,
                {
                    "type": "CUSTOM",
                    "name": "grid.steer_queued",
                    "value": {
                        "runId": rid,
                        "steerId": item["id"],
                        "text": redact_text(clean, limit=2000),
                        "pending": len(updated.get("steering") or []),
                    },
                },
            )
            pending = len(updated.get("steering") or [])
            return 200, {
                "ok": True,
                "runId": rid,
                "steerId": item["id"],
                "queued": item["text"],
                "pending": pending,
            }

    def consume_steering(self, run_id: str) -> List[str]:
        consumed: List[Dict[str, Any]] = []
        with self._lock:
            run = self.store.get(run_id)
            if run is None:
                return []
            steering = run.get("steering")
            if not isinstance(steering, list) or not steering:
                return []
            consumed = [item for item in steering if isinstance(item, dict)]

            def mutate(current: Dict[str, Any]) -> None:
                applied = current.get("steering_applied")
                applied = list(applied) if isinstance(applied, list) else []
                now = _now_ts()
                for item in consumed:
                    applied.append(
                        {
                            "id": str(item.get("id") or ""),
                            "text": str(item.get("text") or ""),
                            "created_at": item.get("created_at", 0),
                            "applied_at": now,
                        }
                    )
                current["steering_applied"] = applied[-100:]
                current["steering"] = []

            self.store.mutate(run_id, mutate)
            if consumed:
                self.emit(
                    run_id,
                    {
                        "type": "CUSTOM",
                        "name": "grid.steer_applied",
                        "value": {
                            "runId": run_id,
                            "items": [
                                {
                                    "steerId": str(item.get("id") or ""),
                                    "text": str(item.get("text") or ""),
                                }
                                for item in consumed
                            ],
                        },
                    },
                )
        return [str(item.get("text") or "") for item in consumed if item.get("text")]

    # -- approvals -----------------------------------------------------

    def request_approval(
        self,
        run_id: str,
        tool_name: str,
        tool_input: str,
        risk: str,
    ) -> str:
        import hashlib

        from grid_core.audit import redact_text

        tool = str(tool_name or "").strip()
        risk_label = str(risk or "").strip()
        input_hash = hashlib.sha256(str(tool_input or "").encode("utf-8")).hexdigest()
        approval_id = ""
        waiter: Optional[threading.Event] = None
        with self._lock:
            run = self.store.get(run_id)
            if run is None:
                return "no"
            approvals = run.get("approvals") if isinstance(run.get("approvals"), dict) else {}
            for aid, rec in approvals.items():
                if not isinstance(rec, dict):
                    continue
                if (
                    rec.get("tool") == tool
                    and rec.get("input_hash") == input_hash
                    and rec.get("risk") == risk_label
                    and (
                        rec.get("status") == "pending"
                        or (
                            rec.get("status") == "resolved"
                            and not rec.get("consumed")
                        )
                    )
                ):
                    approval_id = str(aid)
                    break
            if approval_id and str(approvals[approval_id].get("status")) == "resolved":
                decision = str(approvals[approval_id].get("decision") or "deny")

                def consume_resolved(current: Dict[str, Any]) -> None:
                    rec = (current.get("approvals") or {}).get(approval_id)
                    if isinstance(rec, dict):
                        rec["consumed"] = True
                    if current.get("active_approval") == approval_id:
                        current["active_approval"] = ""
                        if current.get("status") == "waiting_approval":
                            current["status"] = "running"

                self.store.mutate(run_id, consume_resolved)
                return "yes" if decision in ("approve", "always") else "no"
            if approval_id:
                waiter = self._waiters.get(approval_id)
                if waiter is None:
                    waiter = threading.Event()
                    self._waiters[approval_id] = waiter
            else:
                approval_id = f"apr_{uuid.uuid4().hex[:12]}"
                record = {
                    "approval_id": approval_id,
                    "tool": tool,
                    "input_hash": input_hash,
                    "input": redact_text(str(tool_input or ""), limit=2000),
                    "risk": risk_label,
                    "status": "pending",
                    "decision": "",
                    "always": False,
                    "created_at": _now_ts(),
                    "resolved_at": 0.0,
                    "consumed": False,
                }
                event = {
                    "type": "CUSTOM",
                    "name": "grid.approval_required",
                    "value": {
                        "approvalId": approval_id,
                        "runId": run_id,
                        "tool": tool,
                        "input": record["input"],
                        "risk": risk_label,
                    },
                }

                def mutate(current: Dict[str, Any]) -> None:
                    store_approvals = (
                        current.get("approvals")
                        if isinstance(current.get("approvals"), dict)
                        else {}
                    )
                    store_approvals[approval_id] = record
                    current["approvals"] = store_approvals
                    current["status"] = "waiting_approval"
                    current["active_approval"] = approval_id
                    self._append_event_locked(current, run_id, event)

                updated = self.store.mutate(run_id, mutate)
                if updated is None:
                    return "no"
                self._approval_index[approval_id] = run_id
                for ev in updated.get("events") or []:
                    if (
                        isinstance(ev, dict)
                        and ev.get("name") == "grid.approval_required"
                        and (ev.get("value") or {}).get("approvalId") == approval_id
                    ):
                        self._broadcast_locked(run_id, ev)
                        break
                waiter = threading.Event()
                self._waiters[approval_id] = waiter

        deadline = time.monotonic() + self.approval_timeout
        while not waiter.wait(timeout=0.2):
            if time.monotonic() >= deadline:
                break
        with self._lock:
            run = self.store.get(run_id)
            if run is None:
                self._waiters.pop(approval_id, None)
                return "no"
            approvals = run.get("approvals") if isinstance(run.get("approvals"), dict) else {}
            record = approvals.get(approval_id)
            if not isinstance(record, dict):
                self._waiters.pop(approval_id, None)
                return "no"
            if record.get("status") != "resolved":
                record = dict(record)
                record["status"] = "resolved"
                record["decision"] = "deny"
                record["resolved_at"] = _now_ts()

                def timeout_mutate(current: Dict[str, Any]) -> None:
                    current["approvals"][approval_id] = record
                    if current.get("active_approval") == approval_id:
                        current["active_approval"] = ""
                        if current.get("status") == "waiting_approval":
                            current["status"] = "running"

                self.store.mutate(run_id, timeout_mutate)
                self.emit(
                    run_id,
                    {
                        "type": "CUSTOM",
                        "name": "grid.approval_resolved",
                        "value": {
                            "approvalId": approval_id,
                            "runId": run_id,
                            "decision": "deny",
                            "timeout": True,
                        },
                    },
                )
            decision = str(record.get("decision") or "deny")

            def consume(current: Dict[str, Any]) -> None:
                rec = (current.get("approvals") or {}).get(approval_id)
                if isinstance(rec, dict):
                    rec["consumed"] = True
                if current.get("active_approval") == approval_id:
                    current["active_approval"] = ""
                    if current.get("status") == "waiting_approval":
                        current["status"] = "running"

            self.store.mutate(run_id, consume)
            self._waiters.pop(approval_id, None)
        return "yes" if decision in ("approve", "always") else "no"

    def resolve_approval(
        self, approval_id: str, decision: str
    ) -> Optional[Dict[str, Any]]:
        clean_decision = str(decision or "").strip().lower()
        if clean_decision not in ("approve", "deny", "always"):
            return None
        aid = str(approval_id or "").strip()
        if not aid:
            return None
        resume_run_id = ""
        tool_name = ""
        with self._lock:
            run_id = self._approval_index.get(aid)
            if not run_id:
                for candidate in self.store.list(limit=10000):
                    if isinstance(candidate.get("approvals"), dict) and aid in candidate["approvals"]:
                        run_id = str(candidate.get("run_id") or "")
                        break
            if not run_id:
                return None
            run = self.store.get(run_id)
            if run is None:
                return None
            approvals = run.get("approvals") if isinstance(run.get("approvals"), dict) else {}
            record = approvals.get(aid)
            if not isinstance(record, dict):
                return None
            tool_name = str(record.get("tool") or "")
            if record.get("status") == "resolved":
                return {
                    "ok": True,
                    "approvalId": aid,
                    "runId": run_id,
                    "decision": str(record.get("decision") or ""),
                    "requested_decision": clean_decision,
                    "duplicate": True,
                    "always": bool(record.get("always")),
                    "tool": tool_name,
                }
            resolved = "approve" if clean_decision == "always" else clean_decision
            active_waiter = self._waiters.get(aid)
            active_worker = self.is_active(run_id)
            event_payload: Dict[str, Any] = {}

            def mutate(current: Dict[str, Any]) -> None:
                rec = (current.get("approvals") or {}).get(aid)
                if not isinstance(rec, dict):
                    return
                rec["status"] = "resolved"
                rec["decision"] = resolved
                rec["always"] = clean_decision == "always"
                rec["resolved_at"] = _now_ts()
                if current.get("active_approval") == aid and active_worker:
                    current["active_approval"] = ""
                    if current.get("status") == "waiting_approval":
                        current["status"] = "running"
                event_payload["event"] = self._append_event_locked(
                    current,
                    run_id,
                    {
                        "type": "CUSTOM",
                        "name": "grid.approval_resolved",
                        "value": {
                            "approvalId": aid,
                            "runId": run_id,
                            "decision": clean_decision,
                            "tool": tool_name,
                        },
                    },
                )

            updated = self.store.mutate(run_id, mutate)
            if updated is None:
                return None
            event = event_payload.get("event")
            if isinstance(event, dict):
                self._broadcast_locked(run_id, event)
            waiter = active_waiter or self._waiters.get(aid)
            if waiter is not None:
                waiter.set()
            if not active_worker:
                resume_run_id = run_id
        if resume_run_id:
            self.start_run(resume_run_id, resume=True)
        return {
            "ok": True,
            "approvalId": aid,
            "runId": run_id,
            "decision": clean_decision,
            "resolved_decision": resolved,
            "duplicate": False,
            "always": clean_decision == "always",
            "tool": tool_name,
        }

    # -- cancel / restart ---------------------------------------------

    def cancel_run(self, run_id: str) -> Tuple[int, Dict[str, Any]]:
        try:
            rid = validate_run_id(run_id)
        except MainRunError as exc:
            return 400, {"ok": False, "error": str(exc)}
        with self._lock:
            run = self.store.get(rid)
            if run is None:
                return 404, {"ok": False, "error": f"run not found: {rid}"}
            status = str(run.get("status") or "")
            if status in TERMINAL_STATUSES:
                return 200, {
                    "ok": True,
                    "runId": rid,
                    "cancelled": False,
                    "status": status,
                }
            active = self._active.get(rid)
            active_worker = bool(
                active and active.get("thread") and active["thread"].is_alive()
            )
            active_approval = str(run.get("active_approval") or "")
            approval_payload: Dict[str, Any] = {}

            def mutate(current: Dict[str, Any]) -> None:
                current["cancel_requested"] = True
                if not active_worker and current.get("status") == "queued":
                    current["status"] = "cancelled"
                    current["finished_at"] = _now_ts()
                if active_approval:
                    rec = (current.get("approvals") or {}).get(active_approval)
                    if isinstance(rec, dict) and rec.get("status") == "pending":
                        rec["status"] = "resolved"
                        rec["decision"] = "deny"
                        rec["resolved_at"] = _now_ts()
                        current["active_approval"] = ""
                        if current.get("status") == "waiting_approval":
                            current["status"] = "running" if active_worker else "cancelled"
                            if not active_worker:
                                current["finished_at"] = _now_ts()
                        approval_payload["event"] = self._append_event_locked(
                            current,
                            rid,
                            {
                                "type": "CUSTOM",
                                "name": "grid.approval_resolved",
                                "value": {
                                    "approvalId": active_approval,
                                    "runId": rid,
                                    "decision": "deny",
                                    "cancel": True,
                                },
                            },
                        )

            updated = self.store.mutate(rid, mutate)
            if updated is None:
                return 404, {"ok": False, "error": f"run not found: {rid}"}
            if active_approval:
                event = approval_payload.get("event")
                if isinstance(event, dict):
                    self._broadcast_locked(rid, event)
                waiter = self._waiters.get(active_approval)
                if waiter is not None:
                    waiter.set()
            if active is not None:
                active["cancel"].set()
                self.emit(
                    rid,
                    {
                        "type": "CUSTOM",
                        "name": "grid.cancel_requested",
                        "value": {"runId": rid},
                    },
                )
                return 202, {
                    "ok": True,
                    "runId": rid,
                    "cancelled": True,
                    "status": "cancelling",
                }
            if not active_worker:
                finished = self.finish_run(
                    rid,
                    status="cancelled",
                    result="[Cancelled by user]",
                    terminal_event={
                        "type": "RUN_FINISHED",
                        "threadId": str(updated.get("thread_id") or ""),
                        "runId": rid,
                        "outcome": {"type": "cancelled"},
                    },
                )
                return 200, {
                    "ok": True,
                    "runId": rid,
                    "cancelled": True,
                    "status": "cancelled",
                    "run": finished,
                }
            return 202, {
                "ok": True,
                "runId": rid,
                "cancelled": True,
                "status": "cancelling",
            }

    def resume_pending(self) -> Dict[str, Any]:
        started: List[str] = []
        waiting: List[str] = []
        errors: List[Dict[str, str]] = []
        for run in self.store.list(limit=10000):
            run_id = str(run.get("run_id") or "")
            if not run_id:
                continue
            status = str(run.get("status") or "")
            if status in TERMINAL_STATUSES:
                continue
            if self.is_active(run_id):
                continue
            if run.get("cancel_requested"):
                self.finish_run(
                    run_id,
                    status="cancelled",
                    result="[Cancelled by user]",
                    terminal_event={
                        "type": "RUN_FINISHED",
                        "threadId": str(run.get("thread_id") or ""),
                        "runId": run_id,
                        "outcome": {"type": "cancelled"},
                    },
                )
                continue
            if status == "waiting_approval":
                active_approval = str(run.get("active_approval") or "")
                record = (run.get("approvals") or {}).get(active_approval)
                if isinstance(record, dict) and record.get("status") == "pending":
                    waiting.append(run_id)
                    continue
                if (
                    isinstance(record, dict)
                    and record.get("status") == "resolved"
                    and record.get("consumed")
                    and not self._pending_calls(run)
                ):
                    # Approval was consumed but the worker died before moving on.
                    pass
            ok, error, _summary = self.start_run(run_id, resume=True)
            if ok:
                started.append(run_id)
            else:
                errors.append({"runId": run_id, "error": error})
        return {"ok": True, "started": started, "waiting": waiting, "errors": errors}

    @staticmethod
    def _pending_calls(run: Dict[str, Any]) -> List[Any]:
        checkpoint = run.get("checkpoint")
        if isinstance(checkpoint, dict):
            calls = checkpoint.get("pending_calls")
            if isinstance(calls, list):
                return calls
        return []

    def shutdown(self, cancel_active: bool = False) -> None:
        with self._lock:
            active_ids = list(self._active)
        if cancel_active:
            for run_id in active_ids:
                try:
                    self.cancel_run(run_id)
                except Exception as exc:
                    note_swallowed(exc, "main_runs.MainRunManager.shutdown")
        with self._lock:
            self._subscribers.clear()
            self._waiters.clear()
