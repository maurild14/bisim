"""X7 and X8 over real SQLite, independent connections, CLI, MCP and reviewer actions."""

import json
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from bisim import application as app
from bisim import application_plan as plans
from bisim import application_runtime as runtime
from bisim.application_store import history, transaction
from bisim.project import private_directory
from bisim.registry import EVIDENCE_TTL, METADATA_TTL, Registry
from bisim.source import ConfigurationError


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.root = Path(__file__).resolve().parents[1]
        self.home = str(self.folder / "state")
        env = patch.dict(os.environ, BISIM_STATE_HOME=self.home)
        env.start()
        self.addCleanup(env.stop)
        self.reg = Registry(private_directory(self.root))
        self.viewer = app.Applications(self.root, self.reg, ("codex", "claude"))
        self.addCleanup(self.viewer.close)

    def action(self, action, **args):
        return self.viewer.dispatch({"action": action, **args})

    def start(self, target="blank", client="cli", **limits):
        spec = {**plans.template(target), **limits}
        preview = self.action("preview", client=client, spec=spec)
        task = self.action("approve", preview=preview["preview"], active_seconds=2)
        self.key, self.plan = task["id"], task["plan"]
        self.token = task["command"].split()[3]
        self.assertEqual(preview["context"], task["context"])
        return task

    def propose(self, kind="correct"):
        return plans.bundle(self.plan, runtime.recipe(kind))

    def send(self, kind="correct"):
        return app.submit(self.reg, self.token, self.propose(kind))

    def review(self, action, receipt):
        return self.action(action, id=self.key, receipt=receipt)

    def invoke(self, *args, raw=b"", code=0, mcp=False):
        command = [sys.executable, "-m", "bisim", "application", *args]
        if not mcp:
            command.append("--json")
        process = subprocess.run(
            command, cwd=self.root, input=raw, capture_output=True, check=False, timeout=20
        )
        self.assertEqual(process.returncode, code)
        self.assertFalse(process.stderr)
        for marker in (b"private-marker", os.fsencode(self.folder), self.token.encode()):
            self.assertNotIn(marker, process.stdout)
        return (
            [json.loads(line) for line in process.stdout.splitlines()]
            if mcp
            else json.loads(process.stdout)
        )

    def test_cli_retry_patch_and_integrated_recheck(self):
        for target in ("blank", "partial"):
            with self.subTest(target=target):
                self.start(target)
                context = self.invoke("read", self.token)
                self.assertNotIn("holdout", str(context))
                self.assertNotIn("41", str(context["contract"]))
                payload = self.invoke("recipe", "--target", target, "--case", "branch")
                response = self.invoke("submit", self.token, raw=json.dumps(payload).encode())
                receipt = response["receipt"]
                self.assertEqual(self.send("branch")["receipt"], receipt)
                self.assertRaises(ConfigurationError, self.send)
                self.assertRaises(ConfigurationError, self.review, "accept", receipt)
                failed = self.action("status")
                self.assertEqual(failed["state"], "failed")
                self.assertEqual(failed["context"]["feedback"]["case"], "private")
                retry = self.review("retry", receipt)
                self.assertRaises(ConfigurationError, app.read, self.reg, self.token)
                self.token = retry["command"].split()[3]
                self.assertEqual(app.read(self.reg, self.token), failed["context"])
                result = self.send()
                status = self.action("status")
                last = status["attempts"][-1]
                self.assertEqual(last["result"]["observations"][0]["case"], "holdout")
                self.assertEqual(last["parent"], receipt)
                self.assertIsNone(status["cost"])
                self.assertEqual(status["active_seconds"], 2)
                self.assertRaises(ConfigurationError, self.review, "accept", receipt)
                self.assertRaises(ConfigurationError, self.review, "export", result["receipt"])
                self.review("accept", result["receipt"])
                self.assertEqual(result, self.send())
                exported = self.review("export", result["receipt"])
                self.assertNotIn(self.key, exported["patch"])
                tree = self.folder / target
                base = self.invoke("scaffold", "--tree", str(tree), "--target", target)
                self.assertEqual(base["base"], self.plan["base"])
                self.invoke("scaffold", "--tree", str(tree), "--target", target, code=3)
                applied = subprocess.run(
                    ["git", "-c", "core.autocrlf=false", "apply", "-"],
                    check=False,
                    cwd=tree,
                    env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                    input=exported["patch"].encode(),
                    capture_output=True,
                )
                self.assertEqual(applied.returncode, 0, applied.stderr)
                check = self.invoke("check", self.key, "--tree", str(tree))
                self.assertEqual(check["digest"], result["digest"])
                edit = tree / "return.sql"
                edit.write_bytes(b"private-marker")
                self.invoke("check", self.key, "--tree", str(tree), code=3)
                self.review("export", result["receipt"])
                self.assertEqual(edit.read_bytes(), b"private-marker")
                events = history(self.reg, self.key)
                self.assertEqual([e["action"] for e in events][:3], ["preview", "approve", "read"])
                self.assertIn("accept", [e["action"] for e in events])
                self.assertNotIn(self.token, str(events))

    def test_concurrent_and_interrupted_submissions_keep_one_receipt(self):
        self.start()
        with patch.object(app, "_finish") as verify, ThreadPoolExecutor(5) as pool:
            results = list(pool.map(lambda _: self.send(), range(5)))
            verify.assert_called_once()
        self.assertEqual(len({r["receipt"] for r in results}), 1)
        self.assertEqual(self.action("status")["state"], "verifying")
        with transaction(self.reg, self.key) as (_, _, item):
            item["attempts"][0]["started"] -= 20
        recovered = app.Applications(self.root, Registry(self.reg.path.parent))
        task = recovered.dispatch({"action": "status"})
        self.assertEqual(task["state"], "review")
        self.assertEqual(len(task["attempts"]), 1)
        self.assertEqual(self.send(), results[0])

    def test_revocation_beats_late_verification(self):
        self.start()
        started, resume = Event(), Event()
        original = runtime.verify

        def slow(*args):
            started.set()
            self.assertTrue(resume.wait(10))
            return original(*args)

        with patch.object(runtime, "verify", slow), ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.send)
            self.assertTrue(started.wait(10))
            try:
                self.action("revoke", id=self.key)
            finally:
                resume.set()
            future.result()
        task = self.action("status")
        self.assertEqual(task["state"], "revoked")
        self.assertIsNone(task["attempts"][0]["result"])
        self.assertRaises(ConfigurationError, self.send)
        self.start()
        self.action("cancel", id=self.key)
        self.assertRaises(ConfigurationError, self.send)

    def test_repetition_limits_missing_checks_and_deadlines(self):
        self.start()
        receipt = self.send("branch")["receipt"]
        self.token = self.review("retry", receipt)["command"].split()[3]
        self.assertEqual(self.send("branch")["receipt"], receipt)
        self.assertEqual(self.action("status")["reason"], "repeated_proposal")
        self.action("reject", id=self.key)
        self.start(max_attempts=1)
        self.send("dependency")
        self.assertEqual(self.action("status")["reason"], "attempt_limit")
        self.action("reject", id=self.key)
        self.start()
        missing = self.propose()
        missing["changes"].pop()
        app.submit(self.reg, self.token, missing)
        self.assertEqual(self.action("status")["reason"], "incomplete_evidence")
        self.action("reject", id=self.key)
        with patch("time.time", return_value=100) as clock:
            self.start(seconds=5)
            clock.return_value += 5
            self.assertRaises(ConfigurationError, self.send)
            self.assertEqual(self.action("status")["state"], "expired")
            clock.return_value += EVIDENCE_TTL
            self.assertRaises(ConfigurationError, self.action, "status", id=self.key)
            self.assertTrue(history(self.reg, self.key))
            clock.return_value += METADATA_TTL
            self.assertFalse(history(self.reg, self.key))

    def test_changed_policy_reader_tree_and_coverage_deny_review_and_export(self):
        self.start()
        receipt = self.send()["receipt"]
        for op in ("accept", "export"):
            with patch.object(app, "engine", return_value="changed"):
                self.assertRaises(ConfigurationError, self.review, op, receipt)
            with patch.object(runtime, "_read", side_effect=ValueError):
                self.assertRaises(ConfigurationError, self.review, op, receipt)
            for field in ("tree", "observations", "policy"):
                with transaction(self.reg, self.key) as (_, _, item):
                    saved = json.loads(json.dumps(item))
                    last = item["attempts"][-1]
                    if field == "tree":
                        last["tree"] = runtime.recipe("branch")
                    elif field == "observations":
                        last["result"]["observations"].pop()
                    else:
                        item["plan"]["cases"].pop()
                self.assertRaises(ConfigurationError, self.review, op, receipt)
                with transaction(self.reg, self.key) as (_, _, item):
                    item.update(saved)
            self.review(op, receipt)

    def test_no_author_approval_duplicate_keys_or_secret_echo(self):
        self.start()
        self.invoke("accept", self.token, code=3)
        self.invoke("submit", self.token, raw=b'{"base":"private-marker","base":"x"}', code=3)
        self.invoke("submit", self.token, raw=b"x" * 8193, code=3)
        self.assertRaises(ConfigurationError, self.action, "accept", id=self.token, receipt="x")
        self.assertEqual(self.action("status")["attempts"], [])

    @unittest.skipUnless(find_spec("mcp_types"), "agents extra")
    def test_stdio_negotiation_and_author_only_tools(self):
        for target in ("blank", "partial"):
            self.start(target, "mcp")
            self.assertRaises(ConfigurationError, app.read, self.reg, self.token)

            def frame(method, **params):
                return (
                    json.dumps(
                        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
                    ).encode()
                    + b"\n"
                )

            init = (
                frame(
                    "initialize",
                    protocolVersion="2025-11-25",
                    capabilities={},
                    clientInfo={"name": "test", "version": "1"},
                )
                + b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            )
            for case in ("branch", "dependency"):
                fault = frame("tools/call", name="submit_application", arguments=self.propose(case))
                issue = self.invoke("mcp", self.token, raw=init + fault, mcp=True)[1]
                failed = issue["result"]["structuredContent"]["receipt"]
                self.assertRaises(ConfigurationError, self.review, "accept", failed)
                retry = self.review("retry", failed)
                self.token = retry["command"].split()[3]
            submit = frame("tools/call", name="submit_application", arguments=self.propose())
            messages = (
                init
                + frame("tools/list")
                + frame("tools/call", name="read_application")
                + frame("tools/call", name="accept")
                + submit
                + submit
            )
            rows = self.invoke("mcp", self.token, raw=messages, mcp=True)
            self.assertEqual(
                [t["name"] for t in rows[1]["result"]["tools"]],
                ["read_application", "submit_application"],
            )
            self.assertNotIn("holdout", str(rows[2]))
            self.assertIn("result", rows[2])
            self.assertIn("error", rows[3])
            self.assertEqual(rows[4], rows[5])
            receipt = rows[4]["result"]["structuredContent"]["receipt"]
            self.review("accept", receipt)
            self.start(target, "mcp")
            self.action("revoke", id=self.key)
            denied = self.invoke("mcp", self.token, raw=init + submit, mcp=True)
            self.assertTrue(all("error" in row for row in denied))
            self.assertFalse(self.action("status")["attempts"])

    def test_launch_reservation_precedes_process_and_survives_restart(self):
        self.start(client="codex")
        other = app.Applications(self.root, Registry(self.reg.path.parent), ("codex",))
        self.addCleanup(other.close)
        started, release = Event(), Event()

        def pause(*args, **kwargs):
            started.set()
            self.assertTrue(release.wait(5))
            with kwargs["permission"]():
                self.fail("revoked before process launch")

        with patch("bisim.session.launch_session", side_effect=pause) as launcher:
            with ThreadPoolExecutor(1) as pool:
                first = pool.submit(self.action, "launch", id=self.key)
                try:
                    self.assertTrue(started.wait(5))
                    self.assertFalse(other.dispatch({"action": "status"})["can_launch"])
                    with self.assertRaises(ConfigurationError):
                        other.dispatch({"action": "launch", "id": self.key})
                    self.action("revoke", id=self.key)
                finally:
                    release.set()
                self.assertRaises(ConfigurationError, first.result)
            launcher.assert_called_once()
        self.start(client="codex")
        with patch("bisim.session.launch_session", side_effect=SystemExit):
            self.assertRaises(SystemExit, self.action, "launch", id=self.key)
        resumed = other.dispatch({"action": "status"})
        self.assertFalse(resumed["can_launch"])
        self.assertEqual(resumed["reason"], "launch_uncertain")
        self.assertRaises(ConfigurationError, other.dispatch, {"action": "launch", "id": self.key})

    @unittest.skipUnless(os.name == "posix", "POSIX executable modes")
    def test_executable_sql_cannot_be_rechecked_as_data_only(self):
        path = self.folder / "export"
        path.mkdir()
        for name, content in runtime.recipe("correct").items():
            (path / name).write_bytes(content.encode())
        self.assertEqual(app.read_tree(path), runtime.recipe("correct"))
        (path / name).chmod(0o755)
        self.assertRaises(ConfigurationError, app.read_tree, path)

    def test_native_launch_requires_opt_in_and_uses_empty_directory(self):
        for client in ("codex", "claude"):
            self.start(client=client)
            with patch("bisim.session.launch_session") as launch:
                closed = app.Applications(self.root, self.reg)
                self.assertRaises(
                    ConfigurationError, closed.dispatch, {"action": "launch", "id": self.key}
                )
                launch.assert_not_called()
                self.action("launch", id=self.key)
                directory, namespace = launch.call_args.kwargs["application"]
                self.assertFalse(list(directory.iterdir()))
                self.assertNotEqual(directory, self.root)
                self.assertNotIn(str(self.root), launch.call_args.args[2])
                self.assertEqual(namespace, self.reg.path.parent.name)
                self.assertRaises(ConfigurationError, self.action, "launch", id=self.key)
            self.action("revoke", id=self.key)

    def test_new_proposal_expires_under_legacy_parent(self):
        with patch("time.time", return_value=1000) as clock:
            row, _ = self.reg.register({"flows": ["retail"]})
            key = row["id"]
            self.reg.claim(key)
            self.reg.finish(key, {"verdict": "regression"}, 1)
            with self.reg._transaction() as (db, _):
                db.execute("DELETE FROM retention WHERE run_id=?", (key,))
            with self.reg.repair_history(key, "retail") as (_, attempts, *_):
                attempts.append({"created": 1000, "content": "synthetic"})
            clock.return_value += EVIDENCE_TTL
            with self.reg.repair_history(key, "retail") as (parent, attempts, *_):
                self.assertEqual(parent["state"], "finished")
                self.assertEqual(attempts, [])
