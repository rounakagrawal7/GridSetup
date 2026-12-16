import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grid_core import updater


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
