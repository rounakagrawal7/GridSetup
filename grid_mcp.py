"""Model Context Protocol (MCP) stdio client and catalog for GRID v3.

This speaks the line-delimited JSON-RPC transport used by MCP servers. It is
intentionally small: one process per configured server, lazily started, with a
timeout, bounded stderr tail, tool-list caching, guarded OAuth token-file env
injection and one reconnect attempt for transport failures. MCP tools are also
exposed to GRID's deferred discovery catalog as ``mcp__<server>__<tool>``.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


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
        except Exception:
            pass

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
            except Exception:
                pass
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass
        self.proc = None
        self._started = False
        with self._condition:
            self._condition.notify_all()


class MCPManager:
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config if isinstance(config, dict) else {}
        self.clients: Dict[str, MCPClient] = {}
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

    def client(self, name: str, force_restart: bool = False) -> MCPClient:
        with self._lock:
            existing = self.clients.get(name)
            if existing is not None:
                if not force_restart and existing.is_alive():
                    return existing
                existing.close()
                self.clients.pop(name, None)
            settings = self._settings(name)
            command = settings.get("command")
            if not command:
                raise MCPError(f"MCP server '{name}' has no command")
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
        self, name: str, fn: Callable[[MCPClient], Any]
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
                "config.json; each entry needs command and optional args."
            )
        lines = ["MCP servers:"]
        for name in self.names():
            settings = self.config.get(name) or {}
            enabled = "enabled" if settings.get("enabled", True) else "disabled"
            command = settings.get("command", "?")
            allow = settings.get("allow")
            allow_text = f"; allow={','.join(allow)}" if allow else ""
            cached = self._catalog_cache.get(name)
            cache_text = f"; cached_tools={len(cached[1])}" if cached else ""
            lines.append(
                f"  {name}: {enabled}; command={command}{allow_text}{cache_text}"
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
