import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from grid_core import updater
from grid_core import update_helper


class UpdaterTests(unittest.TestCase):
    def test_current_version_reads_pyproject(self):
        version = updater.current_version()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")

    def test_version_comparison(self):
        self.assertTrue(updater.is_newer("v3.2.0", "3.1.9"))
        self.assertTrue(updater.is_newer("3.0.0", "3.0.0-beta"))
        self.assertFalse(updater.is_newer("3.0.0", "3.0.0"))
        self.assertFalse(updater.is_newer("2.9.9", "3.0.0"))
        self.assertEqual(updater.normalize_version("v3.2.1"), "3.2.1")

    def test_check_for_update_picks_setup_exe(self):
        payload = {
            "tag_name": "v3.2.0",
            "html_url": "https://github.com/rounakagrawal7/GridSetup/releases/tag/v3.2.0",
            "body": "Release notes",
            "published_at": "2026-12-17T00:00:00Z",
            "assets": [
                {
                    "name": "GRID-Setup-3.2.0.exe",
                    "size": 1234,
                    "browser_download_url": "https://github.com/rounakagrawal7/GridSetup/releases/download/v3.2.0/GRID-Setup-3.2.0.exe",
                    "digest": "sha256:" + ("a" * 64),
                }
            ],
        }

        def fake_fetch(url, timeout):
            self.assertIn("releases/latest", url)
            return json.dumps(payload).encode("utf-8")

        result = updater.check_for_update(
            current="3.0.0", fetcher=fake_fetch, repo="rounakagrawal7/GridSetup"
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["update_available"])
        self.assertEqual(result["latest"], "3.2.0")
        self.assertEqual(result["asset"]["name"], "GRID-Setup-3.2.0.exe")
        self.assertEqual(result["asset"]["digest"], "a" * 64)

    def test_check_for_update_reports_network_error(self):
        def failing_fetch(url, timeout):
            raise updater.UpdateError("no published release found")

        result = updater.check_for_update(current="3.0.0", fetcher=failing_fetch)
        self.assertFalse(result["ok"])
        self.assertFalse(result["update_available"])
        self.assertIn("no published release", result["error"])

    def test_check_for_update_handles_up_to_date(self):
        payload = {
            "tag_name": "v3.0.0",
            "assets": [],
        }
        result = updater.check_for_update(
            current="3.0.0", fetcher=lambda url, timeout: json.dumps(payload).encode()
        )
        self.assertTrue(result["ok"])
        self.assertFalse(result["update_available"])
        self.assertIsNone(result["asset"])

    def test_download_update_verifies_digest(self):
        content = b"installer-bytes"
        sha = hashlib.sha256(content).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            asset = {
                "name": "GRID-Setup-3.2.0.exe",
                "url": "https://github.com/rounakagrawal7/GridSetup/releases/download/v3.2.0/GRID-Setup-3.2.0.exe",
                "digest": f"sha256:{sha}",
            }
            result = updater.download_update(
                asset,
                Path(tmp),
                opener=lambda url, timeout: io.BytesIO(content),
            )
            self.assertTrue(result["ok"])
            self.assertTrue(result["digest_verified"])
            self.assertEqual(result["sha256"], sha)
            self.assertEqual(Path(result["path"]).read_bytes(), content)

    def test_download_update_rejects_digest_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset = {
                "name": "GRID-Setup-3.2.0.exe",
                "url": "https://github.com/rounakagrawal7/GridSetup/releases/download/v3.2.0/GRID-Setup-3.2.0.exe",
                "digest": "sha256:" + ("b" * 64),
            }
            with self.assertRaises(updater.UpdateError):
                updater.download_update(
                    asset,
                    Path(tmp),
                    opener=lambda url, timeout: io.BytesIO(b"tampered"),
                )
            self.assertFalse((Path(tmp) / "GRID-Setup-3.2.0.exe").exists())
            self.assertFalse((Path(tmp) / "GRID-Setup-3.2.0.exe.part").exists())

    def test_download_update_rejects_untrusted_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset = {
                "name": "GRID-Setup.exe",
                "url": "https://evil.example.invalid/GRID-Setup.exe",
            }
            with self.assertRaises(updater.UpdateError):
                updater.download_update(asset, Path(tmp))

    def test_schedule_update_install_writes_request_and_cleans_up_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "root").resolve()
            (root / "run").mkdir(parents=True)
            installer = Path(tmp) / "GRID-Setup-9.9.9.exe"
            installer.write_bytes(b"MZ")
            request_file = update_helper.update_request_path(root)
            with mock.patch.object(
                update_helper, "launch_update_helper", return_value=4321
            ) as launch:
                scheduled = updater.schedule_update_install(
                    installer,
                    root=root,
                    version="9.9.9",
                    host_pid=777,
                    install_dir=Path(tmp) / "installed",
                    response_delay=0,
                    desktop_wait=0,
                    lock_wait=0,
                )
            launch.assert_called_once_with(request_file, root)
            self.assertEqual(scheduled["helper_pid"], 4321)
            self.assertTrue(request_file.is_file())
            payload = json.loads(request_file.read_text(encoding="utf-8"))
            self.assertEqual(payload["installer"], str(installer.resolve()))
            self.assertEqual(payload["version"], "9.9.9")
            self.assertEqual(payload["host_pid"], 777)
            self.assertEqual(payload["install_dir"], str((Path(tmp) / "installed").resolve()))

            with mock.patch.object(
                update_helper, "launch_update_helper", side_effect=OSError("boom")
            ):
                with self.assertRaisesRegex(updater.UpdateError, "update helper"):
                    updater.schedule_update_install(installer, root=root)
            self.assertFalse(request_file.exists())

    def test_update_helper_waits_stops_unlocks_and_launches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            (root / "run").mkdir(parents=True)
            install = Path(tmp) / "install"
            install.mkdir()
            installer = Path(tmp) / "GRID-Setup-9.9.9.exe"
            installer.write_bytes(b"MZ")
            update_helper.write_update_request(
                root,
                installer,
                version="9.9.9",
                host_pid=0,
                install_dir=install,
                response_delay=0,
                desktop_wait=0.05,
                lock_wait=0.05,
            )
            request = json.loads(
                update_helper.update_request_path(root).read_text(encoding="utf-8")
            )
            events = []
            state = {"killed": False}

            def fake_find(_install):
                events.append("find")
                return [] if state["killed"] else [4242]

            def fake_kill(pid):
                events.append(("kill", pid))
                state["killed"] = True

            with mock.patch.object(
                update_helper, "find_install_processes", side_effect=fake_find
            ), mock.patch.object(
                update_helper, "terminate_pid_tree", side_effect=fake_kill
            ) as kill, mock.patch.object(
                update_helper, "wait_until", return_value=True
            ), mock.patch.object(
                update_helper, "wait_for_app_unlocked"
            ) as unlocked, mock.patch.object(
                update_helper, "launch_installer_process", return_value=999
            ) as launch:
                result = update_helper.apply_update_request(request)
            self.assertTrue(result["ok"])
            self.assertEqual(result["installer_pid"], 999)
            kill.assert_called_once_with(4242)
            unlocked.assert_called_once()
            launch.assert_called_once()
            self.assertFalse(update_helper.update_request_path(root).exists())
            status = json.loads(
                update_helper.update_status_path(root).read_text(encoding="utf-8")
            )
            self.assertEqual(status["state"], "launched")
            self.assertEqual(status["installer_pid"], 999)

    def test_update_helper_failure_clears_request_and_records_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            (root / "run").mkdir(parents=True)
            install = Path(tmp) / "install"
            install.mkdir()
            installer = Path(tmp) / "GRID-Setup-9.9.9.exe"
            installer.write_bytes(b"MZ")
            update_helper.write_update_request(
                root,
                installer,
                version="9.9.9",
                host_pid=0,
                install_dir=install,
                response_delay=0,
                desktop_wait=0,
                lock_wait=0,
            )
            request = json.loads(
                update_helper.update_request_path(root).read_text(encoding="utf-8")
            )
            with mock.patch.object(
                update_helper, "find_install_processes", return_value=[]
            ), mock.patch.object(
                update_helper, "wait_for_app_unlocked"
            ), mock.patch.object(
                update_helper,
                "launch_installer_process",
                side_effect=OSError("launch exploded"),
            ), mock.patch.object(update_helper.time, "sleep"):
                result = update_helper.apply_update_request(request)
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "failed")
            self.assertIn("launch exploded", result["error"])
            self.assertFalse(update_helper.update_request_path(root).exists())
            status = json.loads(
                update_helper.update_status_path(root).read_text(encoding="utf-8")
            )
            self.assertEqual(status["state"], "failed")
            self.assertIn("launch exploded", status["error"])

    def test_update_helper_main_launches_fake_installer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            (root / "run").mkdir(parents=True)
            install = Path(tmp) / "install"
            (install / "desktop").mkdir(parents=True)
            marker = Path(tmp) / "launched.txt"
            fake = Path(tmp) / "GRID-Setup-fake.cmd"
            fake.write_text(
                "@echo off\r\n"
                f'echo launched > "{marker}"\r\n',
                encoding="utf-8",
            )
            update_helper.write_update_request(
                root,
                fake,
                version="9.9.9",
                host_pid=0,
                install_dir=install,
                response_delay=0,
                desktop_wait=0,
                lock_wait=0,
            )
            env = os.environ.copy()
            repo_root = Path(__file__).resolve().parent.parent
            env["PYTHONPATH"] = str(repo_root)
            env["PYTHONUTF8"] = "1"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grid_core.update_helper",
                    "--request",
                    str(update_helper.update_request_path(root)),
                ],
                cwd=str(repo_root),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            deadline = time.time() + 5
            while time.time() < deadline and not marker.is_file():
                time.sleep(0.1)
            self.assertTrue(marker.is_file())
            status = json.loads(
                update_helper.update_status_path(root).read_text(encoding="utf-8")
            )
            self.assertEqual(status["state"], "launched")
            self.assertFalse(update_helper.update_request_path(root).exists())
            time.sleep(0.5)

    def test_launch_installer_validates_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.exe"
            with self.assertRaises(updater.UpdateError):
                updater.launch_installer(missing)
            script = Path(tmp) / "notes.txt"
            script.write_text("not an installer", encoding="utf-8")
            with self.assertRaises(updater.UpdateError):
                updater.launch_installer(script)
            exe = Path(tmp) / "GRID-Setup.exe"
            exe.write_bytes(b"MZ")
            with mock.patch.object(updater.os, "startfile", create=True) as start:
                result = updater.launch_installer(exe)
                if updater.os.name == "nt":
                    start.assert_called_once_with(str(exe))
                self.assertEqual(result, str(exe))


if __name__ == "__main__":
    unittest.main()
