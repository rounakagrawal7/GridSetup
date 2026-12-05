import time
import unittest
from datetime import datetime

from grid_awake import (
    AutopilotRunner,
    AwakeRunner,
    CancelToken,
    DOMAIN_FALLBACKS,
    DoubleEscapeWatcher,
    LiveStepLog,
    build_local_context,
)


class FakeLife:
    def __init__(self, goal=True, persona="TinaGrid", goal_type="once"):
        self.goal = (
            {
                "id": "g-test",
                "title": "Test goal",
                "description": "Do the thing",
                "goal_type": goal_type,
            }
            if goal else None
        )
        self.persona = persona
        self.cfg = {"autopilot_interval_seconds": 5, "autopilot_checkin_cycles": 3}
        self.events = []
        self.work = []
        self.completed = []
        self.diary = []

    def identity(self):
        return {
            "name": self.persona or "GRID",
            "voice": "direct",
            "values": "local-first",
            "boundaries": "ask first",
        }

    def identity_text(self):
        social = f"Moltbook as {self.persona}" if self.persona else "not configured"
        return (
            f"GRID Life identity\n  Name: {self.identity()['name']}\n"
            f"  Social: {social}"
        )

    def focus_goal(self):
        return self.goal

    def list_goals(self, status="active"):
        return [self.goal] if self.goal else []

    def add_goal(self, title, priority=3, goal_type="once", **kwargs):
        self.goal = {
            "id": "g-test",
            "title": title,
            "description": "",
            "goal_type": goal_type,
        }
        return f"Goal added: {title}"

    def complete_goal(self, goal_id):
        self.completed.append(goal_id)
        self.goal = None
        return f"Goal completed: {goal_id}"

    def can_act(self):
        return True

    def pending_messages(self):
        return []

    def mark_delivered(self, event_id):
        return None

    def record_event(self, *args):
        self.events.append(args)
        return {"id": "e-test"}

    def record_work(self, *args):
        self.work.append(args)

    def pause_goal(self, goal_id, reason=""):
        self.paused = (goal_id, reason)
        self.goal = None

    def add_diary(self, title, body, kind="experience", goal_id=""):
        self.diary.append((title, body, kind, goal_id))
        return f"Diary entry added: {title}"


class FakeOrchestrator:
    def __init__(self, response="done", cancel=False, memory=None, backend=None):
        self.response = response
        self.cancel = cancel
        self.memory = memory
        self.backend = backend
        self.prompts = []

    def process(self, prompt, stream=True, step_logs=None, auto_detect=True):
        from grid_agent import Tools

        self.prompts.append(prompt)
        self.auto_detect = auto_detect
        if step_logs is not None:
            step_logs.append("Step 1: system_info")
        if self.cancel and Tools.cancel_token is not None:
            Tools.cancel_token.cancel()
        return self.response


class FakeConsole:
    def print(self, *args, **kwargs):
        pass


class FakeBackend:
    def __init__(self, reply="I'm here."):
        self.reply = reply
        self.calls = []

    def chat(self, messages, temperature=0.7):
        self.calls.append(messages)
        return self.reply


class AwakeTests(unittest.TestCase):
    def test_cancel_token(self):
        token = CancelToken()
        self.assertFalse(token.is_set())
        token.cancel()
        self.assertTrue(token.is_set())
        token.reset()
        self.assertFalse(token.is_set())

    def test_double_escape_sets_token(self):
        token = CancelToken()
        watcher = DoubleEscapeWatcher(token)
        watcher._on_escape()
        self.assertFalse(token.is_set())
        watcher._on_escape()
        self.assertTrue(token.is_set())

    def test_runner_uses_goal_and_records_work(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator()
        runner = AwakeRunner(life, orchestrator, FakeConsole(), {"mode": "read_only"})
        result = runner.run()
        self.assertEqual(result, "done")
        self.assertEqual(len(life.work), 1)
        self.assertIn("Test goal", life.work[0][0])
        self.assertIn("Test goal", orchestrator.prompts[0])

    def test_runner_stops_and_records_cancel(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator(response="[Cancelled by user]", cancel=True)
        runner = AwakeRunner(life, orchestrator, FakeConsole(), {"mode": "read_only"})
        result = runner.run()
        self.assertIn("Cancelled", result)
        self.assertEqual(len(life.events), 1)
        self.assertEqual(life.events[0][0], "cancelled")

    def test_runner_without_goal(self):
        life = FakeLife(goal=False)
        runner = AwakeRunner(life, FakeOrchestrator(), FakeConsole(), {"mode": "read_only"})
        result = runner.run()
        self.assertIn("No active goals", result)

    def test_awake_prompt_mentions_persona_and_skills(self):
        from grid_awake import build_awake_prompt

        prompt = build_awake_prompt(FakeLife(), "Test goal")
        self.assertIn("TinaGrid", prompt)
        self.assertIn("Moltbook as TinaGrid", prompt)
        self.assertIn("skill_search", prompt)
        self.assertIn("skill_load", prompt)
        self.assertIn("stale data", prompt)
        self.assertIn("prefer dir", prompt)
        self.assertIn("measured values", prompt)

    def test_local_context_reads_chat_and_redacts_secrets(self):
        class FakeMemory:
            history = [
                {"role": "user", "content": "my api_key=SUPERSECRET please remember"},
                {"role": "assistant", "content": "Noted."},
            ]

        class FakeBackend:
            type = "ollama"

        orchestrator = FakeOrchestrator(memory=FakeMemory(), backend=FakeBackend())
        context = build_local_context(orchestrator, FakeLife())
        self.assertIn("Recent conversation", context)
        self.assertIn("[redacted]", context)
        self.assertNotIn("SUPERSECRET", context)

    def test_local_context_is_omitted_for_cloud_by_default(self):
        class FakeMemory:
            history = [{"role": "user", "content": "private"}]

        class FakeBackend:
            type = "openrouter"

        orchestrator = FakeOrchestrator(memory=FakeMemory(), backend=FakeBackend())
        context = build_local_context(orchestrator, FakeLife())
        self.assertIn("omitted", context)

    def test_local_context_includes_profile_tools_social_and_dna(self):
        import json
        import tempfile
        from pathlib import Path

        class Recaller:
            def profile_facts(self):
                return "Name: Rounak"

        class Tools:
            registry = {
                "web_search": {"desc": "Search the web"},
                "db_query": {"desc": "Run SQL"},
            }

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "social_history.json").write_text(
                json.dumps([
                    {
                        "timestamp": "2026-12-05T01:00:00",
                        "action": "comment",
                        "details": "Replied to a post",
                    }
                ]),
                encoding="utf-8",
            )
            room = base / "refs" / "dna" / "rooms" / "dna-test"
            room.mkdir(parents=True)
            (room / "room.json").write_text(
                json.dumps({
                    "id": "dna-test",
                    "title": "GRID x OpenCode",
                    "status": "adopted",
                    "generation": 2,
                    "message_count": 3,
                }),
                encoding="utf-8",
            )
            (room / "messages.jsonl").write_text(
                json.dumps({
                    "sender": "grid",
                    "content": "Verification passed.",
                }) + "\n",
                encoding="utf-8",
            )
            orchestrator = FakeOrchestrator()
            orchestrator.recaller = Recaller()
            life = FakeLife()
            life.persona = "TinaGrid"
            context = build_local_context(
                orchestrator, life, tools=Tools, base_dir=base
            )
        self.assertIn("Rounak", context)
        self.assertIn("web_search", context)
        self.assertIn("Social (Moltbook as TinaGrid)", context)
        self.assertIn("DNA room 'GRID x OpenCode'", context)
        self.assertLessEqual(len(context), 9000)

    def test_autopilot_completes_one_shot_goal_and_stays_awake(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator(response="done\nGOAL_STATUS: DONE")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        # The idle prompt would block on stdin; cancel after the completion.
        runner._idle = lambda: (runner.token.cancel(), "")[1]
        result = runner.run()
        self.assertIn("Autopilot stopped", result)
        self.assertEqual(life.completed, ["g-test"])
        self.assertEqual(len(life.work), 1)
        self.assertEqual(len(life.diary), 1)
        self.assertIn("Test goal", life.diary[0][0])

    def test_autopilot_stops_on_cancel(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator(response="[Cancelled by user]", cancel=True)
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        result = runner.run()
        self.assertIn("Autopilot stopped", result)
        self.assertIn("cancelled", [event[0] for event in life.events])

    def test_autopilot_disables_auto_detect(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator(response="Here is the brief.")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        runner.token = CancelToken()
        runner._work_once(life.goal)
        self.assertFalse(orchestrator.auto_detect)

    def test_startup_falls_back_after_two_misses(self):
        life = FakeLife(goal=False)
        orchestrator = FakeOrchestrator()
        orchestrator.backend = FakeBackend("REST")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        self.assertFalse(runner._self_direct())
        self.assertIsNone(life.goal)
        self.assertTrue(runner._self_direct())
        self.assertIsNotNone(life.goal)
        self.assertIn(life.goal["title"], DOMAIN_FALLBACKS.values())

    def test_unsupported_action_claim_is_detected(self):
        runner = AutopilotRunner(
            FakeLife(), FakeOrchestrator(), FakeConsole(), {"mode": "read_only"}
        )
        runner.last_tools = set()
        self.assertTrue(
            runner._has_unsupported_claim("I have updated my core logic.")
        )
        runner.last_tools = {"memory_add"}
        self.assertFalse(
            runner._has_unsupported_claim("I saved the profile to memory.")
        )

    def test_idle_self_directs_without_prompt(self):
        life = FakeLife(goal=False)
        orchestrator = FakeOrchestrator()
        orchestrator.backend = FakeBackend("GOAL: Tidy my notes")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )

        def fail_prompt(*args, **kwargs):
            raise AssertionError("autopilot must not prompt when idle")

        runner._ask_user = fail_prompt
        runner._idle()
        self.assertIsNotNone(life.goal)
        self.assertEqual(life.goal["title"], "Tidy my notes")

    def test_live_step_log_prints_running_tool(self):
        class Capture:
            def __init__(self):
                self.lines = []

            def print(self, *args, **kwargs):
                self.lines.append(" ".join(str(arg) for arg in args))

        console = Capture()
        steps = LiveStepLog(console)
        steps.append("[bold]Tool:[/] web_search  [dim]Input: weather[/]")
        self.assertEqual(len(steps), 1)
        self.assertTrue(
            any("Running tool: web_search" in line for line in console.lines)
        )

    def test_goal_status_marker_is_parsed_and_removed(self):
        runner = AutopilotRunner(
            FakeLife(), FakeOrchestrator(), FakeConsole(), {"mode": "read_only"}
        )
        text, status = runner._extract_goal_status(
            "Here is the brief.\nGOAL_STATUS: DONE"
        )
        self.assertEqual(text, "Here is the brief.")
        self.assertEqual(status, "done")
        text, status = runner._extract_goal_status(
            "Still checking.\nGOAL_STATUS: CONTINUE"
        )
        self.assertEqual(text, "Still checking.")
        self.assertEqual(status, "continue")
        text, status = runner._extract_goal_status("No marker here.")
        self.assertEqual(text, "No marker here.")
        self.assertEqual(status, "")

    def test_ask_user_keeps_goal_active_and_uses_answer(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator(
            response="Working.\nASK_USER: Which folder contains the reports?"
        )
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        runner.token = CancelToken()
        asked = []
        runner._ask_user = lambda q, title="": asked.append(q) or "Documents"
        runner._work_once(life.goal)
        self.assertEqual(runner.last_goal_status, "continue")
        self.assertTrue(runner.last_asked)
        self.assertEqual(runner.followups, ["Documents"])
        self.assertIn("Which folder", asked[0])

    def test_optional_question_phrasings_match(self):
        from grid_awake import OPTIONAL_QUESTION_RE

        for question in (
            "Is there anything else you would like me to check or do for you?",
            "Is there anything specific you would like me to focus on?",
            "Would you like me to go deeper?",
            "Do you want me to continue?",
        ):
            self.assertIsNotNone(
                OPTIONAL_QUESTION_RE.search(question), question
            )

    def test_optional_question_is_not_asked(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator(
            response=(
                "Review done.\n"
                "ASK_USER: Is there anything else you would like me to check?"
            )
        )
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        runner.token = CancelToken()

        def fail_prompt(*args, **kwargs):
            raise AssertionError("optional question must not prompt")

        runner._ask_user = fail_prompt
        runner._work_once(life.goal)
        self.assertEqual(runner.last_goal_status, "continue")
        self.assertFalse(runner.last_asked)
        self.assertTrue(any("optional" in d.lower() for d in runner.directives))

    def test_schema_question_is_not_asked(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator(
            response="ASK_USER: Can you provide the schema for tool_logs?"
        )
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        runner.token = CancelToken()
        runner._ask_user = lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("schema question must not prompt")
        )
        runner._work_once(life.goal)
        self.assertEqual(runner.last_goal_status, "continue")
        self.assertFalse(runner.last_asked)
        self.assertTrue(any("DESCRIBE" in d for d in runner.directives))

    def test_permission_question_is_asked(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator(
            response="ASK_USER: Can I delete the temporary files?"
        )
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        runner.token = CancelToken()
        asked = []
        runner._ask_user = lambda q, title="": asked.append(q) or "yes"
        runner._work_once(life.goal)
        self.assertTrue(runner.last_asked)
        self.assertEqual(asked, ["Can I delete the temporary files?"])

    def test_missing_status_does_not_complete(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator(response="A vague answer.")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        runner._wait = lambda seconds: None
        runner._idle = lambda: (runner.token.cancel(), "")[1]
        runner.run()
        self.assertEqual(life.completed, [])
        self.assertEqual(life.paused[0], "g-test")

    def test_tool_error_marker_is_detected(self):
        runner = AutopilotRunner(
            FakeLife(), FakeOrchestrator(), FakeConsole(), {"mode": "read_only"}
        )
        self.assertTrue(
            runner._has_tool_error(["[red]Tool error:[/] social: Error (401)"])
        )
        self.assertFalse(runner._has_tool_error(["Tool: weather Input: Kathmandu"]))

    def test_tool_error_state_tracks_recovery(self):
        runner = AutopilotRunner(
            FakeLife(), FakeOrchestrator(), FakeConsole(), {"mode": "read_only"}
        )
        self.assertEqual(runner._tool_error_state([]), (False, False))
        self.assertEqual(
            runner._tool_error_state(
                ["[red]Tool error:[/] db_query: Error: read-only"]
            ),
            (True, False),
        )
        self.assertEqual(
            runner._tool_error_state(
                [
                    "Step 1: db_query Input: INSERT INTO life_identity",
                    "[red]Tool error:[/] db_query: Error: read-only",
                    "Step 2: memory_add Input: likes weather",
                ]
            ),
            (True, True),
        )
        self.assertEqual(
            runner._tool_error_state(
                [
                    "Step 1: db_query",
                    "Tool error: db_query: failed",
                    "Step 2: memory_add",
                    "Tool error: memory_add: failed",
                ]
            ),
            (True, False),
        )

    def test_recovered_tool_error_completes_goal(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator()

        def process(prompt, stream=True, step_logs=None, auto_detect=True):
            if step_logs is not None:
                step_logs.append(
                    "Step 1: db_query Input: INSERT INTO life_identity"
                )
                step_logs.append(
                    "[red]Tool error:[/] db_query: Error: Only read-only "
                    "queries allowed"
                )
                step_logs.append(
                    "Step 2: write_file Input: refs/life/user_preferences.json"
                )
            return "Structured preferences saved.\nGOAL_STATUS: DONE"

        orchestrator.process = process
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        runner._wait = lambda seconds: None
        runner._idle = lambda: (runner.token.cancel(), "")[1]
        runner.run()
        self.assertEqual(life.completed, ["g-test"])

    def test_relationship_goal_is_allowed_once_per_day(self):
        life = FakeLife(goal=False)
        life.cfg["max_relationship_goals_per_day"] = 1
        orchestrator = FakeOrchestrator()
        orchestrator.backend = FakeBackend("GOAL: Audit relationship tone")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        self.assertTrue(runner._relationship_allowed())
        life.goal = {
            "id": "g-rel",
            "title": "Audit relationship tone",
            "description": "",
            "goal_type": "once",
            "created_at": datetime.now(),
        }
        self.assertFalse(runner._relationship_allowed())

    def test_relationship_goals_can_be_disabled(self):
        life = FakeLife(goal=False)
        life.cfg["allow_relationship_goals"] = False
        runner = AutopilotRunner(
            life, FakeOrchestrator(), FakeConsole(), {"mode": "read_only"}
        )
        self.assertFalse(runner._relationship_allowed())

    def test_relationship_goal_chooser_falls_back_when_cap_reached(self):
        life = FakeLife(goal=False)
        life.cfg["max_relationship_goals_per_day"] = 1
        life.goal = {
            "id": "g-rel",
            "title": "Audit relationship tone",
            "description": "",
            "goal_type": "once",
            "created_at": datetime.now(),
        }
        orchestrator = FakeOrchestrator()
        orchestrator.backend = FakeBackend("GOAL: Audit relationship tone")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        self.assertTrue(runner._propose_goal())
        self.assertNotIn("relationship", life.goal["title"].lower())
        self.assertIn(life.goal["title"], DOMAIN_FALLBACKS.values())

    def test_goal_chooser_avoids_recent_titles(self):
        life = FakeLife(goal=False)
        orchestrator = FakeOrchestrator()
        orchestrator.backend = FakeBackend("GOAL: Review notes")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        runner.recent_goals = ["Review notes"]
        self.assertTrue(runner._propose_goal())
        self.assertNotEqual(life.goal["title"], "Review notes")
        self.assertIn(life.goal["title"], DOMAIN_FALLBACKS.values())

    def test_raw_tool_output_and_prompt_leak_are_rejected(self):
        runner = AutopilotRunner(
            FakeLife(), FakeOrchestrator(), FakeConsole(), {"mode": "read_only"}
        )
        self.assertTrue(runner._result_is_weak("Search results:\n1. MCP Market"))
        self.assertTrue(runner._result_is_weak("   "))
        self.assertTrue(runner._result_is_weak("TOOL_CALL: web_search\nINPUT: agenda"))
        self.assertTrue(
            runner._result_is_weak(
                "The weather service keeps returning an error and the data feed is down."
            )
        )
        self.assertTrue(runner._result_is_weak("I couldn't get the forecast."))
        self.assertTrue(
            runner._result_is_weak("I do not have access to that manifest.")
        )
        self.assertFalse(runner._result_is_weak("Here is your brief: agenda reviewed."))
        self.assertTrue(runner._has_prompt_leak([
            "Tool: web_search Input: and load procedural skills with "
            "skill_search and skill_load"
        ]))
        self.assertFalse(runner._has_prompt_leak(["Tool: web_search Input: weather Kathmandu"]))

    def test_autopilot_writes_to_recording_console(self):
        from rich.console import Console

        life = FakeLife()
        recording = Console(record=True, width=100)
        runner = AutopilotRunner(
            life, FakeOrchestrator(response="done\nGOAL_STATUS: DONE"), recording, {"mode": "read_only"}
        )
        runner._idle = lambda: (runner.token.cancel(), "")[1]
        runner.run()
        text = recording.export_text(clear=False)
        self.assertIn("GRID autopilot", text)
        self.assertIn("Goal complete", text)

    def test_weak_result_pauses_goal_after_three_attempts(self):
        life = FakeLife()
        orchestrator = FakeOrchestrator(response="Search results:\n1. MCP Market")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        runner._wait = lambda seconds: None
        runner._idle = lambda: (runner.token.cancel(), "")[1]
        runner.run()
        self.assertEqual(life.completed, [])
        self.assertEqual(len(life.work), 3)
        self.assertEqual(life.paused[0], "g-test")
        self.assertIn("incomplete", life.paused[1].lower())
        self.assertEqual(len(life.diary), 1)

    def test_idle_chat_does_not_call_tools(self):
        life = FakeLife(goal=False)
        orchestrator = FakeOrchestrator()
        orchestrator.backend = FakeBackend("I'm well, and thinking about the iLog.")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        reply = runner._chat_reply("how are you")
        self.assertIn("well", reply)
        self.assertEqual(runner._extract_goal(reply), "")
        self.assertEqual(len(orchestrator.prompts), 0)

    def test_idle_chat_can_propose_a_goal(self):
        life = FakeLife(goal=False)
        orchestrator = FakeOrchestrator()
        orchestrator.backend = FakeBackend("On it.\nGOAL: Review the iLog")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        reply = runner._chat_reply("please review the iLog")
        self.assertEqual(runner._extract_goal(reply), "Review the iLog")

    def test_self_direction_adds_one_goal(self):
        life = FakeLife(goal=False)
        orchestrator = FakeOrchestrator()
        orchestrator.backend = FakeBackend("GOAL: Tidy my notes")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        self.assertTrue(runner._propose_goal())
        self.assertEqual(life.goal["title"], "Tidy my notes")

    def test_self_direction_phrases(self):
        runner = AutopilotRunner(
            FakeLife(), FakeOrchestrator(), FakeConsole(), {"mode": "read_only"}
        )
        self.assertTrue(runner._wants_self_direction("pick your next goal"))
        self.assertTrue(runner._wants_self_direction("pick your goal yourself"))
        self.assertTrue(runner._wants_self_direction("you choose"))
        self.assertFalse(runner._wants_self_direction("have you selected any goals?"))
        self.assertFalse(runner._wants_self_direction("which goal did you pick?"))

    def test_self_direction_falls_back_when_model_misses_format(self):
        life = FakeLife(goal=False)
        orchestrator = FakeOrchestrator()
        orchestrator.backend = FakeBackend("I might organize my notes.")
        runner = AutopilotRunner(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        self.assertTrue(runner._propose_goal(fallback=True))
        self.assertIn(life.goal["title"], DOMAIN_FALLBACKS.values())

    def test_budget_rest_is_not_an_exit(self):
        life = FakeLife()
        life.can_act = lambda: False
        runner = AutopilotRunner(
            life, FakeOrchestrator(), FakeConsole(), {"mode": "read_only"}
        )
        runner.token = CancelToken()
        waited = []
        runner._wait = lambda seconds: waited.append(seconds)
        self.assertTrue(runner._rest_if_needed())
        self.assertFalse(runner.token.is_set())
        self.assertEqual(waited, [300])

    def test_resident_never_blocks_on_input(self):
        from grid_awake import ResidentAutopilot

        runner = ResidentAutopilot(
            FakeLife(), FakeOrchestrator(), FakeConsole(), {"mode": "read_only"}
        )
        runner.token = CancelToken()
        self.assertEqual(runner._ask_user("anything?"), "")
        self.assertFalse(runner.token.is_set())
        self.assertEqual(runner._approve("run_command", "dir", "dangerous"), "n")

    def test_resident_leaves_messages_for_the_human(self):
        from grid_awake import ResidentAutopilot

        life = FakeLife()
        marked = []
        life.pending_messages = lambda: [
            {"id": "m-1", "summary": "Commitment due", "detail": "Do the thing"}
        ]
        life.mark_delivered = lambda event_id: marked.append(event_id)
        runner = ResidentAutopilot(
            life, FakeOrchestrator(), FakeConsole(), {"mode": "read_only"}
        )
        runner._deliver_pending()
        self.assertEqual(marked, [])
        self.assertIn("m-1", runner._seen_messages)

    def test_resident_startup_grace_delays_self_direction(self):
        from grid_awake import ResidentAutopilot

        life = FakeLife(goal=False)
        orchestrator = FakeOrchestrator()
        runner = ResidentAutopilot(
            life, orchestrator, FakeConsole(), {"mode": "read_only"}
        )
        runner.startup_grace_until = time.time() + 60
        waited = []
        runner._wait = lambda seconds: waited.append(seconds)
        runner._idle()
        self.assertTrue(waited)
        self.assertEqual(orchestrator.prompts, [])
        self.assertEqual(runner.startup_grace_until, 0.0)

    def test_runner_uses_the_live_tools_class(self):
        class LiveTools:
            cancel_token = None
            policy = None

        runner = AutopilotRunner(
            FakeLife(),
            FakeOrchestrator(),
            FakeConsole(),
            {"mode": "read_only"},
            tools=LiveTools,
        )
        self.assertIs(runner._tools(), LiveTools)
        runner._start()
        self.assertIs(LiveTools.cancel_token, runner.token)
        self.assertIs(LiveTools.policy, runner.policy)
        runner._stop()
        self.assertIsNone(LiveTools.cancel_token)
        self.assertIsNone(LiveTools.policy)


if __name__ == "__main__":
    unittest.main()
