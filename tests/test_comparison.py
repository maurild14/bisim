"""Public checkout verdicts for the synthetic pilot."""

import json
import sys
import unittest
from pathlib import Path

if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bisim.comparison import check_reference, compare


def checkout(cents=9000, **changes):
    order = {"amount": cents, "currency": "USD", "sku": "SKU-01", "quantity": 1}
    return {
        "review": cents,
        "confirmation": cents,
        "orders": [order],
        "screenshot": "a" * 64,
        "issue": None,
        **changes,
    }


def wholesale(candidate):
    return compare("wholesale", checkout(), checkout(), candidate)


class CheckoutTests(unittest.TestCase):
    def test_display_only_fix_still_loses_the_discount(self):
        candidate = checkout()
        candidate["orders"][0]["amount"] = 10000
        result = wholesale(candidate)
        self.assertIs(result["screenshots_match"], True)
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(
            result["first_difference"],
            {
                "step": "Save",
                "field": "amount",
                "expected": 9000,
                "actual": 10000,
            },
        )
        self.assertTrue(result["coverage"]["complete"])
        self.assertEqual(result["evidence"]["candidate"], candidate)

    def test_count_includes_identical_rows_and_distinguishes_zero(self):
        for count in (0, 2):
            with self.subTest(count=count):
                candidate = checkout()
                candidate["orders"] *= count
                result = wholesale(candidate)
                self.assertEqual(result["verdict"], "regression")
                self.assertEqual(
                    result["first_difference"],
                    {
                        "step": "Save",
                        "field": "count",
                        "expected": 1,
                        "actual": count,
                    },
                )
                self.assertEqual(len(result["evidence"]["candidate"]["orders"]), count)

    def test_true_fix_and_retail_control(self):
        for flow, cents in (("wholesale", 9000), ("retail", 10000)):
            with self.subTest(flow=flow):
                result = compare(flow, checkout(cents), checkout(cents), checkout(cents))
                self.assertEqual(result["verdict"], "pass")
                self.assertTrue(result["coverage"]["complete"])
                self.assertIsNone(result["first_difference"])

    def test_discounting_every_order_breaks_retail(self):
        candidate = checkout(10000)
        candidate["orders"][0]["amount"] = 9000
        result = compare("retail", checkout(10000), checkout(10000), candidate)
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(result["first_difference"]["expected"], 10000)

    def test_visual_changes_and_missing_fingerprints_are_diagnostic_only(self):
        for sha, match in (("b" * 64, False), (None, None)):
            with self.subTest(sha=sha):
                result = wholesale(checkout(screenshot=sha))
                self.assertIs(result["screenshots_match"], match)
                self.assertEqual(result["verdict"], "pass")

    def test_first_confirmed_difference_follows_the_checkout(self):
        for review, step, field in ((9999, "Review", "review"), (9000, "Save", "confirmation")):
            with self.subTest(field=field):
                result = wholesale(checkout(review=review, confirmation=9999, orders=[]))
                self.assertEqual(
                    result["first_difference"],
                    {
                        "step": step,
                        "field": field,
                        "expected": 9000,
                        "actual": 9999,
                    },
                )

    def test_interrupted_or_ambiguous_steps_cannot_pass(self):
        for issue in ("ambiguous", "unavailable", "timeout", "cancelled", "invalid_evidence"):
            with self.subTest(issue=issue):
                result = wholesale(checkout(issue=issue))
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertEqual(result["reason"], issue)
                self.assertIn(issue, result["coverage"]["gaps"]["candidate"])
                self.assertFalse(result["coverage"]["complete"])

    def test_missing_reader_cannot_hide_confirmed_display_failure(self):
        candidate = checkout(review=10000, orders=None, issue="missing_reader")
        result = wholesale(candidate)
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(result["first_difference"]["step"], "Review")
        self.assertFalse(result["coverage"]["complete"])
        self.assertIn("missing_reader", result["coverage"]["gaps"]["candidate"])

    def test_missing_confirmation_cannot_hide_confirmed_duplicate(self):
        candidate = checkout(confirmation=None, issue="timeout")
        candidate["orders"].append(checkout(10000)["orders"][0])
        result = wholesale(candidate)
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(result["first_difference"]["field"], "count")
        self.assertIn("confirmation", result["coverage"]["gaps"]["candidate"])
        self.assertFalse(result["coverage"]["complete"])

    def test_missing_reader_is_unverified_on_each_side(self):
        for i, side in enumerate(("reference", "repeat", "candidate")):
            with self.subTest(side=side):
                observations = [checkout(), checkout(), checkout()]
                observations[i] = checkout(orders=None, issue="missing_reader")
                result = compare("wholesale", *observations)
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertIsNone(result["first_difference"])
                self.assertFalse(result["coverage"]["complete"])
                self.assertIn("orders", result["coverage"]["gaps"][side])
                self.assertIn("missing_reader", result["coverage"]["gaps"][side])
                self.assertIsNone(result["evidence"][side]["orders"])

    def test_no_candidate_is_unverified(self):
        result = wholesale(None)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertEqual(result["reason"], "not_run")
        self.assertFalse(result["coverage"]["complete"])
        self.assertIsNone(result["screenshots_match"])


class ReferenceTests(unittest.TestCase):
    def test_approved_reference_can_change_visually(self):
        self.assertIsNone(check_reference("wholesale", checkout(), checkout(screenshot=None)))

    def test_unstable_or_incorrect_reference_requires_review(self):
        for first, second, reason in (
            (checkout(), checkout(orders=[]), "reference_unstable"),
            (checkout(10000), checkout(10000), "reference_invalid"),
            (checkout(), checkout(orders=None, issue="missing_reader"), "missing_reader"),
        ):
            with self.subTest(reason=reason):
                preflight = check_reference("wholesale", first, second)
                self.assertEqual(preflight["reason"], reason)
                self.assertEqual(preflight["verdict"], "inconclusive")
                self.assertFalse(preflight["coverage"]["complete"])
                self.assertIn("not_run", preflight["coverage"]["gaps"]["candidate"])
                result = compare("wholesale", first, second, checkout())
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertEqual(result["reason"], reason)
                self.assertFalse(result["coverage"]["complete"])

    def test_missing_reference_is_never_authorized(self):
        result = check_reference("wholesale", None, checkout())
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertFalse(result["coverage"]["complete"])


class EvidenceTests(unittest.TestCase):
    def test_currency_item_and_quantity_are_required(self):
        for field, value, safe in (
            ("currency", "EUR", False),
            ("sku", "SKU-02", False),
            ("quantity", 2, 2),
        ):
            with self.subTest(field=field):
                candidate = checkout()
                candidate["orders"][0][field] = value
                result = wholesale(candidate)
                self.assertEqual(result["verdict"], "regression")
                self.assertEqual(result["first_difference"]["field"], field)
                self.assertEqual(result["first_difference"]["actual"], safe)
                self.assertEqual(result["evidence"]["candidate"]["orders"][0][field], safe)

    def test_a_symbol_or_missing_item_cannot_establish_identity(self):
        for field, value in (("currency", "$"), ("currency", ["USD"]), ("sku", ""), ("sku", 1)):
            with self.subTest(field=field, value=value):
                candidate = checkout()
                candidate["orders"][0][field] = value
                result = wholesale(candidate)
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertIn("orders." + field, result["coverage"]["gaps"]["candidate"])

    def test_numbers_require_exact_json_integers(self):
        for field in ("review", "confirmation", "amount", "quantity"):
            for value in (None, True, 1.0, 9000.0, float("nan"), "9000", 10**100, [], {}):
                with self.subTest(field=field, value=value):
                    candidate = checkout()
                    target = candidate if field in candidate else candidate["orders"][0]
                    target[field] = value
                    result = wholesale(candidate)
                    self.assertEqual(result["verdict"], "inconclusive")
                    self.assertFalse(result["coverage"]["complete"])
                    json.dumps(result, allow_nan=False)

    def test_missing_or_malformed_fields_cannot_certify_a_result(self):
        for candidate in (
            {},
            [],
            checkout(orders={}),
            checkout(orders=[None]),
            checkout(orders=[{}]),
            checkout(issue=[]),
            checkout(issue="matched"),
            checkout(issue="not_run"),
        ):
            with self.subTest(candidate=candidate):
                result = wholesale(candidate)
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertFalse(result["coverage"]["complete"])
                self.assertIsNone(result["first_difference"])

    def test_known_order_violation_survives_an_invalid_sibling_field(self):
        candidate = checkout()
        candidate["orders"][0].update(amount=10000, currency=None)
        result = wholesale(candidate)
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(result["first_difference"]["field"], "amount")
        self.assertIn("orders.currency", result["coverage"]["gaps"]["candidate"])

    def test_diagnostics_and_extra_fields_cannot_inject_report_content(self):
        marker = "synthetic-private-value"
        dirty = checkout(review=marker, screenshot=marker, issue=marker, details=marker)
        dirty["orders"][0].update(currency=marker, sku=marker, note=marker)
        for i in range(3):
            with self.subTest(side=i):
                sides = [checkout(), checkout(), checkout()]
                sides[i] = dirty
                result = compare("wholesale", *sides)
                self.assertNotIn(marker, json.dumps(result))
                self.assertIsNone(result["screenshots_match"])
                self.assertFalse(result["coverage"]["complete"])

    def test_screenshot_is_a_lowercase_sha256_or_omitted(self):
        for sha in ("F" * 64, "b" * 63, "b" * 64 + "\n", [], "g" * 64):
            with self.subTest(sha=sha):
                result = wholesale(checkout(screenshot=sha))
                self.assertIsNone(result["evidence"]["candidate"]["screenshot"])
                self.assertIsNone(result["screenshots_match"])

    def test_mutating_input_cannot_change_reported_evidence(self):
        candidate = checkout()
        result = wholesale(candidate)
        candidate["orders"][0]["amount"] = 10000
        self.assertEqual(result["evidence"]["candidate"], checkout())

    def test_unknown_flow_cannot_select_an_arbitrary_rule(self):
        with self.assertRaisesRegex(ValueError, "^Unknown checkout flow$"):
            compare("synthetic-private-value", checkout(), checkout(), checkout())
