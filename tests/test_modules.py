import unittest

import grid_agent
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


if __name__ == "__main__":
    unittest.main()
