import tempfile
import unittest
from pathlib import Path

import grid_agent
from grid_agent import Tools
from grid_core.tool_result import ToolResult


class ToolResultTests(unittest.TestCase):
    def test_extracts_search_sources(self):
        text = (
            "Search results:\n"
            "1. Raxaul Airport timeline\n"
            "   URL: https://patnapress.com/raxaul-airport\n"
            "   Sep 8, 2026: target April 2029.\n"
            "2. Land handover\n"
            "   URL: https://timesofindia.indiatimes.com/city/patna/story\n"
        )
        result = ToolResult.from_text("web_search", text)
        self.assertTrue(result.ok)
        self.assertEqual(len(result.sources), 2)
        self.assertEqual(result.sources[0]["title"], "Raxaul Airport timeline")
        self.assertEqual(result.sources[0]["domain"], "patnapress.com")
        self.assertIn("timesofindia.indiatimes.com", result.sources[1]["url"])

    def test_detects_errors(self):
        result = ToolResult.from_text(
            "run_command", "Exit code 1:\nThe system cannot find the file."
        )
        self.assertFalse(result.ok)
        self.assertTrue(result.error)

    def test_detects_existing_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.txt"
            path.write_text("report", encoding="utf-8")
            result = ToolResult.from_text(
                "write_file", f"File written: {path}"
            )
        self.assertEqual(result.artifacts, [str(path.resolve())])

    def test_tools_execute_emits_structured_contract(self):
        seen = []
        old = Tools.registry["ping"]["fn"]
        Tools.registry["ping"]["fn"] = lambda _input: (
            "PING OK\nURL: https://example.com/report"
        )
        grid_agent.set_event_sink(seen.append)
        try:
            Tools.execute("ping", "example.com")
        finally:
            grid_agent.set_event_sink(None)
            Tools.registry["ping"]["fn"] = old
        contracts = [
            event["value"]
            for event in seen
            if event.get("type") == "CUSTOM"
            and event.get("name") == "grid.tool"
        ]
        self.assertEqual(len(contracts), 1)
        self.assertTrue(contracts[0]["ok"])
        self.assertEqual(
            contracts[0]["sources"][0]["domain"], "example.com"
        )


if __name__ == "__main__":
    unittest.main()
