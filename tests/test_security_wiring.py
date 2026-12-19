"""Regression tests for central permission wiring and P0 security fixes."""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import grid_tools
from grid_agent import Tools, build_cli_policy
from grid_core.audit import AuditLog, redact_text
from grid_core.gateway import GatewayHub
from grid_core.security import EgressError, egress_allowed, safe_request
from grid_core.subagent_jobs import get_job, start_background_subagent
from grid_core.subagents import _default_executor
from grid_core.tool_result import ToolResult
from grid_db import GridDB
from grid_permissions import (
    PermissionPolicy,
    effective_risk,
    is_destructive_action,
    policy_from_config,
    sensitive_path_reason,
)


class EmptyMemory:
    def get_recent(self, max_pairs=5):
        return []


class PolicyWiringTests(unittest.TestCase):
    def setUp(self):
        self.saved_policy = Tools.policy
        self.saved_workspace = Tools.workspace
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmp.name).resolve()
        Tools.workspace = self.workspace

    def tearDown(self):
        Tools.policy = self.saved_policy
        Tools.workspace = self.saved_workspace
        self.tmp.cleanup()

    def test_safe_execute_fails_closed_when_no_policy_is_installed(self):
        Tools.policy = None
        with mock.patch("grid_tools.load_config", return_value={}):
            read = Tools.safe_execute("read_file", "notes.txt")
            write = Tools.safe_execute(
                "write_file", f"{self.workspace / 'nope.txt'}\n---\nhello"
            )
            config = Tools.safe_execute("read_file", "config.json")
        self.assertIn("Not found", read)
        self.assertTrue(write.startswith("[Blocked] write_file:"))
        self.assertTrue(config.startswith("[Blocked] read_file:"))
        self.assertFalse((self.workspace / "nope.txt").exists())

    def test_policy_from_config_and_cli_builder_use_configured_mode(self):
        policy = policy_from_config({"permissions": {"mode": "read_only"}})
        self.assertEqual(policy.mode, "read_only")
        self.assertEqual(policy_from_config({}).mode, "ask")
        seen = []

        def approve(name, value, risk):
            seen.append((name, risk))
            return "y"

        cli = build_cli_policy(
            {"permissions": {"mode": "ask"}}, approval_callback=approve
        )
        self.assertEqual(cli.mode, "ask")
        self.assertTrue(cli.allow("system_info")[0])
        self.assertEqual(seen, [])
        allowed, _reason = cli.allow(
            "write_file", f"{self.workspace / 'cli-ok.txt'}\n---\nok"
        )
        self.assertTrue(allowed)
        self.assertEqual(seen[-1][0], "write_file")

    def test_gateway_reply_installs_its_own_policy_scope(self):
        from grid_api import GridAPIServer

        captured = {}
        target = self.workspace / "gateway_nope.txt"

        class FakeOrch:
            def process(self, prompt, stream=False):
                captured["policy"] = Tools.current_policy()
                captured["result"] = Tools.safe_execute(
                    "write_file", f"{target}\n---\nblocked"
                )
                return "blocked"

        fake_self = SimpleNamespace(
            orchestrator=FakeOrch(),
            config={"permissions": {"mode": "read_only"}},
            runtime=grid_tools,
            run_lock=None,
            _record_turn=lambda *args, **kwargs: None,
        )
        reply = GridAPIServer._gateway_reply(
            fake_self, "run a tool", channel="webhook"
        )
        self.assertEqual(reply, "blocked")
        self.assertIn("[Blocked] write_file", captured["result"])
        self.assertIsNotNone(captured["policy"])
        self.assertFalse(target.exists())
        # The temporary policy scope must not leak into the caller's context.
        self.assertIsNone(grid_tools._POLICY_OVERRIDE.get())

    def test_background_subagent_inherits_caller_policy(self):
        class FakeBackend:
            type = "fake"
            model = "fake"

            def __init__(self):
                self.turns = 0

            def chat(self, messages, temperature=0.2):
                self.turns += 1
                if any("Subagent tool result for read_file" in str(m.get("content") or "") for m in messages):
                    return "Finished with the file."
                return "TOOL_CALL: read_file\nINPUT: a.txt"

        seen_policies = []
        registry = {
            "read_file": {"fn": lambda value: f"content:{value}", "desc": "read", "input_desc": "path"}
        }

        def execute_tool(name, value):
            seen_policies.append(Tools.current_policy())
            return f"content:{value}"

        job_dir = self.workspace / "jobs"
        marker = PermissionPolicy({"mode": "read_only"})
        with Tools.policy_scope(marker):
            result = start_background_subagent(
                "coder | inspect a file",
                backend=FakeBackend(),
                config={"subagents": {"enabled": True}},
                registry=registry,
                enabled={"read_file"},
                execute_tool=execute_tool,
                workspace=str(self.workspace),
                job_dir=job_dir,
            )
        self.assertTrue(result.get("ok"), result)
        run_id = result["job"]["run_id"]
        deadline = time.time() + 8
        job = None
        while time.time() < deadline:
            job = get_job(job_dir, run_id)
            if job and job.get("status") in ("completed", "error", "cancelled"):
                break
            time.sleep(0.05)
        self.assertIsNotNone(job)
        self.assertEqual(job.get("status"), "completed", job)
        self.assertTrue(seen_policies)
        self.assertIs(seen_policies[0], marker)

    def test_default_subagent_executor_uses_live_permission_gateway(self):
        calls = []
        name = "_security_wiring_fake"
        Tools._reg(name, lambda value: calls.append(value) or "ran", "fake", "ignored")
        try:
            Tools.policy = None
            with mock.patch("grid_tools.load_config", return_value={}):
                executor = _default_executor(Tools.registry)
                result = executor(name, "hello")
            self.assertTrue(result.startswith("[Blocked]"))
            self.assertEqual(calls, [])
        finally:
            Tools.registry.pop(name, None)
            Tools.enabled.discard(name)
            Tools.SCHEMA = Tools._build_schema()

    def test_telegram_bot_handler_uses_configured_policy_scope(self):
        from grid_agent import GRID_telegram_bot

        target = self.workspace / "tg_nope.txt"
        seen = {}

        class FakeOrch:
            def process(self, text, stream=False):
                seen["policy"] = Tools.current_policy()
                seen["result"] = Tools.safe_execute(
                    "write_file", f"{target}\n---\nnope"
                )
                return "denied"

        bot = GRID_telegram_bot(None, EmptyMemory(), FakeOrch())
        with mock.patch(
            "grid_agent.load_config",
            return_value={"permissions": {"mode": "read_only"}},
        ):
            reply = bot._handle("do it")
        self.assertEqual(reply, "denied")
        self.assertIn("[Blocked] write_file", seen["result"])
        self.assertIsNotNone(seen["policy"])
        self.assertFalse(target.exists())


class SensitivePathTests(unittest.TestCase):
    def test_sensitive_and_outside_workspace_paths_are_protected(self):
        saved_workspace = Tools.workspace
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp).resolve()
            Tools.workspace = workspace
            try:
                nested = workspace / "notes.txt"
                outside = Path(tempfile.gettempdir()).resolve() / "outside_file.txt"
                self.assertEqual(
                    sensitive_path_reason("read_file", str(workspace / "config.json")),
                    "sensitive path '" + str(workspace / "config.json") + "'",
                )
                self.assertEqual(sensitive_path_reason("read_file", str(nested)), "")
                self.assertIn(
                    "outside workspace",
                    sensitive_path_reason("read_file", str(outside)),
                )
                self.assertEqual(
                    sensitive_path_reason("write_file", "notes.txt\n---\nhello"), ""
                )
                self.assertIn(
                    "sensitive path",
                    sensitive_path_reason("write_file", ".env\n---\nSECRET=1"),
                )
                self.assertEqual(
                    sensitive_path_reason(
                        "read_file", str(workspace / ".ssh" / "id_rsa")
                    ),
                    "sensitive path '" + str(workspace / ".ssh" / "id_rsa") + "'",
                )
            finally:
                Tools.workspace = saved_workspace

    def test_protected_inputs_require_approval_in_ask_auto_and_life(self):
        calls = []

        def approve(name, value, risk):
            calls.append((name, risk))
            return "y"

        for mode in ("ask", "auto", "life"):
            policy = PermissionPolicy({"mode": mode}, approval_callback=approve)
            allowed, _ = policy.allow("read_file", "config.json")
            self.assertTrue(allowed, mode)
            self.assertEqual(calls[-1], ("read_file", "protected"), mode)
        for mode in ("ask", "auto", "life"):
            policy = PermissionPolicy({"mode": mode})
            allowed, reason = policy.allow("read_file", "config.json")
            self.assertFalse(allowed, mode)
            self.assertIn("requires approval", reason)
            write_allowed, _ = policy.allow(
                "write_file", "config.json\n---\n{}"
            )
            self.assertFalse(write_allowed, mode)

    def test_effective_risk_is_input_aware(self):
        self.assertEqual(effective_risk("read_file", "config.json"), "protected")
        self.assertEqual(effective_risk("read_file", "notes.txt"), "read")
        self.assertEqual(effective_risk("subagent", "list"), "read")
        self.assertEqual(effective_risk("subagent", "coder | fix tests"), "dangerous")
        self.assertEqual(effective_risk("browser", "status"), "read")
        self.assertEqual(effective_risk("browser", "open https://example.com"), "external")
        self.assertEqual(effective_risk("social", "history"), "read")
        self.assertEqual(effective_risk("social", "post general | hi | there"), "external")

    def test_expanded_destructive_detection(self):
        self.assertTrue(is_destructive_action("run_command", "echo hi > notes.txt"))
        self.assertTrue(is_destructive_action("run_command", "Remove-Item -Recurse data"))
        self.assertTrue(is_destructive_action("run_command", "Clear-Content notes.txt"))
        self.assertTrue(is_destructive_action("run_command", "mv a.txt b.txt"))
        self.assertTrue(is_destructive_action("run_command", "shutdown /s"))
        self.assertFalse(is_destructive_action("run_command", "echo hello"))
        self.assertFalse(is_destructive_action("run_command", "dir C:\\repo"))
        self.assertTrue(
            is_destructive_action(
                "run_code", "from pathlib import Path\nPath('a.txt').write_text('x')"
            )
        )
        self.assertTrue(
            is_destructive_action(
                "run_code", "import subprocess\nsubprocess.run(['echo', 'hi'])"
            )
        )
        self.assertFalse(is_destructive_action("run_code", "print('hello')"))


class EgressSecurityTests(unittest.TestCase):
    def test_default_policy_blocks_metadata_and_private_ranges(self):
        self.assertFalse(egress_allowed("http://169.254.169.254/latest/meta-data/", {})[0])
        self.assertFalse(egress_allowed("http://10.0.0.5/admin", {})[0])
        self.assertFalse(
            egress_allowed(
                "http://169.254.169.254/",
                {"security": {"network": {"allow_private": True}}},
            )[0]
        )
        self.assertFalse(
            egress_allowed(
                "http://169.254.169.254/",
                {
                    "security": {
                        "network": {
                            "mode": "allowlist",
                            "allow": ["169.254.169.254"],
                        }
                    }
                },
            )[0]
        )
        self.assertTrue(egress_allowed("http://127.0.0.1:8771/", {})[0])
        self.assertTrue(
            egress_allowed(
                "http://10.0.0.5/admin",
                {"security": {"network": {"allow_private": True, "allow": []}}},
            )[0]
        )

    def test_safe_request_checks_every_redirect_hop(self):
        class FakeRequests:
            exceptions = SimpleNamespace(Timeout=TimeoutError, ConnectionError=OSError, HTTPError=RuntimeError)

            def __init__(self):
                self.calls = []

            def request(self, method, url, **kwargs):
                self.calls.append((method, url, kwargs.get("allow_redirects")))
                if url.startswith("https://allowed.test"):
                    return SimpleNamespace(
                        status_code=302,
                        headers={"Location": "https://evil.test/secret"},
                    )
                return SimpleNamespace(status_code=200, headers={})

        fake = FakeRequests()
        config = {
            "security": {"network": {"mode": "allowlist", "allow": ["allowed.test"]}}
        }
        with self.assertRaises(EgressError) as ctx:
            safe_request(fake, "GET", "https://allowed.test/start", config)
        self.assertIn("evil.test", str(ctx.exception))
        self.assertEqual([call[1] for call in fake.calls], ["https://allowed.test/start"])
        self.assertTrue(all(call[2] is False for call in fake.calls))

    def test_safe_request_follows_allowed_redirect_manually(self):
        class FakeRequests:
            exceptions = SimpleNamespace(Timeout=TimeoutError, ConnectionError=OSError, HTTPError=RuntimeError)

            def __init__(self):
                self.calls = []

            def request(self, method, url, **kwargs):
                self.calls.append((method, url))
                if url == "https://one.test/start":
                    return SimpleNamespace(
                        status_code=301, headers={"Location": "/next"}
                    )
                return SimpleNamespace(status_code=200, headers={}, text="ok")

        fake = FakeRequests()
        config = {
            "security": {
                "network": {
                    "mode": "allowlist",
                    "allow": ["one.test", "two.test"],
                }
            }
        }
        # Relative redirect stays on one.test.
        response = safe_request(fake, "GET", "https://one.test/start", config)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([c[1] for c in fake.calls], ["https://one.test/start", "https://one.test/next"])

        fake.calls.clear()
        # Redirect to a second allow-listed host is allowed after re-checking.
        def request(method, url, **kwargs):
            fake.calls.append((method, url))
            if url == "https://one.test/start":
                return SimpleNamespace(status_code=302, headers={"Location": "https://two.test/final"})
            return SimpleNamespace(status_code=200, headers={})

        fake.request = request
        response = safe_request(fake, "GET", "https://one.test/start", config)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [c[1] for c in fake.calls],
            ["https://one.test/start", "https://two.test/final"],
        )

    def test_web_fetch_blocks_redirect_to_denied_host(self):
        class FakeRequests:
            exceptions = SimpleNamespace(Timeout=TimeoutError, ConnectionError=OSError, HTTPError=RuntimeError)

            def __init__(self):
                self.calls = []

            def request(self, method, url, **kwargs):
                self.calls.append(url)
                if url.startswith("https://example.com"):
                    return SimpleNamespace(
                        status_code=302,
                        headers={"Location": "https://evil.test/secret"},
                    )
                return SimpleNamespace(status_code=200, headers={}, text="secret")

        fake = FakeRequests()
        config = {
            "security": {"network": {"mode": "allowlist", "allow": ["example.com"]}}
        }
        with mock.patch.object(grid_tools, "load_config", return_value=config), \
                mock.patch.object(grid_tools, "_requests", fake), \
                mock.patch.object(grid_tools, "HAS_REQUESTS", True), \
                mock.patch.object(grid_tools, "HAS_BEAUTIFULSOUP", False):
            result = Tools._web_fetch("https://example.com/start")
        self.assertIn("Blocked by security.network", result)
        self.assertEqual(fake.calls, ["https://example.com/start"])


class DatabaseAndRedactionTests(unittest.TestCase):
    def test_db_query_is_read_only_and_blocks_filesystem_functions(self):
        tmp = tempfile.TemporaryDirectory()
        path = str(Path(tmp.name) / "query.duckdb")
        db = GridDB(path)
        try:
            self.assertIn("1 row(s)", db.query("SELECT 1 AS x"))
            self.assertIn("1 row(s)", db.query("WITH c AS (SELECT 1 AS x) SELECT x FROM c"))
            self.assertIn("Error: Only read-only", db.query("WITH c AS (SELECT 1) DELETE FROM tool_logs"))
            self.assertIn("Error: Only read-only", db.query("DELETE FROM tool_logs"))
            self.assertIn("Error: Only one read-only", db.query("SELECT 1; SELECT 2"))
            self.assertIn("Only read-only", db.query("PRAGMA enable_external_access=true"))
            blocked = db.query("SELECT * FROM read_csv_auto('C:/Windows/win.ini')")
            self.assertIn("Query error:", blocked)
            self.assertIn("disabled", blocked)
            self.assertNotIn("[fonts]", blocked)
        finally:
            db.close()
            tmp.cleanup()

    def test_redaction_covers_email_pass_headers_and_tool_metadata(self):
        text = (
            "email_send a@b.com --pass supersecret "
            "Authorization: Bearer abc.def.ghi api_key=sk-1234567890abcdef"
        )
        redacted = redact_text(text)
        for secret in ("supersecret", "abc.def.ghi", "sk-1234567890abcdef"):
            self.assertNotIn(secret, redacted)
        self.assertIn("[redacted]", redacted)

        with tempfile.TemporaryDirectory() as tmp:
            audit_path = Path(tmp) / "audit.jsonl"
            log = AuditLog(str(audit_path))
            log.record("email_send", "a@b.com --pass supersecret", "sent")
            entry = json.loads(audit_path.read_text(encoding="utf-8").splitlines()[0])
            self.assertNotIn("supersecret", entry["input"])
            self.assertIn("[redacted]", entry["input"])

        result = ToolResult.from_text(
            "email_send", "ok", tool_input="a@b.com --pass supersecret"
        )
        self.assertNotIn("supersecret", result.input_preview)
        self.assertIn("[redacted]", result.input_preview)

    def test_tool_call_args_event_redacts_secrets(self):
        name = "_security_redact_echo"
        events = []
        grid_agent_module = __import__("grid_agent")
        grid_agent_module.set_event_sink(events.append)
        Tools._reg(name, lambda value: "ok", "redaction test", "text")
        try:
            Tools.execute(name, "token=supersecret --pass hidden")
        finally:
            grid_agent_module.set_event_sink(None)
            Tools.registry.pop(name, None)
            Tools.enabled.discard(name)
            Tools.SCHEMA = Tools._build_schema()
        args_events = [e for e in events if e.get("type") == "TOOL_CALL_ARGS"]
        self.assertTrue(args_events)
        delta = args_events[0]["delta"]
        self.assertNotIn("supersecret", delta)
        self.assertNotIn("hidden", delta)
        self.assertIn("[redacted]", delta)


class GatewaySignatureTests(unittest.TestCase):
    def _hub(self, **channel):
        return GatewayHub(
            {"gateway": {"channels": {"slack": channel}}}
        )

    def test_slack_signing_secret_verifies_timestamp_and_raw_body(self):
        secret = "slack-signing-secret"
        hub = self._hub(
            enabled=True,
            signing_secret=secret,
            allowed_user_ids=["U1"],
            allowed_channel_ids=["C1"],
        )
        payload = {
            "type": "event_callback",
            "event": {"type": "message", "user": "U1", "channel": "C1", "text": "hi"},
        }
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        ts = str(int(time.time()))
        sig = "v0=" + hmac.new(
            secret.encode(),
            b"v0:" + ts.encode() + b":" + raw,
            hashlib.sha256,
        ).hexdigest()
        headers = {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig}
        code, _payload = hub.process_inbound("slack", payload, headers, raw_body=raw)
        self.assertEqual(code, 200)
        # Replay with tampered raw body fails.
        code, payload_bad = hub.process_inbound(
            "slack", payload, headers, raw_body=raw + b" "
        )
        self.assertEqual(code, 403)
        self.assertIn("invalid Slack signature", payload_bad["error"])
        # Stale timestamp fails.
        old_ts = str(int(time.time()) - 1000)
        old_sig = "v0=" + hmac.new(
            secret.encode(),
            b"v0:" + old_ts.encode() + b":" + raw,
            hashlib.sha256,
        ).hexdigest()
        code, _ = hub.process_inbound(
            "slack",
            payload,
            {"X-Slack-Request-Timestamp": old_ts, "X-Slack-Signature": old_sig},
            raw_body=raw,
        )
        self.assertEqual(code, 403)

    def test_generic_hmac_signature_and_require_signature_rejects_static_secret(self):
        secret = "hook-signing-secret"
        hub = GatewayHub(
            {
                "gateway": {
                    "channels": {
                        "webhook": {
                            "enabled": True,
                            "inbound_secret": secret,
                            "require_signature": True,
                            "allowed_user_ids": ["local"],
                        }
                    }
                }
            }
        )
        payload = {"sender": "local", "text": "hi"}
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        # Static secret alone is refused when signed callbacks are required.
        code, _ = hub.process_inbound(
            "webhook", payload, {"X-Grid-Gateway-Secret": secret}, raw_body=raw
        )
        self.assertEqual(code, 403)
        ts = str(int(time.time()))
        sig = hmac.new(
            secret.encode(), ts.encode() + b"." + raw, hashlib.sha256
        ).hexdigest()
        code, _payload = hub.process_inbound(
            "webhook",
            payload,
            {
                "X-Grid-Gateway-Timestamp": ts,
                "X-Grid-Gateway-Signature": sig,
            },
            raw_body=raw,
        )
        self.assertEqual(code, 200)

    @unittest.skipUnless(
        importlib.util.find_spec("cryptography") is not None,
        "cryptography not installed",
    )
    def test_discord_ed25519_signature(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
        )
        from cryptography.hazmat.primitives.serialization import (
            Encoding,
            PublicFormat,
        )

        key = Ed25519PrivateKey.generate()
        public_hex = key.public_key().public_bytes(
            Encoding.Raw, PublicFormat.Raw
        ).hex()
        hub = GatewayHub(
            {
                "gateway": {
                    "channels": {
                        "discord": {
                            "enabled": True,
                            "public_key": public_hex,
                            "allowed_user_ids": ["D1"],
                            "allowed_channel_ids": ["DC1"],
                        }
                    }
                }
            }
        )
        payload = {"user_id": "D1", "channel_id": "DC1", "text": "hi"}
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        ts = str(int(time.time()))
        sig = key.sign(ts.encode() + raw).hex()
        code, _ = hub.process_inbound(
            "discord",
            payload,
            {"X-Signature-Timestamp": ts, "X-Signature-Ed25519": sig},
            raw_body=raw,
        )
        self.assertEqual(code, 200)
        bad = "00" * 64
        code, _ = hub.process_inbound(
            "discord",
            payload,
            {"X-Signature-Timestamp": ts, "X-Signature-Ed25519": bad},
            raw_body=raw,
        )
        self.assertEqual(code, 403)


class CookieHttpsTests(unittest.TestCase):
    def test_forwarded_https_marks_web_cookie_secure(self):
        from grid_api import GridAPIServer

        fake = SimpleNamespace(web_cookie_secure=False)
        self.assertTrue(
            GridAPIServer._forwarded_https(fake, {"X-Forwarded-Proto": "https"})
        )
        self.assertTrue(
            GridAPIServer._forwarded_https(fake, {"Forwarded": "for=1.2.3.4;proto=https"})
        )
        self.assertFalse(GridAPIServer._forwarded_https(fake, {}))
        cookie = GridAPIServer._web_cookie(
            fake,
            "token",
            60,
            secure=GridAPIServer._forwarded_https(fake, {"X-Forwarded-Proto": "https"}),
        )
        self.assertIn("Secure", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        plain = GridAPIServer._web_cookie(
            fake,
            "token",
            60,
            secure=GridAPIServer._forwarded_https(fake, {}),
        )
        self.assertNotIn("Secure", plain)


if __name__ == "__main__":
    unittest.main()
