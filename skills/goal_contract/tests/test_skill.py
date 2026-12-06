import unittest

from goal_contract import run


class GoalContractTests(unittest.TestCase):
    def test_contract_quotes_goal_and_has_gate(self):
        text = run("  Ship   a small   skill  ")
        self.assertIn("Goal: Ship a small skill", text)
        self.assertIn("Acceptance criteria", text)
        self.assertIn("Verification step", text)
        self.assertIn("before any tool calls", text)
        self.assertEqual(text.count("| pending |"), 3)

    def test_empty_goal_requests_a_restatement(self):
        text = run("   ")
        self.assertIn("Stop", text)
        self.assertIn("(missing)", text)

    def test_long_goal_is_truncated(self):
        text = run("x" * 500)
        self.assertIn("...", text)
        self.assertLess(len(text), 1600)


if __name__ == "__main__":
    unittest.main()
