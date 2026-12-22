"""Minimal Telegram Bot API client for GRID.

No `python-telegram-bot` dependency: GRID only needs long polling, sendMessage
and a small command surface. The transport is injectable so tests never touch
the network.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

try:
    import requests as _requests
except ImportError:  # pragma: no cover - requests is a GRID dependency
    _requests = None

MAX_MESSAGE = 4000


class TelegramError(RuntimeError):
    pass


class TelegramBot:
    def __init__(
        self,
        token: str,
        allowed_chat_ids: Optional[Iterable[str]] = None,
        api_base: str = "https://api.telegram.org",
        transport: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
        offset: int = 0,
        on_offset: Optional[Callable[[int], None]] = None,
    ):
        self.token = str(token or "").strip()
        if not self.token:
            raise TelegramError("telegram token is required")
        self.api_base = api_base.rstrip("/")
        self.allowed_chat_ids = {
            str(item).strip() for item in (allowed_chat_ids or []) if str(item).strip()
        }
        self.transport = transport or self._http_transport
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._offset = max(0, int(offset or 0))
        self._on_offset = on_offset

    # -- transport -------------------------------------------------------
    def _http_transport(self, method: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if _requests is None:
            raise TelegramError("requests package is required for Telegram")
        response = _requests.post(
            f"{self.api_base}/bot{self.token}/{method}",
            json=payload,
            timeout=40,
        )
        try:
            data = response.json()
        except Exception as exc:
            raise TelegramError(f"Telegram returned non-JSON: {exc}") from exc
        if not data.get("ok"):
            raise TelegramError(
                str(data.get("description") or f"Telegram API error ({response.status_code})")
            )
        return data

    def _call(self, method: str, **payload: Any) -> Dict[str, Any]:
        return self.transport(method, payload)

    # -- public API ------------------------------------------------------
    def allowed(self, chat_id: Any) -> bool:
        if not self.allowed_chat_ids:
            return False
        return str(chat_id) in self.allowed_chat_ids

    def send(self, chat_id: Any, text: str) -> str:
        if not self.allowed(chat_id):
            return "Telegram: chat is not in telegram.chat_id."
        body = str(text or "").strip()
        if not body:
            return "Telegram: empty message."
        chunks = [
            body[index:index + MAX_MESSAGE]
            for index in range(0, len(body), MAX_MESSAGE)
        ]
        for chunk in chunks:
            self._call(
                "sendMessage",
                chat_id=str(chat_id),
                text=chunk,
                disable_web_page_preview=True,
            )
        return f"Telegram: sent {len(chunks)} message(s)."

    def get_updates(self, timeout: int = 30) -> List[Dict[str, Any]]:
        data = self._call(
            "getUpdates",
            offset=self._offset,
            timeout=timeout,
            allowed_updates=["message"],
        )
        updates = data.get("result") or []
        previous = self._offset
        for update in updates:
            self._offset = max(self._offset, int(update.get("update_id", 0)) + 1)
        if self._offset != previous and callable(self._on_offset):
            try:
                self._on_offset(self._offset)
            except Exception as exc:
                note_swallowed(exc, "grid_telegram.TelegramBot.get_updates")
        return updates

    def download_file(self, file_id: str, dest_dir: str | Path) -> Path:
        """Download a Telegram file (e.g. a voice note) into dest_dir."""
        info = self._call("getFile", file_id=str(file_id))
        result = info.get("result") or {}
        file_path = str(result.get("file_path") or "").strip()
        if not file_path:
            raise TelegramError("Telegram did not return a file path")
        if _requests is None:
            raise TelegramError("requests package is required for Telegram")
        url = f"{self.api_base}/file/bot{self.token}/{file_path}"
        response = _requests.get(url, timeout=40)
        if getattr(response, "status_code", 200) >= 400:
            raise TelegramError("Telegram file download failed")
        suffix = Path(file_path).suffix.lower() or ".ogg"
        target_dir = Path(dest_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"tg-{uuid.uuid4().hex[:12]}{suffix}"
        target.write_bytes(response.content)
        return target

    def poll_once(
        self,
        handler: Callable[[str], str],
        timeout: int = 30,
        voice_handler: Optional[Callable[[Dict[str, Any]], str]] = None,
    ) -> int:
        updates = self.get_updates(timeout=timeout)
        handled = 0
        for update in updates:
            message = update.get("message") or {}
            chat = message.get("chat") or {}
            chat_id = chat.get("id")
            text = str(message.get("text") or "").strip()
            voice = message.get("voice") or message.get("audio")
            if not text and isinstance(voice, dict) and callable(voice_handler):
                try:
                    text = str(voice_handler(voice) or "").strip()
                except Exception as exc:
                    text = f"[Voice note transcription failed: {exc}]"
            if chat_id is None or not text:
                continue
            if not self.allowed(chat_id):
                self.send(chat_id, "GRID: this chat is not authorized.")
                continue
            if text in ("/start", "/help"):
                self.send(
                    chat_id,
                    "GRID is online. Send a message to run it, /status for host "
                    "status, or /stop to stop the bot.",
                )
                handled += 1
                continue
            if text == "/stop":
                self.send(chat_id, "GRID: bot stopped.")
                self.stop()
                handled += 1
                continue
            try:
                reply = handler(text)
            except Exception as exc:
                reply = f"GRID error: {exc}"
            self.send(chat_id, reply)
            handled += 1
        return handled

    def run(
        self,
        handler: Callable[[str], str],
        poll_timeout: int = 30,
        idle_sleep: float = 0.2,
        voice_handler: Optional[Callable[[Dict[str, Any]], str]] = None,
    ) -> None:
        while not self._stop.is_set():
            try:
                handled = self.poll_once(
                    handler,
                    timeout=poll_timeout,
                    voice_handler=voice_handler,
                )
                if not handled:
                    time.sleep(idle_sleep)
            except TelegramError:
                time.sleep(3)
            except Exception:
                time.sleep(3)

    def start(
        self,
        handler: Callable[[str], str],
        poll_timeout: int = 30,
        voice_handler: Optional[Callable[[Dict[str, Any]], str]] = None,
    ) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self.run,
            args=(handler, poll_timeout),
            kwargs={"voice_handler": voice_handler},
            name="grid-telegram",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=5)
        self._thread = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())
