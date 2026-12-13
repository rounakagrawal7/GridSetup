import tempfile
import unittest
from pathlib import Path

from grid_agent import GridOrchestrator, Tools, strip_markdown
from grid_core.planner import Planner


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

    def test_search_history_reports_recent_queries(self):
        import time

        old = list(Tools._search_history)
        Tools._search_history = [
            (time.time(), "raxual bihar airport project"),
            (time.time(), "Raxaul airport tender start date"),
        ]
        try:
            answer = self.orch.process(
                "what have you searched so far about raxual airport?",
                auto_detect=True,
            )
        finally:
            Tools._search_history = old
        self.assertIn("Recent searches:", answer)
        self.assertIn("raxual bihar airport project", answer)
        self.assertIn("Raxaul airport tender start date", answer)

    def test_vague_search_uses_conversation_context(self):
        class MemoryStub:
            history = [
                {
                    "role": "user",
                    "content": (
                        "hey give me news about raxual bihar airport project "
                        "how long it will take before constructions starts?"
                    ),
                },
                {"role": "assistant", "content": "previous answer"},
                {
                    "role": "user",
                    "content": (
                        "hey what have you searched so far about raxual airport ?"
                    ),
                },
                {"role": "assistant", "content": "previous answer"},
            ]

        self.orch.memory = MemoryStub()
        self.assert_call(
            "ok please search again",
            "web_search",
            "raxual bihar airport project",
        )

    def test_vague_search_without_context_is_not_literal(self):
        self.assertIsNone(
            self.orch._auto_detect_tool("ok please search again", "")
        )

    def test_planner_routes_natural_language_osint_to_search(self):
        route = Planner().route(
            "osint raxual airport construction news when will it start?"
        )
        self.assertIsNotNone(route)
        self.assertEqual(route.tool, "web_search")
        self.assertIn("raxual airport", route.tool_input.lower())
        self.assertIsNone(Planner().route("osint example.com"))

    def test_osint_natural_language_redirects_to_web_search(self):
        self.assertEqual(
            self.orch._guard_tool_choice(
                "osint",
                "raxual airport construction news when will it start?",
            ),
            (
                "web_search",
                "raxual airport construction news when will it start?",
            ),
        )
        self.assertEqual(
            self.orch._guard_tool_choice("osint", "example.com"),
            ("osint", "example.com"),
        )
        self.assertEqual(
            self.orch._guard_tool_choice("osint", "arbind.shah Nepal"),
            ("osint", "arbind.shah Nepal"),
        )

    def test_embedded_start_does_not_run_a_shell_command(self):
        self.assert_call(
            "hey can you search about raxual airport when it will goverment will start construction?",
            "web_search",
            "raxual airport when it will goverment will start construction?",
        )
        self.assert_call("start notepad", "run_command", "start notepad")
        self.assert_call("open chrome", "run_command", "start chrome")
        self.assertIsNone(
            self.orch._auto_detect_tool("can you start construction?", "")
        )

    def test_file_location_queries_do_not_route_to_radio(self):
        self.assert_call(
            "i cant find the file . can you give me file location please",
            "get_cwd",
            "",
        )
        self.assert_call(
            "where is Bunker_Survival_Plan_6Months.txt?",
            "file_search",
            "Bunker_Survival_Plan_6Months.txt",
        )
        self.assert_call(
            "file location please", "get_cwd", ""
        )
        self.assert_call(
            "find radio stations in Nepal",
            "radio",
            "browser search in Nepal",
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

        import grid_tools

        with tempfile.TemporaryDirectory() as tmp:
            old_dir = grid_tools.LIFE_NOTES_DIR
            old_policy = Tools.policy
            grid_tools.LIFE_NOTES_DIR = tmp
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
                grid_tools.LIFE_NOTES_DIR = old_dir

    def test_workspace_resolves_relative_file_operations(self):
        old_workspace = Tools.workspace
        old_policy = Tools.policy
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            Tools.workspace = root
            Tools.policy = None
            try:
                result = Tools._write_file("notes.txt\n---\nhello workspace")
                self.assertIn("notes.txt", result)
                self.assertEqual(
                    (root / "notes.txt").read_text(encoding="utf-8"),
                    "hello workspace",
                )
                self.assertIn("hello workspace", Tools._read_file("notes.txt"))
                listing = Tools._list_directory(".")
                self.assertIn("notes.txt", listing)
                self.assertEqual(Tools._get_cwd(), str(root))
                found = Tools._file_search("notes.txt")
                self.assertIn(str(root / "notes.txt"), found)
            finally:
                Tools.workspace = old_workspace
                Tools.policy = old_policy

    def test_synthesis_flags_missing_construction_start_date(self):
        reply = self.orch._synthesize_tool_result(
            "when will construction start?",
            "web_search",
            "Land acquisition is complete. The airport is targeted for commissioning by April 2029.",
        )
        self.assertIn("No source gives a confirmed construction start date", reply)

        dated = self.orch._synthesize_tool_result(
            "when will construction start?",
            "web_search",
            "Construction is expected to start in March 2027.",
        )
        self.assertNotIn(
            "No source gives a confirmed construction start date", dated
        )

    def test_pipe_tables_are_preserved_for_clients(self):
        import grid_agent

        old = grid_agent.PRESERVE_PIPE_TABLES
        grid_agent.set_preserve_pipe_tables(True)
        try:
            rendered = GridOrchestrator._render_pipe_table(
                "Before\n| A | B |\n| --- | --- |\n| 1 | 2 |\nAfter"
            )
        finally:
            grid_agent.set_preserve_pipe_tables(old)
        self.assertIn("| A | B |", rendered)
        self.assertIn("| 1 | 2 |", rendered)
        self.assertIn("Before", rendered)
        self.assertIn("After", rendered)

    def test_search_url_cleanup(self):
        self.assertEqual(
            Tools._clean_search_url(
                "//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fstory"
            ),
            "https://example.com/story",
        )
        self.assertEqual(
            Tools._clean_search_url("/go/v1/opaque-token"), ""
        )
        self.assertEqual(
            Tools._clean_search_url("https://example.com/news"),
            "https://example.com/news",
        )

    def test_config_round_trip_preserves_model(self):
        import grid_agent

        old_file = grid_agent.CONFIG_FILE
        with tempfile.TemporaryDirectory() as tmp:
            grid_agent.CONFIG_FILE = str(Path(tmp) / "config.json")
            try:
                grid_agent.save_config({"model": "gemma4:e4b"})
                self.assertEqual(
                    grid_agent.load_config().get("model"), "gemma4:e4b"
                )
            finally:
                grid_agent.CONFIG_FILE = old_file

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
