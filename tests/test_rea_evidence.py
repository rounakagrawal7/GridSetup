import contextlib
import http.server
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

import grid_ops
import grid_rea
import grid_rea_evidence
from grid_core.rea_evidence import (
    EvidenceError,
    EvidenceGraph,
    NoiseGovernor,
    assets_text,
    assets_view,
    exploration_text,
    exploration_view,
    findings_text,
    findings_view,
    record_retest,
    summary_text,
    verify_evidence_graph,
)


PAGE = """<!doctype html>
<html><head><meta name="generator" content="fixturegen">
<script src="/app.js"></script></head>
<body><h1>Evidence fixture</h1>
<form action="/login" method="post"><input name="username"></form>
<a href="/about">About</a></body></html>
"""
APP_JS = """
fetch('/api/users');
const key = 'AKIAABCDEFGHIJKLMNOP';
"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/app.js":
            body = APP_JS.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)

    def log_message(self, *args):
        return


class ReaEvidenceGraphTests(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.tmp = tempfile.TemporaryDirectory()
        self.old_refs = grid_rea.REFS_DIR
        grid_rea.REFS_DIR = Path(self.tmp.name) / "rea"

    def tearDown(self):
        grid_rea.REFS_DIR = self.old_refs
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _teardown(self, budget=None):
        security = {"rea": {"enabled": False}}
        if budget is not None:
            security["rea"]["budget"] = budget
        result = grid_rea.run_teardown(f"authorized {self.base}/", security)
        report_dir = next((Path(self.tmp.name) / "rea").iterdir())
        return result, report_dir

    def test_teardown_builds_bound_evidence_graph_and_views(self):
        result, report_dir = self._teardown({"max_requests": 20})
        self.assertIn("REA complete", result)
        self.assertIn("Evidence graph", result)
        self.assertIn("verified=yes", result)
        graph_path = report_dir / "evidence_graph.json"
        self.assertTrue(graph_path.is_file())
        self.assertTrue((report_dir / "evidence_findings.json").is_file())
        graph = EvidenceGraph.load(graph_path)
        summary = graph.summary()
        self.assertGreater(summary["findings"], 0)
        self.assertEqual(summary["bound_findings"], summary["findings"])
        self.assertEqual(summary["unbound_findings"], [])
        self.assertGreaterEqual(summary["artifacts"], 3)
        verification = verify_evidence_graph(graph, report_dir)
        self.assertTrue(verification["ok"], verification)
        self.assertEqual(verification["findings"], summary["findings"])
        # Findings have evidence hash, scope rule and exploration step.
        findings = findings_view(graph)
        self.assertTrue(findings)
        for finding in findings:
            self.assertTrue(finding["evidence"], finding)
            self.assertTrue(finding["evidence"][0]["sha256"])
            self.assertIn("scope:rule", finding["scope_rules"])
            self.assertTrue(finding["exploration"])
        missing_header = next(
            f for f in findings if f["category"] == "missing_security_header"
        )
        self.assertIn("headers.json", missing_header["evidence"][0]["path"])
        secret_finding = next(
            f for f in findings if f["category"] == "potential_secret"
        )
        self.assertIn("potential_secret", findings_text(graph))
        # Asset view includes page/script/endpoint/form and evidence.
        assets = assets_view(graph)
        types = {row["type"] for row in assets}
        self.assertIn("page", types)
        self.assertIn("script", types)
        self.assertIn("endpoint", types)
        self.assertIn("form", types)
        page_asset = next(row for row in assets if row["type"] == "page")
        self.assertIn("headers.json", page_asset["evidence"])
        self.assertIn("page.html", page_asset["evidence"])
        self.assertIn("Assets (", assets_text(graph))
        # Exploration graph is ordered and linked to requests/artifacts/findings.
        steps = exploration_view(graph)
        self.assertEqual([step["order"] for step in steps], sorted(step["order"] for step in steps))
        fetch = next(step for step in steps if step["id"] == "exploration:fetch")
        self.assertTrue(fetch["artifacts"])
        self.assertTrue(fetch["requests"])
        self.assertIn("Exploration (", exploration_text(graph))
        self.assertIn("verified: OK", summary_text(graph))
        manifest = json.loads((report_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["evidence_graph"], "evidence_graph.json")
        self.assertTrue(manifest["evidence_graph_verified"])
        self.assertEqual(len(manifest["findings"]), summary["findings"])
        self.assertIn("noise_budget", manifest)
        report = (report_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("## Evidence graph", report)
        self.assertIn("Evidence-bound: yes", report)
        # Raw secret must never be stored in findings metadata or graph.
        findings_doc = (report_dir / "evidence_findings.json").read_text(encoding="utf-8")
        graph_text = graph_path.read_text(encoding="utf-8")
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", findings_doc)
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", graph_text)
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", report)

    def test_tamper_detection_retest_and_cli(self):
        result, report_dir = self._teardown({"max_requests": 20})
        graph = EvidenceGraph.load(report_dir)
        header_finding = next(
            node for node in graph.nodes_of_kind("finding")
            if node.get("category") == "missing_security_header"
        )
        headers_path = report_dir / "headers.json"
        original = headers_path.read_text(encoding="utf-8")
        headers_path.write_text(original + "\n", encoding="utf-8")
        tampered = verify_evidence_graph(report_dir)
        self.assertFalse(tampered["ok"])
        self.assertTrue(any("hash mismatch" in error for error in tampered["errors"]), tampered)
        headers_path.write_text(original, encoding="utf-8")
        self.assertTrue(verify_evidence_graph(report_dir)["ok"])

        retest = record_retest(
            report_dir,
            "resolved",
            "Header added in retest.",
            finding_ids=[header_finding["id"]],
            artifacts=["headers.json"],
        )
        self.assertTrue(retest["ok"])
        self.assertEqual(retest["retest_id"], "retest:1")
        updated = EvidenceGraph.load(report_dir)
        self.assertEqual(len(updated.nodes_of_kind("retest")), 1)
        row = next(
            item for item in findings_view(updated) if item["id"] == header_finding["id"]
        )
        self.assertEqual(row["retests"][0]["status"], "resolved")
        manifest = json.loads((report_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["retests"]), 1)
        with self.assertRaises(EvidenceError):
            record_retest(report_dir, "bogus")
        with self.assertRaises(EvidenceError):
            record_retest(report_dir, "resolved", finding_ids=["finding:missing"])
        # CLI summary/verify/findings/retest.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(
                grid_rea_evidence.main(["summary", str(report_dir), "--json"]), 0
            )
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["verification"]["ok"])
        self.assertEqual(payload["summary"]["retests"], 1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(
                grid_rea_evidence.main(["verify", str(report_dir)]), 0
            )
        self.assertIn("verified: OK", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(
                grid_rea_evidence.main(["findings", str(report_dir)]), 0
            )
        self.assertIn("Findings (", out.getvalue())

    def test_noise_governor_limits_requests(self):
        result, report_dir = self._teardown({"max_requests": 1})
        manifest = json.loads((report_dir / "manifest.json").read_text(encoding="utf-8"))
        budget = manifest["noise_budget"]
        self.assertEqual(budget["max_requests"], 1)
        self.assertEqual(budget["requests"], 1)
        self.assertGreaterEqual(budget["blocked_requests"], 1)
        self.assertIn("request budget reached", budget["stop_reason"])
        self.assertTrue(
            any("Passive noise budget" in item for item in manifest["notes"]),
            manifest["notes"],
        )
        report = (report_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("Passive noise budget", report)
        self.assertEqual(manifest["counts"]["secrets"], 0)
        # Unit behavior of the governor.
        now = [100.0]
        gov = NoiseGovernor(
            {"budget": {"max_requests": 2, "max_seconds": 5, "min_interval_seconds": 1.0}},
            clock=lambda: now[0],
        )
        self.assertTrue(gov.can_request("https://example.test")[0])
        gov.record_request("https://example.test", 200)
        now[0] += 1.0
        self.assertTrue(gov.can_request("https://example.test")[0])
        gov.record_request("https://example.test", 200)
        allowed, reason = gov.can_request("https://example.test")
        self.assertFalse(allowed)
        self.assertIn("request budget", reason)
        gov.record_blocked("https://example.test", reason)
        self.assertEqual(gov.blocked_requests, 1)


class ReaRoutingSmokeTests(unittest.TestCase):
    def test_rea_still_registered(self):
        from grid_agent import Tools
        from grid_permissions import classify_tool

        self.assertIn("rea", Tools.registry)
        self.assertEqual(classify_tool("rea"), "dangerous")
        self.assertIn("doctor", grid_ops.ops_main("help"))


if __name__ == "__main__":
    unittest.main()
