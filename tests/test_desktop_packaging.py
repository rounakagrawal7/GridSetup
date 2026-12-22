import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESKTOP_GRADLE = ROOT / "clients" / "desktopApp" / "build.gradle.kts"
DESKTOP_SOURCES = (
    ROOT / "clients" / "desktopApp" / "src" / "main" / "kotlin" / "ai" / "grid" / "desktop"
)


class DesktopPackagingTests(unittest.TestCase):
    def test_packaged_runtime_includes_java_net_http_module(self):
        gradle = DESKTOP_GRADLE.read_text(encoding="utf-8")
        sources = "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted(DESKTOP_SOURCES.glob("*.kt"))
        )
        if "java.net.http.HttpClient" in sources:
            self.assertIn('modules("java.net.http")', gradle)

    def test_desktop_package_version_matches_pyproject(self):
        gradle = DESKTOP_GRADLE.read_text(encoding="utf-8")
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        pyproject_version = re.search(
            r'^version\s*=\s*"([^"]+)"', pyproject, re.MULTILINE
        )
        package_version = re.search(
            r'packageVersion\s*=\s*"([^"]+)"', gradle
        )
        self.assertIsNotNone(pyproject_version)
        self.assertIsNotNone(package_version)
        self.assertEqual(package_version.group(1), pyproject_version.group(1))

    def test_desktop_has_client_launchers_and_android_apk_saver(self):
        main = (DESKTOP_SOURCES / "Main.kt").read_text(encoding="utf-8")
        for marker in (
            "GRID TUI",
            "GRID Web",
            "GRID CLI",
            "Android app",
            "pendingUpdateRequest",
            "update_request.json",
            "Installing update...",
            "AndroidAppDialog",
            "Save APK to Downloads",
            "launchTuiWindow",
            "launchCliWindow",
            "openExternalUrl",
            "findBundledAndroidApk",
            "saveAndroidApkToDownloads",
            "--connect",
            "--token-file",
        ):
            self.assertIn(marker, main)

    def test_web_supports_one_click_pair_query(self):
        app = (ROOT / "web" / "src" / "App.tsx").read_text(encoding="utf-8")
        self.assertIn('params.get("pair")', app)
        self.assertIn("history.replaceState", app)

    def test_release_bundles_android_apk(self):
        installer = (ROOT / "tools" / "build_installer.py").read_text(encoding="utf-8")
        workflow = (
            ROOT / ".github" / "workflows" / "release.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("--android-apk", installer)
        self.assertIn("GRID-Android.apk", installer)
        self.assertIn(":androidApp:assembleDebug", workflow)
        self.assertIn("--android-apk clients/androidApp", workflow)
        self.assertIn("android/GRID-Android.apk", workflow)


if __name__ == "__main__":
    unittest.main()
