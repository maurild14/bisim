"""Preflight checks for the fixed synthetic store benchmark."""

import unittest

from scripts.measure import CONTROLS, FAULTS, TIERS, summarize, trial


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
