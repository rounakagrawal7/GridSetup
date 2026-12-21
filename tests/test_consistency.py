import re
import unittest
from pathlib import Path

import grid_agent
from grid_agent import CAPABILITY_GROUPS


ROOT = Path(__file__).resolve().parent.parent


class ConsistencyTests(unittest.TestCase):
    def test_capability_groups_are_sixteen_and_complete(self):
        self.assertEqual(len(CAPABILITY_GROUPS), 16)
        self.assertEqual(len(set(CAPABILITY_GROUPS)), 16)
        self.assertIn("Satellite", CAPABILITY_GROUPS)
        self.assertIn("Microcontroller", CAPABILITY_GROUPS)

    def test_prompt_and_banner_use_the_shared_list(self):
        source = (ROOT / "grid_agent.py").read_text(encoding="utf-8")
        self.assertIn("group_line = \" | \".join", source)
        self.assertIn("len(CAPABILITY_GROUPS)", source)
        self.assertNotIn("14 categories", source)

    def test_readme_counts(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("94 tools in a default checkout", readme)
        self.assertIn("94 tools across 16 capability groups", readme)
        self.assertIn("16 capability groups", readme)
        for stale in (
            "91 tools", "90 tools", "89 tools", "88 tools", "87 tools",
            "86 tools", "82 tools", "80+ built-in tools", "70+ built-in tools",
        ):
            self.assertNotIn(stale, readme)

    def test_tool_registry_matches_readme_count(self):
        from grid_tools import Tools

        self.assertEqual(len(Tools.registry), 94)
        self.assertTrue(
            {
                "video", "last30days", "cli_harness", "machines", "catalog", "ops",
                "meetings", "pilot",
            } <= set(Tools.registry)
        )

    def test_changelog_status(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## v3.0 - GRID Life", changelog)
        self.assertNotIn("GRID Life (in progress)", changelog)

    def test_adr_status(self):
        adr = (ROOT / "docs" / "ADR-0001-grid-v3.md").read_text(encoding="utf-8")
        self.assertIn("shipped in v3.0", adr)

    def test_manual_has_v3_addendum(self):
        try:
            import docx
        except ImportError:
            self.skipTest("python-docx not installed")
        doc = docx.Document(ROOT / "GRID_Tools_Test_Guide.docx")
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.extend(cell.text for cell in row.cells)
        text = "\n".join(parts)
        self.assertIn("GRID v3 Addendum", text)
        self.assertIn("GRID v3.2 Workflows (Dec 2026)", text)
        self.assertIn("Complete Tool Reference — 94 Tools", text)
        self.assertIn("All 94 tools documented", text)
        self.assertNotIn("All 82 tools documented", text)
        self.assertNotIn("All 81 tools documented", text)
        for token in (
            "/life", "MCP", "skill_search", "document_read", "OpenCode",
            "/meeting import", "grid_design_review.py", "grid_pilot.py",
            "grid_pilot_mcp.py", "grid_fleet.py", "grid_rea_evidence.py",
            "DESIGN.md", "paper-figures", "motion-video", "ops doctor",
            "untrusted_tool_output", "verified_outcomes.py",
        ):
            self.assertIn(token, text, token)
        missing = [
            name
            for name in grid_agent.Tools.registry
            if not re.search(
                rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", text
            )
        ]
        self.assertEqual(missing, [])
        self.assertEqual(len(doc.tables[-1].rows), 1 + len(grid_agent.Tools.registry))


if __name__ == "__main__":
    unittest.main()
