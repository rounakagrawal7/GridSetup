import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

from grid_skilldocs import SkillDocManager

ROOT = Path(__file__).resolve().parent.parent
PALETTE_SCRIPT = ROOT / "skill_library" / "figures" / "scripts" / "palette_check.py"


def load_palette_module():
    spec = importlib.util.spec_from_file_location("grid_palette_check", PALETTE_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class FiguresSkillPackTests(unittest.TestCase):
    def test_pack_skills_validate_and_load(self):
        manager = SkillDocManager()
        for name in ("figures", "figures-review", "figures-publish", "lean-planning"):
            self.assertIn(name, manager.skills, name)
            doc = manager.skills[name]
            self.assertEqual(doc.error, "", f"{name}: {doc.error}")
            self.assertEqual(doc.source, "builtin")
            self.assertEqual(doc.license, "MIT")
            self.assertIn("GRID", doc.metadata.get("author", ""))
            loaded = manager.load_text(name)
            self.assertIn(f"Skill: {name}", loaded)
        figures = manager.load_text("figures")
        self.assertIn("palette_check.py", figures)
        self.assertIn("chart-selection.md", figures)
        self.assertIn("references/accessibility.md", figures)
        review = manager.load_text("figures-review")
        self.assertIn("Blocking issues:", review)
        self.assertIn("references/review-checklist.md", review)
        publish = manager.load_text("figures-publish")
        self.assertIn("Caption:", publish)
        self.assertIn("Alt text:", publish)
        planning = manager.load_text("lean-planning")
        self.assertIn("goal_contract", planning)
        self.assertIn("lean", planning.lower())

    def test_references_are_readable_and_compact(self):
        manager = SkillDocManager()
        chart = manager.read_text("figures/references/chart-selection.md")
        self.assertIn("Quick guide", chart)
        self.assertIn("dual y-axes", chart)
        accessibility = manager.read_text("figures/references/accessibility.md")
        self.assertIn("grayscale", accessibility.lower())
        self.assertIn("palette_check.py", accessibility)
        layout = manager.read_text("figures/references/layout-and-export.md")
        self.assertIn("80-90 mm", layout)
        checklist = manager.read_text("figures-review/references/review-checklist.md")
        self.assertIn("Data integrity and scales", checklist)
        captions = manager.read_text("figures-publish/references/captions-and-provenance.md")
        self.assertIn("Caption formula", captions)
        template = manager.read_text("lean-planning/references/plan-template.md")
        self.assertIn("NEEDS CLARIFICATION", template)
        self.assertIn("Change control", template)
        for name in ("figures", "figures-review", "figures-publish", "lean-planning", "meeting-notes"):
            path = ROOT / "skill_library" / name / "SKILL.md"
            self.assertLess(len(path.read_text(encoding="utf-8").splitlines()), 500, name)
        meeting = manager.load_text("meeting-notes")
        self.assertIn("meetings", meeting)
        self.assertIn("local", meeting.lower())

    def test_palette_check_math_and_warnings(self):
        module = load_palette_module()
        black_on_white = module.analyze_palette(["#000000"], background="#FFFFFF")
        self.assertTrue(black_on_white["ok"])
        self.assertAlmostEqual(
            black_on_white["colors"][0]["contrast_on_background"], 21.0, places=2
        )
        self.assertEqual(black_on_white["closest_pairs"], [])
        low = module.analyze_palette(["#FFFF00"], background="#FFFFFF")
        self.assertFalse(low["ok"])
        self.assertTrue(any("low contrast" in item for item in low["warnings"]))
        similar = module.analyze_palette(["#0072B2", "#006FAE"], background="#FFFFFF")
        self.assertTrue(any("close in grayscale" in item for item in similar["warnings"]))
        with self.assertRaises(ValueError):
            module.parse_hex("#12")

    def test_palette_check_cli(self):
        result = subprocess.run(
            [sys.executable, str(PALETTE_SCRIPT), "--default", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(len(payload["colors"]), 7)
        self.assertEqual(payload["background"], "#FFFFFF")
        self.assertIn("warnings", payload)
        strict = subprocess.run(
            [sys.executable, str(PALETTE_SCRIPT), "#FFFFFF", "#FFFFFF", "--strict"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        self.assertEqual(strict.returncode, 1)
        self.assertIn("REVIEW WARNINGS", strict.stdout)


if __name__ == "__main__":
    unittest.main()
