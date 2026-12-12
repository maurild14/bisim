"""Check migration permissions and recovery using real snapshots and a scripted browser."""

import io
import json
import os
import sqlite3
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from test_coordinator import Browser
from test_repair import RUNTIME

from bisim.cli import main
from bisim.coordinator import execute
from bisim.disclosure import public_report
from bisim.migration import Migrations, handoff, restore_migration
from bisim.project import DEFAULT_STORE, FLASK_STORE
from bisim.registry import EVIDENCE_TTL, Registry, RegistryError
from bisim.review import Review
from bisim.source import ConfigurationError, freeze, snapshot

ENVIRONMENT = {**RUNTIME, "python": "3.11.0", "flask": "3.1.0"}
PASS = [9000] * 3 + [10000] * 3


class MigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Path(__file__).resolve().parents[1]
        cls.pages = snapshot(base, "4968138", DEFAULT_STORE)
        cls.app = snapshot(base, "bf82756", DEFAULT_STORE)
        cls.flask = snapshot(base, "224eceb", FLASK_STORE)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "project"
        self.root.mkdir()
        self.registry = Registry(self.root.parent)
        self.viewer = Migrations(self.root, self.registry)
        self.stores = {
            (store.revision, folder): store
            for store, folder in (
                (self.pages, DEFAULT_STORE),
                (self.app, DEFAULT_STORE),
                (self.flask, FLASK_STORE),
            )
        }
        self.stores["HEAD", FLASK_STORE] = self.flask
        for name, value in (
            ("project.snapshot", lambda root, rev, folder, **kw: self.stores[rev, folder]),
            ("migration.Sandbox", lambda: SimpleNamespace(diagnose=lambda: ENVIRONMENT)),
        ):
            mocked = patch("bisim." + name, value)
            mocked.start()
            self.addCleanup(mocked.stop)
        launcher = patch("bisim.migration.launch")
        self.launch = launcher.start()
        self.addCleanup(launcher.stop)

    def request(self, operation, **data):
        return self.viewer.dispatch("migration" + operation, data)

    def preview(self, **changes):
        data = {
            "target": "flask",
            "flow": "wholesale",
            "missing": [],
            "reference": self.pages.revision,
            "candidate": "HEAD",
        }
        data.update(changes)
        scope = self.request("preview", **data)
        return {**data, "proof": scope["proof"], "candidate": scope["candidate"]["revision"]}

    def approve(self, **changes):
        return self.request("approve", **self.preview(**changes))

    def decide(self, action, status):
        return self.request(action, id=status["id"], run_id=status["run_id"])

    def submit(self, key, content=None):
        return handoff(self.root, self.registry, key, content)

    def finish(self, amounts=PASS):
        key = self.request("status")["run_id"]
        row = self.registry.get(key)
        stores = restore_migration(self.root, self.registry, row)
        runner = Browser(amounts)
        result = execute(self.registry, key, stores, runner)
        self.assertEqual([f for _, f in runner.calls][:3], [row["plan"]["flows"][0]] * 3)
        return result

    def test_approval_binds_resolved_commits_flow_target_and_readers(self):
        self.assertIsNone(self.request("status"))
        data = self.preview()
        for change in (
            {"flow": "retail"},
            {"missing": ["candidate"]},
            {"candidate": "HEAD"},
            {"file": "another.py"},
            {"target": "app", "candidate": self.app.revision},
            {"target": "other"},
            {"proof": "different"},
        ):
            with self.subTest(change=change), self.assertRaises(ConfigurationError):
                self.request("approve", **{**data, **change})
        ready = self.request("approve", **data)
        self.assertEqual(ready, self.request("approve", **data))
        self.assertEqual(ready["state"], "ready")
        self.assertEqual(ready["dependencies"], ["retail"])
        with self.assertRaises(ConfigurationError):
            self.approve(flow="retail")
        self.decide("reject", ready)
        with self.assertRaises(ConfigurationError):
            self.submit(ready["id"])
        self.assertFalse(self.registry.list_runs())

    def test_cli_transports_only_the_authorized_file_and_a_receipt(self):
        key = self.approve()["id"]

        def command(data=None, expected=0):
            args = ["migration", key, "--json"]
            if data is not None:
                args.append("--submit")
            with (
                patch("bisim.cli.project_root", return_value=self.root),
                patch("bisim.cli.private_directory", return_value=self.root.parent),
                patch("sys.stdin", SimpleNamespace(buffer=io.BytesIO(data or b""))),
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(main(args), expected)
                return json.loads(output.getvalue())

        task = command()
        self.assertEqual(task, {"schema_version": 1, **self.submit(key)})
        for data in (b"\xff", b"x" * 131073, task["source"].encode()):
            self.assertIn("error", command(data, expected=3))
        change = task["source"] + "# private-marker\n"
        receipt = command(change.replace("\n", "\r\n").encode("utf-8-sig"))
        self.assertEqual(receipt, {"schema_version": 1, "submitted": True})
        self.assertEqual(command(change.encode()), receipt)
        self.launch.assert_called_once()
        self.assertIn("error", command(expected=3))
        self.assertEqual(self.request("status")["state"], "checking")

    def test_scoped_flask_overlay_survives_restart_and_needs_review(self):
        ready = self.approve()
        key = ready["id"]
        task = self.submit(key)
        self.assertEqual(task["file"], "examples/python-store/checkout.py")
        self.assertEqual(task["source"].encode(), self.flask.files()["checkout.py"])
        self.assertNotIn("reference", task)
        change = task["source"] + "# private-marker\n"
        for invalid in (
            task["source"],
            "",
            change.rstrip(),
            change + "\u202e\n",
            "x" * 32768 + "\n",
        ):
            with self.assertRaises(ConfigurationError):
                self.submit(key, invalid)
        with ThreadPoolExecutor(max_workers=2) as pool:
            receipts = list(pool.map(lambda _: self.submit(key, change), range(2)))
        self.assertEqual(receipts, [{"submitted": True}] * 2)
        self.launch.assert_called_once()
        self.viewer = Migrations(self.root, Registry(self.root.parent))
        checking = self.request("status")
        self.assertEqual(checking["state"], "checking")
        for action in (
            lambda: self.submit(key, change + "# two\n"),
            lambda: self.submit(key),
            lambda: self.request("run", id=key),
            lambda: self.decide("accept", checking),
            lambda: self.decide("reject", ready),
        ):
            with self.assertRaises(ConfigurationError):
                action()
        row = self.finish()
        self.assertEqual(row["plan"]["mode"], "migration")
        self.assertEqual(row["plan"]["reference"], ready["reference"])
        self.assertNotEqual(row["plan"]["candidate"]["sha256"], ready["candidate"]["sha256"])
        review = self.request("status", id=key)
        self.assertTrue(review["can_accept"])
        self.assertEqual(review["state"], "review")
        self.assertIn("+++ b/examples/python-store/checkout.py", review["diff"])
        self.assertIn("private-marker", review["diff"])
        with self.assertRaises(ConfigurationError):
            self.approve()
        with self.assertRaises(ConfigurationError):
            self.request("accept", id=key, run_id="0" * 32)
        accepted = self.decide("accept", review)
        self.assertEqual(accepted["state"], "accepted")
        self.assertEqual(self.decide("accept", review), accepted)
        self.assertEqual(self.approve(flow="retail")["state"], "ready")
        self.assertEqual(self.request("status", run_id=row["id"]), accepted)
        self.assertFalse(list(self.root.iterdir()))
        history = self.registry.history(row["id"])
        self.assertIn("migration_accepted", [entry["action"] for entry in history])
        for private in ("private-marker", key, task["file"]):
            self.assertNotIn(private, json.dumps([public_report(row), history]))
        self.registry.purge(row["id"])
        self.assertNotIn(b"private-marker", self.registry.path.read_bytes())
        with self.assertRaises(RegistryError):
            self.request("status", id=key)

    def test_nextjs_retail_edit_must_also_preserve_wholesale(self):
        ready = self.approve(flow="retail", target="app", candidate=self.app.revision)
        key = ready["id"]
        task = self.submit(key)
        self.assertEqual(task["file"], "examples/store/lib/orders.js")
        self.submit(key, task["source"] + "// private-marker\n")
        row = self.finish([10000] * 3 + [9000, 9000, 10000])
        self.assertEqual(row["plan"]["flows"], ["retail", "wholesale"])
        self.assertEqual([c["verdict"] for c in row["result"]["cases"]], ["pass", "regression"])
        review = self.request("status")
        self.assertFalse(review["can_accept"])
        with self.assertRaises(ConfigurationError):
            self.decide("accept", review)
        rejected = self.decide("reject", review)
        self.assertIsNone(rejected["diff"])
        self.assertNotIn(b"private-marker", self.registry.path.read_bytes())
        self.assertNotEqual(self.approve()["id"], key)

    def test_each_missing_reader_blocks_handoff_and_decision(self):
        for side in ("candidate", "reference"):
            ready = self.approve(missing=[side])
            self.assertIsNone(ready["file"])
            with self.assertRaises(ConfigurationError):
                self.submit(ready["id"])
            with self.assertRaises(ConfigurationError):
                self.submit(ready["id"], "# private\n")
            self.request("run", id=ready["id"])
            key = self.request("status")["run_id"]
            row = self.registry.get(key)
            stores = restore_migration(self.root, self.registry, row)
            execute(self.registry, key, stores, Browser(PASS))
            review = self.request("status")
            self.assertFalse(review["can_accept"])
            with self.assertRaises(ConfigurationError):
                self.decide("accept", review)
            self.decide("reject", review)

    def test_private_file_can_only_run_as_an_unchanged_candidate(self):
        private = freeze({**self.flask.files(), "checkout.py": b"# private\n"}, "a" * 40)
        self.stores[private.revision, FLASK_STORE] = private
        ready = self.approve(candidate=private.revision)
        self.assertIsNone(ready["file"])
        with self.assertRaises(ConfigurationError):
            self.submit(ready["id"])
        first = self.request("run", id=ready["id"])
        self.assertEqual(first, self.request("run", id=ready["id"]))
        self.launch.assert_called_once()
        self.assertEqual(self.finish()["plan"]["candidate"], ready["candidate"])
        self.assertEqual(self.decide("accept", first)["state"], "accepted")

    def test_changed_snapshot_runtime_or_incomplete_report_blocks_acceptance(self):
        checking = self.request("run", id=self.approve()["id"])
        row = self.finish()
        self.assertTrue(self.request("status")["can_accept"])
        with (
            patch.dict(self.stores, {(self.flask.revision, FLASK_STORE): self.app}),
            self.assertRaises(ConfigurationError),
        ):
            self.decide("accept", checking)
        result = row["result"]
        plan = row["plan"]
        for bad_plan, bad_result in (
            (plan, {**result, "cases": result["cases"][:1]}),
            ({**plan, "runtime": {**ENVIRONMENT, "node": "1.0.0"}}, result),
            (
                plan,
                {**result, "cases": [result["cases"][0], {**result["cases"][1], "evidence": {}}]},
            ),
        ):
            with closing(sqlite3.connect(self.registry.path)) as db, db:
                db.execute(
                    "UPDATE runs SET plan=?, result=? WHERE id=?",
                    (json.dumps(bad_plan), json.dumps(bad_result), row["id"]),
                )
            self.assertFalse(self.request("status")["can_accept"])
            with self.assertRaises(ConfigurationError):
                self.decide("accept", checking)
        self.decide("reject", checking)

    def test_orphaned_comparison_cannot_pass_or_run_twice(self):
        checking = self.request("run", id=self.approve()["id"])
        with patch("time.time", return_value=time.time() + 901):
            review = self.request("status")
            self.assertEqual(review["state"], "review")
            self.assertFalse(review["can_accept"])
            with self.assertRaises(ConfigurationError):
                self.decide("accept", checking)
            self.assertEqual(self.request("run", id=review["id"]), review)
            self.launch.assert_called_once()
            self.decide("reject", review)

    def test_expiry_revokes_task_and_invalidates_old_preview(self):
        approval = self.preview()
        ready = self.request("approve", **approval)
        with patch("time.time", return_value=time.time() + EVIDENCE_TTL + 1):
            self.assertIsNone(self.request("status"))
            with self.assertRaises(RegistryError):
                self.submit(ready["id"])
            with self.assertRaises(ConfigurationError):
                self.request("approve", **approval)
            checking = self.request("run", id=self.approve()["id"])
            self.finish()
        self.registry.purge(checking["run_id"])
        with self.assertRaises(RegistryError):
            self.decide("accept", checking)


@unittest.skipUnless(os.getenv("BISIM_E2E") == "1", "requires isolated Chromium runtime")
class LiveMigrationTests(unittest.TestCase):
    def test_worker_reports_missing_candidate_reader_after_viewer_restart(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as home, patch.dict(os.environ, BISIM_STATE_HOME=home):
            viewer = Review(root)
            data = {
                "target": "flask",
                "flow": "retail",
                "reference": "4968138",
                "candidate": "224eceb",
                "missing": ["candidate"],
            }
            scope = viewer.dispatch("migrationpreview", data)
            self.assertIsNone(scope["file"])
            for side in ("reference", "candidate"):
                data[side] = scope[side]["revision"]
            approved = viewer.dispatch("migrationapprove", {**data, "proof": scope["proof"]})
            key = approved["id"]
            denied = subprocess.run(
                [sys.executable, "-m", "bisim", "migration", key, "--json"],
                cwd=root,
                check=False,
                capture_output=True,
                timeout=30,
            )
            self.assertEqual(denied.returncode, 3)
            self.assertNotIn("source", json.loads(denied.stdout))
            # Retain the real detached process until it exits, including on Windows.
            launch = subprocess.Popen
            workers = []

            def track(command, **options):
                process = launch(command, **options)
                if "bisim.project" in command:
                    workers.append(process)
                return process

            with patch("subprocess.Popen", track):
                run = viewer.dispatch("migrationrun", {"id": key})
            self.assertEqual(run["state"], "checking")
            reopened = Review(root)
            self.assertEqual(len(workers), 1)
            self.assertEqual(workers[0].wait(timeout=480), 0)
            state = reopened.dispatch("migrationstatus", {})
            self.assertEqual(state["state"], "review")
            self.assertFalse(state["can_accept"])
            report = reopened.dispatch("read", {"id": run["run_id"]})["run"]
            self.assertEqual(report["exit_code"], 2)
            result = report["result"]
            self.assertEqual(result["verdict"], "inconclusive")
            self.assertEqual([c["flow"] for c in result["cases"]], ["retail", "wholesale"])
            for case in result["cases"]:
                self.assertIn("missing_reader", case["coverage"]["gaps"]["candidate"])
                self.assertIsNone(case["evidence"]["candidate"]["orders"])
                self.assertEqual(len(case["evidence"]["reference"]["orders"]), 1)
            decision = {"id": key, "run_id": run["run_id"]}
            with self.assertRaises(ConfigurationError):
                reopened.dispatch("migrationaccept", decision)
            self.assertEqual(reopened.dispatch("migrationreject", decision)["state"], "rejected")
