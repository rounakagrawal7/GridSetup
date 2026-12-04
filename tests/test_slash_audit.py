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

    def test_output_is_truncated(self):
        grid_agent._persist_slash_output("/life log", "x" * 9000)
        self.assertEqual(len(self.pb.rows[1][1]), 8000)


class SlashCompletionTests(unittest.TestCase):
    class Document:
        def __init__(self, text):
            self.text_before_cursor = text

    def completions(self, text):
        completer = grid_agent._make_slash_completer()
        return [c.text for c in completer.get_completions(self.Document(text), None)]

    def test_life_subcommands_complete(self):
        items = self.completions("/life st")
        self.assertIn("status", items)
        self.assertIn("log", self.completions("/life l"))
        self.assertIn("identity", self.completions("/life i"))

    def test_life_nested_subcommands_complete(self):
        self.assertIn("add", self.completions("/life goal a"))
        self.assertIn("done", self.completions("/life goal d"))
        self.assertIn("add", self.completions("/life commitment a"))
        self.assertIn("done", self.completions("/life commitment d"))


if __name__ == "__main__":
    unittest.main()
