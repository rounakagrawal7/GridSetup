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

    def test_tool_domains_split_with_compatibility_wrappers(self):
        import grid_core.tool_comms as tool_comms
        import grid_core.tool_data as tool_data
        import grid_core.tool_osint_tools as tool_osint

        self.assertIs(grid_tools._LOCATIONS, tool_data._LOCATIONS)
        self.assertIs(grid_tools._WMO_CODES, tool_data._WMO_CODES)
        self.assertEqual(tool_comms._nc_listen.__module__, "grid_core.tool_comms")
        self.assertEqual(tool_osint._osint_impl.__module__, "grid_core.tool_osint_tools")
        self.assertEqual(grid_tools.Tools._nc_listen.__module__, "grid_tools")
        self.assertEqual(grid_tools.Tools._osint_impl.__module__, "grid_tools")
        self.assertIn("OSINT", grid_tools.Tools._osint("help"))

    def test_agent_memory_and_llm_backend_split(self):
        import grid_core.llm_backend as llm_backend
        import grid_core.recaller as recaller_module

        self.assertIs(grid_agent.LLMBackend, llm_backend.LLMBackend)
        self.assertEqual(grid_agent.LLMBackend.__module__, "grid_core.llm_backend")
        self.assertIs(grid_agent.Recaller, recaller_module.Recaller)
        self.assertEqual(grid_agent.Recaller.__module__, "grid_core.recaller")

    def test_tui_theme_and_widgets_split(self):
        import grid_core.tui_theme as tui_theme
        import grid_core.tui_widgets as tui_widgets
        import grid_tui

        self.assertIs(grid_tui.ApprovalScreen, tui_widgets.ApprovalScreen)
        self.assertIs(grid_tui.ToolsPane, tui_widgets.ToolsPane)
        self.assertIs(grid_tui.TuiConsole, tui_widgets.TuiConsole)
        self.assertIs(grid_tui.STATUS_COLORS, tui_theme.STATUS_COLORS)
        self.assertEqual(grid_tui._status_color("idle"), tui_theme.M_MUTED)


if __name__ == "__main__":
    unittest.main()
