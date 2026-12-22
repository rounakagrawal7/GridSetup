import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from grid_skilldocs import SkillDocManager


ROOT = Path(__file__).resolve().parent.parent
AUDIT_SCRIPT = (
    ROOT / "skill_library" / "context-diet" / "scripts" / "context_audit.py"
)


class ContextDietSkillTests(unittest.TestCase):
    def test_skill_validates_and_loads_references(self):
        manager = SkillDocManager()
        self.assertIn("context-diet", manager.skills)
        doc = manager.skills["context-diet"]
        self.assertEqual(doc.error, "")
        self.assertEqual(doc.source, "builtin")
        self.assertEqual(doc.license, "MIT")
        self.assertIn("GRID", doc.metadata.get("author", ""))
        self.assertIn("context", doc.description.lower())
        loaded = manager.load_text("context-diet")
        self.assertIn("Skill: context-diet", loaded)
        self.assertIn("context_audit.py", loaded)
        self.assertIn("diet-playbook.md", loaded)
        path = ROOT / "skill_library" / "context-diet" / "SKILL.md"
        self.assertLess(len(path.read_text(encoding="utf-8").splitlines()), 500)
        playbook = manager.read_text("context-diet/references/diet-playbook.md")
        self.assertIn("Move detail out", playbook)
        self.assertIn("Merge duplicates", playbook)
        self.assertIn("under ~2,000 tokens", playbook)
        self.assertTrue(AUDIT_SCRIPT.is_file())

    def test_script_compiles(self):
        result = subprocess.run(
            [sys.executable, "-m", "py_compile", str(AUDIT_SCRIPT)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_audit_detects_largest_duplicates_oversized_and_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repeated = (
                "Always verify changes with tests and never skip security approval gates."
            )
            (root / "AGENTS.md").write_text(
                "# Rules\n" + "\n".join([repeated] * 4) + "\n" + ("x" * 60 + "\n") * 4,
                encoding="utf-8",
            )
            (root / "docs").mkdir()
            (root / "docs" / "guide.md").write_text(
                "# Guide\n"
                + repeated
                + "\n"
                + ("detailed context line " * 4 + "\n") * 30,
                encoding="utf-8",
            )
            (root / ".env").write_text("GRID_TOKEN=TOPSECRET\n" + repeated, encoding="utf-8")
            cache = root / ".venv"
            cache.mkdir()
            (cache / "ignored.md").write_text(repeated, encoding="utf-8")
            skill_dir = root / "skill_library" / "demo"
            (skill_dir / "references").mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(
                "---\nname: demo\ndescription: demo\n---\n# Demo\n"
                + "Keep this concise rule.\n" * 18,
                encoding="utf-8",
            )
            (skill_dir / "references" / "notes.md").write_text(
                "# Notes\nOnly load this reference when needed.\n",
                encoding="utf-8",
            )
            command = [
                sys.executable,
                str(AUDIT_SCRIPT),
                str(root),
                "--json",
                "--max-lines",
                "20",
                "--max-chars",
                "1000",
            ]
            first = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertNotIn("TOPSECRET", first.stdout)
            data = json.loads(first.stdout)
            self.assertTrue(data["ok"])
            self.assertTrue(data["local_only"])
            paths = [row["path"] for row in data["files"]]
            self.assertFalse(any(path.endswith(".env") for path in paths))
            self.assertFalse(any(".venv" in path for path in paths))
            self.assertEqual(data["totals"]["files"], 4)
            self.assertTrue(
                any(
                    row["path"].endswith("docs/guide.md") and row["oversized"]
                    for row in data["files"]
                )
            )
            self.assertTrue(
                any(
                    row["path"].endswith("skill_library/demo/SKILL.md")
                    and row["oversized"]
                    for row in data["files"]
                )
            )
            self.assertEqual(len(data["duplicate_lines"]), 1)
            duplicate = data["duplicate_lines"][0]
            self.assertIn(repeated, duplicate["preview"])
            self.assertEqual(len(duplicate["files"]), 2)
            self.assertEqual(len(data["skills"]), 1)
            skill = data["skills"][0]
            self.assertEqual(skill["name"], "demo")
            self.assertEqual(skill["reference_files"], 1)
            self.assertGreater(skill["skill_tokens"], 0)
            self.assertGreater(skill["reference_tokens"], 0)
            self.assertGreaterEqual(len(data["suggestions"]), 2)
            self.assertTrue(any("guide.md" in item for item in data["suggestions"]))

            second = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(first.stdout, second.stdout)

            strict = subprocess.run(
                command + ["--strict"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(strict.returncode, 1)

            human = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), str(root)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(human.returncode, 0, human.stderr)
            self.assertIn("GRID Context Diet audit", human.stdout)
            self.assertIn("Suggested diet plan:", human.stdout)


if __name__ == "__main__":
    unittest.main()
