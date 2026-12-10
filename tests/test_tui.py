"""Headless tests for the Textual terminal workspace.

Textual is optional at runtime, so the whole module is skipped when it is not
installed. The tests drive the real widgets through Textual's pilot; they never
start a model, open the database or touch the network.
"""

import asyncio
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    from textual.widgets import Input

    from grid_tui import (
        ApprovalScreen,
        ConfirmScreen,
        DnaPane,
        GridPalette,
        GridTuiApp,
        LifePane,
        PromptScreen,
        ToolsPane,
    )

    HAS_TEXTUAL = True
except (ImportError, SystemExit):
    Input = None
    ApprovalScreen = ConfirmScreen = DnaPane = GridPalette = None
    GridTuiApp = LifePane = PromptScreen = ToolsPane = None
    HAS_TEXTUAL = False


class FakeBackend:
    type = "fake"
    model = "fake-model"
    base_url = "http://localhost:11434"
    last_usage = {"input": 10, "output": 20}


class FakeOrchestrator:
    def __init__(self):
        self.prompts = []
        self.started = threading.Event()
        self.release = threading.Event()

    def process(self, prompt, stream=True, step_logs=None, stream_cb=None):
        self.prompts.append(prompt)
        if stream_cb is not None:
            stream_cb("Hel")
        self.started.set()
        self.release.wait(timeout=5)
        for chunk in ("lo ", "grid"):
            if stream_cb is not None:
                stream_cb(chunk)
            time.sleep(0.02)
        if step_logs is not None:
            step_logs.append("[tool] demo_tool")
        return f"echo: {prompt}"


def log_text(widget):
    return "\n".join(getattr(line, "text", str(line)) for line in widget.lines)


def static_text(widget):
    return str(widget.render())


class FakeLife:
    def __init__(self):
        self.paused = False
        self.ticks = 0

    def is_paused(self):
        return self.paused

    def set_paused(self, paused):
        self.paused = bool(paused)
        return f"Life {'paused' if self.paused else 'resumed'}."

    def status_text(self):
        return "GRID Life - status\n  State: awake"

    def goals_text(self):
        return "No active goals."

    def diary_text(self, limit=10):
        return "GRID Life - diary\n(empty)"

    def tick(self, manual=False, work_goals=True):
        self.ticks += 1
        return {"summary": "Heartbeat complete.", "detail": "Checked messages."}


class FakeTools:
    def __init__(self):
        self.life = FakeLife()
        self.cancel_token = None
        self.policy = None
        self.registry = {
            "echo_tool": {
                "fn": lambda value: value,
                "desc": "Echo the input back",
                "input_desc": "text to echo",
            }
        }

    def safe_execute(self, name, tool_input):
        return f"{name}:{tool_input}"


class FakeToken:
    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class FakeLifeRunner:
    instances = []

    def __init__(self, *args, **kwargs):
        self.stop_event = kwargs.get("stop_event")
        self.token = FakeToken()
        self.started = threading.Event()
        FakeLifeRunner.instances.append(self)

    def run(self, focus=None):
        self.started.set()
        if self.stop_event is not None:
            self.stop_event.wait(timeout=5)


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class TerminalUiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = GridTuiApp(auto_start=False)
        self.pilot_context = self.app.run_test(size=(110, 34))
        self.pilot = await self.pilot_context.__aenter__()
        await self.pilot.pause()
        self.app.ready = True
        self.app.backend = FakeBackend()
        self.app.orchestrator = FakeOrchestrator()
        self.app.refresh_status()
        FakeLifeRunner.instances.clear()

    async def asyncTearDown(self):
        release = getattr(self.app.orchestrator, "release", None)
        if release is not None:
            release.set()
        await self.pilot_context.__aexit__(None, None, None)

    async def test_layout_and_status(self):
        self.assertIsNotNone(self.app.query_one("#chat"))
        self.assertIsNotNone(self.app.query_one("#activity"))
        self.assertIsNotNone(self.app.query_one("#composer"))
        status = str(self.app.query_one("#status").render())
        self.assertIn("fake-model", status)
        self.assertIn("30 tok", status)

    async def test_prompt_streams_and_prints_answer(self):
        composer = self.app.query_one("#composer")
        composer.focus()
        composer.value = "hello grid"
        await self.pilot.press("enter")

        live = self.app.query_one("#live")
        saw_live = False
        for _ in range(100):
            await self.pilot.pause()
            await asyncio.sleep(0.01)
            rendered = str(live.render())
            if live.styles.display != "none" and "Hel" in rendered:
                saw_live = True
                break
        self.app.orchestrator.release.set()
        for _ in range(120):
            await self.pilot.pause()
            await asyncio.sleep(0.02)
            if not self.app.busy:
                break

        self.assertFalse(self.app.busy)
        self.assertTrue(saw_live, "live stream pane never appeared")
        self.assertEqual(live.styles.display, "none")
        self.assertIn("echo: hello grid", log_text(self.app.query_one("#chat")))
        self.assertIn("demo_tool", log_text(self.app.query_one("#activity")))
        self.assertEqual(self.app.orchestrator.prompts, ["hello grid"])

    async def test_busy_prompt_is_queued(self):
        self.app.busy = True
        composer = self.app.query_one("#composer")
        composer.value = "second"
        await self.pilot.press("enter")
        self.assertEqual(self.app.queue, ["second"])

    async def test_help_and_clear_commands(self):
        composer = self.app.query_one("#composer")
        composer.value = "/help"
        await self.pilot.press("enter")
        await self.pilot.pause()
        self.assertIn("/status", log_text(self.app.query_one("#chat")))

        self.app.action_clear()
        await self.pilot.pause()
        self.assertNotIn("/status", log_text(self.app.query_one("#chat")))

    async def test_turn_is_persisted(self):
        class FakeMemory:
            def __init__(self):
                self.history = []
                self.saved = 0

            def add_turn(self, prompt, answer):
                self.history.append((prompt, answer))

            def save(self):
                self.saved += 1

        memory = FakeMemory()
        self.app.memory = memory
        self.app._after_turn("question", "answer")
        self.assertEqual(memory.history, [("question", "answer")])
        self.assertEqual(memory.saved, 1)

    async def test_model_switch_by_unique_substring(self):
        models = ["gemma4:12b-it-qat", "gemma4:e4b", "gemma4:e2b"]
        with mock.patch(
            "grid_agent.LLMBackend.fetch_models", return_value=models
        ), mock.patch(
            "grid_agent.load_config", return_value={}
        ), mock.patch(
            "grid_agent.save_config"
        ) as save_config:
            self.app.switch_model("12b")
            for _ in range(120):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if self.app.backend.model == "gemma4:12b-it-qat":
                    break
        self.assertEqual(self.app.backend.model, "gemma4:12b-it-qat")
        save_config.assert_called_once_with({"model": "gemma4:12b-it-qat"})
        self.assertIn(
            "Model changed to", log_text(self.app.query_one("#chat"))
        )

    async def test_tabs_switch(self):
        from textual.widgets import TabbedContent

        tabs = self.app.query_one("#tabs", TabbedContent)
        self.assertEqual(tabs.active, "tab-chat")
        self.app.switch_tab("life")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-life")
        self.assertEqual(self.app.current_tab(), "life")
        self.app.switch_tab("dna")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-dna")
        self.app.switch_tab("tools")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-tools")
        self.app.switch_tab("chat")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-chat")
        await self.pilot.press("ctrl+2")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-life")
        await self.pilot.press("ctrl+1")
        await self.pilot.pause()
        self.assertEqual(tabs.active, "tab-chat")

    async def test_command_palette_filters_and_switches(self):
        from textual.widgets import OptionList

        await self.pilot.press("ctrl+p")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, GridPalette)
        await self.pilot.press("d", "n", "a")
        await self.pilot.pause()
        options = self.app.screen.query_one("#palette-options", OptionList)
        self.assertGreater(options.option_count, 0)
        self.assertEqual(options.highlighted_option.id, "tab-dna")
        await self.pilot.press("enter")
        await self.pilot.pause()
        from textual.widgets import TabbedContent

        self.assertEqual(
            self.app.query_one("#tabs", TabbedContent).active, "tab-dna"
        )

    async def test_command_palette_escape_closes(self):
        await self.pilot.press("ctrl+p")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, GridPalette)
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertNotIsInstance(self.app.screen, GridPalette)

    async def test_life_start_pause_and_stop(self):
        self.app.tools = FakeTools()
        with mock.patch("grid_awake.ResidentAutopilot", FakeLifeRunner):
            self.app.start_life()
            runner = FakeLifeRunner.instances[-1]
            for _ in range(120):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if runner.started.is_set():
                    break
            self.assertTrue(runner.started.is_set())
            self.assertTrue(self.app._life_running())
            self.app.switch_tab("life")
            await self.pilot.pause()
            self.assertIn(
                "running", static_text(self.app.query_one("#life-summary"))
            )
            self.assertIn(
                "Life started", static_text(self.app.query_one("#life-feed"))
            )

            self.app.toggle_life_pause()
            await self.pilot.pause()
            self.assertTrue(self.app.tools.life.paused)
            self.assertEqual(
                self.app.query_one("#life-pause").label, "Resume"
            )

            self.app.toggle_life_pause()
            await self.pilot.pause()
            self.assertFalse(self.app.tools.life.paused)

            self.app.stop_life()
            for _ in range(150):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if not self.app._life_running():
                    break
            self.assertFalse(self.app._life_running())
            self.assertTrue(runner.token.cancelled)
            self.assertIn(
                "Life stopped", static_text(self.app.query_one("#life-feed"))
            )

    async def test_life_tick_command(self):
        from textual.widgets import TabbedContent

        self.app.tools = FakeTools()
        composer = self.app.query_one("#composer")
        composer.value = "/life"
        await self.pilot.press("enter")
        await self.pilot.pause()
        self.assertEqual(
            self.app.query_one("#tabs", TabbedContent).active, "tab-life"
        )

        composer.value = "/life tick"
        await self.pilot.press("enter")
        for _ in range(150):
            await self.pilot.pause()
            await asyncio.sleep(0.01)
            if not self.app.life_ticking and self.app.tools.life.ticks:
                break
        self.assertEqual(self.app.tools.life.ticks, 1)
        self.assertFalse(self.app.life_ticking)
        self.assertIn(
            "Heartbeat complete",
            static_text(self.app.query_one("#life-feed")),
        )

    async def test_life_blocks_chat_while_running(self):
        self.app.tools = FakeTools()
        with mock.patch("grid_awake.ResidentAutopilot", FakeLifeRunner):
            self.app.start_life()
            runner = FakeLifeRunner.instances[-1]
            for _ in range(120):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if runner.started.is_set():
                    break
            composer = self.app.query_one("#composer")
            composer.value = "hello while life runs"
            await self.pilot.press("enter")
            await self.pilot.pause()
            self.assertEqual(self.app.orchestrator.prompts, [])
            self.assertIn(
                "Life is running",
                log_text(self.app.query_one("#activity")),
            )
            self.app.stop_life()
            for _ in range(150):
                await self.pilot.pause()
                await asyncio.sleep(0.01)
                if not self.app._life_running():
                    break

    async def test_dna_room_browser(self):
        from grid_dna import DnaStore

        with tempfile.TemporaryDirectory() as tmp:
            store = DnaStore(Path(tmp) / "dna")
            room = store.create_room("Terminal DNA room")
            store.add_message(
                room["id"], "user", "chat", "hello from the DNA transcript"
            )
            self.app.dna_store = store
            self.app.dna_room_id = room["id"]
            self.app.switch_tab("dna")
            await self.pilot.pause()
            self.assertIn(
                "Terminal DNA room",
                static_text(self.app.query_one("#dna-room-title")),
            )
            self.assertIn(
                "hello from the DNA transcript",
                log_text(self.app.query_one("#dna-transcript")),
            )

    async def test_dna_reject_proposal(self):
        from grid_dna import DnaStore
        from grid_dna_skills import load_proposal, save_proposal

        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / "staging"
            staging.mkdir()
            store = DnaStore(Path(tmp) / "dna")
            room = store.create_room("Proposal room")
            proposal_id = "prop-abcdef123456"
            with mock.patch("grid_dna_skills.STAGING_DIR", staging):
                save_proposal(
                    {
                        "id": proposal_id,
                        "room_id": room["id"],
                        "status": "proposed",
                        "report": {
                            "name": "demo-skill",
                            "tests": {"ok": True},
                            "files": {},
                        },
                    }
                )
                self.app.dna_store = store
                self.app.dna_room_id = room["id"]
                self.app.dna_selected_proposal = proposal_id
                self.app.refresh_dna_rooms()
                await self.pilot.pause()
                self.app.select_dna_proposal(proposal_id)
                self.app.decide_dna("reject")
                await self.pilot.pause()
                self.assertIsInstance(self.app.screen, ConfirmScreen)
                await self.pilot.press("y")
                for _ in range(200):
                    await self.pilot.pause()
                    await asyncio.sleep(0.01)
                    if not self.app.dna_decision_busy:
                        break
                self.assertFalse(self.app.dna_decision_busy)
                self.assertEqual(load_proposal(proposal_id)["status"], "rejected")

    async def test_tools_filter_and_run(self):
        from textual.widgets import OptionList

        self.app.tools = FakeTools()
        self.app.switch_tab("tools")
        await self.pilot.pause()
        options = self.app.query_one("#tool-list", OptionList)
        self.assertEqual(options.option_count, 1)
        self.app.query_one("#tool-filter", Input).value = "echo"
        await self.pilot.pause()
        self.assertIn(
            "Echo the input back",
            log_text(self.app.query_one("#tool-detail")),
        )
        self.app.query_one(ToolsPane).run_selected()
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen)
        prompt = self.app.screen.query_one("#prompt-input", Input)
        prompt.value = "hello tool"
        await self.pilot.press("enter")
        for _ in range(150):
            await self.pilot.pause()
            await asyncio.sleep(0.01)
            if "echo_tool:hello tool" in log_text(
                self.app.query_one("#tool-detail")
            ):
                break
        self.assertIn(
            "echo_tool:hello tool",
            log_text(self.app.query_one("#tool-detail")),
        )

    async def test_approval_modal_allow(self):
        result = {}
        self.app.push_screen(
            ApprovalScreen("delete_file", "C:/tmp/x.txt", "high"),
            lambda value: result.setdefault("value", value),
        )
        await self.pilot.pause()
        await self.pilot.press("a")
        await self.pilot.pause()
        self.assertEqual(result.get("value"), "y")

    async def test_approval_modal_deny(self):
        result = {}
        self.app.push_screen(
            ApprovalScreen("format_disk", "D:", "critical"),
            lambda value: result.setdefault("value", value),
        )
        await self.pilot.pause()
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertEqual(result.get("value"), "n")


if __name__ == "__main__":
    unittest.main()
