"""Tool-runner mixin for GridTuiApp.

Extracted from grid_tui.py; handles the Tools tab run prompt, risk
confirmation and host/local tool execution workers.
"""

from __future__ import annotations

from textual import work

from grid_core.errors import note_swallowed
from grid_core.tui_theme import M_BLUE, M_DIM, M_ERROR, M_WARN
from grid_core.tui_widgets import ConfirmScreen, PromptScreen, ToolsPane
from grid_permissions import RISK_LABELS, classify_tool


class ToolsTuiMixin:

    def prompt_tool_run(self, name: str, input_desc: str) -> None:
        if self.busy:
            self.write_activity(f"[{M_WARN}]Finish or cancel the chat run first.[/]")
            return
        if self.life_ticking:
            self.write_activity(f"[{M_WARN}]Wait for the heartbeat to finish.[/]")
            return
        if self._life_running() or (
            self.host is not None and self.host_life.get("running")
        ):
            self.write_activity(f"[{M_WARN}]Stop Life before running tools manually.[/]")
            return
        if self.dna_decision_busy:
            self.write_activity(f"[{M_WARN}]Wait for the DNA decision to finish.[/]")
            return
        self.push_screen(
            PromptScreen(
                f"Run tool: {name}",
                input_desc or "Tool input (optional)",
            ),
            lambda value: self.run_tool(name, value or ""),
        )

    def run_tool(self, name: str, tool_input: str) -> None:
        if self.host is not None:
            risk = classify_tool(name)
            if risk != "read":
                label = RISK_LABELS.get(risk, risk)
                self.push_screen(
                    ConfirmScreen(
                        f"Run '{name}' on the host?\n\n"
                        f"Risk: {label}\n"
                        f"Input: {tool_input[:500]}",
                        danger=risk in ("dangerous", "local_write"),
                    ),
                    lambda ok: self._start_host_tool(name, tool_input)
                    if ok
                    else None,
                )
                return
        self.post_activity(
            f"[{M_BLUE}]Tool:[/] {name}  {tool_input[:160]}", reveal=True
        )
        if self.host is not None:
            self._host_tool_worker(name, tool_input, False)
        else:
            self._run_tool_worker(name, tool_input)

    def _start_host_tool(self, name: str, tool_input: str) -> None:
        self.post_activity(
            f"[{M_BLUE}]Tool:[/] {name}  {tool_input[:160]}", reveal=True
        )
        self._host_tool_worker(name, tool_input, True)

    @work(thread=True, group="host-tool-run")
    def _host_tool_worker(
        self, name: str, tool_input: str, approve: bool
    ) -> None:
        try:
            payload = self.host.run_tool(name, tool_input, approve=approve)
            result = str(payload.get("result") or "")
        except Exception as exc:
            result = f"[error] {exc}"
        try:
            self.call_from_thread(self._tool_finished, name, result)
        except RuntimeError:
            pass

    @work(thread=True, group="tool-run")
    def _run_tool_worker(self, name: str, tool_input: str) -> None:
        try:
            result = self.tools.safe_execute(name, tool_input)
        except Exception as exc:
            result = f"[error] {exc}"
        try:
            self.call_from_thread(self._tool_finished, name, result)
        except RuntimeError:
            pass

    def _tool_finished(self, name: str, result: str) -> None:
        self._tool_card(name, "", result)
        try:
            self.query_one(ToolsPane).show_result(f"{name}\n\n{result}")
        except Exception as exc:
            note_swallowed(exc)
        self.refresh_status()
