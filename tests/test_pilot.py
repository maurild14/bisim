"""Run the public CLI against actual store revisions and isolated Chromium."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

PAGES = "4968138589ce6ce2147d1168fc5ed8fe22587bc8"
LOST = "1c9ef4974a7130da15570a503ce5e9c1de97f43a"
DISPLAY = "6e4c39e24fb065c7b1c24dd8591fff769536228e"
DUPLICATE = "bf8275676adadb74ab8e3171a45a2bb5eed37a9b"
FIXED = "994423313e840a6bf1331ee2197fb993ae1cd762"
AMBIGUOUS = "fcccaeb668cade97ab481d8ce986ce63f18976a1"
DOM = "340d823e8f56362bd863be5dde5ca303c7140e30"


@unittest.skipUnless(os.getenv("BISIM_E2E") == "1", "requires isolated Chromium runtime")
class PilotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.call("init", "--reference", PAGES, "--candidate", FIXED, "--write")

    def call(self, *args, code=0):
        proc = subprocess.run(
            [sys.executable, "-m", "bisim", *args, "--json"],
            capture_output=True,
            text=True,
            timeout=480,
            check=False,
            env=dict(os.environ, BISIM_STATE_HOME=str(self.home)),
        )
        self.assertEqual(proc.stderr, "")
        report = json.loads(proc.stdout)
        self.assertEqual(
            proc.returncode, code, report.get("error") or (report.get("result") or {}).get("reason")
        )
        self.assertEqual(report["schema_version"], 1)
        return report

    def test_hidden_regressions_and_display_only_patch(self):
        for rev, field, expected, actual in [
            (LOST, "amount", 9000, 10000),
            (DUPLICATE, "count", 1, 2),
            (DISPLAY, "amount", 9000, 10000),
        ]:
            with self.subTest(revision=rev):
                report = self.call(
                    "compare",
                    "--candidate",
                    rev,
                    "--flow",
                    "wholesale",
                    "--request-id",
                    rev,
                    code=1,
                )
                case = report["result"]["cases"][0]
                self.assertEqual(case["verdict"], "regression")
                self.assertTrue(case["screenshots_match"])
                self.assertEqual(
                    case["first_difference"],
                    {
                        "step": "Save",
                        "field": field,
                        "expected": expected,
                        "actual": actual,
                    },
                )
                self.assertEqual(case["evidence"]["candidate"]["confirmation"], 9000)
                for side in ("reference", "repeat", "candidate"):
                    events = case["evidence"][side]["trace"]
                    self.assertEqual(len(events), 6)
                    self.assertEqual(events[4]["step"], "save")
                    self.assertEqual(
                        events[4]["network"],
                        {
                            "method": "POST",
                            "operation": "create_order",
                            "status": 201,
                        },
                    )
                    self.assertEqual(events[5]["total"], 9000)
                retry = self.call(
                    "compare",
                    "--candidate",
                    rev,
                    "--flow",
                    "wholesale",
                    "--request-id",
                    rev,
                    code=1,
                )
                self.assertEqual(report["id"], retry["id"])

    def test_true_fix_and_retail_control(self):
        report = self.call("compare")
        self.assertEqual(report["result"]["verdict"], "pass")
        self.assertEqual(
            [
                case["evidence"]["candidate"]["orders"][0]["amount"]
                for case in report["result"]["cases"]
            ],
            [9000, 10000],
        )
        export = self.home / "evidence.json"
        self.call("inspect", report["id"], "--export", str(export))
        self.assertEqual(json.loads(export.read_bytes()), report)
        self.assertNotIn(str(self.home), str(report))
        self.assertIsNone(self.call("purge", report["id"], "--confirm")["result"])

    def test_ambiguity_and_missing_readers(self):
        for rev, missing, reason in [
            (AMBIGUOUS, None, "ambiguous"),
            (FIXED, "reference", "missing_reader"),
            (FIXED, "candidate", "missing_reader"),
        ]:
            with self.subTest(reason=reason, side=missing):
                options = ["--without-reader", missing] if missing else []
                report = self.call(
                    "compare", "--candidate", rev, "--flow", "wholesale", *options, code=2
                )
                self.assertEqual(report["result"]["reason"], reason)
                self.assertFalse(report["result"]["coverage"]["complete"])
                if missing == "reference":
                    self.assertIsNone(report["result"]["cases"][0]["evidence"]["candidate"])

    def test_allowed_dom_change_and_linked_repeat(self):
        report = self.call("compare", "--candidate", DOM, "--flow", "wholesale")
        self.assertEqual(report["result"]["verdict"], "pass")
        receipt = self.call("repeat", report["id"], "--candidate", LOST, "--defer")
        self.assertNotIn("result", receipt)
        row = self.wait_for(receipt["id"], {"finished", "error"})
        self.assertEqual(row["parent_id"], report["id"])
        self.assertEqual(row["exit_code"], 1)

    def wait_for(self, run_id, states):
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            row = self.call("inspect", run_id)
            if row["state"] in states:
                return row
            time.sleep(1)
        self.fail("Worker did not reach the expected state.")

    def test_cancellation_releases_the_slot_and_capture_stays_unapproved(self):
        receipt = self.call("compare", "--defer")
        self.wait_for(receipt["id"], {"running"})
        for _ in range(2):
            self.call("cancel", receipt["id"])
        self.assertEqual(self.wait_for(receipt["id"], {"cancelled"})["exit_code"], 5)
        capture = self.call("capture", "--import-flow", "examples/wholesale.json")
        self.assertEqual(capture["result"]["reason"], "pending_review")
        self.assertIsNone(capture["result"]["verdict"])
