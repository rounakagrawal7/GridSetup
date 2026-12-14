import unittest

import grid_agent


class FakePocketBase:
    def __init__(self, token="token"):
        self.token = token
        self.rows = []

    def sync_conversation(self, role, content, session_id):
        self.rows.append((role, content, session_id))


class SlashAuditTests(unittest.TestCase):
    def setUp(self):
        self._saved = grid_agent.Tools.pb
        self.pb = FakePocketBase()
        grid_agent.Tools.pb = self.pb

    def tearDown(self):
        grid_agent.Tools.pb = self._saved

    def test_life_command_and_output_are_persisted(self):
        grid_agent._persist_slash_output(
            "/life status",
            "GRID Life - status\n  State: awake",
        )
        self.assertEqual(
            self.pb.rows,
            [
                ("user", "/life status", "grid"),
                ("assistant", "GRID Life - status\n  State: awake", "grid"),
            ],
        )

    def test_blank_output_is_skipped(self):
        grid_agent._persist_slash_output("/life status", "   \n")
        self.assertEqual(self.pb.rows, [])

    def test_missing_token_is_skipped(self):
        grid_agent.Tools.pb = FakePocketBase(token="")
        grid_agent._persist_slash_output("/life log", "logged")
        self.assertEqual(grid_agent.Tools.pb.rows, [])

    def test_long_output_is_chunked_not_dropped(self):
        grid_agent._persist_slash_output("/life", "x" * 9000)
        rows = self.pb.rows
        self.assertEqual(rows[0], ("user", "/life", "grid"))
        assistants = [content for role, content, _sid in rows if role == "assistant"]
        self.assertGreater(len(assistants), 1)
        self.assertIn("x" * 4000, "\n".join(assistants))
        self.assertTrue(all(len(content) <= 4200 for content in assistants))

    def test_output_chunk_size_can_be_overridden(self):
        grid_agent._persist_slash_output("/life", "x" * 100, chunk_size=10)
        assistants = [
            content for role, content, _sid in self.pb.rows if role == "assistant"
        ]
        self.assertEqual(len(assistants), 10)


class SlashCompletionTests(unittest.TestCase):
    def pairs(self, text):
        return grid_agent._slash_completion_pairs(text)

    def test_life_subcommands_complete(self):
        self.assertIn(("status", "/life"), self.pairs("/life st"))
        self.assertIn(("log", "/life"), self.pairs("/life l"))
        self.assertIn(("identity", "/life"), self.pairs("/life i"))
        values = [value for value, _meta in self.pairs("/life ")]
        for expected in (
            "status", "show", "help", "log", "diary", "goals", "goal",
            "commitments", "commitment", "pause", "resume", "identity",
        ):
            self.assertIn(expected, values)
        for removed in ("awake", "wake", "tick"):
            self.assertNotIn(removed, values)

    def test_life_nested_subcommands_complete(self):
        self.assertIn(("add", "/life goal"), self.pairs("/life goal a"))
        self.assertIn(("done", "/life goal"), self.pairs("/life goal d"))
        self.assertIn(("add", "/life commitment"), self.pairs("/life commitment a"))
        self.assertIn(("done", "/life commitment"), self.pairs("/life commitment d"))

    def test_memory_command_and_subcommands_complete(self):
        self.assertIn(("/memory", "View, recall or clear layered memory"), self.pairs("/mem"))
        values = [value for value, _meta in self.pairs("/memory ")]
        for expected in (
            "status", "list", "search", "profile", "add", "forget",
            "forget-item", "edit", "tombstones", "build-profile",
            "clear-profile", "clear",
        ):
            self.assertIn(expected, values)
        self.assertEqual(
            self.pairs("/memory forget-i"),
            [("forget-item", "/memory")],
        )
        self.assertEqual(self.pairs("/memory ed"), [("edit", "/memory")])
        self.assertEqual(self.pairs("/memory to"), [("tombstones", "/memory")])

    def test_security_command_and_subcommands_complete(self):
        self.assertIn("/security", [value for value, _meta in self.pairs("/sec")])
        values = [value for value, _meta in self.pairs("/security ")]
        for expected in ("status", "safe", "trusted_local", "allow", "deny", "remove"):
            self.assertIn(expected, values)
        self.assertEqual(
            self.pairs("/security tru"),
            [("trusted_local", "/security")],
        )
        self.assertEqual(self.pairs("/security rem"), [("remove", "/security")])

    def test_subagents_command_and_subcommands_complete(self):
        self.assertIn(
            "/subagents", [value for value, _meta in self.pairs("/sub")]
        )
        values = [value for value, _meta in self.pairs("/subagents ")]
        for expected in ("status", "roles", "history", "run"):
            self.assertIn(expected, values)
        self.assertEqual(self.pairs("/subagents ro"), [("roles", "/subagents")])
        self.assertEqual(self.pairs("/subagents hi"), [("history", "/subagents")])

    def test_browser_command_and_subcommands_complete(self):
        from grid_core.browser import BROWSER_COMMANDS

        self.assertIn(
            "/browser", [value for value, _meta in self.pairs("/brow")]
        )
        values = [value for value, _meta in self.pairs("/browser ")]
        for expected in BROWSER_COMMANDS:
            self.assertIn(expected, values)
        self.assertEqual(
            self.pairs("/browser scre"), [("screenshot", "/browser")]
        )
        self.assertEqual(self.pairs("/browser fi"), [("fill", "/browser")])

    def test_voice_command_and_subcommands_complete(self):
        from grid_core.voice import VOICE_COMMANDS

        self.assertIn("/voice", [value for value, _meta in self.pairs("/voi")])
        values = [value for value, _meta in self.pairs("/voice ")]
        for expected in VOICE_COMMANDS:
            self.assertIn(expected, values)
        self.assertEqual(self.pairs("/voice spe"), [("speak", "/voice")])
        self.assertEqual(self.pairs("/voice auto"), [("auto", "/voice")])

    def test_non_slash_text_has_no_completions(self):
        self.assertEqual(self.pairs("hello"), [])


if __name__ == "__main__":
    unittest.main()
