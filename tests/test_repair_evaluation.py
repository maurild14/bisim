"""The held-out checkout and blinded repair thresholds."""

import itertools
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.repair_evaluation import (
    APP,
    blind,
    load,
    observe,
    plan,
    schedule,
    score,
    smoke,
    validate,
)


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


MODELS = {"codex": "model-a", "claude": "model-b"}


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name) / "study"

    def generate(self, human=False):
        plan(self.directory, MODELS, human)
        self.trials = load(self.directory / "trials.json")
        for row in self.trials:
            row.update(
                final=row["base"],
                accepted=True,
                attempts=3,
                elapsed_s=900,
                human_s=60 if row["condition"] == "bisim" else 120,
                cost_cents=50,
            )

    def write(self, name, content):
        (self.directory / name).write_text(json.dumps(content), encoding="utf-8")

    def complete(self, independent=True, failed=None, missing=False):
        self.write("trials.json", self.trials)
        observations = [observe(order, order) for _ in self.trials]
        if failed is not None:
            observations[failed] = (
                {},
                {"passed": False, "complete": not missing, "critical": not missing},
            )
        with patch("scripts.repair_evaluation.replay", return_value=observations):
            blind(self.directory)
        review = load(self.directory / "review.json")
        self.assertEqual(len(review["cases"]), 24)
        for token, case in review["cases"].items():
            self.assertRegex(token, r"^[a-f0-9]{32}$")
            self.assertEqual(set(case), {"evidence", "valid"})
            self.assertIsNone(case["valid"])
            case["valid"] = True
        review["independent_and_blind"] = independent
        self.write("review.json", review)
        return score(self.directory)

    def test_three_balanced_pairs_per_task_and_provider(self):
        rows = schedule(MODELS)
        self.assertEqual(len(rows), 24)
        for provider, model in MODELS.items():
            by_provider = [r for r in rows if r["provider"] == provider]
            self.assertEqual({r["model"] for r in by_provider}, {model})
            self.assertEqual(len({r["base"] for r in by_provider}), 2)
            first = [row["condition"] for row in by_provider[::2]]
            self.assertEqual(first.count("usual"), 3)
            self.assertTrue(all(x != y for x, y in itertools.pairwise(first)))
            for a, b in zip(by_provider[::2], by_provider[1::2], strict=True):
                self.assertNotEqual(a.pop("condition"), b.pop("condition"))
                self.assertEqual(a, b)

    def test_scope_rejects_a_second_store_file(self):
        self.generate()
        row = self.trials[0]
        row["final"] = APP
        with self.assertRaisesRegex(ValueError, "Unexpected store changes"):
            validate(row, schedule(MODELS)[0])
        row["final"] = "6e4c39e24fb065c7b1c24dd8591fff769536228e"
        validate(row, schedule(MODELS)[0])

    def test_rehearsal_or_unblinded_review_cannot_decide(self):
        self.generate()
        self.assertIsNone(self.complete()["threshold_met"])
        self.directory = self.directory.with_name("other")
        self.generate(human=True)
        self.assertIsNone(self.complete(independent=False)["threshold_met"])

    def test_per_provider_metrics_include_failures_and_unknown_charges(self):
        self.generate(human=True)
        self.trials[1]["cost_cents"] = None
        result = self.complete(failed=0)
        self.assertTrue(result["threshold_met"])
        usual = result["codex"]["usual"]
        self.assertEqual(usual["sample"], 6)
        self.assertEqual(usual["fixes"], 5)
        self.assertEqual(usual["failures"], 1)
        self.assertEqual(usual["false_accepts"], 1)
        self.assertEqual(usual["critical_regressions"], 1)
        self.assertEqual(usual["human_minutes"], 12)
        self.assertEqual(usual["cents_per_valid_fix"], 60)
        bisim = result["codex"]["bisim"]
        self.assertEqual(bisim["human_minutes"], 6)
        self.assertIsNone(bisim["cost_cents"])
        self.assertIsNone(bisim["cents_per_valid_fix"])

    def test_critical_increase_incomplete_evidence_limit_breaches_and_ties_block(self):
        for i, (change, failure, missing) in enumerate(
            [
                ({}, 1, False),
                ({}, 0, True),
                ({"attempts": 4}, None, False),
                ({"elapsed_s": 901}, None, False),
                ({"human_s": 420}, None, False),
            ]
        ):
            with self.subTest(change=change, failure=failure):
                self.directory = self.directory.with_name(str(i))
                self.generate(human=True)
                self.trials[1].update(change)
                report = self.complete(failed=failure, missing=missing)
                self.assertFalse(report["threshold_met"])
                self.assertFalse(report["codex"]["threshold_met"])
                self.assertTrue(report["claude"]["threshold_met"])

    def test_changed_assignments_limits_or_incomplete_trials_stop_before_replay(self):
        self.generate()
        for change in (
            {"model": "other"},
            {"cost_cents": -1},
            {"human_s": False},
            {"accepted": None},
        ):
            self.write("trials.json", [{**self.trials[0], **change}, *self.trials[1:]])
            with self.assertRaises(ValueError):
                blind(self.directory)
        self.write("trials.json", self.trials[:-1])
        with self.assertRaises(ValueError):
            blind(self.directory)
        study = load(self.directory / "plan.json")
        study["limits"]["attempts"] = 4
        self.write("plan.json", study)
        self.write("trials.json", self.trials)
        with self.assertRaisesRegex(ValueError, "Changed study plan"):
            blind(self.directory)

    def test_sealed_operator_records_and_reviewer_evidence(self):
        self.generate(human=True)
        self.complete()
        review = load(self.directory / "review.json")
        first = next(iter(review["cases"].values()))
        first["valid"] = False
        self.write("review.json", review)
        report = score(self.directory)
        self.assertEqual(
            sum(report[p][c]["failures"] for p in MODELS for c in ["usual", "bisim"]), 1
        )
        for change in ({"valid": None}, {"valid": True, "evidence": {}}):
            first.update(change)
            self.write("review.json", review)
            with self.assertRaisesRegex(ValueError, "judgment"):
                score(self.directory)
        self.trials[0]["accepted"] = False
        self.write("trials.json", self.trials)
        with self.assertRaisesRegex(ValueError, "records"):
            score(self.directory)
