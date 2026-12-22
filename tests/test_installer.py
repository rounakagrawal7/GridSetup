import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import tools.build_installer as builder

ROOT = Path(__file__).resolve().parent.parent


def _write_sign_script(path: Path, marker: Path, exit_code: int = 0) -> None:
    path.write_text(
        "import sys\n"
        f"with open({str(marker)!r}, 'a', encoding='utf-8') as handle:\n"
        "    handle.write(sys.argv[1] + '\\n')\n"
        f"raise SystemExit({exit_code})\n",
        encoding="utf-8",
    )


class InstallerBuilderTests(unittest.TestCase):
    def test_version_resolution(self):
        self.assertEqual(builder.resolve_version("v3.2.0"), "3.2.0")
        self.assertRegex(builder.resolve_version(""), r"^\d+\.\d+\.\d+$")

    def test_patch_embeddable_pth_enables_site_and_app_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            pth = runtime / "python312._pth"
            pth.write_text(
                "python312.zip\n.\n# Uncomment to run site.main() automatically\n#import site\n",
                encoding="utf-8",
            )
            builder.patch_embeddable_pth(runtime)
            lines = pth.read_text(encoding="utf-8").splitlines()
            self.assertIn("Lib\\site-packages", lines)
            self.assertIn("..\\..", lines)
            self.assertIn("import site", lines)
            self.assertNotIn("#import site", lines)

    def test_create_payload_zip_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage"
            (stage / "web" / "dist").mkdir(parents=True)
            (stage / "grid_agent.py").write_text("print('grid')\n", encoding="utf-8")
            (stage / "web" / "dist" / "index.html").write_text("<html></html>", encoding="utf-8")
            archive = builder.create_payload_zip(stage, root / "payload.zip")
            self.assertTrue(archive.is_file())
            with zipfile.ZipFile(archive) as zf:
                names = set(zf.namelist())
            self.assertEqual(
                names, {"grid_agent.py", "web/dist/index.html"}
            )

    def test_stage_app_files_includes_runtime_sources_without_local_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "stage"
            builder.stage_app_files(stage, "3.0.0-test", builder.DEFAULT_REQUIREMENTS)
            self.assertTrue((stage / "grid_agent.py").is_file())
            self.assertTrue((stage / "grid_core" / "gateway.py").is_file())
            self.assertTrue((stage / "grid_core" / "updater.py").is_file())
            self.assertTrue((stage / "grid_core" / "transcript_index.py").is_file())
            self.assertTrue((stage / "grid_core" / "user_model.py").is_file())
            self.assertTrue((stage / "grid_video.py").is_file())
            self.assertTrue((stage / "grid_research30.py").is_file())
            self.assertTrue((stage / "grid_cli_harness.py").is_file())
            self.assertTrue((stage / "grid_machines.py").is_file())
            self.assertTrue((stage / "grid_plugin_catalog.py").is_file())
            self.assertTrue((stage / "grid_ops.py").is_file())
            self.assertTrue((stage / "grid_core" / "subagent_jobs.py").is_file())
            self.assertTrue((stage / "grid_core" / "dna_drafts.py").is_file())
            self.assertTrue((stage / "grid_core" / "skill_usage.py").is_file())
            self.assertTrue((stage / "grid_core" / "plugin_catalog.py").is_file())
            self.assertTrue((stage / "grid_core" / "plugin_catalog_data.py").is_file())
            self.assertTrue((stage / "grid_core" / "channels" / "base.py").is_file())
            self.assertTrue((stage / "grid_core" / "execution" / "serverless.py").is_file())
            self.assertTrue((stage / "grid_core" / "tokenizer.py").is_file())
            self.assertTrue((stage / "grid_core" / "ops.py").is_file())
            self.assertTrue((stage / "web" / "dist" / "manifest.webmanifest").is_file())
            self.assertTrue((stage / "web" / "dist" / "sw.js").is_file())
            self.assertTrue((stage / "docs" / "RESILIENCE_AND_OPS.md").is_file())
            self.assertTrue(
                (stage / "third_party" / "ffmpeg_skill" / "scripts" / "probe.py").is_file()
            )
            self.assertTrue(
                (stage / "third_party" / "ffmpeg_skill" / "mcp" / "server.py").is_file()
            )
            self.assertTrue(
                (stage / "third_party" / "ffmpeg_skill" / "LICENSE").is_file()
            )
            self.assertTrue(
                (stage / "third_party" / "last30days" / "scripts" / "last30days.py").is_file()
            )
            self.assertTrue(
                (stage / "third_party" / "cli_anything" / "registry.json").is_file()
            )
            self.assertTrue(
                (stage / "third_party" / "Claude-BugHunter" / "LICENSE-CONTENT").is_file()
            )
            self.assertTrue(
                (stage / "skill_library" / "video-editing" / "SKILL.md").is_file()
            )
            self.assertTrue(
                (stage / "skill_library" / "last30days-research" / "SKILL.md").is_file()
            )
            self.assertTrue(
                (stage / "skill_library" / "cli-anything" / "SKILL.md").is_file()
            )
            self.assertTrue(
                (stage / "skill_library" / "cli-anything" / "references" / "HARNESS.md").is_file()
            )
            self.assertTrue((stage / "skill_library" / "bb-methodology" / "SKILL.md").is_file())
            self.assertTrue(
                (stage / "skill_library" / "systematic-debugging" / "SKILL.md").is_file()
            )
            self.assertTrue((stage / "docs" / "ECOSYSTEM_INTEGRATIONS.md").is_file())
            self.assertTrue((stage / "docs" / "ADR-0001-grid-v3.md").is_file())
            self.assertFalse((stage / "internal").exists())
            self.assertTrue((stage / "web" / "dist" / "index.html").is_file())
            web_bundles = list((stage / "web" / "dist" / "assets").glob("index-*.js"))
            self.assertTrue(web_bundles)
            web_js = "\n".join(
                path.read_text(encoding="utf-8", errors="ignore") for path in web_bundles
            )
            for needle in ("User model", "Save to profile", "CONTEXT"):
                self.assertIn(needle, web_js)
            self.assertTrue((stage / "uninstall.ps1").is_file())
            self.assertTrue((stage / "launch_grid.cmd").is_file())
            self.assertEqual(
                (stage / "VERSION").read_text(encoding="utf-8").strip(),
                "3.0.0-test",
            )
            self.assertFalse((stage / "config.json").exists())
            self.assertFalse((stage / "run").exists())
            self.assertFalse((stage / "skills" / "goal-acceptance-check").exists())

    def test_sign_executable_validates_placeholder_and_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "GRID-Setup-test.exe"
            target.write_bytes(b"MZ")
            with self.assertRaisesRegex(RuntimeError, r"\{file\}"):
                builder.sign_executable(target, "echo no-placeholder")
            with self.assertRaisesRegex(RuntimeError, "missing file"):
                builder.sign_executable(root / "missing.exe", 'echo "{file}"')

    def test_sign_executable_runs_template_and_fails_on_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "GRID-Setup-test.exe"
            target.write_bytes(b"MZ")
            marker = root / "signed.txt"
            script = root / "sign.py"
            _write_sign_script(script, marker)
            template = f'"{sys.executable}" "{script}" "{{file}}"'
            builder.sign_executable(target, template)
            self.assertEqual(
                marker.read_text(encoding="utf-8").splitlines(),
                [str(target)],
            )

            marker.write_text("", encoding="utf-8")
            _write_sign_script(script, marker, exit_code=7)
            with self.assertRaisesRegex(RuntimeError, "exit 7"):
                builder.sign_executable(target, template)

    @unittest.skipUnless(
        os.name == "nt" and builder.find_csc() is not None,
        "Windows + .NET Framework csc.exe required for installer bootstrapper",
    )
    def test_signing_hook_runs_for_desktop_and_final_installer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_desktop = root / "desktop"
            fake_desktop.mkdir()
            (fake_desktop / "GRID.exe").write_bytes(b"MZ")
            marker = root / "signed.txt"
            script = root / "sign.py"
            _write_sign_script(script, marker)
            exe = root / "GRID-Setup-signed.exe"
            template = f'"{sys.executable}" "{script}" "{{file}}"'
            previous = os.environ.get("GRID_SIGN_COMMAND")
            os.environ["GRID_SIGN_COMMAND"] = template
            try:
                builder.build_installer(
                    output=exe,
                    version="3.0.0-test",
                    skip_runtime=True,
                    skip_desktop=False,
                    desktop_dir=str(fake_desktop),
                    verify=False,
                )
            finally:
                if previous is None:
                    os.environ.pop("GRID_SIGN_COMMAND", None)
                else:
                    os.environ["GRID_SIGN_COMMAND"] = previous
            signed_paths = marker.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(signed_paths), 2)
            self.assertEqual(Path(signed_paths[0]).name, "GRID.exe")
            self.assertEqual(Path(signed_paths[1]), exe)

    def _run_silent_install(self, exe: Path, install_dir: Path):
        return subprocess.run(
            [
                str(exe),
                "--silent",
                "--install-dir",
                str(install_dir),
                "--no-shortcuts",
            ],
            capture_output=True,
            timeout=180,
            check=False,
        )

    @unittest.skipUnless(
        os.name == "nt" and builder.find_csc() is not None,
        "Windows + .NET Framework csc.exe required for installer bootstrapper",
    )
    def test_silent_install_update_rolls_back_and_preserves_user_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install = root / "installed"
            exe_v1 = root / "GRID-Setup-v1.exe"
            builder.build_installer(
                output=exe_v1,
                version="3.0.0-test",
                skip_runtime=True,
                skip_desktop=True,
                verify=False,
            )
            first = self._run_silent_install(exe_v1, install)
            self.assertEqual(first.returncode, 0)
            self.assertEqual(
                (install / "VERSION").read_text(encoding="utf-8").strip(),
                "3.0.0-test",
            )
            (install / "config.json").write_text('{"keep": true}\n', encoding="utf-8")
            (install / "refs").mkdir()
            (install / "refs" / "keep.txt").write_text("keep me", encoding="utf-8")
            (install / "README.md").write_text("OLD README", encoding="utf-8")
            (install / "web" / "dist" / "stale-from-old.js").write_text(
                "stale", encoding="utf-8"
            )
            (install / "skill_library" / "external" / "custom").mkdir(parents=True)
            (install / "skill_library" / "external" / "custom" / "SKILL.md").write_text(
                "custom skill", encoding="utf-8"
            )

            exe_v2 = root / "GRID-Setup-v2.exe"
            builder.build_installer(
                output=exe_v2,
                version="3.0.1-test",
                skip_runtime=True,
                skip_desktop=True,
                verify=False,
            )
            # Force apply failure at VERSION after README and managed dirs apply.
            (install / "VERSION").unlink()
            (install / "VERSION").mkdir()
            failed = self._run_silent_install(exe_v2, install)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(
                (install / "README.md").read_text(encoding="utf-8"), "OLD README"
            )
            self.assertTrue((install / "web" / "dist" / "stale-from-old.js").is_file())
            self.assertEqual(
                (install / "config.json").read_text(encoding="utf-8"),
                '{"keep": true}\n',
            )
            self.assertEqual(
                (install / "refs" / "keep.txt").read_text(encoding="utf-8"),
                "keep me",
            )
            self.assertEqual(
                (
                    install
                    / "skill_library"
                    / "external"
                    / "custom"
                    / "SKILL.md"
                ).read_text(encoding="utf-8"),
                "custom skill",
            )
            self.assertEqual(list(root.glob(".grid-stage-*")), [])
            self.assertEqual(list(root.glob(".grid-backup-*")), [])

            (install / "VERSION").rmdir()
            retried = self._run_silent_install(exe_v2, install)
            self.assertEqual(retried.returncode, 0)
            self.assertEqual(
                (install / "VERSION").read_text(encoding="utf-8").strip(),
                "3.0.1-test",
            )
            self.assertNotEqual(
                (install / "README.md").read_text(encoding="utf-8"), "OLD README"
            )
            self.assertFalse((install / "web" / "dist" / "stale-from-old.js").exists())
            self.assertEqual(
                (install / "config.json").read_text(encoding="utf-8"),
                '{"keep": true}\n',
            )
            self.assertEqual(
                (install / "refs" / "keep.txt").read_text(encoding="utf-8"),
                "keep me",
            )
            self.assertEqual(
                (
                    install
                    / "skill_library"
                    / "external"
                    / "custom"
                    / "SKILL.md"
                ).read_text(encoding="utf-8"),
                "custom skill",
            )
            self.assertEqual(list(root.glob(".grid-stage-*")), [])
            self.assertEqual(list(root.glob(".grid-backup-*")), [])

    def test_android_apk_resolution_rejects_missing_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, "--android-apk does not exist"):
                builder.resolve_android_apk(str(Path(tmp) / "missing.apk"))

    @unittest.skipUnless(
        os.name == "nt" and builder.find_csc() is not None,
        "Windows + .NET Framework csc.exe required for installer bootstrapper",
    )
    def test_installer_bundles_android_apk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apk = root / "GRID-Android.apk"
            payload = b"PK\x03\x04fake-android-apk-payload"
            apk.write_bytes(payload)
            exe = root / "GRID-Setup-android.exe"
            builder.build_installer(
                output=exe,
                version="3.0.0-test",
                skip_runtime=True,
                skip_desktop=True,
                verify=False,
                android_apk=str(apk),
            )
            extract = root / "extracted"
            result = subprocess.run(
                [str(exe), "--extract-only", str(extract)],
                capture_output=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(result.returncode, 0)
            bundled = extract / "android" / "GRID-Android.apk"
            self.assertTrue(bundled.is_file())
            self.assertEqual(bundled.read_bytes(), payload)

    @unittest.skipUnless(
        os.name == "nt" and builder.find_csc() is not None,
        "Windows + .NET Framework csc.exe required for installer bootstrapper",
    )
    def test_smoke_installer_compiles_and_self_extracts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "GRID-Setup-smoke.exe"
            builder.build_installer(
                output=exe,
                version="3.0.0-test",
                skip_runtime=True,
                skip_desktop=True,
                verify=False,
            )
            self.assertTrue(exe.is_file())
            self.assertEqual(exe.read_bytes()[:2], b"MZ")
            extract = root / "extracted"
            result = subprocess.run(
                [str(exe), "--extract-only", str(extract)],
                capture_output=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            self.assertTrue((extract / "grid_agent.py").is_file())
            self.assertTrue((extract / "web" / "dist" / "index.html").is_file())
            self.assertEqual(
                (extract / "VERSION").read_text(encoding="utf-8").strip(),
                "3.0.0-test",
            )


if __name__ == "__main__":
    unittest.main()
