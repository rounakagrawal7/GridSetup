import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

import grid_mcp_server
from grid_core.meetings import (
    MeetingError,
    MeetingsStore,
    build_ics,
    extract_meeting,
    meetings_main,
    parse_transcript,
    render_markdown,
)
from grid_db import GridDB
from grid_life import LifeEngine


TRANSCRIPT = """[00:00] Alice: Welcome to the launch review. We have three items on the agenda.
[00:10] Bob: We decided to ship the beta on Friday.
[00:20] Alice: Action: Bob will update the pricing page by 2026-12-24.
[00:28] Bob: I'll send the rollout checklist tomorrow.
[00:35] Bob: Risk: the payment provider review might slip the launch.
[00:40] Alice: "We need to keep the migration reversible."
[00:50] Alice: Follow up: revisit analytics next week.
"""


class MeetingExtractionTests(unittest.TestCase):
    def test_extracts_structured_notes_deterministically(self):
        meeting = extract_meeting(
            TRANSCRIPT,
            title="Launch sync",
            attendees=["Priya"],
            started_at="2026-12-22T10:00:00",
            ended_at="2026-12-22T10:45:00",
            tags=["launch", "weekly"],
        )
        self.assertEqual(meeting["title"], "Launch sync")
        self.assertEqual(meeting["participants"], ["Alice", "Bob", "Priya"])
        self.assertEqual(meeting["duration_seconds"], 2700)
        self.assertIn("ship the beta", meeting["summary"].lower() + " " + str(meeting["decisions"]).lower())
        decisions = [item["text"] for item in meeting["decisions"]]
        self.assertTrue(any("ship the beta" in text for text in decisions), decisions)
        self.assertEqual(meeting["decisions"][0]["timestamp"], "00:10")
        actions = meeting["action_items"]
        pricing = next(item for item in actions if "pricing page" in item["text"])
        self.assertEqual(pricing["owner"], "Bob")
        self.assertEqual(pricing["due"], "2026-12-24")
        self.assertEqual(pricing["status"], "open")
        self.assertEqual(pricing["id"], "a1")
        checklist = next(item for item in actions if "rollout checklist" in item["text"])
        self.assertEqual(checklist["owner"], "Bob")
        self.assertEqual(checklist["due"], "2026-12-23")
        self.assertEqual(checklist["timestamp"], "00:28")
        risks = [item["text"] for item in meeting["risks"]]
        self.assertTrue(any("payment provider" in text for text in risks), risks)
        follow_ups = [item["text"] for item in meeting["follow_ups"]]
        self.assertTrue(any("analytics" in text for text in follow_ups), follow_ups)
        quotes = [item["text"] for item in meeting["quotes"]]
        self.assertIn("We need to keep the migration reversible.", quotes)
        self.assertEqual(meeting["quotes"][0]["speaker"], "Alice")
        self.assertEqual(meeting["quotes"][0]["timestamp"], "00:40")
        self.assertEqual(meeting["key_points"], extract_meeting(
            TRANSCRIPT, started_at="2026-12-22T10:00:00"
        )["key_points"])
        markdown = render_markdown(meeting)
        for heading in ("## Summary", "## Decisions", "## Action items", "## Risks", "## Quotes", "## Transcript"):
            self.assertIn(heading, markdown)
        self.assertIn("owner: Bob", markdown)
        self.assertIn("due: 2026-12-24", markdown)
        ics = build_ics({**meeting, "id": "mtg-ics-test"}, now=datetime(2026, 12, 22, 9, 0))
        self.assertIn("BEGIN:VCALENDAR\r\n", ics)
        self.assertIn("SUMMARY:Launch sync", ics)
        self.assertIn("SUMMARY:Action: update the pricing page by 2026-12-24.", ics)
        self.assertIn("DTSTART;VALUE=DATE:20261224", ics)
        self.assertEqual(ics.count("BEGIN:VEVENT"), 1 + sum(
            1 for item in actions if item.get("due")
        ))

    def test_parses_webvtt_srt_and_segments(self):
        vtt = """WEBVTT

00:00:01.000 --> 00:00:04.000
<v Alice>Hello everyone, let's decide on the launch.

00:00:05.000 --> 00:00:08.000
Bob: We decided to launch on Friday.
"""
        segments = parse_transcript(vtt)
        self.assertEqual(segments[0]["timestamp"], "00:00:01")
        self.assertIn("Alice", segments[0]["speaker"] + segments[0]["text"])
        self.assertTrue(any("decided" in item["text"] for item in segments))
        structured = parse_transcript(
            "",
            segments=[
                {"start": 65.5, "speaker": "Dana", "text": "Action: send the draft."},
                {"timestamp": "02:10", "text": "We agreed to pause hiring."},
            ],
        )
        self.assertEqual(structured[0]["timestamp"], "01:05")
        self.assertEqual(structured[0]["speaker"], "Dana")
        self.assertEqual(structured[1]["timestamp"], "02:10")
        with self.assertRaises(MeetingError):
            extract_meeting("   ")
        with self.assertRaises(MeetingError):
            extract_meeting("")

    def test_due_date_variants(self):
        text = "Action: Send the report by December 24, 2026.\nAction: Call the vendor by Friday."
        meeting = extract_meeting(text, started_at="2026-12-22T09:00:00")
        dues = [item["due"] for item in meeting["action_items"]]
        self.assertIn("2026-12-24", dues)
        self.assertIn("2026-12-25", dues)


class MeetingStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "refs" / "meetings"
        self.store = MeetingsStore(root=self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_store_files_search_and_list(self):
        meeting = self.store.create_from_transcript(
            TRANSCRIPT, title="Launch sync", started_at="2026-12-22T10:00:00"
        )
        mid = meeting["id"]
        self.assertRegex(mid, r"^mtg-\d{8}-\d{6}-")
        folder = self.root / mid
        for name in ("meeting.json", "notes.md", "transcript.txt", "transcript.json"):
            self.assertTrue((folder / name).is_file(), name)
        loaded = self.store.require(mid)
        self.assertEqual(loaded["title"], "Launch sync")
        self.assertEqual(loaded["source"], "transcript")
        # FTS5 index finds terms from decisions/transcript.
        results = self.store.search("payment provider")
        self.assertEqual([row["id"] for row in results], [mid])
        self.assertIn("payment", results[0]["snippet"].lower())
        self.assertEqual(self.store.search("unlikelyterm"), [])
        rows = self.store.list()
        self.assertEqual(rows[0]["id"], mid)
        self.assertEqual(rows[0]["title"], "Launch sync")
        self.assertGreaterEqual(rows[0]["actions"], 2)
        markdown = self.store.export_markdown(mid)
        self.assertIn("Launch sync", markdown)
        payload = json.loads(self.store.export_json(mid))
        self.assertEqual(payload["id"], mid)
        # Transcript index mirror is searchable too.
        from grid_core.transcript_index import TranscriptIndex

        index = TranscriptIndex(refs_dir=str(self.root.parent))
        hits = index.search("pricing page")
        self.assertTrue(any(hit["session_id"] == f"meeting:{mid}" for hit in hits), hits)
        # Delete is explicit and removes storage.
        self.assertTrue(self.store.delete(mid))
        self.assertFalse(folder.exists())
        self.assertEqual(self.store.search("payment provider"), [])
        self.assertFalse(self.store.delete(mid))

    def test_create_from_audio_uses_local_transcriber_and_preserves_segments(self):
        audio = self.base / "sync-audio.wav"
        audio.write_bytes(b"RIFFfake")
        calls = []

        def fake_transcribe(path, config, language=None):
            calls.append((path, config, language))
            return {
                "text": "Alice: We decided to ship Friday. Bob: Action: prepare notes tomorrow.",
                "backend": "fake-local",
                "segments": [
                    {"start": 0, "text": "We decided to ship Friday.", "speaker": "Alice"},
                    {"start": 12, "text": "Action: prepare notes tomorrow.", "speaker": "Bob"},
                ],
            }

        meeting = self.store.create_from_audio(
            audio,
            title="Audio sync",
            language="en",
            transcribe=fake_transcribe,
            started_at="2026-12-22T11:00:00",
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], "en")
        self.assertEqual(meeting["source"], "audio")
        self.assertEqual(meeting["audio_path"], str(audio.resolve()))
        self.assertTrue(meeting["decisions"])
        action = meeting["action_items"][0]
        self.assertEqual(action["text"], "prepare notes tomorrow.")
        self.assertEqual(action["timestamp"], "00:12")
        self.assertEqual(action["due"], "2026-12-23")
        with self.assertRaises(MeetingError):
            self.store.create_from_audio(self.base / "missing.wav", transcribe=fake_transcribe)

        def failing(path, config, language=None):
            raise RuntimeError("no engine")

        with self.assertRaises(MeetingError):
            self.store.create_from_audio(audio, transcribe=failing)

    def test_invalid_ids_and_empty_queries(self):
        with self.assertRaises(MeetingError):
            self.store.load("../escape")
        with self.assertRaises(MeetingError):
            self.store.load("bad id!")
        with self.assertRaises(MeetingError):
            self.store.require("mtg-does-not-exist")
        self.assertEqual(self.store.search(""), [])

    def test_export_ics_and_apply_to_life_idempotent(self):
        meeting = self.store.create_from_transcript(
            TRANSCRIPT, title="Launch sync", started_at="2026-12-22T10:00:00"
        )
        mid = meeting["id"]
        ics_path = self.base / "calendar.ics"
        result = self.store.export_ics(mid, ics_path)
        self.assertTrue(ics_path.is_file())
        text = ics_path.read_text(encoding="utf-8")
        self.assertIn("BEGIN:VCALENDAR", text)
        self.assertIn("SUMMARY:Action:", text)
        self.assertGreaterEqual(result["events"], 3)

        db_path = self.base / "life.duckdb"
        db = GridDB(str(db_path))
        try:
            life = LifeEngine(db, {}, now_fn=lambda: datetime(2026, 12, 22, 9, 0))
            outcome = self.store.apply_to_life(mid, life, create_goal=True)
            expected_actions = len(meeting["action_items"])
            self.assertGreaterEqual(expected_actions, 2)
            self.assertEqual(len(outcome["commitments_created"]), expected_actions)
            self.assertTrue(outcome["goal_id"])
            commitments = life.list_commitments("open")
            self.assertEqual(len(commitments), expected_actions)
            self.assertTrue(all(row["source"] == f"meeting:{mid}" for row in commitments))
            due_values = {str(row["due_at"])[:10] for row in commitments if row.get("due_at")}
            self.assertIn("2026-12-24", due_values)
            updated = self.store.require(mid)
            self.assertTrue(updated["linked"]["life_commitment_ids"])
            self.assertEqual(updated["linked"]["life_goal_id"], outcome["goal_id"])
            self.assertTrue(all(item["life_commitment_id"] for item in updated["action_items"]))
            again = self.store.apply_to_life(mid, life, create_goal=True)
            self.assertEqual(again["commitments_created"], [])
            self.assertEqual(again["commitments_skipped"], expected_actions)
            self.assertEqual(len(life.list_commitments("open")), expected_actions)
            self.assertEqual(again["goal_id"], outcome["goal_id"])
        finally:
            db.close()
        with self.assertRaises(MeetingError):
            self.store.apply_to_life(mid, None)


class MeetingCommandTests(unittest.TestCase):
    def test_cli_commands_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "refs" / "meetings"
            created = meetings_main(
                "new Launch sync | " + TRANSCRIPT.replace("\n", " "),
                root=root,
            )
            self.assertIn("Saved meeting mtg-", created)
            meeting_id = created.split("Saved meeting ", 1)[1].split(" ", 1)[0]
            listing = meetings_main("list --json", root=root)
            self.assertEqual(json.loads(listing)["meetings"][0]["id"], meeting_id)
            shown = meetings_main(f"show {meeting_id}", root=root)
            self.assertIn("## Action items", shown)
            raw = meetings_main(f"show {meeting_id} --json", root=root)
            self.assertEqual(json.loads(raw)["id"], meeting_id)
            found = meetings_main("search pricing", root=root)
            self.assertIn(meeting_id, found)
            self.assertIn("Meeting search results", found)
            no_hits = meetings_main("search zzznotfound", root=root)
            self.assertIn("No meeting notes matched", no_hits)
            # Import a VTT and SRT file.
            vtt = base / "sync.vtt"
            vtt.write_text(
                "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nDana: We decided to use SQLite.\n"
                "00:00:04.000 --> 00:00:06.000\nDana: Action: update docs by tomorrow.\n",
                encoding="utf-8",
            )
            imported = meetings_main(
                f'import "{vtt}" --title "VTT sync" --attendees "Dana,Eve" --tags "vtt,test"',
                root=root,
            )
            self.assertIn("Saved meeting mtg-", imported)
            self.assertIn("VTT sync", imported)
            calendar = meetings_main(f"calendar {meeting_id} {base / 'out'}", root=root)
            self.assertIn(".ics", calendar)
            self.assertTrue((base / "out.ics").is_file())
            doctor = meetings_main("doctor --json", root=root, config={"stt": {"engine": "off"}})
            payload = json.loads(doctor)
            self.assertTrue(payload["local_only"])
            self.assertFalse(payload["cloud_fallback"])
            self.assertEqual(payload["meetings"], 2)
            refused = meetings_main(f"delete {meeting_id}", root=root)
            self.assertIn("--yes", refused)
            deleted = meetings_main(f"delete {meeting_id} --yes", root=root)
            self.assertIn("Deleted meeting", deleted)
            remaining = meetings_main("list --json", root=root)
            self.assertEqual(len(json.loads(remaining)["meetings"]), 1)
            second_id = json.loads(remaining)["meetings"][0]["id"]
            meetings_main(f"delete {second_id} --yes", root=root)
            self.assertIn("No meetings saved", meetings_main("list", root=root))
            self.assertIn("Unknown meetings command", meetings_main("bogus", root=root))
            self.assertIn("Usage: meetings new", meetings_main("new no separator", root=root))
            self.assertIn("Meeting error", meetings_main("import missing-file.txt", root=root))

    def test_cli_transcribe_uses_runner_and_apply_life_passes_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "refs" / "meetings"
            audio = base / "meeting.wav"
            audio.write_bytes(b"fake")
            output = meetings_main(
                f'transcribe "{audio}" --title "Transcribed sync" --language en',
                root=root,
                config={"stt": {"engine": "off"}},
                transcribe=lambda path, cfg, language=None: {
                    "text": "Alice: We decided to launch. Alice: Action: Ship the beta by tomorrow."
                },
            )
            self.assertIn("Transcribed sync", output)
            meeting_id = output.split("Saved meeting ", 1)[1].split(" ", 1)[0]
            db = GridDB(str(base / "life.duckdb"))
            try:
                life = LifeEngine(db, {}, now_fn=lambda: datetime(2026, 12, 22, 9, 0))
                applied = meetings_main(
                    f"apply {meeting_id} life --goal --json",
                    root=root,
                    life=life,
                )
                payload = json.loads(applied)
                self.assertEqual(len(payload["commitments_created"]), 1)
                self.assertTrue(payload["goal_id"])
            finally:
                db.close()

    def test_import_json_segments_and_read_only_mcp_helpers(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "refs" / "meetings"
            payload = base / "transcript.json"
            payload.write_text(
                json.dumps(
                    {
                        "segments": [
                            {"start": 0, "speaker": "Alice", "text": "We decided to rename the product."},
                            {"start": 15, "text": "Action: Alice will notify partners by 2026-12-24."},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            created = meetings_main(f'import "{payload}" --title "Rename sync"', root=root)
            self.assertIn("Saved meeting mtg-", created)
            meeting_id = created.split("Saved meeting ", 1)[1].split(" ", 1)[0]
            # Simulate an MCP server workspace with refs/meetings.
            search = grid_mcp_server._meetings_search_text("rename", base_dir=root)
            self.assertIn(meeting_id, search)
            listing = grid_mcp_server._meetings_list_text(base_dir=root)
            self.assertIn(meeting_id, listing)
            shown = grid_mcp_server._meetings_show_text(meeting_id, base_dir=root)
            self.assertIn("Rename sync", shown)
            self.assertIn("summary", shown.lower())
            self.assertIn("No local meeting notes", grid_mcp_server._meetings_search_text("rename", base_dir=base / "nope"))
            self.assertIn("Usage", grid_mcp_server._meetings_search_text(""))
            # Read-only helper must not create a new store or index.
            self.assertFalse((base / "nope").exists())
            result = grid_mcp_server._call_tool("meetings_show", {"id": meeting_id})
            self.assertFalse(result["isError"])


if __name__ == "__main__":
    unittest.main()
