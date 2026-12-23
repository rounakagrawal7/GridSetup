import unittest
from pathlib import Path

from grid_core.load_bench import BUDGETS, format_report, run_benchmarks

ROOT = Path(__file__).resolve().parent.parent


class LoadBenchmarkTests(unittest.TestCase):
    def test_report_contains_local_metrics_and_stays_within_budgets(self):
        report = run_benchmarks(iterations=2, include_cold_imports=False)
        self.assertTrue(report["ok"], report.get("budget_failures"))
        self.assertEqual(report["budget_failures"], {})
        for name in (
            "prompt_build_ms",
            "command_catalog_ms",
            "gateway_status_ms",
            "tool_parse_ms",
            "memory_search_ms",
        ):
            self.assertIn(name, report["metrics"])
            self.assertGreaterEqual(report["metrics"][name]["avg_ms"], 0.0)
            self.assertEqual(report["metrics"][name]["iterations"], 2)
        self.assertGreaterEqual(report["tools"]["registry_count"], 94)
        self.assertEqual(report["tools"]["registry_count"], 95)
        self.assertGreater(report["prompt"]["visible_tool_count"], 50)
        self.assertNotIn("cold_import_ms", report["metrics"])
        for name, budget in BUDGETS.items():
            self.assertGreater(budget, 0.0, name)

    def test_format_report_and_cli_script(self):
        report = run_benchmarks(iterations=1, include_cold_imports=False)
        text = format_report(report)
        self.assertIn("GRID load benchmark", text)
        self.assertIn("status: OK", text)
        self.assertIn("prompt:", text)
        self.assertIn("prompt_build_ms", text)
        script = ROOT / "tools" / "bench_load.py"
        self.assertTrue(script.is_file())
        source = script.read_text(encoding="utf-8")
        self.assertIn("run_benchmarks", source)
        self.assertIn("--json", source)
        self.assertIn("--no-cold", source)


if __name__ == "__main__":
    unittest.main()
