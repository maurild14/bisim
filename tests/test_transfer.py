"""Real local authority, evidence and recovery controls for the synthetic profile."""

import json
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bisim import transfer
from bisim import transfer_plan as plans
from bisim import transfer_verify as verify
from bisim.project import private_directory
from bisim.registry import EVIDENCE_TTL, METADATA_TTL, Registry
from bisim.rehearsal import fingerprint
from bisim.source import ConfigurationError


class EvidenceTests(unittest.TestCase):
    def test_incremental_exit_status_distinguishes_regression_from_missing_evidence(self):
        from argparse import Namespace

        from bisim.transfer_cli import dispatch

        for code, verdict in enumerate(("pass", "regression", "inconclusive")):
            with patch("bisim.transfer_incremental.run", return_value={"verdict": verdict}):
                self.assertEqual(dispatch(Namespace(action="incremental", case="clean"))[1], code)

    def check(self, kind="correct", **options):
        plan = plans.build(**options)
        return verify.verify(plan, plans.recipe(plan, kind))

    def test_exact_loan_and_recovery_through_second_commit(self):
        failure = self.check("swap")
        self.assertEqual(
            failure["differences"][0],
            {
                "stage": "loans",
                "rule": "borrower_unchanged",
                "key": "north/17",
                "expected": "S-08",
                "observed": "S-32",
            },
        )
        self.assertEqual(failure["checks"], [])
        self.assertEqual(failure["recommendation"], "hold")
        for interrupt, method in (("none", "reverse"), ("before", "forward"), ("after", "reverse")):
            result = self.check(interrupt=interrupt, recovery=method)
            self.assertEqual(result["verdict"], "pass", result["gaps"])
            self.assertEqual(len(result["checks"]), 5)
            for case in result["checks"]:
                self.assertEqual(case["R"], [case["T"], case["M"]])
                self.assertTrue(case["passed"])
            before, after = result["recovery"]
            self.assertEqual(before["method"], "reopen")
            self.assertEqual(after["method"], method)
            self.assertEqual((after["required"], after["available"], after["lost"]), (2, 2, 0))

    def test_data_only_and_no_recovery(self):
        result = self.check(mode="data", recovery="forward")
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["application"], "unverified")
        self.assertFalse(result["checks"])
        for method, reason in (("gap", "log_gap"), ("unavailable", "recovery_unavailable")):
            result = self.check(mode="data", recovery=method)
            self.assertEqual(result["verdict"], "inconclusive")
            self.assertEqual(result["recommendation"], "hold")
            self.assertEqual(result["reason"], reason)
            self.assertIsNone(result["recovery"][-1]["lost"])

    def test_application_faults_and_budget(self):
        for kind, stage in (
            ("branch", "downstream_job"),
            ("repeat", "retry"),
            ("dependency", "new_write"),
        ):
            result = self.check(kind)
            self.assertEqual(result["verdict"], "regression")
            self.assertEqual(result["differences"][0]["stage"], stage)
        with patch.object(verify, "_elapsed", return_value=100001):
            result = self.check(mode="data")
            self.assertEqual(result["reason"], "recovery_budget_exceeded")
            self.assertEqual(result["recommendation"], "hold")
        with patch.object(verify.offline, "_elapsed", return_value=99999):
            self.assertEqual(self.check(mode="data")["reason"], "write_pause_exceeded")
        with patch.object(verify, "_complete", return_value=False):
            self.assertEqual(self.check()["reason"], "incomplete_transfer")
            self.assertEqual(self.check("swap")["verdict"], "regression")

    def test_later_missing_reader_does_not_hide_a_confirmed_violation(self):
        trace = verify._trace

        def fail(run, side, requests, tree):
            if side == "M" and requests:
                raise ValueError("synthetic-private-marker")
            return trace(run, side, requests, tree)

        with patch.object(verify, "_trace", fail):
            result = self.check("dependency")
            self.assertEqual(result["verdict"], "regression")
            self.assertIn("evidence_unavailable", result["gaps"])
            self.assertNotIn("synthetic-private-marker", str(result))
            self.assertEqual(self.check()["verdict"], "inconclusive")


class TransferTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.root = Path(__file__).resolve().parents[1]
        previous = os.environ.get("BISIM_STATE_HOME")
        if previous is None:
            self.addCleanup(os.environ.pop, "BISIM_STATE_HOME", None)
        else:
            self.addCleanup(os.environ.__setitem__, "BISIM_STATE_HOME", previous)
        os.environ["BISIM_STATE_HOME"] = str(self.folder)
        self.reg = Registry(private_directory(self.root))
        self.viewer = transfer.Transfers(self.reg)
        self.assertIsNone(self.action("status"))
        draft = self.action("preview")
        self.assertRaises(ConfigurationError, self.action, "approve", preview="0" * 64)
        task = self.action("approve", preview=draft["preview"])
        self.key = task["id"]
        self.plan = task["plan"]
        self.token = task["command"].split()[3]
        self.assertEqual(draft["context"], transfer.read(self.reg, self.token))

    def action(self, action, **fields):
        return self.viewer.dispatch({"action": action, **fields})

    def review(self, action, receipt):
        return self.action(action, id=self.key, receipt=receipt)

    def invoke(self, *args, raw=b"", code=0, mcp=False):
        cmd = [sys.executable, "-m", "bisim", "transfer", *args]
        result = subprocess.run(
            cmd if mcp else cmd + ["--json"],
            input=raw,
            capture_output=True,
            timeout=30,
            check=False,
            cwd=self.root,
        )
        self.assertEqual(result.returncode, code)
        self.assertFalse(result.stderr)
        for marker in (self.token.encode(), os.fsencode(self.folder), b"synthetic-private-marker"):
            self.assertNotIn(marker, result.stdout)
        return (
            [json.loads(s) for s in result.stdout.splitlines()]
            if mcp
            else json.loads(result.stdout)
        )

    def test_cli_submit_retry_review_and_export(self):
        context = self.invoke("read", self.token)
        self.assertNotIn("S-33", str(context))
        wrong = self.invoke("recipe", "--case", "swap")
        received = self.invoke("submit", self.token, raw=json.dumps(wrong).encode())
        old = received["receipt"]
        self.assertEqual(self.action("status")["state"], "submitted")
        self.assertRaises(ConfigurationError, self.review, "accept", old)
        self.assertEqual(self.review("run", old)["state"], "failed")
        self.assertRaises(ConfigurationError, self.review, "export", old)
        retry = self.review("retry", old)
        self.assertRaises(ConfigurationError, transfer.read, self.reg, self.token)
        token = retry["command"].split()[3]
        handoff = transfer.read(self.reg, token)
        self.assertEqual(handoff["feedback"], {"stage": "loans", "rule": "borrower_unchanged"})
        self.assertNotIn("S-32", str(handoff))
        response = transfer.submit(self.reg, token, handoff["template"])
        receipt = response["receipt"]
        self.assertRaises(ConfigurationError, self.review, "run", old)
        self.assertEqual(self.review("run", receipt)["state"], "review")
        self.assertRaises(ConfigurationError, self.review, "export", receipt)
        self.assertEqual(self.review("accept", receipt)["state"], "accepted")
        self.viewer = transfer.Transfers(self.reg)
        self.assertEqual(transfer.submit(self.reg, token, handoff["template"]), response)
        kit = self.review("export", receipt)
        self.assertEqual(kit["digest"], fingerprint(kit["bundle"]))
        replay = self.invoke("replay", raw=json.dumps(kit).encode())
        self.assertEqual((replay["state"], replay["verdict"]), ("unreviewed", "pass"))
        self.invoke(
            "replay", raw=json.dumps({**kit, "patch": "synthetic-private-marker"}).encode(), code=3
        )
        for secret in (token, receipt, self.key, old, str(self.folder)):
            self.assertNotIn(secret, str(kit))
        applied = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "apply", "-"],
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            input=kit["patch"].encode(),
            cwd=self.folder,
            capture_output=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(applied.returncode, 0)
        for name, sql in kit["bundle"]["application"].items():
            self.assertEqual((self.folder / name).read_bytes(), sql.encode())

    def test_closed_bundle_and_bad_arguments(self):
        for spec in ({"pause_ms": True}, {"loss": 1}, {"target": "remote"}, {"recovery": "erase"}):
            self.assertRaises(ConfigurationError, self.action, "preview", **spec)
        bundle = plans.recipe(self.plan)
        for change in (
            {"base": "0" * 64},
            {"ddl": ["DROP TABLE loans"]},
            {"grant": self.token},
            {"application": {"return.sql": "DELETE FROM loans"}},
            {"recovery": "gap"},
            {"validation": {"branch": "north", "local": True, "borrower": "S-08"}},
        ):
            self.assertRaises(
                ConfigurationError, transfer.submit, self.reg, self.token, {**bundle, **change}
            )
        self.invoke("submit", self.token, raw=b'{"x":1,"x":"synthetic-private-marker"}', code=3)
        self.invoke("submit", self.token, raw=b" " * 8193, code=3)
        self.invoke("demo", "--target", "postgres", code=3)
        self.invoke("incremental", "--conf", code=3)
        self.assertEqual(self.action("status")["attempts"], [])

    def test_review_rejects_changed_proof_and_stale_verification_needs_consent(self):
        proposal = plans.recipe(self.plan)
        receipt = transfer.submit(self.reg, self.token, proposal)["receipt"]
        with patch.object(verify, "verify", side_effect=KeyboardInterrupt):
            self.assertRaises(KeyboardInterrupt, self.review, "run", receipt)
        with self.reg._transaction() as (_, now):
            pass
        with (
            patch("bisim.registry.time.time", return_value=now + 181),
            patch.object(verify, "verify") as runner,
        ):
            self.assertEqual(self.action("status")["state"], "submitted")
            runner.assert_not_called()
        review = self.review("run", receipt)
        changed = review["attempts"][-1]["result"]
        changed["recovery"][-1]["available"] = 1
        with patch.object(verify, "verify", return_value=changed):
            self.assertEqual(self.review("accept", receipt)["state"], "blocked")
        self.assertRaises(ConfigurationError, self.review, "export", receipt)

    def test_identical_failed_mapping_stops_a_new_attempt(self):
        proposal = plans.recipe(self.plan, "swap")
        receipt = transfer.submit(self.reg, self.token, proposal)["receipt"]
        self.review("run", receipt)
        token = self.review("retry", receipt)["command"].split()[3]
        transfer.submit(self.reg, token, proposal)
        status = self.action("status")
        self.assertEqual((status["state"], status["reason"]), ("blocked", "repeated_proposal"))
        self.assertEqual(len(status["attempts"]), 1)

    def test_concurrent_delivery_and_revocation_during_verification(self):
        bundle = plans.recipe(self.plan)
        with ThreadPoolExecutor(max_workers=4) as pool:
            receipts = list(
                pool.map(lambda _: transfer.submit(self.reg, self.token, bundle), range(4))
            )
        self.assertTrue(all(r == receipts[0] for r in receipts))
        self.assertEqual(len(self.action("status")["attempts"]), 1)
        self.assertRaises(
            ConfigurationError,
            transfer.submit,
            self.reg,
            self.token,
            plans.recipe(self.plan, "swap"),
        )

        def revoke(*_):
            self.action("revoke", id=self.key)
            return {"verdict": "pass"}

        with patch.object(verify, "verify", revoke):
            self.assertRaises(ConfigurationError, self.review, "run", receipts[0]["receipt"])
        self.assertEqual(self.action("status")["state"], "revoked")
        self.assertRaises(ConfigurationError, transfer.submit, self.reg, self.token, bundle)

    def test_expiry_audit_and_input_drift(self):
        transfer.read(self.reg, self.token)
        with self.reg._transaction() as (db, _):
            row = db.execute(
                "SELECT destination, outcome FROM transfer_audit WHERE action='read'"
            ).fetchone()
            self.assertEqual(tuple(row), ("author", "allowed"))
        with patch.object(plans, "engine", return_value="0" * 64):
            self.assertRaises(ConfigurationError, transfer.read, self.reg, self.token)
        with self.reg._transaction() as (db, now):
            self.assertNotIn(
                self.token, str([tuple(r) for r in db.execute("SELECT * FROM transfer_audit")])
            )
        with patch("bisim.registry.time.time", return_value=now + 901):
            self.assertRaises(ConfigurationError, transfer.read, self.reg, self.token)
            self.assertEqual(self.action("status")["state"], "expired")
        with patch("bisim.registry.time.time", return_value=now + EVIDENCE_TTL + 1):
            self.assertIsNone(self.action("status"))
        with (
            patch("bisim.registry.time.time", return_value=now + METADATA_TTL + 1000),
            self.reg._transaction() as (db, _),
        ):
            self.assertEqual(db.execute("SELECT count(*) FROM transfer_audit").fetchone()[0], 0)

    @unittest.skipUnless(find_spec("mcp_types"), "agents extra")
    def test_author_stdio_exposes_no_execution_or_review(self):
        def frame(method, **params):
            return (
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
                + b"\n"
            )

        send = frame("tools/call", name="submit_transfer", arguments=plans.recipe(self.plan))
        raw = (
            frame(
                "initialize",
                protocolVersion="2025-11-25",
                capabilities={},
                clientInfo={"name": "test", "version": "1"},
            )
            + b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            + frame("tools/list")
            + frame("tools/call", name="read_transfer")
            + frame("tools/call", name="run")
            + send
            + send
        )
        rows = self.invoke("mcp", self.token, raw=raw, mcp=True)
        self.assertEqual(
            [t["name"] for t in rows[1]["result"]["tools"]], ["read_transfer", "submit_transfer"]
        )
        self.assertNotIn("S-33", str(rows[2]))
        self.assertIn("error", rows[3])
        self.assertIn("receipt", rows[4]["result"]["structuredContent"])
        self.assertEqual(rows[4], rows[5])
        self.assertEqual(self.action("status")["state"], "submitted")
