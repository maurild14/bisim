"""Step synchronization and disclosure limits across the observer boundary."""

import json
import unittest

from bisim.comparison import compare, valid_trace


def trace():
    steps = ("select_customer", "review_initial", "back", "review", "save", "confirm")
    result = [
        {"step": name, "elapsed_ms": i * 200, "total": 9000, "network": None}
        for i, name in enumerate(steps)
    ]
    result[4]["network"] = {"method": "POST", "operation": "create_order", "status": 201}
    return result


def checkout(events):
    order = {"amount": 9000, "currency": "USD", "sku": "SKU-01", "quantity": 1}
    return {"orders": [order], "review": 9000, "confirmation": 9000, "trace": events}


def evaluate(candidate):
    return compare("wholesale", checkout(trace()), checkout(trace()), candidate)


class TraceTests(unittest.TestCase):
    def test_timing_is_diagnostic_and_snapshots_are_immutable(self):
        events = trace()
        events[5]["elapsed_ms"] = 3000
        result = evaluate(checkout(events))
        self.assertEqual(result["verdict"], "pass")
        events[4]["network"]["status"] = 500
        saved = result["evidence"]["candidate"]["trace"]
        self.assertEqual(saved[4]["network"]["status"], 201)
        self.assertEqual(saved[5]["elapsed_ms"], 3000)

    def test_partial_trace_retains_completed_observations_without_certifying_a_run(self):
        short = trace()[:4]
        result = evaluate(dict(checkout(short), issue="ambiguous", confirmation=None, orders=None))
        self.assertEqual(result["evidence"]["candidate"]["trace"], short)
        self.assertEqual(result["reason"], "ambiguous")
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual(evaluate(checkout(short))["verdict"], "inconclusive")

    def test_malformed_trace_fails_closed_on_every_side(self):
        invalid = [
            {"step": "private-marker"},
            {"url": "private-marker"},
            {"elapsed_ms": 0},
            {"elapsed_ms": 1200000},
            {"elapsed_ms": 1.5},
            {"total": True},
            {"total": "private-marker"},
            {"network": []},
            *[
                {"network": {**trace()[4]["network"], **mutation}}
                for mutation in [
                    {"status": True},
                    {"status": 99},
                    {"status": 600},
                    {"method": "GET"},
                    {"operation": "private-marker"},
                    {"body": "private-marker"},
                ]
            ],
        ]
        for mutation in invalid:
            for side in range(3):
                with self.subTest(side=side, mutation=mutation):
                    inputs = [checkout(trace()) for _ in range(3)]
                    inputs[side]["trace"][4].update(mutation)
                    result = compare("wholesale", *inputs)
                    self.assertEqual(result["verdict"], "inconclusive")
                    self.assertEqual(result["reason"], "invalid_evidence")
                    self.assertNotIn("private-marker", json.dumps(result))

    def test_no_out_of_order_steps_or_unbounded_shapes(self):
        switched = trace()
        switched[1], switched[2] = switched[2], switched[1]
        injected = trace()
        injected[5]["network"] = injected[4]["network"]
        for bad in (False, None, {}, [None], [[]], switched, injected, trace() * 2):
            self.assertFalse(valid_trace(bad))

    def test_trace_must_agree_with_reported_business_observations(self):
        for index in (3, 4, 5):
            events = trace()
            events[index]["total"] = 1111
            self.assertEqual(evaluate(checkout(events))["reason"], "invalid_evidence")
