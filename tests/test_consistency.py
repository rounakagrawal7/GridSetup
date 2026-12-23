import ast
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
        self.assertIn("95 tools in a default checkout", readme)
        self.assertIn("95 tools across 16 capability groups", readme)
        self.assertIn("16 capability groups", readme)
        for stale in (
            "91 tools", "90 tools", "89 tools", "88 tools", "87 tools",
            "86 tools", "82 tools", "80+ built-in tools", "70+ built-in tools",
        ):
            self.assertNotIn(stale, readme)

    def test_tool_registry_matches_readme_count(self):
        from grid_tools import Tools

        self.assertEqual(len(Tools.registry), 95)
        self.assertTrue(
            {
                "video", "last30days", "cli_harness", "machines", "catalog", "ops",
                "meetings", "pilot", "install_package",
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
        self.assertIn("Complete Tool Reference — 95 Tools", text)
        self.assertIn("All 95 tools documented", text)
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

    def test_no_silent_broad_except_pass(self):
        paths = sorted(ROOT.glob("*.py"))
        for folder in (ROOT / "grid_core", ROOT / "tools"):
            if folder.is_dir():
                paths.extend(sorted(folder.rglob("*.py")))
        offenders = []
        for path in paths:
            if "__pycache__" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                if len(node.body) != 1 or not isinstance(node.body[0], ast.Pass):
                    continue
                typ = ast.unparse(node.type) if node.type else "Exception"
                if typ in ("Exception", "BaseException"):
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(offenders, [])

    def test_tui_mixins_extracted(self):
        source = (ROOT / "grid_tui.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        cls = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "GridTuiApp"
        )
        bases = [ast.unparse(base) for base in cls.bases]
        for base in (
            "HostApiTuiMixin",
            "LifeTuiMixin",
            "DnaTuiMixin",
            "ToolsTuiMixin",
            "WorkflowTuiMixin",
            "App",
        ):
            self.assertIn(base, bases)
        direct = {
            node.name
            for node in cls.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for extracted in (
            "start_api_host",
            "_life_running",
            "start_life",
            "refresh_dna_rooms",
            "prompt_tool_run",
            "refresh_meetings",
            "refresh_pilot_sessions",
            "refresh_design_reviews",
        ):
            self.assertNotIn(extracted, direct)
        mixins = {
            "grid_core/tui_host_api.py": ("HostApiTuiMixin", "start_api_host"),
            "grid_core/tui_life.py": ("LifeTuiMixin", "start_life"),
            "grid_core/tui_dna.py": ("DnaTuiMixin", "refresh_dna_rooms"),
            "grid_core/tui_tools.py": ("ToolsTuiMixin", "prompt_tool_run"),
            "grid_core/tui_workflows.py": ("WorkflowTuiMixin", "refresh_meetings"),
        }
        for rel, (class_name, method_name) in mixins.items():
            path = ROOT / rel
            self.assertTrue(path.is_file(), rel)
            mixin_tree = ast.parse(path.read_text(encoding="utf-8"))
            mixin_cls = next(
                node
                for node in mixin_tree.body
                if isinstance(node, ast.ClassDef) and node.name == class_name
            )
            methods = {
                node.name
                for node in mixin_cls.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            self.assertIn(method_name, methods, rel)
        self.assertLess(len(source.splitlines()), 4500)


if __name__ == "__main__":
    unittest.main()
