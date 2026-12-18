import tempfile
import unittest
from pathlib import Path

from tools.build_bundle import build_bundle


class BundleTests(unittest.TestCase):
    def test_bundle_contains_source_and_skills_but_no_local_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = build_bundle(
                str(Path(tmp) / "GRID"), zip_it=False
            )
            self.assertTrue((stage / "grid_agent.py").is_file())
            self.assertTrue((stage / "grid_tui.py").is_file())
            self.assertTrue(
                (stage / "grid_core" / "planner.py").is_file()
            )
            self.assertTrue(
                (stage / "skills" / "slugify.py").is_file()
            )
            self.assertTrue((stage / "START_HERE.txt").is_file())
            self.assertTrue((stage / "web" / "dist" / "index.html").is_file())
            self.assertTrue(
                (stage / "third_party" / "ffmpeg_skill" / "scripts" / "probe.py").is_file()
            )
            self.assertTrue(
                (stage / "third_party" / "last30days" / "scripts" / "last30days.py").is_file()
            )
            self.assertTrue(
                (stage / "skill_library" / "video-editing" / "SKILL.md").is_file()
            )
            self.assertFalse((stage / "config.json").exists())
            self.assertFalse((stage / "refs").exists())
            self.assertFalse((stage / "run").exists())
            self.assertFalse(
                (stage / "skills" / "goal-acceptance-check").exists()
            )

    def test_zip_bundle_is_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = build_bundle(
                str(Path(tmp) / "GRID"), zip_it=True
            )
            self.assertTrue(archive.is_file())
            self.assertGreater(archive.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
