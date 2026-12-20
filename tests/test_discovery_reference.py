"""Synthetic phase-two reference, binding and policy checks."""

import copy
import json
import sqlite3
import unittest
from unittest.mock import patch

from bisim import discovery_reference as ref


class ReferenceTests(unittest.TestCase):
    def test_passive_catalog_cannot_start_a_run(self):
        with patch.object(ref, "_observe", side_effect=AssertionError):
            graph = ref.catalog()
            self.assertEqual(graph["max_writes"], 128)
            self.assertTrue(
                {"select", "back", "cancel", "parallel_return"} <= set(graph["actions"])
            )

    def test_invalid_intents_block_before_reset_and_never_escape(self):
        marker = "SYNTHETIC_PRIVATE_INPUT"
        with patch.object(ref, "_reset", side_effect=AssertionError):
            for actions, kwargs, reason in [
                ([marker], {}, "unknown_effect"),
                (["choose"], {}, "ambiguous_action"),
                (["return"], {}, "unmet_prerequisite"),
                (ref.BASE, {"destination": marker}, "denied_destination"),
                (ref.BASE, {"allowed_actions": ["select", "review"]}, "denied_action"),
                (ref.BASE, {"allowed_actions": [marker]}, "invalid_permissions"),
                (ref.BASE, {"write_budget": 1}, "write_budget"),
                (["select"] * 25, {}, "step_budget"),
                (ref.BASE, {"role": marker}, "unknown_identity"),
                ([*ref.BASE, "retry"], {"role": "member"}, "authentication_boundary"),
                (["select", "review", "parallel_return"], {"write_budget": 3}, "write_budget"),
            ]:
                result = ref.record(
                    actions=actions, **{"role": "librarian", "write_budget": 2, **kwargs}
                )
                self.assertEqual(result["reason"], reason)
                self.assertEqual(result["writes_used"], 0)
                self.assertNotIn(marker, json.dumps(result))
            for budget in (True, -1, 129, 1.5):
                with self.assertRaises(ValueError):
                    ref.explore(write_budget=budget)

    def test_history_roles_independent_resets_and_committed_observations(self):
        suite = ref.explore(write_budget=18)
        self.assertEqual(suite["state"], "complete")
        self.assertEqual(suite["writes_used"], 18)
        self.assertEqual(suite["coverage"]["unreplayed"], [])
        cases = {case["name"]: case for case in suite["cases"]}
        self.assertEqual(len(cases), 8)
        for case in cases.values():
            first, second = case["observations"]
            self.assertEqual(first, second)
            self.assertIsNot(first, second)

        def observation(name):
            return cases[name]["observations"][0]

        self.assertEqual(observation("baseline")["facts"], observation("back")["facts"])
        self.assertNotEqual(observation("baseline")["history"], observation("back")["history"])
        self.assertEqual(observation("two_branches")["facts"], {"north": 1, "south": 1})
        self.assertEqual(observation("retry")["outcome"], "duplicate")
        self.assertEqual(observation("concurrent")["outcome"], "one_release")
        self.assertEqual(
            observation("concurrent")["history"][-1]["barriers"],
            ["both_received", "both_committed"],
        )
        self.assertEqual(observation("cancel")["outcome"], "cancelled")
        self.assertEqual(observation("role_denied")["outcome"], "denied")
        self.assertEqual(observation("role_denied")["facts"], {"north": 0, "south": 0})
        retained = json.dumps(suite)
        with sqlite3.connect(":memory:") as db:
            ref._reset(db, 0, 17)
            for (physical_id,) in db.execute("SELECT id FROM copies"):
                self.assertNotIn(str(physical_id), retained.replace(suite["profile_digest"], ""))

    def test_redesign_binds_by_stable_handles_and_detects_actual_collision(self):
        old = ref._controls("list", redesigned=False)
        new = ref._controls("list", redesigned=True)
        self.assertNotEqual(old[0], new[0])
        self.assertNotEqual(old[0]["caption"], new[-1]["caption"])
        for layout in (False, True):
            self.assertEqual(ref._bind("list", "select", layout), "select")
            with self.assertRaisesRegex(ValueError, "ambiguous_action"):
                ref._bind("list", "choose", layout)
        result = ref.record("librarian", ref.BASE, write_budget=2)
        self.assertEqual(result["observations"][0], result["observations"][1])
        with patch.object(ref, "_controls", return_value=[old[0], old[0]]):
            self.assertEqual(
                ref.record("librarian", ref.BASE, write_budget=2)["reason"], "ambiguous_action"
            )

    def test_redesign_cannot_rebind_a_later_step_after_an_earlier_write(self):
        original = ref._controls

        def changed(state, redesigned):
            if state == "result" and redesigned:
                return [{"id": "other", "intent": "retry"}]
            return original(state, redesigned)

        with (
            patch.object(ref, "_controls", side_effect=changed),
            patch.object(ref, "_reset", side_effect=AssertionError),
        ):
            result = ref.record("librarian", [*ref.BASE, "retry"], write_budget=4)
            self.assertEqual(result["reason"], "unapproved_binding")
            self.assertEqual(result["writes_used"], 0)

    def test_uncommitted_effect_missing_branch_and_dirty_reset_block(self):
        with sqlite3.connect(":memory:") as db:
            ref._reset(db, 0, 17)
            db.execute("DELETE FROM copies WHERE branch = 'south'")
            with self.assertRaisesRegex(ValueError, "uncommitted_effect"):
                ref._snapshot(db)
            db.commit()
            with self.assertRaisesRegex(ValueError, "incomplete_snapshot"):
                ref._snapshot(db)

        reset = ref._reset

        def dirty(db, generation, fixture):
            reset(db, generation, fixture)
            with db:
                db.execute("INSERT INTO releases SELECT id FROM copies WHERE branch = 'north'")

        with patch.object(ref, "_reset", side_effect=dirty) as attempt:
            result = ref.explore(write_budget=32)
        self.assertEqual(attempt.call_count, 1)
        self.assertEqual(result["reason"], "incomplete_observation")
        self.assertEqual(result["coverage"]["transitions"], [])
        self.assertEqual(len(result["coverage"]["unreplayed"]), len(ref.CASES))
        self.assertEqual(result["writes_used"], 2)

    def test_reset_checks_unselected_copy_identity_even_when_counts_match(self):
        reset = ref._reset

        def swapped(db, generation, fixture):
            reset(db, generation, fixture)
            with db:
                db.execute("UPDATE copies SET local = local + 1 WHERE branch = 'south'")

        with patch.object(ref, "_reset", side_effect=swapped):
            result = ref.record("librarian", ref.BASE, write_budget=2)
        self.assertEqual(result["reason"], "incomplete_observation")

    def test_incomplete_or_unexpected_reader_output_never_reaches_evidence(self):
        marker = "SYNTHETIC_PRIVATE_RESPONSE"
        observed = ref._observe("librarian", ref.BASE, 0, "reference")
        for corrupt in (
            lambda o: o.update(raw=marker),
            lambda o: o["history"].pop(),
            lambda o: o["history"][1].update(outcome=marker),
            lambda o: o["history"][2]["facts"].pop("south"),
            lambda o: o["history"][2]["facts"].update(north=True),
        ):
            altered = copy.deepcopy(observed)
            corrupt(altered)
            with patch.object(ref, "_observe", return_value=altered):
                result = ref.record("librarian", ref.BASE, write_budget=2)
                self.assertEqual(result["reason"], "incomplete_observation")
                self.assertEqual(result["observations"], [])
                self.assertNotIn(marker, json.dumps(result))

        # A boolean is equal to integer one under Python equality, but not on the wire.
        altered = copy.deepcopy(observed)
        altered["history"][2]["facts"]["north"] = True
        with patch.object(ref, "_observe", side_effect=[observed, altered]):
            result = ref.record("librarian", ref.BASE, write_budget=2)
            self.assertEqual(result["reason"], "unstable_reference")

    def test_coverage_distinguishes_replayed_cases_from_unexplored_edges(self):
        declared = ref.catalog()["cases"]
        budget = sum(case["writes_required"] for case in declared)
        suite = ref.explore(write_budget=budget)
        self.assertEqual(suite["writes_used"], budget)
        for case in suite["cases"]:
            self.assertEqual(case["writes_used"], case["writes_required"])
        coverage = suite["coverage"]
        self.assertEqual(coverage["unreplayed"], [])
        seen = {tuple(edge) for edge in coverage["transitions"]}
        missing = {tuple(edge) for edge in coverage["uncovered_transitions"]}
        self.assertFalse(seen & missing)
        self.assertIn(("member", "north", "review", "return", "review"), seen)
        self.assertIn(("member", "south", "review", "return", "review"), missing)
        self.assertIn(("librarian", "south", "result", "retry", "result"), missing)
        self.assertNotIn(("member", "north", "result", "retry", "result"), missing)

    def test_ranking_and_observed_rule_evidence(self):
        partial = ref.explore(write_budget=6, criticality={"two_branches": 3})
        self.assertEqual(
            [case["name"] for case in partial["cases"][:2]], ["baseline", "two_branches"]
        )
        self.assertEqual(partial["state"], "blocked")
        self.assertIn("retry", partial["coverage"]["unreplayed"])
        self.assertEqual(partial["rules"][0]["state"], "unverified")
        full = ref.explore(write_budget=18)
        good, misleading = full["rules"]
        self.assertEqual(good["state"], "supported")
        self.assertEqual(misleading["state"], "rejected")
        self.assertEqual(set(misleading["counterexamples"]), {"retry", "concurrent"})

    def test_manual_demonstration_needs_complete_matching_typed_histories(self):
        result = ref.record("librarian", ref.BASE, write_budget=2)
        self.assertTrue(ref.supports_record(result, "one_release_per_loan"))
        for field, changed in [
            ("facts", {"north": True, "south": 0}),
            ("outcome", "denied"),
            ("history", []),
        ]:
            altered = copy.deepcopy(result)
            for obs in altered["observations"]:
                obs[field] = changed
            self.assertFalse(ref.supports_record(altered, "one_release_per_loan"))
        result["actions"] = []
        self.assertFalse(ref.supports_record(result, "one_release_per_loan"))

    def test_reset_failure_and_inconsistent_observations_withhold_support(self):
        with patch.object(ref, "_observe", side_effect=sqlite3.OperationalError):
            result = ref.record("librarian", ref.BASE, write_budget=2)
            self.assertEqual(result["reason"], "incomplete_observation")
            self.assertEqual(result["writes_used"], 2)
        with patch.object(ref, "_observe", side_effect=[{"facts": {}}, {"facts": {"north": 1}}]):
            result = ref.record("librarian", ref.BASE, write_budget=2)
            self.assertEqual(result["reason"], "unstable_reference")
            self.assertIsNone(ref._violation(result))

    def test_private_challenges_vary_fixture_and_publish_only_counts(self):
        with patch.object(ref, "_observe", wraps=ref._observe) as observe:
            result = ref.challenge("one_release_per_loan", seed=37)
            self.assertEqual(result, {"state": "passed", "count": 2})
            args = [call.args for call in observe.call_args_list]
            self.assertEqual(len(args), 4)
            self.assertEqual(args[0][-1], args[1][-1])
            self.assertNotEqual(args[0][-1], args[2][-1])
            self.assertEqual({args[0][1][0], args[2][1][0]}, {"select", "other"})
            self.assertEqual(
                sum(sum(action in ref.WRITES for action in call[1]) for call in args), 12
            )
        self.assertEqual(ref.challenge("one_release_per_request"), {"state": "blocked", "count": 0})
        with patch.object(ref, "_observe", return_value={"history": []}):
            self.assertEqual(
                ref.challenge("one_release_per_loan", seed=37), {"state": "blocked", "count": 0}
            )

    def test_reduce_back_fault_and_reject_control(self):
        full = ["select", "review", "cancel", "select", "review", "back", "review", "return"]
        result = ref.reduce_history("librarian", full, write_budget=32)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(result["original"]["actions"], full)
        reduced = result["reduced"]
        self.assertEqual(reduced["actions"], ["select", "review", "back", "review", "return"])
        self.assertEqual(reduced["observations"][0], reduced["observations"][1])
        self.assertEqual(ref._violation(reduced), result["violation"])
        self.assertLessEqual(result["writes_used"], 32)
        self.assertEqual(ref.reduce_history("librarian", full, write_budget=2)["state"], "blocked")
        self.assertEqual(
            ref.reduce_history("librarian", ref.BASE, write_budget=20)["violation"], None
        )

    def test_reduction_cannot_claim_minimality_after_an_interrupted_replay(self):
        actions = ["select", "review", "back", "review", "return", "retry"]
        original = [ref._observe("librarian", actions, i, "back_fault") for i in range(2)]
        with patch.object(ref, "_observe", side_effect=[*original, sqlite3.OperationalError]):
            result = ref.reduce_history("librarian", actions, write_budget=32)
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(result["reason"], "incomplete_observation")
        self.assertEqual(result["original"]["observations"], original)
        self.assertEqual(result["reduced"]["actions"], actions)
