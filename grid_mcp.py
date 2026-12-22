"""Model Context Protocol (MCP) stdio + Streamable HTTP client for GRID v3.

Speaks line-delimited JSON-RPC over stdio and Streamable HTTP (JSON or SSE
responses) with OAuth 2.0 discovery, PKCE authorization-code/refresh flows and
guarded token files. One process/connection per configured server, lazily
started, with timeout, bounded stderr tail, tool-list caching, guarded OAuth
token injection and reconnect handling. MCP tools are exposed to GRID's
deferred discovery catalog as ``mcp__<server>__<tool>``.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import base64
import hashlib
import json
import os
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

try:
    import requests
except ImportError:  # pragma: no cover - requests is a GRID runtime dependency
    requests = None  # type: ignore


MCP_PROTOCOL_VERSION = "2024-11-05"
MCP_TOOL_PREFIX = "mcp__"
DEFAULT_CATALOG_TTL = 60.0
DEFAULT_RECONNECT_ATTEMPTS = 1
DEFAULT_RECONNECT_BACKOFF = 0.25
DEFAULT_SCHEMA_MAX_CHARS = 1200
DEFAULT_MAX_TOOLS_PER_SERVER = 200


class MCPError(RuntimeError):
    pass


class MCPTransportError(MCPError):
    """The MCP server process died, could not be written to, or timed out."""


@dataclass
class MCPTool:
    name: str
    description: str = ""
    input_schema: Dict[str, Any] = field(default_factory=dict)


def mcp_tool_id(server: str, tool: str) -> str:
    """Stable virtual tool name used in tool_search/tool_describe/tool_call."""
    return f"{MCP_TOOL_PREFIX}{str(server or '').strip()}__{str(tool or '').strip()}"


def parse_mcp_tool_id(name: str) -> Optional[Tuple[str, str]]:
    text = str(name or "").strip()
    if not text.startswith(MCP_TOOL_PREFIX):
        return None
    rest = text[len(MCP_TOOL_PREFIX):]
    if "__" not in rest:
        return None
    server, tool = rest.split("__", 1)
    server = server.strip()
    tool = tool.strip()
    if not server or not tool:
        return None
    return server, tool


def _short_text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _schema_input_summary(schema: Dict[str, Any]) -> str:
    if not isinstance(schema, dict):
        return "JSON object arguments"
    properties = schema.get("properties")
    if not isinstance(properties, dict) or not properties:
        return "JSON object arguments"
    required = {
        str(item) for item in (schema.get("required") or []) if str(item).strip()
    }
    names = []
    for key in list(properties.keys())[:12]:
        names.append(f"{key}*" if key in required else str(key))
    if len(properties) > 12:
        names.append("…")
    return "JSON arguments: " + ", ".join(names)


def _schema_text(schema: Any, max_chars: int) -> str:
    try:
        text = json.dumps(schema if isinstance(schema, dict) else {}, ensure_ascii=False)
    except Exception:
        text = "{}"
    limit = max(64, min(20_000, int(max_chars or DEFAULT_SCHEMA_MAX_CHARS)))
    if len(text) > limit:
        text = text[: max(0, limit - 24)].rstrip() + "…[schema truncated]"
    return text


class MCPClient:
    def __init__(
        self,
        name: str,
        command: str,
        args: Optional[List[str]] = None,
        env: Optional[Dict[str, str]] = None,
        cwd: Optional[str] = None,
        timeout: float = 30.0,
    ):
        self.name = name
        self.command = command
        self.args = list(args or [])
        self.env = dict(env or {})
        self.cwd = cwd
        self.timeout = float(timeout)
        self.proc: Optional[subprocess.Popen] = None
        self.server_info: Dict[str, Any] = {}
        self.protocol_version = MCP_PROTOCOL_VERSION
        self._next_id = 0
        self._responses: Dict[int, Dict[str, Any]] = {}
        self._condition = threading.Condition()
        self._stderr: List[str] = []
        self._started = False

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _start_process(self) -> None:
        env = os.environ.copy()
        env.update(self.env)
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.proc = subprocess.Popen(
                [self.command, *self.args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                cwd=self.cwd,
                env=env,
                **kwargs,
            )
        except OSError as exc:
            raise MCPTransportError(
                f"MCP server '{self.name}' could not start ({exc.__class__.__name__})"
            ) from exc
        self._stderr = []
        self._responses = {}
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        proc = self.proc
        if proc is None or proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                message_id = message.get("id")
                if message_id is None:
                    continue
                with self._condition:
                    self._responses[int(message_id)] = message
                    self._condition.notify_all()
        finally:
            with self._condition:
                self._condition.notify_all()

    def _read_stderr(self) -> None:
        proc = self.proc
        if proc is None or proc.stderr is None:
            return
        try:
            for line in proc.stderr:
                self._stderr.append(line.rstrip())
                if len(self._stderr) > 20:
                    self._stderr.pop(0)
        except Exception as exc:
            note_swallowed(exc, "grid_mcp.MCPClient._read_stderr")

    def _send(self, payload: Dict[str, Any]) -> None:
        if self.proc is None or self.proc.stdin is None or not self.is_alive():
            raise MCPTransportError(f"MCP server '{self.name}' is not running")
        try:
            self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except OSError as exc:
            raise MCPTransportError(
                f"Could not write to MCP server '{self.name}': {exc}"
            ) from exc

    def _request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        self._send({
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params or {},
        })
        deadline = time.monotonic() + self.timeout
        message = None
        with self._condition:
            while True:
                if request_id in self._responses:
                    message = self._responses.pop(request_id, None)
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._condition.wait(timeout=min(0.2, remaining))
                if request_id in self._responses:
                    message = self._responses.pop(request_id, None)
                    break
                if self.proc is None or self.proc.poll() is not None:
                    # One final check in case the response beat process exit.
                    message = self._responses.pop(request_id, None)
                    break
        if message is None:
            tail = "\n".join(self._stderr[-5:])
            reason = (
                "MCP server exited"
                if self.proc is None or self.proc.poll() is not None
                else "timed out"
            )
            suffix = f": {tail}" if tail else ""
            raise MCPTransportError(
                f"MCP server '{self.name}' {reason} while answering {method}{suffix}"
            )
        if "error" in message:
            error = message["error"]
            raise MCPError(f"MCP {method} failed: {error}")
        return message.get("result") or {}

    def start(self) -> "MCPClient":
        if self._started and self.is_alive():
            return self
        if self.proc is not None:
            self.close()
        self._start_process()
        result = self._request("initialize", {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "GRID", "version": "3.0"},
        })
        self.protocol_version = result.get("protocolVersion", MCP_PROTOCOL_VERSION)
        self.server_info = result.get("serverInfo") or {}
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self._started = True
        return self

    def list_tools(self) -> List[MCPTool]:
        tools: List[MCPTool] = []
        cursor: Optional[str] = None
        for _page in range(20):
            params = {"cursor": cursor} if cursor else None
            result = self._request("tools/list", params)
            for item in (result.get("tools") or []):
                if not item.get("name"):
                    continue
                tools.append(
                    MCPTool(
                        name=str(item.get("name", "")),
                        description=str(item.get("description", "")),
                        input_schema=item.get("inputSchema") or {},
                    )
                )
            cursor = str(result.get("nextCursor") or "").strip() or None
            if not cursor:
                break
        return tools

    def call_tool(self, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        result = self._request("tools/call", {
            "name": tool_name,
            "arguments": arguments or {},
        })
        content = result.get("content") or []
        chunks = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                chunks.append(str(item.get("text", "")))
            elif isinstance(item, dict):
                chunks.append(json.dumps(item, ensure_ascii=False))
        text = "\n".join(chunk for chunk in chunks if chunk)
        if result.get("isError"):
            return f"[MCP error] {text or 'tool returned an error'}"
        return text or "(no text content)"

    def close(self) -> None:
        proc = self.proc
        if proc is None:
            self._started = False
            return
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception as exc:
                note_swallowed(exc, "grid_mcp.MCPClient.close")
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception as exc:
                note_swallowed(exc, "grid_mcp.MCPClient.close")
        self.proc = None
        self._started = False
        with self._condition:
            self._condition.notify_all()


def _remote_mcp_url(settings: Dict[str, Any]) -> str:
    for key in ("url", "server_url", "endpoint"):
        value = str(settings.get(key) or "").strip()
        if value:
            return value
    return ""


def _is_remote_settings(settings: Dict[str, Any]) -> bool:
    if _remote_mcp_url(settings):
        return True
    transport = str(settings.get("transport") or settings.get("type") or "").strip().lower()
    return transport in ("http", "https", "streamable-http", "streamable_http", "remote")


def _default_oauth_token_file(server_name: str) -> Path:
    safe = "".join(
        ch if ch.isalnum() or ch in ("-", "_", ".") else "_"
        for ch in str(server_name or "").strip()
    ).strip("._") or "server"
    return Path("run") / "mcp_oauth" / f"{safe}.json"


def _oauth_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    raw = settings.get("oauth") if isinstance(settings.get("oauth"), dict) else {}
    return dict(raw)


def load_oauth_token(token_file: Path | str) -> Dict[str, Any]:
    path = Path(token_file).expanduser()
    if not path.is_file():
        return {}
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise MCPError(f"MCP OAuth token file is not readable ({exc.__class__.__name__})") from exc
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"access_token": raw}
    if not isinstance(data, dict):
        raise MCPError("MCP OAuth token file must contain JSON object or token text")
    return data


def save_oauth_token(token_file: Path | str, token: Dict[str, Any]) -> Path:
    path = Path(token_file).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(
        json.dumps(token, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    temp.replace(path)
    return path


def _oauth_token_file(settings: Dict[str, Any], server_name: str) -> Path:
    oauth = _oauth_settings(settings)
    configured = str(oauth.get("token_file") or settings.get("token_file") or "").strip()
    return Path(configured).expanduser() if configured else _default_oauth_token_file(server_name)


def _safe_http_request(
    method: str,
    url: str,
    app_config: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
):
    if requests is None:
        raise MCPError("requests is required for remote MCP HTTP transport")
    from grid_core.security import EgressError, safe_request

    if app_config is None:
        try:
            from grid_core.config import load_config

            app_config = load_config() or {}
        except Exception:
            app_config = {}
    try:
        return safe_request(requests, method, url, app_config, **kwargs)
    except EgressError as exc:
        raise MCPTransportError(f"MCP remote request blocked: {exc}") from exc


def _oauth_metadata_urls(server_url: str) -> List[str]:
    parsed = urlparse(server_url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path.rstrip("/")
    root_candidates = [
        f"{base}/.well-known/oauth-protected-resource",
        f"{base}/.well-known/oauth-authorization-server",
        f"{base}/.well-known/openid-configuration",
    ]
    if path:
        root_candidates.insert(1, f"{base}/.well-known/oauth-protected-resource{path}")
        root_candidates.append(f"{base}/.well-known/oauth-authorization-server{path}")
    return root_candidates


def discover_oauth_metadata(
    server_url: str,
    settings: Dict[str, Any],
    app_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Discover OAuth authorization/token endpoints (RFC 9728 / RFC 8414)."""
    oauth = _oauth_settings(settings)
    explicit = {
        "authorization_endpoint": str(
            oauth.get("authorization_url") or oauth.get("authorization_endpoint") or ""
        ).strip(),
        "token_endpoint": str(
            oauth.get("token_url") or oauth.get("token_endpoint") or ""
        ).strip(),
        "registration_endpoint": str(
            oauth.get("registration_url") or oauth.get("registration_endpoint") or ""
        ).strip(),
    }
    if explicit["authorization_endpoint"] and explicit["token_endpoint"]:
        return explicit
    discovered: Dict[str, Any] = dict(explicit)
    auth_servers: List[str] = []
    protected: Dict[str, Any] = {}
    for url in _oauth_metadata_urls(server_url):
        try:
            response = _safe_http_request("GET", url, app_config, timeout=8)
        except Exception:
            continue
        if int(getattr(response, "status_code", 0) or 0) not in (200, 203):
            continue
        try:
            payload = response.json()
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        if isinstance(payload.get("authorization_servers"), list) and not protected:
            protected = payload
            auth_servers = [str(item).strip().rstrip("/") for item in payload["authorization_servers"] if str(item).strip()]
        for key in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
            if payload.get(key) and not discovered.get(key):
                discovered[key] = str(payload[key]).strip()
        if discovered.get("authorization_endpoint") and discovered.get("token_endpoint"):
            return discovered
    for issuer in auth_servers:
        for suffix in (
            "/.well-known/oauth-authorization-server",
            "/.well-known/openid-configuration",
        ):
            try:
                response = _safe_http_request("GET", issuer + suffix, app_config, timeout=8)
            except Exception:
                continue
            if int(getattr(response, "status_code", 0) or 0) != 200:
                continue
            try:
                payload = response.json()
            except Exception:
                continue
            if not isinstance(payload, dict):
                continue
            for key in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
                if payload.get(key) and not discovered.get(key):
                    discovered[key] = str(payload[key]).strip()
            if discovered.get("authorization_endpoint") and discovered.get("token_endpoint"):
                return discovered
    return discovered


def _pkce_pair() -> Tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def _oauth_client_secret(oauth: Dict[str, Any]) -> str:
    env_name = str(oauth.get("client_secret_env") or "").strip()
    if env_name:
        return str(os.environ.get(env_name) or "")
    return str(oauth.get("client_secret") or "")


def _oauth_token_request(
    token_url: str,
    form: Dict[str, str],
    app_config: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    response = _safe_http_request(
        "POST",
        token_url,
        app_config,
        data=form,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        timeout=15,
    )
    status = int(getattr(response, "status_code", 0) or 0)
    try:
        payload = response.json()
    except Exception:
        payload = {}
    if status >= 400 or not isinstance(payload, dict) or not payload.get("access_token"):
        detail = ""
        if isinstance(payload, dict):
            detail = str(payload.get("error_description") or payload.get("error") or "")
        if not detail:
            detail = str(getattr(response, "text", "") or "")[:200]
        raise MCPError(f"MCP OAuth token request failed ({status}): {detail or 'no access token'}")
    expires_in = payload.get("expires_in")
    try:
        if expires_in is not None:
            payload["expires_at"] = time.time() + float(expires_in)
    except (TypeError, ValueError):
        pass
    return payload


def oauth_begin_flow(
    server_url: str,
    settings: Dict[str, Any],
    *,
    redirect_uri: str = "http://127.0.0.1:8765/callback",
    app_config: Optional[Dict[str, Any]] = None,
    server_name: str = "",
) -> Dict[str, Any]:
    """Prepare an authorization-code + PKCE OAuth flow for a remote MCP server."""
    oauth = _oauth_settings(settings)
    metadata = discover_oauth_metadata(server_url, settings, app_config)
    client_id = str(oauth.get("client_id") or settings.get("client_id") or "").strip()
    client_secret = _oauth_client_secret(oauth)
    if not client_id:
        registration = str(metadata.get("registration_endpoint") or "").strip()
        if registration:
            registered = _safe_http_request(
                "POST",
                registration,
                app_config,
                json={
                    "client_name": str(oauth.get("client_name") or "GRID MCP client"),
                    "redirect_uris": [redirect_uri],
                    "grant_types": ["authorization_code", "refresh_token"],
                    "response_types": ["code"],
                    "token_endpoint_auth_method": "none" if not client_secret else "client_secret_post",
                },
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                timeout=15,
            )
            if int(getattr(registered, "status_code", 0) or 0) >= 400:
                raise MCPError("MCP OAuth dynamic client registration failed")
            reg_data = registered.json() or {}
            client_id = str(reg_data.get("client_id") or "").strip()
            client_secret = str(reg_data.get("client_secret") or client_secret)
            if client_id and not client_secret:
                client_secret = ""
    if not client_id:
        raise MCPError("MCP OAuth client_id is not configured and no registration endpoint was discovered")
    auth_endpoint = str(metadata.get("authorization_endpoint") or "").strip()
    token_endpoint = str(metadata.get("token_endpoint") or "").strip()
    if not auth_endpoint or not token_endpoint:
        raise MCPError("MCP OAuth endpoints could not be discovered; set oauth.authorization_url and oauth.token_url")
    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(24)
    scopes = oauth.get("scopes") or oauth.get("scope") or []
    if isinstance(scopes, str):
        scope_text = scopes.strip()
    else:
        scope_text = " ".join(str(item).strip() for item in scopes if str(item).strip())
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if scope_text:
        query["scope"] = scope_text
    separator = "&" if "?" in auth_endpoint else "?"
    authorization_url = auth_endpoint + separator + urlencode(query)
    name = server_name or str(oauth.get("server_name") or "").strip() or (urlparse(server_url).hostname or "server")
    token_path = _oauth_token_file(settings, name)
    return {
        "authorization_url": authorization_url,
        "state": state,
        "code_verifier": verifier,
        "redirect_uri": redirect_uri,
        "token_endpoint": token_endpoint,
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": scope_text,
        "token_file": str(token_path),
    }


def oauth_complete_flow(
    flow: Dict[str, Any],
    code: str,
    *,
    token_file: Optional[Path | str] = None,
    app_config: Optional[Dict[str, Any]] = None,
    extra_token: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    form = {
        "grant_type": "authorization_code",
        "code": str(code),
        "redirect_uri": str(flow.get("redirect_uri") or ""),
        "client_id": str(flow.get("client_id") or ""),
        "code_verifier": str(flow.get("code_verifier") or ""),
    }
    if flow.get("client_secret"):
        form["client_secret"] = str(flow["client_secret"])
    token = _oauth_token_request(str(flow["token_endpoint"]), form, app_config)
    token.setdefault("token_endpoint", str(flow["token_endpoint"]))
    token.setdefault("client_id", str(flow["client_id"]))
    if flow.get("client_secret"):
        token.setdefault("client_secret", str(flow["client_secret"]))
    if flow.get("scope"):
        token.setdefault("scope", flow["scope"])
    if extra_token:
        token.update(extra_token)
    destination = token_file if token_file is not None else flow.get("token_file")
    if destination:
        save_oauth_token(destination, token)
    return token


def refresh_oauth_token(
    server_url: str,
    settings: Dict[str, Any],
    token: Dict[str, Any],
    *,
    token_file: Optional[Path | str] = None,
    app_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    refresh = str(token.get("refresh_token") or "").strip()
    if not refresh:
        raise MCPError("MCP OAuth token has no refresh_token")
    oauth = _oauth_settings(settings)
    token_endpoint = str(
        token.get("token_endpoint")
        or oauth.get("token_url")
        or (discover_oauth_metadata(server_url, settings, app_config) or {}).get("token_endpoint")
        or ""
    ).strip()
    if not token_endpoint:
        raise MCPError("MCP OAuth token endpoint is not available for refresh")
    client_id = str(
        token.get("client_id") or oauth.get("client_id") or settings.get("client_id") or ""
    ).strip()
    client_secret = str(token.get("client_secret") or _oauth_client_secret(oauth) or "")
    form = {
        "grant_type": "refresh_token",
        "refresh_token": refresh,
        "client_id": client_id,
    }
    if client_secret:
        form["client_secret"] = client_secret
    updated = _oauth_token_request(token_endpoint, form, app_config)
    merged = dict(token)
    merged.update(updated)
    if not merged.get("refresh_token"):
        merged["refresh_token"] = refresh
    merged.setdefault("token_endpoint", token_endpoint)
    if client_id:
        merged.setdefault("client_id", client_id)
    if token_file:
        save_oauth_token(token_file, merged)
    return merged


def oauth_http_token(
    server_name: str,
    server_url: str,
    settings: Dict[str, Any],
    *,
    force_refresh: bool = False,
    app_config: Optional[Dict[str, Any]] = None,
) -> str:
    oauth = _oauth_settings(settings)
    if not oauth and not settings.get("token_file"):
        return ""
    token_file = _oauth_token_file(settings, server_name)
    token = load_oauth_token(token_file)
    if not token:
        return ""
    access = str(token.get("access_token") or token.get("token") or "").strip()
    expires_at = 0.0
    try:
        expires_at = float(token.get("expires_at") or 0.0)
    except (TypeError, ValueError):
        expires_at = 0.0
    expired = bool(expires_at and expires_at - 60 <= time.time())
    if (force_refresh or expired) and token.get("refresh_token"):
        token = refresh_oauth_token(
            server_url,
            settings,
            token,
            token_file=token_file,
            app_config=app_config,
        )
        access = str(token.get("access_token") or "").strip()
    if force_refresh and not token.get("refresh_token") and not access:
        return ""
    return access


class MCPHttpClient:
    """Minimal Streamable HTTP MCP client (JSON or SSE responses)."""

    def __init__(
        self,
        name: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 30.0,
        *,
        token_provider: Optional[Callable[[bool], str]] = None,
        app_config: Optional[Dict[str, Any]] = None,
    ):
        parsed = urlparse(str(url or "").strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise MCPError("MCP remote url must be http:// or https://")
        if parsed.username or parsed.password:
            raise MCPError("MCP remote url must not contain credentials")
        self.name = name
        self.url = str(url).strip()
        self.headers = {str(k): str(v) for k, v in (headers or {}).items()}
        self.timeout = float(timeout)
        self.token_provider = token_provider
        self.app_config = app_config
        self.server_info: Dict[str, Any] = {}
        self.protocol_version = MCP_PROTOCOL_VERSION
        self._next_id = 0
        self._session_id = ""
        self._started = False
        self._closed = False

    def is_alive(self) -> bool:
        return bool(self._started and not self._closed)

    def _request_headers(self, *, force_refresh: bool = False) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        headers.update(self.headers)
        if "Authorization" not in headers and self.token_provider is not None:
            try:
                token = self.token_provider(force_refresh)
            except MCPError:
                raise
            except Exception as exc:
                raise MCPError(f"MCP OAuth token unavailable: {exc}") from exc
            if token:
                headers["Authorization"] = f"Bearer {token}"
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        if self._started:
            headers["MCP-Protocol-Version"] = self.protocol_version
        return headers

    @staticmethod
    def _parse_sse(text: str) -> List[Dict[str, Any]]:
        messages: List[Dict[str, Any]] = []
        data_lines: List[str] = []
        for raw_line in str(text or "").splitlines():
            line = raw_line.rstrip("\r")
            if not line:
                if data_lines:
                    blob = "\n".join(data_lines)
                    data_lines = []
                    try:
                        payload = json.loads(blob)
                    except json.JSONDecodeError:
                        payload = None
                    if isinstance(payload, dict):
                        messages.append(payload)
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
            elif line.startswith("event:") or line.startswith("id:") or line.startswith(":"):
                continue
        if data_lines:
            try:
                payload = json.loads("\n".join(data_lines))
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, dict):
                messages.append(payload)
        return messages

    def _post(
        self,
        payload: Dict[str, Any],
        *,
        expect_response: bool = True,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False)
        last_error: Optional[BaseException] = None
        for attempt in range(2):
            headers = self._request_headers(
                force_refresh=force_refresh or attempt > 0
            )
            response = None
            try:
                response = _safe_http_request(
                    "POST",
                    self.url,
                    self.app_config,
                    data=body.encode("utf-8"),
                    headers=headers,
                    timeout=self.timeout,
                )
            except MCPTransportError:
                if attempt == 0 and self.token_provider is not None:
                    force_refresh = True
                    continue
                raise
            except Exception as exc:
                raise MCPTransportError(f"MCP HTTP request failed: {exc}") from exc
            status = int(getattr(response, "status_code", 0) or 0)
            session_id = ""
            try:
                session_id = str(response.headers.get("Mcp-Session-Id") or response.headers.get("mcp-session-id") or "").strip()
            except Exception:
                session_id = ""
            if session_id:
                self._session_id = session_id
            if status == 401 and attempt == 0 and self.token_provider is not None:
                force_refresh = True
                last_error = MCPTransportError("MCP HTTP server returned 401 unauthorized")
                continue
            if status >= 400:
                detail = str(getattr(response, "text", "") or "")[:300]
                raise MCPTransportError(
                    f"MCP server '{self.name}' returned HTTP {status}: {detail or 'request failed'}"
                )
            if not expect_response:
                return {}
            content_type = ""
            try:
                content_type = str(response.headers.get("Content-Type") or response.headers.get("content-type") or "").lower()
            except Exception:
                content_type = ""
            raw_text = str(getattr(response, "text", "") or "")
            if "text/event-stream" in content_type:
                messages = self._parse_sse(raw_text)
                for message in messages:
                    if message.get("id") == payload.get("id"):
                        return message
                if messages:
                    return messages[-1]
                raise MCPTransportError(f"MCP server '{self.name}' returned an empty SSE response")
            if not raw_text.strip():
                return {}
            try:
                data = response.json()
            except Exception as exc:
                raise MCPTransportError(f"MCP server '{self.name}' returned invalid JSON") from exc
            return data if isinstance(data, dict) else {}
        raise last_error or MCPTransportError(f"MCP server '{self.name}' request failed")

    def _request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        message = self._post(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": params or {},
            },
            expect_response=True,
        )
        if "error" in message:
            raise MCPError(f"MCP {method} failed: {message['error']}")
        return message.get("result") or {}

    def start(self) -> "MCPHttpClient":
        if self.is_alive():
            return self
        self._closed = False
        result = self._request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "GRID", "version": "3.0"},
            },
        )
        self.protocol_version = result.get("protocolVersion", MCP_PROTOCOL_VERSION)
        self.server_info = result.get("serverInfo") or {}
        self._started = True
        try:
            self._post(
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                expect_response=False,
            )
        except Exception as exc:
            note_swallowed(exc, "grid_mcp.MCPHttpClient.start")
        return self

    def list_tools(self) -> List[MCPTool]:
        tools: List[MCPTool] = []
        cursor: Optional[str] = None
        for _page in range(20):
            params = {"cursor": cursor} if cursor else None
            result = self._request("tools/list", params)
            for item in (result.get("tools") or []):
                if not item.get("name"):
                    continue
                tools.append(
                    MCPTool(
                        name=str(item.get("name", "")),
                        description=str(item.get("description", "")),
                        input_schema=item.get("inputSchema") or {},
                    )
                )
            cursor = str(result.get("nextCursor") or "").strip() or None
            if not cursor:
                break
        return tools

    def call_tool(self, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        result = self._request(
            "tools/call",
            {"name": tool_name, "arguments": arguments or {}},
        )
        content = result.get("content") or []
        chunks = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                chunks.append(str(item.get("text", "")))
            elif isinstance(item, dict):
                chunks.append(json.dumps(item, ensure_ascii=False))
        text = "\n".join(chunk for chunk in chunks if chunk)
        if result.get("isError"):
            return f"[MCP error] {text or 'tool returned an error'}"
        return text or "(no text content)"

    def close(self) -> None:
        self._closed = True
        self._started = False
        self._session_id = ""


class MCPManager:
    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        app_config: Optional[Dict[str, Any]] = None,
    ):
        self.config = config if isinstance(config, dict) else {}
        self.app_config = app_config if isinstance(app_config, dict) else None
        self.clients: Dict[str, Any] = {}
        self.last_errors: Dict[str, str] = {}
        self._catalog_cache: Dict[str, Tuple[float, List[MCPTool]]] = {}
        self._lock = threading.RLock()

    def names(self) -> List[str]:
        return sorted(self.config)

    def _settings(self, name: str) -> Dict[str, Any]:
        settings = self.config.get(name)
        if not isinstance(settings, dict):
            raise MCPError(f"MCP server '{name}' is not configured")
        if settings.get("enabled", True) is False:
            raise MCPError(f"MCP server '{name}' is disabled")
        return settings

    @staticmethod
    def _oauth_env(settings: Dict[str, Any]) -> Dict[str, str]:
        env = dict(settings.get("env") or {})
        oauth = settings.get("oauth") if isinstance(settings.get("oauth"), dict) else {}
        token_file = str(
            oauth.get("token_file") or settings.get("token_file") or ""
        ).strip()
        if not token_file:
            return env
        path = Path(os.path.expanduser(token_file))
        try:
            token = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise MCPError(
                f"MCP server OAuth token file is not readable ({exc.__class__.__name__})"
            ) from exc
        if not token:
            raise MCPError("MCP server OAuth token file is empty")
        token_env = str(
            oauth.get("token_env") or oauth.get("env_var") or "MCP_OAUTH_TOKEN"
        ).strip() or "MCP_OAUTH_TOKEN"
        header_env = str(
            oauth.get("header_env") or "MCP_AUTHORIZATION"
        ).strip() or "MCP_AUTHORIZATION"
        scheme = (
            str(oauth.get("scheme") or "Bearer").strip()
            if oauth.get("scheme") is not None
            else "Bearer"
        )
        env[token_env] = token
        env[header_env] = f"{scheme} {token}".strip() if scheme else token
        return env

    def invalidate(self, name: Optional[str] = None) -> None:
        with self._lock:
            if name is None:
                self._catalog_cache.clear()
                self.last_errors.clear()
            else:
                self._catalog_cache.pop(str(name), None)
                self.last_errors.pop(str(name), None)

    def client(self, name: str, force_restart: bool = False) -> Any:
        with self._lock:
            existing = self.clients.get(name)
            if existing is not None:
                if not force_restart and existing.is_alive():
                    return existing
                existing.close()
                self.clients.pop(name, None)
            settings = self._settings(name)
            if _is_remote_settings(settings):
                url = _remote_mcp_url(settings)
                transport = str(
                    settings.get("transport") or settings.get("type") or "http"
                ).strip().lower()
                if transport == "sse":
                    raise MCPError(
                        f"MCP server '{name}' uses legacy SSE transport; "
                        "configure a Streamable HTTP url instead"
                    )
                oauth = _oauth_settings(settings)
                token_provider = None
                if oauth or settings.get("token_file"):
                    def token_provider(force_refresh: bool = False, _name=name, _url=url, _settings=settings):
                        return oauth_http_token(
                            _name,
                            _url,
                            _settings,
                            force_refresh=force_refresh,
                            app_config=self.app_config,
                        )

                headers = settings.get("headers")
                client = MCPHttpClient(
                    name=name,
                    url=url,
                    headers=headers if isinstance(headers, dict) else None,
                    timeout=float(settings.get("timeout", 30)),
                    token_provider=token_provider,
                    app_config=self.app_config,
                )
                client.start()
                self.clients[name] = client
                return client
            command = settings.get("command")
            if not command:
                raise MCPError(
                    f"MCP server '{name}' has no command or remote url"
                )
            client = MCPClient(
                name=name,
                command=str(command),
                args=settings.get("args") or [],
                env=self._oauth_env(settings),
                cwd=settings.get("cwd") or None,
                timeout=float(settings.get("timeout", 30)),
            )
            client.start()
            self.clients[name] = client
            return client

    def _call_with_reconnect(
        self, name: str, fn: Callable[[Any], Any]
    ) -> Any:
        settings = self._settings(name)
        try:
            attempts = int(settings.get("reconnect_attempts", DEFAULT_RECONNECT_ATTEMPTS))
        except (TypeError, ValueError):
            attempts = DEFAULT_RECONNECT_ATTEMPTS
        attempts = max(0, min(5, attempts))
        try:
            backoff = float(
                settings.get("reconnect_backoff_seconds", DEFAULT_RECONNECT_BACKOFF)
            )
        except (TypeError, ValueError):
            backoff = DEFAULT_RECONNECT_BACKOFF
        backoff = max(0.0, min(5.0, backoff))
        last_error: Optional[BaseException] = None
        for attempt in range(attempts + 1):
            try:
                client = self.client(name, force_restart=attempt > 0)
                return fn(client)
            except MCPTransportError as exc:
                last_error = exc
                with self._lock:
                    dead = self.clients.pop(name, None)
                    if dead is not None:
                        dead.close()
                    self._catalog_cache.pop(name, None)
                if attempt < attempts and backoff > 0:
                    time.sleep(backoff * (attempt + 1))
            except MCPError:
                raise
        raise MCPTransportError(str(last_error or f"MCP server '{name}' failed"))

    def list_tools(self, name: str, refresh: bool = False) -> List[MCPTool]:
        settings = self._settings(name)
        try:
            ttl = float(settings.get("tool_cache_seconds", DEFAULT_CATALOG_TTL))
        except (TypeError, ValueError):
            ttl = DEFAULT_CATALOG_TTL
        ttl = max(0.0, min(3600.0, ttl))
        now = time.time()
        with self._lock:
            cached = self._catalog_cache.get(name)
            if not refresh and cached is not None and now - cached[0] <= ttl:
                return list(cached[1])
        tools = self._call_with_reconnect(name, lambda client: client.list_tools())
        with self._lock:
            self._catalog_cache[name] = (now, list(tools))
            self.last_errors.pop(name, None)
        return list(tools)

    def catalog_entries(
        self,
        *,
        include_disabled: bool = False,
        schema_max_chars: Optional[int] = None,
        max_tools_per_server: Optional[int] = None,
        refresh: bool = False,
        servers: Optional[List[str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Return virtual deferred-catalog entries keyed by ``mcp__server__tool``."""
        entries: Dict[str, Dict[str, Any]] = {}
        names = (
            [str(name) for name in servers if str(name) in self.config]
            if servers is not None
            else self.names()
        )
        for name in names:
            settings = self.config.get(name) or {}
            if not isinstance(settings, dict):
                continue
            if not include_disabled and settings.get("enabled", True) is False:
                continue
            try:
                tools = self.list_tools(name, refresh=refresh)
            except MCPError as exc:
                with self._lock:
                    self.last_errors[name] = str(exc)
                continue
            try:
                limit = int(
                    max_tools_per_server
                    or settings.get("max_tools")
                    or DEFAULT_MAX_TOOLS_PER_SERVER
                )
            except (TypeError, ValueError):
                limit = DEFAULT_MAX_TOOLS_PER_SERVER
            limit = max(1, min(2000, limit))
            allow = settings.get("allow")
            allow_set = (
                {str(item) for item in allow if str(item).strip()}
                if isinstance(allow, (list, tuple))
                else set()
            )
            schema_limit = schema_max_chars
            if schema_limit is None:
                try:
                    schema_limit = int(
                        settings.get("schema_max_chars")
                        or DEFAULT_SCHEMA_MAX_CHARS
                    )
                except (TypeError, ValueError):
                    schema_limit = DEFAULT_SCHEMA_MAX_CHARS
            count = 0
            for tool in tools:
                if allow_set and tool.name not in allow_set:
                    continue
                if count >= limit:
                    with self._lock:
                        self.last_errors[name] = (
                            f"tool catalog truncated at {limit} tools"
                        )
                    break
                count += 1
                virtual = mcp_tool_id(name, tool.name)
                if parse_mcp_tool_id(virtual) != (name, tool.name):
                    continue
                input_schema = (
                    tool.input_schema if isinstance(tool.input_schema, dict) else {}
                )
                description = _short_text(
                    tool.description or f"MCP tool {tool.name} on {name}", 240
                )
                summary = "JSON arguments"
                schema_text = _schema_text(input_schema, schema_limit)
                entries[virtual] = {
                    "desc": description,
                    "input_desc": _schema_input_summary(input_schema),
                    "summary": _short_text(description, 180),
                    "signature": _schema_input_summary(input_schema),
                    "group": "mcp",
                    "group_label": "MCP tools",
                    "core": False,
                    "permission": "confirm",
                    "risk": "confirm",
                    "mcp_server": name,
                    "mcp_tool": tool.name,
                    "input_schema": input_schema,
                    "input_schema_text": schema_text,
                }
        return entries

    def list_servers_text(self) -> str:
        if not self.config:
            return (
                "No MCP servers configured. Add an 'mcp_servers' object to "
                "config.json; each entry needs command+args (stdio) or url (Streamable HTTP)."
            )
        lines = ["MCP servers:"]
        for name in self.names():
            settings = self.config.get(name) or {}
            enabled = "enabled" if settings.get("enabled", True) else "disabled"
            remote = _is_remote_settings(settings)
            endpoint = _remote_mcp_url(settings) if remote else settings.get("command", "?")
            auth = "oauth" if remote and (_oauth_settings(settings) or settings.get("token_file")) else ""
            allow = settings.get("allow")
            allow_text = f"; allow={','.join(allow)}" if allow else ""
            cached = self._catalog_cache.get(name)
            cache_text = f"; cached_tools={len(cached[1])}" if cached else ""
            label = "url" if remote else "command"
            auth_text = f"; auth={auth}" if auth else ""
            lines.append(
                f"  {name}: {enabled}; {label}={endpoint}{auth_text}{allow_text}{cache_text}"
            )
        return "\n".join(lines)

    def list_tools_text(self, name: str) -> str:
        try:
            tools = self.list_tools(name)
        except MCPError as exc:
            return f"Error: {exc}"
        if not tools:
            return f"MCP server '{name}' exposes no tools."
        lines = [f"MCP tools on '{name}':"]
        for tool in tools:
            virtual = mcp_tool_id(name, tool.name)
            lines.append(
                f"  {virtual}: {_short_text(tool.description, 240)} "
                f"({_schema_input_summary(tool.input_schema)})"
            )
        return "\n".join(lines)

    def parse_arguments(self, arguments: Any) -> Dict[str, Any]:
        if isinstance(arguments, dict):
            return dict(arguments)
        raw = str(arguments or "").strip()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise MCPError(f"MCP arguments must be JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise MCPError("MCP arguments must be a JSON object.")
        return parsed

    def call_tool(
        self,
        name: str,
        tool_name: str,
        arguments: Any = None,
    ) -> str:
        settings = self._settings(name)
        allow = settings.get("allow")
        if isinstance(allow, (list, tuple)) and allow and tool_name not in allow:
            return f"MCP tool '{tool_name}' is not in the allowlist for '{name}'."
        args = self.parse_arguments(arguments)
        return self._call_with_reconnect(
            name, lambda client: client.call_tool(tool_name, args)
        )

    def call_text(self, name: str, tool_name: str, arguments_text: str = "") -> str:
        try:
            settings = self._settings(name)
        except MCPError as exc:
            return f"Error: {exc}"
        allow = settings.get("allow")
        if isinstance(allow, (list, tuple)) and allow and tool_name not in allow:
            return f"MCP tool '{tool_name}' is not in the allowlist for '{name}'."
        try:
            return self.call_tool(name, tool_name, arguments_text)
        except (MCPError, MCPTransportError) as exc:
            return f"Error: {exc}"

    def call_virtual(self, virtual_name: str, arguments: Any = None) -> str:
        parsed = parse_mcp_tool_id(virtual_name)
        if parsed is None:
            return f"Error: '{virtual_name}' is not an MCP tool id."
        server, tool = parsed
        return self.call_text(server, tool, arguments if isinstance(arguments, str) else json.dumps(arguments or {}, ensure_ascii=False))

    def close_all(self) -> None:
        with self._lock:
            for client in list(self.clients.values()):
                client.close()
            self.clients = {}
            self._catalog_cache.clear()


def _pending_oauth_file(server_name: str) -> Path:
    return Path("run") / "mcp_oauth" / f"{server_name}.pending.json"


def _cli_main(argv: Optional[List[str]] = None) -> int:
    """Small local CLI for remote MCP debugging and OAuth login."""
    import argparse

    from grid_core.config import load_config

    parser = argparse.ArgumentParser(description="GRID MCP client utility")
    parser.add_argument("--config", default="config.json")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="list configured MCP servers")

    p_tools = sub.add_parser("tools", help="list tools exposed by a server")
    p_tools.add_argument("server")

    p_call = sub.add_parser("call", help="call one MCP tool")
    p_call.add_argument("server")
    p_call.add_argument("tool")
    p_call.add_argument("arguments", nargs="?", default="{}")
    p_call.add_argument("--raw", action="store_true", help="print raw returned text")

    p_auth = sub.add_parser("auth", help="OAuth login for a remote MCP server")
    p_auth.add_argument("server")
    p_auth.add_argument("--redirect-uri", default="")
    p_auth.add_argument("--code", default="", help="authorization code from the callback URL")
    p_auth.add_argument("--state", default="", help="state from the callback URL")
    p_auth.add_argument("--pending-file", default="")

    p_refresh = sub.add_parser("refresh", help="refresh a saved MCP OAuth token")
    p_refresh.add_argument("server")

    args = parser.parse_args(argv)
    cfg = load_config(args.config) or {}
    servers = cfg.get("mcp_servers") if isinstance(cfg, dict) else {}
    servers = servers if isinstance(servers, dict) else {}

    if args.command == "list":
        print(MCPManager(servers, app_config=cfg).list_servers_text())
        return 0

    if args.command == "tools":
        manager = MCPManager(servers, app_config=cfg)
        try:
            print(manager.list_tools_text(args.server))
        finally:
            manager.close_all()
        return 0

    if args.command == "call":
        manager = MCPManager(servers, app_config=cfg)
        try:
            output = manager.call_text(args.server, args.tool, args.arguments)
            print(output)
            return 0 if not output.startswith(("Error:", "[MCP error]")) else 1
        finally:
            manager.close_all()

    settings = servers.get(args.server)
    if not isinstance(settings, dict):
        print(f"Error: MCP server '{args.server}' is not configured", flush=True)
        return 1
    url = _remote_mcp_url(settings)
    if not url:
        print(f"Error: MCP server '{args.server}' has no remote url", flush=True)
        return 1

    if args.command == "auth":
        if args.code:
            pending_path = Path(args.pending_file) if args.pending_file else _pending_oauth_file(args.server)
            try:
                flow = json.loads(pending_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                print(f"Error: pending OAuth flow not readable: {exc}", flush=True)
                return 1
            expected_state = str(flow.get("state") or "")
            if not expected_state or args.state != expected_state:
                print("Error: OAuth state mismatch; restart auth and use the returned state.", flush=True)
                return 1
            try:
                token = oauth_complete_flow(flow, args.code, app_config=cfg)
            except (MCPError, MCPTransportError) as exc:
                print(f"Error: {exc}", flush=True)
                return 1
            try:
                pending_path.unlink()
            except OSError:
                pass
            print(
                f"OAuth token saved for '{args.server}' at {flow.get('token_file')} "
                f"(refresh_token={'yes' if token.get('refresh_token') else 'no'})."
            )
            return 0
        redirect_uri = args.redirect_uri or str(
            _oauth_settings(settings).get("redirect_uri")
            or "http://127.0.0.1:8765/callback"
        )
        try:
            flow = oauth_begin_flow(
                url,
                settings,
                redirect_uri=redirect_uri,
                app_config=cfg,
                server_name=args.server,
            )
        except (MCPError, MCPTransportError) as exc:
            print(f"Error: {exc}", flush=True)
            return 1
        pending_path = Path(args.pending_file) if args.pending_file else _pending_oauth_file(args.server)
        save_oauth_token(pending_path, flow)
        print("Open this URL in a browser and approve access:")
        print(flow["authorization_url"])
        print(
            "Then rerun: python grid_mcp.py --config "
            f"{args.config} auth {args.server} --code <CODE> --state {flow['state']}"
        )
        return 0

    if args.command == "refresh":
        token_file = _oauth_token_file(settings, args.server)
        try:
            token = load_oauth_token(token_file)
            updated = refresh_oauth_token(
                url,
                settings,
                token,
                token_file=token_file,
                app_config=cfg,
            )
        except (MCPError, MCPTransportError) as exc:
            print(f"Error: {exc}", flush=True)
            return 1
        print(
            f"OAuth token refreshed for '{args.server}' at {token_file} "
            f"(expires_at={updated.get('expires_at') or 'unknown'})."
        )
        return 0

    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_cli_main())
