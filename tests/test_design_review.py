import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

import requests

import grid_design_review
from grid_core.design_review import (
    DesignReviewError,
    DesignReviewServer,
    DesignReviewStore,
    render_review_page,
)


ROOT = Path(__file__).resolve().parent.parent


def sample_variants():
    return [
        {
            "name": "Compact hero",
            "description": "Tighter headline with one primary action.",
            "notes": "Use in chat-first layout.",
            "html": "<!doctype html><html><body><h1>Compact hero</h1><p>One action.</p></body></html>",
        },
        {
            "name": "<b>Bold hero</b>",
            "description": "Larger statement copy.",
            "html": "<div class='hero'><h1>Bold hero</h1><button>Start</button></div>",
        },
    ]


class DesignReviewStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "refs" / "design_reviews"
        self.store = DesignReviewStore(root=self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_requires_two_to_six_valid_variants(self):
        with self.assertRaises(DesignReviewError):
            self.store.create("Too few", "", [{"name": "One", "html": "<div>1</div>"}])
        too_many = [{"name": f"V{i}", "html": f"<div>{i}</div>"} for i in range(7)]
        with self.assertRaises(DesignReviewError):
            self.store.create("Too many", "", too_many)
        with self.assertRaises(DesignReviewError):
            self.store.create("Empty", "", [{"name": "A", "html": " "}, {"name": "B", "html": "<b>x</b>"}])
        with self.assertRaises(DesignReviewError):
            self.store.create("Bad id", "", [
                {"id": "bad id!", "name": "A", "html": "<div>a</div>"},
                {"name": "B", "html": "<div>b</div>"},
            ])
        with self.assertRaises(DesignReviewError):
            self.store.create("Dup", "", [
                {"id": "v1", "name": "A", "html": "<div>a</div>"},
                {"id": "v1", "name": "B", "html": "<div>b</div>"},
            ])
        oversize = [{"name": "A", "html": "x" * 300_001}, {"name": "B", "html": "<div>b</div>"}]
        with self.assertRaises(DesignReviewError):
            self.store.create("Large", "", oversize)
        with self.assertRaises(DesignReviewError):
            self.store.load("../escape")
        with self.assertRaises(DesignReviewError):
            self.store.require("dr-missing")

    def test_comment_edit_approve_decision_and_lock(self):
        session = self.store.create(
            "Landing hero",
            "Two options for the new hero.",
            sample_variants(),
            context="Web chat-first shell",
        )
        sid = session["id"]
        self.assertRegex(sid, r"^dr-\d{8}-\d{6}-")
        folder = self.root / sid
        self.assertTrue((folder / "session.json").is_file())
        self.assertTrue((folder / "brief.md").is_file())
        self.assertIsNone(self.store.decision(sid))
        self.assertEqual(len(self.store.list()), 1)

        comment = self.store.add_comment(sid, "v1", "Shorten the headline")
        self.assertEqual(comment["id"], "c1")
        self.assertEqual(comment["variant_id"], "v1")
        with self.assertRaises(DesignReviewError):
            self.store.add_comment(sid, "v1", "   ")
        with self.assertRaises(DesignReviewError):
            self.store.add_comment(sid, "missing", "text")

        edited = self.store.edit_variant(
            sid,
            "v1",
            name="Compact hero v2",
            description="Updated description",
            notes="Tighter copy",
            html="<section><h1>Compact hero v2</h1></section>",
        )
        self.assertEqual(edited["revision"], 2)
        self.assertEqual(edited["name"], "Compact hero v2")
        self.assertIn("Compact hero v2", edited["html"])
        with self.assertRaises(DesignReviewError):
            self.store.edit_variant(sid, "v1", html="")
        with self.assertRaises(DesignReviewError):
            self.store.edit_variant(sid, "v1", html="x" * 300_001)

        decision = self.store.approve(sid, "v2", notes="Bold direction wins")
        self.assertEqual(decision["selected_variant"], "v2")
        self.assertEqual(decision["selected"]["name"], "<b>Bold hero</b>")
        self.assertEqual(decision["notes"], "Bold direction wins")
        self.assertEqual(len(decision["comments"]), 1)
        self.assertTrue(decision["selected"]["html_sha256"])
        self.assertTrue((folder / "decision.json").is_file())
        stored = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["selected_variant"], "v2")
        self.assertEqual(self.store.decision(sid)["selected_variant"], "v2")
        self.assertEqual(self.store.require(sid)["status"], "approved")
        # Approval is final: edits/comments/re-approval are refused.
        with self.assertRaises(DesignReviewError):
            self.store.approve(sid, "v1")
        with self.assertRaises(DesignReviewError):
            self.store.edit_variant(sid, "v2", name="Changed")
        with self.assertRaises(DesignReviewError):
            self.store.add_comment(sid, "v2", "late comment")

    def test_rendered_page_escapes_content_and_uses_sandbox(self):
        variants = sample_variants()
        variants[0]["html"] = "<script>alert('xss')</script><div>Safe preview</div>"
        session = self.store.create("XSS <check>", "Brief", variants)
        page = render_review_page(session, "secret-token")
        self.assertIn('sandbox=""', page)
        self.assertIn("&lt;check&gt;", page)
        self.assertIn("&lt;b&gt;Bold hero&lt;/b&gt;", page)
        self.assertIn("Approve selected variant", page)
        self.assertIn("secret-token", page)
        # Inline script is present only inside the iframe target, never as page JS.
        self.assertNotIn("<script>alert('xss')</script><div>Safe preview", page)
        self.assertIn("&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;", page)
        approved = self.store.approve(session["id"], "v1")
        session = self.store.require(session["id"])
        session["decision"] = approved
        approved_page = render_review_page(session, "secret-token")
        self.assertIn("Approved:", approved_page)
        self.assertNotIn("Approve selected variant", approved_page)
        self.assertNotIn("Save edit", approved_page)


class DesignReviewServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "refs" / "design_reviews"
        self.store = DesignReviewStore(root=self.root)
        variants = sample_variants()
        variants[0]["html"] = (
            "<!doctype html><html><body><script>document.body.textContent='bad'</script>"
            "<h1>Variant A</h1></body></html>"
        )
        self.session = self.store.create("Hero review", "Pick one", variants)
        self.sid = self.session["id"]
        self.server = DesignReviewServer(self.store, self.sid, port=0)
        self.server.start()
        self.base = f"http://127.0.0.1:{self.server.bound_port}"
        self.token = self.server.token

    def tearDown(self):
        self.server.stop()
        self.tmp.cleanup()

    def test_loopback_only_enforced(self):
        with self.assertRaises(DesignReviewError):
            DesignReviewServer(self.store, self.sid, host="0.0.0.0", port=0)

    def test_token_required_everywhere_and_preview_sandbox_headers(self):
        self.assertEqual(requests.get(f"{self.base}/", timeout=5).status_code, 401)
        self.assertEqual(
            requests.get(f"{self.base}/?token=wrong", timeout=5).status_code, 401
        )
        self.assertEqual(
            requests.get(f"{self.base}/preview/{self.sid}/v1", timeout=5).status_code,
            401,
        )
        self.assertEqual(
            requests.get(f"{self.base}/decision/{self.sid}", timeout=5).status_code,
            401,
        )
        page = requests.get(
            f"{self.base}/", params={"token": self.token, "session": self.sid}, timeout=5
        )
        self.assertEqual(page.status_code, 200)
        self.assertIn('sandbox=""', page.text)
        self.assertIn('action="/action"', page.text)
        self.assertIn("default-src 'none'", page.headers.get("Content-Security-Policy", ""))
        self.assertEqual(page.headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(page.headers.get("Cache-Control"), "no-store")
        preview = requests.get(
            f"{self.base}/preview/{self.sid}/v1", params={"token": self.token}, timeout=5
        )
        self.assertEqual(preview.status_code, 200)
        self.assertIn("Variant A", preview.text)
        csp = preview.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'none'", csp)
        self.assertIn("style-src 'unsafe-inline'", csp)
        self.assertNotIn("script-src", csp)
        self.assertEqual(preview.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(preview.headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(
            requests.get(
                f"{self.base}/preview/{self.sid}/missing", params={"token": self.token}, timeout=5
            ).status_code,
            404,
        )
        listing = requests.get(
            f"{self.base}/", params={"token": self.token}, timeout=5
        )
        self.assertEqual(listing.status_code, 200)
        self.assertIn("Hero review", listing.text)

    def test_browser_flow_comment_edit_approve_and_decision_json(self):
        params = {"token": self.token}
        form = {"token": self.token, "session": self.sid}
        comment = requests.post(
            f"{self.base}/action",
            data={**form, "action": "comment", "variant": "v1", "text": "Make it shorter"},
            allow_redirects=False,
            timeout=5,
        )
        self.assertEqual(comment.status_code, 303)
        self.assertIn("session=", comment.headers.get("Location", ""))
        edit = requests.post(
            f"{self.base}/action",
            data={
                **form,
                "action": "edit",
                "variant": "v1",
                "name": "Edited A",
                "description": "Shorter hero",
                "notes": "User edit",
                "html": "<div><h1>Edited A</h1></div>",
            },
            allow_redirects=False,
            timeout=5,
        )
        self.assertEqual(edit.status_code, 303)
        updated = self.store.require(self.sid)
        self.assertEqual(updated["comments"][0]["text"], "Make it shorter")
        self.assertEqual(updated["variants"][0]["name"], "Edited A")
        self.assertIn("Edited A", updated["variants"][0]["html"])

        before = requests.get(
            f"{self.base}/decision/{self.sid}", params=params, timeout=5
        )
        self.assertEqual(before.status_code, 404)
        approve = requests.post(
            f"{self.base}/action",
            data={
                **form,
                "action": "approve",
                "variant": "v1",
                "notes": "Approved after edit",
            },
            allow_redirects=False,
            timeout=5,
        )
        self.assertEqual(approve.status_code, 303)
        decision_resp = requests.get(
            f"{self.base}/decision/{self.sid}", params=params, timeout=5
        )
        self.assertEqual(decision_resp.status_code, 200)
        decision = decision_resp.json()
        self.assertEqual(decision["selected_variant"], "v1")
        self.assertEqual(decision["notes"], "Approved after edit")
        self.assertEqual(decision["comments"][0]["text"], "Make it shorter")
        self.assertIn("Edited A", decision["selected"]["html"])
        self.assertTrue((self.root / self.sid / "decision.json").is_file())
        # Approved page is read-only; mutations return 400 and do not change state.
        locked = requests.post(
            f"{self.base}/action",
            data={**form, "action": "comment", "variant": "v1", "text": "late"},
            allow_redirects=False,
            timeout=5,
        )
        self.assertEqual(locked.status_code, 400)
        self.assertIn("already approved", locked.text)
        self.assertEqual(len(self.store.require(self.sid)["comments"]), 1)
        page = requests.get(
            f"{self.base}/", params={"token": self.token, "session": self.sid}, timeout=5
        )
        self.assertIn("Approved:", page.text)
        self.assertNotIn("Approve selected variant", page.text)

    def test_unauthorized_post_and_unknown_action(self):
        bad = requests.post(
            f"{self.base}/action",
            data={"token": "wrong", "session": self.sid, "action": "approve", "variant": "v1"},
            allow_redirects=False,
            timeout=5,
        )
        self.assertEqual(bad.status_code, 401)
        self.assertIsNone(self.store.decision(self.sid))
        unknown = requests.post(
            f"{self.base}/action",
            data={"token": self.token, "session": self.sid, "action": "nope", "variant": "v1"},
            allow_redirects=False,
            timeout=5,
        )
        self.assertEqual(unknown.status_code, 400)
        self.assertIn("unknown action", unknown.text)


class DesignReviewCliTests(unittest.TestCase):
    def test_cli_create_list_show_and_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "refs" / "design_reviews"
            (base / "draft").mkdir()
            (base / "draft" / "a.html").write_text("<div>Variant A</div>", encoding="utf-8")
            variants_path = base / "draft" / "variants.json"
            variants_path.write_text(
                json.dumps(
                    {
                        "title": "CLI review",
                        "brief": "Check two cards",
                        "variants": [
                            {
                                "name": "A",
                                "description": "file-based",
                                "html_file": "a.html",
                            },
                            {"name": "B", "html": "<div>Variant B</div>"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = grid_design_review.main(
                    [
                        "create",
                        "--root",
                        str(root),
                        "--variants",
                        str(variants_path),
                        "--json",
                    ]
                )
            self.assertEqual(code, 0)
            session = json.loads(out.getvalue())
            sid = session["id"]
            self.assertEqual(session["title"], "CLI review")
            self.assertEqual(session["brief"], "Check two cards")
            self.assertIn("Variant A", session["variants"][0]["html"])
            # list --json
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    grid_design_review.main(["list", "--root", str(root), "--json"]), 0
                )
            self.assertEqual(json.loads(out.getvalue())["sessions"][0]["id"], sid)
            # show
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    grid_design_review.main(["show", sid, "--root", str(root)]), 0
                )
            self.assertIn("CLI review", out.getvalue())
            # decision absent -> exit 1 and stderr
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(
                    grid_design_review.main(["decision", sid, "--root", str(root)]), 1
                )
            self.assertIn("No approved decision", err.getvalue())
            store = DesignReviewStore(root=root)
            store.approve(sid, "v2", notes="Use B")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    grid_design_review.main(["decision", sid, "--root", str(root)]), 0
                )
            self.assertEqual(json.loads(out.getvalue())["selected_variant"], "v2")

    def test_cli_rejects_bad_variant_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bad = base / "bad.json"
            bad.write_text(
                json.dumps([{"name": "Only one", "html": "<div>one</div>"}]),
                encoding="utf-8",
            )
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = grid_design_review.main(
                    ["create", "--root", str(base / "reviews"), "--variants", str(bad)]
                )
            self.assertEqual(code, 1)
            self.assertIn("Design review error", err.getvalue())


class DesignDocAndSkillTests(unittest.TestCase):
    def test_design_md_exists_and_matches_real_css_tokens(self):
        design = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
        css = (ROOT / "web" / "src" / "design.css").read_text(encoding="utf-8")
        for token in (
            "--bg", "--bg-2", "--main-bg", "--sidebar-bg", "--rail-bg",
            "--panel", "--panel-solid", "--panel-raised", "--surface",
            "--surface-strong", "--border", "--border-strong", "--text",
            "--text-soft", "--muted", "--dim", "--green", "--green-bright",
            "--cyan", "--cyan-soft", "--amber", "--red", "--violet", "--success",
        ):
            match = re.search(rf"{re.escape(token)}:\s*([^;]+);", css)
            self.assertIsNotNone(match, token)
            self.assertIn(match.group(1).strip(), design, token)
        for section in (
            "## 1. Principles",
            "## 2. Color tokens",
            "## 3. Typography",
            "## 4. Spacing, layout and elevation",
            "## 5. Components",
            "## 6. Motion",
            "## 7. Responsive behaviour",
            "## 8. Accessibility",
            "## 9. Do and don't",
            "## 10. Agent prompt guide",
        ):
            self.assertIn(section, design)
        self.assertIn("design-review", design)
        self.assertIn("decision.json", design)
        self.assertIn("prefers-reduced-motion", design)
        self.assertIn("252px", design)

    def test_design_review_and_lean_planning_skills_load(self):
        from grid_skilldocs import SkillDocManager

        manager = SkillDocManager()
        for name in ("design-review", "lean-planning"):
            self.assertIn(name, manager.skills, name)
            self.assertEqual(manager.skills[name].error, "", name)
            self.assertEqual(manager.skills[name].license, "MIT")
        loaded = manager.load_text("design-review")
        self.assertIn("DESIGN.md", loaded)
        self.assertIn("decision.json", loaded)
        self.assertIn("grid_design_review.py", loaded)
        planning = manager.load_text("lean-planning")
        self.assertIn("design-review", planning)
        self.assertIn("DESIGN.md", planning)


if __name__ == "__main__":
    unittest.main()
