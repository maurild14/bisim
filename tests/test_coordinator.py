"""Exercise comparison scheduling at the runner interface."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from bisim.coordinator import execute
from bisim.registry import Registry
from bisim.source import Snapshot


class Browser:
    def __init__(self, amounts):
        self.amounts = iter(amounts)
        self.calls = []

    def observe(self, source, flow, *, reader):
        self.calls.append((source.revision, flow))
        amount = next(self.amounts)
        total = 9000 if flow == "wholesale" else 10000
        return {
            "review": total,
            "confirmation": total,
            "orders": [{"amount": amount, "quantity": 1, "currency": "USD", "sku": "SKU-01"}]
            if reader
            else None,
        }


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        private = TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.registry = Registry(Path(private.name))
        self.stores = {key: Snapshot(key, "pages", key, b"") for key in ("reference", "candidate")}

    def run_case(self, amounts, *, mode="compare", flows=None, reader=True):
        browser = Browser(amounts)
        plan = {
            "mode": mode,
            "flows": flows or ["wholesale"],
            "reference": {"reader": "sqlite"},
            "candidate": {"reader": "sqlite" if reader else None},
        }
        row, _ = self.registry.register(plan)
        result = execute(self.registry, row["id"], self.stores, browser)
        self.assertEqual(self.registry.get(row["id"]), result)
        return result, browser.calls

    def test_two_fresh_references_precede_the_candidate(self):
        row, calls = self.run_case([9000, 9000, 10000])
        self.assertEqual(row["exit_code"], 1)
        self.assertEqual(row["result"]["first_difference"]["field"], "amount")
        self.assertEqual(calls, [("reference", "wholesale")] * 2 + [("candidate", "wholesale")])

    def test_unstable_reference_blocks_candidate(self):
        row, calls = self.run_case([9000, 10000])
        self.assertEqual(len(calls), 2)
        self.assertEqual(row["exit_code"], 2)
        self.assertEqual(row["result"]["reason"], "reference_unstable")

    def test_capture_does_not_compare_or_approve(self):
        row, calls = self.run_case([9000, 9000], mode="capture")
        self.assertEqual(len(calls), 2)
        self.assertEqual(row["exit_code"], 0)
        self.assertIsNone(row["result"]["verdict"])
        self.assertEqual(row["result"]["reason"], "pending_review")

    def test_missing_evidence_never_passes(self):
        row, _ = self.run_case([9000] * 3, reader=False)
        self.assertFalse(row["result"]["coverage"]["complete"])
        self.assertEqual(row["exit_code"], 2)

    def test_regression_survives_partial_coverage_in_another_flow(self):
        row, calls = self.run_case([9000, 9000, 10000, 10000, 9000], flows=["wholesale", "retail"])
        self.assertEqual(len(calls), 5)
        self.assertEqual(row["exit_code"], 1)
        self.assertFalse(row["result"]["coverage"]["complete"])

    def test_interruption_preserves_earlier_verdict_and_failed_checkpoint(self):
        row, _ = self.run_case([9000, 9000, 10000], flows=["wholesale", "retail"])
        self.assertEqual(row["result"]["verdict"], "regression")
        self.assertEqual(row["result"]["coverage"]["unfinished"], ["retail"])
        self.assertEqual(row["result"]["first_difference"]["field"], "amount")
        self.assertEqual(row["exit_code"], 1)

    def test_interrupted_run_records_unfinished_flows(self):
        row, _ = self.run_case([9000, 9000])
        self.assertEqual(row["exit_code"], 4)
        self.assertEqual(row["result"]["coverage"]["unfinished"], ["wholesale"])
