"""Authority, revocation and independent clients at public interfaces."""

import io
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

import test_repo_compare as compare

from bisim import repo_driver
from bisim.repo_agent import transport
from bisim.repo_cli import dispatch
from bisim.repo_store import Store
from scripts.repo_schemas import schemas


class PolicyTests(compare.Base):
    def test_schema_exports_are_current(self):
        for path, expected in schemas():
            self.assertEqual(json.loads(path.read_text()), json.loads(expected))

    def mcp(self, key, method):
        from bisim.protocol import MODERN, PREFIX

        packet = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": {
                "_meta": {
                    PREFIX + "protocolVersion": MODERN,
                    PREFIX + "clientCapabilities": {},
                    PREFIX + "clientInfo": {"name": "test", "version": "1"},
                }
            },
        }
        if method == "tools/call":
            packet["params"].update(name="read_report", arguments={})
        source = io.BytesIO((json.dumps(packet) + "\n").encode())
        sink = io.BytesIO()
        with (
            patch.object(sys, "stdin", io.TextIOWrapper(source)),
            patch.object(sys, "stdout", io.TextIOWrapper(sink)) as stdout,
        ):
            transport({"action": "mcp", "id": key})
            stdout.flush()
            return json.loads(sink.getvalue())["result"]

    def test_readonly_ci_parity_and_expiry(self):
        with patch.object(repo_driver, "observe", compare.observe):
            key = self.opened()["id"]
            compare.CompareTests.install(self, key, compare.scope())
            run = self.cli("run", key, "--confirm")
            report = self.cli("ci", run["id"], "--junit", self.root / "tests.xml")
            self.assertNotIn("checks", report)
            tools = self.mcp(run["id"], "tools/list")
            self.assertEqual([t["name"] for t in tools["tools"]], ["read_report"])
            self.assertEqual(report, self.mcp(run["id"], "tools/call")["structuredContent"])
            self.assertIn(run["id"], (self.root / "tests.xml").read_text())
            with patch("time.time", return_value=time.time() + 8 * 86400):
                self.cli("show", run["id"], code=3)
                self.assertFalse(Store().folder(key).exists())
            with (
                patch("time.time", return_value=time.time() + 31 * 86400),
                Store().transaction() as tx,
            ):
                self.assertFalse(tx.db.execute("SELECT * FROM repo_audit").fetchone())

    def test_one_launch_and_late_cancellation(self):
        key = self.opened()["id"]
        with patch.object(repo_driver, "observe", compare.observe):
            compare.CompareTests.install(self, key, compare.scope())
        started, release = Event(), Event()

        def waiting(*args, **kwargs):
            started.set()
            release.wait(15)
            return compare.observe(*args, **kwargs)

        request = {"action": "run", "id": key, "confirm": True}
        with (
            patch.object(repo_driver, "observe", side_effect=waiting) as op,
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            job = pool.submit(dispatch, request.copy())
            try:
                self.assertTrue(started.wait(15))
                response, code = dispatch(request)
                self.assertEqual(code, 0)
                self.assertEqual(response["state"], "running")
                self.assertIsNone(response["verdict"])
                self.cli("cancel", key, code=5)
            finally:
                release.set()
            self.assertEqual(job.result()[1], 5)
            self.assertEqual(op.call_count, 1)
            self.assertFalse(self.cli("status", key)["history"])

    def test_unconfirmed_provider_and_revoked_task(self):
        with (
            patch.object(repo_driver, "observe", compare.observe),
            patch("bisim.session.launch_session") as launch,
        ):
            key = self.cli(
                "open", "--mode", "migrate", "--language", "go", "--source", self.source
            )["id"]
            doc = compare.scope()
            doc.update(
                client="codex",
                max_starts=1,
                tasks=[{"id": "author", "operations": ["read"], "files": ["main.go"]}],
            )
            plan = self.root / "doc"
            plan.write_text(json.dumps(doc))
            self.cli("plan", key, "--import", plan, code=3)
            doc["share_context"] = True
            compare.CompareTests.install(self, key, doc)
            self.cli("run", key, "--client", "claude", "--confirm", code=3)
            self.assertFalse(launch.called)
            task = self.cli("run", key, "--client", "codex", "--confirm")["task"]
            self.cli("run", key, "--client", "codex", "--confirm")
            self.assertEqual(launch.call_count, 1)
            with patch.dict(os.environ, BISIM_REPO_TASK=task["id"]):
                self.assertEqual(
                    [r["name"] for r in self.mcp(None, "tools/list")["tools"]],
                    ["read_task", "submit_task"],
                )
                self.cli("cancel", key, code=5)
                self.cli("task", "read", code=3)
