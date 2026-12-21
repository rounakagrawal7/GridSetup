import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grid_core import dna_drafts, skill_usage
from grid_core.dna_drafts import (
    approve_draft,
    create_draft_from_gap_group,
    format_drafts_text,
    list_drafts,
    maybe_draft_from_complex_task,
    maybe_draft_from_gaps,
    reject_draft,
)
from grid_core.plugin_catalog import (
    catalog_info_text,
    catalog_list_text,
    import_catalog_entry,
    is_entry_installed,
)
from grid_core.plugin_catalog_data import catalog_entries
from grid_dna import DnaStore
from grid_plugin_catalog import catalog_main
from grid_permissions import classify_tool
from grid_subcommands import subcommands_for
from grid_tools import Tools


def _git(args, cwd):
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )


def _make_skill_repo(root: Path, *, name="demo-skill", license_text="MIT License\nCopyright (c) test\n", description="Demo skill for catalog tests."):
    repo = root / "repo"
    repo.mkdir(parents=True)
    skill = repo / "skills" / name
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\n"
        f"name: {name}\n"
        f"description: {description}\n"
        "license: MIT\n"
        "---\n\n# Demo skill\n\nUse the demo procedure.\n",
        encoding="utf-8",
    )
    (skill / "scripts").mkdir()
    (skill / "scripts" / "tool.py").write_text("print('never run')\n", encoding="utf-8")
    (repo / "LICENSE").write_text(license_text, encoding="utf-8")
    _git(["init", "-q"], repo)
    _git(["config", "user.email", "test@example.com"], repo)
    _git(["config", "user.name", "Test"], repo)
    _git(["add", "."], repo)
    _git(["commit", "-q", "-m", "init"], repo)
    commit = _git(["rev-parse", "HEAD"], repo).stdout.strip()
    return repo, commit


class SkillUsageTests(unittest.TestCase):
    def test_record_report_and_suggestions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "refs" / "skill_usage.json"
            self.assertTrue(skill_usage.record_skill_usage("video-editing", "load", path=path))
            self.assertTrue(skill_usage.record_skill_usage("video-editing", "load", path=path))
            self.assertTrue(skill_usage.record_skill_usage("video-editing", "load", path=path))
            self.assertTrue(skill_usage.record_skill_usage("video-editing", "read", path=path))
            report = skill_usage.usage_report_text(path=path)
            self.assertIn("video-editing", report)
            self.assertIn("3 loads", report)
            self.assertIn("Refine suggestions", report)
            self.assertIn("human approval required", report)
            self.assertIn("/jobs show video-editing", skill_usage.suggestions_text(path=path))
            self.assertFalse(skill_usage.record_skill_usage("Bad Name!", "load", path=path))
            self.assertFalse(skill_usage.record_skill_usage("video-editing", "bogus", path=path))

    def test_outcomes_drive_failure_suggestion(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "usage.json"
            for _ in range(2):
                skill_usage.record_skill_outcome("bug-bounty", False, note="tool failed", path=path)
            skill_usage.record_skill_outcome("bug-bounty", True, path=path)
            text = skill_usage.suggestions_text(path=path)
            self.assertIn("bug-bounty", text)
            self.assertIn("2 recorded failure", text)
            self.assertIn("tool failed", text)

    def test_empty_usage_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("No skill usage recorded", skill_usage.usage_report_text(path=Path(tmp) / "u.json"))
            self.assertIn("No skill refinement suggestions", skill_usage.suggestions_text(path=Path(tmp) / "u.json"))

    def test_skill_load_tool_records_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("GRID_WORKDIR")
            os.environ["GRID_WORKDIR"] = tmp
            try:
                with mock.patch.object(
                    Tools,
                    "skilldocs",
                    mock.Mock(load_text=lambda name: f"Skill: {name}\nBody"),
                ):
                    output = Tools._skill_load("video-editing")
                self.assertIn("Skill: video-editing", output)
                rows = skill_usage.usage_rows()
                self.assertEqual(rows[0]["name"], "video-editing")
                self.assertEqual(rows[0]["loads"], 1)
            finally:
                if old is None:
                    os.environ.pop("GRID_WORKDIR", None)
                else:
                    os.environ["GRID_WORKDIR"] = old


class DnaDraftTests(unittest.TestCase):
    def _gap(self, task="extract tables from scanned PDFs", complete=True, **extra):
        meta = {
            "task": task,
            "expected": "table rows exported as CSV",
            "actual": "no table tool available",
            "tool": "document_read",
            "attempts": 2,
            "evidence": "OCR text present but table structure lost",
            "suggested_help": "Add a table extraction checklist",
            "complete": complete,
            "correlation": "abc123",
            **extra,
        }
        return {"id": 1, "kind": "gap", "sender": "grid", "content": f"CAPABILITY GAP\nTask: {task}", "meta": meta}

    def test_gap_group_creates_staged_procedure_draft_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            dna_root = Path(tmp) / "dna"
            gap = self._gap()
            # First gap alone does not draft (threshold 2).
            store = DnaStore(dna_root)
            room = store.create_room("review")
            store.add_message(room["id"], "grid", "gap", gap["content"], gap["meta"])
            self.assertIsNone(
                maybe_draft_from_gaps(store, room["id"], gap, threshold=2)
            )
            # A second matching gap creates one pending draft, never applied.
            second = dict(gap)
            second["id"] = 2
            second["meta"] = dict(gap["meta"], correlation="def456")
            store.add_message(room["id"], "grid", "gap", second["content"], second["meta"])
            draft = maybe_draft_from_gaps(store, room["id"], second, threshold=2)
            self.assertIsNotNone(draft)
            self.assertEqual(draft["status"], "pending_review")
            self.assertTrue(draft["valid"])
            self.assertEqual(draft["source"], "gap")
            self.assertIn("gap-extract-tables-from-scanned-pdfs", draft["name"])
            # Deduplicated for same task key.
            again = maybe_draft_from_gaps(store, room["id"], second, threshold=2)
            self.assertEqual(again["id"], draft["id"])
            drafts = list_drafts(dna_root)
            self.assertEqual(len(drafts), 1)
            listed = format_drafts_text(drafts)
            self.assertIn("pending_review", listed)
            self.assertIn("draft-approve", listed)
            # Procedure package is staged with SKILL.md + manifest.json and no .py.
            package = dna_root / "drafts" / draft["id"] / draft["name"]
            self.assertTrue((package / "SKILL.md").is_file())
            self.assertTrue((package / "manifest.json").is_file())
            self.assertFalse(list(package.rglob("*.py")))

    def test_incomplete_gap_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DnaStore(Path(tmp) / "dna")
            room = store.create_room("review")
            gap = self._gap(complete=False)
            store.add_message(room["id"], "grid", "gap", gap["content"], gap["meta"])
            self.assertIsNone(maybe_draft_from_gaps(store, room["id"], gap, threshold=1))

    def test_complex_task_draft_and_manual_reject(self):
        with tempfile.TemporaryDirectory() as tmp:
            dna_root = Path(tmp) / "dna"
            chain = [
                ("osint", "example.com", "dns ok"),
                ("browser", "open https://example.com", "title Example"),
                ("table", "a|b\n1|2", "rendered"),
                ("write_file", "notes.md", "saved"),
            ]
            draft = maybe_draft_from_complex_task(
                "Investigate example.com and write a short brief",
                chain,
                outcome="Brief saved to notes.md",
                dna_root=dna_root,
            )
            self.assertIsNotNone(draft)
            self.assertEqual(draft["source"], "complex_task")
            self.assertTrue(draft["valid"])
            self.assertTrue((dna_root / "drafts" / draft["id"] / draft["name"] / "SKILL.md").is_file())
            # Duplicate task returns existing draft.
            again = maybe_draft_from_complex_task(
                "Investigate example.com and write a short brief",
                chain,
                dna_root=dna_root,
            )
            self.assertEqual(again["id"], draft["id"])
            # Reject only updates the draft record.
            rejected = reject_draft(draft["id"], "not useful", dna_root=dna_root)
            self.assertTrue(rejected["ok"])
            self.assertEqual(rejected["draft"]["status"], "rejected")
            self.assertEqual(rejected["draft"]["reject_note"], "not useful")
            self.assertFalse(reject_draft("draft-000000000000", dna_root=dna_root)["ok"])

    def test_approve_draft_human_gate_validates_and_applies(self):
        with tempfile.TemporaryDirectory() as tmp:
            dna_root = Path(tmp) / "dna"
            skills_dir = Path(tmp) / "skills"
            skills_dir.mkdir()
            gap = self._gap()
            draft = create_draft_from_gap_group([gap, gap], dna_root=dna_root)
            self.assertEqual(draft["status"], "pending_review")
            self.assertEqual(list(skills_dir.iterdir()), [])
            tools = mock.Mock()
            tools.skilldocs = mock.Mock()
            tools.skilldocs.skills = {draft["name"]: object()}
            tools.skilldocs.discover = mock.Mock()
            tools.skills = None
            tools.registry = {}
            result = approve_draft(
                draft["id"],
                tools,
                approver="reviewer",
                dna_root=dna_root,
                skills_dir=skills_dir,
                generations_dir=dna_root / "generations",
            )
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["draft"]["status"], "approved")
            self.assertEqual(result["draft"]["approver"], "reviewer")
            self.assertTrue((skills_dir / draft["name"] / "SKILL.md").is_file())
            tools.skilldocs.discover.assert_called()
            # Approving twice is refused.
            again = approve_draft(
                draft["id"], tools, dna_root=dna_root, skills_dir=skills_dir
            )
            self.assertFalse(again["ok"])
            self.assertIn("approved", again["error"])


class CatalogTests(unittest.TestCase):
    def test_catalog_list_info_and_reference_boundaries(self):
        entries = {entry["id"]: entry for entry in catalog_entries()}
        for expected in (
            "video-editing",
            "last30days-research",
            "cli-anything",
            "claude-bughunter",
            "superpowers",
            "superpowers-using-git-worktrees",
            "bughunter-hunt-csrf",
            "worldmonitor",
            "context-mode",
            "magnitude",
            "anthropics-skills",
            "mattpocock-tdd",
            "gemini-api-dev",
            "mengto-no-ai-design-slop",
            "mengto-landing-page-to-tutorial",
            "explainer-video",
            "cinetic-studio",
            "paperdraw",
            "stitch-extract-design-md",
            "stitch-generate-design",
            "stitch-design-md",
        ):
            self.assertIn(expected, entries)
        listing = catalog_list_text("security")
        self.assertIn("claude-bughunter", listing)
        self.assertIn("bughunter-hunt-csrf", listing)
        info = catalog_info_text("bughunter-hunt-csrf")
        self.assertIn("CC-BY-4.0", info)
        self.assertIn("224ed6eeb34408612d5e83971088cb7fc0d136a0", info)
        self.assertIn("Import:", info)
        world = catalog_info_text("worldmonitor")
        self.assertIn("AGPL-3.0", world)
        self.assertIn("not importable", world)
        self.assertIn("claude-bughunter", catalog_main("list security"))
        self.assertIn("bughunter-hunt-csrf", catalog_main("info bughunter-hunt-csrf"))
        self.assertIn("Installed catalog entries", catalog_main("installed"))
        self.assertIn("GRID plugin/skill catalog", catalog_main("help"))
        self.assertIn("Unknown catalog command", catalog_main("bogus"))
        self.assertIn("Import refused", catalog_main("import worldmonitor"))

    def test_import_refuses_reference_only_and_unpinned(self):
        result = import_catalog_entry("worldmonitor", dest_root=Path(tempfile.gettempdir()) / "x")
        self.assertFalse(result["ok"])
        self.assertIn("not importable", result["error"])
        custom = [{
            "id": "unpinned",
            "name": "Unpinned",
            "importable": True,
            "source_url": "https://github.com/example/repo",
            "skill_path": "skills/demo",
            "install_as": "demo",
            "license": "MIT",
            "license_markers": ["MIT License"],
        }]
        result = import_catalog_entry("unpinned", extra_entries=custom)
        self.assertFalse(result["ok"])
        self.assertIn("pinned to a commit", result["error"])

    def test_import_pinned_local_skill_validates_license_and_never_runs_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo, commit = _make_skill_repo(base, name="demo-skill")
            custom = [{
                "id": "demo-skill",
                "name": "Demo Skill",
                "importable": True,
                "source_url": repo.as_uri(),
                "commit": commit,
                "skill_path": "skills/demo-skill",
                "install_as": "demo-skill",
                "license": "MIT",
                "license_files": ["LICENSE"],
                "license_markers": ["MIT License"],
            }]
            dest = base / "external"
            result = import_catalog_entry(
                "demo-skill",
                extra_entries=custom,
                dest_root=dest,
                work_dir=base,
            )
            self.assertTrue(result["ok"], result)
            self.assertTrue((dest / "demo-skill" / "SKILL.md").is_file())
            self.assertTrue(result["discovered"])
            self.assertIn("scripts/tool.py", result["scripts_not_executed"])
            self.assertEqual(
                is_entry_installed(custom[0], dest_root=dest), True
            )
            # Second import refuses existing install.
            again = import_catalog_entry(
                "demo-skill", extra_entries=custom, dest_root=dest, work_dir=base
            )
            self.assertFalse(again["ok"])
            self.assertIn("already installed", again["error"])

    def test_import_rejects_bad_license_and_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo, commit = _make_skill_repo(base, name="demo-skill", license_text="All rights reserved.\n")
            entry = {
                "id": "demo-skill",
                "name": "Demo Skill",
                "importable": True,
                "source_url": repo.as_uri(),
                "commit": commit,
                "skill_path": "skills/demo-skill",
                "install_as": "demo-skill",
                "license": "MIT",
                "license_files": ["LICENSE"],
                "license_markers": ["MIT License"],
            }
            result = import_catalog_entry(
                "demo-skill", extra_entries=[entry], dest_root=base / "ext", work_dir=base
            )
            self.assertFalse(result["ok"])
            self.assertIn("license marker not found", result["error"])
            traversal = dict(entry, id="trav", skill_path="../outside", commit=commit)
            result = import_catalog_entry(
                "trav", extra_entries=[traversal], dest_root=base / "ext", work_dir=base
            )
            self.assertFalse(result["ok"])
            self.assertIn("skill_path", result["error"])
            bad_license = dict(entry, id="gpl", license_markers=["GNU General Public License"])
            result = import_catalog_entry(
                "gpl", extra_entries=[bad_license], dest_root=base / "ext", work_dir=base
            )
            self.assertFalse(result["ok"])
            self.assertIn("not on the permissive allowlist", result["error"])

    def test_catalog_tool_registered_and_wired(self):
        import grid_agent
        import grid_api

        self.assertIn("catalog", Tools.registry)
        self.assertIn("catalog", Tools.enabled)
        self.assertEqual(classify_tool("catalog"), "external")
        names = [row["name"] for row in subcommands_for("catalog")]
        for expected in ("list", "info", "installed", "import", "help"):
            self.assertIn(expected, names)
        self.assertIn("/catalog", grid_agent.SLASH_COMMANDS)
        self.assertIn("/catalog", grid_agent.SLASH_SUBCOMMANDS)
        self.assertTrue(hasattr(grid_api.GridAPIServer, "_cmd_catalog"))


if __name__ == "__main__":
    unittest.main()
