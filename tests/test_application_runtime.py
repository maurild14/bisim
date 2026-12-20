"""Synthetic SQL handoff, independent reads and sealed challenge controls."""

import json
import sqlite3
import unittest
from contextlib import closing
from itertools import product
from unittest.mock import patch

from bisim import application_runtime as runtime
from bisim import discovery_reference as reference


class ApplicationRuntimeTests(unittest.TestCase):
    def test_correct_candidate_replays_two_references_and_all_cases(self):
        tree = runtime.recipe("correct")
        with patch.object(reference, "_observe", wraps=reference._observe) as observe:
            result = runtime.verify(tree)
        self.assertEqual(observe.call_count, len(runtime.CASES) * 2)
        self.assertEqual(runtime.verify(tree), result)
        self.assertEqual(result["verdict"], "pass")
        self.assertTrue(result["complete"])
        self.assertEqual(result["differences"], [])
        self.assertEqual(tuple(row["case"] for row in result["observations"]), runtime.CASES)
        for row in result["observations"]:
            first, second = row["references"]
            self.assertIsNot(first, second)
            self.assertEqual(first, second)
            self.assertEqual(first, row["target"])
        self.assertNotIn("holdout", json.dumps(runtime.CONTRACT))

    def test_hardcoded_branch_matches_counts_and_fails_only_the_challenge(self):
        result = runtime.verify(runtime.recipe("branch"))
        self.assertEqual(result["verdict"], "regression")
        self.assertTrue(result["complete"])
        self.assertEqual({diff["case"] for diff in result["differences"]}, {"holdout"})
        first = result["differences"][0]
        self.assertEqual(first["files"], ["return.sql"])
        self.assertEqual(first["rule"], "committed")
        self.assertEqual(first["expected"], {"north": 0, "south": 1})
        self.assertEqual(first["observed"], {"north": 1, "south": 0})

    def test_controlled_reads_and_repaired_case_order(self):
        repeat = runtime.verify(runtime.recipe("repeat"))["differences"][0]
        self.assertEqual((repeat["case"], repeat["step"]), ("retry", 2))
        both = runtime.recipe("branch")
        both["availability.sql"] = runtime.recipe("dependency")["availability.sql"]
        initial = runtime.verify(both)
        first = initial["differences"][0]
        self.assertEqual(first["case"], "availability")
        self.assertEqual(first["files"], ["availability.sql"])
        replay = runtime.verify(both, first="holdout")
        self.assertEqual(replay["differences"][0]["case"], "holdout")
        self.assertCountEqual(replay["differences"], initial["differences"])
        fixed = runtime.verify(runtime.recipe("correct"), first="holdout")
        self.assertEqual(fixed["verdict"], "pass")
        order = [row["case"] for row in fixed["observations"]]
        self.assertEqual(order, ["holdout", *runtime.PUBLIC])
        with self.assertRaises(ValueError):
            runtime.verify(both, first="unknown")

    def test_grammar_variants_need_generic_identity_role_and_retry_guards(self):
        # Exhaust each file's advertised choices against its working counterpart.
        correct = runtime.recipe("correct")
        equivalent = correct["return.sql"].replace(
            "SET released = 1", "SET released = released + 1"
        )
        for path, spec in runtime.CONTRACT["statements"].items():
            choices = spec["choices"]
            for selection in product(*choices.values()):
                sql = spec["template"].format(**dict(zip(choices, selection)))
                with self.subTest(sql=sql):
                    result = runtime.verify({**correct, path: sql})
                    expected = "pass" if sql in (correct[path], equivalent) else "regression"
                    self.assertEqual(result["verdict"], expected)
                    self.assertTrue(result["complete"])

    def test_only_canonical_synthetic_sql_can_reach_the_runtime(self):
        correct = runtime.recipe("correct")
        marker = "SYNTHETIC_PRIVATE_MARKER"
        with patch.object(sqlite3, "connect", side_effect=AssertionError):
            for tree in [
                None,
                [],
                {"../return.sql": correct["return.sql"]},
                {"return.sql": correct["availability.sql"]},
                {"return.sql": False},
                {"return.sql": correct["return.sql"].replace("\n", "\r\n")},
                {"return.sql": correct["return.sql"] + "-- " + marker},
                {"availability.sql": correct["availability.sql"] + "SELECT 1;"},
                {"availability.sql": correct["availability.sql"].replace(":branch", repr(marker))},
            ]:
                with self.assertRaises(ValueError) as error:
                    runtime.verify(tree)
                self.assertNotIn(marker, str(error.exception))
            for tree in ({}, runtime.PARTIAL):
                result = runtime.verify(tree)
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertFalse(result["complete"])

    def test_observer_rejects_uncommitted_or_incomplete_state_and_has_no_write_grant(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(runtime._SCHEMA)
            db.execute("INSERT INTO loans VALUES ('north', 17, 0)")
            with self.assertRaisesRegex(ValueError, "uncommitted_effect"):
                runtime._committed(db, 17)
            db.commit()
            with self.assertRaisesRegex(ValueError, "incomplete_reader"):
                runtime._committed(db, 17)
            db.execute("INSERT INTO loans VALUES ('south', 17, 0)")
            db.commit()

            def deny_write(reader, local):
                self.assertIsNot(db, reader)
                with self.assertRaises(sqlite3.OperationalError):
                    reader.execute("DELETE FROM loans")
                return original(reader, local)

            original = runtime._read
            with patch.object(runtime, "_read", deny_write):
                self.assertEqual(runtime._committed(db, 17), {"north": 0, "south": 0})

    def test_unreliable_source_or_reader_blocks_pass_without_erasing_other_differences(self):
        original = runtime._target

        def missing(tree, case, *args):
            if case == "baseline":
                raise sqlite3.OperationalError("SYNTHETIC_PRIVATE_MARKER")
            return original(tree, case, *args)

        with patch.object(runtime, "_target", missing):
            blocked = runtime.verify(runtime.recipe("correct"))
            regression = runtime.verify(runtime.recipe("dependency"))
        self.assertFalse(blocked["complete"])
        self.assertEqual(blocked["verdict"], "inconclusive")
        self.assertFalse(regression["complete"])
        self.assertEqual(regression["verdict"], "regression")
        self.assertNotIn("SYNTHETIC_PRIVATE_MARKER", json.dumps(regression))
        with patch.object(reference, "_observe", return_value={"history": []}):
            result = runtime.verify(runtime.recipe("correct"))
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertFalse(any(row["complete"] for row in result["observations"]))

    def test_malformed_target_observations_never_reach_review(self):
        original = runtime._target

        def broken(tree, case, *args):
            steps = original(tree, case, *args)
            if case == "baseline":
                steps[0]["committed"]["north"] = True
            if case == "availability":
                steps[0]["availability"].pop("south")
            if case == "retry":
                steps.pop()
            if case == "role_denied":
                steps[0]["changed"] = False
            if case == "holdout":
                steps[0]["extra"] = "SYNTHETIC_PRIVATE_MARKER"
            return steps

        with patch.object(runtime, "_target", broken):
            result = runtime.verify(runtime.recipe("correct"))
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertFalse(any("target" in row for row in result["observations"]))
        self.assertNotIn("SYNTHETIC_PRIVATE_MARKER", json.dumps(result))
