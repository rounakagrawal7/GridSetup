from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
SHARED = ROOT / "clients" / "shared" / "src" / "commonMain" / "kotlin" / "ai" / "grid" / "shared"
DESKTOP = ROOT / "clients" / "desktopApp" / "src" / "main" / "kotlin" / "ai" / "grid" / "desktop" / "Main.kt"
ANDROID_DIR = ROOT / "clients" / "androidApp" / "src" / "main" / "kotlin" / "ai" / "grid" / "android"


class ClientPolishParityTests(unittest.TestCase):
    def test_shared_polish_helpers_and_web_parity(self):
        shared = (SHARED / "ClientPolish.kt").read_text(encoding="utf-8")
        for marker in (
            "fun suggestNextPrompt",
            "fun looksLikeUnifiedDiff",
            "fun parseDiffLines",
            "fun splitMessageBlocks",
            "fun buildSideChatContext",
        ):
            self.assertIn(marker, shared)
        tests = (
            ROOT
            / "clients"
            / "shared"
            / "src"
            / "jvmTest"
            / "kotlin"
            / "ai"
            / "grid"
            / "shared"
            / "ClientPolishTest.kt"
        )
        self.assertTrue(tests.is_file())

        web_side = (ROOT / "web" / "src" / "components" / "SideChat.tsx").read_text(encoding="utf-8")
        web_diff = (ROOT / "web" / "src" / "components" / "DiffView.tsx").read_text(encoding="utf-8")
        web_suggest = (ROOT / "web" / "src" / "suggestions.ts").read_text(encoding="utf-8")
        web_notify = (ROOT / "web" / "src" / "notifications.ts").read_text(encoding="utf-8")
        self.assertIn("askSideChat", web_side)
        self.assertIn("looksLikeUnifiedDiff", web_diff)
        self.assertIn("suggestNextPrompt", web_suggest)
        self.assertIn("notifyGridEvent", web_notify)

    def test_desktop_has_side_chat_diffs_ghost_suggestions_and_notifications(self):
        desktop = DESKTOP.read_text(encoding="utf-8")
        for marker in (
            "SideChatPanel",
            "askSideChat",
            "/agent/side",
            "DiffBlockView",
            "MessageContent",
            "suggestNextPrompt",
            "DesktopNotifier",
            "desktop_notifications.txt",
            "Notifications on",
            "buildSideChatContext",
        ):
            self.assertIn(marker, desktop)
        self.assertIn("/agent/side", desktop)

    def test_android_has_side_chat_diffs_ghost_suggestions_and_notifications(self):
        activity = (ANDROID_DIR / "MainActivity.kt").read_text(encoding="utf-8")
        api = (ANDROID_DIR / "GridApi.kt").read_text(encoding="utf-8")
        alerts = (ANDROID_DIR / "DnaAlerts.kt").read_text(encoding="utf-8")
        for marker in (
            "SideChatDialog",
            "DiffBlockView",
            "MessageContent",
            "suggestNextPrompt",
            "buildSideChatContext",
            "HostNotifications",
        ):
            self.assertIn(marker, activity)
        for marker in ("askSideChat", "/api/v1/agent/side", "fetchHostRunAlerts", "pending_approvals"):
            self.assertIn(marker, api)
        for marker in (
            "notifyApproval",
            "notifyRunFinished",
            "notifyRunError",
            "POST_NOTIFICATIONS",
            "pollRuns",
        ):
            self.assertIn(marker, alerts)


if __name__ == "__main__":
    unittest.main()
