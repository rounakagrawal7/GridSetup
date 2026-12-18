import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grid_core import paths


class RuntimeHomeTests(unittest.TestCase):
    def test_grid_home_override_creates_runtime_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"GRID_HOME": tmp}):
                home = paths.prepare_runtime_home()
            self.assertEqual(home, Path(tmp).resolve())
            self.assertTrue((home / "config.json").is_file())
            for name in ("refs", "run", "logs"):
                self.assertTrue((home / name).is_dir())
            config = (home / "config.json").read_text(encoding="utf-8")
            self.assertIn('"backend_type"', config)

    def test_wheel_style_home_uses_default_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            root.mkdir()
            home = Path(tmp) / "home"
            with mock.patch.object(paths, "APP_ROOT", root), mock.patch.dict(
                os.environ, {"GRID_HOME": str(home)}
            ):
                paths.prepare_runtime_home()
            self.assertTrue((home / "config.json").is_file())
            self.assertIn(
                "ollama",
                (home / "config.json").read_text(encoding="utf-8"),
            )

    def test_wheel_data_skills_are_copied(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = base / "app"
            app.mkdir()
            data = base / "data"
            skills = data / "share" / "grid" / "skills"
            skills.mkdir(parents=True)
            (skills / "slugify.py").write_text("# skill", encoding="utf-8")
            home = base / "home"
            with mock.patch.object(paths, "APP_ROOT", app), mock.patch.object(
                paths.sysconfig, "get_path", return_value=str(data)
            ), mock.patch.dict(os.environ, {"GRID_HOME": str(home)}):
                paths.prepare_runtime_home()
            self.assertTrue((home / "skills" / "slugify.py").is_file())

    def test_wheel_data_third_party_is_copied(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = base / "app"
            app.mkdir()
            data = base / "data"
            license_file = (
                data / "share" / "grid" / "third_party" / "ffmpeg_skill" / "LICENSE"
            )
            license_file.parent.mkdir(parents=True)
            license_file.write_text("MIT License", encoding="utf-8")
            home = base / "home"
            with mock.patch.object(paths, "APP_ROOT", app), mock.patch.object(
                paths.sysconfig, "get_path", return_value=str(data)
            ), mock.patch.dict(os.environ, {"GRID_HOME": str(home)}):
                paths.prepare_runtime_home()
            self.assertTrue(
                (home / "third_party" / "ffmpeg_skill" / "LICENSE").is_file()
            )


if __name__ == "__main__":
    unittest.main()
