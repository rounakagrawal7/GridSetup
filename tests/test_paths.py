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


if __name__ == "__main__":
    unittest.main()
