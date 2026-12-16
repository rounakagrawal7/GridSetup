import json
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "clients" / "GridCore"
SRC = CORE / "Source" / "GridCore"
CONTENT = CORE / "Content"


def read_glb_json(path):
    data = path.read_bytes()
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF"
    chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
    return json.loads(data[20:20 + chunk_len].decode("utf-8"))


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

    def test_build_cs_includes_open_world_slate_http_and_web_dependencies(self):
        build_cs = (SRC / "GridCore.Build.cs").read_text(encoding="utf-8")
        for module in ("Slate", "SlateCore", "HTTP", "Json", "JsonUtilities", "WebBrowser", "ProceduralMeshComponent"):
            self.assertIn(f'"{module}"', build_cs)

    def test_environment_implements_open_world_sky_terrain_landmarks_and_fab_assets(self):
        env = (SRC / "GridCoreEnvironment.cpp").read_text(encoding="utf-8")
        env_header = (SRC / "GridCoreEnvironment.h").read_text(encoding="utf-8")
        self.assertIn("TerrainHeightMeters", env_header)
        self.assertIn("GetLandmarks", env_header)
        self.assertIn("SetCoreMood", env_header)
        self.assertIn("CreateMeshSection_LinearColor", env)
        self.assertIn("ASkyAtmosphere", env)
        self.assertIn("AExponentialHeightFog", env)
        self.assertIn("M_GridTerrain", env)
        self.assertIn("M_GridPlanet", env)
        self.assertIn("M_GridCrystal", env)
        self.assertIn("M_GridRock", env)
        self.assertIn("M_GridBeam", env)
        for landmark in (
            "GRID CORE",
            "RELAY RIDGE",
            "CRYSTAL BASIN",
            "ANCIENT GATE",
            "FRONTIER OUTPOST",
            "DERELICT WRECK",
            "SKYHOLM",
        ):
            self.assertIn(landmark, env)
        for builder in (
            "BuildSkyAndLighting",
            "BuildTerrain",
            "BuildCoreSite",
            "BuildRelayRidge",
            "BuildCrystalBasin",
            "BuildAncientGate",
            "BuildOutpost",
            "BuildWreck",
            "BuildFloatingCity",
            "BuildHorizon",
            "BuildRoutes",
            "BuildScatter",
            "BuildDrones",
        ):
            self.assertIn(builder, env)
        # Curated Fab packs are loaded from the kept content paths.
        self.assertIn("/Game/LP_sci_fi_island/Meshes/Interiors/%s.%s", env)
        self.assertIn("SM_interiors_island_Island1", env)
        self.assertIn("/Game/Free_5_Samples/Static_Meshes/SM_Skyscraper_B1_070.SM_Skyscraper_B1_070", env)
        self.assertIn("/Game/Free_5_Samples/Static_Meshes/SM_Skyscraper_B1_082.SM_Skyscraper_B1_082", env)
        # Additive instanced glow usage is fixed by assigning the material after instances exist.
        visuals = (SRC / "GridCoreVisuals.h").read_text(encoding="utf-8")
        self.assertIn("AddInstancedShapes", visuals)
        self.assertIn("MarkRenderStateDirty", visuals)
        self.assertIn("AddInstances(Converted, false, false)", visuals)

    def test_game_mode_has_free_roam_camera_controls_cinematic_and_exposure(self):
        gm = (SRC / "GridCoreGameMode.cpp").read_text(encoding="utf-8")
        gm_header = (SRC / "GridCoreGameMode.h").read_text(encoding="utf-8")
        self.assertIn("r.ExposureOffset", gm)
        self.assertIn("UpdateCamera", gm)
        self.assertIn("RefreshNavInfo", gm)
        self.assertIn("SetMoveKey", gm)
        self.assertIn("AddLookInput", gm)
        self.assertIn("AdjustAltitude", gm)
        self.assertIn("ToggleCinematic", gm)
        self.assertIn("RecallToCore", gm)
        self.assertIn("TerrainHeightMeters", gm)
        self.assertIn("SetFieldOfView(92.0f)", gm)
        self.assertIn("EGridCoreMoveKey", gm_header)
        self.assertIn("IsCinematicMode", gm_header)
        self.assertIn("GetPlayerPosMeters", gm_header)
        self.assertIn("GetViewYaw", gm_header)
        self.assertIn("AvatarActor->SetMood", gm)
        self.assertIn("EnvironmentActor->SetCoreMood", gm)
        self.assertIn("EnvironmentActor = World->SpawnActor<AGridCoreEnvironment>", gm)

    def test_avatar_uses_rigged_glb_with_state_animations_and_fallback(self):
        avatar = (SRC / "GridCoreAvatar.cpp").read_text(encoding="utf-8")
        header = (SRC / "GridCoreAvatar.h").read_text(encoding="utf-8")
        self.assertIn("/Game/Grid/Avatar/grid_avatar_single/SkeletalMeshes/grid_avatar_single", avatar)
        self.assertIn("USkeletalMeshComponent", avatar)
        self.assertIn("PlayAnimation", avatar)
        self.assertIn("BuildProceduralFallback", avatar)
        self.assertIn("LoadAnim(TEXT(\"Idle\"))", avatar)
        self.assertIn("LoadAnim(TEXT(\"Thinking\"))", avatar)
        self.assertIn("LoadAnim(TEXT(\"Speaking\"))", avatar)
        self.assertIn("LoadAnim(TEXT(\"Error\"))", avatar)
        for mood in ("Thinking", "Speaking", "Error"):
            self.assertIn(f"EGridCoreMood::{mood}", avatar)
        self.assertIn("EGridCoreMood::Idle", header)
        self.assertIn("bUsingSkeletalMesh", header)

    def test_hud_has_zone_readout_minimap_and_input_handling(self):
        hud = (SRC / "SGridCoreHUD.cpp").read_text(encoding="utf-8")
        hud_header = (SRC / "SGridCoreHUD.h").read_text(encoding="utf-8")
        minimap = (SRC / "SGridCoreMinimap.cpp").read_text(encoding="utf-8")
        for needle in (
            "SGridCoreMinimap",
            "SetNavInfo",
            "OnKeyDown",
            "OnKeyUp",
            "OnMouseButtonDown",
            "OnMouseButtonUp",
            "OnMouseMove",
            "OnMouseWheel",
            "EKeys::W",
            "EKeys::V",
            "EKeys::R",
            "SWebBrowser",
            "COMMAND DECK / VOICE",
            "VOICE: ON",
            "/api/v1/web/session",
            "SECTOR MAP // 720M",
        ):
            self.assertIn(needle, hud)
        self.assertIn("SupportsKeyboardFocus", hud_header)
        self.assertIn("ZoneText", hud_header)
        self.assertIn("MinimapWidget", hud_header)
        self.assertIn("FSlateDrawElement::MakeLines", minimap)
        self.assertIn("GetLandmarks", minimap)
        self.assertIn("GetPlayerPosMeters", minimap)
        self.assertIn("GetViewYaw", minimap)
        self.assertIn("ComputeDesiredSize", minimap)

    def test_content_assets_include_avatar_materials_and_curated_fab_packs(self):
        expected = []
        expected.append(CONTENT / "Grid" / "L_GridCore.umap")
        for material in (
            "M_GridBody",
            "M_GridFloor",
            "M_GridGlow",
            "M_GridLine",
            "M_GridWall",
            "M_GridTerrain",
            "M_GridBeam",
            "M_GridPlanet",
            "M_GridRock",
            "M_GridCrystal",
            "M_GridTower",
            "MI_GridTower_070",
            "MI_GridTower_082",
        ):
            expected.append(CONTENT / "Grid" / "Materials" / f"{material}.uasset")

        avatar_dir = CONTENT / "Grid" / "Avatar" / "grid_avatar_single"
        expected.append(avatar_dir / "SkeletalMeshes" / "grid_avatar_single.uasset")
        expected.append(avatar_dir / "SkeletalMeshes" / "grid_avatar_single_Skeleton.uasset")
        for anim in ("Idle", "Thinking", "Speaking", "Error", "Tool", "Approval"):
            expected.append(avatar_dir / "SkeletalMeshes" / f"grid_avatar_single{anim}.uasset")
        avatar_materials = list((avatar_dir / "Materials").glob("*.uasset"))
        self.assertGreaterEqual(len(avatar_materials), 20)

        island = CONTENT / "LP_sci_fi_island"
        expected.append(island / "Materials" / "M_LP_sci_fi_island.uasset")
        expected.append(island / "Textures" / "T_LP_sci_fi_island_512.uasset")
        for mesh in (
            "Island1",
            "Skyskraper_2",
            "Skyskraper_1",
            "Building_2",
            "Building_1",
            "Planetarium",
            "Antenna",
            "Monument",
            "Solar_Station",
            "Landing_Station",
            "Spaceship_1",
            "Crystal_4",
            "Streetlight_1",
        ):
            expected.append(island / "Meshes" / "Interiors" / f"SM_interiors_island_{mesh}.uasset")

        skyscrapers = CONTENT / "Free_5_Samples"
        for mesh in ("SM_Skyscraper_B1_070", "SM_Skyscraper_B1_082"):
            expected.append(skyscrapers / "Static_Meshes" / f"{mesh}.uasset")
        for texture in (
            "T_Skyscraper_B1_070_BC",
            "T_Skyscraper_B1_070_E",
            "T_Skyscraper_B1_082_BC",
            "T_Skyscraper_B1_082_E",
        ):
            expected.append(skyscrapers / "Textures" / f"{texture}.uasset")

        for asset in expected:
            self.assertTrue(asset.is_file(), asset)
            self.assertGreater(asset.stat().st_size, 100, asset)

        # Heavy or unused pack content must not creep back into the repo.
        for removed in (
            CONTENT / "TheSettlement",
            CONTENT / "DemoNavigation",
            island / "MAP",
            island / "Meshes" / "Sci_fi_island",
            island / "Textures" / "T_LP_sci_fi_island_1024.uasset",
            skyscrapers / "Demo",
            skyscrapers / "Materials",
            skyscrapers / "Textures" / "T_Skyscraper_B1_070_N.uasset",
            skyscrapers / "Textures" / "T_Skyscraper_B1_070_ORM.uasset",
        ):
            self.assertFalse(removed.exists(), removed)

        total_bytes = sum(f.stat().st_size for f in CONTENT.rglob("*") if f.is_file())
        self.assertLess(total_bytes, 60 * 1024 * 1024, "Unreal Content should stay lightweight")

    def test_joined_avatar_glb_has_one_mesh_six_animations_and_twenty_materials(self):
        glb = CORE / "SourceAssets" / "grid_avatar_single.glb"
        self.assertTrue(glb.is_file(), glb)
        g = read_glb_json(glb)
        self.assertEqual(len(g.get("meshes", [])), 1)
        self.assertEqual(len(g.get("skins", [])), 1)
        self.assertGreaterEqual(len(g["skins"][0].get("joints", [])), 20)
        self.assertEqual(len(g.get("materials", [])), 20)
        animations = sorted(item.get("name") for item in g.get("animations", []))
        self.assertEqual(animations, ["Approval", "Error", "Idle", "Speaking", "Thinking", "Tool"])

    def test_docs_cover_open_world_controls_landmarks_and_fab_credits(self):
        readme = (CORE / "README.md").read_text(encoding="utf-8")
        for needle in (
            "GRID Core",
            "Unreal Engine 5.9",
            "GRID Sector",
            "Neon Frontier",
            "WASD",
            "RMB",
            "Shift",
            "cinematic",
            "recall",
            "CRYSTAL BASIN",
            "FRONTIER OUTPOST",
            "SKYHOLM",
            "grid_avatar_single.glb",
            "AnimSequence",
            "material instances",
            "replacement",
            "Unreal MCP",
            "Voice mode",
            "fab.com/listings/81e34e7d-d23a-43c3-a9e0-b44265a21d3f",
            "fab.com/listings/484f9c9e-1108-4391-8887-198238cfdd86",
        ):
            self.assertIn(needle, readme)
        notices = (CORE / "ThirdPartyNotices.md").read_text(encoding="utf-8")
        for needle in (
            "Mnostva Art",
            "Meanopoly",
            "Fab Standard License",
            "https://www.fab.com/listings/81e34e7d-d23a-43c3-a9e0-b44265a21d3f",
            "https://www.fab.com/listings/484f9c9e-1108-4391-8887-198238cfdd86",
        ):
            self.assertIn(needle, notices)
        root_readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("open-world GRID Sector", root_readme)
        self.assertIn("clients/GridCore/README.md", root_readme)
        parity = (ROOT / "docs" / "client-parity.md").read_text(encoding="utf-8")
        self.assertIn("open-world companion prototype", parity)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("GRID Core open-world expansion", changelog)


if __name__ == "__main__":
    unittest.main()
