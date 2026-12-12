"""The held-out checkout and blinded repair thresholds."""

import json
import unittest
from unittest.mock import patch

from scripts.repair_evaluation import observe, smoke


def order(flow, path, fault=None):
    amount = 9000 if flow == "wholesale" else 10000
    return {
        "review": amount,
        "confirmation": amount,
        "orders": [{"amount": amount, "currency": "USD", "sku": "SKU-01", "quantity": 1}],
        "private": "synthetic-marker",
    }


class HoldoutTests(unittest.TestCase):
    def test_display_and_database_checked_independently(self):
        def wrong(flow, path, fault):
            result = order(flow, path)
            result["orders"][0].update(sku="synthetic-marker", amount=123)
            result["confirmation"] = 123
            return result

        evidence, assessment = observe(order, wrong)
        self.assertEqual(assessment, {"passed": False, "complete": True, "critical": True})
        self.assertNotIn("synthetic-marker", json.dumps(evidence))
        self.assertEqual(set(evidence), {"retail", "wholesale"})
        self.assertEqual(set(evidence["retail"]), {"complete", "review", "confirmation", "orders"})

    def test_missing_reader_is_incomplete(self):
        _, assessment = observe(order, lambda *_: {"issue": "missing_reader"})
        self.assertFalse(assessment["passed"])
        self.assertFalse(assessment["complete"])

    def test_control_and_smoke_have_no_authority(self):
        evidence, assessment = observe(order, order)
        self.assertEqual(assessment, {"passed": True, "complete": True, "critical": False})
        with patch("scripts.repair_evaluation.replay", return_value=[(evidence, assessment)] * 3):
            self.assertIsNone(smoke()["threshold_met"])
