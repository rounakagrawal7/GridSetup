"""HTTP/SSE client for attaching the GRID TUI to a running host.

The desktop and Android clients already speak this API. Keeping the terminal
client in its own module means the TUI has one transport layer, and the
in-process mode does not depend on HTTP.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import quote

import requests

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_URL = "http://127.0.0.1:8771"
DEFAULT_TOKEN_FILE = BASE_DIR / "run" / "api_token"


class HostError(RuntimeError):
    pass


def normalize_url(url: str) -> str:
    value = str(url or "").strip()
    if not value:
        raise HostError("a host URL is required")
    if not value.startswith(("http://", "https://")):
        value = "http://" + value
    value = value.rstrip("/")
    if value.endswith("/api/v1"):
        value = value[: -len("/api/v1")].rstrip("/")
    return value


def resolve_token(
    token: Optional[str] = None,
    token_file: Optional[str] = None,
) -> str:
    """Resolve an explicit token, the environment, or the local token file."""
    if token and str(token).strip():
        return str(token).strip()
    env_token = os.environ.get("GRID_API_TOKEN", "").strip()
    if env_token:
        return env_token
    path = Path(token_file).expanduser() if token_file else DEFAULT_TOKEN_FILE
    if not path.is_absolute():
        path = BASE_DIR / path
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise HostError(
            f"no API token found at {path}. Start the host with "
            "`python grid_agent.py --api --no-input`, or pass --token."
        ) from exc
    if not value:
        raise HostError(f"API token file is empty: {path}")
    return value


class HostClient:
    """Small, dependency-light client for the local GRID API."""

    def __init__(
        self,
        base_url: str = DEFAULT_URL,
        token: str = "",
        timeout: float = 15.0,
        stream_timeout: float = 900.0,
    ):
        self.base_url = normalize_url(base_url)
        self.token = str(token or "").strip()
        if not self.token:
            raise HostError("an API token is required")
        self.timeout = float(timeout)
        self.stream_timeout = float(stream_timeout)
        self._active = None
        self._active_lock = threading.Lock()
        self._cancelled = threading.Event()
        self.active_run_id = ""
        self.active_thread_id = ""

    # -- plumbing -------------------------------------------------------

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }

    def _request(
        self,
        method: str,
        path: str,
        payload: Optional[dict] = None,
        params: Optional[dict] = None,
        timeout: Optional[float] = None,
    ) -> dict:
        url = f"{self.base_url}{path}"
        try:
            response = requests.request(
                method,
                url,
                json=payload,
                params=params,
                headers=self.headers,
                timeout=timeout or self.timeout,
            )
        except requests.RequestException as exc:
            raise HostError(f"cannot reach {self.base_url}: {exc}") from exc
        if response.status_code >= 400:
            detail = (response.text or "").strip()[:300]
            raise HostError(
                f"{method} {path} failed with HTTP {response.status_code}"
                + (f": {detail}" if detail else "")
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise HostError(f"{method} {path} returned non-JSON data") from exc
        if isinstance(data, dict) and data.get("ok") is False:
            raise HostError(str(data.get("error") or f"{method} {path} failed"))
        return data

    # -- read endpoints -------------------------------------------------

    def health(self) -> dict:
        return self._request("GET", "/api/v1/health")

    def model_info(self) -> dict:
        return self._request("GET", "/api/v1/model")

    def provider_info(self) -> dict:
        return self._request("GET", "/api/v1/provider")

    def provider_models(
        self, provider: str, base_url: str = "", api_key: str = ""
    ) -> dict:
        return self._request(
            "POST",
            "/api/v1/provider/models",
            {
                "provider": str(provider),
                "base_url": str(base_url or ""),
                "api_key": str(api_key or ""),
            },
        )

    def set_provider(
        self,
        provider: str,
        model: str,
        base_url: str = "",
        api_key: str = "",
    ) -> dict:
        return self._request(
            "POST",
            "/api/v1/provider",
            {
                "provider": str(provider),
                "model": str(model),
                "base_url": str(base_url or ""),
                "api_key": str(api_key or ""),
            },
        )

    def tools(self) -> dict:
        return self._request("GET", "/api/v1/tools")

    def life_status(self) -> dict:
        return self._request("GET", "/api/v1/life/status")

    def dna_rooms(self, include_archived: bool = False) -> dict:
        params = {"include_archived": "1" if include_archived else "0"}
        return self._request("GET", "/api/v1/dna/rooms", params=params)

    def dna_room(self, room_id: str, after: int = 0) -> dict:
        room = quote(str(room_id), safe="")
        return self._request(
            "GET", f"/api/v1/dna/rooms/{room}", params={"after": int(after)}
        )

    def threads(self) -> dict:
        return self._request("GET", "/api/v1/threads")

    def thread(self, thread_id: str) -> dict:
        thread = quote(str(thread_id), safe="")
        return self._request("GET", f"/api/v1/threads/{thread}")

    def delete_thread(self, thread_id: str) -> dict:
        thread = quote(str(thread_id), safe="")
        return self._request("DELETE", f"/api/v1/threads/{thread}")

    def runs(self, active_only: bool = False, thread_id: str = "") -> dict:
        params: dict[str, str] = {}
        if active_only:
            params["active"] = "1"
        if thread_id:
            params["threadId"] = str(thread_id)
        return self._request("GET", "/api/v1/agent/runs", params=params or None)

    def run_info(self, run_id: str) -> dict:
        run = quote(str(run_id), safe="")
        return self._request("GET", f"/api/v1/agent/runs/{run}")

    # -- workflow workspaces -------------------------------------------

    def meetings(self, query: str = "", limit: int = 50) -> dict:
        params: dict[str, Any] = {"limit": int(limit)}
        if str(query or "").strip():
            params["q"] = str(query).strip()
        return self._request("GET", "/api/v1/meetings", params=params)

    def meeting(self, meeting_id: str) -> dict:
        meeting = quote(str(meeting_id), safe="")
        return self._request("GET", f"/api/v1/meetings/{meeting}")

    def create_meeting(self, body: dict) -> dict:
        return self._request("POST", "/api/v1/meetings", body)

    def apply_meeting_to_life(
        self, meeting_id: str, goal: bool = False
    ) -> dict:
        meeting = quote(str(meeting_id), safe="")
        return self._request(
            "POST",
            f"/api/v1/meetings/{meeting}/life",
            {"goal": bool(goal)},
        )

    def export_meeting_calendar(self, meeting_id: str) -> dict:
        meeting = quote(str(meeting_id), safe="")
        return self._request(
            "POST", f"/api/v1/meetings/{meeting}/calendar", {}
        )

    def pilot_sessions(self, limit: int = 50) -> dict:
        return self._request(
            "GET",
            "/api/v1/pilot/sessions",
            params={"limit": int(limit)},
        )

    def pilot_session(self, session_id: str) -> dict:
        session = quote(str(session_id), safe="")
        return self._request("GET", f"/api/v1/pilot/sessions/{session}")

    def create_pilot_session(self, body: dict) -> dict:
        return self._request("POST", "/api/v1/pilot/sessions", body)

    def pilot_action(self, session_id: str, body: dict) -> dict:
        session = quote(str(session_id), safe="")
        return self._request(
            "POST", f"/api/v1/pilot/sessions/{session}/action", body
        )

    def pilot_audit(self, session_id: str) -> dict:
        session = quote(str(session_id), safe="")
        return self._request(
            "GET", f"/api/v1/pilot/sessions/{session}/audit"
        )

    def design_reviews(self, limit: int = 30) -> dict:
        return self._request(
            "GET",
            "/api/v1/design-reviews",
            params={"limit": int(limit)},
        )

    def design_review(self, session_id: str) -> dict:
        session = quote(str(session_id), safe="")
        return self._request("GET", f"/api/v1/design-reviews/{session}")

    def create_design_review(self, body: dict) -> dict:
        return self._request("POST", "/api/v1/design-reviews", body)

    def design_review_action(self, session_id: str, body: dict) -> dict:
        session = quote(str(session_id), safe="")
        return self._request(
            "POST", f"/api/v1/design-reviews/{session}/action", body
        )

    def fleet_sessions(self, limit: int = 50) -> dict:
        return self._request(
            "GET",
            "/api/v1/fleet/sessions",
            params={"limit": int(limit)},
        )

    def fleet_session(self, session_id: str) -> dict:
        session = quote(str(session_id), safe="")
        return self._request("GET", f"/api/v1/fleet/sessions/{session}")

    def create_fleet_session(self, body: dict) -> dict:
        return self._request("POST", "/api/v1/fleet/sessions", body)

    def fleet_action(self, session_id: str, body: dict) -> dict:
        session = quote(str(session_id), safe="")
        return self._request(
            "POST", f"/api/v1/fleet/sessions/{session}/action", body
        )

    # -- actions --------------------------------------------------------

    def set_model(self, model: str) -> dict:
        return self._request("POST", "/api/v1/model", {"model": str(model)})

    def life_action(self, action: str) -> dict:
        action = str(action or "").strip().lower()
        if action not in ("start", "pause", "resume", "stop"):
            raise HostError(f"unsupported Life action: {action}")
        return self._request("POST", f"/api/v1/life/{action}", {})

    def dna_create(self, title: str) -> dict:
        return self._request("POST", "/api/v1/dna/rooms", {"title": str(title)})

    def dna_add_message(
        self,
        room_id: str,
        sender: str = "user",
        kind: str = "chat",
        content: str = "",
        meta: Optional[dict] = None,
    ) -> dict:
        room = quote(str(room_id), safe="")
        return self._request(
            "POST",
            f"/api/v1/dna/rooms/{room}/messages",
            {
                "sender": str(sender),
                "kind": str(kind),
                "content": str(content),
                "meta": meta or {},
            },
        )

    def dna_ask(self, room_id: str, prompt: str) -> dict:
        room = quote(str(room_id), safe="")
        return self._request(
            "POST",
            f"/api/v1/dna/rooms/{room}/ask",
            {"prompt": str(prompt)},
        )

    def dna_diff(self, proposal_id: str) -> dict:
        proposal = quote(str(proposal_id), safe="")
        return self._request(
            "GET", f"/api/v1/dna/proposals/{proposal}/diff"
        )

    def dna_propose(self, room_id: str, request: str) -> dict:
        room = quote(str(room_id), safe="")
        return self._request(
            "POST",
            f"/api/v1/dna/rooms/{room}/propose",
            {"request": str(request)},
        )

    def dna_gap(self, room_id: str, body: dict) -> dict:
        room = quote(str(room_id), safe="")
        return self._request(
            "POST", f"/api/v1/dna/rooms/{room}/gap", body
        )

    def run_tool(self, name: str, tool_input: str, approve: bool = False) -> dict:
        return self._request(
            "POST",
            "/api/v1/tools/run",
            {
                "name": str(name),
                "input": str(tool_input),
                "approve": bool(approve),
            },
        )

    def set_apikey(self, key: str, value: str) -> dict:
        return self._request(
            "POST",
            "/api/v1/apikey",
            {"key": str(key), "value": str(value)},
        )

    def dna_archive(self, room_id: str) -> dict:
        room = quote(str(room_id), safe="")
        return self._request("POST", f"/api/v1/dna/rooms/{room}/archive", {})

    def dna_decision(
        self,
        proposal_id: str,
        decision: str,
        notes: str = "",
    ) -> dict:
        decision = str(decision or "").strip().lower()
        actions = {
            "approve": "approve",
            "reject": "reject",
            "changes": "request-changes",
        }
        action = actions.get(decision)
        if action is None:
            raise HostError(f"unsupported DNA decision: {decision}")
        proposal = quote(str(proposal_id), safe="")
        body = {"notes": notes} if decision == "changes" else {}
        return self._request(
            "POST", f"/api/v1/dna/proposals/{proposal}/{action}", body
        )

    def command(self, command: str) -> dict:
        return self._request(
            "POST", "/api/v1/command", {"command": str(command)}
        )

    def approve(self, approval_id: str, decision: str) -> dict:
        approval = quote(str(approval_id), safe="")
        value = str(decision).lower()
        if value in ("always", "session"):
            value = "always"
        elif value in ("approve", "yes", "y"):
            value = "approve"
        else:
            value = "deny"
        return self._request(
            "POST",
            f"/api/v1/approvals/{approval}",
            {"decision": value},
        )

    # -- streaming run --------------------------------------------------

    def _iter_sse_response(
        self,
        response,
        on_event: Callable[[dict], None],
        last_seq: int,
        state: dict,
    ) -> int:
        for raw in response.iter_lines(decode_unicode=True):
            if self._cancelled.is_set():
                break
            if not raw:
                continue
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", "replace")
            line = raw.strip()
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data:
                continue
            try:
                event = json.loads(data)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            try:
                seq = int(event.get("seq") or 0)
            except (TypeError, ValueError):
                seq = 0
            if seq:
                last_seq = max(last_seq, seq)
            on_event(event)
            if event.get("type") in ("RUN_FINISHED", "RUN_ERROR"):
                state["completed"] = True
                break
        return last_seq

    def _stream_resume(
        self,
        run_id: str,
        thread_id: str,
        after: int,
        on_event: Callable[[dict], None],
    ) -> dict:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "text/event-stream",
        }
        self._cancelled.clear()
        state = {"completed": False}
        payload = {
            "runId": str(run_id),
            "threadId": str(thread_id),
            "after": int(after),
        }
        try:
            response = requests.post(
                f"{self.base_url}/api/v1/agent/resume",
                json=payload,
                headers=headers,
                stream=True,
                timeout=(self.timeout, self.stream_timeout),
            )
        except requests.RequestException as exc:
            raise HostError(f"cannot resume host run: {exc}") from exc
        if response.status_code >= 400:
            detail = (response.text or "").strip()[:300]
            response.close()
            raise HostError(
                f"host resume failed with HTTP {response.status_code}"
                + (f": {detail}" if detail else "")
            )
        with self._active_lock:
            self._active = response
        last_seq = int(after)
        try:
            last_seq = self._iter_sse_response(
                response, on_event, last_seq, state
            )
        except Exception as exc:
            if not self._cancelled.is_set():
                raise HostError(f"host resume stream failed: {exc}") from exc
        finally:
            with self._active_lock:
                self._active = None
            try:
                response.close()
            except Exception as exc:
                note_swallowed(exc, "grid_tui_host.HostClient._stream_resume")
        state["last_seq"] = last_seq
        return state

    def resume(
        self,
        run_id: str,
        thread_id: str,
        on_event: Callable[[dict], None],
        after: int = 0,
    ) -> None:
        run_id = str(run_id or self.active_run_id or "").strip()
        if not run_id:
            raise HostError("a run id is required to resume")
        thread_id = str(thread_id or self.active_thread_id or "").strip()
        self.active_run_id = run_id
        self.active_thread_id = thread_id
        result = self._stream_resume(run_id, thread_id, after, on_event)
        if not result.get("completed") and not self._cancelled.is_set():
            raise HostError("host stream ended before the run finished")

    def run(
        self,
        prompt: str,
        thread_id: str,
        on_event: Callable[[dict], None],
        run_id: Optional[str] = None,
    ) -> None:
        run_id = str(run_id or f"run-{uuid.uuid4().hex[:16]}")
        payload = {
            "threadId": str(thread_id),
            "runId": run_id,
            "displayPrompt": str(prompt),
            "messages": [
                {
                    "id": f"msg-{uuid.uuid4().hex[:16]}",
                    "role": "user",
                    "content": str(prompt),
                }
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "text/event-stream",
        }
        self._cancelled.clear()
        self.active_run_id = run_id
        self.active_thread_id = str(thread_id)
        try:
            response = requests.post(
                f"{self.base_url}/api/v1/agent",
                json=payload,
                headers=headers,
                stream=True,
                timeout=(self.timeout, self.stream_timeout),
            )
        except requests.RequestException as exc:
            raise HostError(f"cannot start a host run: {exc}") from exc
        if response.status_code >= 400:
            detail = (response.text or "").strip()[:300]
            response.close()
            raise HostError(
                f"host run failed with HTTP {response.status_code}"
                + (f": {detail}" if detail else "")
            )
        with self._active_lock:
            self._active = response
        state = {"completed": False}
        last_seq = 0
        try:
            last_seq = self._iter_sse_response(
                response, on_event, last_seq, state
            )
        except Exception as exc:
            if not self._cancelled.is_set():
                raise HostError(f"host stream failed: {exc}") from exc
        finally:
            with self._active_lock:
                self._active = None
            try:
                response.close()
            except Exception as exc:
                note_swallowed(exc, "grid_tui_host.HostClient.run")
        # Connection dropped mid-run: the host keeps the durable run alive;
        # replay missed events and continue streaming until it finishes.
        attempts = 0
        while (
            not state.get("completed")
            and not self._cancelled.is_set()
            and attempts < 8
        ):
            attempts += 1
            if attempts > 1:
                time.sleep(min(2.0, 0.25 * attempts))
            try:
                result = self._stream_resume(
                    run_id, str(thread_id), last_seq, on_event
                )
            except HostError:
                if attempts >= 8:
                    raise
                continue
            last_seq = int(result.get("last_seq", last_seq))
            if result.get("completed"):
                state["completed"] = True
                break

    def steer(self, text: str, run_id: Optional[str] = None) -> dict:
        target = str(run_id or self.active_run_id or "").strip()
        if not target:
            raise HostError("no active host run to steer")
        return self._request(
            "POST",
            "/api/v1/agent/steer",
            {"runId": target, "text": str(text or "")},
        )

    def disconnect(self) -> None:
        self._cancelled.set()
        with self._active_lock:
            response = self._active
        if response is not None:
            try:
                response.close()
            except Exception as exc:
                note_swallowed(exc, "grid_tui_host.HostClient.disconnect")

    def cancel(self, run_id: Optional[str] = None) -> None:
        self._cancelled.set()
        with self._active_lock:
            response = self._active
        if response is not None:
            try:
                response.close()
            except Exception as exc:
                note_swallowed(exc, "grid_tui_host.HostClient.cancel")
        target = str(run_id or self.active_run_id or "").strip()
        if target:
            try:
                self._request(
                    "POST",
                    "/api/v1/agent/cancel",
                    {"runId": target},
                    timeout=2.0,
                )
            except Exception as exc:
                note_swallowed(exc, "grid_tui_host.HostClient.cancel")
