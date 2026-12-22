"""Life/autopilot mixin for GridTuiApp.

Extracted from grid_tui.py; owns the Life tab, heartbeat ticks, pause/resume
and the host-mode Life polling helpers.
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Optional

from textual import work

from grid_core.errors import note_swallowed
from grid_core.tui_theme import (
    M,
    M_BRIGHT,
    M_DIM,
    M_MUTED,
    M_BG,
    M_PANEL,
    M_SURFACE,
    M_BORDER,
    M_TEXT,
    M_ERROR,
    M_WARN,
    M_BLUE,
    M_PURPLE,
    M_CYAN,
    STATUS_COLORS,
    _status_color,
    _plain_markup,
)
from grid_core.tui_widgets import LifePane, PromptScreen, TuiLifeConsole


class LifeTuiMixin:

    def _life_running(self) -> bool:
        return bool(self.life_thread is not None and self.life_thread.is_alive())

    def _restore_chat_tools(self) -> None:
        if self.tools is not None:
            self.tools.cancel_token = self.chat_cancel_token
            self.tools.policy = self.chat_policy

    def post_life(self, text: str) -> None:
        text = str(text or "").strip()
        if not text:
            return
        try:
            self.call_from_thread(self._post_life_ui, text)
        except RuntimeError:
            self._post_life_ui(text)

    def _post_life_ui(self, text: str) -> None:
        self.life_events.append(text)
        try:
            self.query_one(LifePane).add_event(text)
        except Exception as exc:
            note_swallowed(exc)

    def refresh_life_view(self) -> None:
        if self.host is not None:
            self._host_refresh_life()
            return
        try:
            pane = self.query_one(LifePane)
        except Exception:
            return
        if not self.ready or not self.tools or not self.tools.life:
            pane.set_summary("Life needs DuckDB and a local GRID runtime.")
            pane.set_running(False, False)
            return
        life = self.tools.life
        running = self._life_running()
        try:
            paused = bool(life.is_paused())
        except Exception:
            paused = False
        stopping = bool(running and self.life_stopping)
        state = "stopping" if stopping else (
            "paused" if paused else ("running" if running else "idle")
        )
        summary = f"State: {state}"
        if self.life_started_at and running:
            summary += f" · started {self.life_started_at}"
        summary += " · normal tools run; destructive actions are blocked in Life."
        pane.set_summary(summary)
        pane.set_running(running, paused, stopping)

        sections = {
            "status": life.status_text(),
            "goals": life.goals_text(),
            "diary": life.diary_text(5),
        }
        for name, text in sections.items():
            if self._life_cache.get(name) != text:
                self._life_cache[name] = text
                pane.set_section(name, text)
        self.refresh_status()

    @work(thread=True, group="host-life")
    def _host_refresh_life(self) -> None:
        if self.host_life_polling:
            return
        self.host_life_polling = True
        try:
            payload = self.host.life_status()
        except Exception as exc:
            payload = {"ok": False, "error": str(exc)}
        finally:
            self.host_life_polling = False
        try:
            self.call_from_thread(self._host_life_ready, payload)
        except RuntimeError:
            pass

    def _host_life_ready(self, payload: dict) -> None:
        try:
            pane = self.query_one(LifePane)
        except Exception:
            return
        if not payload.get("ok"):
            pane.set_summary(
                f"Host Life unavailable: {payload.get('error') or 'unknown error'}"
            )
            pane.set_running(False, False, allow_tick=False)
            return
        self.host_life = payload
        self.host_life_paused = bool(payload.get("paused"))
        running = bool(payload.get("running"))
        state = str(payload.get("status") or "idle")
        goal = str(payload.get("goal") or "").strip()
        summary = f"State: {state}"
        if goal:
            summary += f" · goal: {goal[:80]}"
        if payload.get("started_at") and running:
            summary += f" · started {payload['started_at']}"
        error = str(payload.get("error") or "").strip()
        if error:
            summary += f" · error: {error[:100]}"
        pane.set_summary(summary)
        pane.set_running(
            running, self.host_life_paused, state == "stopping", allow_tick=False
        )

        events = [str(item) for item in (payload.get("events") or [])]
        if events != self.host_life_events_cache:
            self.host_life_events_cache = events
            pane.set_events(events)
        sections = {
            "status": str(payload.get("status_text") or ""),
            "goals": str(payload.get("goals_text") or ""),
            "diary": str(payload.get("diary_text") or ""),
        }
        for name, text in sections.items():
            if self._life_cache.get(name) != text:
                self._life_cache[name] = text
                pane.set_section(name, text)
        self.refresh_status()

    def _host_life_action(self, action: str) -> None:
        self._host_life_action_worker(action)

    @work(thread=True, group="host-life-action")
    def _host_life_action_worker(self, action: str) -> None:
        try:
            payload = self.host.life_action(action)
            message = str(payload.get("message") or f"Life {action} requested.")
        except Exception as exc:
            message = f"[life error] {exc}"
        try:
            self.call_from_thread(self._host_life_action_done, message)
        except RuntimeError:
            pass

    def _host_life_action_done(self, message: str) -> None:
        self.post_life(message)
        self._host_refresh_life()

    def start_life(self) -> None:
        if self.host is not None:
            self._host_life_action("start")
            return
        if not self.ready or not self.tools or not self.tools.life:
            self.write_activity(f"[{M_WARN}]Life needs DuckDB and a local runtime.[/]")
            return
        if self.busy:
            self.write_activity(f"[{M_WARN}]Finish or cancel the chat run first.[/]")
            return
        if self.life_ticking:
            self.write_activity(f"[{M_WARN}]Wait for the heartbeat to finish.[/]")
            return
        if self.dna_decision_busy:
            self.write_activity(f"[{M_WARN}]Wait for the DNA decision to finish.[/]")
            return
        if self.api_server is not None:
            self.write_activity(
                f"[{M_WARN}]Stop the API server before starting Life here.[/]"
            )
            return
        if self._life_running():
            self.write_activity(f"[{M_DIM}]Life is already running.[/]")
            return
        try:
            from grid_agent import load_config
            from grid_awake import ResidentAutopilot, life_permissions

            self.life_events.clear()
            self.query_one(LifePane).clear_events()
            self.life_stop_event = threading.Event()
            permissions = life_permissions(
                (load_config().get("permissions") or {})
            )
            runner = ResidentAutopilot(
                self.tools.life,
                self.orchestrator,
                TuiLifeConsole(self),
                permissions=permissions,
                stop_event=self.life_stop_event,
                tools=self.tools,
                interval=20,
                idle_interval=60,
                quiet_hours=False,
                startup_grace=0,
                checkin_cycles=0,
                deliver_messages=True,
                farewell="Life stopped.",
                input_hint="Use the Life tab to stop.",
            )
            self.life_runner = runner
            self.life_started_at = datetime.now().strftime("%H:%M")
            self.life_stopping = False

            def _run() -> None:
                error = ""
                try:
                    runner.run(None)
                except Exception as exc:
                    error = str(exc)
                finally:
                    self.life_runner = None
                    self.life_thread = None
                    self.life_stop_event = None
                    self.life_stopping = False
                    self._restore_chat_tools()
                    try:
                        self.call_from_thread(self._life_stopped, error)
                    except RuntimeError:
                        pass

            thread = threading.Thread(
                target=_run,
                name="grid-tui-life",
                daemon=True,
            )
            self.life_thread = thread
            self.post_life("Life started. Normal work runs without prompts.")
            thread.start()
        except Exception as exc:
            self.post_life(f"[life error] {exc}")
            self.life_thread = None
            self.life_runner = None
            self._restore_chat_tools()
        self.refresh_life_view()

    def _life_stopped(self, error: str) -> None:
        if error:
            self.post_life(f"[life error] {error}")
        self.post_life("Life stopped. Chat is available again.")
        self.refresh_life_view()

    def stop_life(self) -> None:
        if self.host is not None:
            self._host_life_action("stop")
            return
        if not self._life_running():
            self.write_activity(f"[{M_DIM}]Life is not running.[/]")
            return
        self.life_stopping = True
        if self.life_stop_event is not None:
            self.life_stop_event.set()
        token = getattr(self.life_runner, "token", None)
        if token is not None:
            try:
                token.cancel()
            except Exception as exc:
                note_swallowed(exc)
        self.post_life("Stop requested; waiting for the current step to finish.")
        self.refresh_life_view()

    def toggle_life_pause(self) -> None:
        if self.host is not None:
            action = "resume" if self.host_life_paused else "pause"
            self._host_life_action(action)
            return
        if not self.tools or not self.tools.life:
            self.write_activity(f"[{M_WARN}]Life is unavailable.[/]")
            return
        try:
            paused = self.tools.life.is_paused()
            message = self.tools.life.set_paused(not paused)
            self.post_life(message)
        except Exception as exc:
            self.post_life(f"[life error] {exc}")
        self.refresh_life_view()

    def prompt_life_item(self, kind: str, action: str) -> None:
        if not self.ready:
            self.write_activity(f"[{M_WARN}]GRID is still starting.[/]")
            return
        if self._life_running() or (
            self.host is not None and self.host_life.get("running")
        ):
            self.write_activity(
                f"[{M_WARN}]Pause or stop Life before editing {kind}s.[/]"
            )
            return
        if action == "add":
            title = f"Add a Life {kind}"
            placeholder = f"{kind.title()} title"
        else:
            title = f"Complete a Life {kind}"
            placeholder = f"{kind.title()} id"
        self.push_screen(
            PromptScreen(title, placeholder),
            lambda value: self._apply_life_item(kind, action, value)
            if value
            else None,
        )

    def _apply_life_item(self, kind: str, action: str, value: str) -> None:
        value = str(value or "").strip()
        if not value:
            return
        if self.host is not None:
            self._host_command_worker(f"/life {kind} {action} {value}")
            self.set_timer(1.0, self.refresh_life_view)
            return
        if not self.tools or not self.tools.life:
            self.write_activity(f"[{M_WARN}]Life is unavailable.[/]")
            return
        try:
            if kind == "goal":
                message = (
                    self.tools.life.add_goal(value)
                    if action == "add"
                    else self.tools.life.complete_goal(value)
                )
            else:
                message = (
                    self.tools.life.add_commitment(value)
                    if action == "add"
                    else self.tools.life.complete_commitment(value)
                )
            self.post_life(str(message))
        except Exception as exc:
            self.post_life(f"[life error] {exc}")
        self.refresh_life_view()

    def tick_life_once(self) -> None:
        if self.host is not None:
            self.write_activity(
                f"[{M_WARN}]A manual heartbeat is only available in local mode; "
                "use Start/Stop in host mode.[/]"
            )
            return
        if not self.ready or not self.tools or not self.tools.life:
            self.write_activity(f"[{M_WARN}]Life is unavailable.[/]")
            return
        if self._life_running():
            self.write_activity(f"[{M_DIM}]Stop Life before waking it manually.[/]")
            return
        if self.life_ticking:
            self.write_activity(f"[{M_WARN}]A heartbeat is already running.[/]")
            return
        self.life_ticking = True
        self.post_life("Manual heartbeat requested…")
        self._tick_life_worker()

    @work(thread=True, group="life-tick")
    def _tick_life_worker(self) -> None:
        try:
            with self.run_lock:
                result = self.tools.life.tick(manual=True, work_goals=True)
            summary = str(result.get("summary") or "Heartbeat complete.")
            detail = str(result.get("detail") or "").strip()
            self.post_life(summary)
            if detail:
                for line in detail.splitlines():
                    if line.strip():
                        self.post_life(line.strip())
        except Exception as exc:
            self.post_life(f"[life error] {exc}")
        finally:
            try:
                self.call_from_thread(self._tick_life_done)
            except RuntimeError:
                pass

    def _tick_life_done(self) -> None:
        self.life_ticking = False
        self.refresh_life_view()
