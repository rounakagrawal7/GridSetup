"""Host API lifecycle mixin for GridTuiApp.

Extracted from grid_tui.py; runs the embedded GRID API server and keeps
GridTuiApp focused on terminal UI orchestration.
"""

from __future__ import annotations

from pathlib import Path

from textual import work

from grid_core.tui_theme import M_BRIGHT, M_DIM, M_ERROR, M_WARN


class HostApiTuiMixin:

    def start_api_host(self) -> None:
        if self.host is not None:
            self.write_activity(
                f"[{M_WARN}]This TUI is already a host client; start the host on its own.[/]"
            )
            return
        if self.api_server is not None:
            self.write_activity(f"[{M_DIM}]API server is already running.[/]")
            return
        if self._life_running():
            self.write_activity(
                f"[{M_WARN}]Stop Life before starting the API server.[/]"
            )
            return
        self.write_activity(f"[{M_DIM}]Starting API server…[/]")
        self._start_api_worker()

    def _build_api_server(self, cfg: dict):
        from grid_api import (
            DEFAULT_THREAD_FILE,
            DEFAULT_TOKEN_FILE,
            GridAPIServer,
            ThreadStore,
            ensure_token,
        )

        api_cfg = cfg.get("api") or {}
        host = str(api_cfg.get("host") or "127.0.0.1")
        port = int(api_cfg.get("port") or 8771)
        token_path = Path(api_cfg.get("token_file") or DEFAULT_TOKEN_FILE)
        thread_path = Path(api_cfg.get("threads_file") or DEFAULT_THREAD_FILE)
        self._api_token_path = str(token_path)
        self._api_bind = f"{host}:{port}"
        return GridAPIServer(
            self.orchestrator,
            config=cfg,
            token=ensure_token(token_path),
            host=host,
            port=port,
            thread_store=ThreadStore(thread_path),
            dna_store=self.dna_store,
            enable_dna_wake=True,
            run_lock=self.run_lock,
        )

    def _init_dna_waker(self, cfg: dict) -> None:
        """Register the DNA wake listener without opening the HTTP port."""
        try:
            self.dna_waker = self._build_api_server(cfg)
        except Exception:
            self.dna_waker = None

    @work(thread=True, group="host-api")
    def _start_api_worker(self) -> None:
        try:
            from grid_agent import load_config

            cfg = load_config()
            server = self.dna_waker or self._build_api_server(cfg)
            if not server.start():
                raise RuntimeError(
                    f"could not bind {getattr(self, '_api_bind', 'the API port')}"
                )
            self.api_server = server
            try:
                self.call_from_thread(
                    self._api_started,
                    server.port,
                    getattr(self, "_api_token_path", "run/api_token"),
                )
            except RuntimeError:
                pass
        except Exception as exc:
            try:
                self.call_from_thread(self._api_failed, str(exc))
            except RuntimeError:
                pass

    def _api_started(self, port: int, token_path: str) -> None:
        self.write_chat(
            f"\n[{M_BRIGHT}]GRID API started[/] on "
            f"http://127.0.0.1:{port}/api/v1\n"
            f"[{M_DIM}]Desktop/Android can connect; token: {token_path}[/]\n"
        )
        self.refresh_status()

    def _api_failed(self, message: str) -> None:
        self.api_server = None
        self.write_chat(f"\n[{M_ERROR}]API server failed:[/] {message}\n")
        self.refresh_status()

    def stop_api_host(self) -> None:
        server = self.api_server
        if server is None:
            self.write_activity(f"[{M_DIM}]API server is not running.[/]")
            return
        try:
            server.stop()
        except Exception as exc:
            self.write_activity(f"[{M_ERROR}]API stop:[/] {exc}")
        self.api_server = None
        self.write_chat(f"\n[{M_DIM}]GRID API stopped.[/]\n")
        self.refresh_status()

    def show_api_status(self) -> None:
        if self.api_server is None:
            self.write_chat(f"[{M_DIM}]API server: stopped.[/]\n")
        else:
            self.write_chat(
                f"[{M_DIM}]API server:[/] http://127.0.0.1:"
                f"{self.api_server.port}/api/v1\n"
            )
