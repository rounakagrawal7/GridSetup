"""Local execution backends: explicit host, Docker sandbox and SSH machines."""

from __future__ import annotations

from grid_core.errors import note_swallowed

import os
import re
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

from grid_core.execution.base import (
    ExecutionBackend,
    ExecutionJob,
    ExecutionResult,
)
from grid_core.execution.registry import register_execution_backend


def _run_process(
    args: Any,
    *,
    timeout: int,
    cancel_token: Any = None,
    cwd: Optional[str] = None,
    shell: bool = False,
    preexec_fn: Any = None,
    missing_message: str = "Error: executable not found.",
    timeout_message: str = "Command timed out ({timeout}s) in sandbox.",
    error_prefix: str = "Command error",
    failure_prefix: str = "",
    backend: str = "",
    job_id: str = "",
) -> ExecutionResult:
    """Run a subprocess with timeout/cancel polling and return a result."""
    process = None
    effective_timeout = max(1, int(timeout))
    try:
        kwargs: Dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
        }
        if cwd:
            kwargs["cwd"] = cwd
        if preexec_fn is not None:
            kwargs["preexec_fn"] = preexec_fn
        if shell:
            process = subprocess.Popen(args, shell=True, **kwargs)
        else:
            process = subprocess.Popen(args, **kwargs)
        deadline = time.time() + effective_timeout
        while True:
            if cancel_token is not None and cancel_token.is_set():
                process.kill()
                return ExecutionResult(
                    ok=False,
                    cancelled=True,
                    status="cancelled",
                    error="Command cancelled by user.",
                    backend=backend,
                    job_id=job_id,
                )
            try:
                out, err = process.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if time.time() >= deadline:
                    process.kill()
                    return ExecutionResult(
                        ok=False,
                        timed_out=True,
                        status="timed_out",
                        error=timeout_message.format(timeout=effective_timeout),
                        backend=backend,
                        job_id=job_id,
                    )
        stdout = (out or "").strip()
        stderr = (err or "").strip()
        if process.returncode == 0:
            return ExecutionResult(
                ok=True,
                exit_code=0,
                stdout=stdout,
                stderr=stderr,
                backend=backend,
                job_id=job_id,
                status="completed",
            )
        return ExecutionResult(
            ok=False,
            exit_code=int(process.returncode),
            stdout=stdout,
            stderr=stderr,
            status="failed",
            backend=backend,
            job_id=job_id,
            metadata={"failure_prefix": failure_prefix},
        )
    except FileNotFoundError:
        return ExecutionResult(
            ok=False,
            status="error",
            error=missing_message,
            backend=backend,
            job_id=job_id,
        )
    except Exception as exc:
        return ExecutionResult(
            ok=False,
            status="error",
            error=f"{error_prefix}: {exc}",
            backend=backend,
            job_id=job_id,
        )
    finally:
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except Exception as exc:
                note_swallowed(exc, "local._run_process")


@register_execution_backend
class HostExecutionBackend(ExecutionBackend):
    """Explicit local host shell (only selected by trusted_local/host mode)."""

    name = "host"
    label = "Local host"
    description = "Run shell commands directly on the GRID host (explicit host mode only)."

    def run(self, job: ExecutionJob, cancel_token: Any = None) -> ExecutionResult:
        cwd = job.workspace if job.workspace and os.path.isdir(job.workspace) else None
        preexec_fn = None
        if bool((self.policy or {}).get("landlock_enforce")):
            from grid_core.landlock import LandlockError, build_landlock_preexec

            try:
                preexec_fn = build_landlock_preexec(cwd or os.getcwd())
            except LandlockError as exc:
                return ExecutionResult(
                    ok=False,
                    status="error",
                    error=f"Landlock enforcement requested but unavailable: {exc}",
                    backend=self.name,
                    job_id=job.job_id,
                )
        return _run_process(
            job.command,
            timeout=job.timeout,
            cancel_token=cancel_token,
            cwd=cwd,
            shell=True,
            preexec_fn=preexec_fn,
            missing_message="Error: executable not found.",
            timeout_message=f"Command timed out ({max(1, int(job.timeout))}s).",
            error_prefix="Error",
            backend=self.name,
            job_id=job.job_id,
        )

    def status(self) -> Dict[str, Any]:
        status = {
            "backend": self.name,
            "configured": True,
            "available": True,
            "supports_stream": True,
        }
        if bool((self.policy or {}).get("landlock_enforce")):
            from grid_core.landlock import landlock_status

            status["landlock"] = landlock_status()
        return status


@register_execution_backend
class DockerExecutionBackend(ExecutionBackend):
    """Existing fail-closed Docker sandbox behind the backend contract."""

    name = "docker"
    label = "Docker sandbox"
    description = "Run commands in a disposable, resource-limited Docker container."

    def available(self) -> Tuple[bool, str]:
        from grid_core import sandbox as sandbox_module

        if sandbox_module.docker_available():
            return True, ""
        return False, "Docker is not available"

    def run(self, job: ExecutionJob, cancel_token: Any = None) -> ExecutionResult:
        from grid_core import sandbox as sandbox_module

        if not sandbox_module.docker_available():
            if self.policy.get("mode") == "auto":
                message = (
                    "Error: shell sandbox is auto but Docker is not available. "
                    "Install Docker, or approve this single command to run on "
                    "the host once."
                )
            else:
                message = (
                    "Error: security.sandbox.mode=docker but Docker is not available. "
                    "Install Docker, or approve this single command to run on the "
                    "host once."
                )
            return ExecutionResult(
                ok=False,
                status="error",
                error=message,
                backend=self.name,
                job_id=job.job_id,
            )
        args = sandbox_module.docker_command(job.command, job.workspace, self.policy)
        return _run_process(
            args,
            timeout=job.timeout,
            cancel_token=cancel_token,
            missing_message=(
                "Error: Docker CLI not found. Install Docker Desktop or set "
                "security.sandbox.mode=host."
            ),
            timeout_message=f"Command timed out ({max(1, int(job.timeout))}s) in sandbox.",
            error_prefix="Sandbox error",
            failure_prefix="Sandbox ",
            backend=self.name,
            job_id=job.job_id,
        )

    def status(self) -> Dict[str, Any]:
        available, reason = self.available()
        return {
            "backend": self.name,
            "configured": True,
            "available": available,
            "reason": reason,
            "image": str(self.policy.get("image") or "python:3.12-slim"),
            "network": str(self.policy.get("network") or "none"),
            "mode": str(self.policy.get("mode") or "auto"),
            "supports_stream": True,
        }


def _result_from_text(
    text: str,
    *,
    backend: str,
    job_id: str,
) -> ExecutionResult:
    clean = str(text or "").strip()
    if clean == "Command cancelled by user.":
        return ExecutionResult(
            ok=False,
            cancelled=True,
            status="cancelled",
            error=clean or "Command cancelled by user.",
            backend=backend,
            job_id=job_id,
        )
    if clean.startswith("Command timed out"):
        return ExecutionResult(
            ok=False,
            timed_out=True,
            status="timed_out",
            error=clean,
            backend=backend,
            job_id=job_id,
        )
    match = re.match(r"^(?:Sandbox |Serverless )?[Ee]xit code (-?\d+):\n?(.*)$", clean, re.S)
    if match:
        return ExecutionResult(
            ok=False,
            exit_code=int(match.group(1)),
            stderr=match.group(2) or "",
            status="failed",
            backend=backend,
            job_id=job_id,
        )
    if clean.startswith(("Error:", "Command error", "Sandbox error")):
        return ExecutionResult(
            ok=False,
            status="error",
            error=clean,
            backend=backend,
            job_id=job_id,
        )
    return ExecutionResult(
        ok=True,
        exit_code=0,
        stdout=clean,
        status="completed",
        backend=backend,
        job_id=job_id,
    )


@register_execution_backend
class SshExecutionBackend(ExecutionBackend):
    """Named SSH machine from ``security.machines`` (argv-only ssh client)."""

    name = "ssh"
    label = "SSH machine"
    description = "Run commands on a named SSH machine using the local OpenSSH client."

    def run(self, job: ExecutionJob, cancel_token: Any = None) -> ExecutionResult:
        from grid_core import sandbox as sandbox_module

        machine_name = str(
            self.machine.get("name") or self.machine.get("machine") or ""
        ).strip()
        if not machine_name:
            return ExecutionResult(
                ok=False,
                status="error",
                error="Error: ssh backend requires a configured machine name.",
                backend=self.name,
                job_id=job.job_id,
            )
        text = sandbox_module.run_machine_command(
            self.config,
            machine_name,
            job.command,
            timeout=job.timeout,
            cancel_token=cancel_token,
            workspace=job.workspace,
        )
        return _result_from_text(text, backend=self.name, job_id=job.job_id)

    def status(self) -> Dict[str, Any]:
        from grid_core import sandbox as sandbox_module

        available = bool(sandbox_module.ssh_available())
        return {
            "backend": self.name,
            "configured": bool(self.machine.get("host")),
            "available": available,
            "reason": "" if available else "ssh client not installed",
            "host": str(self.machine.get("host") or ""),
            "port": int(self.machine.get("port") or 22),
            "workspace": str(self.machine.get("workspace") or ""),
            "supports_stream": True,
        }
