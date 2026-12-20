"""Common contract for GRID execution backends.

Execution backends isolate *where* a shell command or Python snippet runs from
the tools and policy that decide *whether* it may run. Every backend exposes the
same five operations: ``run`` (with an optional cancel token), ``stream``
(ordered execution events), ``cancel``, ``status`` (secret-free) and
``cleanup``.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, ClassVar, Dict, Iterator, Optional, Tuple


@dataclass
class ExecutionJob:
    """One unit of work sent to an execution backend."""

    command: str
    workspace: str = ""
    timeout: int = 30
    kind: str = "shell"
    job_id: str = field(default_factory=lambda: f"job-{uuid.uuid4().hex[:16]}")
    metadata: Dict[str, Any] = field(default_factory=dict)

    def request_payload(self) -> Dict[str, Any]:
        return {
            "command": self.command,
            "workspace": self.workspace,
            "timeout_seconds": int(self.timeout),
            "kind": self.kind,
            "job_id": self.job_id,
        }


@dataclass
class ExecutionEvent:
    """One ordered event emitted while a backend executes a job."""

    type: str
    job_id: str
    backend: str
    data: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type,
            "job_id": self.job_id,
            "backend": self.backend,
            "data": dict(self.data),
            "timestamp": self.timestamp,
        }


@dataclass
class ExecutionResult:
    """Structured result returned by every execution backend."""

    ok: bool = False
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    timed_out: bool = False
    cancelled: bool = False
    backend: str = ""
    job_id: str = ""
    status: str = "completed"
    metadata: Dict[str, Any] = field(default_factory=dict)

    def text(self) -> str:
        """Render the result the way GRID's shell tools expect."""
        if self.cancelled:
            return self.error or "Command cancelled by user."
        if self.error:
            return self.error
        if self.timed_out:
            return self.error or "Command timed out in sandbox."
        if self.ok and self.exit_code == 0:
            return self.stdout.strip() if self.stdout.strip() else "(no output)"
        detail = (self.stderr or self.stdout or "").strip()
        prefix = str(self.metadata.get("failure_prefix") or "")
        lead = f"{prefix}exit code" if prefix else "Exit code"
        if detail:
            return f"{lead} {self.exit_code}:\n{detail}"
        return f"{lead} {self.exit_code}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "error": self.error,
            "timed_out": self.timed_out,
            "cancelled": self.cancelled,
            "backend": self.backend,
            "job_id": self.job_id,
            "status": self.status,
            "output": self.text(),
        }


class ExecutionBackend:
    """Base class for pluggable execution backends.

    Subclasses set ``name`` (and optional metadata) and implement ``run``.
    The other contract methods have safe defaults so simple backends can opt in
    incrementally.
    """

    name: ClassVar[str] = ""
    label: ClassVar[str] = ""
    description: ClassVar[str] = ""
    supports_stream: ClassVar[bool] = True

    def __init__(
        self,
        *,
        config: Optional[Dict[str, Any]] = None,
        machine: Optional[Dict[str, Any]] = None,
        policy: Optional[Dict[str, Any]] = None,
        transport: Any = None,
    ):
        self.config = config if isinstance(config, dict) else {}
        self.machine = dict(machine or {})
        self.policy = dict(policy or {})
        self.transport = transport

    @classmethod
    def schema(cls) -> Dict[str, Any]:
        return {
            "name": cls.name,
            "label": cls.label or cls.name,
            "description": cls.description,
            "supports_stream": bool(cls.supports_stream),
        }

    def available(self) -> Tuple[bool, str]:
        return True, ""

    def run(self, job: ExecutionJob, cancel_token: Any = None) -> ExecutionResult:
        raise NotImplementedError

    def stream(
        self, job: ExecutionJob, cancel_token: Any = None
    ) -> Iterator[ExecutionEvent]:
        yield ExecutionEvent(
            "started",
            job.job_id,
            self.name,
            {"kind": job.kind, "timeout_seconds": int(job.timeout)},
        )
        result = self.run(job, cancel_token=cancel_token)
        yield self._completion_event(job, result)

    def _completion_event(
        self, job: ExecutionJob, result: ExecutionResult
    ) -> ExecutionEvent:
        return ExecutionEvent(
            "completed" if result.ok else "error",
            job.job_id,
            self.name,
            {"result": result.to_dict()},
        )

    def cancel(self, job_id: str) -> bool:
        return False

    def job_status(self, job_id: str) -> Dict[str, Any]:
        return {
            "ok": False,
            "error": f"backend '{self.name}' does not expose remote job status",
        }

    def status(self) -> Dict[str, Any]:
        return {
            "backend": self.name,
            "configured": True,
            "available": True,
            "supports_stream": bool(self.supports_stream),
        }

    def cleanup(self) -> None:
        return None
