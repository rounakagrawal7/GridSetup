"""Gateway, schedule and updater endpoints for the GRID host API."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from grid_core.api_data import RUN_DIR
from grid_core.errors import note_swallowed
from grid_core.gateway import GatewayError
from grid_core.scheduler import ScheduleError, schedule_slash_command
from grid_core.updater import (
    DEFAULT_REPO as DEFAULT_UPDATE_REPO,
    UpdateError,
    check_for_update as _check_for_update,
    current_version,
    download_update as _download_update,
    launch_installer as _launch_installer,
    schedule_update_install as _schedule_update_install,
)
from grid_core.paths import runtime_home
from grid_permissions import policy_from_config


def _runtime_attr(name: str, fallback):
    import sys

    module = sys.modules.get("grid_api")
    return getattr(module, name, fallback) if module is not None else fallback


def check_for_update(*args, **kwargs):
    return _runtime_attr("check_for_update", _check_for_update)(*args, **kwargs)


def download_update(*args, **kwargs):
    return _runtime_attr("download_update", _download_update)(*args, **kwargs)


def launch_installer(*args, **kwargs):
    return _runtime_attr("launch_installer", _launch_installer)(*args, **kwargs)


def schedule_update_install(*args, **kwargs):
    return _runtime_attr("schedule_update_install", _schedule_update_install)(
        *args, **kwargs
    )

HERE = Path(__file__).resolve().parent.parent


def _path(value: Optional[str], default: Path) -> Path:
    if not value:
        return default
    candidate = Path(str(value)).expanduser()
    if not candidate.is_absolute():
        candidate = HERE / candidate
    return candidate


class GatewayOpsMixin:
    def _gateway_reply(
        self, prompt: str, channel: str = "", sender: str = ""
    ) -> str:
        clean = str(prompt or "").strip()
        if not clean:
            return ""
        session_id = f"gateway:{channel}" if channel else "gateway"
        # Gateway messages and scheduled prompts run outside a chat request,
        # so they must install their own policy (ask by default = no approver,
        # therefore non-read tools are refused unless config allows them).
        policy = policy_from_config(getattr(self, "config", None))
        try:
            from grid_tools import Tools as _LiveTools

            scope = _LiveTools.policy_scope(policy)
        except Exception:
            scope = None
        try:
            if scope is None:
                if self.run_lock is None:
                    reply = self.orchestrator.process(clean, stream=False)
                    self._record_turn(clean, reply, session_id=session_id)
                else:
                    with self.run_lock:
                        reply = self.orchestrator.process(clean, stream=False)
                        self._record_turn(clean, reply, session_id=session_id)
            else:
                with scope:
                    if self.run_lock is None:
                        reply = self.orchestrator.process(clean, stream=False)
                        self._record_turn(clean, reply, session_id=session_id)
                    else:
                        with self.run_lock:
                            reply = self.orchestrator.process(clean, stream=False)
                            self._record_turn(clean, reply, session_id=session_id)
        except Exception as exc:
            raise RuntimeError(str(exc) or exc.__class__.__name__) from exc
        text = "" if reply is None else str(reply)
        cleaner = getattr(self.runtime, "strip_markdown", None)
        if callable(cleaner):
            try:
                text = cleaner(text)
            except Exception as exc:
                note_swallowed(exc)
        return text.strip() or "GRID finished with no reply."

    def _gateway_status_text(self) -> str:
        info = self._model_info()
        scheduler = self.schedules.status()
        return (
            f"GRID is online. Model: {info.get('model') or '(unknown)'}. "
            f"Scheduled prompts: {scheduler.get('enabled', 0)} active."
        )

    def _gateway_schedule_command(
        self, args: str, channel: str = "", sender: str = ""
    ) -> str:
        return schedule_slash_command(
            self.schedules, args, channel=channel, sender=sender
        )

    def _resume_pending_subagent_jobs(self) -> None:
        from grid_core.subagent_jobs import list_jobs, resume_pending_jobs

        tools = getattr(self.runtime, "Tools", None)
        backend = getattr(self.orchestrator, "backend", None)
        if tools is None or backend is None:
            return
        workspace = str(getattr(tools, "workspace", "") or "")
        jobs = list_jobs(limit=200, workspace=workspace)
        if not any(job.get("status") in ("queued", "running") for job in jobs):
            return
        policy = policy_from_config(getattr(self, "config", None))
        common = dict(
            backend=backend,
            config=self.config,
            registry=getattr(tools, "registry", None),
            enabled=getattr(tools, "enabled", None),
            execute_tool=getattr(tools, "safe_execute", None),
            parse_tool_call=getattr(tools, "parse_tool_call", None),
            workspace=workspace,
            db=getattr(tools, "db", None),
            policy=policy,
        )
        try:
            scope = tools.policy_scope(policy)
        except Exception:
            scope = None
        if scope is None:
            resume_pending_jobs(**common)
        else:
            with scope:
                resume_pending_jobs(**common)

    def _run_scheduled_job(self, job: Dict[str, Any]) -> str:
        channel = str(job.get("channel") or "local").strip().lower()
        sender = f"schedule:{job.get('id')}"
        reply = self._gateway_reply(str(job.get("prompt") or ""), channel, sender)
        if channel in ("", "local", "none"):
            return reply
        recipient = str(job.get("recipient") or "").strip() or None
        delivery = reply
        scheduler_cfg = (
            self.config.get("scheduler") if isinstance(self.config, dict) else None
        )
        announce = bool(
            (scheduler_cfg or {}).get("announce_jobs", True)
            if isinstance(scheduler_cfg, dict)
            else True
        )
        if announce:
            title = " ".join(str(job.get("title") or job.get("prompt") or "").split())[:60]
            delivery = f"[GRID schedule {job.get('id')} | {title}]\n{reply}"
        try:
            self.gateway.send(channel, delivery, recipient)
        except GatewayError as exc:
            raise ScheduleError(f"delivery failed: {exc}") from exc
        return reply

    def _gateway_send(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        channel = str(body.get("channel") or "").strip().lower()
        text = str(body.get("text") or "").strip()
        recipient = str(body.get("recipient") or "").strip() or None
        if not channel:
            return 400, {"ok": False, "error": "channel is required"}
        if not text:
            return 400, {"ok": False, "error": "text is required"}
        try:
            result = self.gateway.send(channel, text, recipient)
        except GatewayError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, {**result, "message": f"Sent via {channel}."}

    def _gateway_update_channel(
        self, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        name = str(body.get("channel") or "").strip().lower()
        if name not in self.gateway.channels:
            return 400, {"ok": False, "error": f"unknown channel: {name or '(empty)'}"}
        fields = {
            "telegram": {
                "token": "str",
                "allowed_chat_ids": "list",
                "default_chat_id": "str",
                "api_base": "str",
                "poll": "bool",
                "enabled": "bool",
            },
            "slack": {
                "webhook_url": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "verification_token": "str",
                "allowed_channel_ids": "list",
                "allowed_user_ids": "list",
                "default_channel_id": "str",
                "enabled": "bool",
            },
            "discord": {
                "webhook_url": "str",
                "inbound_secret": "str",
                "public_key": "str",
                "require_signature": "bool",
                "allowed_channel_ids": "list",
                "allowed_user_ids": "list",
                "default_channel_id": "str",
                "enabled": "bool",
            },
            "webhook": {
                "url": "str",
                "inbound_secret": "str",
                "secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "allowed_user_ids": "list",
                "enabled": "bool",
            },
            "whatsapp": {
                "access_token": "str",
                "phone_number_id": "str",
                "api_base": "str",
                "verify_token": "str",
                "inbound_secret": "str",
                "app_secret": "str",
                "require_signature": "bool",
                "allowed_user_ids": "list",
                "default_recipient": "str",
                "enabled": "bool",
            },
            "signal": {
                "api_url": "str",
                "number": "str",
                "api_token": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "allowed_user_ids": "list",
                "default_recipient": "str",
                "enabled": "bool",
            },
            "teams": {
                "webhook_url": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "verification_token": "str",
                "allowed_user_ids": "list",
                "allowed_conversation_ids": "list",
                "default_conversation_id": "str",
                "enabled": "bool",
            },
            "matrix": {
                "homeserver": "str",
                "access_token": "str",
                "user_id": "str",
                "allowed_room_ids": "list",
                "allowed_user_ids": "list",
                "default_room_id": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "poll": "bool",
                "sync_timeout": "int",
                "enabled": "bool",
            },
            "homeassistant": {
                "base_url": "str",
                "access_token": "str",
                "notify_service": "str",
                "default_title": "str",
                "allowed_user_ids": "list",
                "allowed_entity_ids": "list",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "enabled": "bool",
            },
            "imessage": {
                "api_url": "str",
                "password": "str",
                "default_recipient": "str",
                "allowed_user_ids": "list",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "enabled": "bool",
            },
            "googlechat": {
                "webhook_url": "str",
                "verification_token": "str",
                "allowed_user_ids": "list",
                "allowed_space_ids": "list",
                "default_space_id": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "enabled": "bool",
            },
            "feishu": {
                "webhook_url": "str",
                "app_id": "str",
                "app_secret": "str",
                "api_base": "str",
                "verification_token": "str",
                "allowed_user_ids": "list",
                "allowed_chat_ids": "list",
                "default_chat_id": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "enabled": "bool",
            },
            "line": {
                "channel_access_token": "str",
                "channel_secret": "str",
                "api_base": "str",
                "allowed_user_ids": "list",
                "default_recipient": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "enabled": "bool",
            },
            "sms": {
                "account_sid": "str",
                "auth_token": "str",
                "from_number": "str",
                "messaging_service_sid": "str",
                "api_base": "str",
                "public_url": "str",
                "allowed_user_ids": "list",
                "default_recipient": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "enabled": "bool",
            },
            "irc": {
                "host": "str",
                "port": "int",
                "tls": "bool",
                "nick": "str",
                "username": "str",
                "password": "str",
                "channels": "list",
                "allowed_user_ids": "list",
                "default_channel": "str",
                "enabled": "bool",
            },
        }[name]
        raw_existing = self.gateway.channels.get(name) or {}
        cfg: Dict[str, Any] = {}
        for field in fields:
            if field == "secret":
                continue
            if field in raw_existing:
                cfg[field] = raw_existing.get(field)
        for key, value in body.items():
            if key == "channel":
                continue
            target = "inbound_secret" if name == "webhook" and key == "secret" else key
            if target not in fields:
                return 400, {"ok": False, "error": f"unsupported field: {key}"}
            kind = fields[target]
            if kind == "bool":
                if isinstance(value, bool):
                    cfg[target] = value
                else:
                    cfg[target] = str(value).strip().lower() in (
                        "1",
                        "true",
                        "yes",
                        "on",
                    )
            elif kind == "list":
                if isinstance(value, (list, tuple)):
                    cfg[target] = [
                        str(item).strip() for item in value if str(item).strip()
                    ]
                else:
                    cfg[target] = [
                        part.strip()
                        for part in str(value or "").split(",")
                        if part.strip()
                    ]
            elif kind == "int":
                try:
                    cfg[target] = int(value)
                except (TypeError, ValueError):
                    return 400, {
                        "ok": False,
                        "error": f"{target} must be an integer",
                    }
            else:
                cfg[target] = str(value or "").strip()
        if name == "webhook":
            cfg.pop("secret", None)
        cred_fields = {
            "telegram": ("token", "allowed_chat_ids"),
            "slack": ("webhook_url", "inbound_secret", "signing_secret"),
            "discord": ("webhook_url", "inbound_secret", "public_key"),
            "webhook": ("url", "inbound_secret", "signing_secret"),
            "whatsapp": (
                "access_token",
                "phone_number_id",
                "verify_token",
                "inbound_secret",
                "app_secret",
            ),
            "signal": ("api_url", "number", "inbound_secret", "signing_secret"),
            "teams": (
                "webhook_url",
                "inbound_secret",
                "signing_secret",
                "verification_token",
            ),
            "matrix": (
                "homeserver",
                "access_token",
                "inbound_secret",
                "signing_secret",
            ),
            "homeassistant": (
                "base_url",
                "access_token",
                "inbound_secret",
                "signing_secret",
            ),
            "imessage": (
                "api_url",
                "password",
                "default_recipient",
                "inbound_secret",
                "signing_secret",
            ),
            "googlechat": (
                "webhook_url",
                "verification_token",
                "inbound_secret",
                "signing_secret",
            ),
            "feishu": (
                "webhook_url",
                "app_id",
                "app_secret",
                "verification_token",
                "inbound_secret",
                "signing_secret",
            ),
            "line": (
                "channel_access_token",
                "channel_secret",
                "inbound_secret",
                "signing_secret",
            ),
            "sms": (
                "account_sid",
                "auth_token",
                "from_number",
                "messaging_service_sid",
                "inbound_secret",
                "signing_secret",
            ),
            "irc": ("host", "nick", "channels", "password"),
        }[name]
        if "enabled" not in body:
            cfg["enabled"] = any(bool(cfg.get(field)) for field in cred_fields)
        if name == "telegram":
            cfg["enabled"] = bool(cfg.get("enabled", True))
        gateway_cfg = self.config.get("gateway") if isinstance(self.config, dict) else {}
        gateway_cfg = (
            json.loads(json.dumps(gateway_cfg))
            if isinstance(gateway_cfg, dict)
            else {}
        )
        channels = gateway_cfg.get("channels")
        channels = dict(channels) if isinstance(channels, dict) else {}
        channels[name] = cfg
        gateway_cfg["channels"] = channels
        try:
            self._persist_section("gateway", gateway_cfg)
        except Exception as exc:
            return 500, {"ok": False, "error": f"could not save gateway config: {exc}"}
        self.gateway.reload(self.config)
        return 200, {
            "ok": True,
            "channel": name,
            "message": f"Saved {name.title()} gateway settings.",
            **self.gateway.status(),
        }

    def _gateway_inbound(
        self,
        channel: str,
        body: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        result = self.gateway.process_inbound(
            channel, body, headers, raw_body=raw_body
        )
        try:
            self._audit(f"gateway inbound {channel} status={result[0]}")
        except Exception as exc:
            note_swallowed(exc)
        return result

    # -- schedules ---------------------------------------------------------

    def _schedules_list(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "schedules": self.schedules.list(),
            "status": self.schedules.status(),
            "send_channels": self.gateway.status().get("send_channels", []),
        }

    def _schedule_add(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        prompt = str(body.get("prompt") or "").strip()
        when = str(body.get("when") or "").strip()
        channel = str(body.get("channel") or "").strip().lower() or "local"
        recipient = str(body.get("recipient") or "").strip()
        if channel in ("none", "-"):
            channel = "local"
        if channel != "local":
            info = self.gateway.status()["channels"].get(channel)
            if info is None:
                return 400, {"ok": False, "error": f"unknown channel: {channel}"}
            if not info.get("can_send"):
                return 400, {
                    "ok": False,
                    "error": (
                        f"channel '{channel}' cannot send yet; configure it in "
                        "Settings → Messaging first"
                    ),
                }
        try:
            job = self.schedules.add(
                prompt,
                when,
                channel=channel,
                recipient=recipient,
                source="web",
            )
        except ScheduleError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, {
            "ok": True,
            "schedule": job,
            "message": f"Scheduled {job['id']}.",
            "status": self.schedules.status(),
        }

    def _schedule_action(
        self, job_id: str, action: str, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        action = str(action or "").strip().lower()
        try:
            if action in ("pause", "resume"):
                job = self.schedules.update(job_id, action)
                return 200, {
                    "ok": True,
                    "schedule": job,
                    "status": self.schedules.status(),
                }
            if action == "run":
                self.schedules.get_checked(job_id)
                if bool(body.get("wait")):
                    job = self.schedules.execute(job_id)
                    return 200, {
                        "ok": not bool(job.get("last_error")),
                        "schedule": job,
                        "error": job.get("last_error") or "",
                        "status": self.schedules.status(),
                    }
                self.schedules.run_async(job_id)
                return 202, {
                    "ok": True,
                    "queued": True,
                    "id": job_id,
                    "message": f"Running schedule {job_id} now.",
                }
            if action in ("remove", "delete"):
                if not self.schedules.remove(job_id):
                    return 404, {"ok": False, "error": f"schedule not found: {job_id}"}
                return 200, {
                    "ok": True,
                    "removed": job_id,
                    "status": self.schedules.status(),
                }
        except ScheduleError as exc:
            message = str(exc)
            code = 404 if "not found" in message else 400
            return code, {"ok": False, "error": message}
        return 404, {"ok": False, "error": "not found"}

    # -- updates -----------------------------------------------------------

    def _updates_config(self) -> Dict[str, Any]:
        raw = self.config.get("updates") if isinstance(self.config, dict) else None
        raw = raw if isinstance(raw, dict) else {}
        try:
            timeout = max(1.0, min(30.0, float(raw.get("timeout_seconds", 8))))
        except (TypeError, ValueError):
            timeout = 8.0
        return {
            "enabled": bool(raw.get("enabled", True)),
            "repo": str(raw.get("repo") or DEFAULT_UPDATE_REPO),
            "api_url": str(raw.get("api_url") or "").strip(),
            "timeout": timeout,
            "download_dir": _path(raw.get("download_dir"), RUN_DIR / "updates"),
            "root": _path(raw.get("root"), Path(runtime_home())),
            "check_on_start": bool(raw.get("check_on_start", False)),
        }

    def _downloaded_public(self) -> Optional[Dict[str, Any]]:
        with self._update_lock:
            record = self._update_downloaded
        if not record:
            return None
        return {
            "name": record.get("name", ""),
            "size": int(record.get("size") or 0),
            "sha256": record.get("sha256", ""),
            "digest_verified": bool(record.get("digest_verified")),
            "version": record.get("version", ""),
        }

    def _update_status(self, check: bool = False) -> Tuple[int, Dict[str, Any]]:
        cfg = self._updates_config()
        version = current_version()
        base: Dict[str, Any] = {
            "ok": True,
            "enabled": cfg["enabled"],
            "current": version,
            "repo": cfg["repo"],
        }
        if check:
            if not cfg["enabled"]:
                return 200, {
                    **base,
                    "ok": False,
                    "update_available": False,
                    "latest": "",
                    "error": "updates are disabled",
                    "checked_at": 0,
                    "downloaded": self._downloaded_public(),
                }
            try:
                result = check_for_update(
                    current=version,
                    repo=cfg["repo"],
                    api_url=cfg["api_url"] or None,
                    timeout=cfg["timeout"],
                )
            except Exception as exc:
                result = {
                    "ok": False,
                    "current": version,
                    "latest": "",
                    "update_available": False,
                    "error": str(exc),
                }
            now = time.time()
            with self._update_lock:
                self._update_last_check = dict(result)
                self._update_checked_at = now
        with self._update_lock:
            cached = dict(self._update_last_check)
            checked_at = self._update_checked_at
        payload = dict(base)
        if cached:
            payload.update(cached)
        payload["checked_at"] = checked_at
        payload["downloaded"] = self._downloaded_public()
        return 200, payload

    def _update_download(self) -> Tuple[int, Dict[str, Any]]:
        cfg = self._updates_config()
        if not cfg["enabled"]:
            return 403, {"ok": False, "error": "updates are disabled"}
        version = current_version()
        try:
            result = check_for_update(
                current=version,
                repo=cfg["repo"],
                api_url=cfg["api_url"] or None,
                timeout=cfg["timeout"],
            )
        except Exception as exc:
            return 502, {"ok": False, "error": f"update check failed: {exc}"}
        now = time.time()
        with self._update_lock:
            self._update_last_check = dict(result)
            self._update_checked_at = now
        if not result.get("ok"):
            return 502, {
                "ok": False,
                "error": str(result.get("error") or "update check failed"),
            }
        if not result.get("update_available"):
            return 400, {"ok": False, "error": "GRID is already up to date"}
        asset = result.get("asset")
        if not isinstance(asset, dict) or not asset.get("url"):
            return 404, {
                "ok": False,
                "error": "latest release has no downloadable installer asset",
            }
        try:
            info = download_update(
                asset,
                cfg["download_dir"],
                timeout=max(30.0, cfg["timeout"] * 4),
            )
        except UpdateError as exc:
            return 502, {"ok": False, "error": str(exc)}
        except Exception as exc:
            return 502, {"ok": False, "error": f"update download failed: {exc}"}
        record = {
            "name": info.get("name", ""),
            "size": int(info.get("size") or 0),
            "sha256": info.get("sha256", ""),
            "digest_verified": bool(info.get("digest_verified")),
            "path": info.get("path", ""),
            "version": str(result.get("latest") or ""),
        }
        with self._update_lock:
            self._update_downloaded = record
        return 200, {
            "ok": True,
            "downloaded": self._downloaded_public(),
            "message": f"Downloaded {record['name']}.",
        }

    def _update_install(self) -> Tuple[int, Dict[str, Any]]:
        cfg = self._updates_config()
        if not cfg["enabled"]:
            return 403, {"ok": False, "error": "updates are disabled"}
        with self._update_lock:
            record = dict(self._update_downloaded or {})
        if not record or not record.get("path"):
            return 400, {"ok": False, "error": "download an update first"}
        try:
            target = Path(str(record["path"]))
            if not target.is_file():
                return 400, {"ok": False, "error": "downloaded installer is missing"}
            cfg = self._updates_config()
            scheduled = schedule_update_install(
                target,
                root=cfg["root"],
                version=str(record.get("version") or ""),
            )
            try:
                self._shutdown_host()
            except Exception as exc:
                note_swallowed(exc)
        except UpdateError as exc:
            return 400, {"ok": False, "error": str(exc)}
        except Exception as exc:
            return 500, {"ok": False, "error": f"could not start installer: {exc}"}
        return 200, {
            "ok": True,
            "started": True,
            "stopping": True,
            "name": record.get("name", ""),
            "request_id": str(scheduled.get("id") or ""),
            "message": (
                f"Stopping GRID and closing the Desktop app, then starting "
                f"{record.get('name') or 'the installer'}."
            ),
        }

    def _background_update_check(self) -> None:
        try:
            self._update_status(check=True)
        except Exception as exc:
            note_swallowed(exc)
