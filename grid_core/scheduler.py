"""Scheduled prompts and delivery for GRID.

A schedule stores a prompt plus a friendly ``when`` phrase. Jobs are persisted
to a local JSON file (``run/schedules.json`` by default) and executed by a
lightweight daemon thread owned by the API host. Each job can deliver its reply
through any configured gateway channel, or stay local.

Supported ``when`` formats:

* ``in 10m``, ``in 2 hours``, ``in 1d`` (one-shot)
* ``2026-12-18 09:00`` / ``2026-12-18T09:00`` / ``tomorrow 08:30`` (one-shot)
* ``daily 09:00`` / ``every day at 9:30am`` (repeats daily)
* ``weekly monday 09:00`` / ``every fri at 17:00`` (repeats weekly)
* ``every 30m`` / ``every 2 hours`` (fixed interval)

All arithmetic uses the machine's local timezone. No network calls happen
unless a job is due and a delivery channel was requested.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import json
import re
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

WEEKDAYS = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tues": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}
MAX_PROMPT_CHARS = 4000
MAX_RESULT_CHARS = 1200
MAX_JOBS = 500
BUILTIN_CHANNELS = {
    "telegram",
    "slack",
    "discord",
    "webhook",
    "whatsapp",
    "signal",
    "teams",
    "matrix",
    "homeassistant",
    "imessage",
    "googlechat",
    "feishu",
    "line",
    "sms",
    "irc",
    "local",
}


def _schedule_channel_names() -> set:
    names = set(BUILTIN_CHANNELS)
    try:
        from grid_core.channels import channel_adapter_names

        names.update(channel_adapter_names())
    except Exception as exc:
        note_swallowed(exc, "scheduler._schedule_channel_names")
    return names


class ScheduleError(ValueError):
    """Raised when a schedule phrase or job is invalid."""


def _parse_clock(text: str) -> Tuple[int, int]:
    raw = str(text or "").strip().lower().replace(".", "")
    match = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", raw)
    if not match:
        raise ScheduleError(f"could not read time '{text}' (use e.g. 09:00 or 9:30pm)")
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = match.group(3)
    if minute > 59:
        raise ScheduleError(f"invalid minute in '{text}'")
    if meridiem:
        if hour < 1 or hour > 12:
            raise ScheduleError(f"invalid hour in '{text}'")
        if meridiem == "am":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
    elif hour > 23:
        raise ScheduleError(f"invalid hour in '{text}'")
    return hour, minute


def _next_daily(now: datetime, hour: int, minute: int) -> float:
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate.timestamp()


def _next_weekly(now: datetime, weekday: int, hour: int, minute: int) -> float:
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    days_ahead = (weekday - candidate.weekday()) % 7
    candidate += timedelta(days=days_ahead)
    if candidate <= now:
        candidate += timedelta(days=7)
    return candidate.timestamp()


def _parse_duration(text: str) -> int:
    raw = str(text or "").strip().lower()
    match = re.match(
        r"^(?:every\s+)?(\d+)\s*(s|sec|secs|seconds?|m|min|mins|minutes?|h|hr|hrs|hours?|d|day|days|w|week|weeks)$",
        raw,
    )
    if not match:
        raise ScheduleError(
            f"could not read interval '{text}' (use e.g. in 10m or every 2h)"
        )
    amount = int(match.group(1))
    unit = match.group(2)
    if amount <= 0:
        raise ScheduleError("interval must be greater than zero")
    multipliers = {
        "s": 1,
        "sec": 1,
        "secs": 1,
        "second": 1,
        "seconds": 1,
        "m": 60,
        "min": 60,
        "mins": 60,
        "minute": 60,
        "minutes": 60,
        "h": 3600,
        "hr": 3600,
        "hrs": 3600,
        "hour": 3600,
        "hours": 3600,
        "d": 86400,
        "day": 86400,
        "days": 86400,
        "w": 604800,
        "week": 604800,
        "weeks": 604800,
    }
    seconds = amount * multipliers[unit]
    return max(1, seconds)


def parse_when(text: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Parse a human schedule phrase into a normalized schedule rule."""
    now = now or datetime.now()
    raw = " ".join(str(text or "").strip().lower().split())
    if not raw:
        raise ScheduleError("when is required (e.g. in 10m, daily 09:00)")

    # One-shot relative: "in 10m" / "in 2 hours"
    if raw.startswith("in "):
        seconds = _parse_duration(raw[3:])
        return {
            "kind": "once",
            "label": f"once in {text.strip()[3:].strip()}",
            "next_run": now.timestamp() + seconds,
        }

    # Interval: "every 30m" / "every 2 hours"
    if raw.startswith("every "):
        rest = raw[6:].strip()
        weekday_match = re.match(
            r"^([a-z]+)\s+(?:at\s+)?(.+)$", rest
        )
        if weekday_match and weekday_match.group(1) in WEEKDAYS:
            weekday = WEEKDAYS[weekday_match.group(1)]
            hour, minute = _parse_clock(weekday_match.group(2))
            return {
                "kind": "weekly",
                "weekday": weekday,
                "time": f"{hour:02d}:{minute:02d}",
                "label": f"weekly {weekday_match.group(1)} at {hour:02d}:{minute:02d}",
                "next_run": _next_weekly(now, weekday, hour, minute),
            }
        if rest.startswith("day"):
            clock = rest[3:].strip()
            if clock.startswith("at "):
                clock = clock[3:].strip()
            hour, minute = _parse_clock(clock)
            return {
                "kind": "daily",
                "time": f"{hour:02d}:{minute:02d}",
                "label": f"daily at {hour:02d}:{minute:02d}",
                "next_run": _next_daily(now, hour, minute),
            }
        seconds = _parse_duration(rest)
        return {
            "kind": "interval",
            "every_seconds": seconds,
            "label": f"every {_human_interval(seconds)}",
            "next_run": now.timestamp() + seconds,
        }

    if raw.startswith("daily ") or raw.startswith("everyday "):
        clock = raw.split(" ", 1)[1].strip()
        if clock.startswith("at "):
            clock = clock[3:].strip()
        hour, minute = _parse_clock(clock)
        return {
            "kind": "daily",
            "time": f"{hour:02d}:{minute:02d}",
            "label": f"daily at {hour:02d}:{minute:02d}",
            "next_run": _next_daily(now, hour, minute),
        }

    if raw.startswith("weekly ") or raw.startswith("every week "):
        rest = (
            raw[len("weekly "):]
            if raw.startswith("weekly ")
            else raw[len("every week "):]
        )
        parts = rest.split(None, 1)
        if len(parts) != 2 or parts[0] not in WEEKDAYS:
            raise ScheduleError("weekly needs a weekday and time (e.g. weekly monday 09:00)")
        weekday = WEEKDAYS[parts[0]]
        clock = parts[1].strip()
        if clock.startswith("at "):
            clock = clock[3:].strip()
        hour, minute = _parse_clock(clock)
        return {
            "kind": "weekly",
            "weekday": weekday,
            "time": f"{hour:02d}:{minute:02d}",
            "label": f"weekly {parts[0]} at {hour:02d}:{minute:02d}",
            "next_run": _next_weekly(now, weekday, hour, minute),
        }

    # Absolute datetimes.
    if raw.startswith("tomorrow "):
        clock = raw[len("tomorrow "):].strip()
        hour, minute = _parse_clock(clock)
        base = (now + timedelta(days=1)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        return {
            "kind": "once",
            "label": base.strftime("%Y-%m-%d %H:%M"),
            "next_run": base.timestamp(),
        }
    if raw.startswith("today "):
        clock = raw[len("today "):].strip()
        hour, minute = _parse_clock(clock)
        base = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if base <= now:
            raise ScheduleError("time has already passed today")
        return {
            "kind": "once",
            "label": base.strftime("%Y-%m-%d %H:%M"),
            "next_run": base.timestamp(),
        }
    iso_match = re.match(
        r"^(\d{4})-(\d{2})-(\d{2})(?:[t ](\d{1,2}):(\d{2})(?::(\d{2}))?)?$", raw
    )
    if iso_match:
        year = int(iso_match.group(1))
        month = int(iso_match.group(2))
        day = int(iso_match.group(3))
        hour = int(iso_match.group(4) or 9)
        minute = int(iso_match.group(5) or 0)
        second = int(iso_match.group(6) or 0)
        try:
            target = datetime(year, month, day, hour, minute, second)
        except ValueError as exc:
            raise ScheduleError(f"invalid date/time: {exc}") from exc
        if target <= now:
            raise ScheduleError("scheduled time is in the past")
        return {
            "kind": "once",
            "label": target.strftime("%Y-%m-%d %H:%M"),
            "next_run": target.timestamp(),
        }

    raise ScheduleError(
        "could not read when; try 'in 10m', '2026-12-18 09:00', "
        "'daily 09:00', 'weekly monday 09:00' or 'every 2h'"
    )


def _human_interval(seconds: int) -> str:
    if seconds % 86400 == 0:
        return f"{seconds // 86400}d"
    if seconds % 3600 == 0:
        return f"{seconds // 3600}h"
    if seconds % 60 == 0:
        return f"{seconds // 60}m"
    return f"{seconds}s"


def _round_trip(schedule: Dict[str, Any], now_ts: float) -> float:
    now = datetime.fromtimestamp(now_ts)
    kind = schedule.get("kind")
    if kind == "daily":
        hour, minute = _parse_clock(schedule.get("time") or "09:00")
        return _next_daily(now, hour, minute)
    if kind == "weekly":
        weekday = int(schedule.get("weekday") or 0)
        hour, minute = _parse_clock(schedule.get("time") or "09:00")
        return _next_weekly(now, weekday, hour, minute)
    if kind == "interval":
        seconds = max(1, int(schedule.get("every_seconds") or 3600))
        return now_ts + seconds
    return 0.0


class ScheduleStore:
    """Persistent schedule list with a polling worker thread."""

    def __init__(
        self,
        path: Path,
        runner: Optional[Callable[[Dict[str, Any]], str]] = None,
        poll_interval: float = 5.0,
        now: Optional[Callable[[], float]] = None,
        retry_delay: float = 30.0,
        max_retries: int = 1,
    ):
        self.path = Path(path)
        self.runner = runner
        self.poll_interval = max(0.2, float(poll_interval))
        self.retry_delay = max(1.0, float(retry_delay))
        self.max_retries = max(0, min(3, int(max_retries)))
        self._now = now or time.time
        self._lock = threading.RLock()
        self._jobs: List[Dict[str, Any]] = []
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._last_error = ""
        self._in_flight: set[str] = set()
        self._in_flight_lock = threading.Lock()
        self._load()

    # -- persistence -------------------------------------------------------
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self._last_error = f"could not read schedule store: {exc}"
            return
        items = data.get("items") if isinstance(data, dict) else data
        if isinstance(items, list):
            self._jobs = [item for item in items if isinstance(item, dict) and item.get("id")]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "items": self._jobs}
        partial = self.path.with_suffix(self.path.suffix + ".tmp")
        partial.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        partial.replace(self.path)

    @staticmethod
    def _copy(job: Dict[str, Any]) -> Dict[str, Any]:
        return json.loads(json.dumps(job))

    # -- CRUD --------------------------------------------------------------
    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = [self._copy(job) for job in self._jobs]
        rows.sort(key=lambda job: (float(job.get("next_run") or 0), str(job.get("id"))))
        return rows

    def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            for job in self._jobs:
                if job.get("id") == job_id:
                    return self._copy(job)
        return None

    def add(
        self,
        prompt: str,
        when: str,
        channel: str = "",
        recipient: str = "",
        source: str = "",
        now_ts: Optional[float] = None,
        title: str = "",
    ) -> Dict[str, Any]:
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            raise ScheduleError("prompt is required")
        if len(clean_prompt) > MAX_PROMPT_CHARS:
            raise ScheduleError(f"prompt is too long (max {MAX_PROMPT_CHARS} chars)")
        now_ts = self._now() if now_ts is None else float(now_ts)
        parsed = parse_when(when, now=datetime.fromtimestamp(now_ts))
        clean_channel = str(channel or "").strip().lower() or "local"
        if clean_channel in ("none", "-"):
            clean_channel = "local"
        if clean_channel != "local" and not re.match(r"^[a-z][a-z0-9_-]{1,30}$", clean_channel):
            raise ScheduleError("invalid delivery channel")
        clean_title = " ".join(str(title or "").split())[:80]
        if not clean_title:
            clean_title = " ".join(clean_prompt.split())[:60]
        job = {
            "id": f"sch_{uuid.uuid4().hex[:10]}",
            "prompt": clean_prompt,
            "title": clean_title,
            "channel": clean_channel,
            "recipient": str(recipient or "").strip()[:200],
            "when": " ".join(str(when or "").strip().split()),
            "kind": parsed["kind"],
            "time": parsed.get("time", ""),
            "weekday": parsed.get("weekday"),
            "every_seconds": parsed.get("every_seconds", 0),
            "next_run": float(parsed["next_run"]),
            "label": parsed["label"],
            "enabled": True,
            "completed": False,
            "created_at": now_ts,
            "source": str(source or "")[:80],
            "runs": 0,
            "last_run": 0.0,
            "last_result": "",
            "last_error": "",
            "retry_at": 0.0,
            "retry_count": 0,
            "retry_pending": False,
        }
        with self._lock:
            if len(self._jobs) >= MAX_JOBS:
                raise ScheduleError(f"schedule limit reached ({MAX_JOBS} jobs)")
            self._jobs.append(job)
            self._save()
        self._wake.set()
        return self._copy(job)

    def update(self, job_id: str, action: str) -> Dict[str, Any]:
        with self._lock:
            job = next((item for item in self._jobs if item.get("id") == job_id), None)
            if job is None:
                raise ScheduleError(f"schedule not found: {job_id}")
            if action == "pause":
                job["enabled"] = False
            elif action == "resume":
                if job.get("completed"):
                    raise ScheduleError("completed schedules cannot be resumed")
                job["enabled"] = True
                now_ts = self._now()
                if not float(job.get("next_run") or 0):
                    job["next_run"] = (
                        now_ts
                        if job.get("kind") == "once"
                        else _round_trip(job, now_ts)
                    )
                elif (
                    job.get("kind") != "once"
                    and float(job.get("next_run") or 0) <= now_ts
                ):
                    job["next_run"] = _round_trip(job, now_ts)
            elif action == "remove":
                self._jobs = [item for item in self._jobs if item.get("id") != job_id]
                self._save()
                return {"ok": True, "removed": job_id}
            else:
                raise ScheduleError(f"unknown schedule action: {action}")
            self._save()
            return self._copy(job)

    def remove(self, job_id: str) -> bool:
        with self._lock:
            before = len(self._jobs)
            self._jobs = [item for item in self._jobs if item.get("id") != job_id]
            if len(self._jobs) == before:
                return False
            self._save()
            return True

    # -- execution ---------------------------------------------------------
    def due_ids(self, now_ts: Optional[float] = None) -> List[str]:
        now_ts = self._now() if now_ts is None else float(now_ts)
        with self._lock:
            return [
                str(job["id"])
                for job in self._jobs
                if job.get("enabled")
                and not job.get("completed")
                and str(job.get("id")) not in self._in_flight
                and (
                    (
                        float(job.get("next_run") or 0) > 0
                        and float(job.get("next_run") or 0) <= now_ts
                    )
                    or (
                        bool(job.get("retry_pending"))
                        and float(job.get("retry_at") or 0) > 0
                        and float(job.get("retry_at") or 0) <= now_ts
                    )
                )
            ]

    def edit(
        self,
        job_id: str,
        *,
        prompt: Optional[str] = None,
        when: Optional[str] = None,
        title: Optional[str] = None,
        channel: Optional[str] = None,
        recipient: Optional[str] = None,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Edit a job atomically without double-firing an in-flight run."""
        now_ts = self._now() if now_ts is None else float(now_ts)
        with self._lock:
            job = next((item for item in self._jobs if item.get("id") == job_id), None)
            if job is None:
                raise ScheduleError(f"schedule not found: {job_id}")
            if job.get("completed"):
                raise ScheduleError("completed schedules cannot be edited")
            if prompt is not None:
                clean = str(prompt).strip()
                if not clean:
                    raise ScheduleError("prompt is required")
                if len(clean) > MAX_PROMPT_CHARS:
                    raise ScheduleError(f"prompt is too long (max {MAX_PROMPT_CHARS} chars)")
                job["prompt"] = clean
                if title is None:
                    job["title"] = " ".join(clean.split())[:60]
            if title is not None:
                job["title"] = " ".join(str(title).split())[:80]
            if when is not None:
                parsed = parse_when(when, now=datetime.fromtimestamp(now_ts))
                job.update(
                    {
                        "when": " ".join(str(when).strip().split()),
                        "kind": parsed["kind"],
                        "time": parsed.get("time", ""),
                        "weekday": parsed.get("weekday"),
                        "every_seconds": parsed.get("every_seconds", 0),
                        "next_run": float(parsed["next_run"]),
                        "label": parsed["label"],
                    }
                )
            if channel is not None:
                clean_channel = str(channel).strip().lower() or "local"
                if clean_channel in ("none", "-"):
                    clean_channel = "local"
                if clean_channel != "local" and not re.match(
                    r"^[a-z][a-z0-9_-]{1,30}$", clean_channel
                ):
                    raise ScheduleError("invalid delivery channel")
                job["channel"] = clean_channel
            if recipient is not None:
                job["recipient"] = str(recipient).strip()[:200]
            job["retry_at"] = 0.0
            job["retry_count"] = 0
            job["retry_pending"] = False
            job["last_error"] = ""
            self._save()
            return self._copy(job)

    def execute(self, job_id: str, now_ts: Optional[float] = None) -> Dict[str, Any]:
        """Run one job once and persist the outcome / retry / next run."""
        now_ts = self._now() if now_ts is None else float(now_ts)
        with self._lock:
            job = next((item for item in self._jobs if item.get("id") == job_id), None)
            if job is None:
                raise ScheduleError(f"schedule not found: {job_id}")
            snapshot = self._copy(job)
        with self._in_flight_lock:
            if job_id in self._in_flight:
                return {
                    **snapshot,
                    "ok": False,
                    "error": "schedule is already running",
                }
            self._in_flight.add(job_id)
        result_text = ""
        error = ""
        try:
            try:
                if not callable(self.runner):
                    raise ScheduleError("no schedule runner is attached")
                result_text = str(self.runner(snapshot) or "")
            except Exception as exc:
                error = str(exc) or exc.__class__.__name__
            with self._lock:
                job = next((item for item in self._jobs if item.get("id") == job_id), None)
                if job is None:
                    return {"ok": False, "error": "schedule was removed while running"}
                if job.get("completed"):
                    return self._copy(job)
                job["runs"] = int(job.get("runs") or 0) + 1
                job["last_run"] = now_ts
                job["last_result"] = result_text[:MAX_RESULT_CHARS]
                job["last_error"] = error[:500]
                if error and int(job.get("retry_count") or 0) < self.max_retries:
                    job["retry_count"] = int(job.get("retry_count") or 0) + 1
                    job["retry_pending"] = True
                    job["retry_at"] = now_ts + self.retry_delay
                    if job.get("kind") != "once":
                        job["next_run"] = _round_trip(job, now_ts)
                    self._save()
                    return self._copy(job)
                job["retry_at"] = 0.0
                job["retry_pending"] = False
                if not error:
                    job["retry_count"] = 0
                if job.get("kind") == "once":
                    job["enabled"] = False
                    job["completed"] = True
                    job["next_run"] = 0.0
                else:
                    job["next_run"] = _round_trip(job, now_ts)
                self._save()
                return self._copy(job)
        finally:
            with self._in_flight_lock:
                self._in_flight.discard(job_id)

    def run_due(self, now_ts: Optional[float] = None) -> int:
        count = 0
        for job_id in self.due_ids(now_ts):
            self.execute(job_id, now_ts=now_ts)
            count += 1
        return count

    def run_async(self, job_id: str) -> threading.Thread:
        self.get_checked(job_id)
        thread = threading.Thread(
            target=self.execute,
            args=(job_id,),
            name=f"grid-schedule-{job_id}",
            daemon=True,
        )
        thread.start()
        return thread

    def get_checked(self, job_id: str) -> Dict[str, Any]:
        job = self.get(job_id)
        if job is None:
            raise ScheduleError(f"schedule not found: {job_id}")
        return job

    # -- worker thread -----------------------------------------------------
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="grid-scheduler", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_due()
            except Exception as exc:  # keep the worker alive
                self._last_error = str(exc)
            self._wake.wait(self.poll_interval)
            self._wake.clear()

    def status(self) -> Dict[str, Any]:
        jobs = self.list()
        enabled = [job for job in jobs if job.get("enabled")]
        upcoming = min(
            (float(job.get("next_run") or 0) for job in enabled if job.get("next_run")),
            default=0.0,
        )
        return {
            "ok": True,
            "running": bool(self._thread and self._thread.is_alive()),
            "count": len(jobs),
            "enabled": len(enabled),
            "next_run": upcoming,
            "error": self._last_error,
        }

    # -- friendly formatting ----------------------------------------------
    @staticmethod
    def describe(job: Dict[str, Any]) -> str:
        state = (
            "done"
            if job.get("completed")
            else ("paused" if not job.get("enabled") else "active")
        )
        next_ts = float(job.get("next_run") or 0)
        when = (
            datetime.fromtimestamp(next_ts).strftime("%Y-%m-%d %H:%M")
            if next_ts > 0
            else "-"
        )
        prompt = " ".join(str(job.get("prompt") or "").split())
        if len(prompt) > 80:
            prompt = prompt[:77] + "..."
        channel = str(job.get("channel") or "local")
        recipient = str(job.get("recipient") or "")
        target = f"{channel}:{recipient}" if recipient else channel
        error = str(job.get("last_error") or "")
        line = (
            f"{job.get('id')}  [{state}]  next {when}  ({job.get('label')})  "
            f"via {target}  :: {prompt}"
        )
        if error:
            line += f"  [last error: {error}]"
        return line


def schedules_text(store: ScheduleStore) -> str:
    jobs = store.list()
    if not jobs:
        return (
            "No scheduled prompts yet.\n"
            "Usage: /schedule add <when> | <prompt>\n"
            "Examples: /schedule add in 10m | Check the weather\n"
            "          /schedule add daily 09:00 | Give me a morning brief"
        )
    lines = [f"Scheduled prompts ({len(jobs)}):"]
    lines.extend("  " + ScheduleStore.describe(job) for job in jobs)
    return "\n".join(lines)


def schedule_slash_command(
    store: Optional[ScheduleStore], args: str, channel: str = "", sender: str = ""
) -> str:
    """Handle ``/schedule ...`` from the gateway or slash UI."""
    usage = (
        "Usage: /schedule [list | add <when> | <prompt> | edit <id> | <new prompt> | "
        "remove <id> | pause <id> | resume <id> | run <id>]\n"
        "Examples: /schedule add in 10m | Check the weather\n"
        "          /schedule add daily 09:00 | Morning brief\n"
        "          /schedule add daily 09:00 | Morning brief | telegram 42"
    )
    if store is None:
        return "Scheduling is not enabled on this host."
    body = str(args or "").strip()
    if not body or body.lower() in ("help", "list"):
        return schedules_text(store)
    verb, _, rest = body.partition(" ")
    verb = verb.lower()
    rest = rest.strip()
    try:
        if verb in ("add", "create"):
            if "|" not in rest:
                return (
                    "Usage: /schedule add <when> | <prompt>\n"
                    "Example: /schedule add in 10m | Check the weather"
                )
            when_part, prompt_part = rest.split("|", 1)
            when = when_part.strip()
            prompt = prompt_part.strip()
            # Optional third segment selects channel/recipient:
            # add in 10m | Morning brief | slack #general
            target_channel = channel if channel not in ("", "local") else ""
            recipient = ""
            if " | " in prompt:
                maybe_prompt, maybe_target = prompt.rsplit(" | ", 1)
                target_bits = maybe_target.strip().split(None, 1)
                if (
                    target_bits
                    and target_bits[0].lower() in _schedule_channel_names()
                ):
                    prompt = maybe_prompt.strip()
                    target_channel = target_bits[0].lower()
                    recipient = target_bits[1].strip() if len(target_bits) > 1 else ""
            if not prompt:
                return "Schedule prompt is empty."
            job = store.add(
                prompt,
                when,
                channel=target_channel or "local",
                recipient=recipient,
                source=f"{channel}:{sender}" if channel else sender,
            )
            when_text = datetime.fromtimestamp(float(job["next_run"])).strftime(
                "%Y-%m-%d %H:%M"
            )
            return (
                f"Scheduled {job['id']}: {job['label']} (next {when_text}) via "
                f"{job['channel']} :: {prompt}"
            )
        if verb in ("edit", "update"):
            if "|" not in rest:
                return "Usage: /schedule edit <id> | <new prompt>"
            job_id, new_prompt = rest.split("|", 1)
            job_id = job_id.strip()
            if not job_id or not new_prompt.strip():
                return "Usage: /schedule edit <id> | <new prompt>"
            job = store.edit(job_id, prompt=new_prompt.strip())
            return (
                f"Edited schedule {job['id']}: {job['label']} via {job['channel']} :: "
                f"{job['prompt']}"
            )
        if verb in ("remove", "rm", "delete"):
            if not rest:
                return "Usage: /schedule remove <id>"
            if store.remove(rest):
                return f"Removed schedule {rest}."
            return f"Schedule not found: {rest}"
        if verb in ("pause", "resume"):
            if not rest:
                return f"Usage: /schedule {verb} <id>"
            job = store.update(rest, verb)
            return f"Schedule {rest} {'paused' if verb == 'pause' else 'resumed'}."
        if verb == "run":
            if not rest:
                return "Usage: /schedule run <id>"
            store.run_async(rest)
            return f"Running schedule {rest} now."
        if verb == "list":
            return schedules_text(store)
        return usage
    except ScheduleError as exc:
        return f"Schedule error: {exc}"
