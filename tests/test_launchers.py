"""Checks for the cross-platform GRID launchers."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class LauncherTests(unittest.TestCase):
    def test_windows_launcher_uses_the_venv_and_tui(self):
        text = (ROOT / "grid.cmd").read_text(encoding="utf-8")
        self.assertIn("%~dp0", text)
        self.assertIn("cd /d", text)
        self.assertIn("GRID_WORKDIR", text)
        self.assertIn(".venv\\Scripts\\python.exe", text)
        self.assertIn("grid_tui.py", text)
        self.assertIn("%*", text)

    def test_windows_alias(self):
        text = (ROOT / "grid-tui.cmd").read_text(encoding="utf-8")
        self.assertIn("grid.cmd", text)
        self.assertIn("%*", text)

    def test_unix_launcher_resolves_its_directory(self):
        text = (ROOT / "grid.sh").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/usr/bin/env sh"))
        self.assertIn(".venv/bin/python", text)
        self.assertIn("GRID_WORKDIR", text)
        self.assertIn("grid_tui.py", text)
        self.assertIn('cd -- "$DIR"', text)
        self.assertIn('"$@"', text)

    def test_installer_creates_command_and_shortcuts(self):
        text = (ROOT / "install_launchers.ps1").read_text(encoding="utf-8")
        self.assertIn("GRID\\bin", text)
        self.assertIn("grid-tui.cmd", text)
        self.assertIn("SetEnvironmentVariable", text)
        self.assertIn("CreateShortcut", text)
        self.assertIn("GetFolderPath", text)

    def test_uninstaller_removes_command_and_shortcuts(self):
        text = (ROOT / "uninstall_launchers.ps1").read_text(encoding="utf-8")
        self.assertIn("Remove-Item", text)
        self.assertIn("SetEnvironmentVariable", text)
        self.assertIn("GRID TUI.lnk", text)

    def test_readme_documents_launchers(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("install_launchers.ps1", text)
        self.assertIn("uninstall_launchers.ps1", text)
        self.assertIn(".\\grid.cmd", text)
        self.assertIn("./grid.sh", text)
        self.assertIn("grid --connect", text)

    def test_one_command_installers_exist(self):
        win = (ROOT / "install_grid.ps1").read_text(encoding="utf-8")
        unix = (ROOT / "install_grid.sh").read_text(encoding="utf-8")
        self.assertIn("requirements.txt", win)
        self.assertIn("config.example.json", win)
        self.assertIn("install_launchers.ps1", win)
        self.assertIn("requirements.txt", unix)
        self.assertIn("config.example.json", unix)
        self.assertIn("install_launchers.sh", unix)

    def test_tui_main_uses_launch_directory_as_workspace(self):
        import grid_tui

        captured = {}
        old_dir = os.getcwd()
        old_workdir = os.environ.get("GRID_WORKDIR")

        class FakeApp:
            def __init__(self, host=None):
                captured["workspace"] = os.environ.get("GRID_WORKDIR")
                captured["cwd"] = os.getcwd()
                captured["host"] = host

            def run(self):
                return None

        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                with mock.patch.object(grid_tui, "GridTuiApp", FakeApp):
                    self.assertEqual(grid_tui.main(["--no-handoff"]), 0)
            finally:
                os.chdir(old_dir)
                if old_workdir is None:
                    os.environ.pop("GRID_WORKDIR", None)
                else:
                    os.environ["GRID_WORKDIR"] = old_workdir

        self.assertEqual(
            Path(captured["workspace"]).resolve(), Path(tmp).resolve()
        )
        self.assertEqual(Path(captured["cwd"]).resolve(), ROOT)

    def test_ci_validates_launcher_scripts(self):
        text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("install_launchers.ps1", text)
        self.assertIn("uninstall_launchers.ps1", text)
        self.assertIn("install_grid.ps1", text)
        self.assertIn("pip wheel . --no-deps", text)
        self.assertIn("build_bundle.py", text)

    def test_unix_installers_exist(self):
        install = (ROOT / "install_launchers.sh").read_text(encoding="utf-8")
        uninstall = (ROOT / "uninstall_launchers.sh").read_text(encoding="utf-8")
        self.assertIn("grid-tui", install)
        self.assertIn(".local/bin", install)
        self.assertIn("grid-tui.desktop", install)
        self.assertIn("rm -f", uninstall)

    def test_pyproject_exposes_commands(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('grid = "grid_tui:main"', text)
        self.assertIn('grid-tui = "grid_tui:main"', text)
        self.assertIn('grid-agent = "grid_agent:main"', text)
        self.assertIn("py-modules", text)


if __name__ == "__main__":
    unittest.main()
