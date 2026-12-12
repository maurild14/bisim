"""A7 through the authenticated viewer, installed clients, SQLite and Chromium."""

import json
import os
import re
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from bisim.coordinator import execute
from bisim.project import DEFAULT_STORE, make_plan, resolve
from bisim.sandbox import Sandbox
from bisim.source import snapshot
from bisim.viewer import Server

ROOT = Path(__file__).resolve().parents[1]


def checkout(directory, revision):
    root = directory / "store"
    git = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # The verifier runs from a separate trusted checkout. Never change the contributor's files.
    subprocess.run(
        ["git", "clone", "--quiet", "--no-local", "--no-checkout", str(ROOT), str(root)],
        check=True,
        capture_output=True,
        timeout=45,
        env=git,
    )
    subprocess.run(
        ["git", "checkout", "--quiet", "--detach", revision],
        cwd=root,
        check=True,
        capture_output=True,
        timeout=30,
        env=git,
    )
    return root


class ProjectViewer(unittest.TestCase):
    def project(self, provider, revision):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name).resolve()
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(directory / "state"))
        env.start()
        self.addCleanup(env.stop)
        root = checkout(directory, revision)
        self.server = Server(root, providers=[provider])
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        stores = resolve(
            root, {"folder": DEFAULT_STORE, "reference": "4968138", "candidate": revision}
        )
        return root, self.server.review.registry, stores

    def browser(self, run, provider, *, launch=False):
        data = {"link": self.server.link(run, "wholesale"), "client": provider, "launch": launch}
        result = subprocess.run(
            ["node", "tests/repair_browser.mjs"],
            check=False,
            cwd=ROOT,
            input=json.dumps(data).encode(),
            capture_output=True,
            timeout=135,
        )
        self.assertEqual((result.returncode, result.stdout), (0, b"verified"))


@unittest.skipUnless(
    os.getenv("BISIM_REPAIR_BROWSER") == "1", "requires browser and native clients"
)
class BrowserLaunch(ProjectViewer):
    """Drive the real launch button. Substitute the desktop, model replies and checkout runner."""

    def codex_tools(self, root, proposal, replacement):
        from live_codex import session
        from test_clients import isolated_environment

        with tempfile.TemporaryDirectory() as folder:
            env = isolated_environment(Path(folder).resolve())
            env["BISIM_STATE_HOME"] = os.environ["BISIM_STATE_HOME"]
            tools, task = session(root, env, "read_repair", {}, proposal=proposal)
            self.assertEqual(tools, {"read_repair", "submit_repair"})
            self.assertEqual(task["provider"], "codex")
            self.assertEqual(task["failure"]["actual"], 10000)
            self.assertEqual(
                task["source"].encode(), (root / DEFAULT_STORE / "lib/checkout.js").read_bytes()
            )
            _, receipt = session(
                root, env, "submit_repair", {"content": replacement}, proposal=proposal
            )
            self.assertEqual(receipt, {"submitted": True})

    def scenario(self, provider):
        from repair_clients import submit
        from test_coordinator import Browser
        from test_repair import PASS, RUNTIME

        root, registry, stores = self.project(provider, "1c9ef49")
        plan = make_plan(stores, DEFAULT_STORE, "compare", ["wholesale"], [], RUNTIME)
        row, _ = registry.register(plan)
        parent = execute(registry, row["id"], stores, Browser([9000, 9000, 10000]))
        runner = Browser(PASS)
        runner.diagnose = lambda: RUNTIME
        self.server.review.repairs.runner = lambda cancelled: runner
        file = "lib/checkout.js"
        replacement = snapshot(root, "9944233", DEFAULT_STORE).files()[file].decode()
        jobs = []

        def terminal(project, client, prompt, *, permission, proposal):
            with permission():
                self.assertEqual((project, client), (root, provider))
                if proposal:
                    self.assertEqual((client, proposal[:2]), ("codex", (row["id"], "wholesale")))
                    self.assertIn("submit_repair", prompt)
                    jobs.append(pool.submit(self.codex_tools, project, proposal, replacement))
                    return
                task = re.search(
                    r"bisim proposal ([a-f0-9]{32}) (wholesale) ([a-f0-9]{32}) --json", prompt
                )
                self.assertIsNotNone(task)
                self.assertEqual(task[1], row["id"])
                self.assertIn("--submit", prompt)
                jobs.append(pool.submit(submit, client, project, *task.groups(), replacement))

        with (
            ThreadPoolExecutor(max_workers=1) as pool,
            patch("bisim.session.launch_session", terminal),
        ):
            self.browser(row["id"], provider, launch=True)
            self.assertEqual(len(jobs), 1)
            jobs[0].result()
        state = self.server.review.repairs.state((row["id"], "wholesale"))
        (attempt,) = state["attempts"]
        self.assertTrue(attempt["launched"])
        self.assertEqual(attempt["state"], "verified")
        self.assertEqual(registry.get(row["id"]), parent)
        self.assertEqual(
            (root / DEFAULT_STORE / file).read_bytes(), stores["candidate"].files()[file]
        )

    def test_codex_browser_launch(self):
        self.scenario("codex")

    def test_claude_browser_launch(self):
        self.scenario("claude")


@unittest.skipUnless(os.getenv("BISIM_REPAIR_E2E") == "1", "requires Docker and native clients")
class RepairAcceptance(ProjectViewer):
    def request(self, op, code=200, **data):
        conn = HTTPConnection(self.server.host, timeout=30)
        try:
            conn.request(
                "POST",
                "/api/" + op,
                json.dumps({**self.scope, **data}),
                {
                    "Content-Type": "application/json",
                    "Origin": self.server.origin,
                    "X-Bisim-Session": self.server.session,
                },
            )
            response = conn.getresponse()
            payload = json.loads(response.read())
            self.assertEqual(response.status, code, op + " " + payload.get("error", ""))
            return payload
        finally:
            conn.close()

    def start(self, **choice):
        proof = self.request("repairpreview", **choice)["proof"]
        request = {**choice, "proof": proof, "launch": False}
        a = self.request("repairstart", **request)["attempts"][-1]
        self.assertEqual(a["id"], self.request("repairstart", **request)["attempts"][-1]["id"])
        self.assertEqual(a["state"], "proposing")
        return a["id"]

    def wait(self, expected):
        deadline = time.monotonic() + 420
        while time.monotonic() < deadline:
            a = self.request("repairs")["attempts"][-1]
            if a["state"] not in ("proposing", "checking", "suite"):
                self.assertEqual(a["state"], expected, a.get("reason"))
                return a
            time.sleep(1)
        self.fail("Timed out waiting for repair.")

    def scenario(self, provider, revision):
        from repair_clients import submit

        root, registry, stores = self.project(provider, revision)
        box = Sandbox()
        plan = make_plan(stores, DEFAULT_STORE, "compare", ["wholesale"], [], box.diagnose())
        row, _ = registry.register(plan)
        parent = execute(registry, row["id"], stores, box)
        self.assertEqual(parent["exit_code"], 1)
        self.scope = {"id": row["id"], "flow": "wholesale"}
        duplicate = revision == "bf82756"
        file = "lib/orders.js" if duplicate else "lib/checkout.js"
        choice = {"provider": provider, "file": file}
        target = root / DEFAULT_STORE / file
        original = target.read_bytes()
        # Two independent one-line repairs from the blind session exercise.
        line = (
            "    insert.run(total, item.currency, item.sku, item.quantity);\n"
            if duplicate
            else '    setDraft({ tier: "Retail" });\n'
        )
        fix = original.decode().replace(line, "", 1)
        self.assertNotEqual(original, fix.encode())
        insufficient = (
            original.decode() + "// No change to the order write.\n"
            if duplicate
            else snapshot(root, "6e4c39e", DEFAULT_STORE).files()[file].decode()
        )
        key = self.start(**choice)
        submit(provider, root, row["id"], "wholesale", key, insufficient)
        failed = self.wait("failed")
        self.assertIsNone(failed["suite"])
        self.assertEqual(
            registry.get(failed["check"])["result"]["first_difference"],
            parent["result"]["first_difference"],
        )
        self.assertEqual(target.read_bytes(), original)
        self.request(
            "repairapply", 422, attempt=key, reviewed=True, fingerprint=failed["fingerprint"]
        )
        revoked = self.start(**choice)
        self.request("repairstop", attempt=revoked)
        key = self.start(**choice)
        submit(provider, root, row["id"], "wholesale", key, fix)
        verified = self.wait("verified")
        self.assertEqual(target.read_bytes(), original)
        if os.getenv("BISIM_REPAIR_BROWSER") == "1":
            self.browser(row["id"], provider)
        check, suite = [registry.get(verified[stage]) for stage in ("check", "suite")]
        self.assertTrue(all(child["plan"]["mode"] == "repair" for child in (check, suite)))
        self.assertLessEqual(check["finished_at"], suite["created_at"])
        self.assertEqual(check["plan"]["flows"], ["wholesale"])
        self.assertEqual(suite["parent_id"], row["id"])
        self.assertEqual(suite["exit_code"], 0)
        self.assertEqual(
            [
                case["evidence"]["candidate"]["orders"][0]["amount"]
                for case in suite["result"]["cases"]
            ],
            [9000, 10000],
        )
        self.assertIn("three", self.request("repairpreview", 422, **choice)["error"])
        self.assertEqual(target.read_bytes(), original)
        self.request(
            "repairapply", 422, attempt=key, reviewed=False, fingerprint=verified["fingerprint"]
        )
        self.assertEqual(target.read_bytes(), original)
        history = self.request(
            "repairapply", attempt=key, reviewed=True, fingerprint=verified["fingerprint"]
        )
        self.assertEqual(
            [a["state"] for a in history["attempts"]], ["failed", "stopped", "applied"]
        )
        self.assertEqual(target.read_bytes(), fix.encode())
        self.assertEqual(
            snapshot(root, "", DEFAULT_STORE, worktree=True).digest,
            suite["plan"]["candidate"]["sha256"],
        )
        self.assertEqual(registry.get(row["id"]), parent)
        self.assertNotIn("diff", self.server.review.dispatch("export", {"id": parent["id"]})["run"])

    def test_codex_lost_discount(self):
        self.scenario("codex", "1c9ef49")

    def test_claude_duplicate(self):
        self.scenario("claude", "bf82756")
