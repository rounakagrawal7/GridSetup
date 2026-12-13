import unittest
from unittest import mock

import grid_tools
from grid_core.sandbox import docker_command
from grid_core.security import egress_allowed, network_policy, sandbox_policy
from grid_tools import Tools


class NetworkPolicyTests(unittest.TestCase):
    def test_open_mode_allows_everything(self):
        allowed, _ = egress_allowed(
            "https://example.com",
            {"security": {"network": {"mode": "open"}}},
        )
        self.assertTrue(allowed)

    def test_allowlist_blocks_unknown_hosts(self):
        config = {
            "security": {
                "network": {
                    "mode": "allowlist",
                    "allow": ["example.com", "*.example.org"],
                    "allow_loopback": True,
                }
            }
        }
        self.assertTrue(egress_allowed("https://example.com/a", config)[0])
        self.assertTrue(egress_allowed("https://api.example.org/a", config)[0])
        allowed, reason = egress_allowed("https://evil.test/a", config)
        self.assertFalse(allowed)
        self.assertIn("not in security.network.allow", reason)

    def test_deny_wins_over_allow(self):
        config = {
            "security": {
                "network": {
                    "mode": "allowlist",
                    "allow": ["*.example.com"],
                    "deny": ["secret.example.com"],
                }
            }
        }
        self.assertFalse(
            egress_allowed("https://secret.example.com", config)[0]
        )
        self.assertTrue(
            egress_allowed("https://public.example.com", config)[0]
        )

    def test_loopback_is_allowed_by_default(self):
        config = {"security": {"network": {"mode": "allowlist"}}}
        self.assertTrue(egress_allowed("http://127.0.0.1:8771", config)[0])
        self.assertTrue(egress_allowed("http://localhost:8771", config)[0])

    def test_invalid_scheme_is_blocked(self):
        config = {"security": {"network": {"mode": "allowlist"}}}
        self.assertFalse(egress_allowed("file:///etc/passwd", config)[0])

    def test_network_defaults_are_backwards_compatible(self):
        self.assertEqual(network_policy({})["mode"], "open")
        self.assertEqual(sandbox_policy({})["mode"], "host")

    def test_web_fetch_respects_allowlist(self):
        config = {
            "security": {
                "network": {
                    "mode": "allowlist",
                    "allow": ["example.com"],
                }
            }
        }
        with mock.patch.object(grid_tools, "load_config", return_value=config):
            result = Tools._web_fetch("https://evil.test/secret")
        self.assertIn("Blocked by security.network", result)

    def test_run_command_uses_docker_sandbox(self):
        config = {"security": {"sandbox": {"mode": "docker"}}}
        with mock.patch.object(grid_tools, "load_config", return_value=config), \
                mock.patch.object(
                    grid_tools,
                    "run_sandboxed",
                    return_value="sandbox output",
                ) as run:
            result = Tools._run_command("echo hi")
        self.assertEqual("sandbox output", result)
        run.assert_called_once()
        self.assertEqual("echo hi", run.call_args.args[0])


class SandboxTests(unittest.TestCase):
    def test_docker_command_has_limits_and_no_network(self):
        policy = {
            "image": "python:3.12-slim",
            "network": "none",
            "memory": "256m",
            "cpus": "0.5",
            "pids_limit": 64,
            "user": "",
            "pull": False,
        }
        args = docker_command("echo hi", ".", policy)
        joined = " ".join(args)
        self.assertIn("--network none", joined)
        self.assertIn("--memory 256m", joined)
        self.assertIn("--cpus 0.5", joined)
        self.assertIn("--cap-drop ALL", joined)
        self.assertIn("--security-opt no-new-privileges", joined)
        self.assertIn(":/workspace", joined)
        self.assertEqual(args[-3:], ["sh", "-lc", "echo hi"])

    def test_docker_command_can_use_user_and_pull(self):
        policy = {
            "image": "alpine:3.20",
            "network": "none",
            "user": "65534:65534",
            "pull": True,
        }
        args = docker_command("id", ".", policy)
        self.assertIn("--user", args)
        self.assertIn("--pull", args)
        self.assertIn("missing", args)


if __name__ == "__main__":
    unittest.main()
