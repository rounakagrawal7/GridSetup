import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import requests

from grid_api import GridAPIServer, ThreadStore
from grid_core.updater import current_version
from grid_dna import DnaStore


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"

    @staticmethod
    def fetch_models(backend_type, base_url):
        return ["fake-model"]


class FakeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()
        self.prompts = []

    def process(self, prompt, stream=True, stream_cb=None):
        self.prompts.append(prompt)
        return f"echo: {prompt}"


class GatewayAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config_path = self.root / "config.json"
        config = {
            "permissions": {"mode": "read_only"},
            "api": {"canvas_file": str(self.root / "canvas.json")},
            "dna": {
                "token_file": str(self.root / "dna_token"),
                "max_turns_per_room": 5,
                "token_budget_per_room": 100_000,
            },
            "gateway": {
                "channels": {
                    "webhook": {
                        "enabled": True,
                        "url": "https://bridge.test/hook",
                        "inbound_secret": "hook-shh",
                        "allowed_user_ids": ["local"],
                    },
                    "slack": {
                        "enabled": False,
                        "webhook_url": "",
                        "inbound_secret": "",
                        "allowed_user_ids": [],
                        "allowed_channel_ids": [],
                    },
                }
            },
            "scheduler": {
                "enabled": True,
                "store_file": str(self.root / "schedules.json"),
                "poll_interval_seconds": 0.5,
            },
            "updates": {
                "enabled": True,
                "repo": "rounakagrawal7/GridSetup",
                "download_dir": str(self.root / "updates"),
                "root": str(self.root / "runtime"),
            },
        }
        self.config = config
        self.config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
        self.orch = FakeOrchestrator()
        self.server = GridAPIServer(
            self.orch,
            config=config,
            token="test-token",
            host="127.0.0.1",
            port=0,
            thread_store=ThreadStore(self.root / "threads.json"),
            dna_store=DnaStore(self.root / "dna"),
            enable_dna_wake=False,
            refs_dir=self.root / "rea",
            config_path=self.config_path,
        )
        self.assertTrue(self.server.start())
        self.base = f"http://127.0.0.1:{self.server.port}/api/v1"
        self.headers = {"Authorization": "Bearer test-token"}

    def tearDown(self):
        self.server.stop()
        self.tmp.cleanup()

    def test_gateway_status_and_channel_update_persist(self):
        response = requests.get(f"{self.base}/gateway", headers=self.headers, timeout=5)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["channels"]["webhook"]["can_send"])
        for secret in ("hook-shh", "bridge.test", "https://bridge.test/hook"):
            self.assertNotIn(secret, response.text)

        response = requests.post(
            f"{self.base}/gateway/channel",
            json={
                "channel": "slack",
                "webhook_url": "https://hooks.slack.com/services/T/B/X",
                "allowed_user_ids": ["U1"],
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["channels"]["slack"]["can_send"])
        self.assertTrue(payload["channels"]["slack"]["enabled"])
        self.assertNotIn("hooks.slack.com", response.text)
        saved = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(
            saved["gateway"]["channels"]["slack"]["webhook_url"],
            "https://hooks.slack.com/services/T/B/X",
        )
        self.assertEqual(
            saved["gateway"]["channels"]["slack"]["allowed_user_ids"], ["U1"]
        )

        bad = requests.post(
            f"{self.base}/gateway/channel",
            json={"channel": "nope"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(bad.status_code, 400)
        bad_field = requests.post(
            f"{self.base}/gateway/channel",
            json={"channel": "slack", "not_a_field": "x"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(bad_field.status_code, 400)

    def test_new_channel_config_and_whatsapp_verification(self):
        response = requests.post(
            f"{self.base}/gateway/channel",
            json={
                "channel": "whatsapp",
                "access_token": "wa-secret-token",
                "phone_number_id": "123456",
                "verify_token": "verify-me",
                "inbound_secret": "wa-inbound-secret",
                "allowed_user_ids": ["15550001111"],
                "default_recipient": "15550001111",
                "enabled": True,
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["channels"]["whatsapp"]["can_send"])
        self.assertTrue(payload["channels"]["whatsapp"]["can_receive"])
        self.assertNotIn("wa-secret-token", response.text)
        self.assertNotIn("wa-inbound-secret", response.text)
        saved = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(
            saved["gateway"]["channels"]["whatsapp"]["phone_number_id"], "123456"
        )
        # Meta-style GET webhook verification works without a bearer token.
        verify = requests.get(
            f"{self.base}/gateway/inbound/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "verify-me",
                "hub.challenge": "challenge-123",
            },
            timeout=5,
        )
        self.assertEqual(verify.status_code, 200)
        self.assertEqual(verify.text, "challenge-123")
        bad = requests.get(
            f"{self.base}/gateway/inbound/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong",
                "hub.challenge": "x",
            },
            timeout=5,
        )
        self.assertEqual(bad.status_code, 403)
        # Inbound WhatsApp message is authenticated by the channel secret.
        self.server.gateway._request = lambda *a, **k: {"ok": True}
        inbound = requests.post(
            f"{self.base}/gateway/inbound/whatsapp",
            json={"sender": "15550001111", "text": "hello from whatsapp"},
            headers={"X-Grid-Gateway-Secret": "wa-inbound-secret"},
            timeout=5,
        )
        self.assertEqual(inbound.status_code, 200)
        self.assertEqual(inbound.json()["reply"], "echo: hello from whatsapp")
        self.assertTrue(inbound.json()["delivered"])

    def test_new_channel_adapter_api_config_schema_and_inbound(self):
        status = requests.get(
            f"{self.base}/gateway", headers=self.headers, timeout=5
        ).json()
        for name in ("homeassistant", "imessage", "googlechat"):
            self.assertIn(name, status["channel_schema"])
            self.assertIn(name, status["channels"])

        home = requests.post(
            f"{self.base}/gateway/channel",
            json={
                "channel": "homeassistant",
                "enabled": True,
                "base_url": "http://ha.test:8123",
                "access_token": "ha-secret-token",
                "notify_service": "notify.mobile_app_phone",
                "default_title": "GRID",
                "allowed_user_ids": ["alice"],
                "allowed_entity_ids": ["automation.front_door"],
                "inbound_secret": "ha-inbound-secret",
                "require_signature": False,
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(home.status_code, 200)
        payload = home.json()
        self.assertTrue(payload["channels"]["homeassistant"]["can_send"])
        self.assertTrue(payload["channels"]["homeassistant"]["can_receive"])
        for secret in (
            "ha-secret-token",
            "ha-inbound-secret",
            "ha.test",
        ):
            self.assertNotIn(secret, home.text)
        saved = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(
            saved["gateway"]["channels"]["homeassistant"]["notify_service"],
            "notify.mobile_app_phone",
        )
        self.assertEqual(
            saved["gateway"]["channels"]["homeassistant"]["allowed_entity_ids"],
            ["automation.front_door"],
        )

        calls = []

        def fake_request(method, url, headers, payload, timeout):
            calls.append((method, url, headers, payload))
            return {"ok": True}

        self.server.gateway._request = fake_request
        inbound = requests.post(
            f"{self.base}/gateway/inbound/homeassistant",
            json={
                "sender": "alice",
                "entity_id": "automation.front_door",
                "text": "front door opened",
            },
            headers={"X-Grid-Gateway-Secret": "ha-inbound-secret"},
            timeout=5,
        )
        self.assertEqual(inbound.status_code, 200)
        self.assertEqual(inbound.json()["reply"], "echo: front door opened")
        self.assertTrue(inbound.json()["delivered"])
        self.assertEqual(
            calls[-1][1],
            "http://ha.test:8123/api/services/notify/mobile_app_phone",
        )
        self.assertEqual(calls[-1][2]["Authorization"], "Bearer ha-secret-token")
        self.assertEqual(
            calls[-1][3],
            {"message": "echo: front door opened", "title": "GRID"},
        )

        imessage = requests.post(
            f"{self.base}/gateway/channel",
            json={
                "channel": "imessage",
                "enabled": True,
                "api_url": "http://bridge.test:1234",
                "password": "bridge-secret",
                "default_recipient": "iMessage;-;+15551234567",
                "allowed_user_ids": ["+15551234567"],
                "inbound_secret": "imessage-inbound",
                "require_signature": False,
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(imessage.status_code, 200)
        self.assertTrue(imessage.json()["channels"]["imessage"]["can_send"])
        self.assertTrue(imessage.json()["channels"]["imessage"]["can_receive"])
        for secret in ("bridge-secret", "imessage-inbound", "bridge.test"):
            self.assertNotIn(secret, imessage.text)

        chat = requests.post(
            f"{self.base}/gateway/channel",
            json={
                "channel": "googlechat",
                "enabled": True,
                "webhook_url": "https://chat.googleapis.com/v1/spaces/S/messages?key=secret",
                "verification_token": "chat-verify-secret",
                "allowed_user_ids": ["users/123"],
                "allowed_space_ids": ["spaces/S"],
                "default_space_id": "spaces/S",
                "inbound_secret": "googlechat-inbound",
                "require_signature": False,
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(chat.status_code, 200)
        self.assertTrue(chat.json()["channels"]["googlechat"]["can_send"])
        self.assertTrue(chat.json()["channels"]["googlechat"]["can_receive"])
        for secret in (
            "chat-verify-secret",
            "googlechat-inbound",
            "spaces/S/messages?key=secret",
        ):
            self.assertNotIn(secret, chat.text)

        sent = []
        self.server.gateway._transport = (
            lambda url, payload, timeout: sent.append((url, payload))
            or {"ok": True}
        )
        reply = requests.post(
            f"{self.base}/gateway/inbound/googlechat",
            json={
                "type": "MESSAGE",
                "message": {"text": "hello chat"},
                "user": {"name": "users/123"},
                "space": {"name": "spaces/S"},
            },
            headers={"Authorization": "Bearer chat-verify-secret"},
            timeout=5,
        )
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json()["reply"], "echo: hello chat")
        self.assertTrue(reply.json()["delivered"])
        self.assertEqual(
            sent[-1][1], {"text": "echo: hello chat"}
        )

    def test_new_channels_form_encoded_sms_inbound_and_durable_state(self):
        status = requests.get(
            f"{self.base}/gateway", headers=self.headers, timeout=5
        ).json()
        for name in ("feishu", "line", "sms", "irc"):
            self.assertIn(name, status["channel_schema"])
            self.assertIn(name, status["channels"])
        self.assertTrue(status["durability"]["persistent"])

        saved = requests.post(
            f"{self.base}/gateway/channel",
            json={
                "channel": "sms",
                "enabled": True,
                "account_sid": "AC-test",
                "auth_token": "twilio-secret",
                "from_number": "+15550000000",
                "default_recipient": "+15551112222",
                "allowed_user_ids": ["+15551112222"],
                "inbound_secret": "sms-inbound-secret",
                "require_signature": False,
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        payload = saved.json()
        self.assertTrue(payload["channels"]["sms"]["can_send"])
        self.assertTrue(payload["channels"]["sms"]["can_receive"])
        for secret in ("AC-test", "twilio-secret", "sms-inbound-secret"):
            self.assertNotIn(secret, saved.text)
        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(
            config["gateway"]["channels"]["sms"]["from_number"], "+15550000000"
        )

        calls = []

        def fake_request(method, url, headers, payload, timeout):
            calls.append((method, url, headers, payload))
            return {"ok": True}

        self.server.gateway._request = fake_request
        form = {
            "From": "+15551112222",
            "Body": "hello from form sms",
            "MessageSid": "SM-form-1",
        }
        inbound = requests.post(
            f"{self.base}/gateway/inbound/sms",
            data=form,
            headers={"X-Grid-Gateway-Secret": "sms-inbound-secret"},
            timeout=5,
        )
        self.assertEqual(inbound.status_code, 200, inbound.text)
        body = inbound.json()
        self.assertEqual(body["reply"], "echo: hello from form sms")
        self.assertTrue(body["delivered"])
        self.assertIn("/2010-04-01/Accounts/AC-test/Messages.json", calls[-1][1])
        self.assertEqual(calls[-1][3]["Body"], "echo: hello from form sms")

        duplicate = requests.post(
            f"{self.base}/gateway/inbound/sms",
            data=form,
            headers={"X-Grid-Gateway-Secret": "sms-inbound-secret"},
            timeout=5,
        )
        self.assertEqual(duplicate.status_code, 200)
        self.assertTrue(duplicate.json().get("duplicate"))
        self.assertEqual(len(calls), 1)

        state_file = self.root / "rea" / "gateway" / "state.json"
        self.assertTrue(state_file.is_file())
        state = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertIn("sms:SM-form-1", state["processed_inbound"])

    def test_gateway_send_and_validation(self):
        sent = []

        def fake_transport(url, payload, timeout):
            sent.append((url, payload))
            return {"ok": True}

        self.server.gateway._transport = fake_transport
        response = requests.post(
            f"{self.base}/gateway/send",
            json={"channel": "webhook", "text": "hello channel"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(sent[0][1]["text"], "hello channel")

        empty = requests.post(
            f"{self.base}/gateway/send",
            json={"channel": "webhook", "text": "  "},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(empty.status_code, 400)
        disabled = requests.post(
            f"{self.base}/gateway/send",
            json={"channel": "slack", "text": "nope"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(disabled.status_code, 400)

    def test_inbound_webhook_bypasses_bearer_but_requires_secret(self):
        url = f"{self.base}/gateway/inbound/webhook"
        rejected = requests.post(
            url, json={"sender": "local", "text": "hello"}, timeout=5
        )
        self.assertEqual(rejected.status_code, 403)
        wrong = requests.post(
            url,
            json={"sender": "local", "text": "hello"},
            headers={"X-Grid-Gateway-Secret": "wrong"},
            timeout=5,
        )
        self.assertEqual(wrong.status_code, 403)
        allowed = requests.post(
            url,
            json={"sender": "local", "text": "hello"},
            headers={"X-Grid-Gateway-Secret": "hook-shh"},
            timeout=5,
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.json()["reply"], "echo: hello")
        unknown = requests.post(
            f"{self.base}/gateway/inbound/nope", json={}, timeout=5
        )
        self.assertEqual(unknown.status_code, 404)

    def test_schedule_lifecycle_and_delivery(self):
        sent = []

        def fake_transport(url, payload, timeout):
            sent.append((url, payload))
            return {"ok": True}

        self.server.gateway._transport = fake_transport
        self.assertEqual(
            self.server.gateway.channels["webhook"].get("url"),
            "https://bridge.test/hook",
        )
        created = requests.post(
            f"{self.base}/schedules",
            json={
                "prompt": "Ping me",
                "when": "in 10m",
                "channel": "webhook",
                "recipient": "local",
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(created.status_code, 200)
        job = created.json()["schedule"]
        self.assertEqual(job["channel"], "webhook")
        self.assertEqual(job["prompt"], "Ping me")

        listed = requests.get(
            f"{self.base}/schedules", headers=self.headers, timeout=5
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["schedules"]), 1)
        self.assertIn("webhook", listed.json()["send_channels"])

        ran = requests.post(
            f"{self.base}/schedules/{job['id']}/run",
            json={"wait": True},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(ran.status_code, 200)
        payload = ran.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["schedule"]["last_result"], "echo: Ping me")
        self.assertEqual(payload["schedule"]["runs"], 1)
        self.assertTrue(payload["schedule"]["completed"])
        self.assertIn("Ping me", sent[0][1]["text"])
        self.assertTrue(sent[0][1]["text"].endswith("echo: Ping me"))

        recurring = requests.post(
            f"{self.base}/schedules",
            json={"prompt": "Hourly check", "when": "every 1h", "channel": "local"},
            headers=self.headers,
            timeout=5,
        ).json()["schedule"]
        paused = requests.post(
            f"{self.base}/schedules/{recurring['id']}/pause",
            json={},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(paused.status_code, 200)
        self.assertFalse(paused.json()["schedule"]["enabled"])
        resumed = requests.post(
            f"{self.base}/schedules/{recurring['id']}/resume",
            json={},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(resumed.status_code, 200)
        self.assertTrue(resumed.json()["schedule"]["enabled"])
        removed = requests.post(
            f"{self.base}/schedules/{recurring['id']}/remove",
            json={},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(removed.status_code, 200)
        self.assertTrue(removed.json()["ok"])

        bad = requests.post(
            f"{self.base}/schedules",
            json={"prompt": "x", "when": "never"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(bad.status_code, 400)
        unknown_channel = requests.post(
            f"{self.base}/schedules",
            json={"prompt": "x", "when": "in 5m", "channel": "nope"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(unknown_channel.status_code, 400)

    def test_due_schedule_executes_with_store_clock(self):
        sent = []
        self.server.gateway._transport = (
            lambda url, payload, timeout: sent.append(payload) or {"ok": True}
        )
        job = self.server.schedules.add(
            "Due task",
            "in 1s",
            channel="webhook",
            now_ts=time.time() - 100,
        )
        self.assertEqual(self.server.schedules.run_due(), 1)
        record = self.server.schedules.get(job["id"])
        self.assertEqual(record["last_result"], "echo: Due task")
        self.assertEqual(record["runs"], 1)
        self.assertIn("Due task", sent[0]["text"])
        self.assertTrue(sent[0]["text"].endswith("echo: Due task"))

    def test_slash_commands_schedule_and_gateway(self):
        response = requests.post(
            f"{self.base}/command",
            json={"command": "/schedule list"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("No scheduled prompts", response.json()["output"])
        added = requests.post(
            f"{self.base}/command",
            json={"command": "/schedule add in 10m | slash task"},
            headers=self.headers,
            timeout=5,
        )
        self.assertIn("Scheduled sch_", added.json()["output"])
        gateway = requests.post(
            f"{self.base}/command",
            json={"command": "/gateway status"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(gateway.status_code, 200)
        output = gateway.json()["output"]
        self.assertIn("Messaging gateway channels", output)
        self.assertNotIn("hook-shh", output)
        self.assertNotIn("bridge.test", output)

    def test_update_endpoints_flow(self):
        health = requests.get(f"{self.base}/health", headers=self.headers, timeout=5)
        self.assertEqual(health.json()["version"], current_version())

        status = requests.get(
            f"{self.base}/update/status", headers=self.headers, timeout=5
        )
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["current"], current_version())
        self.assertTrue(status.json()["enabled"])

        no_download = requests.post(
            f"{self.base}/update/install", json={}, headers=self.headers, timeout=5
        )
        self.assertEqual(no_download.status_code, 400)

        check_result = {
            "ok": True,
            "current": current_version(),
            "latest": "9.9.9",
            "update_available": True,
            "url": "https://github.com/rounakagrawal7/GridSetup/releases/tag/v9.9.9",
            "notes": "Big update",
            "asset": {
                "name": "GRID-Setup-9.9.9.exe",
                "size": 2048,
                "url": "https://github.com/rounakagrawal7/GridSetup/releases/download/v9.9.9/GRID-Setup-9.9.9.exe",
                "digest": "",
            },
        }
        with mock.patch("grid_api.check_for_update", return_value=check_result) as check:
            response = requests.post(
                f"{self.base}/update/check",
                json={},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertTrue(payload["update_available"])
            self.assertEqual(payload["latest"], "9.9.9")
            check.assert_called()

        installer = self.root / "updates" / "GRID-Setup-9.9.9.exe"
        installer.parent.mkdir(parents=True, exist_ok=True)
        installer.write_bytes(b"MZ")

        def fake_download(asset, target, timeout=30):
            self.assertEqual(asset["name"], "GRID-Setup-9.9.9.exe")
            return {
                "ok": True,
                "name": "GRID-Setup-9.9.9.exe",
                "path": str(installer),
                "size": 2,
                "sha256": "f" * 64,
                "digest_verified": True,
            }

        with mock.patch("grid_api.check_for_update", return_value=check_result), mock.patch(
            "grid_api.download_update", side_effect=fake_download
        ):
            response = requests.post(
                f"{self.base}/update/download",
                json={},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(response.status_code, 200)
            downloaded = response.json()["downloaded"]
            self.assertEqual(downloaded["name"], "GRID-Setup-9.9.9.exe")
            self.assertNotIn("path", downloaded)

        self.server.config["updates"]["enabled"] = False
        disabled = requests.post(
            f"{self.base}/update/download", json={}, headers=self.headers, timeout=5
        )
        self.assertEqual(disabled.status_code, 403)
        checked = requests.get(
            f"{self.base}/update/status?check=1", headers=self.headers, timeout=5
        )
        self.assertFalse(checked.json()["ok"])
        self.assertIn("disabled", checked.json()["error"])
        self.server.config["updates"]["enabled"] = True

        with mock.patch(
            "grid_api.schedule_update_install",
            return_value={
                "id": "req-1",
                "helper_pid": 42,
                "request_file": str(self.root / "runtime" / "run" / "update_request.json"),
            },
        ) as schedule:
            response = requests.post(
                f"{self.base}/update/install",
                json={},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(response.status_code, 200)
            install_payload = response.json()
            self.assertTrue(install_payload["started"])
            self.assertTrue(install_payload["stopping"])
            self.assertEqual(install_payload["request_id"], "req-1")
            self.assertIn("Stopping GRID", install_payload["message"])
            schedule.assert_called_once_with(
                installer,
                root=self.root / "runtime",
                version="9.9.9",
            )
        self.assertTrue(self.server.shutdown_event.wait(2.0))

    def test_update_download_when_up_to_date_or_no_asset(self):
        up_to_date = {
            "ok": True,
            "current": current_version(),
            "latest": current_version(),
            "update_available": False,
            "asset": None,
        }
        with mock.patch("grid_api.check_for_update", return_value=up_to_date):
            response = requests.post(
                f"{self.base}/update/download",
                json={},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("up to date", response.json()["error"])
        no_asset = dict(up_to_date, update_available=True, asset=None)
        with mock.patch("grid_api.check_for_update", return_value=no_asset):
            response = requests.post(
                f"{self.base}/update/download",
                json={},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
