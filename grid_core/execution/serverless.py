"""HTTP/serverless execution backend.

Works with any tiny JSON endpoint deployed as a serverless function or container
(AWS Lambda Function URL, Google Cloud Run, Modal web endpoint, Fly Machines
proxy, etc.). The wire protocol is intentionally small:

Request (POST, JSON, bearer token from config):
  {"action": "run", "job_id": "...", "command": "...", "workspace": "...",
   "timeout_seconds": 30, "kind": "shell"}

Synchronous reply:
  {"ok": true, "exit_code": 0, "stdout": "...", "stderr": "..."}

Asynchronous reply (HTTP 202 or ``accepted``/queued/running status):
  {"accepted": true, "job_id": "...", "status": "queued",
   "status_url": "https://...", "cancel_url": "https://..."}
  Poll with {"action": "status", "job_id": "..."} until terminal, cancel with
  {"action": "cancel", "job_id": "..."}, and optionally clean up with
  {"action": "cleanup", "workspace": "..."} when ``cleanup_url`` is set.

All HTTP goes through :func:`grid_core.security.safe_request`, so
``security.network`` allowlisting, DNS pinning and metadata-address blocking
still apply before dispatch.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import time
import urllib.parse
from typing import Any, Dict, Iterator, Optional, Tuple

from grid_core.execution.base import (
    ExecutionBackend,
    ExecutionEvent,
    ExecutionJob,
    ExecutionResult,
)
from grid_core.execution.registry import register_execution_backend

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
TERMINAL_OK = {"completed", "complete", "succeeded", "success", "done"}
TERMINAL_FAILED = {"failed", "error", "cancelled", "canceled", "timeout", "timed_out"}
ASYNC_STATUSES = {"queued", "pending", "running", "started", "in_progress", "accepted"}
PROTOCOL_VERSION = 1


def serverless_transport(
    method: str,
    url: str,
    headers: Dict[str, str],
    payload: Optional[Dict[str, Any]],
    timeout: float,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Default guarded HTTP transport for the serverless protocol."""
    try:
        import requests
    except Exception as exc:  # pragma: no cover - requests is a core dep
        return {"status_code": 0, "error": f"requests package unavailable: {exc}"}
    try:
        from grid_core.security import EgressError, safe_request

        response = safe_request(
            requests,
            method,
            url,
            config,
            timeout=timeout,
            headers=headers,
            json=payload,
        )
    except EgressError as exc:
        return {
            "status_code": 0,
            "error": f"blocked by security.network: {exc}",
        }
    except Exception as exc:
        return {
            "status_code": 0,
            "error": f"request failed ({exc.__class__.__name__})",
        }
    status_code = int(getattr(response, "status_code", 0) or 0)
    text = ""
    body: Any = None
    try:
        text = str(getattr(response, "text", "") or "")[:4096]
    except Exception:
        text = ""
    try:
        body = response.json()
    except Exception:
        body = None
    return {"status_code": status_code, "json": body, "text": text}


def _clamp_float(value: Any, default: float, minimum: float, maximum: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(maximum, parsed))


@register_execution_backend
class ServerlessExecutionBackend(ExecutionBackend):
    """Run commands through an allowlisted serverless HTTP sandbox endpoint."""

    name = "serverless"
    label = "Serverless HTTP sandbox"
    description = (
        "Dispatch commands to an allowlisted serverless/container HTTP endpoint "
        "with bearer auth, async polling, cancel and optional cleanup."
    )

    # -- config helpers ---------------------------------------------------

    @property
    def url(self) -> str:
        return str(self.machine.get("url") or "").strip()

    def _endpoint_host(self) -> str:
        parsed = urllib.parse.urlparse(self.url)
        return (parsed.hostname or "").strip().lower()

    def _is_loopback(self) -> bool:
        return self._endpoint_host() in LOOPBACK_HOSTS

    def _has_token(self) -> bool:
        return bool(str(self.machine.get("token") or "").strip())

    def _redact(self, text: Any) -> str:
        clean = str(text or "")
        token = str(self.machine.get("token") or "").strip()
        if token:
            clean = clean.replace(token, "[redacted]")
        return clean[:600]

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "GRID-Serverless-Execution",
            "X-Grid-Execution-Protocol": str(PROTOCOL_VERSION),
        }
        token = str(self.machine.get("token") or "").strip()
        if token:
            header_name = str(self.machine.get("auth_header") or "Authorization").strip()
            raw_scheme = self.machine.get("auth_scheme")
            scheme = "Bearer" if raw_scheme is None else str(raw_scheme).strip()
            headers[header_name] = f"{scheme} {token}".strip() if scheme else token
        return headers

    # -- HTTP -------------------------------------------------------------

    def _request(
        self,
        method: str,
        url: str,
        payload: Optional[Dict[str, Any]],
        timeout: float,
    ) -> Dict[str, Any]:
        transport = self.transport or serverless_transport
        headers = self._headers()
        try:
            response = transport(
                method, url, headers, payload, float(timeout), self.config
            )
        except Exception as exc:
            return {
                "status_code": 0,
                "error": f"request failed ({exc.__class__.__name__})",
            }
        if isinstance(response, dict):
            normalized: Dict[str, Any] = dict(response)
            if "json" not in normalized and isinstance(normalized.get("body"), dict):
                normalized["json"] = normalized["body"]
            return normalized
        status = getattr(response, "status_code", 0)
        text = ""
        body: Any = None
        try:
            text = str(getattr(response, "text", "") or "")[:4096]
        except Exception as exc:
            note_swallowed(exc, "serverless.ServerlessExecutionBackend._request")
        try:
            body = response.json()
        except Exception as exc:
            note_swallowed(exc, "serverless.ServerlessExecutionBackend._request")
        return {"status_code": int(status or 0), "json": body, "text": text}

    def _response_error(self, response: Dict[str, Any]) -> str:
        status = int(response.get("status_code") or 0)
        if response.get("error"):
            detail = self._redact(response.get("error"))
            if "security.network" in detail:
                return f"Error: serverless endpoint blocked ({detail})"
            return f"Error: serverless backend request failed: {detail}"
        if 200 <= status < 300:
            return ""
        body = response.get("json") if isinstance(response.get("json"), dict) else {}
        detail = ""
        if isinstance(body, dict):
            detail = self._redact(body.get("error") or body.get("message") or "")
        if not detail:
            detail = self._redact(response.get("text") or "").strip()
        suffix = f": {detail}" if detail else ""
        return f"Error: serverless backend returned HTTP {status}{suffix}"

    # -- result/batch helpers --------------------------------------------

    def _is_async(self, body: Dict[str, Any], status: int) -> bool:
        if status == 202:
            return True
        if body.get("accepted") is True:
            return True
        status_name = str(body.get("status") or "").strip().lower()
        if status_name in ASYNC_STATUSES:
            return True
        if any(key in body for key in ("exit_code", "stdout", "stderr", "output")):
            return False
        if status_name in TERMINAL_OK or status_name in TERMINAL_FAILED:
            return False
        return False

    def _final_result(
        self,
        body: Dict[str, Any],
        job: ExecutionJob,
        default_job_id: str,
    ) -> ExecutionResult:
        body = body if isinstance(body, dict) else {}
        job_id = str(body.get("job_id") or default_job_id or job.job_id)
        status_name = str(body.get("status") or "").strip().lower()
        cancelled = bool(body.get("cancelled")) or status_name in ("cancelled", "canceled")
        timed_out = bool(body.get("timed_out")) or status_name in ("timeout", "timed_out")
        max_chars = int(self.machine.get("max_output_chars") or 200_000)
        max_chars = max(1_000, min(2_000_000, max_chars))
        stdout = str(body.get("stdout") or body.get("output") or "")[:max_chars]
        stderr = str(body.get("stderr") or "")[:max_chars]
        raw_exit = body.get("exit_code")
        try:
            exit_code = (
                int(raw_exit)
                if raw_exit is not None
                else (0 if body.get("ok", True) and not cancelled and not timed_out else 1)
            )
        except (TypeError, ValueError):
            exit_code = 1
        body_ok = body.get("ok")
        if cancelled or timed_out or status_name in ("failed", "error"):
            ok = False
        elif body_ok is False or exit_code != 0:
            ok = False
        else:
            ok = True
        error = self._redact(body.get("error") or "")
        if cancelled and not error:
            error = "Command cancelled by user."
        elif timed_out and not error:
            error = f"Command timed out ({int(job.timeout)}s) on serverless backend."
        elif not ok and error and not error.startswith("Error:"):
            error = f"Error: {error}"
        if cancelled:
            status = "cancelled"
        elif timed_out:
            status = "timed_out"
        elif ok:
            status = "completed"
        else:
            status = "failed"
        return ExecutionResult(
            ok=ok,
            exit_code=exit_code,
            stdout=stdout.strip(),
            stderr=stderr.strip(),
            error=error,
            timed_out=timed_out,
            cancelled=cancelled,
            backend=self.name,
            job_id=job_id,
            status=status,
            metadata={
                "failure_prefix": "Serverless ",
                "endpoint_host": self._endpoint_host(),
            },
        )

    def _error_result(self, message: str, job: ExecutionJob) -> ExecutionResult:
        return ExecutionResult(
            ok=False,
            status="error",
            error=message,
            backend=self.name,
            job_id=job.job_id,
            metadata={"endpoint_host": self._endpoint_host()},
        )

    def _status_url(self, body: Dict[str, Any]) -> str:
        return str(
            body.get("status_url")
            or self.machine.get("status_url")
            or self.url
        )

    def _cancel_url(self, body: Optional[Dict[str, Any]] = None) -> str:
        body = body if isinstance(body, dict) else {}
        return str(
            body.get("cancel_url")
            or self.machine.get("cancel_url")
            or self.url
        )

    def _cancel_remote(self, url: str, job_id: str) -> bool:
        if not url or not job_id:
            return False
        response = self._request(
            "POST",
            url,
            {"action": "cancel", "job_id": job_id},
            timeout=10.0,
        )
        status = int(response.get("status_code") or 0)
        return 200 <= status < 300 and not response.get("error")

    # -- execution --------------------------------------------------------

    def _iter_run(
        self, job: ExecutionJob, cancel_token: Any
    ) -> Iterator[ExecutionEvent]:
        yield ExecutionEvent(
            "started",
            job.job_id,
            self.name,
            {
                "kind": job.kind,
                "timeout_seconds": int(job.timeout),
                "endpoint_host": self._endpoint_host(),
            },
        )
        if not self.url:
            result = self._error_result(
                "Error: serverless backend URL is not configured.", job
            )
            yield self._completion_event(job, result)
            return result
        if not self._has_token() and not self._is_loopback():
            result = self._error_result(
                "Error: serverless backend token is required for non-loopback endpoints.",
                job,
            )
            yield self._completion_event(job, result)
            return result
        workspace = str(self.machine.get("workspace") or job.workspace or "").strip()
        request_payload = {
            "action": "run",
            "job_id": job.job_id,
            "command": job.command,
            "workspace": workspace,
            "timeout_seconds": max(1, int(job.timeout)),
            "kind": job.kind,
        }
        request_timeout = _clamp_float(job.timeout + 5, 35.0, 5.0, 3605.0)
        response = self._request("POST", self.url, request_payload, request_timeout)
        error = self._response_error(response)
        if error:
            result = self._error_result(error, job)
            yield self._completion_event(job, result)
            return result
        body = response.get("json")
        if not isinstance(body, dict):
            result = self._error_result(
                "Error: serverless backend returned a non-JSON response.", job
            )
            yield self._completion_event(job, result)
            return result
        status_code = int(response.get("status_code") or 0)
        if not self._is_async(body, status_code):
            result = self._final_result(body, job, job.job_id)
            yield self._completion_event(job, result)
            return result

        job_id = str(body.get("job_id") or job.job_id)
        status_url = self._status_url(body)
        cancel_url = self._cancel_url(body)
        current_status = str(body.get("status") or "queued").strip().lower() or "queued"
        yield ExecutionEvent(
            "status",
            job_id,
            self.name,
            {"status": current_status, "endpoint_host": self._endpoint_host()},
        )
        poll_interval = _clamp_float(
            self.machine.get("poll_interval_seconds"), 1.0, 0.01, 60.0
        )
        configured_wait = float(self.machine.get("max_wait_seconds") or 0)
        max_wait = _clamp_float(
            configured_wait if configured_wait > 0 else (job.timeout + 30),
            60.0,
            1.0,
            3600.0,
        )
        deadline = time.monotonic() + max_wait
        while True:
            wait_until = min(time.monotonic() + poll_interval, deadline)
            while True:
                if cancel_token is not None and cancel_token.is_set():
                    self._cancel_remote(cancel_url, job_id)
                    result = ExecutionResult(
                        ok=False,
                        cancelled=True,
                        status="cancelled",
                        error="Command cancelled by user.",
                        backend=self.name,
                        job_id=job_id,
                        metadata={"endpoint_host": self._endpoint_host()},
                    )
                    yield self._completion_event(job, result)
                    return result
                now = time.monotonic()
                if now >= deadline:
                    self._cancel_remote(cancel_url, job_id)
                    result = ExecutionResult(
                        ok=False,
                        timed_out=True,
                        status="timed_out",
                        error=(
                            f"Command timed out ({int(job.timeout)}s) on "
                            "serverless backend."
                        ),
                        backend=self.name,
                        job_id=job_id,
                        metadata={"endpoint_host": self._endpoint_host()},
                    )
                    yield self._completion_event(job, result)
                    return result
                if now >= wait_until:
                    break
                # Sleep in small slices so cancellation is responsive.
                time.sleep(min(0.05, max(0.0, wait_until - now)))

            poll_response = self._request(
                "POST",
                status_url,
                {"action": "status", "job_id": job_id},
                timeout=15.0,
            )
            poll_error = self._response_error(poll_response)
            if poll_error:
                result = self._error_result(poll_error, job)
                yield self._completion_event(job, result)
                return result
            poll_body = poll_response.get("json")
            if not isinstance(poll_body, dict):
                result = self._error_result(
                    "Error: serverless backend returned a non-JSON status response.",
                    job,
                )
                yield self._completion_event(job, result)
                return result
            poll_status = int(poll_response.get("status_code") or 0)
            if not self._is_async(poll_body, poll_status):
                result = self._final_result(poll_body, job, job_id)
                yield self._completion_event(job, result)
                return result
            new_status = (
                str(poll_body.get("status") or "running").strip().lower() or "running"
            )
            if new_status != current_status:
                current_status = new_status
                yield ExecutionEvent(
                    "status",
                    job_id,
                    self.name,
                    {
                        "status": current_status,
                        "endpoint_host": self._endpoint_host(),
                    },
                )

    def stream(
        self, job: ExecutionJob, cancel_token: Any = None
    ) -> Iterator[ExecutionEvent]:
        generator = self._iter_run(job, cancel_token)
        try:
            while True:
                yield next(generator)
        except StopIteration:
            return

    def run(self, job: ExecutionJob, cancel_token: Any = None) -> ExecutionResult:
        generator = self._iter_run(job, cancel_token)
        try:
            while True:
                next(generator)
        except StopIteration as stop:
            result = stop.value
            if isinstance(result, ExecutionResult):
                return result
        return self._error_result("Error: serverless backend returned no result.", job)

    def cancel(self, job_id: str) -> bool:
        return self._cancel_remote(self._cancel_url(), str(job_id or ""))

    def job_status(self, job_id: str) -> Dict[str, Any]:
        clean_id = str(job_id or "").strip()
        if not clean_id or not self.url:
            return {"ok": False, "error": "job_id and serverless URL are required"}
        response = self._request(
            "POST",
            self._status_url({}),
            {"action": "status", "job_id": clean_id},
            timeout=15.0,
        )
        error = self._response_error(response)
        if error:
            return {"ok": False, "job_id": clean_id, "error": error}
        body = response.get("json")
        if not isinstance(body, dict):
            return {
                "ok": False,
                "job_id": clean_id,
                "error": "serverless backend returned a non-JSON status response",
            }
        status_name = str(body.get("status") or "").strip().lower()
        result: Dict[str, Any] = {
            "ok": True,
            "job_id": str(body.get("job_id") or clean_id),
            "status": status_name,
            "running": status_name in ASYNC_STATUSES,
        }
        for key in ("exit_code", "stdout", "stderr", "error"):
            if key in body:
                value = body.get(key)
                result[key] = self._redact(value) if key == "error" else value
        return result

    def status(self) -> Dict[str, Any]:
        ready = bool(self.url) and (self._has_token() or self._is_loopback())
        return {
            "backend": self.name,
            "configured": bool(self.url),
            "available": ready,
            "endpoint_host": self._endpoint_host(),
            "workspace": str(self.machine.get("workspace") or ""),
            "timeout_seconds": int(self.machine.get("timeout_seconds") or 120),
            "poll_interval_seconds": float(
                self.machine.get("poll_interval_seconds") or 1.0
            ),
            "max_wait_seconds": int(self.machine.get("max_wait_seconds") or 0),
            "supports_stream": True,
            "supports_cancel": True,
            "supports_cleanup": bool(self.machine.get("cleanup_url")),
            "protocol_version": PROTOCOL_VERSION,
        }

    def cleanup(self) -> None:
        cleanup_url = str(self.machine.get("cleanup_url") or "").strip()
        if not cleanup_url:
            return None
        self._request(
            "POST",
            cleanup_url,
            {
                "action": "cleanup",
                "workspace": str(self.machine.get("workspace") or ""),
            },
            timeout=15.0,
        )
        return None
