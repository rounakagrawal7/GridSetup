import base64
import hashlib
import hmac
import json
import socket
import tempfile
import time
import unittest
from collections import deque
from pathlib import Path
from unittest import mock

from grid_core.channels import get_channel_adapter
from grid_core.gateway import GatewayError, GatewayHub, parse_channels
from grid_core.ops import security_audit


def base_channels(**extra):
    channels = {
        "webhook": {
            "enabled": True,
            "url": "https://hook.test/hook",
            "inbound_secret": "hook-shh",
            "allowed_user_ids": ["local"],
        }
    }
    channels.update(extra)
    return {"gateway": {"channels": channels}}


class FeishuAdapterTests(unittest.TestCase):
    def _hub(self, **channel):
        self.posts = []
        self.requests = []

        def post(url, payload, timeout):
            self.posts.append((url, payload))
            return {"ok": True}

        def request(method, url, headers, payload, timeout):
            self.requests.append((method, url, headers, payload))
            if "tenant_access_token" in url:
                return {"tenant_access_token": "tenant-token"}
            return {"ok": True}

        config = {
            "enabled": True,
            "webhook_url": "https://open.feishu.test/hook",
            "default_chat_id": "oc_chat",
            "allowed_user_ids": ["ou_123"],
            "allowed_chat_ids": ["oc_chat"],
            "require_signature": False,
            "inbound_secret": "feishu-shh",
        }
        config.update(channel)
        return GatewayHub(
            base_channels(feishu=config),
            handler=lambda text, name, sender: f"{name}:{sender}:{text}",
            transport=post,
            request_transport=request,
        )

    def _event(self, text="hello feishu", sender="ou_123", event_id="evt-1"):
        return {
            "schema": "2.0",
            "header": {
                "event_id": event_id,
                "event_type": "im.message.receive_v1",
            },
            "event": {
                "sender": {"sender_id": {"open_id": sender}},
                "message": {
                    "message_id": "om_1",
                    "chat_id": "oc_chat",
                    "message_type": "text",
                    "content": json.dumps({"text": f"@_user_1 {text}"}),
                },
            },
        }

    def test_parse_status_webhook_send_and_inbound_dedupe(self):
        self.assertIsNotNone(get_channel_adapter("feishu"))
        hub = self._hub()
        status = hub.status()
        text = json.dumps(status)
        for secret in ("open.feishu.test", "feishu-shh"):
            self.assertNotIn(secret, text)
        self.assertTrue(status["channels"]["feishu"]["can_send"])
        self.assertTrue(status["channels"]["feishu"]["can_receive"])
        self.assertEqual(status["channels"]["feishu"]["details"]["require_signature"], False)

        sent = hub.send("feishu", "hello bot")
        self.assertEqual(sent["recipient"], "oc_chat")
        self.assertEqual(
            self.posts[-1],
            (
                "https://open.feishu.test/hook",
                {"msg_type": "text", "content": {"text": "hello bot"}},
            ),
        )

        calls = []
        hub._handler = lambda text, name, sender: calls.append(text) or f"{name}:{sender}:{text}"
        code, payload = hub.process_inbound(
            "feishu",
            self._event(),
            {"X-Grid-Gateway-Secret": "feishu-shh"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(payload["reply"], "feishu:ou_123:hello feishu")
        self.assertTrue(payload["delivered"])
        self.assertEqual(
            self.posts[-1][1],
            {"msg_type": "text", "content": {"text": "feishu:ou_123:hello feishu"}},
        )
        duplicate = hub.process_inbound(
            "feishu",
            self._event(),
            {"X-Grid-Gateway-Secret": "feishu-shh"},
        )
        self.assertEqual(duplicate[0], 200)
        self.assertTrue(duplicate[1].get("duplicate"))
        self.assertEqual(calls, ["hello feishu"])

        blocked = hub.process_inbound(
            "feishu",
            self._event("nope", sender="ou_other", event_id="evt-2"),
            {"X-Grid-Gateway-Secret": "feishu-shh"},
        )
        self.assertEqual(blocked[0], 403)
        challenge = hub.process_inbound(
            "feishu",
            {"type": "url_verification", "challenge": "c-1"},
            {"X-Grid-Gateway-Secret": "feishu-shh"},
        )
        self.assertEqual(challenge, (200, {"challenge": "c-1"}))

    def test_app_api_send_and_lark_signature_verification(self):
        hub = self._hub(
            webhook_url="",
            app_id="cli_1",
            app_secret="app-secret",
            api_base="https://open.feishu.test",
            allowed_chat_ids=["oc_chat"],
            signing_secret="sign-secret",
            inbound_secret="",
            require_signature=True,
        )
        status = hub.status()
        self.assertTrue(status["channels"]["feishu"]["can_send"])
        self.assertTrue(status["channels"]["feishu"]["can_receive"])
        sent = hub.send("feishu", "hello app")
        self.assertEqual(sent["recipient"], "oc_chat")
        auth_call = next(call for call in self.requests if "tenant_access_token" in call[1])
        self.assertEqual(auth_call[3], {"app_id": "cli_1", "app_secret": "app-secret"})
        message_call = self.requests[-1]
        self.assertTrue(
            message_call[1].endswith("/open-apis/im/v1/messages?receive_id_type=chat_id")
        )
        self.assertEqual(message_call[2]["Authorization"], "Bearer tenant-token")
        self.assertEqual(message_call[3]["receive_id"], "oc_chat")
        self.assertEqual(
            json.loads(message_call[3]["content"]), {"text": "hello app"}
        )
        with self.assertRaises(GatewayError):
            hub.send("feishu", "nope", recipient="oc_other")

        payload = self._event()
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        ts = str(int(time.time()))
        nonce = "n-1"
        signature = hashlib.sha256(
            (ts + nonce + "sign-secret" + raw.decode("utf-8")).encode("utf-8")
        ).hexdigest()
        headers = {
            "X-Lark-Request-Timestamp": ts,
            "X-Lark-Request-Nonce": nonce,
            "X-Lark-Signature": signature,
        }
        code, result = hub.process_inbound("feishu", payload, headers, raw_body=raw)
        self.assertEqual(code, 200)
        self.assertEqual(result["reply"], "feishu:ou_123:hello feishu")
        bad = hub.process_inbound(
            "feishu",
            self._event(event_id="evt-bad"),
            {**headers, "X-Lark-Signature": "0" * 64},
            raw_body=raw,
        )
        self.assertEqual(bad[0], 403)


class LineAdapterTests(unittest.TestCase):
    def _hub(self, **channel):
        self.requests = []

        def request(method, url, headers, payload, timeout):
            self.requests.append((method, url, headers, payload))
            return {"ok": True}

        config = {
            "enabled": True,
            "channel_access_token": "line-token",
            "channel_secret": "line-channel-secret",
            "api_base": "https://api.line.test",
            "allowed_user_ids": ["U123"],
            "default_recipient": "U123",
            "require_signature": True,
        }
        config.update(channel)
        return GatewayHub(
            base_channels(line=config),
            handler=lambda text, name, sender: f"{name}:{sender}:{text}",
            request_transport=request,
        )

    def _payload(self, text="hello line", user="U123", event_id="line-evt-1"):
        return {
            "destination": "Ubot",
            "events": [
                {
                    "type": "message",
                    "mode": "active",
                    "webhookEventId": event_id,
                    "source": {"type": "user", "userId": user},
                    "message": {"id": "m-1", "type": "text", "text": text},
                }
            ],
        }

    def test_push_send_and_signed_webhook_dedupe(self):
        self.assertIsNotNone(get_channel_adapter("line"))
        hub = self._hub()
        status = hub.status()
        self.assertTrue(status["channels"]["line"]["can_send"])
        self.assertTrue(status["channels"]["line"]["can_receive"])
        serialized = json.dumps(status)
        for secret in ("line-token", "line-channel-secret", "api.line.test"):
            self.assertNotIn(secret, serialized)

        sent = hub.send("line", "hello line")
        self.assertEqual(sent["recipient"], "U123")
        call = self.requests[-1]
        self.assertEqual(call[1], "https://api.line.test/v2/bot/message/push")
        self.assertEqual(call[2]["Authorization"], "Bearer line-token")
        self.assertEqual(
            call[3],
            {"to": "U123", "messages": [{"type": "text", "text": "hello line"}]},
        )
        with self.assertRaises(GatewayError):
            hub.send("line", "nope", recipient="U999")

        calls = []
        hub._handler = lambda text, name, sender: calls.append(text) or f"{name}:{sender}:{text}"
        payload = self._payload()
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        signature = base64.b64encode(
            hmac.new(b"line-channel-secret", raw, hashlib.sha256).digest()
        ).decode("ascii")
        code, result = hub.process_inbound(
            "line",
            payload,
            {"X-Line-Signature": signature},
            raw_body=raw,
        )
        self.assertEqual(code, 200)
        self.assertEqual(result["reply"], "line:U123:hello line")
        self.assertTrue(result["delivered"])
        duplicate = hub.process_inbound(
            "line",
            payload,
            {"X-Line-Signature": signature},
            raw_body=raw,
        )
        self.assertEqual(duplicate[0], 200)
        self.assertTrue(duplicate[1].get("ignored"))
        self.assertEqual(calls, ["hello line"])

        bad = hub.process_inbound(
            "line",
            payload,
            {"X-Line-Signature": "invalid"},
            raw_body=raw,
        )
        self.assertEqual(bad[0], 403)
        blocked_payload = self._payload(user="U999", event_id="line-evt-2")
        blocked_raw = json.dumps(blocked_payload, separators=(",", ":")).encode("utf-8")
        blocked_sig = base64.b64encode(
            hmac.new(b"line-channel-secret", blocked_raw, hashlib.sha256).digest()
        ).decode("ascii")
        blocked = hub.process_inbound(
            "line",
            blocked_payload,
            {"X-Line-Signature": blocked_sig},
            raw_body=blocked_raw,
        )
        self.assertEqual(blocked[0], 403)


class SmsAdapterTests(unittest.TestCase):
    def _hub(self, **channel):
        self.requests = []

        def request(method, url, headers, payload, timeout):
            self.requests.append((method, url, headers, payload))
            return {"ok": True}

        config = {
            "enabled": True,
            "account_sid": "AC123",
            "auth_token": "twilio-token",
            "from_number": "+15550000000",
            "api_base": "https://api.twilio.test",
            "allowed_user_ids": ["+15551112222"],
            "default_recipient": "+15551112222",
            "require_signature": False,
            "inbound_secret": "sms-shh",
        }
        config.update(channel)
        return GatewayHub(
            base_channels(sms=config),
            handler=lambda text, name, sender: f"{name}:{sender}:{text}",
            request_transport=request,
        )

    def test_twilio_send_and_inbound_dedupe(self):
        self.assertIsNotNone(get_channel_adapter("sms"))
        hub = self._hub()
        status = hub.status()
        self.assertTrue(status["channels"]["sms"]["can_send"])
        self.assertTrue(status["channels"]["sms"]["can_receive"])
        serialized = json.dumps(status)
        for secret in ("AC123", "twilio-token", "api.twilio.test", "sms-shh"):
            self.assertNotIn(secret, serialized)

        sent = hub.send("sms", "hello sms")
        self.assertEqual(sent["recipient"], "+15551112222")
        call = self.requests[-1]
        self.assertEqual(
            call[1],
            "https://api.twilio.test/2010-04-01/Accounts/AC123/Messages.json",
        )
        self.assertTrue(call[2]["Authorization"].startswith("Basic "))
        self.assertEqual(
            call[2]["Authorization"].split(" ", 1)[1],
            base64.b64encode(b"AC123:twilio-token").decode("ascii"),
        )
        self.assertEqual(
            call[3],
            {
                "To": "+15551112222",
                "Body": "hello sms",
                "From": "+15550000000",
            },
        )
        with self.assertRaises(GatewayError):
            hub.send("sms", "nope", recipient="+19999999999")

        calls = []
        hub._handler = lambda text, name, sender: calls.append(text) or f"{name}:{sender}:{text}"
        payload = {
            "From": "+15551112222",
            "Body": "hello from phone",
            "MessageSid": "SM-1",
        }
        code, result = hub.process_inbound(
            "sms",
            payload,
            {"X-Grid-Gateway-Secret": "sms-shh"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(result["reply"], "sms:+15551112222:hello from phone")
        self.assertTrue(result["delivered"])
        self.assertEqual(self.requests[-1][3]["Body"], "sms:+15551112222:hello from phone")
        duplicate = hub.process_inbound(
            "sms",
            payload,
            {"X-Grid-Gateway-Secret": "sms-shh"},
        )
        self.assertTrue(duplicate[1].get("duplicate"))
        self.assertEqual(calls, ["hello from phone"])

    def test_twilio_signature_verification(self):
        hub = self._hub(
            public_url="https://grid.test/api/v1/gateway/inbound/sms",
            auth_token="twilio-sign-token",
            allowed_user_ids=["+15551112222"],
            require_signature=True,
            inbound_secret="",
        )
        payload = {
            "From": "+15551112222",
            "Body": "signed sms",
            "MessageSid": "SM-2",
        }
        form_text = "".join(f"{key}{payload[key]}" for key in sorted(payload))
        signature = base64.b64encode(
            hmac.new(
                b"twilio-sign-token",
                ("https://grid.test/api/v1/gateway/inbound/sms" + form_text).encode("utf-8"),
                hashlib.sha1,
            ).digest()
        ).decode("ascii")
        code, result = hub.process_inbound(
            "sms",
            payload,
            {"X-Twilio-Signature": signature},
        )
        self.assertEqual(code, 200)
        self.assertEqual(result["reply"], "sms:+15551112222:signed sms")
        bad = hub.process_inbound(
            "sms",
            {**payload, "MessageSid": "SM-3"},
            {"X-Twilio-Signature": "invalid"},
        )
        self.assertEqual(bad[0], 403)
        missing = hub.process_inbound(
            "sms",
            {**payload, "MessageSid": "SM-4"},
            {},
        )
        self.assertEqual(missing[0], 403)


class FakeIrcSocket:
    def __init__(self, lines=None):
        self.lines = deque(lines or [":server 001 grid :Welcome\r\n"])
        self.sent = []
        self.closed = False
        self.timeout = None

    def sendall(self, data):
        self.sent.append(data.decode("utf-8"))

    def makefile(self, *args, **kwargs):
        return self

    def readline(self):
        if self.lines:
            return self.lines.popleft()
        raise socket.timeout()

    def settimeout(self, value):
        self.timeout = value

    def close(self):
        self.closed = True


class IrcAdapterTests(unittest.TestCase):
    def _config(self, **channel):
        config = {
            "enabled": True,
            "host": "irc.test",
            "port": 6667,
            "tls": False,
            "nick": "grid",
            "username": "gridbot",
            "channels": ["#grid"],
            "allowed_user_ids": ["alice"],
            "default_channel": "#grid",
        }
        config.update(channel)
        return base_channels(irc=config)

    def test_parse_status_and_audit(self):
        self.assertIsNotNone(get_channel_adapter("irc"))
        channels = parse_channels(self._config())
        self.assertTrue(channels["irc"]["enabled"])
        self.assertFalse(channels["irc"]["tls"])
        self.assertEqual(channels["irc"]["default_channel"], "#grid")
        hub = GatewayHub(self._config())
        status = hub.status()["channels"]["irc"]
        self.assertTrue(status["can_send"])
        self.assertTrue(status["can_receive"])
        self.assertNotIn("irc.test", json.dumps(hub.status()))

        findings = security_audit(
            {"gateway": {"channels": {"irc": {"enabled": True, "host": "irc.test", "nick": "grid", "channels": ["#grid"]}}}}
        )
        self.assertIn("irc_no_allowlist", {finding["code"] for finding in findings})

    def test_send_handshakes_and_inbound_allowlist_dedupe(self):
        fake = FakeIrcSocket()
        calls = []
        hub = GatewayHub(
            self._config(),
            handler=lambda text, channel, sender: calls.append((text, sender)) or f"{channel}:{sender}:{text}",
            transport=lambda *a, **k: {"ok": True},
        )
        with mock.patch(
            "grid_core.channels.irc.socket.create_connection",
            return_value=fake,
        ):
            result = hub.send("irc", "hello irc")
        self.assertEqual(result["recipient"], "#grid")
        sent = "".join(fake.sent)
        self.assertIn("NICK grid\r\n", sent)
        self.assertIn("USER gridbot 0 * :GRID\r\n", sent)
        self.assertIn("JOIN #grid\r\n", sent)
        self.assertIn("PRIVMSG #grid :hello irc\r\n", sent)
        with self.assertRaises(GatewayError):
            hub.send("irc", "blocked", recipient="#other")

        adapter = hub._adapters["irc"]
        adapter._sock = FakeIrcSocket()
        adapter._connected = True
        adapter._handle_line(":alice!u@h PRIVMSG #grid :hello from irc")
        self.assertIn(
            "PRIVMSG #grid :irc:alice:hello from irc\r\n",
            "".join(adapter._sock.sent),
        )
        adapter._handle_line(":mallory!u@h PRIVMSG #grid :blocked")
        self.assertEqual(len(adapter._sock.sent), 1)
        adapter._handle_line("@msgid=irc-1 :alice!u@h PRIVMSG #grid :once")
        adapter._handle_line("@msgid=irc-1 :alice!u@h PRIVMSG #grid :once")
        self.assertEqual(len(adapter._sock.sent), 2)
        self.assertEqual(
            calls,
            [("hello from irc", "alice"), ("once", "alice")],
        )


class GatewayDurabilityTests(unittest.TestCase):
    def test_conversation_versions_and_inbound_dedupe_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "gateway_state.json"
            config = base_channels()
            config["gateway"]["state_file"] = str(state)
            calls = []
            hub1 = GatewayHub(
                config,
                handler=lambda text, channel, sender: calls.append(text) or f"reply:{text}",
            )
            code, payload = hub1.process_inbound(
                "webhook",
                {"sender": "local", "text": "hi", "message_id": "msg-1"},
                {"X-Grid-Gateway-Secret": "hook-shh"},
            )
            self.assertEqual(code, 200)
            self.assertEqual(payload["reply"], "reply:hi")
            before = hub1.conversation_id("webhook", "local")
            hub1.handle_text("webhook", "local", "/new")
            after = hub1.conversation_id("webhook", "local")
            self.assertNotEqual(before, after)
            self.assertTrue(state.is_file())

            hub2 = GatewayHub(
                config,
                handler=lambda text, channel, sender: calls.append(text) or "second",
            )
            self.assertEqual(hub2.conversation_id("webhook", "local"), after)
            duplicate = hub2.process_inbound(
                "webhook",
                {"sender": "local", "text": "hi", "message_id": "msg-1"},
                {"X-Grid-Gateway-Secret": "hook-shh"},
            )
            self.assertEqual(duplicate[0], 200)
            self.assertTrue(duplicate[1].get("duplicate"))
            self.assertEqual(calls, ["hi"])
            durability = hub2.status()["durability"]
            self.assertTrue(durability["persistent"])
            self.assertGreaterEqual(durability["processed_inbound"], 1)

    def test_matrix_since_and_event_dedupe_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "gateway_state.json"
            config = {
                "gateway": {
                    "state_file": str(state),
                    "channels": {
                        "matrix": {
                            "enabled": True,
                            "homeserver": "https://matrix.test",
                            "access_token": "mx-token",
                            "user_id": "@grid:test",
                            "allowed_room_ids": ["!room1:test"],
                            "allowed_user_ids": ["@alice:test"],
                            "default_room_id": "!room1:test",
                            "poll": False,
                        }
                    },
                }
            }
            urls = []
            calls = []

            def sync_data():
                return {
                    "next_batch": "batch-9",
                    "rooms": {
                        "join": {
                            "!room1:test": {
                                "timeline": {
                                    "events": [
                                        {
                                            "event_id": "$evt-1",
                                            "type": "m.room.message",
                                            "sender": "@alice:test",
                                            "content": {
                                                "msgtype": "m.text",
                                                "body": "hello matrix",
                                            },
                                        }
                                    ]
                                }
                            }
                        }
                    },
                }

            def request1(method, url, headers, payload, timeout):
                urls.append((method, url))
                if method == "GET":
                    return sync_data()
                return {"ok": True}

            hub1 = GatewayHub(
                config,
                handler=lambda text, name, sender: calls.append(text) or f"reply:{text}",
                request_transport=request1,
            )
            self.assertEqual(hub1.poll_matrix_once(timeout=0), 1)
            self.assertEqual(hub1._matrix_since, "batch-9")

            def request2(method, url, headers, payload, timeout):
                urls.append((method, url))
                if method == "GET":
                    return sync_data()
                return {"ok": True}

            hub2 = GatewayHub(
                config,
                handler=lambda text, name, sender: calls.append(text) or "second",
                request_transport=request2,
            )
            self.assertEqual(hub2._matrix_since, "batch-9")
            self.assertEqual(hub2.poll_matrix_once(timeout=0), 0)
            get_url = next(url for method, url in reversed(urls) if method == "GET")
            self.assertIn("since=batch-9", get_url)
            self.assertEqual(calls, ["hello matrix"])
            self.assertTrue(hub2.status()["durability"]["matrix_resume_token"])

    def test_telegram_offset_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "gateway_state.json"
            config = {
                "gateway": {
                    "state_file": str(state),
                    "channels": {
                        "telegram": {
                            "enabled": True,
                            "token": "123:token",
                            "allowed_chat_ids": ["42"],
                            "default_chat_id": "42",
                            "poll": True,
                        }
                    },
                }
            }
            calls1 = []

            def tg1(method, payload):
                calls1.append((method, payload))
                if method == "getUpdates":
                    return {
                        "ok": True,
                        "result": [
                            {
                                "update_id": 7,
                                "message": {"chat": {"id": 42}, "text": "hello tg"},
                            }
                        ],
                    }
                return {"ok": True, "result": []}

            hub1 = GatewayHub(
                config,
                handler=lambda text, channel, sender: f"reply:{text}",
                telegram_transport=tg1,
            )
            self.assertEqual(hub1.poll_telegram_once(timeout=0), 1)
            get_call = next(payload for method, payload in calls1 if method == "getUpdates")
            self.assertEqual(get_call["offset"], 0)

            calls2 = []

            def tg2(method, payload):
                calls2.append((method, payload))
                return {"ok": True, "result": []}

            hub2 = GatewayHub(
                config,
                handler=lambda text, channel, sender: "unused",
                telegram_transport=tg2,
            )
            self.assertEqual(hub2.poll_telegram_once(timeout=0), 0)
            get_call2 = next(payload for method, payload in calls2 if method == "getUpdates")
            self.assertEqual(get_call2["offset"], 8)
            self.assertEqual(
                hub2.status()["durability"]["telegram_offset"], 8
            )


class NewChannelAuditTests(unittest.TestCase):
    def test_web_config_and_scheduler_expose_new_channels(self):
        card = (
            Path(__file__).resolve().parent.parent
            / "web"
            / "src"
            / "components"
            / "MessagingCard.tsx"
        ).read_text(encoding="utf-8")
        for name in ("feishu", "line", "sms", "irc"):
            self.assertIn(f"  {name}: [", card)
        config = json.loads(
            (
                Path(__file__).resolve().parent.parent / "config.example.json"
            ).read_text(encoding="utf-8")
        )
        channels = config["gateway"]["channels"]
        for name in ("feishu", "line", "sms", "irc"):
            self.assertIn(name, channels)
            self.assertFalse(channels[name]["enabled"])
        self.assertIn("state_file", config["gateway"])

        from grid_core.scheduler import ScheduleStore, schedule_slash_command

        with tempfile.TemporaryDirectory() as tmp:
            store = ScheduleStore(
                Path(tmp) / "schedules.json",
                runner=lambda job: "ok",
                now=lambda: 1766000000.0,
            )
            for channel in ("feishu", "line", "sms", "irc"):
                result = schedule_slash_command(
                    store, f"add in 10m | Ping {channel} | {channel} target"
                )
                self.assertIn(f"via {channel}", result)

    def test_audit_flags_new_channels_without_allowlists(self):
        findings = security_audit(
            {
                "gateway": {
                    "channels": {
                        "feishu": {
                            "enabled": True,
                            "webhook_url": "https://open.feishu.test/hook",
                        },
                        "line": {
                            "enabled": True,
                            "channel_access_token": "tok",
                        },
                        "sms": {
                            "enabled": True,
                            "account_sid": "AC",
                            "auth_token": "tok",
                            "from_number": "+15550000",
                        },
                    }
                }
            }
        )
        codes = {finding["code"] for finding in findings}
        for code in ("feishu_no_allowlist", "line_no_allowlist", "sms_no_allowlist"):
            self.assertIn(code, codes)


if __name__ == "__main__":
    unittest.main()
