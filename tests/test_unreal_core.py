import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "clients" / "GridCore"


class UnrealCorePrototypeTests(unittest.TestCase):
    def test_uproject_targets_ue59_with_runtime_module_and_webbrowser(self):
        data = json.loads((CORE / "GridCore.uproject").read_text(encoding="utf-8"))
        self.assertEqual(data["EngineAssociation"], "5.9")
        modules = {item["Name"]: item for item in data["Modules"]}
        self.assertIn("GridCore", modules)
        self.assertEqual(modules["GridCore"]["Type"], "Runtime")
        plugins = {item["Name"]: item for item in data.get("Plugins", [])}
        self.assertTrue(plugins.get("WebBrowserWidget", {}).get("Enabled"))

    def test_default_engine_uses_gridcore_map_game_mode_and_light_rendering(self):
        ini = (CORE / "Config" / "DefaultEngine.ini").read_text(encoding="utf-8")
        self.assertIn("GameDefaultMap=/Game/Grid/L_GridCore.L_GridCore", ini)
        self.assertIn("EditorStartupMap=/Game/Grid/L_GridCore.L_GridCore", ini)
        self.assertIn("GlobalDefaultGameMode=/Script/GridCore.GridCoreGameMode", ini)
        self.assertIn("r.DynamicGlobalIlluminationMethod=0", ini)
        self.assertIn("r.ReflectionMethod=0", ini)
        self.assertIn("r.RayTracing=False", ini)
        self.assertIn("r.Nanite.ProjectEnabled=False", ini)
        self.assertIn("r.Shadow.Virtual.Enable=0", ini)

    def test_source_covers_api_hud_avatar_and_environment(self):
        source = CORE / "Source" / "GridCore"
        build_cs = (source / "GridCore.Build.cs").read_text(encoding="utf-8")
        for module in ("Slate", "SlateCore", "HTTP", "Json", "JsonUtilities", "WebBrowser"):
            self.assertIn(f'"{module}"', build_cs)

        api = (source / "GridCoreApi.cpp").read_text(encoding="utf-8")
        for endpoint in (
            "/api/v1/health",
            "/api/v1/pair",
            "/api/v1/pair/code",
            "/api/v1/agent",
            "/api/v1/command",
        ):
            self.assertIn(endpoint, api)
        self.assertIn("TEXT_MESSAGE_CONTENT", api)

        hud = (source / "SGridCoreHUD.cpp").read_text(encoding="utf-8")
        self.assertIn("SWebBrowser", hud)
        self.assertIn("COMMAND DECK / VOICE", hud)
        self.assertIn("/api/v1/web/session", hud)
        self.assertIn("VOICE: ON", hud)

        game_mode = (source / "GridCoreGameMode.cpp").read_text(encoding="utf-8")
        self.assertIn("/voice speak ", game_mode)
        self.assertIn("AGridCoreEnvironment", game_mode)
        self.assertIn("AGridCoreAvatar", game_mode)

        avatar = (source / "GridCoreAvatar.cpp").read_text(encoding="utf-8")
        for mood in ("Thinking", "Speaking", "Error"):
            self.assertIn(f"EGridCoreMood::{mood}", avatar)
        avatar_header = (source / "GridCoreAvatar.h").read_text(encoding="utf-8")
        self.assertIn("EGridCoreMood::Idle", avatar_header)

        env_header = (source / "GridCoreEnvironment.h").read_text(encoding="utf-8")
        self.assertIn("KeyLightBase", env_header)
        self.assertIn("UPROPERTY(Transient)", env_header)

    def test_content_assets_and_readme_exist(self):
        assets = [
            CORE / "Content" / "Grid" / "L_GridCore.umap",
            CORE / "Content" / "Grid" / "Materials" / "M_GridFloor.uasset",
            CORE / "Content" / "Grid" / "Materials" / "M_GridWall.uasset",
            CORE / "Content" / "Grid" / "Materials" / "M_GridBody.uasset",
            CORE / "Content" / "Grid" / "Materials" / "M_GridGlow.uasset",
            CORE / "Content" / "Grid" / "Materials" / "M_GridLine.uasset",
        ]
        for asset in assets:
            self.assertTrue(asset.is_file(), asset)
            self.assertGreater(asset.stat().st_size, 100)
        readme = (CORE / "README.md").read_text(encoding="utf-8")
        self.assertIn("GRID Core", readme)
        self.assertIn("Unreal Engine 5.9", readme)
        self.assertIn("Voice mode", readme)
        self.assertIn("Unreal MCP", readme)


if __name__ == "__main__":
    unittest.main()
