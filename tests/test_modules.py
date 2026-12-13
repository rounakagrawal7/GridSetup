import unittest

import grid_agent
import grid_core.config
import grid_core.text
import grid_orchestrator
import grid_tools


class ModuleBoundaryTests(unittest.TestCase):
    def test_tools_are_extracted(self):
        self.assertIs(grid_agent.Tools, grid_tools.Tools)
        self.assertEqual(grid_tools.Tools.__module__, "grid_tools")

    def test_orchestrator_is_extracted(self):
        self.assertIs(
            grid_agent.GridOrchestrator,
            grid_orchestrator.GridOrchestrator,
        )
        self.assertEqual(
            grid_orchestrator.GridOrchestrator.__module__,
            "grid_orchestrator",
        )

    def test_tool_registry_is_still_populated(self):
        self.assertGreaterEqual(len(grid_agent.Tools.registry), 80)
        self.assertIn("web_search", grid_agent.Tools.registry)
        self.assertIn("ref_search", grid_agent.Tools.registry)

    def test_tools_own_their_tool_dependencies(self):
        for name in (
            "OSINT",
            "Vision",
            "flight_search",
            "moltbook_social",
            "google_calendar",
            "google_sheets",
            "radio_main",
            "satellite_main",
            "micro_main",
            "ctf_tool",
            "game_tool",
            "document_read_tool",
            "nuclei_scan",
            "pio_build",
            "sherlock_scan",
        ):
            self.assertTrue(hasattr(grid_tools, name), name)

    def test_tools_use_shared_config_and_text_helpers(self):
        self.assertIs(grid_tools.load_config, grid_core.config.load_config)
        self.assertIs(grid_agent.strip_markdown, grid_core.text.strip_markdown)
        self.assertIs(grid_agent.estimate_tokens, grid_core.text.estimate_tokens)
        self.assertEqual(
            grid_agent.load_config("missing-config.json"),
            {},
        )

    def test_tool_constants_moved_with_the_tools(self):
        self.assertIn("nepal", grid_tools._LOCATIONS)
        self.assertEqual(grid_tools._WMO_CODES[0], "Clear sky")
        self.assertFalse(hasattr(grid_agent, "_LOCATIONS"))
        self.assertFalse(hasattr(grid_agent, "_WMO_CODES"))


if __name__ == "__main__":
    unittest.main()
