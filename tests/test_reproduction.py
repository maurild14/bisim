"""Exercise the opt-in, synthetic-only checkout diagnostics."""

import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import Mock, call, patch

from bisim.project import STEPS
from bisim.reproduction import BEFORE_SAVE, DIRECT, main, preview_save, reduce_checkout
from bisim.source import ConfigurationError

STORES = {"reference": "pages", "candidate": "app"}


def order(count=1, *, direct=False, **fields):
    row = {"amount": 9000, "sku": "SKU-01", "currency": "USD", "quantity": 1}
    observation = {"review": 9000, "confirmation": 9000, "orders": [row] * count}
    if direct:
        observation["steps"] = DIRECT
    else:
        observation["trace"] = [
            {"step": step, "total": 9000, "network": None, "elapsed_ms": 1}
            for step in [*BEFORE_SAVE, "save", "confirm"]
        ]
    return {**observation, **fields}


def trial(candidate):
    return [order(direct=True), order(direct=True), candidate]


class ReductionTests(unittest.TestCase):
    def run_observations(self, *observations):
        self.engine = Mock()
        self.engine.observe.side_effect = [order(), order(), *observations]
        return reduce_checkout(self.engine, STORES, "wholesale")

    def test_references_and_candidate_are_replayed_for_each_attempt(self):
        duplicate = trial(order(2, direct=True))
        report = self.run_observations(order(2), *duplicate, *duplicate)
        self.assertTrue(report["shortened"])
        self.assertEqual(report["steps"], DIRECT)
        self.assertEqual(
            self.engine.observe.call_args_list,
            [
                call(side, "wholesale", reader=True, experiment=mode)
                for mode in [None, "direct", "direct"]
                for side in ["pages", "pages", "app"]
            ],
        )

    def test_changed_or_incomplete_second_trial_keeps_the_original(self):
        for second in (
            order(direct=True),
            order(3, direct=True),
            order(2, direct=True, review=9999),
            order(2, direct=True, confirmation=None, issue="timeout"),
            order(2, direct=True, steps=["save"]),
            order(2, direct=True, issue="ambiguous"),
            ConfigurationError("synthetic private marker"),
        ):
            with self.subTest(second=second):
                report = self.run_observations(
                    order(2), *trial(order(2, direct=True)), *trial(second)
                )
                self.assertFalse(report["shortened"])
                self.assertEqual(report["steps"], STEPS)
                self.assertEqual(report["original"]["first_difference"]["actual"], 2)
                self.assertNotIn("private marker", json.dumps(report))

    def test_skips_reduction_for_pass_missing_coverage_or_redaction(self):
        redacted = order()
        redacted["orders"][0]["sku"] = "other"
        for original in (order(), order(2, issue="timeout"), redacted):
            report = self.run_observations(original)
            self.assertFalse(report["shortened"])
            self.assertEqual(report["trials"], [])

    def test_unstable_direct_reference_stops_before_candidate(self):
        report = self.run_observations(order(2), order(direct=True), order(2, direct=True))
        self.assertFalse(report["shortened"])
        self.assertEqual(report["trials"][0]["reason"], "reference_unstable")
        self.assertEqual(self.engine.observe.call_count, 5)

    def test_unapproved_modes_and_revisions_stop_before_docker(self):
        for args in (
            ["--reduce", "--candidate", "private-marker"],
            ["--reduce", "--preview-save", "--candidate", "9944233"],
            ["--candidate", "9944233"],
            ["--send", "--candidate", "9944233"],
        ):
            output = StringIO()
            with (
                patch.object(sys, "argv", ["diagnostics", "--flow", "wholesale", *args]),
                patch("bisim.reproduction.Sandbox") as sandbox,
                redirect_stdout(output),
            ):
                self.assertEqual(main(), 3)
                sandbox.assert_not_called()
                self.assertNotIn("private-marker", output.getvalue())


class PreviewTests(unittest.TestCase):
    def preview(self, **candidate):
        engine = Mock()
        signals = {"script_body_bytes": 12, "missing_metadata": 1, "unnamed_buttons": 0}
        ready = {"review": 9000, "mapped": True, "steps": BEFORE_SAVE, "route": signals}
        engine.observe.side_effect = [ready, {**ready, **candidate}]
        return preview_save(engine, STORES, "wholesale")

    def test_preview_requires_identical_review_and_both_controls_without_writes(self):
        for side in (
            {"mapped": False},
            {"issue": "ambiguous"},
            {"review": 10000},
            {"steps": DIRECT},
            {"orders": []},
            {"confirmation": 9000},
        ):
            self.assertFalse(self.preview(**side)["mapped"])

    def test_signals_are_advisory_and_private_fields_are_withheld(self):
        signals = {"script_body_bytes": 42, "missing_metadata": 0, "unnamed_buttons": 1}
        report = self.preview(route=signals)
        self.assertEqual(report["above_reference"], ["script_body_bytes", "unnamed_buttons"])
        self.assertTrue(report["mapped"])
        for invalid in (
            None,
            {**signals, "title": "private-marker"},
            {**signals, "unnamed_buttons": True},
        ):
            report = self.preview(route=invalid)
            self.assertIsNone(report["above_reference"])
            self.assertTrue(report["mapped"])
            self.assertNotIn("private-marker", json.dumps(report))


@unittest.skipUnless(os.getenv("BISIM_E2E") == "1", "requires isolated Chromium runtime")
class ReproductionTests(unittest.TestCase):
    def run_case(self, revision, mode, code):
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "bisim.reproduction",
                "--candidate",
                revision,
                "--flow",
                "wholesale",
                mode,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=600,
        )
        self.assertEqual(proc.stderr, "")
        self.assertEqual(proc.returncode, code)
        return json.loads(proc.stdout)

    def test_duplicate_persists_twice(self):
        report = self.run_case("bf82756", "--reduce", 1)
        self.assertTrue(report["shortened"])
        self.assertEqual(report["steps"], DIRECT)
        self.assertEqual(len(report["trials"]), 2)
        for case in [report["original"], *report["trials"]]:
            self.assertTrue(case["coverage"]["complete"])
            self.assertEqual(
                case["first_difference"],
                {"step": "Save", "field": "count", "expected": 1, "actual": 2},
            )

    def test_lost_discount_requires_back(self):
        report = self.run_case("1c9ef49", "--reduce", 1)
        self.assertFalse(report["shortened"])
        self.assertEqual(report["steps"], STEPS)
        self.assertEqual(
            report["original"]["first_difference"],
            {"step": "Save", "field": "amount", "expected": 9000, "actual": 10000},
        )
        self.assertEqual([case["verdict"] for case in report["trials"]], ["pass", "pass"])

    def test_preview_checks_both_versions_and_blocks_ambiguity(self):
        for revision, mapped in [("9944233", True), ("fcccaeb", False)]:
            with self.subTest(revision=revision):
                report = self.run_case(revision, "--preview-save", 0 if mapped else 2)
                self.assertEqual(report["mapped"], mapped)
                self.assertTrue(report["sides"]["reference"]["mapped"])
                self.assertEqual(report["sides"]["candidate"]["ambiguous"], not mapped)
                self.assertNotIn("verdict", report)
                for side in report["sides"].values():
                    self.assertGreater(side["route"]["script_body_bytes"], 0)
                    self.assertEqual(side["route"]["unnamed_buttons"], 0)
                    self.assertEqual(side["route"]["missing_metadata"], 1)
