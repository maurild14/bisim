"""Preflight checks for the fixed synthetic store benchmark."""

import unittest
from unittest.mock import patch

from scripts.measure import CONTROLS, FAULTS, TIERS, measure, summarize, targets, trial


class MeasurementTests(unittest.TestCase):
    def test_assignment_is_fixed_across_both_customer_tiers(self):
        self.assertEqual(len(set(CONTROLS)), 10)
        faults = {(name, tier) for name, _, _ in FAULTS for tier in TIERS}
        self.assertEqual(len(faults), 20)
        self.assertEqual(sum(level == "critical" for _, _, level in FAULTS), 7)

    def test_p95_is_the_twenty_ninth_ordered_batch_of_thirty(self):
        metrics = {"case_bytes": [40, 100, 80], "difference_s": []}
        report = summarize(list(range(30, 0, -1)), metrics)
        self.assertEqual(report["p95_batch_s"], 29)
        self.assertEqual(report["median_case_bytes"], 80)
        self.assertIsNone(report["median_to_difference_s"])

    def test_unstable_reference_stops_before_the_seeded_write(self):
        calls = []

        def unavailable(*args):
            calls.append(args)
            return {"issue": "unavailable"}

        result = trial(unavailable, self.fail, "retail", "switch", "duplicate")
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertEqual(calls, [("retail", "switch")] * 2)

    def test_smoke_or_short_sample_cannot_satisfy_thresholds(self):
        self.assertIsNone(targets({"smoke": True}))
        self.assertIsNone(targets({"smoke": False, "batches": 29}))
        self.assertIsNone(targets({"smoke": False, "batches": 30, "controls": 99}))

    def test_missing_fault_observations_are_misses_and_reference_failures_count(self):
        warm = {"verdict": "pass", "evidence": {"candidate": {"trace": [{}]}}}
        missing = {"verdict": "inconclusive", "first_difference": None}
        with (
            patch("scripts.measure.Sandbox"),
            patch("scripts.measure.service"),
            patch("scripts.measure.trial", side_effect=[warm] + [missing] * 320),
            patch("builtins.print"),
        ):
            report = measure()
        self.assertEqual(report["detected"], 0)
        self.assertEqual(len(report["misses"]), 20)
        self.assertEqual(report["failed_controls"], 300)
        self.assertEqual(report["inconclusive"], 100)
        self.assertFalse(report["targets"]["stability"])
        self.assertFalse(report["targets"]["detection"])

    def test_exact_pilot_boundaries_and_critical_misses(self):
        boundary = {
            "smoke": False,
            "batches": 30,
            "controls": 100,
            "detected": 18,
            "critical": 14,
            "false_regressions": 1,
            "inconclusive": 2,
            "p95_batch_s": 300.0,
        }
        self.assertEqual(
            targets(boundary), {"detection": True, "stability": True, "duration": True}
        )
        for metric, value, category in (
            ("detected", 17, "detection"),
            ("critical", 13, "detection"),
            ("false_regressions", 2, "stability"),
            ("inconclusive", 3, "stability"),
            ("p95_batch_s", 300.001, "duration"),
        ):
            with self.subTest(metric=metric):
                self.assertFalse(targets({**boundary, metric: value})[category])
