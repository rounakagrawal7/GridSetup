import json
import unittest

from grid_core.gateway import GatewayError, GatewayHub, parse_channels


def base_config():
    return {
        "gateway": {
            "channels": {
                "telegram": {
                    "enabled": True,
                    "token": "123:test-token",
                    "allowed_chat_ids": ["42"],
                    "default_chat_id": "42",
                },
                "slack": {
                    "enabled": True,
                    "webhook_url": "https://hooks.slack.test/services/abc",
                    "inbound_secret": "slack-shh",
                    "allowed_user_ids": ["U1"],
                    "allowed_channel_ids": ["C1"],
                },
                "discord": {
                    "enabled": True,
                    "webhook_url": "https://discord.test/api/webhooks/1/abc",
                    "inbound_secret": "discord-shh",
                    "allowed_user_ids": ["D1"],
                    "allowed_channel_ids": ["DC1"],
                },
                "webhook": {
                    "enabled": True,
                    "url": "https://bridge.test/hook",
                    "inbound_secret": "hook-shh",
                    "allowed_user_ids": ["local"],
                },
            }
        }
    }


class GatewayTests(unittest.TestCase):
    def test_parse_channels_honors_legacy_telegram_fields(self):
        channels = parse_channels(
            {
                "telegram_bot_token": "123:legacy",
                "telegram_chat_id": "99",
            }
        )
        telegram = channels["telegram"]
        self.assertTrue(telegram["enabled"])
        self.assertEqual(telegram["token"], "123:legacy")
        self.assertEqual(telegram["allowed_chat_ids"], ["99"])
        self.assertEqual(telegram["default_chat_id"], "99")

    def test_parse_channels_disabled_stays_disabled(self):
        config = base_config()
        config["gateway"]["channels"]["slack"]["enabled"] = False
        channels = parse_channels(config)
        self.assertFalse(channels["slack"]["enabled"])

    def test_status_never_exposes_secrets(self):
        hub = GatewayHub(base_config())
        status = hub.status()
        text = json.dumps(status)
        for secret in (
            "123:test-token",
            "hooks.slack.test",
            "discord.test",
            "bridge.test",
            "slack-shh",
            "discord-shh",
            "hook-shh",
        ):
            self.assertNotIn(secret, text)
        self.assertTrue(status["channels"]["telegram"]["can_send"])
        self.assertEqual(status["send_channels"], ["telegram", "slack", "discord", "webhook"])

    def test_send_slack_discord_and_webhook_payloads(self):
        sent = []

        def transport(url, payload, timeout):
            sent.append((url, payload))
            return {"ok": True}

        hub = GatewayHub(base_config(), transport=transport)
        self.assertEqual(hub.send("slack", "hello slack")["recipient"], "")
        self.assertEqual(hub.send("discord", "hello discord")["channel"], "discord")
        hub.send("webhook", "hello hook", recipient="local")
        self.assertEqual(sent[0][1], {"text": "hello slack"})
        self.assertEqual(sent[1][1], {"content": "hello discord"})
        self.assertEqual(sent[2][1]["text"], "hello hook")
        self.assertEqual(sent[2][1]["source"], "grid")

    def test_send_rejects_disabled_channel(self):
        config = base_config()
        config["gateway"]["channels"]["slack"]["enabled"] = False
        hub = GatewayHub(config, transport=lambda *a: {"ok": True})
        with self.assertRaises(GatewayError):
            hub.send("slack", "nope")
        with self.assertRaises(GatewayError):
            hub.send("unknown", "nope")
        with self.assertRaises(GatewayError):
            hub.send("webhook", "   ")

    def test_telegram_send_enforces_allowlist(self):
        calls = []

        def tg_transport(method, payload):
            calls.append((method, payload))
            return {"ok": True, "result": []}

        hub = GatewayHub(base_config(), telegram_transport=tg_transport)
        result = hub.send("telegram", "hello telegram")
        self.assertEqual(result["recipient"], "42")
        self.assertEqual(calls[0][0], "sendMessage")
        self.assertEqual(calls[0][1]["chat_id"], "42")
        with self.assertRaises(GatewayError):
            hub.send("telegram", "hello", recipient="999")

    def test_telegram_polling_dispatches_and_replies(self):
        calls = []
        updates = [
            {
                "update_id": 1,
                "message": {
                    "chat": {"id": 42},
                    "text": "hello bot",
                },
            }
        ]

        def tg_transport(method, payload):
            calls.append((method, payload))
            if method == "getUpdates":
                return {"ok": True, "result": updates}
            return {"ok": True, "result": []}

        handled = []

        def handler(text, channel, sender):
            handled.append((text, channel, sender))
            return "reply from grid"

        hub = GatewayHub(
            base_config(), handler=handler, telegram_transport=tg_transport
        )
        self.assertEqual(hub.poll_telegram_once(timeout=0), 1)
        self.assertEqual(handled, [("hello bot", "telegram", "telegram")])
        send_calls = [call for call in calls if call[0] == "sendMessage"]
        self.assertEqual(send_calls[0][1]["text"], "reply from grid")

    def test_slash_commands(self):
        hub = GatewayHub(base_config(), handler=lambda *a: "agent reply")
        self.assertIn("GRID is online", hub.handle_text("telegram", "42", "/help"))
        self.assertIn("Started a new conversation", hub.handle_text("telegram", "42", "/new"))
        self.assertIn("no message handler", GatewayHub(base_config()).handle_text("webhook", "local", "hi"))

    def test_inbound_webhook_requires_secret_and_allowlist(self):
        hub = GatewayHub(base_config(), handler=lambda text, channel, sender: f"{channel}:{sender}:{text}")
        code, payload = hub.process_inbound("webhook", {"sender": "local", "text": "hi"}, {})
        self.assertEqual(code, 403)
        self.assertFalse(payload["ok"])
        code, payload = hub.process_inbound(
            "webhook",
            {"sender": "local", "text": "hi"},
            {"X-Grid-Gateway-Secret": "wrong"},
        )
        self.assertEqual(code, 403)
        code, payload = hub.process_inbound(
            "webhook",
            {"sender": "someone", "text": "hi"},
            {"X-Grid-Gateway-Secret": "hook-shh"},
        )
        self.assertEqual(code, 403)
        code, payload = hub.process_inbound(
            "webhook",
            {"sender": "local", "text": "hello"},
            {"X-Grid-Gateway-Secret": "hook-shh"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(payload["reply"], "webhook:local:hello")

    def test_slack_url_verification_and_event_callback(self):
        sent = []
        hub = GatewayHub(
            base_config(),
            handler=lambda text, channel, sender: f"echo {text}",
            transport=lambda url, payload, timeout: sent.append(payload) or {"ok": True},
        )
        code, payload = hub.process_inbound(
            "slack",
            {"type": "url_verification", "challenge": "abc123", "token": "slack-verify"},
            {},
        )
        self.assertEqual(code, 403)
        config = base_config()
        config["gateway"]["channels"]["slack"]["verification_token"] = "slack-verify"
        hub = GatewayHub(
            config,
            handler=lambda text, channel, sender: f"echo {text}",
            transport=lambda url, payload, timeout: sent.append(payload) or {"ok": True},
        )
        code, payload = hub.process_inbound(
            "slack",
            {"type": "url_verification", "challenge": "abc123", "token": "slack-verify"},
            {},
        )
        self.assertEqual(code, 200)
        self.assertEqual(payload["challenge"], "abc123")
        code, payload = hub.process_inbound(
            "slack",
            {
                "type": "event_callback",
                "token": "slack-verify",
                "event": {
                    "type": "app_mention",
                    "user": "U1",
                    "channel": "C1",
                    "text": "<@UBOT> status please",
                },
            },
            {},
        )
        self.assertEqual(code, 200)
        self.assertEqual(payload["reply"], "echo status please")
        self.assertTrue(payload["delivered"])
        self.assertEqual(sent[0], {"text": "echo status please"})

    def test_discord_inbound(self):
        sent = []
        hub = GatewayHub(
            base_config(),
            handler=lambda text, channel, sender: f"echo {text}",
            transport=lambda url, payload, timeout: sent.append(payload) or {"ok": True},
        )
        code, payload = hub.process_inbound(
            "discord",
            {"user_id": "D1", "channel_id": "DC1", "content": "ping"},
            {"X-Grid-Gateway-Secret": "discord-shh"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(payload["reply"], "echo ping")
        self.assertEqual(sent[0], {"content": "echo ping"})
        code, _payload = hub.process_inbound(
            "discord",
            {"user_id": "other", "channel_id": "DC1", "content": "ping"},
            {"X-Grid-Gateway-Secret": "discord-shh"},
        )
        self.assertEqual(code, 403)

    def test_reload_applies_new_channel_config(self):
        hub = GatewayHub(base_config())
        self.assertTrue(hub.status()["channels"]["slack"]["can_send"])
        config = base_config()
        config["gateway"]["channels"]["slack"]["enabled"] = False
        hub.reload(config)
        self.assertFalse(hub.status()["channels"]["slack"]["can_send"])


if __name__ == "__main__":
    unittest.main()
