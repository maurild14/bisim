"""A5. Lose the verifier after SQLite COMMIT but before the browser sees 201."""

import json
import os
import sqlite3
import subprocess
import sys
import time
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

from bisim.project import private_directory
from bisim.registry import Registry
from bisim.sandbox import Sandbox
from bisim.source import ConfigurationError

ROOT = Path(__file__).resolve().parents[1]


class CleanupTests(unittest.TestCase):
    def test_only_the_expired_runner_and_its_generated_names_are_eligible(self):
        with patch("bisim.sandbox._docker", side_effect=["unix:///local", "sha256:" + "0" * 64]):
            runner = Sandbox()
        token = "a" * 32
        name = f"bisim-{token}-" + "b" * 16
        with patch.object(runner, "_run") as query, patch.object(runner, "_remove") as remove:
            with self.assertRaises(ConfigurationError):
                runner.reclaim("unexpected")
            query.assert_not_called()
            query.return_value = "unrelated"
            with self.assertRaises(ConfigurationError):
                runner.reclaim(token)
            remove.assert_not_called()
            query.side_effect = [name + "\n" + name + "-browser", name + "-data"]
            runner.reclaim(token)
            for request in query.call_args_list:
                self.assertIn("label=org.bisim.pilot=1", request.args)
                self.assertIn(f"label=org.bisim.lease={token}", request.args)
            self.assertEqual(
                remove.call_args_list,
                [
                    call("container", name + "-browser"),
                    call("container", name),
                    call("volume", name + "-data"),
                ],
            )


@unittest.skipUnless(os.getenv("BISIM_E2E") == "1", "requires isolated Chromium runtime")
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / "store"
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(base / "state"))
        env.start()
        self.addCleanup(env.stop)
        for command in (
            ["git", "clone", "--no-checkout", "--no-hardlinks", str(ROOT), str(self.root)],
            ["git", "-C", str(self.root), "checkout", "9944233", "--", "examples/store"],
        ):
            clone = subprocess.run(command, capture_output=True, check=False, timeout=45)
            self.assertEqual(clone.returncode, 0, "Cannot prepare the disposable checkout.")
        # The independent observer can now prove that a real write occurred
        # while the isolated store is still waiting to send its response.
        route = self.root / "examples/store/app/api/orders/route.js"
        before = route.read_bytes()
        write = b"placeOrder(order.tier);"
        self.assertEqual(before.count(write), 1)
        route.write_bytes(
            before.replace(write, write + b" await new Promise(r => setTimeout(r, 8000));")
        )
        self.reg = Registry(private_directory(self.root))
        self.runtime = Sandbox()
        # A Windows venv launcher can wrap a second python.exe process. Use
        # the actual interpreter so killing the child stops the coordinator.
        self.command = [sys._base_executable, "-m", "bisim", "--project", str(self.root)]

    def wait_for_write(self, child):
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            self.assertIsNone(child.poll(), "Verifier exited before the candidate committed.")
            rows = self.reg.list_runs()
            if rows and rows[0]["stage"] == "wholesale.candidate":
                key = rows[0]["id"]
                with closing(sqlite3.connect(self.reg.path)) as db:
                    (token,) = db.execute(
                        "SELECT token FROM runner_leases WHERE run_id=?", (key,)
                    ).fetchone()
                self.assertRegex(token, r"^[a-f0-9]{32}$")
                self.addCleanup(self.runtime.reclaim, token)
                break
            time.sleep(0.25)
        else:
            self.fail("Candidate did not begin.")

        # Run this read inside the trusted browser container. The store has
        # no access to the test controller, host filesystem or Docker socket.
        probe = """
          const { readOrders } = require('/opt/bisim/reader.cjs');
          const timer = setInterval(() => {
            try {
              const rows = readOrders('/data/orders.sqlite');
              if (rows.length === 1 && rows[0].amount === 9000) {
                clearInterval(timer);
                process.stdout.write('committed');
              }
            } catch {}
          }, 100);
          setTimeout(() => clearInterval(timer), 8000).unref();
        """
        while time.monotonic() < deadline:
            self.assertIsNone(child.poll(), "No independent Save observation.")
            names = self.runtime._run(
                "container",
                "ls",
                "--filter",
                f"label=org.bisim.lease={token}",
                "--format",
                "{{.Names}}",
            )
            observer = next((n for n in names.splitlines() if n.endswith("-browser")), None)
            if observer:
                self.assertRegex(observer, rf"^bisim-{token}-[a-f0-9]{{16}}-browser$")
                if self.runtime._run("exec", observer, "node", "-e", probe) == "committed":
                    return key, token
            time.sleep(0.25)
        self.fail("No committed order observed before the deadline.")

    def test_interruption_during_save_expires_and_repeats_from_clean_data(self):
        with subprocess.Popen(
            [
                *self.command,
                "compare",
                "--reference",
                "4968138",
                "--worktree",
                "--flow",
                "wholesale",
            ],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as child:
            try:
                key, token = self.wait_for_write(child)
            finally:
                if child.poll() is None:
                    child.kill()
        restarted = Registry(private_directory(self.root))
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and restarted.get(key)["exit_code"] is None:
            time.sleep(0.5)
        interrupted, events = restarted.status(key)
        self.assertEqual((interrupted["state"], interrupted["exit_code"]), ("error", 4))
        self.assertIsNone(interrupted["result"])
        self.assertEqual(events[-1]["stage"], "interrupted")
        self.assertEqual(restarted.abandoned(), [token])
        repeat = subprocess.run(
            [*self.command, "repeat", key, "--json"],
            cwd=ROOT,
            capture_output=True,
            timeout=240,
            check=False,
        )
        self.assertEqual(repeat.returncode, 0, "The linked repeat failed.")
        report = json.loads(repeat.stdout)
        self.assertNotEqual(report["id"], key)
        self.assertEqual(report["parent_id"], key)
        self.assertEqual(report["result"]["verdict"], "pass")
        saved = report["result"]["cases"][0]["evidence"]["candidate"]["orders"]
        self.assertEqual([row["amount"] for row in saved], [9000])
        self.assertEqual(restarted.get(key), interrupted)
        self.assertEqual(restarted.abandoned(), [])
        for resource in ("volume", "container"):
            self.assertEqual(
                self.runtime._run(
                    resource,
                    "ls",
                    *(["-a"] if resource == "container" else []),
                    "--filter",
                    f"label=org.bisim.lease={token}",
                    "--quiet",
                ),
                "",
            )
