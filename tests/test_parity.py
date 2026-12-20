"""A1. Open a real MCP comparison through the CLI and authenticated web viewer."""

import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from test_clients import isolated_environment

from bisim import __version__
from bisim.viewer import Server

ROOT = Path(__file__).resolve().parents[1]


def browser_cache():
    # Only reuse the Playwright browser binaries. Profiles and state are temporary.
    if location := os.getenv("PLAYWRIGHT_BROWSERS_PATH"):
        return location
    if os.name == "nt":
        cache = Path(os.environ["LOCALAPPDATA"])
    elif sys.platform == "darwin":
        cache = Path.home() / "Library/Caches"
    else:
        cache = Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache"))
    return str(cache / "ms-playwright")


@unittest.skipUnless(os.getenv("BISIM_PARITY_E2E") == "1", "requires Docker and viewer build")
class ParityTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "checkout"
        self.env = isolated_environment(base)
        executable = shutil.which("bisim", path=str(Path(sys.executable).parent))
        # Keep the trusted module separate from the project under comparison.
        self.launcher = [executable] if executable else [sys.executable, "-m", "bisim"]
        self.launcher.extend(["--project", str(self.root)])
        clone = subprocess.run(
            ["git", "clone", "--quiet", "--no-hardlinks", str(ROOT), str(self.root)],
            cwd=base,
            env=self.env,
            capture_output=True,
            check=False,
            timeout=45,
        )
        self.assertEqual(clone.returncode, 0, "Unable to clone the pilot history.")

    def connect(self, *candidate):
        self.cli("init", "--reference", "4968138", "--candidate", *candidate, "--write")
        self.cli("connect", "codex", "mcp", "--confirm")
        worker = subprocess.Popen(
            [*self.launcher, "worker", "codex"],
            cwd=ROOT,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
        )

        def stop():
            self.cli("revoke", "codex", "--confirm")
            self.assertEqual(worker.wait(timeout=45), 0)

        self.addCleanup(stop)
        for _ in range(10):
            self.assertIsNone(worker.poll(), "The project worker exited early.")
            if self.mcp("get_capabilities")["worker_ready"]:
                return
            time.sleep(0.25)
        self.fail("The project worker is unavailable.")

    def command(self, *args, data=b""):
        proc = subprocess.run(
            [*self.launcher, *args],
            input=data,
            cwd=ROOT,
            env=self.env,
            capture_output=True,
            check=False,
            timeout=90,
        )
        self.assertEqual(proc.returncode, 0, "Verifier failed during " + args[0])
        self.assertFalse(proc.stderr, "Unexpected diagnostics.")
        return json.loads(proc.stdout)

    def cli(self, *args):
        return self.command(*args, "--json")

    def mcp(self, name, **arguments):
        frame = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                    "io.modelcontextprotocol/clientCapabilities": {},
                },
                "name": name,
                "arguments": arguments,
            },
        }
        reply = self.command(
            "mcp",
            "--client",
            "codex",
            "--engine",
            __version__,
            data=json.dumps(frame).encode() + b"\n",
        )
        self.assertIn("result", reply.keys(), "Protocol failure during " + name)
        self.assertFalse(reply["result"].get("isError"), "Tool failure during " + name)
        return reply["result"]["structuredContent"]

    def browser(self, report):
        env = dict(self.env, PLAYWRIGHT_BROWSERS_PATH=browser_cache())
        with patch.dict(os.environ, self.env, clear=True), Server(self.root) as server:
            thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                with closing(HTTPConnection(server.host, timeout=10)) as http:
                    http.request(
                        "POST",
                        "/api/read",
                        json.dumps({"id": report["id"]}),
                        {"Content-Type": "application/json", "Origin": server.origin},
                    )
                    self.assertEqual(http.getresponse().status, 403)
                # Keep the capability URL out of arguments, process listings, and logs.
                private = {"link": server.link(report["id"], "wholesale"), "report": report}
                browser = subprocess.run(
                    ["node", "tests/parity.mjs"],
                    input=json.dumps(private).encode(),
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    check=False,
                    timeout=60,
                )
                self.assertEqual(browser.returncode, 0, "Authenticated viewer or DOM mismatch.")
                self.assertTrue(browser.stdout == b"verified", "Missing browser confirmation.")
            finally:
                server.shutdown()
                thread.join()

    def compare(self, *candidate):
        self.connect(*candidate)
        receipt = self.mcp("start_comparison", request_id="parity", flows=["wholesale"])
        key = receipt["run_id"]
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            status = self.mcp("get_status", run_id=key, wait_seconds=10)
            if status["exit_code"] is not None:
                break
        else:
            self.fail("Comparison did not finish.")
        report = self.cli("inspect", key)
        self.assertEqual(report.pop("schema_version"), 1)
        self.assertTrue(key == status["run_id"] == report["id"])
        self.assertEqual(
            status["coverage"], {"complete": True, "omitted": ["retail"], "unfinished": []}
        )
        for field in ("verdict", "reason", "coverage", "first_difference"):
            self.assertEqual(status[field], report["result"][field])
        explanation = self.mcp("explain_difference", run_id=key, flow="wholesale")
        (case,) = report["result"]["cases"]
        for field in ("verdict", "reason", "coverage", "first_difference", "screenshots_match"):
            self.assertEqual(explanation[field], case[field])
        self.assertTrue(case["screenshots_match"])
        for side, evidence in case["evidence"].items():
            (order,) = evidence["orders"]
            self.assertEqual(
                explanation["observations"][side],
                {
                    "review": evidence["review"],
                    "confirmation": evidence["confirmation"],
                    "order_count": 1,
                    "stored_amount": order["amount"],
                },
            )
        self.browser(report)
        self.assertEqual(len(self.cli("list")["runs"]), 1)
        return report, status

    def test_same_run_same_verdict_coverage_and_first_difference(self):
        _, status = self.compare("1c9ef49")
        self.assertEqual(status["exit_code"], 1)
        self.assertEqual(status["verdict"], "regression")
        self.assertEqual(status["first_difference_flow"], "wholesale")
        self.assertEqual(
            status["first_difference"],
            {"step": "Save", "field": "amount", "expected": 9000, "actual": 10000},
        )

    def test_flask_candidate_remains_pinned_across_all_three_clients(self):
        report, status = self.compare("224eceb", "--target", "flask")
        self.assertEqual(report["plan"]["candidate"]["router"], "flask")
        self.assertNotIn("candidate_folder", report["plan"])
        self.assertEqual(status["exit_code"], 0)
        self.assertEqual(status["verdict"], "pass")
        self.assertIsNone(status["first_difference_flow"])
        self.assertIsNone(status["first_difference"])
