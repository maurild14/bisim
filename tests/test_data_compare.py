"""Business-key reconciliation under skew, faults and incomplete observations."""

import json
import sqlite3
import unittest
from itertools import repeat
from unittest.mock import MagicMock, patch

from bisim import data_compare
from bisim.data_compare import compare, gap
from scripts.data_benchmark import run


def record(key, *fields):
    return key.encode(), tuple(field.encode() for field in fields)


class ReconciliationTests(unittest.TestCase):
    def test_second_partition_timeout_preserves_only_completed_proof(self):
        left = [(b"\0", (b"a",)), (b"\1", (b"z",))]
        for value, verdict, count in ((b"b", "regression", 1), (b"a", "inconclusive", 0)):
            # Start, four input rows, then one clock sample per distinct projection.
            ticks = [0] * (6 + count) + [999, 999]
            with patch.object(data_compare, "monotonic", side_effect=ticks):
                result = compare(left, [(b"\0", (value,)), left[1]], partitions=2)
            self.assertFalse(result["complete"])
            self.assertEqual(result["verdict"], verdict)
            self.assertEqual(result["counts"]["fields"], count)
            self.assertEqual([e["field"] for e in result["examples"]], [0] * count)

    def test_same_totals_changed_relations_children_and_multiplicity(self):
        left = [
            record("north-1", "private-a", "x"),
            record("south-1", "private-b", "x"),
            record("north-2", "private-a", "y"),
            record("child-1", "private-b", "y"),
            record("omitted", "private-a", "z"),
        ]
        right = [
            record("north-1", "private-b", "x"),
            record("south-1", "private-a", "x"),
            record("north-2", "private-a", "z"),
            left[3],
            left[3],
            record("extra", "private-a", "z"),
        ]
        outcome = compare(left, reversed(right), relationships=(0,))
        self.assertTrue(outcome["complete"])
        self.assertEqual(outcome["verdict"], "regression")
        self.assertEqual(outcome["counts"]["relationships"], 2)
        self.assertEqual(outcome["counts"]["fields"], 1)
        self.assertEqual(outcome["counts"]["target_duplicates"], 1)
        self.assertEqual(outcome["counts"]["missing"], 1)
        self.assertEqual(outcome["counts"]["additional"], 1)
        self.assertEqual(outcome["counts"]["target_keys"], 5)
        self.assertEqual(len(outcome["ledger"]), 100)
        self.assertTrue(all(p["source_read"] and p["target_read"] for p in outcome["ledger"]))
        self.assertNotIn("private", json.dumps(outcome))
        self.assertNotIn("north", json.dumps(outcome))
        another = compare(reversed(left), right, relationships=(0,))
        self.assertEqual(outcome["examples"], another["examples"])
        self.assertEqual(outcome["ledger"], another["ledger"])

    def test_partition_and_key_framing(self):
        left = [record("one", "ab", "c"), record("two", "a", "bc")]
        control = compare(left, reversed(left), partitions=1)
        self.assertEqual(control["verdict"], "pass")
        self.assertTrue(control["ledger"][0]["hash_match"])
        changed = compare(left, [record("one", "a", "bc"), left[1]], partitions=1)
        self.assertFalse(changed["ledger"][0]["hash_match"])
        self.assertEqual(changed["counts"]["fields"], 2)

    def test_matching_duplicate_still_breaks_uniqueness(self):
        rows = [record("same", "a"), record("same", "b")]
        result = compare(rows, rows, partitions=1)
        self.assertEqual(result["verdict"], "regression")
        self.assertTrue(result["ledger"][0]["hash_match"])
        self.assertEqual(result["counts"]["source_duplicates"], 1)
        self.assertEqual(result["counts"]["target_duplicates"], 1)

    def test_multiset_keeps_occurrences_without_pairing_unrelated_fields(self):
        a, b = record("same", "a"), record("same", "b")
        control = compare([a, b, b], [b, a, b], unique=False)
        self.assertEqual(control["verdict"], "pass")
        self.assertEqual(control["counts"]["source_keys"], 0)
        self.assertEqual(control["counts"]["target_keys"], 0)
        self.assertEqual(control["counts"]["source_duplicates"], 1)
        changed = compare([a, b, b], [b, a, a], unique=False)
        self.assertEqual(changed["verdict"], "regression")
        self.assertEqual(changed["counts"]["missing"], 1)
        self.assertEqual(changed["counts"]["additional"], 1)
        self.assertEqual(changed["counts"]["fields"], 0)
        skew = compare(repeat(a, 10_000), repeat(a, 2), unique=False)
        self.assertEqual(skew["counts"]["missing"], 9_998)

    def test_examples_bounded_counts_exact(self):
        result = compare((record(str(i)) for i in range(100)), [], partitions=1)
        self.assertEqual(result["counts"]["missing"], 100)
        self.assertEqual(len(result["examples"]), 8)
        self.assertEqual([e["ordinal"] for e in result["examples"]], list(range(1, 9)))

    def test_no_negative_inference_from_unknown_rows(self):
        item = record("key", "ok")
        for bad in [None, (), (b"", ()), (b"key", (2,)), record("other", "1", "2")]:
            with self.subTest(value=bad):
                result = compare([item], [bad])
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertFalse(result["complete"])
                self.assertEqual(result["counts"]["invalid_target"], 1)
                self.assertEqual(result["counts"]["missing"], 0)
                self.assertTrue(all(p["hash_match"] is None for p in result["ledger"]))
        result = compare([None], [item])
        self.assertEqual(result["counts"]["additional"], 0)
        self.assertEqual(result["verdict"], "inconclusive")

    def test_invalid_row_preserves_valid_violation(self):
        result = compare([record("one", "a"), record("two", "b")], [record("one", "c"), None])
        self.assertEqual(result["counts"]["missing"], 0)
        self.assertEqual(result["counts"]["fields"], 1)
        self.assertEqual(result["verdict"], "regression")
        self.assertFalse(result["complete"])

    def test_ambiguous_keys_do_not_create_artificial_field_pairings(self):
        result = compare(
            [record("key", "left"), record("key", "right")],
            [record("key", "other")],
            relationships=(0,),
        )
        self.assertEqual(result["counts"]["source_duplicates"], 1)
        self.assertEqual(result["counts"]["relationships"], 0)
        self.assertEqual(result["counts"]["missing"], 0)
        self.assertEqual(result["counts"]["additional"], 0)
        self.assertEqual([e["kind"] for e in result["examples"]], ["source_duplicate"])

    def test_unprojectable_bag_member_cannot_prove_missing_occurrence(self):
        a = record("bag", "same")
        result = compare([a, a], [a, None], unique=False)
        self.assertEqual(result["counts"]["missing"], 0)
        self.assertEqual(result["verdict"], "inconclusive")

    def test_denied_or_interrupted_reader_does_not_prove_absence(self):
        def interrupted():
            yield record("one", "a")
            raise sqlite3.OperationalError("private failure")

        result = compare([record("one", "a"), record("two", "b")], interrupted())
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertEqual(result["reason"], "incomplete_read")
        self.assertEqual(result["counts"]["missing"], 0)
        self.assertTrue(all(p["source_read"] and not p["target_read"] for p in result["ledger"]))
        self.assertNotIn("private", json.dumps(result))

    def test_invalid_plans_do_not_consume_readers(self):
        reader = MagicMock()
        for kwargs in (
            {"partitions": True},
            {"partitions": 0},
            {"partitions": 101},
            {"relationships": (0, 0)},
            {"relationships": (False,)},
            {"unique": 1},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                compare(reader, [], **kwargs)
        reader.__iter__.assert_not_called()
        self.assertEqual(compare([], [])["verdict"], "inconclusive")
        self.assertEqual(gap("private reason", 4)["reason"], "incomplete_read")

    def test_record_time_and_spill_caps_fail_closed(self):
        for name, value in (
            ("MAX_ROWS", 1),
            ("MAX_SECONDS", -1),
            ("MAX_RECORD", 1),
            ("MAX_PAGES", 1),
        ):
            with self.subTest(name=name), patch.object(data_compare, name, value):
                rows = [record("one", "x"), record("two", "y")]
                result = compare(rows, rows)
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertFalse(result["complete"])
                self.assertTrue(all(not p["source_read"] for p in result["ledger"]))

    def test_expired_empty_read_cannot_prove_missing(self):
        now = 0

        def late():
            nonlocal now
            now += data_compare.MAX_SECONDS + 1
            yield from ()

        with patch.object(data_compare, "monotonic", lambda: now):
            result = compare([record("one", "a")], late())
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertEqual(result["reason"], "budget_exceeded")
        self.assertEqual(result["counts"]["missing"], 0)

    @unittest.skipIf(sqlite3.sqlite_version_info < (3, 37), "Reader requires SQLite 3.37+")
    def test_benchmark_smoke(self):
        report = run(1024)
        self.assertEqual(report["metrics"]["concurrency"], 1)
        self.assertGreater(report["metrics"]["spill_bytes"], 0)
        self.assertGreater(report["metrics"]["peak_process_bytes"], 0)
