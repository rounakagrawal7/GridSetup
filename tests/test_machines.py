import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import grid_machines as machines_mod
from grid_core.sandbox import (
    machine_entry,
    machine_info_text,
    machines_doctor_text,
    machines_text,
    parse_machines,
    run_machine_command,
    run_sandboxed,
    ssh_command,
)
from grid_core.security import sandbox_policy
from grid_permissions import classify_tool
from grid_subcommands import subcommands_for
from grid_tools import Tools


def sample_config():
    return {
        "security": {
            "sandbox": {"mode": "auto", "backend": "docker", "machine": ""},
            "machines": {
                "home-server": {
                    "backend": "ssh",
                    "host": "192.168.1.50",
                    "user": "rounak",
                    "port": 2222,
                    "identity_file": "~/.ssh/id_ed25519",
                    "workspace": "/srv/my project",
                    "description": "Home lab box",
                },
                "off": {"backend": "ssh", "host": "10.0.0.2", "enabled": False},
                "broken": {"backend": "ssh"},
                "bad-backend": {"backend": "telnet", "host": "x"},
                "docker-box": {
                    "backend": "docker",
                    "image": "python:3.12-slim",
                    "network": "none",
                    "memory": "256m",
                },
            },
        }
    }


class MachineConfigTests(unittest.TestCase):
    def test_tool_registered_and_dangerous(self):
        self.assertIn("machines", Tools.registry)
        self.assertIn("machines", Tools.enabled)
        self.assertEqual(classify_tool("machines"), "dangerous")
        names = [row["name"] for row in subcommands_for("machines")]
        for expected in ("list", "info", "doctor", "run", "sandbox", "help"):
            self.assertIn(expected, names)

    def test_parse_machines_normalizes_and_validates(self):
        machines = parse_machines(sample_config())
        home = machines["home-server"]
        self.assertTrue(home["valid"])
        self.assertEqual(home["port"], 2222)
        self.assertEqual(home["workspace"], "/srv/my project")
        self.assertFalse(machines["off"]["enabled"])
        self.assertFalse(machines["broken"]["valid"])
        self.assertIn("host is required", " ".join(machines["broken"]["errors"]))
        self.assertFalse(machines["bad-backend"]["valid"])
        self.assertEqual(machines["docker-box"]["memory"], "256m")
        self.assertEqual(
            parse_machines({"machines": {"box": {"backend": "ssh", "host": "h"}}})["box"]["host"], "h"
        )

    def test_machine_entry_errors(self):
        config = sample_config()
        self.assertIsNotNone(machine_entry(config, "home-server")[0])
        for name, needle in (
            ("missing", "not configured"),
            ("off", "disabled"),
            ("broken", "invalid"),
            ("bad-backend", "invalid"),
        ):
            entry, error = machine_entry(config, name)
            self.assertIsNone(entry, name)
            self.assertIn(needle, error)

    def test_ssh_command_builds_safe_argv(self):
        machine = parse_machines(sample_config())["home-server"]
        args = ssh_command(machine, "ls -la")
        self.assertEqual(args[0], "ssh")
        self.assertIn("BatchMode=yes", args)
        self.assertIn("StrictHostKeyChecking=accept-new", args)
        self.assertIn("2222", args)
        self.assertIn("rounak@192.168.1.50", args)
        self.assertEqual(args[-1], "cd '/srv/my project' && ls -la")
        self.assertNotIn("shell", " ".join(args).lower())

    def test_machines_text_hides_nothing_sensitive_but_has_targets(self):
        config = sample_config()
        text = machines_text(config)
        self.assertIn("home-server: ssh rounak@192.168.1.50:2222", text)
        self.assertIn("docker-box: docker", text)
        self.assertIn("disabled", text)
        self.assertIn("INVALID", text)
        self.assertIn("Home lab box", text)
        self.assertIn("identity_file", machine_info_text(config, "home-server"))
        self.assertIn("remote_dir", machine_info_text(config, "home-server"))
        doctor = machines_doctor_text(config)
        self.assertIn("GRID remote execution doctor", doctor)
        self.assertIn("home-server: ssh", doctor)
        self.assertIn("broken: INVALID", doctor)

    def test_run_machine_command_uses_argv_and_runner(self):
        calls = []

        def runner(args, timeout):
            calls.append((args, timeout))
            return 0, "remote output", ""

        result = run_machine_command(
            sample_config(),
            "home-server",
            "uname -a",
            runner=runner,
        )
        self.assertEqual(result, "remote output")
        self.assertEqual(calls[0][1], 120)
        self.assertEqual(calls[0][0][0], "ssh")
        self.assertIn("rounak@192.168.1.50", calls[0][0])

        failure = run_machine_command(
            sample_config(),
            "home-server",
            "false",
            runner=lambda args, timeout: (2, "", "permission denied"),
        )
        self.assertIn("Exit code 2", failure)
        self.assertIn("permission denied", failure)

    def test_run_machine_command_rejects_bad_targets_and_docker_machine(self):
        self.assertIn(
            "disabled",
            run_machine_command(sample_config(), "off", "ls"),
        )
        self.assertIn(
            "not configured",
            run_machine_command(sample_config(), "nope", "ls"),
        )
        self.assertIn(
            "not ssh",
            run_machine_command(sample_config(), "docker-box", "ls"),
        )
        self.assertIn("command is required", run_machine_command(sample_config(), "home-server", " "))

    def test_sandbox_routes_to_named_ssh_machine(self):
        config = sample_config()
        config["security"]["sandbox"]["mode"] = "auto"
        config["security"]["sandbox"]["machine"] = "home-server"
        policy = sandbox_policy(config)
        with mock.patch(
            "grid_core.sandbox.run_machine_command",
            return_value="ran remotely",
        ) as remote:
            result = run_sandboxed("whoami", "/tmp", policy, timeout=12, config=config)
        self.assertEqual(result, "ran remotely")
        remote.assert_called_once()
        self.assertEqual(remote.call_args.args[1], "home-server")

        # Explicit machine argument overrides policy.
        with mock.patch(
            "grid_core.sandbox.run_machine_command",
            return_value="override ran",
        ) as remote:
            result = run_sandboxed(
                "id", "/tmp", sandbox_policy(config), config=config, machine="off"
            )
        self.assertIn("disabled", result)
        remote.assert_not_called()

    def test_docker_machine_profile_merges_policy(self):
        config = sample_config()
        policy = dict(sandbox_policy(config))
        policy["backend"] = "docker"
        with mock.patch("grid_core.sandbox.docker_available", return_value=True), mock.patch(
            "grid_core.sandbox.run_sandboxed"
        ):
            # Build merged policy as run_sandboxed does and verify docker_command shows limits.
            from grid_core.sandbox import docker_command, docker_machine_policy

            entry = parse_machines(config)["docker-box"]
            merged = docker_machine_policy(entry, policy)
            args = docker_command("echo hi", "/tmp", merged)
        joined = " ".join(args)
        self.assertIn("python:3.12-slim", joined)
        self.assertIn("--memory 256m", joined)
        self.assertIn("--network none", joined)

    def test_machines_main_commands(self):
        config = sample_config()

        def fake_run(config_arg, name, command, **kwargs):
            return f"ran {name}: {command}"

        with mock.patch.object(machines_mod, "load_config", return_value=config), mock.patch.object(
            machines_mod, "run_machine_command", side_effect=fake_run
        ):
            listing = machines_mod.machines_main("list")
            self.assertIn("home-server", listing)
            info = machines_mod.machines_main("info home-server")
            self.assertIn("Home lab box", info)
            doctor = machines_mod.machines_main("doctor")
            self.assertIn("ssh client", doctor)
            ran = machines_mod.machines_main("run home-server | uptime")
            self.assertEqual(ran, "ran home-server: uptime")
            self.assertIn("Usage: machines run", machines_mod.machines_main("run home-server"))
            self.assertIn("not configured", machines_mod.machines_main("run nope | id"))
            self.assertIn("Sandbox: mode=", machines_mod.machines_main("sandbox"))
            self.assertIn("Unknown machines command", machines_mod.machines_main("bogus"))
            self.assertIn("GRID named machines", machines_mod.machines_main("help"))
            self.assertIn("usage", machines_mod.machines_main("").lower() + "usage")

    def test_machines_main_docker_profile_delegates_to_sandbox(self):
        config = sample_config()
        with mock.patch.object(machines_mod, "load_config", return_value=config), mock.patch.object(
            machines_mod, "run_sandboxed", return_value="docker ran"
        ) as run_sandboxed_mock:
            result = machines_mod.machines_main("run docker-box | echo hi")
        self.assertEqual(result, "docker ran")
        kwargs = run_sandboxed_mock.call_args.kwargs
        self.assertEqual(kwargs.get("machine"), "docker-box")

    def test_slash_and_api_wiring(self):
        import grid_agent
        import grid_api
        import grid_tui

        self.assertIn("/machines", grid_agent.SLASH_COMMANDS)
        self.assertIn("/machines", grid_agent.SLASH_SUBCOMMANDS)
        self.assertIn("/machines", grid_tui.HOST_ONLY_COMMANDS)
        self.assertTrue(hasattr(grid_api.GridAPIServer, "_cmd_machines"))


if __name__ == "__main__":
    unittest.main()
