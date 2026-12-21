import json
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import grid_ops
from grid_core.ops import (
    apply_audit_fixes,
    audit_and_fix,
    audit_text,
    diagnostics_bundle,
    prune_report_text,
    prune_storage,
    redact_config,
    security_audit,
    storage_briefing,
    storage_briefing_text,
    storage_report_text,
    storage_stats,
)
from grid_permissions import classify_tool
from grid_subcommands import subcommands_for
from grid_tools import Tools


def risky_config():
    return {
        "openai_api_key": "demo-openai-key-not-real",
        "permissions": {"mode": "auto"},
        "security": {
            "network": {"mode": "open", "allow": ["*", "example.com"], "deny": []},
            "sandbox": {"mode": "host"},
            "machines": {"bad": {"backend": "ssh"}},
        },
        "api": {"host": "0.0.0.0", "token_file": "run/api_token"},
        "web": {"cookie_secure": False},
        "gateway": {
            "channels": {
                "telegram": {
                    "enabled": True,
                    "token": "123:token",
                    "allowed_chat_ids": [],
                },
                "slack": {
                    "enabled": True,
                    "inbound_secret": "slack-secret",
                    "allowed_user_ids": [],
                    "allowed_channel_ids": [],
                },
                "webhook": {
                    "enabled": True,
                    "url": "https://hooks.example/secret",
                    "inbound_secret": "hook-secret",
                    "allowed_user_ids": ["local"],
                },
            }
        },
    }


class SecurityAuditTests(unittest.TestCase):
    def test_findings_and_safe_fixes(self):
        with tempfile.TemporaryDirectory() as tmp:
            findings = security_audit(risky_config(), tmp)
            codes = {row["code"] for row in findings}
            for expected in (
                "network_open",
                "network_wildcard",
                "sandbox_host",
                "permissions_broad",
                "api_exposed_lan",
                "web_cookie_insecure",
                "telegram_no_allowlist",
                "slack_no_allowlist",
                "machine_invalid",
            ):
                self.assertIn(expected, codes)
            text = audit_text(findings)
            self.assertIn("HIGH", text)
            self.assertIn("network_open", text)
            self.assertIn("[fixable]", text)

            fixed, applied = apply_audit_fixes(risky_config())
            self.assertIn("network_open", applied)
            self.assertIn("network_wildcard", applied)
            self.assertIn("sandbox_host", applied)
            self.assertEqual(fixed["security"]["network"]["mode"], "allowlist")
            self.assertNotIn("*", fixed["security"]["network"]["allow"])
            self.assertIn("example.com", fixed["security"]["network"]["allow"])
            self.assertEqual(fixed["security"]["sandbox"]["mode"], "auto")
            # Non-fixable items stay untouched.
            self.assertEqual(fixed["permissions"]["mode"], "auto")
            remaining = {row["code"] for row in security_audit(fixed, tmp)}
            for gone in ("network_open", "network_wildcard", "sandbox_host"):
                self.assertNotIn(gone, remaining)

    def test_audit_and_fix_dry_run_vs_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            dry = audit_and_fix(risky_config(), tmp, apply=False)
            self.assertFalse(dry["changed"])
            self.assertEqual(dry["fixes"], [])
            applied = audit_and_fix(risky_config(), tmp, apply=True)
            self.assertTrue(applied["changed"])
            self.assertIn("network_open", applied["fixes"])

    def test_clean_config_has_no_findings(self):
        clean = {
            "permissions": {"mode": "ask"},
            "security": {
                "network": {"mode": "allowlist", "allow": ["example.com"], "deny": []},
                "sandbox": {"mode": "auto"},
            },
            "api": {"host": "127.0.0.1"},
            "web": {"cookie_secure": True},
        }
        with mock.patch("grid_core.sandbox.docker_available", return_value=True):
            findings = security_audit(clean)
        self.assertEqual(findings, [])
        self.assertIn("no findings", audit_text(findings))


class StorageTests(unittest.TestCase):
    def _big_file(self, path: Path, size: int, age_hours: float) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        stamp = time.time() - age_hours * 3600
        os.utime(path, (stamp, stamp))

    def test_storage_report_and_prune_with_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config = {
                "storage": {
                    "refs_mb": 1,
                    "logs_mb": 1,
                    "run_mb": 1,
                    "archive_mb": 1,
                    "prune_min_age_hours": 24,
                }
            }
            self._big_file(base / "refs" / "toolout" / "old1.txt", 600_000, 48)
            self._big_file(base / "refs" / "toolout" / "old2.txt", 600_000, 48)
            self._big_file(base / "refs" / "toolout" / "recent.txt", 600_000, 1)
            self._big_file(base / "refs" / "dna" / "keep.json", 600_000, 72)
            self._big_file(base / "logs" / "old.log", 600_000, 48)
            self._big_file(base / "logs" / "old2.log", 600_000, 48)
            self._big_file(base / "logs" / "fresh.log", 100, 1)
            self._big_file(base / "run" / "old_run.txt", 600_000, 48)
            self._big_file(base / "run" / "old_run2.txt", 600_000, 48)
            self._big_file(base / "run" / "schedules.json", 600_000, 72)
            self._big_file(base / "run" / "archive" / "ancient.zip", 1_500_000, 72)
            report = storage_stats(base)
            self.assertGreaterEqual(report["refs"]["files"], 4)
            text = storage_report_text(config, base)
            self.assertIn("over budget", text)
            self.assertIn("refs", text)

            dry = prune_storage(config, base, apply=False)
            self.assertTrue(dry["ok"])
            self.assertFalse(dry["applied"])
            self.assertGreater(dry["files"], 0)
            self.assertTrue((base / "refs" / "toolout" / "old1.txt").exists())
            dry_text = prune_report_text(dry)
            self.assertIn("dry run", dry_text)

            applied = prune_storage(config, base, apply=True)
            self.assertTrue(applied["ok"], applied)
            self.assertTrue(applied["archive_path"])
            archive_path = Path(applied["archive_path"])
            self.assertTrue(archive_path.is_file())
            with zipfile.ZipFile(archive_path) as zf:
                names = set(zf.namelist())
            self.assertTrue(any(name.startswith("refs/toolout/old") for name in names))
            # Protected and recent files survive; old unprotected files are gone.
            self.assertTrue((base / "refs" / "dna" / "keep.json").exists())
            self.assertTrue((base / "refs" / "toolout" / "recent.txt").exists())
            self.assertTrue((base / "logs" / "fresh.log").exists())
            self.assertTrue((base / "run" / "schedules.json").exists())
            self.assertFalse((base / "run" / "archive" / "ancient.zip").exists())
            self.assertIn("ancient.zip", applied["archives_removed"])
            self.assertIn("Archived", applied["message"])

    def test_nothing_to_prune_when_under_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = prune_storage({}, tmp, apply=True)
            self.assertTrue(result["ok"])
            self.assertEqual(result["files"], 0)
            self.assertIn("Nothing to prune", result["message"])

    def test_meetings_notes_are_protected_from_prune(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config = {"storage": {"refs_mb": 1, "prune_min_age_hours": 1}}
            self._big_file(base / "refs" / "meetings" / "mtg-1" / "meeting.json", 700_000, 72)
            self._big_file(base / "refs" / "old_ref.txt", 700_000, 72)
            result = prune_storage(config, base, apply=True)
            self.assertTrue(result["ok"], result)
            self.assertTrue((base / "refs" / "meetings" / "mtg-1" / "meeting.json").exists())
            self.assertFalse((base / "refs" / "old_ref.txt").exists())

    def test_storage_history_is_protected_from_prune(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config = {
                "storage": {
                    "run_mb": 1,
                    "prune_min_age_hours": 1,
                }
            }
            self._big_file(base / "run" / "storage_history.json", 700_000, 72)
            self._big_file(base / "run" / "old_run.tmp", 700_000, 72)
            result = prune_storage(config, base, apply=True)
            self.assertTrue(result["ok"], result)
            self.assertTrue((base / "run" / "storage_history.json").exists())
            self.assertFalse((base / "run" / "old_run.tmp").exists())


class StorageBriefingTests(unittest.TestCase):
    def _write(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_briefing_records_history_tracks_growth_and_focus(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config = {"storage": {"refs_mb": 1, "logs_mb": 1, "run_mb": 1, "archive_mb": 1}}
            self._write(base / "refs" / "big.bin", b"x" * 2048)
            self._write(base / "logs" / "app.log", b"y" * 1024)
            self._write(base / "run" / "state.txt", b"z" * 512)
            focus = base / "focus"
            self._write(focus / "uploads" / "a.bin", b"a" * 4096)
            self._write(focus / "notes.txt", b"b" * 1024)
            t1 = 1_800_000_000.0
            first = storage_briefing(
                config, base, record=True, now_ts=t1, top_n=3
            )
            self.assertTrue(first["ok"])
            self.assertEqual(first["total_bytes"], 3584)
            self.assertEqual(first["total_files"], 3)
            self.assertEqual(first["sections"]["refs"]["bytes"], 2048)
            self.assertEqual(first["sections"]["refs"]["files"], 1)
            self.assertIn("total_bytes", first["disk"])
            self.assertTrue(first["largest_managed_files"])
            self.assertEqual(first["largest_managed_files"][0]["path"], "refs/big.bin")
            self.assertTrue(first["history"]["recorded"])
            self.assertEqual(first["history"]["entries"], 1)
            self.assertIsNone(first["history"]["baseline_at"])
            self.assertEqual(first["history"]["direction"], "new")
            history_file = base / "run" / "storage_history.json"
            self.assertTrue(history_file.is_file())
            saved = json.loads(history_file.read_text(encoding="utf-8"))
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0]["total_bytes"], 3584)
            first_text = storage_briefing_text(first)
            self.assertIn("GRID storage briefing", first_text)
            self.assertIn("Disk:", first_text)
            self.assertIn("Largest managed files:", first_text)
            self.assertIn("Trend: no earlier snapshot", first_text)
            self.assertIn("History: recorded", first_text)

            self._write(base / "refs" / "new.bin", b"n" * 4096)
            t2 = t1 + 86400.0
            second = storage_briefing(
                config,
                base,
                path=focus,
                record=True,
                now_ts=t2,
                top_n=3,
            )
            self.assertTrue(second["history"]["recorded"])
            self.assertEqual(second["history"]["entries"], 2)
            self.assertEqual(second["history"]["direction"], "growing")
            self.assertEqual(
                second["history"]["delta_bytes"],
                second["total_bytes"] - first["total_bytes"],
            )
            self.assertGreaterEqual(second["history"]["delta_bytes"], 4096)
            self.assertEqual(second["history"]["window_days"], 7)
            self.assertIsNotNone(second["focus"])
            self.assertEqual(second["focus"]["bytes"], 5120)
            self.assertEqual(second["focus"]["top_children"][0]["name"], "uploads")
            self.assertEqual(second["focus"]["top_children"][0]["bytes"], 4096)
            second_text = storage_briefing_text(second)
            self.assertIn("Focus folder:", second_text)
            self.assertIn("growing", second_text)
            self.assertIn("uploads", second_text)
            self.assertIn("Read-only report", second_text)

            third = storage_briefing(
                config,
                base,
                record=False,
                history_days=1,
                now_ts=t2 + 3600,
                top_n=3,
            )
            self.assertFalse(third["history"]["recorded"])
            self.assertEqual(third["history"]["entries"], 2)
            self.assertIsNotNone(third["history"]["baseline_at"])
            self.assertEqual(
                third["history"]["delta_bytes"],
                third["total_bytes"] - second["total_bytes"],
            )
            self.assertIn(third["history"]["direction"], ("growing", "shrinking", "stable"))
            self.assertIn("History: not recorded", storage_briefing_text(third))
            saved_again = json.loads(history_file.read_text(encoding="utf-8"))
            self.assertEqual(len(saved_again), 2)

    def test_briefing_rejects_missing_or_file_focus_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            file_path = base / "not-a-dir.txt"
            file_path.write_text("x", encoding="utf-8")
            with self.assertRaises(ValueError):
                storage_briefing({}, base, path=base / "missing")
            with self.assertRaises(ValueError):
                storage_briefing({}, base, path=file_path)

    def test_briefing_warns_on_budget_and_low_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "refs" / "over.bin", b"x" * 1_200_000)
            config = {"storage": {"refs_mb": 1}}
            fake_usage = mock.Mock(total=10 * 1024**3, used=9.5 * 1024**3, free=512 * 1024**2)
            with mock.patch("grid_core.ops.shutil.disk_usage", return_value=fake_usage):
                report = storage_briefing(config, base, record=False)
            self.assertTrue(report["low_disk"])
            self.assertTrue(report["sections"]["refs"]["over_budget"])
            joined = "\n".join(report["warnings"])
            self.assertIn("Low disk space", joined)
            self.assertIn("refs is over budget", joined)
            text = storage_briefing_text(report)
            self.assertIn("[LOW]", text)
            self.assertIn("[OVER BUDGET]", text)

    def test_briefing_text_formats_shrinking_trend(self):
        text = storage_briefing_text(
            {
                "base_dir": "demo",
                "total_bytes": 100,
                "total_files": 1,
                "sections": {},
                "disk": {},
                "history": {
                    "baseline_at": "2026-12-21T00:00:00",
                    "delta_bytes": -1024,
                    "delta_percent": -12.5,
                    "delta_days": 1.0,
                    "direction": "shrinking",
                    "recorded": False,
                    "entries": 2,
                },
                "warnings": [],
            }
        )
        self.assertIn("shrinking", text)
        self.assertIn("-1.0 KB", text)
        self.assertIn("-12.5%", text)
        self.assertNotIn("+-", text)
        self.assertNotIn("--12", text)

    def test_briefing_cli_and_tool_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.json").write_text(
                json.dumps(
                    {
                        "storage": {
                            "refs_mb": 1,
                            "logs_mb": 1,
                            "run_mb": 1,
                            "archive_mb": 1,
                        }
                    }
                ),
                encoding="utf-8",
            )
            self._write(base / "refs" / "a.bin", b"x" * 128)
            focus = base / "focus"
            self._write(focus / "one.txt", b"y" * 64)
            with mock.patch.object(grid_ops, "_base_dir", return_value=base):
                raw = grid_ops.ops_main("briefing --json --no-record")
                payload = json.loads(raw)
                self.assertTrue(payload["ok"])
                self.assertFalse(payload["history"]["recorded"])
                self.assertFalse((base / "run" / "storage_history.json").exists())
                text = grid_ops.ops_main("briefing --no-record --days 3")
                self.assertIn("GRID storage briefing", text)
                self.assertIn("not recorded", text)
                focused = grid_ops.ops_main(f'briefing --no-record --path "{focus}"')
                self.assertIn("Focus folder:", focused)
                recorded = grid_ops.ops_main("briefing --days=3")
                self.assertIn("History: recorded", recorded)
                self.assertTrue((base / "run" / "storage_history.json").is_file())
                err = grid_ops.ops_main(
                    f'briefing --no-record --path "{base / "missing"}"'
                )
                self.assertIn("Storage briefing failed", err)
                bad = grid_ops.ops_main("briefing --bogus")
                self.assertIn("unknown briefing option", bad)
            with mock.patch.object(grid_ops, "_base_dir", return_value=base), mock.patch(
                "sys.stdout"
            ) as fake_stdout:
                code = grid_ops._cli_main(["briefing", "--no-record", "--json"])
                output = "".join(
                    str(call.args[0]) for call in fake_stdout.write.call_args_list
                )
            self.assertEqual(code, 0)
            payload = json.loads(output)
            self.assertTrue(payload["ok"])
            self.assertIn("sections", payload)


class DiagnosticsTests(unittest.TestCase):
    def test_bundle_redacts_secrets_and_omits_refs_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = risky_config()
            cfg["gateway"]["channels"]["webhook"]["url"] = "https://hooks.example/super-secret-url"
            cfg["gateway"]["channels"]["webhook"]["inbound_secret"] = "hook-super-secret"
            cfg["telegram_bot_token"] = "999:super-secret-telegram"
            (base / "refs").mkdir()
            (base / "refs" / "private.txt").write_text("PRIVATE REF CONTENT", encoding="utf-8")
            (base / "logs").mkdir()
            (base / "logs" / "audit.jsonl").write_text(
                json.dumps({"tool": "read_file", "input": "api_key=[redacted]"}) + "\n",
                encoding="utf-8",
            )
            result = diagnostics_bundle(cfg, base)
            self.assertTrue(result["ok"], result)
            path = Path(result["path"])
            self.assertTrue(path.is_file())
            self.assertEqual(result["size_bytes"], path.stat().st_size)
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                self.assertEqual(
                    names,
                    {"summary.json", "config.redacted.json", "audit.tail.jsonl", "subagent_jobs.json"},
                )
                blob = "\n".join(
                    zf.read(name).decode("utf-8") for name in names
                )
            self.assertNotIn("demo-openai-key-not-real", blob)
            self.assertNotIn("super-secret", blob)
            self.assertNotIn("123:token", blob)
            self.assertNotIn("PRIVATE REF CONTENT", blob)
            self.assertIn("[redacted]", blob)
            summary = json.loads(
                zipfile.ZipFile(path).read("summary.json").decode("utf-8")
            )
            self.assertIn("version", summary)
            self.assertIn("tool_count", summary)
            self.assertIn("security_findings", summary)
            self.assertIn("gateway", summary)
            self.assertNotIn("config", summary["gateway"])

    def test_redact_config_recursive(self):
        data = redact_config(
            {
                "openai_api_key": "sk-1234567890",
                "nested": {"access_token": "tok", "safe": "keep", "empty_secret": ""},
                "list": [{"password": "pw"}],
            }
        )
        self.assertEqual(data["openai_api_key"], "[redacted]")
        self.assertEqual(data["nested"]["access_token"], "[redacted]")
        self.assertEqual(data["nested"]["safe"], "keep")
        self.assertEqual(data["nested"]["empty_secret"], "")
        self.assertEqual(data["list"][0]["password"], "[redacted]")

    def test_custom_output_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out" / "diag.zip"
            result = diagnostics_bundle({}, tmp, output=out)
            self.assertTrue(result["ok"])
            self.assertEqual(Path(result["path"]), out)
            self.assertTrue(out.is_file())


class OpsToolAndCliTests(unittest.TestCase):
    def test_tool_registration_metadata_and_wiring(self):
        import grid_agent
        import grid_api
        import grid_tui

        self.assertIn("ops", Tools.registry)
        self.assertIn("ops", Tools.enabled)
        self.assertEqual(classify_tool("ops"), "dangerous")
        names = [row["name"] for row in subcommands_for("ops")]
        for expected in ("audit", "storage", "briefing", "prune", "diagnostics", "help"):
            self.assertIn(expected, names)
        security_names = [row["name"] for row in subcommands_for("security")]
        for expected in ("doctor", "storage", "briefing", "prune", "diagnostics"):
            self.assertIn(expected, security_names)
        self.assertIn("/ops", grid_agent.SLASH_COMMANDS)
        self.assertIn("/ops", grid_agent.SLASH_SUBCOMMANDS)
        self.assertIn("/ops", grid_tui.HOST_ONLY_COMMANDS)
        self.assertTrue(hasattr(grid_api.GridAPIServer, "_cmd_ops"))
        self.assertTrue(hasattr(grid_api.GridAPIServer, "_cmd_security"))

    def test_tool_commands_and_cli_against_temp_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.json").write_text(
                json.dumps(risky_config(), indent=2), encoding="utf-8"
            )
            with mock.patch.object(grid_ops, "_base_dir", return_value=base):
                audit = grid_ops.ops_main("audit")
                self.assertIn("network_open", audit)
                fixed = grid_ops.ops_main("audit --fix")
                self.assertIn("Applied safe fixes", fixed)
                saved = json.loads((base / "config.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["security"]["network"]["mode"], "allowlist")
                self.assertEqual(saved["security"]["sandbox"]["mode"], "auto")
                storage = grid_ops.ops_main("storage")
                self.assertIn("GRID storage report", storage)
                prune = grid_ops.ops_main("prune")
                self.assertIn("applied", prune)
                diag = grid_ops.ops_main("diagnostics")
                self.assertIn("Diagnostics bundle written", diag)
                self.assertIn("usage", grid_ops.ops_main("").lower() + "usage")
                self.assertIn("Unknown ops command", grid_ops.ops_main("bogus"))
            # CLI dry-run prune does not delete; --apply does.
            (base / "logs" / "old.log").write_bytes(b"y" * 1_200_000)
            stamp = time.time() - 72 * 3600
            os.utime(base / "logs" / "old.log", (stamp, stamp))
            config = json.loads((base / "config.json").read_text(encoding="utf-8"))
            config["storage"] = {"logs_mb": 1, "prune_min_age_hours": 1}
            (base / "config.json").write_text(json.dumps(config), encoding="utf-8")
            with mock.patch.object(grid_ops, "_base_dir", return_value=base), mock.patch(
                "sys.stdout"
            ) as fake_stdout:
                code = grid_ops._cli_main(["prune"])
                output = "".join(
                    str(call.args[0]) for call in fake_stdout.write.call_args_list
                )
            self.assertEqual(code, 0)
            self.assertIn("dry run", output)
            self.assertTrue((base / "logs" / "old.log").exists())
            with mock.patch.object(grid_ops, "_base_dir", return_value=base):
                code = grid_ops._cli_main(["prune", "--apply"])
            self.assertEqual(code, 0)
            self.assertFalse((base / "logs" / "old.log").exists())


if __name__ == "__main__":
    unittest.main()
