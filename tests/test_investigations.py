"""Golden investigation scenarios for GRID's planning and answer quality."""

import unittest

from grid_agent import GridOrchestrator, Tools
from grid_core.planner import Planner


class FakeBackend:
    type = "ollama"
    model = "test-model"

    def chat(self, messages, temperature=0.3):
        return (
            "Raxaul Airport: land acquisition is complete and the project is "
            "targeted for commissioning by April 2029."
        )


class MemoryStub:
    history = []

    def get_recent(self, max_pairs=5):
        return []


class InvestigationGoldenTests(unittest.TestCase):
    def setUp(self):
        self.orch = GridOrchestrator(FakeBackend(), MemoryStub())

    def test_search_history_shortcut_does_not_capture_autopilot_prompt(self):
        prompt = (
            "You are GRID, the persistent agent awake on the desktop.\n"
            "Local context:\n"
            "- user asked: what have you searched so far about raxual airport?\n"
            "Goal:\nReview the user's time zone.\n"
        )
        answer = self.orch.process(
            prompt, stream=False, auto_detect=False
        )
        self.assertNotIn("No web searches have been run", answer)
        self.assertNotIn("Recent searches:", answer)

    def test_raxaul_prompt_uses_web_search_not_radio_or_shell(self):
        route = Planner(self.orch.memory).route(
            "search about Raxaul airport construction start date latest news "
            "and summarize with dates and sources"
        )
        self.assertIsNone(route)  # generic web search is handled later
        detected = self.orch._auto_detect_tool(
            "search about Raxaul airport construction start date latest news "
            "and summarize with dates and sources",
            "",
        )
        self.assertIsNotNone(detected)
        self.assertEqual(detected[0], "web_search")
        self.assertIn("Raxaul airport", detected[1])

    def test_raxaul_answer_cites_date_and_admits_missing_start(self):
        fixture = (
            "Search results:\n"
            "1. Bihar Airports: Raxaul, Muzaffarpur and Purnia to Take Off by 2028-29\n"
            "   URL: https://patnapress.com/bihar-new-airports-raxaul\n"
            "   Sep 8, 2026: Raxaul Airport is targeted for commissioning by April 2029.\n"
            "2. Airport projects pick up pace across state\n"
            "   URL: https://timesofindia.indiatimes.com/city/patna/airport-projects\n"
            "   Sep 8, 2026: Land acquisition for the proposed Raxaul airport is complete."
        )
        old_fn = Tools.registry["web_search"]["fn"]
        old_policy = Tools.policy
        Tools.registry["web_search"]["fn"] = lambda _query: fixture
        Tools.policy = None
        try:
            answer = self.orch.process(
                "search about Raxaul airport construction start date latest news "
                "and summarize with dates and sources",
                stream=False,
                auto_detect=True,
            )
        finally:
            Tools.registry["web_search"]["fn"] = old_fn
            Tools.policy = old_policy
        self.assertIn("April 2029", answer)
        self.assertIn("No source gives a confirmed construction start date", answer)

    def test_vague_search_uses_previous_raxaul_topic(self):
        self.orch.memory.history = [
            {
                "role": "user",
                "content": (
                    "hey give me news about raxual bihar airport project "
                    "how long it will take before constructions starts?"
                ),
            },
            {"role": "assistant", "content": "previous answer"},
        ]
        detected = self.orch._auto_detect_tool(
            "ok please search again", ""
        )
        self.assertIsNotNone(detected)
        self.assertEqual(detected[0], "web_search")
        self.assertIn("raxual bihar airport project", detected[1])


if __name__ == "__main__":
    unittest.main()
