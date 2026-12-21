import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from grid_mcp import (
    MCPClient,
    MCPError,
    MCPHttpClient,
    MCPManager,
    MCPTransportError,
    _cli_main,
    discover_oauth_metadata,
    oauth_begin_flow,
    oauth_complete_flow,
    save_oauth_token,
)


ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "mcp_echo_server.py"
GRID_SERVER = ROOT / "grid_mcp_server.py"


class MCPTests(unittest.TestCase):
    def config(self, **overrides):
        entry = {
            "command": sys.executable,
            "args": [str(FIXTURE)],
            "cwd": str(ROOT),
            "enabled": True,
        }
        entry.update(overrides)
        return {"echo": entry}

    def test_client_handshake_list_and_call(self):
        client = MCPClient(
            "echo",
            sys.executable,
            [str(FIXTURE)],
            cwd=str(ROOT),
        )
        try:
            client.start()
            tools = client.list_tools()
            self.assertEqual([tool.name for tool in tools], ["echo", "add"])
            self.assertEqual(client.call_tool("echo", {"text": "hello"}), "hello")
            self.assertEqual(client.call_tool("add", {"a": 2, "b": 3}), "5.0")
        finally:
            client.close()

    def test_manager_lists_and_calls(self):
        manager = MCPManager(self.config())
        try:
            self.assertIn("echo", manager.list_servers_text())
            self.assertIn("echo", manager.list_tools_text("echo"))
            self.assertEqual(
                manager.call_text("echo", "echo", '{"text": "manager"}'),
                "manager",
            )
            self.assertEqual(
                manager.call_text("echo", "add", '{"a": 4, "b": 5}'),
                "9.0",
            )
        finally:
            manager.close_all()

    def test_allowlist_and_bad_json(self):
        manager = MCPManager(self.config(allow=["echo"]))
        try:
            self.assertIn(
                "not in the allowlist",
                manager.call_text("echo", "add", '{"a": 1, "b": 2}'),
            )
            self.assertIn(
                "must be JSON",
                manager.call_text("echo", "echo", "not json"),
            )
        finally:
            manager.close_all()

    def test_disabled_server(self):
        manager = MCPManager(self.config(enabled=False))
        self.assertIn("disabled", manager.list_servers_text())
        self.assertIn("disabled", manager.call_text("echo", "echo", "{}"))

    def test_grid_server_exposes_read_only_tools(self):
        client = MCPClient(
            "grid",
            sys.executable,
            [str(GRID_SERVER)],
            cwd=str(ROOT),
        )
        try:
            client.start()
            names = [tool.name for tool in client.list_tools()]
            self.assertIn("system_info", names)
            self.assertIn("grid_tool", names)
            for extra in (
                "memory_search",
                "storage_briefing",
                "life_status",
                "skills_list",
                "meetings_search",
                "meetings_list",
                "meetings_show",
            ):
                self.assertIn(extra, names)
            self.assertNotIn("run_command", names)
            output = client.call_tool("grid_tool", {"tool": "get_cwd", "input": ""})
            self.assertIn("GridSetup", output)
            skills = client.call_tool("skills_list", {})
            self.assertIn("Available skills", skills)
            briefing = client.call_tool("storage_briefing", {})
            self.assertIn("GRID storage briefing", briefing)
            memory = client.call_tool("memory_search", {"query": "qqzzxxvv"})
            self.assertTrue(
                "No local memory" in memory or "No local GRID database" in memory,
                memory,
            )
            meetings = client.call_tool("meetings_search", {"query": "qqzzxxvv"})
            self.assertIn("meeting notes", meetings.lower())
            meeting_list = client.call_tool("meetings_list", {})
            self.assertIn("meeting notes", meeting_list.lower())
        finally:
            client.close()

    def test_grid_server_redacted_life_status_and_memory_search(self):
        import grid_mcp_server
        from grid_life import LifeEngine

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            try:
                from grid_db import GridDB

                db = GridDB(str(base / "grid_data.duckdb"))
                life = LifeEngine(db, {})
                life.add_goal("Private goal title", "secret description")
                life.add_commitment("Call secret person", source="user")
                life.add_diary("Private diary title", "very private diary body")
                conn = db.conn
                conn.execute(
                    "INSERT INTO memory_atoms (id, session_id, fact, keywords, turn) "
                    "VALUES (1, 's', 'User prefers local-first tools', 'local', 1)"
                )
                db.close()
                status = grid_mcp_server._life_status_text(base)
                self.assertIn("GRID Life - redacted status", status)
                self.assertIn("1 active", status)
                self.assertIn("1 open", status)
                self.assertNotIn("Private goal title", status)
                self.assertNotIn("Call secret person", status)
                self.assertNotIn("very private diary body", status)
                found = grid_mcp_server._memory_search_text(
                    "local-first", base_dir=base
                )
                self.assertIn("local-first", found)
                cleaned = grid_mcp_server._call_tool(
                    "grid_tool", {"tool": "life_status", "input": ""}
                )
                self.assertTrue(cleaned["isError"])
            except ImportError:
                self.skipTest("duckdb unavailable")


class _RemoteMCPServer:
    """Tiny loopback Streamable HTTP MCP server for tests."""

    def __init__(self, *, mode="json", expected_token="", token_after_refresh="fresh"):
        self.mode = mode
        self.expected_token = expected_token
        self.token_after_refresh = token_after_refresh
        self.requests = []
        self.refreshes = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                return

            def _send_json(self, status, payload, extra_headers=None):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for key, value in (extra_headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def _send_empty(self, status):
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                parsed = urlparse(self.path)
                base = f"http://127.0.0.1:{self.server.server_address[1]}"
                if parsed.path == "/.well-known/oauth-protected-resource":
                    self._send_json(
                        200,
                        {"authorization_servers": [base]},
                    )
                    return
                if parsed.path == "/.well-known/oauth-authorization-server":
                    self._send_json(
                        200,
                        {
                            "issuer": base,
                            "authorization_endpoint": base + "/authorize",
                            "token_endpoint": base + "/token",
                            "registration_endpoint": base + "/register",
                        },
                    )
                    return
                self._send_empty(404)

            def do_POST(self):
                parsed = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                if parsed.path == "/token":
                    from urllib.parse import parse_qs

                    form = {k: v[0] for k, v in parse_qs(raw.decode("utf-8")).items()}
                    outer.requests.append(("token", form))
                    if form.get("grant_type") == "refresh_token":
                        if form.get("refresh_token") != "r1":
                            self._send_json(400, {"error": "invalid_grant"})
                            return
                        outer.refreshes += 1
                        self._send_json(
                            200,
                            {
                                "access_token": outer.token_after_refresh,
                                "refresh_token": "r2",
                                "expires_in": 3600,
                                "token_type": "Bearer",
                            },
                        )
                        return
                    if form.get("grant_type") == "authorization_code":
                        if not form.get("code_verifier") or form.get("code") != "good-code":
                            self._send_json(400, {"error": "invalid_request"})
                            return
                        self._send_json(
                            200,
                            {
                                "access_token": "oauth-access",
                                "refresh_token": "oauth-refresh",
                                "expires_in": 3600,
                                "token_type": "Bearer",
                            },
                        )
                        return
                    self._send_json(400, {"error": "unsupported_grant_type"})
                    return
                if parsed.path == "/mcp":
                    if outer.expected_token:
                        auth = self.headers.get("Authorization", "")
                        if auth != f"Bearer {outer.expected_token}":
                            self._send_json(401, {"error": "unauthorized"})
                            return
                    payload = json.loads(raw.decode("utf-8") or "{}")
                    outer.requests.append(("mcp", payload))
                    method = payload.get("method")
                    request_id = payload.get("id")
                    if method == "notifications/initialized":
                        self._send_empty(202)
                        return
                    if method == "initialize":
                        result = {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {"tools": {}},
                            "serverInfo": {"name": "remote-test", "version": "1.0"},
                        }
                    elif method == "tools/list":
                        result = {
                            "tools": [
                                {
                                    "name": "echo",
                                    "description": "Echo text",
                                    "inputSchema": {
                                        "type": "object",
                                        "properties": {"text": {"type": "string"}},
                                    },
                                }
                            ]
                        }
                    elif method == "tools/call":
                        args = (payload.get("params") or {}).get("arguments") or {}
                        result = {
                            "content": [
                                {"type": "text", "text": str(args.get("text", ""))}
                            ]
                        }
                    else:
                        self._send_json(
                            200,
                            {
                                "jsonrpc": "2.0",
                                "id": request_id,
                                "error": {"code": -32601, "message": "unknown method"},
                            },
                            {"Mcp-Session-Id": "sess-1"},
                        )
                        return
                    message = {"jsonrpc": "2.0", "id": request_id, "result": result}
                    if outer.mode == "sse":
                        body = (
                            "event: message\n"
                            f"data: {json.dumps(message)}\n\n"
                        ).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream")
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Mcp-Session-Id", "sess-1")
                        self.end_headers()
                        self.wfile.write(body)
                    else:
                        self._send_json(200, message, {"Mcp-Session-Id": "sess-1"})
                    return
                self._send_empty(404)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class RemoteMCPTests(unittest.TestCase):
    def test_http_client_json_transport_handshake_list_call_and_session(self):
        server = _RemoteMCPServer(mode="json")
        try:
            client = MCPHttpClient("remote", server.url + "/mcp")
            client.start()
            self.assertEqual(client.server_info.get("name"), "remote-test")
            self.assertEqual(client._session_id, "sess-1")
            tools = client.list_tools()
            self.assertEqual([tool.name for tool in tools], ["echo"])
            self.assertEqual(client.call_tool("echo", {"text": "hello"}), "hello")
            mcp_requests = [item for kind, item in server.requests if kind == "mcp"]
            self.assertTrue(mcp_requests)
            client.close()
        finally:
            server.close()

    def test_http_client_sse_transport(self):
        server = _RemoteMCPServer(mode="sse")
        try:
            client = MCPHttpClient("remote", server.url + "/mcp")
            client.start()
            self.assertEqual([tool.name for tool in client.list_tools()], ["echo"])
            self.assertEqual(client.call_tool("echo", {"text": "from-sse"}), "from-sse")
            client.close()
        finally:
            server.close()

    def test_remote_egress_allowlist_and_legacy_sse_rejection(self):
        with self.assertRaises(MCPTransportError):
            MCPHttpClient("blocked", "https://not-allowlisted.example/mcp").start()
        manager = MCPManager(
            {"legacy": {"url": "http://127.0.0.1:9/sse", "transport": "sse"}}
        )
        self.assertIn("legacy SSE", manager.list_tools_text("legacy"))

    def test_oauth_discovery_pkce_flow_and_token_save(self):
        server = _RemoteMCPServer()
        try:
            settings = {"url": server.url + "/mcp", "oauth": {}}
            metadata = discover_oauth_metadata(server.url + "/mcp", settings, {})
            self.assertEqual(metadata["authorization_endpoint"], server.url + "/authorize")
            self.assertEqual(metadata["token_endpoint"], server.url + "/token")
            self.assertEqual(metadata["registration_endpoint"], server.url + "/register")
            with tempfile.TemporaryDirectory() as tmp:
                token_file = Path(tmp) / "token.json"
                settings = {
                    "url": server.url + "/mcp",
                    "oauth": {
                        "client_id": "grid-client",
                        "authorization_url": server.url + "/authorize",
                        "token_url": server.url + "/token",
                        "token_file": str(token_file),
                        "scopes": ["mcp:read", "mcp:call"],
                    },
                }
                flow = oauth_begin_flow(
                    server.url + "/mcp",
                    settings,
                    redirect_uri="http://127.0.0.1:8765/callback",
                    app_config={},
                    server_name="remote",
                )
                self.assertIn("code_challenge=", flow["authorization_url"])
                self.assertIn("code_challenge_method=S256", flow["authorization_url"])
                self.assertIn("scope=mcp%3Aread+mcp%3Acall", flow["authorization_url"])
                self.assertEqual(flow["token_file"], str(token_file))
                token = oauth_complete_flow(flow, "good-code", app_config={})
                self.assertEqual(token["access_token"], "oauth-access")
                self.assertEqual(token["refresh_token"], "oauth-refresh")
                saved = json.loads(token_file.read_text(encoding="utf-8"))
                self.assertEqual(saved["access_token"], "oauth-access")
                self.assertGreater(float(saved["expires_at"]), time.time())
                token_forms = [item for kind, item in server.requests if kind == "token"]
                self.assertEqual(token_forms[-1]["code_verifier"], flow["code_verifier"])
                self.assertEqual(token_forms[-1]["grant_type"], "authorization_code")
                bad_flow = dict(flow)
                bad_flow["token_file"] = str(Path(tmp) / "bad.json")
                with self.assertRaises(MCPError):
                    oauth_complete_flow(bad_flow, "bad-code", app_config={})
        finally:
            server.close()

    def test_manager_remote_oauth_and_401_refresh(self):
        server = _RemoteMCPServer(expected_token="fresh")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                token_file = Path(tmp) / "token.json"
                save_oauth_token(
                    token_file,
                    {
                        "access_token": "stale",
                        "refresh_token": "r1",
                        "expires_at": time.time() + 3600,
                        "token_endpoint": server.url + "/token",
                        "client_id": "grid-client",
                    },
                )
                config = {
                    "remote": {
                        "url": server.url + "/mcp",
                        "oauth": {"token_file": str(token_file)},
                    }
                }
                manager = MCPManager(config, app_config={})
                try:
                    self.assertIn("url=", manager.list_servers_text())
                    self.assertIn("auth=oauth", manager.list_servers_text())
                    self.assertEqual(manager.call_text("remote", "echo", '{"text": "refreshed"}'), "refreshed")
                    self.assertEqual(server.refreshes, 1)
                    updated = json.loads(token_file.read_text(encoding="utf-8"))
                    self.assertEqual(updated["access_token"], "fresh")
                    self.assertEqual(updated["refresh_token"], "r2")
                    # A second call reuses the refreshed token without another refresh.
                    self.assertEqual(manager.call_text("remote", "echo", '{"text": "again"}'), "again")
                    self.assertEqual(server.refreshes, 1)
                finally:
                    manager.close_all()
        finally:
            server.close()

    def test_cli_oauth_begin_and_complete(self):
        server = _RemoteMCPServer()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                token_file = base / "token.json"
                pending = base / "pending.json"
                config_path = base / "config.json"
                config_path.write_text(
                    json.dumps(
                        {
                            "mcp_servers": {
                                "remote": {
                                    "url": server.url + "/mcp",
                                    "oauth": {
                                        "client_id": "grid-cli",
                                        "authorization_url": server.url + "/authorize",
                                        "token_url": server.url + "/token",
                                        "token_file": str(token_file),
                                    },
                                }
                            }
                        }
                    ),
                    encoding="utf-8",
                )
                code = _cli_main(
                    [
                        "--config",
                        str(config_path),
                        "auth",
                        "remote",
                        "--pending-file",
                        str(pending),
                    ]
                )
                self.assertEqual(code, 0)
                flow = json.loads(pending.read_text(encoding="utf-8"))
                bad = _cli_main(
                    [
                        "--config",
                        str(config_path),
                        "auth",
                        "remote",
                        "--pending-file",
                        str(pending),
                        "--code",
                        "good-code",
                        "--state",
                        "wrong-state",
                    ]
                )
                self.assertEqual(bad, 1)
                self.assertFalse(token_file.exists())
                good = _cli_main(
                    [
                        "--config",
                        str(config_path),
                        "auth",
                        "remote",
                        "--pending-file",
                        str(pending),
                        "--code",
                        "good-code",
                        "--state",
                        flow["state"],
                    ]
                )
                self.assertEqual(good, 0)
                self.assertTrue(token_file.is_file())
                self.assertFalse(pending.exists())
                self.assertEqual(
                    json.loads(token_file.read_text(encoding="utf-8"))["access_token"],
                    "oauth-access",
                )
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
