import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from grid_core.scheduler import (
    ScheduleError,
    ScheduleStore,
    parse_when,
    schedule_slash_command,
)

NOW = datetime(2026, 12, 17, 10, 0, 0)  # Thursday


class ParseWhenTests(unittest.TestCase):
    def test_relative_once(self):
        parsed = parse_when("in 10m", now=NOW)
        self.assertEqual(parsed["kind"], "once")
        self.assertEqual(parsed["next_run"], NOW.timestamp() + 600)

    def test_daily_next_occurrence(self):
        morning = parse_when("daily 09:00", now=NOW)
        self.assertEqual(morning["kind"], "daily")
        self.assertEqual(
            datetime.fromtimestamp(morning["next_run"]),
            datetime(2026, 12, 18, 9, 0, 0),
        )
        evening = parse_when("every day at 6:30pm", now=NOW)
        self.assertEqual(evening["kind"], "daily")
        self.assertEqual(evening["time"], "18:30")
        self.assertEqual(
            datetime.fromtimestamp(evening["next_run"]),
            datetime(2026, 12, 17, 18, 30, 0),
        )

    def test_weekly_next_occurrence(self):
        parsed = parse_when("weekly monday 09:00", now=NOW)
        self.assertEqual(parsed["kind"], "weekly")
        self.assertEqual(parsed["weekday"], 0)
        self.assertEqual(
            datetime.fromtimestamp(parsed["next_run"]),
            datetime(2026, 12, 21, 9, 0, 0),
        )
        alias = parse_when("every fri at 17:00", now=NOW)
        self.assertEqual(alias["kind"], "weekly")
        self.assertEqual(alias["weekday"], 4)

    def test_interval(self):
        parsed = parse_when("every 2h", now=NOW)
        self.assertEqual(parsed["kind"], "interval")
        self.assertEqual(parsed["every_seconds"], 7200)
        self.assertEqual(parsed["next_run"], NOW.timestamp() + 7200)
        self.assertEqual(parse_when("every 30m", now=NOW)["every_seconds"], 1800)

    def test_absolute_and_tomorrow(self):
        parsed = parse_when("2026-12-20 08:15", now=NOW)
        self.assertEqual(parsed["kind"], "once")
        self.assertEqual(
            datetime.fromtimestamp(parsed["next_run"]),
            datetime(2026, 12, 20, 8, 15, 0),
        )
        tomorrow = parse_when("tomorrow 07:45", now=NOW)
        self.assertEqual(
            datetime.fromtimestamp(tomorrow["next_run"]),
            datetime(2026, 12, 18, 7, 45, 0),
        )

    def test_invalid_phrases(self):
        for phrase in ("", "soon", "daily 25:00", "2020-01-01 09:00", "in 0m", "weekly funday 09:00"):
            with self.assertRaises(ScheduleError, msg=phrase):
                parse_when(phrase, now=NOW)


class ScheduleStoreTests(unittest.TestCase):
    def test_add_persists_and_reloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "schedules.json"
            store = ScheduleStore(path, now=lambda: NOW.timestamp())
            job = store.add("Morning brief", "daily 09:00", channel="telegram")
            self.assertTrue(job["id"].startswith("sch_"))
            self.assertTrue(path.is_file())
            reloaded = ScheduleStore(path, now=lambda: NOW.timestamp())
            rows = reloaded.list()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["prompt"], "Morning brief")
            self.assertEqual(rows[0]["channel"], "telegram")
            self.assertEqual(rows[0]["label"], "daily at 09:00")

    def test_execute_once_marks_complete_and_records_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            seen = []
            store = ScheduleStore(
                Path(tmp) / "schedules.json",
                runner=lambda job: seen.append(job) or f"echo: {job['prompt']}",
                now=lambda: NOW.timestamp(),
            )
            job = store.add("Check weather", "in 10m", channel="local")
            self.assertEqual(store.due_ids(NOW.timestamp()), [])
            self.assertEqual(store.due_ids(NOW.timestamp() + 601), [job["id"]])
            ran = store.execute(job["id"], now_ts=NOW.timestamp() + 601)
            self.assertEqual(seen[0]["prompt"], "Check weather")
            self.assertEqual(ran["last_result"], "echo: Check weather")
            self.assertEqual(ran["runs"], 1)
            self.assertTrue(ran["completed"])
            self.assertFalse(ran["enabled"])
            self.assertEqual(store.due_ids(NOW.timestamp() + 999999), [])

    def test_recurring_job_reschedules_and_records_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = {"n": 0}

            def runner(job):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise RuntimeError("model offline")
                return "ok now"

            store = ScheduleStore(
                Path(tmp) / "schedules.json",
                runner=runner,
                now=lambda: NOW.timestamp(),
            )
            job = store.add("Daily brief", "daily 09:00")
            due_at = datetime(2026, 12, 18, 9, 0, 0).timestamp()
            failed = store.execute(job["id"], now_ts=due_at)
            self.assertEqual(failed["last_error"], "model offline")
            self.assertFalse(failed["completed"])
            self.assertTrue(failed["enabled"])
            self.assertEqual(
                datetime.fromtimestamp(failed["next_run"]),
                datetime(2026, 12, 19, 9, 0, 0),
            )
            recovered = store.execute(job["id"], now_ts=failed["next_run"])
            self.assertEqual(recovered["last_error"], "")
            self.assertEqual(recovered["last_result"], "ok now")
            self.assertEqual(recovered["runs"], 2)

    def test_pause_resume_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ScheduleStore(
                Path(tmp) / "schedules.json", now=lambda: NOW.timestamp()
            )
            job = store.add("Ping", "every 1h")
            self.assertEqual(store.update(job["id"], "pause")["enabled"], False)
            self.assertEqual(store.due_ids(NOW.timestamp() + 7200), [])
            resumed = store.update(job["id"], "resume")
            self.assertTrue(resumed["enabled"])
            self.assertEqual(store.list()[0]["enabled"], True)
            one_shot = store.add("Once", "in 10m")
            store.update(one_shot["id"], "pause")
            resumed_once = store.update(one_shot["id"], "resume")
            self.assertTrue(resumed_once["enabled"])
            self.assertFalse(resumed_once["completed"])
            self.assertGreater(resumed_once["next_run"], NOW.timestamp())
            self.assertTrue(store.remove(job["id"]))
            self.assertFalse(store.remove(job["id"]))
            with self.assertRaises(ScheduleError):
                store.update(job["id"], "pause")

    def test_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ScheduleStore(
                Path(tmp) / "schedules.json", now=lambda: NOW.timestamp()
            )
            with self.assertRaises(ScheduleError):
                store.add("", "in 10m")
            with self.assertRaises(ScheduleError):
                store.add("p" * 5000, "in 10m")
            with self.assertRaises(ScheduleError):
                store.add("x", "not a time")
            with self.assertRaises(ScheduleError):
                store.add("x", "in 10m", channel="bad channel!")

    def test_slash_command_surface(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ScheduleStore(
                Path(tmp) / "schedules.json", now=lambda: NOW.timestamp()
            )
            self.assertIn("No scheduled prompts", schedule_slash_command(store, "list"))
            added = schedule_slash_command(
                store, "add in 10m | Check the weather", channel="telegram", sender="42"
            )
            self.assertIn("Scheduled sch_", added)
            self.assertIn("via telegram", added)
            listed = schedule_slash_command(store, "list")
            self.assertIn("Check the weather", listed)
            job_id = store.list()[0]["id"]
            self.assertIn("paused", schedule_slash_command(store, f"pause {job_id}"))
            self.assertIn("resumed", schedule_slash_command(store, f"resume {job_id}"))
            self.assertIn("Removed", schedule_slash_command(store, f"remove {job_id}"))
            self.assertIn("not found", schedule_slash_command(store, "remove missing"))
            self.assertIn("Usage", schedule_slash_command(store, "add no pipe"))
            self.assertIn("not enabled", schedule_slash_command(None, "list"))


if __name__ == "__main__":
    unittest.main()
