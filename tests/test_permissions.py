import unittest

from grid_permissions import PermissionPolicy, classify_tool


class PermissionPolicyTests(unittest.TestCase):
    def test_risk_classes(self):
        self.assertEqual(classify_tool("system_info"), "read")
        self.assertEqual(classify_tool("screenshot"), "sensitive")
        self.assertEqual(classify_tool("write_file"), "local_write")
        self.assertEqual(classify_tool("email_send"), "external")
        self.assertEqual(classify_tool("micro"), "hardware")
        self.assertEqual(classify_tool("run_command"), "dangerous")
        self.assertEqual(classify_tool("mystery_tool"), "confirm")

    def test_read_only_runs_without_approval(self):
        policy = PermissionPolicy({"mode": "ask"})
        allowed, reason = policy.allow("system_info")
        self.assertTrue(allowed)
        self.assertEqual(reason, "read-only")

    def test_external_requires_approval(self):
        policy = PermissionPolicy({"mode": "ask"})
        allowed, reason = policy.allow("email_send", "a@example.com")
        self.assertFalse(allowed)
        self.assertIn("requires approval", reason)

    def test_callback_can_allow_once(self):
        calls = []
        policy = PermissionPolicy(
            {"mode": "ask"},
            approval_callback=lambda name, arg, risk: calls.append((name, risk)) or "y",
        )
        allowed, _ = policy.allow("email_send", "a@example.com")
        self.assertTrue(allowed)
        self.assertEqual(calls, [("email_send", "external")])

    def test_always_is_remembered_for_session(self):
        policy = PermissionPolicy(
            {"mode": "ask"},
            approval_callback=lambda name, arg, risk: "a",
        )
        self.assertTrue(policy.allow("email_send")[0])
        self.assertTrue(policy.allow("email_send")[0])
        self.assertIn("email_send", policy.session_approvals)

    def test_auto_mode_allows_external_but_asks_dangerous(self):
        calls = []
        policy = PermissionPolicy(
            {"mode": "auto"},
            approval_callback=lambda name, arg, risk: calls.append(name) or False,
        )
        self.assertTrue(policy.allow("email_send")[0])
        self.assertFalse(policy.allow("run_command")[0])
        self.assertEqual(calls, ["run_command"])

    def test_life_mode_allows_normal_work(self):
        policy = PermissionPolicy({"mode": "life"})
        self.assertTrue(policy.allow("run_command", 'dir "C:\\repo"')[0])
        self.assertTrue(policy.allow("run_command", "pip list --format=freeze")[0])
        self.assertTrue(policy.allow("run_code", "print('hello')")[0])
        self.assertTrue(policy.allow("email_send", "a@example.com")[0])
        self.assertTrue(policy.allow("write_file", "notes.txt")[0])
        self.assertTrue(policy.allow("micro", "status")[0])
        self.assertTrue(
            policy.allow("social", "post general | title | body")[0]
        )

    def test_life_mode_asks_for_deletion_and_shutdown(self):
        calls = []
        policy = PermissionPolicy(
            {"mode": "life"},
            approval_callback=lambda name, arg, risk: calls.append(name) or False,
        )
        self.assertFalse(policy.allow("delete_file", "important.txt")[0])
        self.assertFalse(policy.allow("run_command", "del important.txt")[0])
        self.assertFalse(policy.allow("run_command", "Remove-Item -Recurse data")[0])
        self.assertFalse(policy.allow("run_command", "shutdown /s")[0])
        self.assertFalse(policy.allow("run_code", "import shutil; shutil.rmtree('x')")[0])
        self.assertIn("delete_file", calls)
        self.assertIn("run_command", calls)
        self.assertIn("run_code", calls)

    def test_read_only_mode_blocks_external(self):
        policy = PermissionPolicy({"mode": "read_only"})
        allowed, reason = policy.allow("email_send")
        self.assertFalse(allowed)
        self.assertIn("read-only mode", reason)

    def test_social_reads_do_not_require_approval(self):
        ask = PermissionPolicy({"mode": "ask"})
        self.assertTrue(ask.allow("social", "social history")[0])
        self.assertTrue(ask.allow("social", "feed hot 10")[0])
        self.assertTrue(ask.allow("social", "post 1234")[0])
        self.assertFalse(ask.allow("social", "post general | title | content")[0])
        self.assertFalse(ask.allow("social", "persona set Tina")[0])

        readonly = PermissionPolicy({"mode": "read_only"})
        self.assertTrue(readonly.allow("social", "history")[0])
        self.assertFalse(readonly.allow("social", "auto")[0])

    def test_deny_and_auto_approve(self):
        denied = PermissionPolicy({"deny": ["email_send"]})
        self.assertFalse(denied.allow("email_send")[0])
        approved = PermissionPolicy({"auto_approve": ["email_send"]})
        self.assertTrue(approved.allow("email_send")[0])

    def test_install_package_is_dangerous_and_approval_gated(self):
        self.assertEqual(classify_tool("install_package"), "dangerous")
        calls = []
        policy = PermissionPolicy(
            {"mode": "ask"},
            approval_callback=lambda name, arg, risk: calls.append((name, arg, risk)) or "y",
        )
        allowed, _reason = policy.allow("install_package", "youtube-transcript-api")
        self.assertTrue(allowed)
        self.assertEqual(calls[0][0], "install_package")
        self.assertIn("youtube-transcript-api", calls[0][1])
        self.assertIn("user runtime", calls[0][2])

        read_only = PermissionPolicy(
            {"mode": "read_only"},
            approval_callback=lambda *_args: calls.append(("should-not-ask",)) or "y",
        )
        blocked, reason = read_only.allow("install_package", "requests")
        self.assertFalse(blocked)
        self.assertIn("read-only", reason)
        self.assertEqual(len(calls), 1)

        denied = PermissionPolicy({"deny": ["install_package"]})
        self.assertFalse(denied.allow("install_package", "requests")[0])
        auto = PermissionPolicy({"auto_approve": ["install_package"]})
        self.assertTrue(auto.allow("install_package", "requests")[0])

    def test_install_package_rejects_invalid_spec_without_prompt(self):
        calls = []
        policy = PermissionPolicy(
            {"mode": "ask"},
            approval_callback=lambda *args: calls.append(args) or "y",
        )
        allowed, reason = policy.allow("install_package", "requests; rm -rf /")
        self.assertFalse(allowed)
        self.assertIn("invalid package", reason)
        self.assertEqual(calls, [])

    def test_auto_recovery_uses_package_install_approval(self):
        calls = []
        policy = PermissionPolicy(
            {"mode": "ask"},
            approval_callback=lambda name, arg, risk: calls.append((name, arg, risk)) or "yes",
        )
        allowed, _reason = policy.allow_package_install(
            "youtube-transcript-api",
            purpose="fetching YouTube transcripts",
            tool_name="youtube_transcript",
        )
        self.assertTrue(allowed)
        self.assertEqual(calls[0][0], "install_package")
        self.assertIn("for youtube_transcript", calls[0][1])
        self.assertIn("installs a Python package", calls[0][2])


if __name__ == "__main__":
    unittest.main()
