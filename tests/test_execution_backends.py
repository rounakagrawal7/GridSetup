import json
import threading
import time
import unittest
from unittest import mock

import grid_machines as machines_mod
import grid_tools
from grid_core.execution import (
    ExecutionBackend,
    ExecutionJob,
    ExecutionResult,
    execution_backend_names,
    execution_backend_schema,
    get_execution_backend,
    register_execution_backend,
    unregister_execution_backend,
)
from grid_core.ops import security_audit
from grid_core.sandbox import (
    host_fallback_required,
    machine_info_text,
    machines_doctor_text,
    machines_text,
    parse_machines,
    run_sandboxed,
    sandbox_policy,
)


def serverless_machine(**overrides):
    machine = {
        "backend": "serverless",
        "url": "https://sandbox.example/run?key=query-secret",
        "token": "cloud-secret-token",
        "workspace": "grid-project",
        "timeout_seconds": 60,
        "poll_interval_seconds": 0.02,
        "max_wait_seconds": 2,
        "cleanup_url": "https://sandbox.example/cleanup",
        "description": "Cloud sandbox",
    }
    machine.update(overrides)
    return machine


def serverless_config(**overrides):
    return {
        "security": {
            "network": {
                "mode": "allowlist",
                "allow": ["sandbox.example"],
            },
            "sandbox": {
                "mode": "serverless",
                "backend": "serverless",
                "machine": "cloud",
            },
            "machines": {"cloud": serverless_machine(**overrides)},
        }
    }


def fake_transport(responses):
    calls = []
    queue = list(responses)

    def transport(method, url, headers, payload, timeout, config=None):
        calls.append(
            {
                "method": method,
                "url": url,
                "headers": dict(headers or {}),
                "payload": dict(payload or {}) if isinstance(payload, dict) else payload,
                "timeout": timeout,
                "config": config,
            }
        )
        item = queue.pop(0) if queue else responses[-1]
        if callable(item):
            item = item(method, url, headers, payload, timeout, config)
        return item

    return transport, calls


class ExecutionBackendSDKTests(unittest.TestCase):
    def test_security_status_exposes_execution_backend_schema(self):
        from grid_core.security import security_status

        status = security_status({})
        self.assertIn("serverless", status["execution_backends"])
        self.assertTrue(status["execution_backends"]["serverless"]["supports_stream"])

    def test_builtin_backends_registered_with_schema(self):
        names = set(execution_backend_names())
        self.assertTrue({"host", "docker", "ssh", "serverless"}.issubset(names))
        schema = execution_backend_schema()
        for name in ("host", "docker", "ssh", "serverless"):
            self.assertIn(name, schema)
            self.assertTrue(schema[name]["supports_stream"])
            self.assertEqual(schema[name]["name"], name)

    def test_custom_backend_registration_run_stream_cancel_cleanup(self):
        state = {"cancelled": []}

        @register_execution_backend
        class DemoBackend(ExecutionBackend):
            name = "demobackend"
            label = "Demo"
            description = "Test backend"

            def run(self, job, cancel_token=None):
                if cancel_token is not None and cancel_token.is_set():
                    return ExecutionResult(
                        ok=False,
                        cancelled=True,
                        status="cancelled",
                        backend=self.name,
                        job_id=job.job_id,
                    )
                return ExecutionResult(
                    ok=True,
                    stdout=f"{job.kind}:{job.command}@{job.workspace}",
                    backend=self.name,
                    job_id=job.job_id,
                )

            def cancel(self, job_id):
                state["cancelled"].append(job_id)
                return True

            def cleanup(self):
                state["cleaned"] = True

        try:
            backend = get_execution_backend("demobackend")
            self.assertIsNotNone(backend)
            self.assertEqual(backend.status()["backend"], "demobackend")
            job = ExecutionJob(command="echo hi", workspace="/tmp", kind="shell")
            result = backend.run(job)
            self.assertTrue(result.ok)
            self.assertEqual(result.text(), "shell:echo hi@/tmp")
            events = list(backend.stream(job))
            self.assertEqual([event.type for event in events], ["started", "completed"])
            self.assertEqual(events[-1].data["result"]["stdout"], result.stdout)
            self.assertTrue(backend.cancel("job-1"))
            self.assertEqual(state["cancelled"], ["job-1"])
            backend.cleanup()
            self.assertTrue(state["cleaned"])
            self.assertFalse(backend.job_status("job-1")["ok"])
        finally:
            unregister_execution_backend("demobackend")
            self.assertNotIn("demobackend", execution_backend_names())

    def test_host_backend_runs_and_streams(self):
        backend = get_execution_backend("host", config={}, policy={})
        job = ExecutionJob(command="echo grid-exec-ok", timeout=10)
        result = backend.run(job)
        self.assertTrue(result.ok, result.text())
        self.assertIn("grid-exec-ok", result.text())
        events = list(backend.stream(job))
        self.assertEqual(events[0].type, "started")
        self.assertEqual(events[-1].type, "completed")
        self.assertTrue(events[-1].data["result"]["ok"])
        self.assertTrue(backend.status()["available"])

    def test_docker_backend_fails_closed_and_runs_via_command(self):
        with mock.patch("grid_core.sandbox.docker_available", return_value=False):
            backend = get_execution_backend(
                "docker", config={}, policy={"mode": "auto"}
            )
            result = backend.run(ExecutionJob(command="echo hi"))
            self.assertFalse(result.ok)
            self.assertIn("Docker is not available", result.text())
            self.assertFalse(backend.status()["available"])

        class FakeProcess:
            returncode = 0

            def communicate(self, timeout=None):
                return ("docker output", "")

            def poll(self):
                return 0

            def kill(self):
                pass

        captured = {}

        def fake_popen(args, **kwargs):
            captured["args"] = args
            return FakeProcess()

        with mock.patch("grid_core.sandbox.docker_available", return_value=True), mock.patch(
            "grid_core.execution.local.subprocess.Popen", side_effect=fake_popen
        ):
            backend = get_execution_backend(
                "docker",
                config={},
                policy={"mode": "docker", "image": "alpine:3.20", "network": "none"},
            )
            result = backend.run(ExecutionJob(command="echo hi", timeout=5))
        self.assertTrue(result.ok)
        self.assertEqual(result.text(), "docker output")
        joined = " ".join(captured["args"])
        self.assertIn("docker run", joined)
        self.assertIn("--network none", joined)

    def test_ssh_backend_wraps_machine_command_results(self):
        config = {
            "security": {
                "machines": {
                    "home": {"backend": "ssh", "host": "192.168.1.5", "user": "me"}
                }
            }
        }
        entry = parse_machines(config)["home"]
        backend = get_execution_backend("ssh", config=config, machine=entry)
        with mock.patch(
            "grid_core.sandbox.run_machine_command", return_value="remote output"
        ):
            result = backend.run(ExecutionJob(command="uname -a", timeout=9))
        self.assertTrue(result.ok)
        self.assertEqual(result.text(), "remote output")
        with mock.patch(
            "grid_core.sandbox.run_machine_command",
            return_value="Exit code 2:\ndenied",
        ):
            failed = backend.run(ExecutionJob(command="false"))
        self.assertFalse(failed.ok)
        self.assertEqual(failed.exit_code, 2)
        self.assertIn("Exit code 2", failed.text())
        self.assertIn("denied", failed.text())
        self.assertTrue(backend.status()["configured"])


class ServerlessBackendTests(unittest.TestCase):
    def test_parse_machine_validation_redaction_and_doctor(self):
        config = serverless_config()
        machines = parse_machines(config)
        cloud = machines["cloud"]
        self.assertTrue(cloud["valid"], cloud["errors"])
        self.assertEqual(cloud["workspace"], "grid-project")
        listing = machines_text(config)
        info = machine_info_text(config, "cloud")
        doctor = machines_doctor_text(config)
        for text in (listing, info, doctor):
            self.assertNotIn("cloud-secret-token", text)
            self.assertNotIn("query-secret", text)
        self.assertIn("serverless https://sandbox.example", listing)
        self.assertIn("token: configured", info)
        self.assertIn("serverless ready", doctor)

        bad_http = parse_machines(
            {
                "security": {
                    "machines": {
                        "cloud": serverless_machine(url="http://sandbox.example/run")
                    }
                }
            }
        )["cloud"]
        self.assertFalse(bad_http["valid"])
        self.assertIn("https is required", " ".join(bad_http["errors"]))
        bad_token = parse_machines(
            {
                "security": {
                    "machines": {
                        "cloud": serverless_machine(token="")
                    }
                }
            }
        )["cloud"]
        self.assertFalse(bad_token["valid"])
        self.assertIn("token is required", " ".join(bad_token["errors"]))
        loopback = parse_machines(
            {
                "security": {
                    "machines": {
                        "local": serverless_machine(
                            url="http://127.0.0.1:9000/run", token=""
                        )
                    }
                }
            }
        )["local"]
        self.assertTrue(loopback["valid"], loopback["errors"])
        embedded = parse_machines(
            {
                "security": {
                    "machines": {
                        "cloud": serverless_machine(
                            url="https://user:pass@sandbox.example/run"
                        )
                    }
                }
            }
        )["cloud"]
        self.assertFalse(embedded["valid"])
        self.assertIn("embedded credentials", " ".join(embedded["errors"]))
        bad_status = parse_machines(
            {
                "security": {
                    "machines": {
                        "cloud": serverless_machine(
                            status_url="http://sandbox.example/status"
                        )
                    }
                }
            }
        )["cloud"]
        self.assertFalse(bad_status["valid"])
        self.assertIn("status_url is invalid", " ".join(bad_status["errors"]))

    def test_sync_run_via_sandbox_sends_protocol_and_redacts_errors(self):
        transport, calls = fake_transport(
            [
                {
                    "status_code": 200,
                    "json": {"ok": True, "exit_code": 0, "stdout": "cloud hello"},
                }
            ]
        )
        config = serverless_config()
        with mock.patch(
            "grid_core.execution.serverless.serverless_transport", transport
        ):
            result = run_sandboxed(
                "echo hi", "/local/workspace", timeout=12, config=config
            )
        self.assertEqual(result, "cloud hello")
        call = calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["url"], "https://sandbox.example/run?key=query-secret")
        self.assertEqual(
            call["headers"]["Authorization"], "Bearer cloud-secret-token"
        )
        self.assertEqual(call["payload"]["action"], "run")
        self.assertEqual(call["payload"]["command"], "echo hi")
        self.assertEqual(call["payload"]["workspace"], "grid-project")
        self.assertEqual(call["payload"]["timeout_seconds"], 12)
        self.assertEqual(call["payload"]["kind"], "shell")
        self.assertTrue(call["payload"]["job_id"].startswith("job-"))
        self.assertEqual(call["config"], config)

        failure_transport, _ = fake_transport(
            [
                {
                    "status_code": 400,
                    "json": {"error": "bad token cloud-secret-token"},
                }
            ]
        )
        with mock.patch(
            "grid_core.execution.serverless.serverless_transport",
            failure_transport,
        ):
            failed = run_sandboxed("echo hi", "/workspace", config=config)
        self.assertIn("HTTP 400", failed)
        self.assertIn("bad token [redacted]", failed)
        self.assertNotIn("cloud-secret-token", failed)

        exit_transport, _ = fake_transport(
            [
                {
                    "status_code": 200,
                    "json": {"ok": False, "exit_code": 3, "stderr": "remote failed"},
                }
            ]
        )
        with mock.patch(
            "grid_core.execution.serverless.serverless_transport", exit_transport
        ):
            exit_result = run_sandboxed("false", "/workspace", config=config)
        self.assertEqual(exit_result, "Serverless exit code 3:\nremote failed")

    def test_default_transport_enforces_egress_allowlist_before_network(self):
        config = {
            "security": {
                "network": {"mode": "allowlist", "allow": ["other.example"]},
                "sandbox": {"mode": "serverless", "machine": "cloud"},
                "machines": {
                    "cloud": serverless_machine(url="https://blocked.example/run")
                },
            }
        }
        result = run_sandboxed("echo hi", "/workspace", config=config)
        self.assertIn("blocked", result)
        self.assertIn("security.network", result)
        self.assertNotIn("cloud-secret-token", result)

    def test_async_polling_stream_cancel_status_and_cleanup(self):
        responses = [
            {
                "status_code": 202,
                "json": {
                    "accepted": True,
                    "job_id": "remote-1",
                    "status": "queued",
                    "status_url": "https://sandbox.example/status",
                    "cancel_url": "https://sandbox.example/cancel",
                },
            },
            {
                "status_code": 200,
                "json": {"job_id": "remote-1", "status": "running"},
            },
            {
                "status_code": 200,
                "json": {
                    "job_id": "remote-1",
                    "status": "completed",
                    "exit_code": 0,
                    "stdout": "async done",
                },
            },
        ]
        transport, calls = fake_transport(responses)
        config = serverless_config()
        entry = parse_machines(config)["cloud"]
        backend = get_execution_backend(
            "serverless",
            config=config,
            machine=entry,
            policy=sandbox_policy(config),
            transport=transport,
        )
        job = ExecutionJob(command="sleep 1", timeout=30, kind="shell")
        events = list(backend.stream(job))
        self.assertEqual(
            [event.type for event in events],
            ["started", "status", "status", "completed"],
        )
        self.assertEqual(events[1].data["status"], "queued")
        self.assertEqual(events[2].data["status"], "running")
        self.assertEqual(events[-1].data["result"]["stdout"], "async done")
        self.assertEqual(
            [call["payload"].get("action") for call in calls],
            ["run", "status", "status"],
        )
        self.assertEqual(calls[1]["url"], "https://sandbox.example/status")
        self.assertEqual(calls[1]["payload"]["job_id"], "remote-1")
        event_text = json.dumps([event.to_dict() for event in events])
        self.assertNotIn("cloud-secret-token", event_text)
        self.assertNotIn("query-secret", event_text)

        status_backend = get_execution_backend(
            "serverless",
            config=config,
            machine=entry,
            transport=fake_transport(
                [{"status_code": 200, "json": {"status": "running", "job_id": "j9"}}]
            )[0],
        )
        status = status_backend.job_status("j9")
        self.assertTrue(status["ok"])
        self.assertEqual(status["status"], "running")
        self.assertTrue(status["running"])

        cleanup_transport, cleanup_calls = fake_transport(
            [{"status_code": 200, "json": {"ok": True}}]
        )
        cleanup_backend = get_execution_backend(
            "serverless", config=config, machine=entry, transport=cleanup_transport
        )
        cleanup_backend.cleanup()
        self.assertEqual(cleanup_calls[-1]["payload"]["action"], "cleanup")
        self.assertEqual(cleanup_calls[-1]["payload"]["workspace"], "grid-project")

    def test_async_cancel_token_and_timeout_call_cancel_endpoint(self):
        cancel_event = threading.Event()
        state = {"status_calls": 0}

        def cancelling_transport(method, url, headers, payload, timeout, config=None):
            action = (payload or {}).get("action")
            if action == "run":
                return {
                    "status_code": 202,
                    "json": {
                        "accepted": True,
                        "job_id": "remote-cancel",
                        "status": "queued",
                        "cancel_url": "https://sandbox.example/cancel",
                    },
                }
            if action == "status":
                state["status_calls"] += 1
                cancel_event.set()
                return {
                    "status_code": 200,
                    "json": {"job_id": "remote-cancel", "status": "running"},
                }
            if action == "cancel":
                state["cancelled"] = True
                return {"status_code": 200, "json": {"ok": True}}
            return {"status_code": 200, "json": {"ok": True}}

        config = serverless_config()
        entry = parse_machines(config)["cloud"]
        backend = get_execution_backend(
            "serverless",
            config=config,
            machine=entry,
            transport=cancelling_transport,
        )
        result = backend.run(
            ExecutionJob(command="sleep 100", timeout=30), cancel_token=cancel_event
        )
        self.assertTrue(result.cancelled)
        self.assertEqual(result.text(), "Command cancelled by user.")
        self.assertTrue(state.get("cancelled"))

        timeout_states = []

        def always_running(method, url, headers, payload, timeout, config=None):
            action = (payload or {}).get("action")
            if action == "run":
                return {
                    "status_code": 202,
                    "json": {
                        "accepted": True,
                        "job_id": "remote-timeout",
                        "status": "running",
                    },
                }
            if action == "status":
                return {
                    "status_code": 200,
                    "json": {"job_id": "remote-timeout", "status": "running"},
                }
            timeout_states.append(action)
            return {"status_code": 200, "json": {"ok": True}}

        timeout_config = serverless_config(
            poll_interval_seconds=0.05, max_wait_seconds=1
        )
        timeout_entry = parse_machines(timeout_config)["cloud"]
        timeout_backend = get_execution_backend(
            "serverless",
            config=timeout_config,
            machine=timeout_entry,
            transport=always_running,
        )
        started = time.monotonic()
        timed_out = timeout_backend.run(
            ExecutionJob(command="sleep 100", timeout=5)
        )
        self.assertTrue(timed_out.timed_out)
        self.assertIn("timed out", timed_out.text())
        self.assertIn("cancel", timeout_states)
        self.assertLess(time.monotonic() - started, 5)

    def test_status_redaction_custom_auth_header_and_cancel_method(self):
        config = serverless_config(
            auth_header="X-Cloud-Token",
            auth_scheme="",
            status_url="https://sandbox.example/status",
            cancel_url="https://sandbox.example/cancel",
        )
        entry = parse_machines(config)["cloud"]
        transport, calls = fake_transport(
            [{"status_code": 200, "json": {"ok": True, "stdout": "done"}}]
        )
        backend = get_execution_backend(
            "serverless", config=config, machine=entry, transport=transport
        )
        result = backend.run(ExecutionJob(command="echo hi"))
        self.assertTrue(result.ok)
        self.assertEqual(calls[0]["headers"]["X-Cloud-Token"], "cloud-secret-token")
        self.assertNotIn("Authorization", calls[0]["headers"])
        detail = json.dumps(
            {
                "status": backend.status(),
                "result": result.to_dict(),
                "events": [event.to_dict() for event in backend.stream(ExecutionJob(command="x"))],
            }
        )
        self.assertNotIn("cloud-secret-token", detail)
        self.assertNotIn("query-secret", detail)
        self.assertTrue(backend.status()["supports_cleanup"])

        cancel_transport, cancel_calls = fake_transport(
            [{"status_code": 200, "json": {"ok": True}}]
        )
        cancel_backend = get_execution_backend(
            "serverless", config=config, machine=entry, transport=cancel_transport
        )
        self.assertTrue(cancel_backend.cancel("job-77"))
        self.assertEqual(cancel_calls[0]["url"], "https://sandbox.example/cancel")
        self.assertEqual(cancel_calls[0]["payload"]["action"], "cancel")
        self.assertEqual(cancel_calls[0]["payload"]["job_id"], "job-77")

    def test_serverless_workflow_routing_permissions_and_machines_tool(self):
        self.assertFalse(
            host_fallback_required(
                {"mode": "auto", "backend": "serverless", "machine": "cloud"}
            )
        )
        self.assertFalse(
            host_fallback_required({"mode": "serverless", "backend": "serverless"})
        )
        config = serverless_config()
        policy = sandbox_policy(config)
        self.assertEqual(policy["mode"], "serverless")
        with mock.patch.object(grid_tools, "load_config", return_value=config), \
                mock.patch.object(
                    grid_tools, "run_sandboxed", return_value="tool cloud"
                ) as sandbox_run:
            printed = grid_tools.Tools._run_command("echo hi")
        self.assertEqual(printed, "tool cloud")
        sandbox_run.assert_called_once()
        self.assertEqual(sandbox_run.call_args.args[0], "echo hi")

        with mock.patch.object(grid_tools, "load_config", return_value=config), \
                mock.patch.object(
                    grid_tools, "run_sandboxed", return_value="code cloud"
                ) as sandbox_run:
            printed_code = grid_tools.Tools._run_code("print(1)")
        self.assertEqual(printed_code, "code cloud")
        self.assertIn("python -c", sandbox_run.call_args.args[0])

        with mock.patch.object(
            machines_mod, "load_config", return_value=config
        ), mock.patch.object(
            machines_mod, "run_sandboxed", return_value="machines cloud"
        ) as machines_run:
            result = machines_mod.machines_main("run cloud | echo hi")
        self.assertEqual(result, "machines cloud")
        kwargs = machines_run.call_args.kwargs
        self.assertEqual(kwargs.get("machine"), "cloud")
        self.assertEqual(kwargs.get("config"), config)

    def test_security_audit_flags_missing_machine_and_blocked_endpoint(self):
        missing = {
            "security": {
                "sandbox": {"mode": "serverless", "backend": "serverless"},
                "machines": {},
            }
        }
        codes = {row["code"] for row in security_audit(missing)}
        self.assertIn("serverless_machine_missing", codes)

        blocked = serverless_config()
        blocked["security"]["network"] = {"mode": "allowlist", "allow": []}
        codes = {row["code"] for row in security_audit(blocked)}
        self.assertIn("serverless_host_not_allowed", codes)

        unusable = {
            "security": {
                "sandbox": {
                    "mode": "serverless",
                    "backend": "serverless",
                    "machine": "missing",
                },
                "machines": {},
            }
        }
        codes = {row["code"] for row in security_audit(unusable)}
        self.assertIn("serverless_machine_unusable", codes)


if __name__ == "__main__":
    unittest.main()
