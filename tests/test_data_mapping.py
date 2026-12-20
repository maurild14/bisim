import unittest
from decimal import Decimal

from bisim.data_mapping import MISSING, canonical


class TypedEvidence(unittest.TestCase):
    def test_exact_values_and_rejected_losses(self):
        self.assertEqual(canonical("decimal:2", "7.50"), canonical("decimal:2", Decimal("7.50")))
        for kind, value in (
            ("decimal:2", "7.5"),
            ("decimal:2", "7.501"),
            ("decimal:2", 7.50),
            ("decimal:2", Decimal("Infinity")),
            ("decimal:0", "NaN"),
            ("integer", 2**63),
            ("integer", True),
            ("text", b"\xff"),
            ("text", "\ud800"),
            ("currency", "usd"),
            ("integer", "01"),
        ):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                canonical(kind, value)

    def test_empty_absent_unicode_and_collections(self):
        self.assertEqual(len({canonical("text", v) for v in ("", MISSING, None)}), 3)
        self.assertNotEqual(canonical("text", "é"), canonical("text", "e\u0301"))
        self.assertEqual(canonical("nfc", "é"), canonical("nfc", "e\u0301"))
        self.assertNotEqual(canonical("nfc", "A"), canonical("nfc", "a"))
        self.assertEqual(
            canonical("multiset:integer", "[1,2]"), canonical("multiset:integer", [2, 1])
        )
        self.assertNotEqual(
            canonical("ordered:text", ["a", "b"]), canonical("ordered:text", ["b", "a"])
        )
        self.assertNotEqual(
            canonical("multiset:text", ["a"]), canonical("multiset:text", ["a", "a"])
        )
        self.assertEqual(canonical("bytes", b"\xff"), canonical("bytes", memoryview(b"\xff")))

    def test_time_is_exact_and_local_zone_is_required(self):
        self.assertEqual(
            canonical("instant:3", "2026-04-02T01:00:00.100+01:00"),
            canonical("instant:3", "2026-04-02T00:00:00.100Z"),
        )
        self.assertTrue(canonical("local:0:UTC", "2026-04-02T00:00:00"))
        for kind, value in (
            ("instant:3", "2026-04-02T00:00:00.1001Z"),
            ("instant:0", "2026-04-02T00:00:00"),
            ("local:0:UTC", "2026-04-02T00:00:00Z"),
            ("instant:0", "2026-04-02T00:00:00+01:60"),
        ):
            with self.assertRaises(ValueError):
                canonical(kind, value)
