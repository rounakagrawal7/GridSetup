"""Headless tests for the Textual terminal workspace.

Textual is optional at runtime, so the whole module is skipped when it is not
installed. The tests drive the real widgets through Textual's pilot; they never
start a model, open the database or touch the network.
"""

import asyncio
import threading
import time
import unittest
from unittest import mock

try:
    from grid_tui import ApprovalScreen, GridTuiApp

    HAS_TEXTUAL = True
except (ImportError, SystemExit):
    ApprovalScreen = None
    GridTuiApp = None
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
