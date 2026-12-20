"""Public v2 path through the inventory, trusted runtimes and evaluator."""

import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from bisim import adapters, rehearsal
from bisim.cli import main
from bisim.evaluator import evaluate
from bisim.viewer import Server


class Rules(unittest.TestCase):
    def setUp(self):
        self.operation = {
            "schema": "operation/v2",
            "id": "library.return",
            "required": [
                {"rule": "borrower", "type": "string", "expected": "S-08"},
                {"rule": "returns", "type": "cardinality", "expected": 1},
                {"rule": "fee", "type": "decimal", "expected": "0.10"},
                {"rule": "open", "type": "boolean", "expected": False},
                {"rule": "serial", "type": "bigint", "expected": "9007199254740993"},
            ],
        }
        self.records = [
            {
                "schema": "evidence/v2",
                "side": label,
                "facts": [
                    {"rule": r["rule"], "type": r["type"], "value": r["expected"]}
                    for r in self.operation["required"]
                ],
            }
            for label in ("reference", "repeat", "target")
        ]

    def check(self):
        return evaluate(self.operation, *self.records)

    def test_same_totals_changed_borrower_duplicate_and_gap(self):
        self.assertEqual(self.check()["verdict"], "pass")
        target = self.records[2]["facts"]
        target[0]["value"] = "S-32"
        target[1]["value"] = 2
        target.pop()
        result = self.check()
        self.assertEqual(
            result["first_difference"], {"rule": "borrower", "expected": "S-08", "observed": "S-32"}
        )
        self.assertEqual(len(result["violations"]), 2)
        self.assertEqual(result["verdict"], "regression")
        self.assertFalse(result["coverage"]["complete"])

    def test_unstable_and_wrong_reference(self):
        self.records[1]["facts"][0]["value"] = "S-32"
        self.assertEqual(self.check()["verdict"], "inconclusive")
        self.records[0]["facts"][0]["value"] = "S-32"
        self.assertEqual(self.check()["coverage"]["gaps"][0]["reason"], "unexpected_reference")

    def test_no_coercion_no_extra_evidence_no_empty_plan(self):
        for index, value in [(1, True), (1, -1), (2, 0.1), (3, 0), (4, 9007199254740993)]:
            fact = self.records[2]["facts"][index]
            with patch.dict(fact, value=value), self.assertRaises(ValueError):
                self.check()
        with patch.dict(self.operation, required=[]), self.assertRaises(ValueError):
            self.check()
        with patch.dict(self.records[0], schema="evidence/v1"), self.assertRaises(ValueError):
            self.check()
        with patch.dict(self.records[0], extra=True), self.assertRaises(ValueError):
            self.check()
        facts = self.records[2]["facts"]
        facts.append(facts[0])
        with self.assertRaises(ValueError):
            self.check()


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.home = self.base / "private"
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.left = self.base / "private-marker"
        self.right = self.base / "rewrite"
        self.left.mkdir()
        self.right.mkdir()
        (self.left / "requirements.txt").write_text("flask", encoding="utf8")
        (self.right / "package.json").write_text(
            '{"name":"private-marker","main":"private-marker"}', encoding="utf8"
        )
        self.pair = ["--source", str(self.left), "--target", str(self.right)]

    def call(self, *args, code=0):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            status = main(["project", *args, "--json"])
        raw = output.getvalue()
        self.assertNotIn("private-marker", raw)
        self.assertNotIn(self.base.name, raw)
        self.assertEqual(status, code)
        record = json.loads(raw)
        self.assertEqual(record["schema_version"], 2)
        return record

    def test_legacy_inventory_expires_on_read_and_can_be_recollected(self):
        record = self.call("inspect", *self.pair, "--save")
        [file] = self.home.rglob("*.json")
        os.utime(file, (1, 1))
        self.call("show", record["id"], code=3)
        self.assertFalse(file.exists())
        self.assertEqual(record, self.call("inspect", *self.pair, "--save"))
        self.assertEqual(record, self.call("show", record["id"]))

    def test_passive_and_idempotent_no_state_in_either_tree(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            record = self.call("inspect", *self.pair)
            self.assertFalse(self.home.exists())
            self.assertEqual(record, self.call("inspect", *self.pair, "--save"))
            self.assertEqual(record, self.call("inspect", *self.pair, "--save"))
            self.assertEqual(record, self.call("show", record["id"]))
            self.assertIsNone(self.call("inspect", "--source", str(self.left))["target"])
            self.assertEqual(len(list(self.home.rglob("*.json"))), 1)
            for project in (self.left, self.right):
                with patch.dict(os.environ, BISIM_STATE_HOME=str(project / "state")):
                    self.call("inspect", *self.pair, "--save", code=3)
                    self.assertFalse((project / "state").exists())

    def test_x2_separate_repositories_grants_pin_and_revoke(self):
        if not shutil.which("node"):
            self.skipTest("Node required for the cross-language example")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        for name, directory in zip(adapters.NAMES, (self.left, self.right)):
            subprocess.run(
                ["git", "init", "--quiet", "--template="],
                cwd=directory,
                env=env,
                capture_output=True,
                check=True,
                timeout=10,
            )
            shutil.copyfile(adapters.program(name), directory / adapters.program(name).name)
        self.call("compare", *self.pair, "--confirm", code=3)
        for name in adapters.NAMES:
            self.call("adapter", "install", name, "--confirm")
        for case, code in [("control", 0), ("changed", 1), ("missing", 2), ("reset-failed", 3)]:
            result = self.call("compare", *self.pair, "--case", case, "--confirm", code=code)
            if code == 3:
                self.assertEqual(result["error"], "reset_failed")
                self.assertNotIn("decision", result)
            else:
                self.assertEqual(result, self.call("show", result["id"], code=code))
                self.assertEqual(
                    result["decision"]["verdict"], ["pass", "regression", "inconclusive"][code]
                )
                self.assertEqual(result["plan"]["project"], self.call("inspect", *self.pair)["id"])
        self.call("adapter", "revoke", "node", "--confirm")
        self.call("compare", *self.pair, "--confirm", code=3)
        self.call("adapter", "install", "node", "--confirm")
        (self.right / "returns.cjs").write_text("throw Error()", encoding="ascii")
        self.call("compare", *self.pair, "--confirm", code=3)

    def test_incomplete_persistence_and_preview_cannot_write(self):
        with patch("bisim.harness.run", side_effect=AssertionError):
            self.call("compare", "--channel", "http", "--allow-write")
            self.call("compare", "--channel", "http", *self.pair, "--confirm", code=3)
            plan = rehearsal.preview("http")
            plan["operation"]["required"].pop()
            plan["id"] = rehearsal.fingerprint({k: v for k, v in plan.items() if k != "id"})
            with self.assertRaises(ValueError):
                rehearsal.execute(rehearsal.directory(), plan)
        for extra in ([], ["--allow-write"]):
            record = self.call("compare", "--channel", "http", "--confirm", *extra, code=2)
            self.assertEqual(len(record["decision"]["coverage"]["gaps"]), 3)
            self.assertEqual(record, self.call("show", record["id"], code=2))

    def test_modified_and_noncanonical_state_blocked(self):
        record = self.call("compare", "--channel", "file", "--confirm")
        path = rehearsal.directory() / (record["id"] + ".json")
        data = path.read_bytes()
        for bad in (b'{"state":"finished",' + data[1:], data.replace(b'"pass"', b'"invalid"')):
            path.write_bytes(bad)
            self.call("show", record["id"], code=3)
        self.call("show", "../private-marker", code=3)
        record["decision"]["verdict"] = "regression"
        record.pop("id")
        record["id"] = rehearsal.fingerprint(record)
        rehearsal.save(rehearsal.directory(), record)
        self.call("show", record["id"], code=3)

    def test_single_record_viewer_rejects_other_operations(self):
        record = self.call("inspect", *self.pair)
        with Server(None, record=record) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            try:
                for op, status in (
                    ("record", 200),
                    ("history", 403),
                    ("rehearsal", 403),
                    ("folder", 403),
                ):
                    conn = http.client.HTTPConnection(*server.server_address, timeout=5)
                    conn.request(
                        "POST",
                        "/api/" + op,
                        "{}",
                        {
                            "Origin": server.origin,
                            "X-Bisim-Session": server.session,
                            "Content-Type": "application/json",
                        },
                    )
                    res = conn.getresponse()
                    self.assertEqual(res.status, status)
                    if status == 200:
                        self.assertEqual(json.loads(res.read()), record)
                    conn.close()
            finally:
                server.shutdown()
                thread.join()

    def test_cli_without_git(self):
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "bisim",
                "project",
                "compare",
                "--channel",
                "file",
                "--confirm",
                "--json",
            ],
            check=False,
            env=dict(os.environ, PATH=""),
            capture_output=True,
            timeout=12,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(json.loads(proc.stdout)["decision"]["verdict"], "pass")
