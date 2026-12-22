import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import grid_cli_harness as cli_harness_mod
import grid_research30 as research30_mod
import grid_video as video_mod
from grid_cli_harness import cli_harness_main
from grid_mcp import MCPClient
from grid_permissions import classify_tool
from grid_research30 import research30_main
from grid_skilldocs import SkillDocManager
from grid_subcommands import subcommands_for
from grid_tools import Tools
from grid_video import video_main

ROOT = Path(__file__).resolve().parent.parent

BUGHUNTER_SKILLS = [
    "bb-methodology",
    "redteam-mindset",
    "triage-validation",
    "report-writing",
    "evidence-hygiene",
    "redteam-report-template",
    "bug-bounty",
    "recon-scope-triage",
    "web2-recon",
    "security-arsenal",
    "hunt-idor",
    "hunt-xss",
    "hunt-ssrf",
    "hunt-sqli",
    "hunt-auth-bypass",
    "hunt-mfa-bypass",
    "hunt-file-upload",
    "hunt-api-misconfig",
    "hunt-graphql",
    "hunt-jwt-crypto",
    "hunt-crypto",
]

SUPERPOWERS_SKILLS = [
    "brainstorming",
    "systematic-debugging",
    "test-driven-development",
    "writing-plans",
    "executing-plans",
    "verification-before-completion",
    "requesting-code-review",
    "receiving-code-review",
    "finishing-a-development-branch",
    "dispatching-parallel-agents",
    "subagent-driven-development",
    "writing-skills",
]

GRID_SKILLS = ["video-editing", "last30days-research", "cli-anything"]


class ToolRegistrationTests(unittest.TestCase):
    def test_new_tools_registered_with_subcommands_and_permissions(self):
        for name in ("video", "last30days", "cli_harness"):
            self.assertIn(name, Tools.registry)
            self.assertIn(name, Tools.enabled)
            self.assertTrue(Tools.registry[name]["desc"])
            self.assertTrue(subcommands_for(name))
            self.assertTrue(
                any(
                    row["name"] in ("list", "diagnose", "help")
                    for row in subcommands_for(name)
                )
            )
        self.assertGreaterEqual(len(Tools.registry), 89)
        self.assertEqual(classify_tool("video"), "local_write")
        self.assertEqual(classify_tool("last30days"), "external")
        self.assertEqual(classify_tool("cli_harness"), "dangerous")

    def test_slash_command_metadata(self):
        import grid_agent
        import grid_api
        import grid_tui

        for command in ("/video", "/last30days", "/cli_harness", "/meeting", "/catalog"):
            self.assertIn(command, grid_agent.SLASH_COMMANDS)
            self.assertTrue(grid_agent.SLASH_SUBCOMMANDS.get(command))
            self.assertIn(command, grid_tui.HOST_ONLY_COMMANDS)
        for method in ("_cmd_video", "_cmd_last30days", "_cmd_cli_harness", "_cmd_meeting"):
            self.assertTrue(hasattr(grid_api.GridAPIServer, method), method)


class VendorLicenseTests(unittest.TestCase):
    def test_vendored_sources_pinned_with_licenses(self):
        pins = {
            "ffmpeg_skill/UPSTREAM.md": "69925be3fd4041630b760909738442b5b3cdc516",
            "last30days/UPSTREAM.md": "d95277f2d684b4004383158cd71772e82dfd5cdb",
            "cli_anything/UPSTREAM.md": "34f519533bc175d2fe287ab8316b0dd99bb9cc43",
            "Claude-BugHunter/UPSTREAM.md": "f2fbee552cee50e7154e843220fed447db42cd98",
            "superpowers/UPSTREAM.md": "522986dabe61efd8bee711a6ffe30df679cf6195",
        }
        for rel, commit in pins.items():
            text = (ROOT / "third_party" / rel).read_text(encoding="utf-8")
            self.assertIn(commit, text, rel)
        self.assertIn("MIT License", (ROOT / "third_party/ffmpeg_skill/LICENSE").read_text(encoding="utf-8"))
        self.assertIn("MIT License", (ROOT / "third_party/last30days/LICENSE").read_text(encoding="utf-8"))
        self.assertIn("MIT License", (ROOT / "third_party/Claude-BugHunter/LICENSE").read_text(encoding="utf-8"))
        self.assertIn("Attribution 4.0 International", (ROOT / "third_party/Claude-BugHunter/LICENSE-CONTENT").read_text(encoding="utf-8"))
        self.assertIn("MIT License", (ROOT / "third_party/superpowers/LICENSE").read_text(encoding="utf-8"))
        self.assertIn("Apache License", (ROOT / "third_party/cli_anything/LICENSE").read_text(encoding="utf-8"))
        self.assertTrue((ROOT / "third_party/ffmpeg_skill/scripts/probe.py").is_file())
        self.assertTrue((ROOT / "third_party/ffmpeg_skill/mcp/server.py").is_file())
        self.assertTrue((ROOT / "third_party/last30days/scripts/last30days.py").is_file())
        self.assertTrue((ROOT / "third_party/cli_anything/registry.json").is_file())
        self.assertTrue((ROOT / "third_party/cli_anything/public_registry.json").is_file())

    def test_third_party_notices_cover_bundled_projects(self):
        notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        for needle in (
            "ffmpeg-skill",
            "last30days-skill",
            "Claude-BugHunter",
            "Superpowers",
            "CLI-Anything",
            "kajisho5/ffmpeg-skill",
            "mvanhorn/last30days-skill",
            "elementalsouls/Claude-BugHunter",
            "obra/superpowers",
            "HKUDS/CLI-Anything",
        ):
            self.assertIn(needle, notices)


class SkillPackTests(unittest.TestCase):
    def test_bundled_skills_validate_and_load(self):
        manager = SkillDocManager()
        for name in (*GRID_SKILLS, *BUGHUNTER_SKILLS, *SUPERPOWERS_SKILLS):
            self.assertIn(name, manager.skills, name)
            doc = manager.skills[name]
            self.assertEqual(doc.error, "", f"{name}: {doc.error}")
            self.assertTrue(doc.license, name)
            loaded = manager.load_text(name)
            self.assertIn(f"Skill: {name}", loaded)
        self.assertIn("video probe", manager.load_text("video-editing"))
        self.assertIn("last30days", manager.load_text("last30days-research"))
        self.assertIn("HARNESS.md", manager.load_text("cli-anything"))
        self.assertIn("phase 1", manager.load_text("bb-methodology").lower())
        self.assertIn("bug bounty", manager.load_text("bug-bounty").lower())
        self.assertIn("debug", manager.load_text("systematic-debugging").lower())

    def test_skill_pack_attribution_files(self):
        for name in BUGHUNTER_SKILLS:
            folder = ROOT / "skill_library" / name
            self.assertTrue((folder / "LICENSE").is_file(), name)
            notice = (folder / "NOTICE.txt").read_text(encoding="utf-8")
            self.assertIn("CC BY 4.0", notice)
            self.assertIn("elementalsouls/Claude-BugHunter", notice)
            self.assertIn("Sachin Sharma", notice)
        for name in SUPERPOWERS_SKILLS:
            folder = ROOT / "skill_library" / name
            self.assertTrue((folder / "LICENSE").is_file(), name)
            notice = (folder / "NOTICE.txt").read_text(encoding="utf-8")
            self.assertIn("obra/superpowers", notice)
            self.assertIn("MIT", notice)
        cli = ROOT / "skill_library" / "cli-anything"
        self.assertIn("Apache License", (cli / "LICENSE").read_text(encoding="utf-8"))
        self.assertTrue((cli / "references" / "HARNESS.md").is_file())
        self.assertIn("Agent Harness", (cli / "references" / "HARNESS.md").read_text(encoding="utf-8"))

    def test_skill_read_reference_and_path_guard(self):
        manager = SkillDocManager()
        harness = manager.read_text("cli-anything/references/HARNESS.md")
        self.assertIn("Phase 1", harness)
        blocked = manager.read_text("cli-anything/../daily-brief/SKILL.md")
        self.assertIn("must stay inside", blocked)

    def test_compact_skill_summary_covers_all_without_bloat(self):
        manager = SkillDocManager()
        summary = manager.summary(limit=60, max_description=160)
        for doc in manager.valid():
            self.assertIn(f"- {doc.name}:", summary)
        self.assertEqual(len(summary.splitlines()), len(manager.valid()))
        self.assertLess(len(summary), 12_000)
        self.assertIn("...", summary)  # long upstream descriptions are abbreviated here


class VideoToolTests(unittest.TestCase):
    def test_help_list_doctor_contract_mcp(self):
        help_text = video_main("help")
        self.assertIn("video cut", help_text)
        self.assertIn("9:16", help_text)
        listing = video_main("list")
        for tool in ("probe", "cut", "fit", "caption", "loudness", "export", "verify"):
            self.assertIn(tool, listing)
        self.assertIn("ffmpeg-skill", video_main("doctor"))
        contract = video_main("contract")
        self.assertIn("ffmpeg-skill contract", contract)
        self.assertIn("probe", contract)
        cut_contract = json.loads(video_main("contract cut"))
        self.assertEqual(cut_contract["tool"]["name"], "cut")
        self.assertIn("input_schema", cut_contract["tool"])
        mcp_text = video_main("mcp")
        self.assertIn('"ffmpeg_skill"', mcp_text)
        self.assertIn("server.py", mcp_text)
        self.assertIn("Unknown video command", video_main("definitely-not-a-tool"))
        self.assertIn("Unknown video command", video_main("_contract"))

    def test_split_args_preserves_windows_paths_and_quotes(self):
        args = video_mod._split_args(r'probe "C:\My Videos\clip one.mp4" --json')
        self.assertEqual(args[0], "probe")
        self.assertEqual(args[1], r"C:\My Videos\clip one.mp4")
        self.assertEqual(args[2], "--json")

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "ffmpeg/ffprobe not installed",
    )
    def test_real_cut_fit_probe_and_source_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            source = work / "source.mp4"
            make = subprocess.run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc=size=320x240:rate=24",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
                    "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(source),
                ],
                capture_output=True,
                timeout=60,
                check=False,
            )
            if make.returncode != 0 or not source.is_file():
                self.skipTest("ffmpeg could not synthesize a test clip")
            with mock.patch.object(Tools, "workspace", work):
                probe = json.loads(video_main(f'probe "{source}" --json'))
                self.assertEqual(probe["video"]["width"], 320)
                self.assertEqual(probe["video"]["height"], 240)
                self.assertAlmostEqual(float(probe["duration"]), 2.0, delta=0.2)

                cut = video_main(f'cut "{source}" --start 0.2 --duration 1 -o cut.mp4 --overwrite')
                self.assertTrue((work / "cut.mp4").is_file(), cut)
                cut_probe = json.loads(video_main('probe cut.mp4 --json'))
                self.assertGreater(float(cut_probe["duration"]), 0.5)
                self.assertLess(float(cut_probe["duration"]), 1.6)

                fit = video_main(
                    f'fit "{source}" --aspect 9:16 --fit crop --width 180 -o vertical.mp4 --overwrite'
                )
                self.assertTrue((work / "vertical.mp4").is_file(), fit)
                fit_probe = json.loads(video_main('probe vertical.mp4 --json'))
                self.assertEqual(fit_probe["video"]["width"], 180)
                self.assertEqual(fit_probe["video"]["height"], 320)

                # Existing output is protected without --overwrite.
                before = (work / "cut.mp4").stat().st_size
                refused = video_main(f'cut "{source}" --start 0 --duration 1 -o cut.mp4')
                self.assertIn("refus", refused.lower())
                self.assertEqual((work / "cut.mp4").stat().st_size, before)

                # A destination equal to the source is refused even with --overwrite.
                source_size = source.stat().st_size
                same = video_main(f'cut "{source}" --start 0 --duration 1 -o "{source}" --overwrite')
                self.assertIn("refus", same.lower())
                self.assertEqual(source.stat().st_size, source_size)

    def test_mcp_server_exposes_core_tools(self):
        server = ROOT / "third_party" / "ffmpeg_skill" / "mcp" / "server.py"
        client = MCPClient(
            name="ffmpeg_skill_test",
            command=sys.executable,
            args=[str(server)],
            env={"PYTHONDONTWRITEBYTECODE": "1"},
            timeout=20,
        )
        client.start()
        try:
            tools = client.list_tools()
        finally:
            client.close()
        names = {tool.name for tool in tools}
        self.assertGreaterEqual(len(tools), 12)
        self.assertTrue({"probe", "cut", "fit", "caption", "loudness"} <= names)


class Research30Tests(unittest.TestCase):
    def test_help_text(self):
        self.assertIn("last30days", research30_main("help"))
        self.assertIn("--quick", research30_main("help"))

    def test_privacy_defaults_and_opt_out(self):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = list(cmd)
            captured["env"] = dict(kwargs.get("env") or {})
            captured["kwargs"] = kwargs
            return SimpleNamespace(
                returncode=0,
                stdout="report body",
                stderr="[last30days] Saved output to C:/tmp/raw.md\n",
            )

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(Tools, "workspace", Path(tmp)), \
                mock.patch.object(research30_mod, "_python_ok", return_value=None), \
                mock.patch.object(research30_mod.subprocess, "run", side_effect=fake_run), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LAST30DAYS_ENGINE", None)
            result = research30_main('"AI video tools" --quick')
            cmd = captured["cmd"]
            self.assertIn("--no-browser-cookies", cmd)
            self.assertIn("--quick", cmd)
            self.assertIn("--save-dir", cmd)
            self.assertIn(str(Path(tmp) / "refs" / "last30days"), cmd)
            self.assertEqual(captured["env"]["LAST30DAYS_ENGINE"], "python")
            self.assertNotIn("shell", captured["kwargs"])
            self.assertIn("Saved output to C:/tmp/raw.md", result)

            captured.clear()
            research30_main("topic --allow-browser-cookies")
            cmd = captured["cmd"]
            self.assertNotIn("--allow-browser-cookies", cmd)
            self.assertNotIn("--no-browser-cookies", cmd)

            captured.clear()
            os.environ["LAST30DAYS_ENGINE"] = "auto"
            research30_main("topic")
            self.assertEqual(captured["env"]["LAST30DAYS_ENGINE"], "auto")

    @unittest.skipUnless(
        sys.version_info >= (3, 12) or os.environ.get("LAST30DAYS_PYTHON"),
        "bundled last30days engine needs Python 3.12+",
    )
    def test_mock_engine_end_to_end_offline(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(Tools, "workspace", Path(tmp)), \
                mock.patch.dict(
                    os.environ,
                    {"LAST30DAYS_ENGINE": "python", "LAST30DAYS_CONFIG_DIR": ""},
                    clear=False,
                ):
            result = research30_main("AI video tools --mock --emit json")
            data = json.loads(result)
            self.assertIsInstance(data, dict)
            self.assertTrue((Path(tmp) / "refs" / "last30days").is_dir())


class CliHarnessTests(unittest.TestCase):
    def test_catalog_list_search_info_categories(self):
        listing = cli_harness_main("list")
        self.assertIn("CLI-Anything catalog", listing)
        self.assertIn("gimp", listing)
        search = cli_harness_main("search image")
        self.assertIn("gimp", search)
        categories = cli_harness_main("categories")
        self.assertIn("image", categories)
        self.assertIn("audio", categories)
        info = cli_harness_main("info gimp")
        self.assertIn("GIMP", info)
        self.assertIn("cli-anything-gimp", info)
        self.assertIn("install", info.lower())
        public = cli_harness_main("info feishu")
        self.assertIn("Feishu", public)
        entries = json.loads(cli_harness_main("list --json"))
        self.assertGreaterEqual(len(entries), 100)
        gimp = next(item for item in entries if item["name"] == "gimp")
        self.assertEqual(gimp["category"], "image")
        self.assertEqual(gimp["source"], "harness")
        self.assertIn("installed", gimp)
        self.assertIn("not installed", cli_harness_main("run nonexistent").lower() + cli_harness_main("run gimp"))

    def test_install_only_prints_instructions(self):
        with mock.patch.object(cli_harness_mod.subprocess, "run") as run:
            text = cli_harness_main("install blender")
        run.assert_not_called()
        self.assertIn("does not run installs", text)
        self.assertIn("cli-hub install blender", text)
        self.assertIn("blender", text.lower())

    def test_run_uses_argv_without_shell(self):
        with mock.patch.object(cli_harness_mod, "_executable", return_value=sys.executable):
            output = cli_harness_main("run gimp --version")
        self.assertIn("Python", output)

    def test_unknown_command_and_missing_names(self):
        self.assertIn("Unknown cli_harness command", cli_harness_main("bogus"))
        self.assertIn("No CLI harness named", cli_harness_main("info nope-nope"))
        self.assertIn("Usage: cli_harness run", cli_harness_main("run"))


if __name__ == "__main__":
    unittest.main()
