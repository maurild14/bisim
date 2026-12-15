"""Conformance kit for the v2 library adapter, using synthetic data only."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim import adapters


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


class AdapterTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def exercise(self, name):
        with self.assertRaisesRegex(adapters.AdapterError, "^adapter_not_installed$"):
            adapters.run(self.root, name, "control")
        pin = adapters.install(self.root, name)
        self.assertEqual(pin, adapters.install(self.root, name))
        self.assertTrue(adapters.installed(self.root, name))
        with self.assertRaisesRegex(adapters.AdapterError, "^adapter_changed$"):
            adapters.run(self.root, name, "control", expected_digest="0" * 64)
        with self.assertRaisesRegex(adapters.AdapterError, "^reset_failed$"):
            adapters.run(self.root, name, "reset-failed")
        for scenario, expected in (("control", 1), ("changed", 2), ("missing", None)):
            with self.subTest(scenario=scenario):
                facts = adapters.run(self.root, name, scenario, expected_digest=pin)
                self.assertEqual(
                    facts,
                    []
                    if expected is None
                    else [{"rule": "available", "type": "integer", "value": expected}],
                )
        adapters.revoke(self.root, name)
        adapters.revoke(self.root, name)
        self.assertFalse(adapters.installed(self.root, name))
        with self.assertRaisesRegex(adapters.AdapterError, "^adapter_not_installed$"):
            adapters.run(self.root, name, "control", expected_digest=pin)

    def test_python(self):
        self.exercise("python")

    @unittest.skipUnless(shutil.which("node"), "Node.js required for cross-language tests")
    def test_node(self):
        self.exercise("node")

    def test_disallow_other_paths_and_changed_code(self):
        path = self.root / "unknown.py"
        path.write_bytes(b"raise RuntimeError()")
        with patch.object(adapters.subprocess, "Popen") as spawn:
            with self.assertRaisesRegex(adapters.AdapterError, "^adapter_unavailable$"):
                adapters.install(self.root, str(path))
            adapters.install(self.root, "python")
            with (
                patch.object(adapters, "program", return_value=path),
                self.assertRaisesRegex(adapters.AdapterError, "^adapter_changed$"),
            ):
                adapters.run(self.root, "python", "control")
            with (
                patch.object(adapters, "_command", return_value=[str(path)]),
                self.assertRaisesRegex(adapters.AdapterError, "^adapter_not_installed$"),
            ):
                adapters.run(self.root, "python", "control")
            spawn.assert_not_called()

    def test_process_reaped_and_scratch_removed(self):
        adapters.install(self.root, "python")
        popen = subprocess.Popen
        children = []

        def record(*args, **kwargs):
            self.assertNotIn("BISIM_TEST_ONLY", kwargs["env"])
            child = popen(*args, **kwargs)
            children.append((child, kwargs["cwd"]))
            return child

        cases = (
            ("import time; time.sleep(60)", "deadline"),
            ("import time; time.sleep(60)", "cancelled"),
            ("print('x'*100000)", "adapter_protocol"),
            ("import sys; sys.exit(1)", "adapter_failed"),
        )
        for code, reason in cases:
            cmd = [sys.executable, "-I", "-S", "-c", code]
            with (
                self.subTest(reason=reason),
                patch.dict(os.environ, BISIM_TEST_ONLY="private"),
                patch.object(adapters, "_command", return_value=cmd),
                patch.object(adapters.subprocess, "Popen", side_effect=record),
            ):
                count = len(children)
                timeout = 0.5 if reason == "deadline" else 5

                def cancel(reason=reason, count=count):
                    return reason == "cancelled" and len(children) > count

                with self.assertRaisesRegex(adapters.AdapterError, f"^{reason}$"):
                    adapters.run(self.root, "python", "control", timeout=timeout, cancel=cancel)
                self.assertEqual(len(children), count + 1)
                child, scratch = children[-1]
                self.assertIsNotNone(child.returncode)
                self.assertTrue(child.stdout.closed)
                self.assertFalse(scratch.exists())

    def test_pre_cancelled(self):
        event = threading.Event()
        event.set()
        with patch.object(adapters.subprocess, "Popen") as spawn:
            with self.assertRaisesRegex(adapters.AdapterError, "^cancelled$"):
                adapters.run(self.root, "python", "control", cancel=event)
            spawn.assert_not_called()

    def test_revoke_while_running(self):
        adapters.install(self.root, "python")
        exchange = adapters._exchange

        def revoke(*args):
            raw = exchange(*args)
            adapters.revoke(self.root, "python")
            return raw

        with (
            patch.object(adapters, "_exchange", side_effect=revoke),
            self.assertRaisesRegex(adapters.AdapterError, "^adapter_not_installed$"),
        ):
            adapters.run(self.root, "python", "control")

    def test_invalid_replies_never_disclose_payloads(self):
        request_id = "1" * 32
        fact = {"rule": "available", "type": "integer", "value": 1}
        reply = {
            "schema": "reply/v2",
            "id": request_id,
            "operation": "library.return",
            "capabilities": ["reset", "invoke", "observe"],
            "reset": request_id,
            "facts": [fact],
        }
        raw = encode(reply)
        self.assertEqual(adapters._reply(raw, request_id), [fact])
        failures = [
            b"\xff\n",
            b"private\n",
            raw + raw,
            raw[:-1],
            raw.replace(b'"value":1', b'"value":2,"value":1'),
            encode(dict(reply, schema="reply/v3")),
            encode(dict(reply, operation="other")),
            encode(dict(reply, id="2" * 32)),
            encode(dict(reply, extra="private")),
            encode(dict(reply, capabilities=["invoke", "observe"])),
            encode(dict(reply, facts=[fact, fact])),
            encode(dict(reply, facts=[dict(fact, type="string")])),
            *(
                encode(dict(reply, facts=[dict(fact, value=x)]))
                for x in (1.0, True, -1, 3, "1", None)
            ),
        ]
        for index, data in enumerate(failures):
            with (
                self.subTest(index=index),
                self.assertRaisesRegex(adapters.AdapterError, "^adapter_protocol$"),
            ):
                adapters._reply(data, request_id)
        with self.assertRaisesRegex(adapters.AdapterError, "^reset_failed$"):
            adapters._reply(encode(dict(reply, reset="2" * 32)), request_id)

    def test_bad_requests_rejected_by_each_program(self):
        request = {
            "schema": "adapter/v2",
            "id": "1" * 32,
            "operation": "library.return",
            "capabilities": ["reset", "invoke", "observe"],
            "deadline_ms": int(time.time() * 1000) + 30000,
            "cancel": "terminate",
            "case": "control",
            "returns": ["north/17", "north/17"],
        }
        schema_path = adapters.program("python").with_name("adapter.schema.json")
        schema = json.loads(schema_path.read_text(encoding="utf-8"))["$defs"]
        self.assertEqual(set(schema["request"]["required"]), set(request))
        self.assertEqual(tuple(schema["capabilities"]["const"]), adapters.CAPABILITIES)
        self.assertEqual(tuple(schema["request"]["properties"]["case"]["enum"]), adapters.CASES)
        invalid = [
            encode(dict(request, capabilities=["invoke"])),
            encode(dict(request, schema="adapter/v3")),
            encode(dict(request, deadline_ms=1)),
            encode(dict(request, script="private")),
            encode(request).replace(b'"case":', b'"case":"changed","case":'),
        ]
        for name in adapters.NAMES:
            if name == "node" and not shutil.which("node"):
                continue
            command = adapters._command(name)
            program = adapters.program(name)
            (self.root / program.name).write_bytes(program.read_bytes())
            (self.root / "returns.txt").write_bytes(b"north/17\nnorth/17\n")
            deadline = time.monotonic() + 20
            reply = adapters._exchange(command, self.root, encode(request), deadline, None)
            self.assertEqual(set(json.loads(reply)), set(schema["reply"]["required"]))
            for index, raw in enumerate(invalid):
                with (
                    self.subTest(name=name, index=index),
                    self.assertRaisesRegex(adapters.AdapterError, "^adapter_failed$"),
                ):
                    adapters._exchange(command, self.root, raw, deadline, None)
