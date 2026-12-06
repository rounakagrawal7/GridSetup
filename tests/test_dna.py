import json
import tempfile
import unittest
from pathlib import Path

from grid_dna import DnaBudgetExceeded, DnaError, DnaNotFound, DnaStore


class DnaStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = DnaStore(Path(self.tmp.name) / "dna")

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_list_and_messages(self):
        room = self.store.create_room("Evolution")
        self.assertTrue(room["id"].startswith("dna-"))
        self.assertEqual(room["status"], "idle")
        self.assertEqual(len(self.store.list_rooms()), 1)

        first = self.store.add_message(
            room["id"], "user", "chat", "hello"
        )
        second = self.store.add_message(
            room["id"], "opencode", "answer", "hi"
        )
        self.assertEqual(first["id"], 1)
        self.assertEqual(second["id"], 2)

        loaded, messages = self.store.get_room(room["id"])
        self.assertEqual(loaded["message_count"], 2)
        self.assertEqual([m["content"] for m in messages], ["hello", "hi"])

        _, newer = self.store.get_room(room["id"], after=1)
        self.assertEqual([m["id"] for m in newer], [2])

    def test_proposal_and_status_transitions(self):
        room = self.store.create_room()
        self.store.add_message(
            room["id"], "opencode", "proposal", "add a skill", {"files": 2}
        )
        loaded, _ = self.store.get_room(room["id"])
        self.assertEqual(loaded["status"], "proposed")

        self.store.add_message(
            room["id"], "grid", "verification", "ok", {"ok": True}
        )
        loaded, _ = self.store.get_room(room["id"])
        self.assertEqual(loaded["status"], "verified")

        status = self.store.set_status(room["id"], "adopted", 3)
        self.assertEqual(status["status"], "adopted")
        self.assertEqual(status["generation"], 3)

    def test_validation_and_missing_room(self):
        with self.assertRaises(DnaNotFound):
            self.store.get_room("dna-missing")
        with self.assertRaises(DnaError):
            self.store.add_message("bad id!", "user", "chat", "x")
        room = self.store.create_room()
        with self.assertRaises(DnaError):
            self.store.add_message(room["id"], "nobody", "chat", "x")
        with self.assertRaises(DnaError):
            self.store.add_message(room["id"], "user", "unknown", "x")
        with self.assertRaises(DnaError):
            self.store.add_message(room["id"], "user", "chat", "")

    def test_listener_receives_new_messages(self):
        seen = []
        self.store.add_listener(
            lambda room_id, message: seen.append((room_id, message["id"]))
        )
        room = self.store.create_room()
        self.store.add_message(room["id"], "user", "chat", "hello")
        self.store.add_message(room["id"], "opencode", "answer", "hi")
        self.assertEqual(seen, [(room["id"], 1), (room["id"], 2)])

    def test_budget_archive_and_delete(self):
        room = self.store.create_room(
            "Budgeted",
            turn_budget=2,
            token_budget=100,
        )
        counted = self.store.consume_budget(room["id"], turns=1, tokens=40)
        self.assertEqual(counted["turns"], 1)
        self.assertEqual(counted["tokens"], 40)
        with self.assertRaises(DnaBudgetExceeded):
            self.store.consume_budget(room["id"], turns=2)
        with self.assertRaises(DnaBudgetExceeded):
            self.store.consume_budget(room["id"], tokens=100)

        archived = self.store.archive_room(room["id"], True)
        self.assertTrue(archived["archived"])
        self.assertEqual(self.store.list_rooms(), [])
        self.assertEqual(len(self.store.list_rooms(include_archived=True)), 1)
        self.store.archive_room(room["id"], False)
        self.assertEqual(len(self.store.list_rooms()), 1)

        self.store.delete_room(room["id"])
        with self.assertRaises(DnaNotFound):
            self.store.get_room(room["id"])

    def test_room_listener_receives_status_and_budget_changes(self):
        seen = []
        self.store.add_room_listener(
            lambda room_id, room: seen.append(room.get("status"))
        )
        room = self.store.create_room()
        self.store.set_status(room["id"], "review")
        self.store.consume_budget(room["id"], turns=1)
        self.assertIn("review", seen)
        self.assertEqual(len(seen), 2)

    def test_default_budgets_backfill_old_rooms(self):
        room = self.store.create_room()
        path = Path(self.tmp.name) / "dna" / "rooms" / room["id"] / "room.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop("turn_budget", None)
        data.pop("token_budget", None)
        data.pop("budget_version", None)
        path.write_text(json.dumps(data), encoding="utf-8")
        changed = self.store.apply_default_budgets(12, 500)
        self.assertEqual(changed, 1)
        loaded, _ = self.store.get_room(room["id"])
        self.assertEqual(loaded["turn_budget"], 12)
        self.assertEqual(loaded["token_budget"], 500)


if __name__ == "__main__":
    unittest.main()
