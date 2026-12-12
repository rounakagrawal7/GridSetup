import tempfile
import unittest
from pathlib import Path

import grid_agent
from grid_agent import Recaller, Tools
from grid_core.refs import RefIndex


class RefIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.index = RefIndex(str(self.root))

    def test_indexes_and_searches_refs(self):
        (self.root / "abc123.md").write_text(
            "Raxaul airport construction tender issued. "
            "Land acquisition is complete and commissioning is targeted for 2029.",
            encoding="utf-8",
        )
        (self.root / "def456.md").write_text(
            "Python packaging notes and unrelated deployment details.",
            encoding="utf-8",
        )
        self.index.index_dir()
        results = self.index.search("Raxaul airport construction")
        self.assertTrue(results)
        self.assertEqual(results[0]["ref_id"], "abc123")
        self.assertIn("Raxaul", results[0]["snippet"])

    def test_tool_wrapper_formats_ref_ids(self):
        (self.root / "refone.md").write_text(
            "Raxaul airport project timeline and tender status " * 20,
            encoding="utf-8",
        )
        old_index = Tools.ref_index
        Tools.ref_index = self.index
        try:
            output = Tools._ref_search("Raxaul airport timeline")
        finally:
            Tools.ref_index = old_index
        self.assertIn("refone", output)
        self.assertIn("ref_read", output)

    def test_offload_indexes_new_refs(self):
        old_refs = grid_agent.REFS_DIR
        old_index = Tools.ref_index
        grid_agent.REFS_DIR = str(self.root)
        Tools.ref_index = self.index
        try:
            recaller = Recaller(None, None, None)
            ref_id = recaller.offload(
                "web_search",
                "Raxaul airport construction start date and tender update " * 10,
                "Raxaul airport",
            )
            results = self.index.search("Raxaul tender update")
        finally:
            Tools.ref_index = old_index
            grid_agent.REFS_DIR = old_refs
        self.assertTrue(ref_id)
        self.assertEqual(results[0]["ref_id"], ref_id)


if __name__ == "__main__":
    unittest.main()
