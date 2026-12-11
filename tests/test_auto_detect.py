import unittest

from grid_agent import GridOrchestrator, Tools, strip_markdown


class FakeBackend:
    type = "ollama"
    model = "test-model"

    def chat(self, messages, temperature=0.3):
        return "summary"


class AutoDetectTests(unittest.TestCase):
    def setUp(self):
        self.orch = GridOrchestrator(FakeBackend(), None)

    def assert_call(self, text, tool, tool_input):
        result = self.orch._auto_detect_tool(text, "")
        self.assertIsNotNone(result, text)
        self.assertEqual(result[0], tool, text)
        self.assertEqual(result[1], tool_input, text)

    def test_ping_extracts_only_the_host(self):
        self.assert_call("Ping 8.8.8.8 and tell me the result.", "ping", "8.8.8.8")

    def test_dns_lookup_skips_for_and_punctuation(self):
        self.assert_call(
            "Do a DNS lookup for example.com.", "dns_lookup", "example.com"
        )

    def test_weather_strips_time_filler(self):
        self.assert_call(
            "What is the weather in Kathmandu right now?",
            "weather",
            "Kathmandu",
        )

    def test_capability_question_is_not_a_tool_call(self):
        self.assertIsNone(
            self.orch._auto_detect_tool(
                "What radio and satellite tools do you have?", ""
            )
        )

    def test_web_search_drops_summarize_instruction(self):
        self.assert_call(
            "Search the web for the latest Ollama release and summarize it in two sentences.",
            "web_search",
            "the latest Ollama release",
        )

    def test_satellite_tools_routes_to_help(self):
        self.assert_call("satellite tools", "satellite", "help")

    def test_social_history_routes_to_social(self):
        self.assert_call("show me my social history", "social", "history")
        self.assert_call("review full history of social activities", "social", "history")
        self.assert_call("search social history", "social", "history")

    def test_social_input_strips_tool_name(self):
        self.assertEqual(
            self.orch._clean_tool_input("social", "social history"),
            "history",
        )
        self.assertEqual(
            self.orch._clean_tool_input("social", "social persona set Tina"),
            "persona set Tina",
        )

    def test_parse_tool_call_accepts_inline_argument(self):
        self.assertEqual(
            Tools.parse_tool_call("TOOL_CALL: social history\nINPUT: (ignored)"),
            ("social", "history"),
        )
        self.assertEqual(
            Tools.parse_tool_call("TOOL_CALL: social\nINPUT: social history"),
            ("social", "social history"),
        )

    def test_parse_tool_call_rejects_prompt_leak(self):
        self.assertIsNone(
            Tools.parse_tool_call(
                "TOOL_CALL: web_search\nINPUT: and load procedural skills "
                "with skill_search and skill_load; use skill_read for"
            )
        )

    def test_parse_tool_call_strips_goal_status(self):
        self.assertEqual(
            Tools.parse_tool_call(
                "TOOL_CALL: list_directory\nINPUT: C:\\repo\n\nGOAL_STATUS: CONTINUE"
            ),
            ("list_directory", "C:\\repo"),
        )
        self.assertEqual(
            Tools.parse_tool_call(
                "TOOL_CALL: social\nINPUT: post general | hello\n\nGOAL_STATUS: DONE"
            ),
            ("social", "post general | hello"),
        )

    def test_parse_tool_call_stops_at_result_marker(self):
        self.assertEqual(
            Tools.parse_tool_call(
                "TOOL_CALL: ref_read\n"
                "INPUT: 8da196469f\n\n"
                "[Result:\nSource: france24.com\n"
                "Title: Houthi rebels kill 60 Yemeni soldiers\n"
                "]"
            ),
            ("ref_read", "8da196469f"),
        )

    def test_dna_feature_is_in_the_system_prompt(self):
        class EmptyMemory:
            def get_recent(self, max_pairs=5):
                return []

        orch = GridOrchestrator(FakeBackend(), EmptyMemory())
        system = orch._build_messages("tell me about your DNA feature")[0]["content"]
        self.assertIn("DNA EVOLUTION ROOMS", system)
        self.assertIn("OpenCode", system)
        self.assertIn("Level 2", system)

    def test_ref_read_uses_only_the_first_token(self):
        seen = {}

        class FakeRecaller:
            def read_ref(self, ref_id):
                seen["id"] = ref_id
                return "content"

        original = Tools.recaller
        Tools.recaller = FakeRecaller()
        try:
            result = Tools._ref_read(
                "8da196469f\n\n[Result:\nSource: france24.com\n]"
            )
        finally:
            Tools.recaller = original
        self.assertEqual(result, "content")
        self.assertEqual(seen["id"], "8da196469f")

    def test_life_notes_are_redirected_under_refs(self):
        import os
        import tempfile

        import grid_agent

        root = os.path.dirname(os.path.abspath(grid_agent.__file__))
        notes = os.path.join(root, "refs", "life")
        self.assertEqual(
            Tools._life_note_path("user_preferences_summary.txt"),
            os.path.join(notes, "user_preferences_summary.txt"),
        )
        self.assertEqual(
            Tools._life_note_path(os.path.join(root, "notes", "user.txt")),
            os.path.join(notes, "notes", "user.txt"),
        )
        keep = os.path.join(root, "refs", "life", "ok.txt")
        self.assertEqual(Tools._life_note_path(keep), keep)
        outside = os.path.join(tempfile.gettempdir(), "user.txt")
        self.assertEqual(Tools._life_note_path(outside), outside)

    def test_life_write_file_is_redirected(self):
        import os
        import tempfile

        import grid_agent

        with tempfile.TemporaryDirectory() as tmp:
            old_dir = grid_agent.LIFE_NOTES_DIR
            old_policy = Tools.policy
            grid_agent.LIFE_NOTES_DIR = tmp
            Tools.policy = type("Policy", (), {"mode": "life"})()
            try:
                result = Tools._write_file(
                    "user_preferences_summary.txt\n---\nhello"
                )
                target = os.path.join(tmp, "user_preferences_summary.txt")
                self.assertTrue(os.path.isfile(target))
                self.assertIn(target, result)
            finally:
                Tools.policy = old_policy
                grid_agent.LIFE_NOTES_DIR = old_dir

    def test_strip_markdown_for_plain_clients(self):
        clean = strip_markdown(
            "**Projects & Setup:**\n"
            "*   Item one\n"
            "*   Item two\n"
            "### Heading\n"
            "`code`\n"
            "_Durable facts_"
        )
        self.assertNotIn("**", clean)
        self.assertNotIn("*   ", clean)
        self.assertNotIn("###", clean)
        self.assertNotIn("`", clean)
        self.assertNotIn("_Durable", clean)
        self.assertIn("Projects & Setup:", clean)
        self.assertIn("- Item one", clean)
        self.assertIn("Heading", clean)
        self.assertIn("code", clean)
        self.assertIn("Durable facts", clean)

    def test_synthesis_intent(self):
        self.assertTrue(
            self.orch._wants_synthesis(
                "Search the web for the latest Ollama release and summarize it."
            )
        )
        self.assertTrue(
            self.orch._wants_synthesis("Ping 8.8.8.8 and tell me the result.")
        )
        self.assertFalse(self.orch._wants_synthesis("Show me my system info."))

    def test_parse_tool_call_accepts_hyphenated_skill_names(self):
        self.assertEqual(
            Tools.parse_tool_call("TOOL_CALL: daily-brief INPUT: (ignored)"),
            ("daily-brief", "(ignored)"),
        )


if __name__ == "__main__":
    unittest.main()
