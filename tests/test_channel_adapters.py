import hashlib
import hmac
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from grid_core.channels import (
    ChannelAdapter,
    ChannelField,
    get_channel_adapter,
    register_channel,
    unregister_channel,
)
from grid_core.gateway import GatewayError, GatewayHub, parse_channels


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


class CustomDemoAdapter(ChannelAdapter):
    name = "demochannel"
    label = "Demo"
    description = "Test adapter registered through the SDK."
    fields = (
        ChannelField("url", "Outbound URL", "secret", "https://demo.test/hook"),
        ChannelField("allowed_user_ids", "Allowed users", "list", "local"),
        ChannelField("inbound_secret", "Inbound secret", "secret"),
        ChannelField("require_signature", "Require signature", "bool"),
    )
    credential_fields = ("url", "inbound_secret")

    @classmethod
    def config_defaults(cls, raw, config):
        return {"url": str(raw.get("url") or "https://demo.test/hook")}

    def __init__(self, hub, config):
        super().__init__(hub, config)
        self.started = False
        self.stopped = False

    def status(self):
        enabled = bool(self.cfg.get("enabled"))
        configured = bool(self.cfg.get("url") or self.cfg.get("inbound_secret"))
        can_send = bool(enabled and self.cfg.get("url"))
        can_receive = bool(
            enabled
            and self.cfg.get("allowed_user_ids")
            and (self.cfg.get("inbound_secret") or not self.cfg.get("require_signature"))
        )
        return self.status_payload(
            configured=configured,
            can_send=can_send,
            can_receive=can_receive,
            details={
                "url": bool(self.cfg.get("url")),
                "allowed_user_ids": len(self.cfg.get("allowed_user_ids") or []),
            },
        )

    def send(self, parts, recipient=""):
        for part in parts:
            self.hub._transport(
                str(self.cfg.get("url")),
                {"text": part, "source": "demo"},
                15.0,
            )
        return {
            "ok": True,
            "channel": self.name,
            "recipient": recipient,
            "messages": len(parts),
        }

    def handle_inbound(self, payload, headers, raw_body=b""):
        sender = str(payload.get("sender") or "").strip()
        allowed = self.cfg.get("allowed_user_ids") or []
        if sender not in allowed:
            return 403, {"ok": False, "error": "not allowed"}
        reply = self.hub.handle_text(self.name, sender, str(payload.get("text") or ""))
        return 200, {"ok": True, "reply": reply}

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


class ChannelAdapterSDKTests(unittest.TestCase):
    def tearDown(self):
        unregister_channel("demochannel")

    def test_builtin_adapter_schema_and_status_redaction(self):
        self.assertIsNotNone(get_channel_adapter("homeassistant"))
        self.assertIsNotNone(get_channel_adapter("imessage"))
        self.assertIsNotNone(get_channel_adapter("googlechat"))
        hub = GatewayHub(base_channels())
        status = hub.status()
        self.assertEqual(
            set(status["channel_schema"]),
            {"homeassistant", "imessage", "googlechat", "feishu", "line", "sms", "irc"},
        )
        schema = status["channel_schema"]["homeassistant"]
        self.assertIn("base_url", [f["key"] for f in schema["fields"]])
        self.assertTrue(
            next(f for f in schema["fields"] if f["key"] == "access_token")["secret"]
        )
        for name in ("homeassistant", "imessage", "googlechat"):
            self.assertIn(name, status["channels"])
            self.assertFalse(status["channels"][name]["enabled"])

    def test_new_channels_require_signatures_and_reject_when_disabled(self):
        channels = parse_channels(
            base_channels(
                homeassistant={
                    "base_url": "http://ha.test",
                    "access_token": "tok",
                    "inbound_secret": "ha-shh",
                },
                imessage={
                    "api_url": "http://bridge.test",
                    "password": "pw",
                    "inbound_secret": "im-shh",
                },
                googlechat={
                    "webhook_url": "https://chat.googleapis.com/x",
                    "verification_token": "vt",
                    "inbound_secret": "gc-shh",
                },
            )
        )
        for name in ("homeassistant", "imessage", "googlechat"):
            self.assertTrue(channels[name]["enabled"], name)
            self.assertTrue(channels[name]["require_signature"], name)

        hub = GatewayHub(
            base_channels(
                homeassistant={
                    "enabled": False,
                    "base_url": "http://ha.test",
                    "access_token": "tok",
                    "allowed_user_ids": ["alice"],
                    "inbound_secret": "ha-shh",
                    "require_signature": False,
                },
                imessage={
                    "enabled": False,
                    "api_url": "http://bridge.test",
                    "password": "pw",
                    "allowed_user_ids": ["+15551234567"],
                    "inbound_secret": "im-shh",
                    "require_signature": False,
                },
                googlechat={
                    "enabled": False,
                    "webhook_url": "https://chat.googleapis.com/x",
                    "allowed_user_ids": ["users/1"],
                    "inbound_secret": "gc-shh",
                    "require_signature": False,
                },
            ),
            handler=lambda text, channel, sender: "ok",
        )
        secrets = {
            "homeassistant": "ha-shh",
            "imessage": "im-shh",
            "googlechat": "gc-shh",
        }
        for name, secret in secrets.items():
            code, payload = hub.process_inbound(
                name,
                {"sender": "alice", "text": "hi"},
                {"X-Grid-Gateway-Secret": secret},
            )
            self.assertEqual(code, 403, name)
            self.assertIn("disabled", payload["error"])
            with self.assertRaises(GatewayError):
                hub.send(name, "hi")

    def test_security_audit_flags_new_channels_without_allowlists(self):
        from grid_core.ops import security_audit

        findings = security_audit(
            {
                "gateway": {
                    "channels": {
                        "homeassistant": {
                            "enabled": True,
                            "base_url": "http://ha.test",
                            "access_token": "tok",
                        },
                        "imessage": {
                            "enabled": True,
                            "api_url": "http://bridge.test",
                            "password": "pw",
                        },
                        "googlechat": {
                            "enabled": True,
                            "webhook_url": "https://chat.googleapis.com/x",
                            "verification_token": "vt",
                        },
                    }
                }
            }
        )
        codes = {finding["code"] for finding in findings}
        for code in (
            "homeassistant_no_allowlist",
            "imessage_no_allowlist",
            "googlechat_no_allowlist",
        ):
            self.assertIn(code, codes)

    def test_custom_adapter_registration_parse_status_send_and_inbound(self):
        register_channel(CustomDemoAdapter)
        try:
            channels = parse_channels(
                base_channels(
                    demochannel={
                        "enabled": True,
                        "allowed_user_ids": "local, other",
                        "inbound_secret": "demo-shh",
                    }
                )
            )
            self.assertIn("demochannel", channels)
            self.assertEqual(channels["demochannel"]["allowed_user_ids"], ["local", "other"])
            sent = []
            hub = GatewayHub(
                base_channels(
                    demochannel={
                        "enabled": True,
                        "allowed_user_ids": ["local"],
                        "inbound_secret": "demo-shh",
                    }
                ),
                handler=lambda text, channel, sender: f"{channel}:{sender}:{text}",
                transport=lambda url, payload, timeout: sent.append((url, payload)) or {"ok": True},
            )
            status = hub.status()["channels"]["demochannel"]
            self.assertTrue(status["can_send"])
            self.assertTrue(status["can_receive"])
            result = hub.send("demochannel", "hello")
            self.assertEqual(result["channel"], "demochannel")
            self.assertEqual(sent[0][0], "https://demo.test/hook")
            self.assertEqual(sent[0][1]["text"], "hello")
            code, payload = hub.process_inbound(
                "demochannel",
                {"sender": "local", "text": "hi"},
                {"X-Grid-Gateway-Secret": "demo-shh"},
            )
            self.assertEqual(code, 200)
            self.assertEqual(payload["reply"], "demochannel:local:hi")
            code, _ = hub.process_inbound(
                "demochannel",
                {"sender": "mallory", "text": "hi"},
                {"X-Grid-Gateway-Secret": "demo-shh"},
            )
            self.assertEqual(code, 403)
            hub.start()
            self.assertTrue(hub._adapters["demochannel"].started)
            hub.stop()
            self.assertTrue(hub._adapters["demochannel"].stopped)
        finally:
            unregister_channel("demochannel")


class HomeAssistantAdapterTests(unittest.TestCase):
    def _hub(self, **channel):
        self.requests = []
        self.posts = []

        def request(method, url, headers, payload, timeout):
            self.requests.append(
                {
                    "method": method,
                    "url": url,
                    "headers": headers,
                    "payload": payload,
                }
            )
            return {"ok": True}

        def post(url, payload, timeout):
            self.posts.append((url, payload))
            return {"ok": True}

        return GatewayHub(
            base_channels(
                homeassistant={
                    "enabled": True,
                    "base_url": "http://ha.test:8123/",
                    "access_token": "ha-token",
                    "notify_service": "notify.mobile_app_phone",
                    "default_title": "GRID",
                    "allowed_user_ids": ["alice"],
                    "allowed_entity_ids": ["automation.front_door"],
                    "require_signature": False,
                    "inbound_secret": "ha-shh",
                    **channel,
                }
            ),
            handler=lambda text, channel, sender: f"{channel}:{sender}:{text}",
            transport=post,
            request_transport=request,
        )

    def test_parse_defaults_status_and_redaction(self):
        channels = parse_channels(
            base_channels(homeassistant={"base_url": "http://ha.test", "access_token": "tok"})
        )
        self.assertEqual(channels["homeassistant"]["notify_service"], "notify.notify")
        self.assertTrue(channels["homeassistant"]["require_signature"])
        hub = self._hub()
        status = hub.status()
        text = json.dumps(status)
        for secret in ("ha-token", "ha-shh", "ha.test"):
            self.assertNotIn(secret, text)
        info = status["channels"]["homeassistant"]
        self.assertTrue(info["can_send"])
        self.assertTrue(info["can_receive"])

    def test_send_calls_notify_service(self):
        hub = self._hub()
        result = hub.send("homeassistant", "door opened")
        self.assertEqual(result["recipient"], "notify.mobile_app_phone")
        call = self.requests[-1]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(
            call["url"],
            "http://ha.test:8123/api/services/notify/mobile_app_phone",
        )
        self.assertEqual(call["headers"]["Authorization"], "Bearer ha-token")
        self.assertEqual(
            call["payload"], {"message": "door opened", "title": "GRID"}
        )

    def test_inbound_allowlists_reply_and_signature_verification(self):
        hub = self._hub()
        payload = {
            "sender": "alice",
            "entity_id": "automation.front_door",
            "text": "front door opened",
        }
        code, result = hub.process_inbound(
            "homeassistant",
            payload,
            {"X-Grid-Gateway-Secret": "ha-shh"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(
            result["reply"], "homeassistant:alice:front door opened"
        )
        self.assertTrue(result["delivered"])
        self.assertEqual(
            self.requests[-1]["payload"]["message"],
            "homeassistant:alice:front door opened",
        )
        code, _ = hub.process_inbound(
            "homeassistant",
            {**payload, "sender": "mallory"},
            {"X-Grid-Gateway-Secret": "ha-shh"},
        )
        self.assertEqual(code, 403)
        code, _ = hub.process_inbound(
            "homeassistant",
            {**payload, "entity_id": "automation.other"},
            {"X-Grid-Gateway-Secret": "ha-shh"},
        )
        self.assertEqual(code, 403)

        signed_hub = self._hub(
            inbound_secret="",
            signing_secret="ha-signing",
            require_signature=True,
        )
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        ts = str(int(time.time()))
        sig = hmac.new(
            b"ha-signing", ts.encode() + b"." + raw, hashlib.sha256
        ).hexdigest()
        code, _ = signed_hub.process_inbound(
            "homeassistant",
            payload,
            {
                "X-Grid-Gateway-Timestamp": ts,
                "X-Grid-Gateway-Signature": sig,
            },
            raw_body=raw,
        )
        self.assertEqual(code, 200)
        code, _ = signed_hub.process_inbound(
            "homeassistant",
            payload,
            {"X-Grid-Gateway-Secret": "ha-shh"},
        )
        self.assertEqual(code, 403)


class IMessageAdapterTests(unittest.TestCase):
    def _hub(self, **channel):
        self.requests = []

        def request(method, url, headers, payload, timeout):
            self.requests.append(
                {
                    "method": method,
                    "url": url,
                    "headers": headers,
                    "payload": payload,
                }
            )
            return {"ok": True}

        return GatewayHub(
            base_channels(
                imessage={
                    "enabled": True,
                    "api_url": "http://bridge.test:1234/",
                    "password": "bridge-pass",
                    "default_recipient": "iMessage;-;+15551234567",
                    "allowed_user_ids": ["+15551234567"],
                    "require_signature": False,
                    "inbound_secret": "im-shh",
                    **channel,
                }
            ),
            handler=lambda text, channel, sender: f"{channel}:{sender}:{text}",
            request_transport=request,
        )

    def test_send_uses_bluebubbles_text_api(self):
        hub = self._hub()
        result = hub.send("imessage", "hello imessage")
        self.assertEqual(result["recipient"], "iMessage;-;+15551234567")
        call = self.requests[-1]
        self.assertEqual(call["method"], "POST")
        self.assertIn("/api/v1/message/text?", call["url"])
        self.assertIn("password=bridge-pass", call["url"])
        self.assertEqual(
            call["payload"]["chatGuid"], "iMessage;-;+15551234567"
        )
        self.assertEqual(call["payload"]["message"], "hello imessage")
        with self.assertRaises(GatewayError):
            hub.send("imessage", "nope", recipient="+19999999999")

    def test_inbound_bridge_payload_ignores_self_and_delivers_reply(self):
        hub = self._hub()
        bridge_payload = {
            "type": "new-message",
            "data": {
                "guid": "m1",
                "text": "hi from iphone",
                "handle": {"address": "+15551234567"},
                "chats": [{"guid": "iMessage;-;+15551234567"}],
                "isFromMe": False,
            },
        }
        code, result = hub.process_inbound(
            "imessage",
            bridge_payload,
            {"X-Grid-Gateway-Secret": "im-shh"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(
            result["reply"],
            "imessage:+15551234567:hi from iphone",
        )
        self.assertTrue(result["delivered"])
        self.assertEqual(
            self.requests[-1]["payload"]["chatGuid"],
            "iMessage;-;+15551234567",
        )
        own = json.loads(json.dumps(bridge_payload))
        own["data"]["isFromMe"] = True
        code, result = hub.process_inbound(
            "imessage", own, {"X-Grid-Gateway-Secret": "im-shh"}
        )
        self.assertEqual(code, 200)
        self.assertTrue(result["ignored"])
        blocked = json.loads(json.dumps(bridge_payload))
        blocked["data"]["handle"]["address"] = "+19999999999"
        code, _ = hub.process_inbound(
            "imessage", blocked, {"X-Grid-Gateway-Secret": "im-shh"}
        )
        self.assertEqual(code, 403)


class GoogleChatAdapterTests(unittest.TestCase):
    def _hub(self, **channel):
        self.posts = []

        def post(url, payload, timeout):
            self.posts.append((url, payload))
            return {"ok": True}

        return GatewayHub(
            base_channels(
                googlechat={
                    "enabled": True,
                    "webhook_url": "https://chat.googleapis.com/v1/spaces/S/messages?key=k",
                    "verification_token": "chat-token",
                    "allowed_user_ids": ["users/123"],
                    "allowed_space_ids": ["spaces/S"],
                    "require_signature": False,
                    "inbound_secret": "chat-shh",
                    **channel,
                }
            ),
            handler=lambda text, channel, sender: f"{channel}:{sender}:{text}",
            transport=post,
        )

    def test_send_google_chat_webhook(self):
        hub = self._hub()
        result = hub.send("googlechat", "hello chat")
        self.assertEqual(result["messages"], 1)
        self.assertEqual(
            self.posts[-1], ("https://chat.googleapis.com/v1/spaces/S/messages?key=k", {"text": "hello chat"})
        )

    def test_inbound_verifies_bearer_token_and_allowlists(self):
        hub = self._hub()
        payload = {
            "type": "MESSAGE",
            "message": {"text": "<users/999> @GRID status please"},
            "user": {"name": "users/123", "email": "alice@example.com"},
            "space": {"name": "spaces/S"},
        }
        code, result = hub.process_inbound(
            "googlechat",
            payload,
            {"Authorization": "Bearer chat-token"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(
            result["reply"], "googlechat:users/123:@GRID status please"
        )
        self.assertTrue(result["delivered"])
        self.assertEqual(
            self.posts[-1][1],
            {"text": "googlechat:users/123:@GRID status please"},
        )
        code, _ = hub.process_inbound(
            "googlechat", payload, {"Authorization": "Bearer wrong"}
        )
        self.assertEqual(code, 403)
        bad_user = json.loads(json.dumps(payload))
        bad_user["user"] = {"name": "users/999"}
        code, _ = hub.process_inbound(
            "googlechat",
            bad_user,
            {"X-Grid-Gateway-Secret": "chat-shh"},
        )
        self.assertEqual(code, 403)
        bad_space = json.loads(json.dumps(payload))
        bad_space["space"] = {"name": "spaces/OTHER"}
        code, _ = hub.process_inbound(
            "googlechat",
            bad_space,
            {"X-Grid-Gateway-Secret": "chat-shh"},
        )
        self.assertEqual(code, 403)
        code, _ = hub.process_inbound(
            "googlechat",
            payload,
            {"X-Grid-Gateway-Secret": "chat-shh"},
        )
        self.assertEqual(code, 200)

    def test_require_signature_ignores_static_verification_token(self):
        hub = self._hub(
            verification_token="chat-token",
            inbound_secret="",
            signing_secret="chat-signing",
            require_signature=True,
        )
        payload = {
            "type": "MESSAGE",
            "message": {"text": "hello"},
            "user": {"name": "users/123"},
            "space": {"name": "spaces/S"},
        }
        code, _ = hub.process_inbound(
            "googlechat", payload, {"Authorization": "Bearer chat-token"}
        )
        self.assertEqual(code, 403)
        raw = json.dumps(
            {"token": "chat-token", **payload}, separators=(",", ":")
        ).encode("utf-8")
        ts = str(int(time.time()))
        sig = hmac.new(
            b"chat-signing", ts.encode() + b"." + raw, hashlib.sha256
        ).hexdigest()
        code, result = hub.process_inbound(
            "googlechat",
            payload,
            {
                "X-Grid-Gateway-Timestamp": ts,
                "X-Grid-Gateway-Signature": sig,
            },
            raw_body=raw,
        )
        self.assertEqual(code, 200)
        self.assertEqual(result["reply"], "googlechat:users/123:hello")


if __name__ == "__main__":
    unittest.main()
