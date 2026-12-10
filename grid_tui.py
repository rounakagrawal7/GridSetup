#!/usr/bin/env python3
"""GRID terminal UI (Phase 1).

A Textual front-end over the existing GRID runtime. It deliberately imports
`grid_agent` instead of duplicating the backend, tools, memory or permissions.
The classic terminal remains available with `python grid_agent.py`.
"""

from __future__ import annotations

import argparse
import atexit
import io
import sys
import threading
import time
from typing import Any, Optional

try:
    from rich.console import Console
    from rich.text import Text
    from textual import work
    from textual.app import App, ComposeResult
    from textual.containers import Horizontal, Vertical
    from textual.screen import ModalScreen
    from textual.widgets import Button, Footer, Input, RichLog, Static
except ImportError as exc:
    print(
        "The GRID TUI needs Textual. Install it with:\n"
        "  .\\.venv\\Scripts\\python.exe -m pip install 'textual>=8.0'",
        file=sys.stderr,
    )
    raise SystemExit(1) from exc


M = "#00FF88"
M_DIM = "#7CF7B0"
M_MUTED = "#8A9B8F"
M_BG = "#0B0F0C"
M_PANEL = "#111813"
M_BORDER = "#1F3B2A"
M_ERROR = "#FF6B6B"
M_WARN = "#FFD166"


def _plain_markup(value: Any) -> str:
    try:
        return Text.from_markup(str(value)).plain
    except Exception:
        return str(value)


class TuiConsole:
    """A Rich-compatible console that writes into the TUI activity pane."""

    encoding = "utf-8"

    def __init__(self, app: "GridTuiApp"):
        self.app = app

    def print(self, *args, **kwargs) -> None:
        buffer = io.StringIO()
        console = Console(
            file=buffer,
            width=120,
            force_terminal=False,
            color_system=None,
            legacy_windows=False,
        )
        try:
            console.print(*args, **kwargs)
        except Exception:
            buffer.write(" ".join(_plain_markup(arg) for arg in args) + "\n")
        text = buffer.getvalue().strip()
        if text:
            self.app.post_activity(text)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


class TuiStepLog(list):
    """List-compatible step log that mirrors tool activity into the TUI."""

    def __init__(self, app: "GridTuiApp"):
        super().__init__()
        self.app = app

    def append(self, item) -> None:
        super().append(item)
        text = _plain_markup(item).strip()
        if text:
            self.app.post_activity(text)


class ApprovalScreen(ModalScreen[str]):
    """One-shot approval modal for a tool call."""

    BINDINGS = [
        ("escape", "deny", "Deny"),
        ("a", "allow", "Allow once"),
        ("A", "always", "Always"),
        ("d", "deny", "Deny"),
    ]

    def __init__(self, tool_name: str, tool_input: str, risk: str):
        super().__init__()
        self.tool_name = tool_name
        self.tool_input = tool_input
        self.risk = risk

    def compose(self) -> ComposeResult:
        with Vertical(id="approval-dialog"):
            yield Static("GRID needs approval", id="approval-title", markup=False)
            yield Static(
                f"Tool:  {self.tool_name}\n"
                f"Risk:  {self.risk}\n\n"
                f"Input:\n{self.tool_input[:1200]}",
                id="approval-body",
                markup=False,
            )
            with Horizontal(id="approval-actions"):
                yield Button("Allow once", id="allow", variant="success")
                yield Button("Always", id="always", variant="primary")
                yield Button("Deny", id="deny", variant="error")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "allow":
            self.dismiss("y")
        elif event.button.id == "always":
            self.dismiss("a")
        else:
            self.dismiss("n")

    def action_allow(self) -> None:
        self.dismiss("y")

    def action_always(self) -> None:
        self.dismiss("a")

    def action_deny(self) -> None:
        self.dismiss("n")


class GridTuiApp(App):
    """A compact OpenCode-style terminal workspace for GRID."""

    TITLE = "GRID"
    SUB_TITLE = "Local agent"
    CSS = f"""
    Screen {{
        background: {M_BG};
        color: #E8F5E9;
    }}
    #status {{
        height: 1;
        background: {M_PANEL};
        color: {M_DIM};
        padding: 0 1;
    }}
    #main {{
        height: 1fr;
        layout: horizontal;
    }}
    #chat-pane {{
        width: 2fr;
        height: 1fr;
    }}
    #chat {{
        height: 1fr;
        border: round {M_BORDER};
        padding: 0 1;
        scrollbar-size: 1 1;
    }}
    #live {{
        display: none;
        height: auto;
        max-height: 14;
        border: round {M};
        background: {M_PANEL};
        color: #E8F5E9;
        padding: 0 1;
        overflow-y: auto;
        scrollbar-size: 1 1;
    }}
    #activity {{
        width: 1fr;
        border: round {M_BORDER};
        padding: 0 1;
        scrollbar-size: 1 1;
    }}
    #composer {{
        height: 3;
        border: round {M_BORDER};
        background: {M_PANEL};
    }}
    Footer {{
        background: {M_PANEL};
        color: {M_MUTED};
    }}
    ApprovalScreen {{
        align: center middle;
    }}
    #approval-dialog {{
        width: 78;
        height: auto;
        background: {M_PANEL};
        border: round {M_WARN};
        padding: 1 2;
    }}
    #approval-title {{
        color: {M_WARN};
        text-style: bold;
        height: 1;
    }}
    #approval-body {{
        color: #E8F5E9;
        margin: 1 0;
    }}
    #approval-actions {{
        height: 3;
        align: right middle;
    }}
    #approval-actions Button {{
        margin-left: 1;
    }}
    """
    BINDINGS = [
        ("ctrl+c", "cancel_or_quit", "Cancel/Quit"),
        ("ctrl+q", "quit", "Quit"),
        ("ctrl+l", "clear", "Clear"),
        ("f1", "help", "Help"),
    ]

    def __init__(self, auto_start: bool = True):
        super().__init__()
        self.auto_start = auto_start
        self.backend = None
        self.memory = None
        self.orchestrator = None
        self.tools = None
        self.ready = False
        self.busy = False
        self.queue: list[str] = []
        self._started_at = time.time()
        self.dna_label = "-"
        self._stream_buf = ""
        self._stream_last = 0.0
        self._stream_lock = threading.Lock()
        # Do not shadow Textual's App.console property; that console renders
        # the app itself. Tool output goes through a separate Rich-compatible
        # shim that forwards into the activity pane.
        self.tool_console = TuiConsole(self)

    def compose(self) -> ComposeResult:
        yield Static("GRID · starting…", id="status", markup=False)
        with Horizontal(id="main"):
            with Vertical(id="chat-pane"):
                yield RichLog(id="chat", wrap=True, markup=True, highlight=True)
                yield Static("", id="live", markup=False)
            yield RichLog(id="activity", wrap=True, markup=True, highlight=True)
        yield Input(
            placeholder="Message GRID…  Enter to send · Ctrl+C to stop",
            id="composer",
        )
        yield Footer()

    def on_mount(self) -> None:
        # Paint the first frame before the heavy runtime import and setup.
        self.query_one("#composer", Input).focus()
        self.write_chat(
            f"[bold {M}]GRID[/]  [dim]local-first agent[/]\n"
            "[dim]Type a message. /help lists commands. Ctrl+C cancels a run.[/]\n"
        )
        if self.auto_start:
            self.initialize()

    @work(thread=True, exclusive=True, group="startup")
    def initialize(self) -> None:
        try:
            import grid_agent
            from grid_agent import (
                MEMORY_FILE,
                GridOrchestrator,
                Memory,
                Recaller,
                SkillManager,
                Tools,
                choose_backend,
                load_config,
            )
            from grid_awake import CancelToken
            from grid_db import GridDB
            from grid_life import LifeEngine
            from grid_mcp import MCPManager
            from grid_permissions import PermissionPolicy
            from grid_skilldocs import SkillDocManager

            cfg = load_config()
            grid_agent.console = self.tool_console
            self.backend = choose_backend(non_interactive=True)
            self.memory = Memory(MEMORY_FILE)
            self.orchestrator = GridOrchestrator(self.backend, self.memory)

            Tools.memory_ref = self.memory
            Tools.cancel_token = CancelToken()
            Tools.policy = PermissionPolicy(
                cfg.get("permissions") or {"mode": "ask"},
                approval_callback=self.request_approval,
            )
            Tools.skills = SkillManager()
            Tools.skills.register_all()
            Tools.skilldocs = SkillDocManager()
            try:
                Tools.mcp = MCPManager(cfg.get("mcp_servers") or {})
                atexit.register(Tools.mcp.close_all)
            except Exception:
                Tools.mcp = None

            if grid_agent.HAS_DUCKDB:
                try:
                    Tools.db = GridDB()
                except Exception as exc:
                    self._post_fail(
                        "Cannot open grid_data.duckdb: "
                        f"{exc}. Stop the desktop app or the --api host, "
                        "then restart the TUI."
                    )
                    return
                recaller = Recaller(self.backend, Tools.db, self.memory)
                self.orchestrator.recaller = recaller
                Tools.recaller = recaller
                try:
                    Tools.life = LifeEngine(
                        Tools.db,
                        (cfg.get("life") or {}),
                        persona=(cfg.get("grid_persona") or ""),
                    )
                except Exception:
                    Tools.life = None
                atexit.register(self._close_db)

            self.tools = Tools
            try:
                from grid_dna import DnaStore
                rooms = DnaStore().list_rooms()
                if rooms:
                    self.dna_label = f"{len(rooms)} rooms"
            except Exception:
                pass
            try:
                self.call_from_thread(self._startup_done)
            except RuntimeError:
                pass
        except SystemExit as exc:
            self._post_fail(f"Setup failed (exit {exc.code}). Check config.json and Ollama.")
        except Exception as exc:
            self._post_fail(f"Startup failed: {exc}")

    def _startup_done(self) -> None:
        self.ready = True
        self.refresh_status()
        self.write_activity(
            f"[{M_DIM}]Ready.[/] {self.backend.type} · {self.backend.model}\n"
        )

    def _post_fail(self, message: str) -> None:
        try:
            self.call_from_thread(self.fail, message)
        except RuntimeError:
            pass

    def _close_db(self) -> None:
        db = getattr(self.tools, "db", None) if self.tools else None
        if db is not None:
            try:
                db.close()
            except Exception:
                pass

    def fail(self, message: str) -> None:
        self.ready = False
        self.write_chat(f"[bold {M_ERROR}]![/] {message}\n")
        self.write_activity(f"[{M_ERROR}]{message}[/]")
        self.set_status(f"GRID · offline · {message[:80]}")

    def write_chat(self, text: Any) -> None:
        try:
            log = self.query_one("#chat", RichLog)
            try:
                log.write(text)
            except Exception:
                # Model output can contain unmatched Rich markup such as a bare
                # "[" or "[1]". Fall back to plain text instead of losing it.
                log.write(Text(str(text)))
        except Exception:
            pass

    def write_activity(self, text: Any) -> None:
        try:
            log = self.query_one("#activity", RichLog)
            try:
                log.write(text)
            except Exception:
                log.write(Text(str(text)))
        except Exception:
            pass

    def post_activity(self, text: str) -> None:
        if not text:
            return
        try:
            self.call_from_thread(self.write_activity, text)
        except RuntimeError:
            self.write_activity(text)

    def set_status(self, text: str) -> None:
        try:
            self.query_one("#status", Static).update(text)
        except Exception:
            pass

    def refresh_status(self) -> None:
        if not self.ready:
            return
        model = getattr(self.backend, "model", "?")
        backend = getattr(self.backend, "type", "?")
        tools = len(self.tools.registry) if self.tools else 0
        usage = getattr(self.backend, "last_usage", {}) or {}
        tokens = int(usage.get("input", 0)) + int(usage.get("output", 0))
        life = "Life: idle"
        try:
            if self.tools and self.tools.life:
                life = "Life: paused" if self.tools.life.is_paused() else "Life: ready"
        except Exception:
            pass
        dna = f"DNA: {self.dna_label}"
        self.set_status(
            f"GRID · {model} · {backend} · {tools} tools · {tokens} tok · "
            f"{life} · {dna} · {self._elapsed()}"
        )

    def _elapsed(self) -> str:
        seconds = int(time.time() - self._started_at)
        return f"{seconds // 60}m{seconds % 60:02d}s"

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        self.query_one("#composer", Input).value = ""
        if not text:
            return
        if text.startswith("/"):
            self.handle_command(text)
            return
        if not self.ready:
            self.write_activity(f"[{M_WARN}]GRID is not ready yet.[/]")
            return
        if self.busy:
            self.queue.append(text)
            self.write_activity(f"[{M_WARN}]Queued:[/] {text[:100]}")
            return
        self.start_prompt(text)

    def handle_command(self, command: str) -> None:
        name = command.split(None, 1)[0].lower()
        if name in ("/quit", "/exit"):
            self.exit()
        elif name == "/clear":
            self.clear_session()
        elif name == "/save":
            self._save_memory()
            self.write_chat(f"[{M_DIM}]Memory saved.[/]\n")
        elif name == "/help":
            self.action_help()
        elif name == "/status":
            self.refresh_status()
            turns = len(self.memory.history) // 2 if self.memory else 0
            self.write_chat(
                f"[{M_DIM}]Model:[/] {getattr(self.backend, 'model', '?')}\n"
                f"[{M_DIM}]Backend:[/] {getattr(self.backend, 'type', '?')}\n"
                f"[{M_DIM}]Tools:[/] {len(self.tools.registry) if self.tools else 0}\n"
                f"[{M_DIM}]Turns:[/] {turns}\n"
                f"[{M_DIM}]Queue:[/] {len(self.queue)}\n"
            )
        elif name == "/model":
            if not self.ready:
                self.write_activity(f"[{M_WARN}]GRID is still starting.[/]")
            elif self.busy:
                self.write_activity(f"[{M_WARN}]Finish or cancel the current run first.[/]")
            else:
                self.switch_model(command[len("/model"):].strip())
        elif name == "/cancel":
            if self.busy and self.tools and self.tools.cancel_token:
                self.tools.cancel_token.cancel()
                self.write_activity(f"[{M_WARN}]Cancelling after the current step…[/]")
            else:
                self.write_activity(f"[{M_DIM}]Nothing is running.[/]")
        else:
            self.write_activity(f"[{M_WARN}]Unknown command:[/] {name}")

    @work(thread=True, group="model")
    def switch_model(self, requested: str) -> None:
        try:
            from grid_agent import LLMBackend, _match_model_name, load_config, save_config

            models = LLMBackend.fetch_models(self.backend.type, self.backend.base_url)
            if not requested:
                if models:
                    lines = [
                        f"  {'*' if name == self.backend.model else ' '} {name}"
                        for name in models[:40]
                    ]
                    more = (
                        f"\n  … {len(models) - 40} more"
                        if len(models) > 40
                        else ""
                    )
                    text = (
                        f"[bold {M}]Models[/]  [dim]({len(models)})[/]\n"
                        + "\n".join(lines)
                        + more
                        + "\n[dim]Switch with /model <name> or a unique substring.[/]\n"
                    )
                else:
                    text = (
                        f"[{M_WARN}]Could not fetch the model list.[/] "
                        "Enter a name directly: /model <name>\n"
                    )
                self.call_from_thread(self.write_chat, text)
                return

            new_model = requested
            if models:
                new_model, matches = _match_model_name(requested, models)
                if not new_model:
                    available = ", ".join(matches[:12]) if matches else ", ".join(models[:12])
                    label = "Matches" if matches else "Available"
                    self.call_from_thread(
                        self.write_chat,
                        f"[{M_ERROR}]Model '{requested}' is not installed.[/]\n"
                        f"[dim]{label}: {available}[/]\n"
                        + (
                            f"[dim]Install it with: ollama pull {requested}[/]\n"
                            if self.backend.type == "ollama"
                            else ""
                        ),
                    )
                    return

            cfg = load_config()
            cfg["model"] = new_model
            save_config(cfg)
            self.backend.model = new_model
            self.call_from_thread(self._model_switched, new_model)
        except Exception as exc:
            try:
                self.call_from_thread(
                    self.write_chat, f"[{M_ERROR}]Model switch failed:[/] {exc}\n"
                )
            except RuntimeError:
                pass

    def _model_switched(self, new_model: str) -> None:
        self.refresh_status()
        self.write_chat(
            f"[{M_DIM}]Model changed to[/] [bold {M}]{new_model}[/]\n"
        )

    def start_prompt(self, prompt: str) -> None:
        self.busy = True
        self.set_status("GRID · thinking…")
        self.write_chat(f"\n[bold {M}]You[/]\n{prompt}\n")
        self.write_activity(f"[{M_DIM}]→ {prompt[:160]}[/]")
        with self._stream_lock:
            self._stream_buf = ""
        self._stream_last = 0.0
        self.show_live("GRID is thinking…")
        self.run_prompt(prompt)

    @work(thread=True, exclusive=True)
    def run_prompt(self, prompt: str) -> None:
        answer = ""
        try:
            if self.tools and self.tools.cancel_token:
                self.tools.cancel_token.reset()
            logs = TuiStepLog(self)
            answer = self.orchestrator.process(
                prompt,
                stream=True,
                step_logs=logs,
                stream_cb=self._stream_chunk,
            )
            self._after_turn(prompt, answer)
        except Exception as exc:
            answer = f"[TUI error] {exc}"
        finally:
            try:
                self.call_from_thread(self.finish_prompt, answer)
            except RuntimeError:
                pass

    def _stream_chunk(self, chunk: str) -> None:
        if not chunk:
            return
        now = time.monotonic()
        with self._stream_lock:
            self._stream_buf += chunk
        if now - self._stream_last < 0.12:
            return
        self._stream_last = now
        try:
            self.call_from_thread(self._render_live)
        except RuntimeError:
            pass

    def _render_live(self) -> None:
        with self._stream_lock:
            text = self._stream_buf
        if not text:
            return
        try:
            live = self.query_one("#live", Static)
            live.update(text[-6000:])
            if live.styles.display != "block":
                live.styles.display = "block"
            live.scroll_end(animate=False)
        except Exception:
            pass

    def show_live(self, text: str) -> None:
        try:
            live = self.query_one("#live", Static)
            live.update(text)
            live.styles.display = "block"
        except Exception:
            pass

    def hide_live(self) -> None:
        try:
            live = self.query_one("#live", Static)
            live.update("")
            live.styles.display = "none"
        except Exception:
            pass

    def finish_prompt(self, answer: str) -> None:
        self.busy = False
        self.hide_live()
        if answer:
            self.write_chat(f"\n[bold {M}]GRID[/]\n{answer}\n")
        with self._stream_lock:
            self._stream_buf = ""
        if self.queue:
            next_prompt = self.queue.pop(0)
            self.write_activity(f"[{M_DIM}]Next queued message.[/]")
            self.start_prompt(next_prompt)
        else:
            self.refresh_status()

    def _after_turn(self, prompt: str, answer: str) -> None:
        """Persist the turn and advance memory, like the classic terminal."""
        if not answer or not self.memory:
            return
        try:
            self.memory.add_turn(prompt, answer)
        except Exception:
            pass
        self._save_memory()
        recaller = getattr(self.orchestrator, "recaller", None)
        if recaller is not None:
            try:
                recaller.tick()
            except Exception:
                pass
        try:
            pb = getattr(self.tools, "pb", None) if self.tools else None
            if pb is not None and getattr(pb, "token", None):
                pb.sync_conversation("user", prompt[:500], "grid")
                pb.sync_conversation("assistant", answer[:500], "grid")
        except Exception:
            pass

    def _save_memory(self) -> None:
        if self.memory is None:
            return
        try:
            self.memory.save()
        except Exception:
            pass

    def clear_session(self) -> None:
        self.action_clear()
        if self.memory is not None:
            self.memory.history.clear()
            self._save_memory()
        self.write_chat(f"[{M_DIM}]Conversation cleared.[/]\n")

    def on_unmount(self) -> None:
        if self.tools and self.tools.cancel_token:
            self.tools.cancel_token.cancel()
        self._save_memory()

    def request_approval(self, tool_name: str, tool_input: str, risk: str) -> str:
        result = {"value": "n"}
        done = threading.Event()

        def show() -> None:
            def completed(value: Optional[str]) -> None:
                result["value"] = value or "n"
                done.set()

            self.push_screen(
                ApprovalScreen(tool_name, tool_input, risk),
                completed,
            )

        try:
            self.call_from_thread(show)
        except RuntimeError:
            show()
        if not done.wait(timeout=300):
            return "n"
        return result["value"]

    def action_cancel_or_quit(self) -> None:
        if self.busy and self.tools and self.tools.cancel_token:
            self.tools.cancel_token.cancel()
            self.write_activity(f"[{M_WARN}]Cancelling after the current step…[/]")
            return
        self.exit()

    def action_clear(self) -> None:
        self.query_one("#chat", RichLog).clear()
        self.query_one("#activity", RichLog).clear()
        self.write_chat(f"[{M_DIM}]Cleared.[/]\n")

    def action_help(self) -> None:
        self.write_chat(
            f"[bold {M}]Commands[/]\n"
            "  /help      this help\n"
            "  /status    model, backend, tools, queue\n"
            "  /model     list models; /model <name> switches\n"
            "  /cancel    cancel the current run\n"
            "  /clear     clear chat, activity and session memory\n"
            "  /save      save memory now\n"
            "  /quit      exit\n\n"
            f"[bold {M}]Keys[/]\n"
            "  Enter       send\n"
            "  Ctrl+C      cancel a run, or quit when idle\n"
            "  Ctrl+L      clear\n"
            "  F1          help\n"
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="GRID terminal UI")
    parser.add_argument("--no-handoff", action="store_true", help="skip resident handoff")
    args = parser.parse_args(argv)

    if not args.no_handoff:
        try:
            from grid_resident import ensure_db_available
            if not ensure_db_available(Console()):
                return 1
        except Exception:
            pass

    app = GridTuiApp()
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
