import json
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from grid_core.gateway import GatewayError, GatewayHub, parse_channels
from grid_core.scheduler import ScheduleError, ScheduleStore, schedule_slash_command

NOW = 1766000000.0


def multi_config():
    return {
        "gateway": {
            "channels": {
                "webhook": {
                    "enabled": True,
                    "url": "https://hook.test/hook",
                    "inbound_secret": "hook-shh",
                    "allowed_user_ids": ["local"],
                },
                "whatsapp": {
                    "enabled": True,
                    "access_token": "wa-token",
                    "phone_number_id": "12345",
                    "verify_token": "verify-me",
                    "inbound_secret": "wa-shh",
                    "allowed_user_ids": ["15550001"],
                    "default_recipient": "15550001",
                },
                "signal": {
                    "enabled": True,
                    "api_url": "http://signal.test:8080",
                    "number": "+15550000",
                    "api_token": "sig-token",
                    "inbound_secret": "sig-shh",
                    "allowed_user_ids": ["+15550001"],
                    "default_recipient": "+15550001",
                },
                "teams": {
                    "enabled": True,
                    "webhook_url": "https://teams.test/webhook",
                    "inbound_secret": "teams-shh",
                    "verification_token": "teams-verify",
                    "allowed_user_ids": ["user-1"],
                    "allowed_conversation_ids": ["conv-1"],
                    "default_conversation_id": "conv-1",
                },
                "matrix": {
                    "enabled": True,
                    "homeserver": "https://matrix.test",
                    "access_token": "mx-token",
                    "user_id": "@grid:test",
                    "allowed_room_ids": ["!room1:test"],
                    "allowed_user_ids": ["@alice:test"],
                    "default_room_id": "!room1:test",
                    "inbound_secret": "mx-shh",
                    "poll": False,
                    "sync_timeout": 0,
                },
            }
        }
    }


class ChannelBackedHub(GatewayHub):
    def __init__(self, config, handler=None, audio_dir=""):
        self.http_calls = []
        self.post_calls = []

        def request_transport(method, url, headers, payload, timeout):
            self.http_calls.append(
                {"method": method, "url": url, "headers": headers, "payload": payload}
            )
            if method == "GET" and "/sync" in url:
                return {
                    "next_batch": "batch-2",
                    "rooms": {
                        "join": {
                            "!room1:test": {
                                "timeline": {
                                    "events": [
                                        {
                                            "type": "m.room.message",
                                            "sender": "@alice:test",
                                            "content": {
                                                "msgtype": "m.text",
                                                "body": "hello from matrix",
                                            },
                                        },
                                        {
                                            "type": "m.room.message",
                                            "sender": "@grid:test",
                                            "content": {
                                                "msgtype": "m.text",
                                                "body": "own message ignored",
                                            },
                                        },
                                    ]
                                }
                            }
                        }
                    },
                }
            return {"ok": True}

        def post_transport(url, payload, timeout):
            self.post_calls.append({"url": url, "payload": payload})
            return {"ok": True}

        super().__init__(
            config,
            handler=handler or (lambda text, channel, sender: f"echo:{channel}:{sender}:{text}"),
            transport=post_transport,
            request_transport=request_transport,
            audio_dir=audio_dir,
        )


class GatewayChannelTests(unittest.TestCase):
    def test_new_channels_parse_and_status_hides_secrets(self):
        hub = ChannelBackedHub(multi_config())
        status = hub.status()
        serialized = json.dumps(status)
        for secret in (
            "wa-token",
            "verify-me",
            "wa-shh",
            "signal.test",
            "sig-token",
            "teams.test",
            "teams-shh",
            "matrix.test",
            "mx-token",
            "mx-shh",
        ):
            self.assertNotIn(secret, serialized)
        for name in ("whatsapp", "signal", "teams", "matrix"):
            self.assertTrue(status["channels"][name]["can_send"], name)
            self.assertTrue(status["channels"][name]["can_receive"], name)
        self.assertEqual(
            status["send_channels"],
            ["webhook", "whatsapp", "signal", "teams", "matrix"],
        )

    def test_parse_defaults_for_new_channels(self):
        cfg = multi_config()["gateway"]["channels"]
        cfg["whatsapp"]["api_base"] = "https://graph.example/v1"
        cfg["matrix"]["sync_timeout"] = 999
        channels = parse_channels({"gateway": {"channels": cfg}})
        self.assertEqual(channels["whatsapp"]["api_base"], "https://graph.example/v1")
        self.assertEqual(channels["matrix"]["sync_timeout"], 60)

    def test_send_payloads_whatsapp_signal_teams_matrix(self):
        hub = ChannelBackedHub(multi_config())
        wa = hub.send("whatsapp", "hello wa", recipient="15550001")
        self.assertEqual(wa["recipient"], "15550001")
        call = hub.http_calls[-1]
        self.assertEqual(call["method"], "POST")
        self.assertIn("/12345/messages", call["url"])
        self.assertEqual(call["headers"]["Authorization"], "Bearer wa-token")
        self.assertEqual(call["payload"]["to"], "15550001")
        self.assertEqual(call["payload"]["text"]["body"], "hello wa")
        with self.assertRaises(GatewayError):
            hub.send("whatsapp", "nope", recipient="99999")

        signal = hub.send("signal", "hello signal", recipient="+15550001")
        self.assertEqual(signal["recipient"], "+15550001")
        call = hub.http_calls[-1]
        self.assertEqual(call["url"], "http://signal.test:8080/v2/send")
        self.assertEqual(call["payload"]["recipients"], ["+15550001"])
        self.assertEqual(call["payload"]["message"], "hello signal")
        self.assertEqual(call["headers"]["Authorization"], "Bearer sig-token")

        teams = hub.send("teams", "hello teams")
        self.assertEqual(teams["recipient"], "conv-1")
        card = hub.post_calls[-1]["payload"]["attachments"][0]["content"]
        self.assertEqual(card["type"], "AdaptiveCard")
        self.assertEqual(card["body"][0]["text"], "hello teams")

        matrix = hub.send("matrix", "hello matrix")
        self.assertEqual(matrix["recipient"], "!room1:test")
        call = hub.http_calls[-1]
        self.assertEqual(call["method"], "PUT")
        self.assertIn("/_matrix/client/v3/rooms/", call["url"])
        self.assertIn("/send/m.room.message/", call["url"])
        self.assertEqual(call["payload"], {"msgtype": "m.text", "body": "hello matrix"})
        self.assertEqual(call["headers"]["Authorization"], "Bearer mx-token")
        with self.assertRaises(GatewayError):
            hub.send("matrix", "nope", recipient="!other:test")

    def test_inbound_whatsapp_signal_teams_matrix_and_allowlists(self):
        hub = ChannelBackedHub(multi_config())
        nested = {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "contacts": [{"wa_id": "15550001"}],
                                "messages": [
                                    {
                                        "from": "15550001",
                                        "type": "text",
                                        "text": {"body": "nested hi"},
                                    }
                                ],
                            }
                        }
                    ]
                }
            ]
        }
        code, payload = hub.process_inbound(
            "whatsapp", nested, {"X-Grid-Gateway-Secret": "wa-shh"}
        )
        self.assertEqual(code, 200)
        self.assertEqual(payload["reply"], "echo:whatsapp:15550001:nested hi")
        self.assertTrue(payload["delivered"])
        code, _ = hub.process_inbound(
            "whatsapp",
            {"sender": "15559999", "text": "blocked"},
            {"X-Grid-Gateway-Secret": "wa-shh"},
        )
        self.assertEqual(code, 403)
        code, _ = hub.process_inbound(
            "whatsapp", {"sender": "15550001", "text": "x"}, {}
        )
        self.assertEqual(code, 403)

        code, payload = hub.process_inbound(
            "signal",
            {"sender": "+15550001", "text": "hi signal"},
            {"X-Grid-Gateway-Secret": "sig-shh"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(payload["reply"], "echo:signal:+15550001:hi signal")

        code, payload = hub.process_inbound(
            "teams",
            {"user_id": "user-1", "conversation_id": "conv-1", "text": "hi teams"},
            {"X-Grid-Gateway-Secret": "teams-shh"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(payload["reply"], "echo:teams:user-1:hi teams")
        code, _ = hub.process_inbound(
            "teams",
            {"user_id": "user-1", "conversation_id": "conv-2", "text": "x"},
            {"X-Grid-Gateway-Secret": "teams-shh"},
        )
        self.assertEqual(code, 403)

        code, payload = hub.process_inbound(
            "matrix",
            {
                "sender": "@alice:test",
                "room_id": "!room1:test",
                "content": {"msgtype": "m.text", "body": "hi matrix"},
            },
            {"X-Grid-Gateway-Secret": "mx-shh"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(payload["reply"], "echo:matrix:@alice:test:hi matrix")
        code, _ = hub.process_inbound(
            "matrix",
            {"sender": "@mallory:test", "room_id": "!room1:test", "text": "x"},
            {"X-Grid-Gateway-Secret": "mx-shh"},
        )
        self.assertEqual(code, 403)

    def test_whatsapp_verification_challenge(self):
        hub = ChannelBackedHub(multi_config())
        code, text = hub.verify_inbound(
            "whatsapp",
            {
                "hub.mode": "subscribe",
                "hub.verify_token": "verify-me",
                "hub.challenge": "challenge-42",
            },
        )
        self.assertEqual((code, text), (200, "challenge-42"))
        code, _ = hub.verify_inbound(
            "whatsapp",
            {"hub.mode": "subscribe", "hub.verify_token": "bad", "hub.challenge": "x"},
        )
        self.assertEqual(code, 403)
        self.assertEqual(hub.verify_inbound("nope", {})[0], 404)
        self.assertEqual(hub.verify_inbound("signal", {})[0], 400)

    def test_inbound_voice_note_transcribed_and_downloaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp) / "note.ogg"
            audio.write_bytes(b"OggS-fake")
            hub = ChannelBackedHub(multi_config(), audio_dir=tmp)
            with mock.patch(
                "grid_core.stt.transcribe_audio",
                return_value={"text": "hello from a voice note", "backend": "fake"},
            ) as transcribe:
                code, payload = hub.process_inbound(
                    "webhook",
                    {"sender": "local", "audio": {"path": str(audio)}, "caption": "listen"},
                    {"X-Grid-Gateway-Secret": "hook-shh"},
                )
            self.assertEqual(code, 200)
            self.assertIn("hello from a voice note", payload["reply"])
            self.assertIn("listen", payload["reply"])
            self.assertEqual(payload["voice"]["transcript"], "hello from a voice note")
            transcribe.assert_called_once()

            with mock.patch(
                "grid_core.stt.transcribe_audio",
                side_effect=RuntimeError("no whisper"),
            ):
                code, payload = hub.process_inbound(
                    "webhook",
                    {"sender": "local", "audio": {"path": str(audio)}},
                    {"X-Grid-Gateway-Secret": "hook-shh"},
                )
            self.assertEqual(code, 415)
            self.assertFalse(payload["ok"])

    def test_voice_note_url_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp) / "src.ogg"
            audio.write_bytes(b"voice-bytes")

            class FakeResponse:
                def __init__(self, data):
                    self._data = data

                def read(self, size=-1):
                    chunk = self._data[:size] if size and size > 0 else self._data
                    self._data = self._data[len(chunk):]
                    return chunk

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

            hub = ChannelBackedHub(multi_config(), audio_dir=tmp)
            with mock.patch(
                "urllib.request.urlopen",
                return_value=FakeResponse(b"voice-bytes"),
            ), mock.patch(
                "grid_core.stt.transcribe_audio",
                return_value={"text": "downloaded voice"},
            ) as transcribe:
                code, payload = hub.process_inbound(
                    "webhook",
                    {"sender": "local", "audio_url": "https://media.test/note.ogg"},
                    {"X-Grid-Gateway-Secret": "hook-shh"},
                )
            self.assertEqual(code, 200)
            self.assertIn("downloaded voice", payload["reply"])
            self.assertTrue(Path(payload["voice"]["audio_path"]).is_file())
            transcribe.assert_called_once()

    def test_matrix_poll_dispatches_and_sends_reply(self):
        hub = ChannelBackedHub(multi_config())
        handled = hub.poll_matrix_once(timeout=0)
        self.assertEqual(handled, 1)
        self.assertEqual(hub._matrix_since, "batch-2")
        get_call = hub.http_calls[0]
        self.assertEqual(get_call["method"], "GET")
        self.assertIn("/_matrix/client/v3/sync?", get_call["url"])
        self.assertEqual(get_call["headers"]["Authorization"], "Bearer mx-token")
        put_call = hub.http_calls[1]
        self.assertEqual(put_call["method"], "PUT")
        self.assertEqual(put_call["payload"]["body"], "echo:matrix:@alice:test:hello from matrix")
        # The next sync includes the since token.
        hub.poll_matrix_once(timeout=0)
        self.assertIn("since=batch-2", hub.http_calls[2]["url"])


class SchedulerResilienceTests(unittest.TestCase):
    def test_failed_job_retries_once_then_succeeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = {"n": 0}

            def runner(job):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise RuntimeError("temporary outage")
                return "recovered result"

            store = ScheduleStore(
                Path(tmp) / "schedules.json",
                runner=runner,
                now=lambda: NOW,
                retry_delay=30.0,
                max_retries=1,
            )
            job = store.add("Daily brief", "every 1h", title="Morning brief")
            failed = store.execute(job["id"], now_ts=NOW)
            self.assertEqual(failed["last_error"], "temporary outage")
            self.assertTrue(failed["retry_pending"])
            self.assertEqual(failed["retry_count"], 1)
            self.assertEqual(failed["retry_at"], NOW + 30.0)
            self.assertEqual(failed["next_run"], NOW + 3600.0)
            self.assertNotIn(job["id"], store.due_ids(NOW + 10))
            self.assertIn(job["id"], store.due_ids(NOW + 30))
            recovered = store.execute(job["id"], now_ts=NOW + 30.0)
            self.assertEqual(recovered["last_result"], "recovered result")
            self.assertEqual(recovered["last_error"], "")
            self.assertFalse(recovered["retry_pending"])
            self.assertEqual(recovered["retry_count"], 0)
            self.assertEqual(calls["n"], 2)

    def test_retries_exhausted_and_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ScheduleStore(
                Path(tmp) / "schedules.json",
                runner=lambda job: (_ for _ in ()).throw(RuntimeError("down")),
                now=lambda: NOW,
                retry_delay=10.0,
                max_retries=1,
            )
            job = store.add("Once", "in 5m")
            first = store.execute(job["id"], now_ts=NOW + 300)
            self.assertTrue(first["retry_pending"])
            self.assertFalse(first["completed"])
            second = store.execute(job["id"], now_ts=NOW + 310)
            self.assertFalse(second["retry_pending"])
            self.assertTrue(second["completed"])
            self.assertFalse(second["enabled"])
            self.assertEqual(second["runs"], 2)
            self.assertEqual(second["last_error"], "down")

    def test_inflight_job_cannot_double_fire(self):
        with tempfile.TemporaryDirectory() as tmp:
            started = threading.Event()
            release = threading.Event()

            def slow_runner(job):
                started.set()
                release.wait(2)
                return "slow done"

            store = ScheduleStore(
                Path(tmp) / "schedules.json", runner=slow_runner, now=lambda: NOW
            )
            job = store.add("Slow task", "in 1s")
            worker = threading.Thread(
                target=lambda: store.execute(job["id"], now_ts=NOW + 1)
            )
            worker.start()
            self.assertTrue(started.wait(2))
            self.assertEqual(store.due_ids(NOW + 1), [])
            second = store.execute(job["id"], now_ts=NOW + 1)
            self.assertFalse(second.get("ok", True))
            self.assertIn("already running", second["error"])
            release.set()
            worker.join(3)
            record = store.get(job["id"])
            self.assertTrue(record["completed"])
            self.assertEqual(record["runs"], 1)

    def test_edit_while_running_does_not_double_fire(self):
        with tempfile.TemporaryDirectory() as tmp:
            started = threading.Event()
            release = threading.Event()
            seen = []

            def slow_runner(job):
                seen.append(job["prompt"])
                started.set()
                release.wait(2)
                return "ok"

            store = ScheduleStore(
                Path(tmp) / "schedules.json", runner=slow_runner, now=lambda: NOW
            )
            job = store.add("Old prompt", "in 1s")
            worker = threading.Thread(
                target=lambda: store.execute(job["id"], now_ts=NOW + 1)
            )
            worker.start()
            self.assertTrue(started.wait(2))
            edited = store.edit(job["id"], prompt="New prompt")
            self.assertEqual(edited["prompt"], "New prompt")
            self.assertEqual(store.due_ids(NOW + 2), [])
            release.set()
            worker.join(3)
            self.assertEqual(seen, ["Old prompt"])
            self.assertEqual(store.get(job["id"])["runs"], 1)
            self.assertIn("New prompt", schedule_slash_command(store, "list"))

    def test_slash_edit_and_new_channel_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ScheduleStore(
                Path(tmp) / "schedules.json", runner=lambda job: "ok", now=lambda: NOW
            )
            added = schedule_slash_command(
                store, "add in 10m | Morning brief | whatsapp 15550001"
            )
            self.assertIn("via whatsapp", added)
            job_id = store.list()[0]["id"]
            self.assertEqual(store.list()[0]["recipient"], "15550001")
            edited = schedule_slash_command(store, f"edit {job_id} | Updated brief")
            self.assertIn("Updated brief", edited)
            self.assertEqual(store.get(job_id)["prompt"], "Updated brief")
            self.assertIn("Usage", schedule_slash_command(store, f"edit {job_id}"))
            completed = store.add("Once", "in 1m")
            store.execute(completed["id"], now_ts=NOW + 61)
            with self.assertRaises(ScheduleError):
                store.edit(completed["id"], prompt="x")

    def test_new_channels_accepted_for_schedule_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ScheduleStore(
                Path(tmp) / "schedules.json", runner=lambda job: "ok", now=lambda: NOW
            )
            for channel in ("whatsapp", "signal", "teams", "matrix"):
                result = schedule_slash_command(
                    store, f"add in 10m | Ping {channel} | {channel} target"
                )
                self.assertIn(f"via {channel}", result)


if __name__ == "__main__":
    unittest.main()
