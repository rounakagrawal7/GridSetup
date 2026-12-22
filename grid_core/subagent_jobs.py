"""Persistent background subagent jobs with resume and steering.

Jobs are saved as JSON files under ``run/subagent_jobs/`` (one per run). The
worker checkpoints its message list and tool-call history after each model/tool
step, so a host restart can resume an interrupted run from the last completed
step. Steering messages are queued in the job file and delivered to the worker
between turns; cancellation is cooperative and checked between steps.

Human approval is unchanged: background jobs use the same role/tool policy as
synchronous subagents, and dangerous tools still pass through the GRID
permission policy via the caller's ``execute_tool`` callback.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from grid_core.subagents import (
    parse_subagent_request,
    roles_for,
    run_subagent,
)

JOB_ID_RE = re.compile(r"^sub_[a-z0-9]{6,32}$")
TERMINAL_STATUSES = {"completed", "cancelled"}
ACTIVE_STATUSES = {"queued", "running", "resuming"}

_FILES_LOCK = threading.RLock()
_ACTIVE_LOCK = threading.RLock()
_ACTIVE: Dict[Tuple[str, str], Dict[str, Any]] = {}


def _now() -> float:
    return time.time()


def default_job_dir(workspace: str = "") -> Path:
    base = workspace or os.environ.get("GRID_WORKDIR") or os.getcwd()
    return Path(base).expanduser() / "run" / "subagent_jobs"


def _resolve_dir(job_dir: Optional[Path | str], workspace: str = "") -> Path:
    if job_dir:
        return Path(job_dir).expanduser()
    return default_job_dir(workspace)


def _validate_id(run_id: str) -> str:
    clean = str(run_id or "").strip()
    if not JOB_ID_RE.match(clean):
        raise ValueError(f"invalid subagent run id: {run_id!r}")
    return clean


def _job_path(job_dir: Path, run_id: str) -> Path:
    return job_dir / f"{_validate_id(run_id)}.json"


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp-{uuid.uuid4().hex[:6]}")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _read_job_file(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def get_job(job_dir: Optional[Path | str], run_id: str, workspace: str = "") -> Optional[Dict[str, Any]]:
    directory = _resolve_dir(job_dir, workspace)
    try:
        path = _job_path(directory, run_id)
    except ValueError:
        return None
    with _FILES_LOCK:
        return _read_job_file(path)


def list_jobs(
    job_dir: Optional[Path | str] = None,
    limit: int = 50,
    workspace: str = "",
) -> List[Dict[str, Any]]:
    directory = _resolve_dir(job_dir, workspace)
    if not directory.is_dir():
        return []
    rows: List[Dict[str, Any]] = []
    with _FILES_LOCK:
        for path in directory.glob("sub_*.json"):
            job = _read_job_file(path)
            if job and job.get("run_id"):
                rows.append(job)
    rows.sort(key=lambda row: float(row.get("updated_at") or 0), reverse=True)
    return rows[: max(1, int(limit))]


def _mutate_job(
    job_dir: Path,
    run_id: str,
    mutator: Callable[[Dict[str, Any]], Any],
) -> Optional[Dict[str, Any]]:
    path = _job_path(job_dir, run_id)
    with _FILES_LOCK:
        job = _read_job_file(path)
        if job is None:
            return None
        mutator(job)
        job["updated_at"] = _now()
        _write_json(path, job)
        return json.loads(json.dumps(job))


def _consume_steering(job_dir: Path, run_id: str) -> List[str]:
    consumed: List[str] = []

    def mutate(job: Dict[str, Any]) -> None:
        steering = job.get("steering")
        if isinstance(steering, list) and steering:
            for item in steering:
                text = str(item.get("text") if isinstance(item, dict) else item or "").strip()
                if text:
                    consumed.append(text)
            job["steering"] = []

    _mutate_job(job_dir, run_id, mutate)
    return consumed


def _is_cancel_requested(job_dir: Path, run_id: str) -> bool:
    job = get_job(job_dir, run_id)
    return bool(job and job.get("cancel_requested"))


def _active_key(job_dir: Path, run_id: str) -> Tuple[str, str]:
    try:
        resolved = str(job_dir.resolve())
    except OSError:
        resolved = str(job_dir)
    return resolved, run_id


def is_active(job_dir: Optional[Path | str], run_id: str, workspace: str = "") -> bool:
    directory = _resolve_dir(job_dir, workspace)
    with _ACTIVE_LOCK:
        return _active_key(directory, str(run_id)) in _ACTIVE


def _new_job(spec: str, role: str, task: str) -> Dict[str, Any]:
    now = _now()
    return {
        "run_id": f"sub_{uuid.uuid4().hex[:12]}",
        "spec": spec,
        "role": role,
        "task": task[:6000],
        "status": "queued",
        "created_at": now,
        "updated_at": now,
        "started_at": 0.0,
        "finished_at": 0.0,
        "duration_ms": 0,
        "resume_count": 0,
        "turns": 0,
        "messages": [],
        "tool_calls": [],
        "steering": [],
        "cancel_requested": False,
        "result": "",
        "error": "",
        "last_error": "",
    }


def _current_policy():
    """Policy active at job start; worker threads do not inherit contextvars."""
    try:
        from grid_tools import Tools

        getter = getattr(Tools, "current_policy", None)
        if callable(getter):
            return getter()
        return getattr(Tools, "policy", None)
    except Exception:
        return None


def _spawn_job(
    job_dir: Path,
    run_id: str,
    *,
    backend: Any,
    config: Optional[Dict[str, Any]],
    registry: Optional[Dict[str, Dict[str, Any]]],
    enabled: Optional[Iterable[str]],
    execute_tool: Optional[Callable[[str, str], str]],
    parse_tool_call: Optional[Callable[[str], Optional[Tuple[str, str]]]],
    workspace: str,
    db: Any,
    backend_factory: Optional[Callable[..., Any]],
    resume: bool,
    policy: Any = None,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    if policy is None:
        policy = _current_policy()
    path = _job_path(job_dir, run_id)
    key = _active_key(job_dir, run_id)
    with _ACTIVE_LOCK:
        if key in _ACTIVE:
            return False, "subagent job is already running", get_job(job_dir, run_id)
        active = {"cancel": threading.Event(), "thread": None}
        _ACTIVE[key] = active
    try:
        with _FILES_LOCK:
            job = _read_job_file(path)
            if job is None:
                raise ValueError(f"subagent job not found: {run_id}")
            if job.get("status") in ("completed", "cancelled"):
                raise ValueError(f"subagent job is already {job.get('status')}")
            if resume:
                job["resume_count"] = int(job.get("resume_count") or 0) + 1
                job["status"] = "resuming"
            else:
                job["status"] = "running"
            if not float(job.get("started_at") or 0):
                job["started_at"] = _now()
            job["updated_at"] = _now()
            _write_json(path, job)
            initial_messages = job.get("messages") or None
            initial_tool_calls = job.get("tool_calls") or []
            spec = str(job.get("spec") or "")
        roles = roles_for(config)

        def steer_provider() -> List[str]:
            return _consume_steering(job_dir, run_id)

        def cancel_check() -> bool:
            return active["cancel"].is_set() or _is_cancel_requested(job_dir, run_id)

        def checkpoint(state: Dict[str, Any]) -> None:
            def mutate(current: Dict[str, Any]) -> None:
                current["messages"] = list(state.get("messages") or [])
                current["tool_calls"] = list(state.get("tool_calls") or [])
                current["turns"] = int(state.get("turns") or 0)
                if current.get("status") in ("queued", "resuming"):
                    current["status"] = "running"

            _mutate_job(job_dir, run_id, mutate)

        def _run_job() -> Any:
            return run_subagent(
                spec,
                backend,
                config=config,
                registry=registry,
                enabled=enabled,
                execute_tool=execute_tool,
                parse_tool_call=parse_tool_call,
                cancel_check=cancel_check,
                workspace=workspace,
                roles=roles,
                run_id=run_id,
                initial_messages=initial_messages,
                initial_tool_calls=initial_tool_calls,
                checkpoint=checkpoint,
                steer_provider=steer_provider,
                backend_factory=backend_factory,
            )

        def worker() -> None:
            result = None
            try:
                if policy is not None:
                    from grid_tools import Tools as _LiveTools

                    with _LiveTools.policy_scope(policy):
                        result = _run_job()
                else:
                    result = _run_job()
            except Exception as exc:  # pragma: no cover - defensive
                result = None
                failure = str(exc) or exc.__class__.__name__
            else:
                failure = ""

            def finalize(current: Dict[str, Any]) -> None:
                current["updated_at"] = _now()
                current["finished_at"] = _now()
                if result is not None:
                    current["status"] = result.status
                    current["role"] = result.role or current.get("role") or ""
                    current["result"] = result.result[:20000]
                    current["error"] = result.error[:2000]
                    current["last_error"] = result.error[:500]
                    current["tool_calls"] = list(result.tool_calls)
                    current["duration_ms"] = int(result.duration_ms)
                    current["turns"] = int(current.get("turns") or 0)
                else:
                    current["status"] = "error"
                    current["error"] = failure[:2000]
                    current["last_error"] = failure[:500]
                current["cancel_requested"] = False

            try:
                finished = _mutate_job(job_dir, run_id, finalize)
            except Exception:
                finished = None
            if result is not None and db is not None and hasattr(db, "log_subagent_run"):
                try:
                    db.log_subagent_run(
                        result.run_id,
                        result.role or "unknown",
                        result.task,
                        result.status,
                        result.tool_calls,
                        result.result or result.error,
                        result.duration_ms,
                        depth=result.depth,
                    )
                except Exception as exc:
                    note_swallowed(exc, "subagent_jobs._spawn_job.worker")
            del finished
            with _ACTIVE_LOCK:
                _ACTIVE.pop(key, None)

        thread = threading.Thread(
            target=worker,
            name=f"grid-subagent-{run_id}",
            daemon=True,
        )
        active["thread"] = thread
        thread.start()
        return True, "", get_job(job_dir, run_id)
    except Exception as exc:
        with _ACTIVE_LOCK:
            _ACTIVE.pop(key, None)
        return False, str(exc) or exc.__class__.__name__, get_job(job_dir, run_id)


def start_background_subagent(
    spec: str,
    *,
    backend: Any,
    config: Optional[Dict[str, Any]] = None,
    registry: Optional[Dict[str, Dict[str, Any]]] = None,
    enabled: Optional[Iterable[str]] = None,
    execute_tool: Optional[Callable[[str, str], str]] = None,
    parse_tool_call: Optional[Callable[[str], Optional[Tuple[str, str]]]] = None,
    workspace: str = "",
    db: Any = None,
    job_dir: Optional[Path | str] = None,
    backend_factory: Optional[Callable[..., Any]] = None,
    policy: Any = None,
) -> Dict[str, Any]:
    """Create and launch a background subagent job. Returns ``{ok, job}``."""
    if policy is None:
        policy = _current_policy()
    text = str(spec or "").strip()
    role, task, parse_error = parse_subagent_request(text, roles=roles_for(config))
    if role is None:
        return {"ok": False, "error": parse_error or "invalid subagent request"}
    directory = _resolve_dir(job_dir, workspace)
    job = _new_job(
        " ".join(text.split()),
        role.name,
        " ".join(task.split())[:6000],
    )
    path = _job_path(directory, job["run_id"])
    with _FILES_LOCK:
        _write_json(path, job)
    ok, error, current = _spawn_job(
        directory,
        job["run_id"],
        backend=backend,
        config=config,
        registry=registry,
        enabled=enabled,
        execute_tool=execute_tool,
        parse_tool_call=parse_tool_call,
        workspace=workspace,
        db=db,
        backend_factory=backend_factory,
        resume=False,
        policy=policy,
    )
    if not ok:
        return {"ok": False, "error": error, "job": current}
    return {"ok": True, "job": current}


def resume_job(
    run_id: str,
    *,
    backend: Any,
    config: Optional[Dict[str, Any]] = None,
    registry: Optional[Dict[str, Dict[str, Any]]] = None,
    enabled: Optional[Iterable[str]] = None,
    execute_tool: Optional[Callable[[str, str], str]] = None,
    parse_tool_call: Optional[Callable[[str], Optional[Tuple[str, str]]]] = None,
    workspace: str = "",
    db: Any = None,
    job_dir: Optional[Path | str] = None,
    backend_factory: Optional[Callable[..., Any]] = None,
    policy: Any = None,
) -> Dict[str, Any]:
    """Resume a queued/running/interrupted/failed job from its last checkpoint."""
    if policy is None:
        policy = _current_policy()
    directory = _resolve_dir(job_dir, workspace)
    try:
        clean_id = _validate_id(run_id)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    job = get_job(directory, clean_id)
    if job is None:
        return {"ok": False, "error": f"subagent job not found: {clean_id}"}
    if job.get("status") in TERMINAL_STATUSES:
        return {"ok": False, "error": f"subagent job is already {job.get('status')}", "job": job}
    if is_active(directory, clean_id):
        return {"ok": False, "error": "subagent job is already running", "job": job}
    ok, error, current = _spawn_job(
        directory,
        clean_id,
        backend=backend,
        config=config,
        registry=registry,
        enabled=enabled,
        execute_tool=execute_tool,
        parse_tool_call=parse_tool_call,
        workspace=workspace,
        db=db,
        backend_factory=backend_factory,
        resume=True,
        policy=policy,
    )
    if not ok:
        return {"ok": False, "error": error, "job": current}
    return {"ok": True, "job": current}


def resume_pending_jobs(
    *,
    backend: Any,
    config: Optional[Dict[str, Any]] = None,
    registry: Optional[Dict[str, Dict[str, Any]]] = None,
    enabled: Optional[Iterable[str]] = None,
    execute_tool: Optional[Callable[[str, str], str]] = None,
    parse_tool_call: Optional[Callable[[str], Optional[Tuple[str, str]]]] = None,
    workspace: str = "",
    db: Any = None,
    job_dir: Optional[Path | str] = None,
    backend_factory: Optional[Callable[..., Any]] = None,
    policy: Any = None,
) -> Dict[str, Any]:
    directory = _resolve_dir(job_dir, workspace)
    if policy is None:
        policy = _current_policy()
    started: List[str] = []
    errors: List[Dict[str, str]] = []
    for job in list_jobs(directory, limit=200):
        run_id = str(job.get("run_id") or "")
        if job.get("status") not in ACTIVE_STATUSES:
            continue
        if job.get("cancel_requested"):
            _mutate_job(
                directory,
                run_id,
                lambda current: current.update(
                    {"status": "cancelled", "finished_at": _now()}
                ),
            )
            continue
        if is_active(directory, run_id):
            continue
        result = resume_job(
            run_id,
            backend=backend,
            config=config,
            registry=registry,
            enabled=enabled,
            execute_tool=execute_tool,
            parse_tool_call=parse_tool_call,
            workspace=workspace,
            db=db,
            job_dir=directory,
            backend_factory=backend_factory,
            policy=policy,
        )
        if result.get("ok"):
            started.append(run_id)
        else:
            errors.append({"run_id": run_id, "error": str(result.get("error") or "")})
    return {"ok": True, "started": started, "errors": errors}


def steer_job(
    run_id: str,
    text: str,
    *,
    job_dir: Optional[Path | str] = None,
    workspace: str = "",
) -> Dict[str, Any]:
    directory = _resolve_dir(job_dir, workspace)
    clean = str(text or "").strip()
    if not clean:
        return {"ok": False, "error": "steering text is required"}
    if len(clean) > 2000:
        return {"ok": False, "error": "steering text is too long (max 2000 chars)"}
    try:
        clean_id = _validate_id(run_id)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    job = get_job(directory, clean_id)
    if job is None:
        return {"ok": False, "error": f"subagent job not found: {clean_id}"}
    if job.get("status") in TERMINAL_STATUSES:
        return {"ok": False, "error": f"subagent job is already {job.get('status')}", "job": job}
    with _FILES_LOCK:
        path = _job_path(directory, clean_id)
        current = _read_job_file(path)
        if current is None:
            return {"ok": False, "error": "subagent job not found"}
        steering = current.get("steering")
        steering = list(steering) if isinstance(steering, list) else []
        steering.append({"text": clean, "created_at": _now()})
        current["steering"] = steering
        current["updated_at"] = _now()
        _write_json(path, current)
    return {"ok": True, "job": get_job(directory, clean_id), "queued": clean}


def cancel_job(
    run_id: str,
    *,
    job_dir: Optional[Path | str] = None,
    workspace: str = "",
) -> Dict[str, Any]:
    directory = _resolve_dir(job_dir, workspace)
    try:
        clean_id = _validate_id(run_id)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    job = get_job(directory, clean_id)
    if job is None:
        return {"ok": False, "error": f"subagent job not found: {clean_id}"}
    if job.get("status") in TERMINAL_STATUSES:
        return {"ok": False, "error": f"subagent job is already {job.get('status')}", "job": job}

    def mutate(current: Dict[str, Any]) -> None:
        current["cancel_requested"] = True
        if current.get("status") in ("queued",):
            current["status"] = "cancelled"
            current["finished_at"] = _now()

    updated = _mutate_job(directory, clean_id, mutate)
    key = _active_key(directory, clean_id)
    with _ACTIVE_LOCK:
        active = _ACTIVE.get(key)
        if active is not None:
            active["cancel"].set()
    return {"ok": True, "job": updated}


def wait_for_job(
    job_dir: Optional[Path | str],
    run_id: str,
    timeout: float = 10.0,
    workspace: str = "",
) -> Optional[Dict[str, Any]]:
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        job = get_job(job_dir, run_id, workspace=workspace)
        if job is None:
            return None
        if job.get("status") in ("completed", "error", "cancelled", "timeout", "max_turns"):
            if not is_active(job_dir, run_id, workspace=workspace):
                return job
        if time.monotonic() >= deadline:
            return job
        time.sleep(0.05)


def format_jobs_text(jobs: Optional[List[Dict[str, Any]]]) -> str:
    rows = list(jobs or [])
    if not rows:
        return "No background subagent jobs yet."
    lines = [f"Background subagent jobs ({len(rows)}):"]
    for job in rows:
        pending = len(job.get("steering") or [])
        task = " ".join(str(job.get("task") or "").split())[:80]
        lines.append(
            f"- {job.get('run_id')} [{job.get('status', '?')}] "
            f"{job.get('role', '?')} | {task} | "
            f"turns={job.get('turns', 0)} "
            f"tools={len(job.get('tool_calls') or [])} "
            f"resumes={job.get('resume_count', 0)}"
            + (f" steering_queued={pending}" if pending else "")
        )
        if job.get("result"):
            preview = " ".join(str(job["result"]).split())[:120]
            lines.append(f"    result: {preview}")
        if job.get("error"):
            lines.append(f"    error: {' '.join(str(job['error']).split())[:160]}")
    return "\n".join(lines)
