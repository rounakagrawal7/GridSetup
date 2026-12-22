import io
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from rich.console import Console

import grid_agent


ROOT = Path(__file__).resolve().parent.parent


class CliPresentationTests(unittest.TestCase):
    def test_graphite_palette_and_matrix_removed(self):
        source = (ROOT / "grid_agent.py").read_text(encoding="utf-8")
        self.assertIn('M = "#0a84ff"', source)
        self.assertIn('C_TEXT = "#f5f5f7"', source)
        self.assertIn('C_ERROR = "#ff453a"', source)
        self.assertNotIn("#00FF00", source)
        self.assertNotIn("_matrix_rain", source)
        self.assertNotIn("_matrix_banner", source)
        self.assertNotIn("Save & Exit", source)
        self.assertNotIn("Returning to menu", source)
        self.assertIn('help="skip the startup header"', source)
        self.assertIn("def _print_turn(", source)
        self.assertIn("_PROMPT_SESSION = None", source)
        self.assertIn('style_rules = {} if _no_color() else {"prompt": f"fg:{M} bold"}', source)
        self.assertIn('if cmd == "/history":', source)
        self.assertIn("groups are available with /tools", source)
        self.assertIn('group_line = " | ".join', source)

    def test_prompt_helpers_support_arrow_prompt(self):
        self.assertEqual(
            grid_agent._plain_prompt("[bold #0a84ff]\u203a[/]"),
            "\u203a ",
        )
        self.assertEqual(grid_agent._plain_prompt("You"), "You: ")

    def _render(self, buffer, *, no_color=False):
        console = Console(
            file=buffer,
            force_terminal=True,
            color_system=None if no_color else "truecolor",
            width=100,
            no_color=no_color,
        )
        return console

    def test_banner_and_turn_render_cleanly_without_boxes(self):
        buffer = io.StringIO()
        console = self._render(buffer)
        env = dict(os.environ)
        env.pop("NO_COLOR", None)
        env["TERM"] = "xterm-256color"
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(grid_agent, "console", console):
            grid_agent._startup_banner("ollama", "qwen-test", 3)
            grid_agent._print_turn(
                "hello [world]",
                "Answer with **bold** and [brackets].\n```python\nprint(1)\n```",
                ["[tool] demo"],
            )
        raw_output = buffer.getvalue()
        output = re.sub(r"\x1b\[[0-9;]*m", "", raw_output)
        self.assertIn("GRID", output)
        self.assertIn("ollama", output)
        self.assertIn("qwen-test", output)
        self.assertIn("3 past turn(s)", output)
        self.assertIn("\u203a", output)
        self.assertIn("hello [world]", output)
        self.assertIn("Answer with bold and [brackets].", output)
        self.assertIn("print(1)", output)
        self.assertNotIn("```", output)
        self.assertIn("[tool] demo", output)
        self.assertNotIn("\u256d", output)  # no rounded panel borders
        self.assertNotIn("\u2550", output)  # no heavy/legacy panel borders
        self.assertIn("\x1b[", raw_output)

    def test_prompt_session_keeps_slash_autocomplete_with_no_color(self):
        try:
            import prompt_toolkit  # noqa: F401
        except ImportError:
            self.skipTest("prompt_toolkit is not installed")
        captured = {}

        class FakePromptSession:
            def __init__(self, **kwargs):
                captured.update(kwargs)

        with mock.patch.dict(os.environ, {"NO_COLOR": "1"}), \
                mock.patch.object(grid_agent, "_PROMPT_SESSION", None), \
                mock.patch("prompt_toolkit.PromptSession", FakePromptSession):
            session = grid_agent._get_prompt_session()
        self.assertIsInstance(session, FakePromptSession)
        self.assertTrue(captured["complete_while_typing"])
        self.assertIsNotNone(captured["style"])
        completer = captured["completer"]
        from prompt_toolkit.completion import CompleteEvent
        from prompt_toolkit.document import Document

        root = list(
            completer.get_completions(
                Document("/"), CompleteEvent(completion_requested=True)
            )
        )
        names = [item.text for item in root]
        self.assertIn("/help", names)
        self.assertIn("/model", names)
        self.assertIn("/meeting", names)
        self.assertIn("/exit", names)
        subs = list(
            completer.get_completions(
                Document("/life "), CompleteEvent(completion_requested=True)
            )
        )
        self.assertIn("goal", [item.text for item in subs])

    def test_host_connected_cli_routes_prompts_commands_and_approvals(self):
        import io
        from types import SimpleNamespace

        events_seen = {}

        class FakeHost:
            def __init__(self, url, token):
                events_seen["url"] = url
                events_seen["token"] = token
                self.commands = []
                self.prompts = []
                self.approvals = []

            def health(self):
                return {
                    "ok": True,
                    "backend": "ollama",
                    "model": "fake-model",
                    "version": "3.3.0",
                }

            def command(self, command):
                self.commands.append(command)
                return {"ok": True, "output": "model switched"}

            def run(self, prompt, thread_id, on_event):
                self.prompts.append((prompt, thread_id))
                on_event({"type": "TOOL_CALL_START", "toolCallName": "python_info"})
                on_event({"type": "TEXT_MESSAGE_CONTENT", "delta": "Hello "})
                on_event({"type": "TEXT_MESSAGE_CONTENT", "delta": "host"})
                on_event(
                    {
                        "type": "CUSTOM",
                        "name": "grid.approval_required",
                        "value": {
                            "approvalId": "apr_1",
                            "tool": "run_command",
                            "input": "echo hi",
                            "risk": "confirm",
                        },
                    }
                )

            def approve(self, approval_id, decision):
                self.approvals.append((approval_id, decision))

        buffer = io.StringIO()
        console = Console(file=buffer, no_color=True, width=100)
        fake_host = FakeHost("http://127.0.0.1:8771", "test-token")
        args = SimpleNamespace(
            connect="http://127.0.0.1:8771",
            token="test-token",
            token_file=None,
            no_banner=True,
        )
        env = dict(os.environ)
        env["NO_COLOR"] = "1"
        with mock.patch("grid_tui_host.HostClient", return_value=fake_host), \
                mock.patch.object(grid_agent, "console", console), \
                mock.patch.object(grid_agent, "read_input", side_effect=["hello", "y", "/model test", "/exit"]), \
                mock.patch.dict(os.environ, env, clear=True):
            code = grid_agent._run_host_cli(args)
        output = buffer.getvalue()
        self.assertEqual(code, 0)
        self.assertEqual(events_seen["url"], "http://127.0.0.1:8771")
        self.assertEqual(len(fake_host.prompts), 1)
        self.assertEqual(fake_host.prompts[0][0], "hello")
        self.assertEqual(fake_host.commands, ["/model test"])
        self.assertEqual(fake_host.approvals, [("apr_1", "approve")])
        self.assertIn("Hello host", output)
        self.assertIn("model switched", output)
        self.assertIn("Approval needed", output)
        self.assertIn("Disconnected from GRID host", output)

    def test_no_color_mode_is_plain_and_preserves_brackets(self):
        buffer = io.StringIO()
        console = self._render(buffer, no_color=True)
        env = dict(os.environ)
        env["NO_COLOR"] = "1"
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(grid_agent, "console", console):
            self.assertTrue(grid_agent._no_color())
            grid_agent._startup_banner("ollama", "model", 1)
            grid_agent._print_turn("question [x]", "reply [brackets]\n```python\nprint(2)\n```")
            grid_agent._print_history(
                mock.Mock(
                    history=[
                        {"content": "first question"},
                        {"content": "first reply"},
                    ]
                )
            )
        output = buffer.getvalue()
        self.assertIn("GRID v3 | ollama / model | 1 past turn(s)", output)
        self.assertIn("reply [brackets]", output)
        self.assertIn("print(2)", output)
        self.assertNotIn("```", output)
        self.assertIn("first question", output)
        self.assertIn("first reply", output)
        self.assertNotIn("\x1b[", output)


if __name__ == "__main__":
    unittest.main()
