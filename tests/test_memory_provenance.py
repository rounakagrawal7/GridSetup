import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import grid_agent
from grid_agent import Recaller
from grid_core.memory_search import hybrid_search_memory
from grid_db import GridDB


class FakeBackend:
    def chat(self, messages, temperature=0.2):
        return "NONE"


class FakeMemory:
    def __init__(self, history=None):
        self.history = history or []


class MemoryProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = GridDB(str(self.root / "memory.duckdb"))
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.db.close)

    def test_atom_provenance_and_tombstone(self):
        atom_id = self.db.add_memory_atom(
            "Raxaul airport is targeted for commissioning in 2029",
            "raxaul airport 2029",
            4,
            source_kind="user",
            session_id="sess-a",
            turn_start=3,
            turn_end=4,
            source_message_id="msg-3",
            evidence_ref="refs/abc.md",
        )
        self.assertTrue(atom_id)
        prov = self.db.get_memory_provenance("atom", atom_id)
        self.assertEqual(prov["source_kind"], "user")
        self.assertEqual(prov["source_session"], "sess-a")
        self.assertEqual(prov["turn_start"], 3)
        self.assertEqual(prov["turn_end"], 4)
        self.assertEqual(prov["source_message_id"], "msg-3")
        self.assertEqual(prov["evidence_ref"], "refs/abc.md")

        items = self.db.list_memory_items()
        atom = next(item for item in items if item["layer"] == "atom")
        self.assertEqual(atom["provenance"]["source_kind"], "user")

        removed = self.db.forget_memory_item("atom", atom_id)
        self.assertIn("commissioning", removed["text"])
        self.assertEqual(self.db.memory_counts()["atoms"], 0)
        self.assertEqual(self.db.memory_counts()["tombstones"], 1)
        self.assertIsNone(
            self.db.add_memory_atom(
                "Raxaul airport is targeted for commissioning in 2029",
                "x",
                5,
            )
        )

    def test_scenario_and_ref_tombstones(self):
        scenario_id = self.db.add_memory_scenario(
            "Airport research",
            "Looked up Raxaul timeline and tender",
            1,
            4,
            source_kind="distill",
        )
        self.assertTrue(scenario_id)
        self.assertTrue(self.db.forget_memory_item("scenario", scenario_id))
        self.assertIsNone(
            self.db.add_memory_scenario(
                "Airport research",
                "Looked up Raxaul timeline and tender",
                5,
                6,
            )
        )

        self.db.store_memory_ref(
            "ref0001", "web_search", "Raxaul airport", "result preview", "refs/ref0001.md"
        )
        prov = self.db.get_memory_provenance("ref", "ref0001")
        self.assertEqual(prov["source_kind"], "tool")
        self.assertTrue(self.db.forget_memory_item("ref", "ref0001"))
        self.assertIsNone(
            self.db.store_memory_ref(
                "ref0002", "web_search", "Raxaul airport", "result preview", "refs/ref0002.md"
            )
        )

    def test_profile_tombstone_blocks_remember_and_merge(self):
        persona = self.root / "grid_persona.md"
        refs = self.root / "refs"
        with mock.patch.object(grid_agent, "PERSONA_FILE", str(persona)), \
                mock.patch.object(grid_agent, "REFS_DIR", str(refs)):
            recaller = Recaller(FakeBackend(), self.db, FakeMemory())
            self.assertIn("Saved", recaller.remember("Likes tables"))
            entries = recaller.profile_entries()
            self.assertEqual(entries[0]["layer"], "profile")
            self.assertEqual(entries[0]["provenance"]["source_kind"], "user")

            self.assertIn("Removed 1", recaller.forget("tables"))
            self.assertIn("Not re-adding", recaller.remember("Likes tables"))
            self.assertEqual(recaller._merge_facts(["Likes tables"]), 0)
            self.assertTrue(self.db.list_memory_tombstones())

    def test_update_atom_clears_embedding_and_marks_edited(self):
        atom_id = self.db.add_memory_atom("Old fact", "old fact", 1)
        self.db.set_memory_embedding("atom", atom_id, "hash-256", [0.1, 0.2], "old")
        self.assertTrue(self.db.update_memory_atom(int(atom_id), "New fact"))
        item = next(
            item for item in self.db.list_memory_items()
            if item["layer"] == "atom" and item["item_id"] == atom_id
        )
        self.assertEqual(item["text"], "New fact")
        self.assertEqual(item["provenance"]["source_kind"], "edited")
        self.assertEqual(self.db.get_memory_embedding("atom", atom_id), {})

    def test_build_context_includes_provenance(self):
        persona = self.root / "grid_persona.md"
        refs = self.root / "refs"
        self.db.add_memory_atom(
            "Raxaul airport commissioning target is 2029",
            "raxaul airport commissioning 2029",
            2,
            source_kind="user",
        )
        config = {
            "memory": {
                "semantic": {
                    "enabled": True,
                    "provider": "hash",
                }
            }
        }
        with mock.patch.object(grid_agent, "PERSONA_FILE", str(persona)), \
                mock.patch.object(grid_agent, "REFS_DIR", str(refs)), \
                mock.patch("grid_core.config.load_config", return_value=config):
            recaller = Recaller(FakeBackend(), self.db, FakeMemory())
            context = recaller.build_context("Raxaul airport opening date")
        self.assertIn("RECALLED MEMORY", context)
        self.assertIn("Raxaul airport commissioning target", context)
        self.assertIn("user", context)

    def test_hybrid_semantic_search_finds_paraphrase(self):
        self.db.add_memory_atom(
            "Raxaul airport commissioning target is 2029",
            "raxaul airport commissioning 2029",
            2,
            source_kind="user",
        )
        self.db.add_memory_atom(
            "The weather in Kathmandu is clear",
            "weather kathmandu clear",
            2,
            source_kind="user",
        )

        vectors = {
            "Raxaul airport commissioning target is 2029": [1.0, 0.0],
            "The weather in Kathmandu is clear": [0.0, 1.0],
            "aviation project schedule": [0.98, 0.05],
        }

        def embedder(text, config):
            return vectors.get(text)

        results = hybrid_search_memory(
            self.db,
            "aviation project schedule",
            {"memory": {"semantic": {"enabled": True, "provider": "hash"}}},
            limit=2,
            embedder=embedder,
        )
        self.assertTrue(results)
        self.assertIn("Raxaul airport", results[0]["text"])
        self.assertGreater(results[0]["semantic_score"], 0.9)


if __name__ == "__main__":
    unittest.main()
