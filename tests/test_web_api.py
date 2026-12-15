import json
import tempfile
import unittest
from pathlib import Path

import requests

from grid_api import GridAPIServer, ThreadStore
from grid_dna import DnaStore


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"

    @staticmethod
    def fetch_models(backend_type, base_url):
        return ["fake-model"]

    def chat(self, messages, temperature=0.3):
        return "web answer"


class FakeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()
        self.prompts = []

    def process(self, prompt, stream=True, stream_cb=None):
        self.prompts.append(prompt)
        if stream_cb is not None:
            stream_cb("web ")
            stream_cb("answer")
        return "web answer"


class WebClientAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.dist = self.root / "dist"
        (self.dist / "assets").mkdir(parents=True)
        (self.dist / "index.html").write_text(
            "<!doctype html><html><body><div id='root'>GRID DECK</div></body></html>",
            encoding="utf-8",
        )
        (self.dist / "assets" / "app.js").write_text(
            "console.log('grid');", encoding="utf-8"
        )
        (self.dist / "assets" / "app.css").write_text(
            "body{color:#fff}", encoding="utf-8"
        )
        (self.dist / "grid-mark.svg").write_text(
            "<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8"
        )
        self.orch = FakeOrchestrator()
        self.server = GridAPIServer(
            self.orch,
            config={
                "permissions": {"mode": "read_only"},
                "web": {
                    "dist_dir": str(self.dist),
                    "session_ttl_seconds": 600,
                },
                "dna": {
                    "token_file": str(self.root / "dna_token"),
                    "max_turns_per_room": 5,
                    "token_budget_per_room": 100_000,
                },
            },
            token="test-token",
            host="127.0.0.1",
            port=0,
            thread_store=ThreadStore(self.root / "threads.json"),
            dna_store=DnaStore(self.root / "dna"),
            enable_dna_wake=False,
            refs_dir=self.root / "rea",
        )
        self.assertTrue(self.server.start())
        self.base = f"http://127.0.0.1:{self.server.port}"
        self.api = f"{self.base}/api/v1"
        self.headers = {"Authorization": "Bearer test-token"}

    def tearDown(self):
        self.server.stop()
        self.tmp.cleanup()

    def _login(self):
        code = self.server.pairing.status()["code"]
        session = requests.Session()
        response = session.post(
            f"{self.api}/web/session",
            json={"code": code},
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        return session, response

    def test_static_bundle_and_spa_fallback(self):
        root = requests.get(f"{self.base}/", timeout=5)
        self.assertEqual(root.status_code, 200)
        self.assertIn("GRID DECK", root.text)
        self.assertIn("text/html", root.headers.get("Content-Type", ""))
        self.assertIn("default-src 'self'", root.headers.get("Content-Security-Policy", ""))

        app = requests.get(f"{self.base}/app", timeout=5)
        self.assertEqual(app.status_code, 200)
        self.assertIn("GRID DECK", app.text)

        deep = requests.get(f"{self.base}/threads/abc", timeout=5)
        self.assertEqual(deep.status_code, 200)
        self.assertIn("GRID DECK", deep.text)

        script = requests.get(f"{self.base}/assets/app.js", timeout=5)
        self.assertEqual(script.status_code, 200)
        self.assertIn("javascript", script.headers.get("Content-Type", ""))
        self.assertIn("immutable", script.headers.get("Cache-Control", ""))

        css = requests.get(f"{self.base}/assets/app.css", timeout=5)
        self.assertEqual(css.status_code, 200)
        self.assertIn("text/css", css.headers.get("Content-Type", ""))

        missing = requests.get(f"{self.base}/assets/nope.js", timeout=5)
        self.assertEqual(missing.status_code, 404)

        api_unauth = requests.get(f"{self.api}/health", timeout=5)
        self.assertEqual(api_unauth.status_code, 401)

    def test_cookie_session_login_and_origin_checks(self):
        session, response = self._login()
        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("grid_web_session=", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertIn("Max-Age=600", cookie)
        self.assertNotIn("Secure", cookie)

        health = session.get(f"{self.api}/health", timeout=5)
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["model"], "fake-model")

        ok = session.post(
            f"{self.api}/command",
            json={"command": "/help"},
            headers={"Origin": self.base},
            timeout=5,
        )
        self.assertEqual(ok.status_code, 200)
        self.assertIn("/voice", ok.json()["output"])

        bad_origin = session.post(
            f"{self.api}/command",
            json={"command": "/help"},
            headers={"Origin": "http://evil.example"},
            timeout=5,
        )
        self.assertEqual(bad_origin.status_code, 403)

        events_response = session.post(
            f"{self.api}/agent",
            json={
                "threadId": "thr-web",
                "runId": "run-web",
                "messages": [{"id": "m1", "role": "user", "content": "hello"}],
            },
            headers={"Origin": self.base},
            timeout=10,
        )
        self.assertEqual(events_response.status_code, 200)
        self.assertIn("RUN_FINISHED", events_response.text)
        self.assertIn("TEXT_MESSAGE_CONTENT", events_response.text)

    def test_bearer_token_creates_web_session_without_pairing_code(self):
        code_before = self.server.pairing.status()["code"]
        response = requests.post(
            f"{self.api}/web/session",
            headers=self.headers,
            json={},
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["expires_in"], 600)
        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("grid_web_session=", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        value = cookie.split(";", 1)[0].split("=", 1)[1]
        health = requests.get(
            f"{self.api}/health",
            headers={"Cookie": f"grid_web_session={value}"},
            timeout=5,
        )
        self.assertEqual(health.status_code, 200)
        self.assertEqual(self.server.pairing.status()["code"], code_before)
        unauth = requests.post(f"{self.api}/web/session", json={}, timeout=5)
        self.assertEqual(unauth.status_code, 401)
        wrong_bearer = requests.post(
            f"{self.api}/web/session",
            headers={"Authorization": "Bearer wrong"},
            json={},
            timeout=5,
        )
        self.assertEqual(wrong_bearer.status_code, 401)

    def test_login_rejects_bad_or_consumed_code(self):
        code = self.server.pairing.status()["code"]
        wrong = requests.post(
            f"{self.api}/web/session",
            json={"code": "000000" if code != "000000" else "111111"},
            timeout=5,
        )
        self.assertEqual(wrong.status_code, 401)
        good = requests.post(
            f"{self.api}/web/session",
            json={"code": code},
            timeout=5,
        )
        self.assertEqual(good.status_code, 200)
        reused = requests.post(
            f"{self.api}/web/session",
            json={"code": code},
            timeout=5,
        )
        self.assertNotEqual(reused.status_code, 200)

    def test_logout_revokes_session_cookie(self):
        session, response = self._login()
        cookie_header = response.headers.get("Set-Cookie", "")
        cookie_value = cookie_header.split(";", 1)[0].split("=", 1)[1]
        logout = session.post(
            f"{self.api}/web/logout",
            headers={"Origin": self.base},
            timeout=5,
        )
        self.assertEqual(logout.status_code, 200)
        self.assertIn("Max-Age=0", logout.headers.get("Set-Cookie", ""))
        rejected = requests.get(
            f"{self.api}/health",
            headers={"Cookie": f"grid_web_session={cookie_value}"},
            timeout=5,
        )
        self.assertEqual(rejected.status_code, 401)
        self.assertEqual(
            session.get(f"{self.api}/health", timeout=5).status_code,
            401,
        )

    def test_avatar_model_served_and_csp_allows_wasm(self):
        root = requests.get(f"{self.base}/", timeout=5)
        csp = root.headers.get("Content-Security-Policy", "")
        self.assertIn("script-src 'self' 'wasm-unsafe-eval'", csp)
        models = self.dist / "models"
        models.mkdir()
        payload = b"glTF" + b"\x00" * 16
        (models / "grid_avatar.glb").write_bytes(payload)
        glb = requests.get(f"{self.base}/models/grid_avatar.glb", timeout=5)
        self.assertEqual(glb.status_code, 200)
        self.assertEqual(glb.content, payload)
        self.assertIn("model/gltf-binary", glb.headers.get("Content-Type", ""))

    def test_post_json_body_keeps_keepalive_connection_in_sync(self):
        session = requests.Session()
        headers = {**self.headers, "Origin": self.base}
        created = session.post(
            f"{self.api}/dna/rooms",
            json={"title": "Keepalive room"},
            headers=headers,
            timeout=5,
        )
        self.assertEqual(created.status_code, 200)
        room_id = created.json()["room"]["id"]
        archived = session.post(
            f"{self.api}/dna/rooms/{room_id}/archive",
            json={},
            headers=headers,
            timeout=5,
        )
        self.assertEqual(archived.status_code, 200)
        room = session.get(
            f"{self.api}/dna/rooms/{room_id}", headers=self.headers, timeout=5
        )
        self.assertEqual(room.status_code, 200)
        self.assertTrue(room.json()["room"]["archived"])
        life = session.post(
            f"{self.api}/life/pause",
            json={},
            headers=headers,
            timeout=5,
        )
        self.assertIn(life.status_code, (200, 503))
        health = session.get(
            f"{self.api}/health", headers=self.headers, timeout=5
        )
        self.assertEqual(health.status_code, 200)

    def test_bearer_token_still_supported(self):
        response = requests.get(
            f"{self.api}/health", headers=self.headers, timeout=5
        )
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
