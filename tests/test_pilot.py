"""End-to-end acceptance cases. Requires full Git history and the pilot image."""

import os
import unittest
from pathlib import Path

from bisim.sandbox import Sandbox
from bisim.source import snapshot


@unittest.skipUnless(os.getenv("BISIM_E2E") == "1", "requires isolated Chromium runtime")
class PilotTests(unittest.TestCase):
    def test_reference_checkout(self):
        store = snapshot(Path.cwd(), "4968138589ce6ce2147d1168fc5ed8fe22587bc8", "examples/store")
        result = Sandbox().observe(store, "wholesale", reader=True)
        self.assertEqual(
            result["orders"],
            [{"amount": 9000, "currency": "USD", "sku": "SKU-01", "quantity": 1}],
            result,
        )
        self.assertEqual(result["confirmation"], 9000)
        self.assertEqual(result["review"], 9000)
        self.assertEqual(len(result["screenshot"]), 64)
