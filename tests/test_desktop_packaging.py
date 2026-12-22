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


if __name__ == "__main__":
    unittest.main()
