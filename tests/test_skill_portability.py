import tempfile
import unittest
from pathlib import Path

from grid_skill_portability import (
    SkillPortabilityError,
    export_skill,
    import_skill,
    is_agent_skill_name,
)
from grid_skilldocs import SkillDocManager


def write_skill(
    root: Path,
    name: str,
    description: str = "Use this for testing.",
    manifest: bool = False,
) -> Path:
    folder = root / name
    (folder / "references").mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\n"
        f"name: {name}\n"
        f"description: {description}\n"
        "license: MIT\n"
        "---\n\n"
        "# Test skill\n\n"
        "Read `references/notes.md` when needed.\n",
        encoding="utf-8",
    )
    (folder / "references" / "notes.md").write_text(
        "A reference note.\n", encoding="utf-8"
    )
    if manifest:
        (folder / "manifest.json").write_text(
            '{"name": "%s", "kind": "procedure"}\n' % name,
            encoding="utf-8",
        )
    return folder


class SkillPortabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.skills = self.root / "skills"
        self.library = self.root / "library"
        self.external = self.root / "external"
        self.skills.mkdir()
        self.library.mkdir()
        self.external.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_agent_skill_name_rules(self):
        self.assertTrue(is_agent_skill_name("pdf-tools"))
        self.assertTrue(is_agent_skill_name("a1-b2"))
        self.assertFalse(is_agent_skill_name("pdf_tools"))
        self.assertFalse(is_agent_skill_name("PDF-Tools"))

    def test_import_and_discover_external(self):
        source = write_skill(self.root / "downloads", "pdf-tools")
        result = import_skill(source, dest_root=self.external)
        self.assertTrue(result["ok"])
        self.assertTrue((self.external / "pdf-tools" / "SKILL.md").is_file())
        manager = SkillDocManager([self.skills, self.external, self.library])
        doc = manager.skills["pdf-tools"]
        self.assertFalse(doc.error, doc.error)
        self.assertEqual(doc.source, "external")
        self.assertIn("testing", doc.description)

    def test_import_rejects_underscore_name(self):
        source = write_skill(self.root / "downloads", "pdf_tools")
        with self.assertRaises(SkillPortabilityError):
            import_skill(source, dest_root=self.external)

    def test_import_refuses_overwrite_without_force(self):
        source = write_skill(self.root / "downloads", "pdf-tools")
        import_skill(source, dest_root=self.external)
        with self.assertRaises(SkillPortabilityError):
            import_skill(source, dest_root=self.external)
        (source / "SKILL.md").write_text(
            (source / "SKILL.md").read_text(encoding="utf-8").replace(
                "Use this for testing.",
                "Updated description.",
            ),
            encoding="utf-8",
        )
        import_skill(source, dest_root=self.external, force=True)
        manager = SkillDocManager([self.external])
        self.assertIn("Updated description", manager.skills["pdf-tools"].description)

    def test_import_skips_pycache(self):
        source = write_skill(self.root / "downloads", "pdf-tools")
        (source / "__pycache__").mkdir()
        (source / "__pycache__" / "bad.pyc").write_text("x", encoding="utf-8")
        import_skill(source, dest_root=self.external)
        self.assertFalse((self.external / "pdf-tools" / "__pycache__").exists())

    def test_export_procedure_without_manifest(self):
        write_skill(self.skills, "demo-skill", manifest=True)
        dest = self.root / "exported"
        result = export_skill(
            "demo-skill",
            dest,
            roots=[self.skills, self.library, self.external],
        )
        self.assertTrue(result["ok"])
        exported = dest / "demo-skill"
        self.assertTrue((exported / "SKILL.md").is_file())
        self.assertTrue((exported / "references" / "notes.md").is_file())
        self.assertFalse((exported / "manifest.json").exists())
        self.assertTrue(result["agent_compatible_name"])

    def test_export_can_include_manifest(self):
        write_skill(self.skills, "demo-skill", manifest=True)
        dest = self.root / "exported"
        export_skill(
            "demo-skill",
            dest,
            include_manifest=True,
            roots=[self.skills, self.library, self.external],
        )
        self.assertTrue((dest / "demo-skill" / "manifest.json").is_file())

    def test_export_refuses_existing_destination(self):
        write_skill(self.skills, "demo-skill", manifest=True)
        dest = self.root / "exported"
        (dest / "demo-skill").mkdir(parents=True)
        with self.assertRaises(SkillPortabilityError):
            export_skill(
                "demo-skill",
                dest,
                roots=[self.skills, self.library, self.external],
            )

    def test_export_rejects_unknown_skill(self):
        with self.assertRaises(SkillPortabilityError):
            export_skill(
                "missing",
                self.root / "exported",
                roots=[self.skills, self.library, self.external],
            )


if __name__ == "__main__":
    unittest.main()
