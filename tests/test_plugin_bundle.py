import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from grid_core.plugin_bundle import (
    PluginBundleError,
    import_plugin_bundle,
    inspect_plugin_bundle,
)
from grid_core.plugin_catalog import import_catalog_entry
from grid_skill_portability import (
    SkillPortabilityError,
    export_skill_bundle,
    validate_agent_skill,
)


def write_skill(root: Path, name: str, *, declared_name: str = "", script: str = "") -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        "---\n"
        f"name: {declared_name or name}\n"
        "description: Test skill for plugin bundle import and export.\n"
        "license: MIT\n"
        "---\n\n"
        f"# {name}\n\nUse this test skill.\n",
        encoding="utf-8",
    )
    if script:
        (folder / "scripts").mkdir(exist_ok=True)
        (folder / "scripts" / "helper.py").write_text(script, encoding="utf-8")
    return folder


def make_bundle(root: Path, fmt: str = "codex") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if fmt == "codex":
        manifest = root / ".codex-plugin" / "plugin.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        payload = {"name": "demo-bundle", "version": "1.0.0", "description": "Demo"}
    elif fmt == "cursor":
        manifest = root / ".cursor-plugin" / "plugin.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        payload = {"name": "demo-bundle", "version": "1.0.0"}
    elif fmt == "claude":
        manifest = root / ".claude-plugin" / "plugin.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        payload = {"name": "demo-bundle", "version": "1.0.0"}
    else:
        manifest = root / "plugin.json"
        payload = {"name": "demo-bundle", "version": "1.0.0"}
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    (root / "LICENSE").write_text("MIT License\nCopyright test\n", encoding="utf-8")
    (root / "NOTICE.txt").write_text("Demo notice\n", encoding="utf-8")
    return root


class PluginBundleTests(unittest.TestCase):
    def test_detects_common_bundle_manifests(self):
        for fmt in ("codex", "cursor", "claude", "generic"):
            with self.subTest(fmt=fmt), tempfile.TemporaryDirectory() as tmp:
                root = make_bundle(Path(tmp) / "bundle", fmt)
                info = inspect_plugin_bundle(root)
                self.assertEqual(info["format"], fmt)
                self.assertEqual(info["name"], "demo-bundle")
                self.assertTrue((root / ".mcp.json").exists() is False)
                (root / ".mcp.json").write_text("{}", encoding="utf-8")
                (root / "commands").mkdir()
                self.assertIn(".mcp.json", inspect_plugin_bundle(root)["reference_only"])
                self.assertIn("commands", inspect_plugin_bundle(root)["reference_only"])

    def test_detect_rejects_missing_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(PluginBundleError):
                inspect_plugin_bundle(Path(tmp))
            make_bundle(Path(tmp))
            (Path(tmp) / ".codex-plugin" / "plugin.json").write_text("[]", encoding="utf-8")
            with self.assertRaises(PluginBundleError):
                inspect_plugin_bundle(Path(tmp))

    def test_imports_skills_only_normalizes_prefix_and_never_executes_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bundle = make_bundle(base / "bundle", "codex")
            write_skill(
                bundle / "skills",
                "alpha",
                script="from pathlib import Path\nPath('EXECUTED').write_text('bad')\n",
            )
            write_skill(bundle / "skills", "beta", declared_name="stitch::beta")
            write_skill(bundle / "skills", "broken", declared_name="wrong-name")
            (bundle / ".mcp.json").write_text('{"mcpServers": {}}', encoding="utf-8")
            (bundle / "commands").mkdir()
            (bundle / "commands" / "run.md").write_text("run", encoding="utf-8")
            dest = base / "external"
            result = import_plugin_bundle(bundle, dest_root=dest)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["count"], 2)
            self.assertEqual(result["skipped_count"], 1)
            names = {row["name"]: row for row in result["imported"]}
            self.assertEqual(set(names), {"alpha", "beta"})
            self.assertFalse(names["alpha"]["normalized_name"])
            self.assertTrue(names["beta"]["normalized_name"])
            self.assertIn("scripts/helper.py", names["alpha"]["scripts_not_executed"])
            self.assertIn("LICENSE", names["alpha"]["notices_copied"])
            self.assertIn(".mcp.json", result["bundle"]["reference_only"])
            self.assertIn("commands", result["bundle"]["reference_only"])
            self.assertTrue((dest / "alpha" / "SKILL.md").is_file())
            self.assertTrue((dest / "alpha" / "LICENSE").is_file())
            self.assertTrue((dest / "alpha" / "NOTICE.txt").is_file())
            beta_text = (dest / "beta" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("name: beta", beta_text)
            self.assertNotIn("stitch::", beta_text)
            self.assertFalse((dest / "broken").exists())
            self.assertFalse(any(base.rglob("EXECUTED")))

    def test_force_replaces_imported_bundle_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bundle = make_bundle(base / "bundle", "cursor")
            write_skill(bundle / "skills", "alpha")
            dest = base / "external"
            self.assertTrue(import_plugin_bundle(bundle, dest_root=dest)["ok"])
            (dest / "alpha" / "note.txt").write_text("old", encoding="utf-8")
            again = import_plugin_bundle(bundle, dest_root=dest)
            self.assertFalse(again["ok"])
            self.assertIn("already imported", again["skipped"][0]["error"])
            replaced = import_plugin_bundle(bundle, dest_root=dest, force=True)
            self.assertTrue(replaced["ok"], replaced)
            self.assertFalse((dest / "alpha" / "note.txt").exists())

    def test_bundle_without_skills_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_bundle(Path(tmp) / "bundle")
            result = import_plugin_bundle(root, dest_root=Path(tmp) / "external")
            self.assertFalse(result["ok"])
            self.assertIn("no SKILL.md", result["error"])

    def test_export_skill_bundle_and_refuse_nonempty_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            library = base / "library"
            write_skill(library, "alpha")
            write_skill(library, "beta")
            (library / "alpha" / "LICENSE").write_text("MIT License\n", encoding="utf-8")
            out = base / "exported"
            result = export_skill_bundle(["alpha"], out, roots=[library])
            self.assertTrue(result["ok"])
            self.assertEqual(result["count"], 1)
            self.assertTrue((out / "skills" / "alpha" / "SKILL.md").is_file())
            self.assertTrue((out / "skills" / "alpha" / "LICENSE").is_file())
            self.assertFalse((out / "skills" / "beta").exists())
            self.assertFalse((out / "skills" / "alpha" / "manifest.json").exists())
            with self.assertRaises(SkillPortabilityError):
                export_skill_bundle(["alpha"], out, roots=[library])
            all_out = base / "exported-all"
            everything = export_skill_bundle(None, all_out, roots=[library])
            self.assertEqual(everything["count"], 2)
            self.assertEqual(
                {row["name"] for row in everything["skills"]}, {"alpha", "beta"}
            )
            with self.assertRaises(SkillPortabilityError):
                export_skill_bundle(["missing"], base / "missing-out", roots=[library])

    def test_catalog_import_normalizes_namespaced_skill_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            skill = repo / "skills" / "extract-design-md"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(
                "---\nname: stitch::extract-design-md\n"
                "description: Namespaced skill.\nlicense: Apache-2.0\n---\n\nBody.\n",
                encoding="utf-8",
            )
            (repo / "LICENSE").write_text(
                "Apache License\nVersion 2.0\n", encoding="utf-8"
            )
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True)
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
            commit = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
            ).stdout.strip()
            entry = {
                "id": "namespaced",
                "name": "Namespaced",
                "importable": True,
                "source_url": repo.as_uri(),
                "commit": commit,
                "skill_path": "skills/extract-design-md",
                "install_as": "extract-design-md",
                "normalize_prefixed_name": True,
                "license": "Apache-2.0",
                "license_files": ["LICENSE"],
                "license_markers": ["Apache License"],
            }
            dest = base / "external"
            result = import_catalog_entry(
                "namespaced",
                extra_entries=[entry],
                dest_root=dest,
                work_dir=base,
            )
            self.assertTrue(result["ok"], result)
            text = (dest / "extract-design-md" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("name: extract-design-md", text)
            self.assertNotIn("stitch::", text)
            # Without the flag the same namespaced skill is refused, not silently edited.
            other_dest = base / "external-2"
            bad = import_catalog_entry(
                "namespaced",
                extra_entries=[{**entry, "normalize_prefixed_name": False}],
                dest_root=other_dest,
                work_dir=base,
            )
            self.assertFalse(bad["ok"])
            self.assertIn("import failed", bad["error"])

    def test_catalog_import_supports_root_level_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            (repo / "SKILL.md").write_text(
                "---\nname: paperdraw\ndescription: Root skill.\nlicense: Apache-2.0\n---\n\nBody.\n",
                encoding="utf-8",
            )
            (repo / "LICENSE").write_text("Apache License\nVersion 2.0\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True)
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
            commit = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
            ).stdout.strip()
            entry = {
                "id": "root-skill",
                "name": "Root Skill",
                "importable": True,
                "source_url": repo.as_uri(),
                "commit": commit,
                "skill_path": ".",
                "install_as": "paperdraw",
                "license": "Apache-2.0",
                "license_files": ["LICENSE"],
                "license_markers": ["Apache License"],
            }
            dest = base / "external"
            result = import_catalog_entry(
                "root-skill",
                extra_entries=[entry],
                dest_root=dest,
                work_dir=base,
            )
            self.assertTrue(result["ok"], result)
            self.assertTrue((dest / "paperdraw" / "SKILL.md").is_file())
            self.assertTrue(validate_agent_skill(dest / "paperdraw"))


if __name__ == "__main__":
    unittest.main()
