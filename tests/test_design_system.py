from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent


class DesignSystemTests(unittest.TestCase):
    def test_web_graphite_system_and_optional_avatar_layout(self):
        design = (ROOT / "web" / "src" / "design.css").read_text(encoding="utf-8")
        self.assertIn("--green: #0a84ff;", design)
        self.assertIn("grid-template-columns: 64px minmax(0, 1fr) auto;", design)
        self.assertIn(".orb-copy::before", design)
        self.assertIn("display: none !important", design)
        self.assertIn("prefers-reduced-motion: reduce", design)

        # Hiding the sidebars must not reactivate legacy oversized orb-deck
        # geometry; the compact avatar strip should simply reclaim space.
        focus = (ROOT / "web" / "src" / "focus.css").read_text(encoding="utf-8")
        self.assertNotIn(".app-shell.chrome-hidden .orb-deck", focus)
        self.assertNotIn(".app-shell.chrome-hidden .orb-wrap", focus)
        self.assertNotIn(".app-shell.chrome-hidden .orb-copy", focus)

        main = (ROOT / "web" / "src" / "main.tsx").read_text(encoding="utf-8")
        self.assertIn('./design.css', main)
        orb = (ROOT / "web" / "src" / "orbCopy.ts").read_text(encoding="utf-8")
        self.assertIn("GRID is ready.", orb)
        app = (ROOT / "web" / "src" / "App.tsx").read_text(encoding="utf-8")
        self.assertIn('|| "New chat"', app)
        self.assertIn("Ambient", app)

        # Legacy neon palette should be gone from the stylesheet sources.
        for css_path in (ROOT / "web" / "src").glob("*.css"):
            text = css_path.read_text(encoding="utf-8").lower()
            self.assertNotIn("#48ffa5", text, css_path.name)
            self.assertNotIn("72, 255, 165", text, css_path.name)
            self.assertNotIn("#00ff88", text, css_path.name)

        # The committed bundle carries the redesigned stylesheet.
        bundles = list((ROOT / "web" / "dist" / "assets").glob("index-*.css"))
        self.assertTrue(bundles, "web/dist CSS bundle missing; run npm run build in web/")
        bundle = bundles[0].read_text(encoding="utf-8").lower()
        self.assertIn("#0a84ff", bundle)
        self.assertIn("--green:#0a84ff", bundle.replace(" ", ""))

    def test_native_clients_share_graphite_palette(self):
        desktop = (
            ROOT / "clients" / "desktopApp" / "src" / "main" / "kotlin" / "ai" / "grid" / "desktop" / "Main.kt"
        ).read_text(encoding="utf-8")
        self.assertIn("background = Color(0xFF0F0F11)", desktop)
        self.assertIn("green = Color(0xFF0A84FF)", desktop)
        self.assertIn("background = Color(0xFFF2F2F7)", desktop)
        self.assertIn("green = Color(0xFF007AFF)", desktop)
        self.assertIn('"Open workspace"', desktop)
        self.assertIn('"What can I help with?"', desktop)

        android = (
            ROOT / "clients" / "androidApp" / "src" / "main" / "kotlin" / "ai" / "grid" / "android" / "MainActivity.kt"
        ).read_text(encoding="utf-8")
        self.assertIn("private val Background = Color(0xFF0F0F11)", android)
        self.assertIn("private val GridGreen = Color(0xFF0A84FF)", android)
        self.assertIn("private val OnSurface = Color(0xFFF5F5F7)", android)
        self.assertIn("RoundedCornerShape(22.dp)", android)
        self.assertIn('"What can I help with?"', android)
        self.assertNotIn("Color(0xFF00FF88)", android)
        self.assertNotIn("Color(0xFF0B0F0C)", android)


if __name__ == "__main__":
    unittest.main()
