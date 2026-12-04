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


if __name__ == "__main__":
    unittest.main()
