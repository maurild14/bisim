"""A gate can accept only the two complete cases produced under its own policy."""

import json
import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

from scripts import advisory as gate

BASE = "4968138589ce6ce2147d1168fc5ed8fe22587bc8"
FIX = "994423313e840a6bf1331ee2197fb993ae1cd762"
LOST = "1c9ef4974a7130da15570a503ce5e9c1de97f43a"
TREE = "b3babbced6da2584594f422380c9a479f5a00c2b"
IMAGE = "sha256:" + "1" * 64
RUN = gate.Review("pilot/checkout", "e" * 40, BASE, FIX, 15, 1)


class Store:
    def diagnose(self):
        return {"image": IMAGE, "network": "loopback", "privileged": False, "reader": "sqlite"}

    def observe(self, source, flow, *, reader):
        price = 9000 if flow == "wholesale" else 10000
        stored = 10000 if source.revision == LOST else price
        return {
            "confirmation": price,
            "review": price,
            "orders": [{"amount": stored, "quantity": 1, "currency": "USD", "sku": "SKU-01"}]
            if reader
            else None,
        }


def verify(review=RUN, runner=None):
    approval = gate.approve(review, gate.store_tree(review.candidate))
    return gate.verify(approval, runner or Store(), IMAGE)


class GateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.approved = gate.approve(RUN, TREE)
        cls.proof = verify()

    def judge(self, proof, job="success"):
        return gate.judge(self.approved, IMAGE, job, json.dumps(proof))

    def test_complete_pass_and_private_values_omitted(self):
        self.assertEqual(self.judge(self.proof)["verdict"], "pass")
        self.assertNotIn("folder", json.dumps(self.proof))
        self.assertNotIn("trace", json.dumps(self.proof))
        self.assertNotIn("screenshot", json.dumps(self.proof))

    def test_target_policy_refuses_unreviewed_code_and_wrong_origin(self):
        for tree in ("1" * 40, "", TREE.upper()):
            with self.assertRaises(ValueError):
                gate.approve(RUN, tree)
        with self.assertRaises(ValueError):
            gate.approve(replace(RUN, reference=LOST), TREE)
        with self.assertRaises(ValueError):
            gate.verify(self.approved, Store(), "sha256:" + "c" * 64)

    def test_regression_cannot_become_a_pass_by_relabelling_the_result(self):
        request = replace(RUN, candidate=LOST)
        proof = verify(request)
        approved = gate.approve(request, gate.store_tree(LOST))
        verdict = gate.judge(approved, IMAGE, "success", json.dumps(proof))
        self.assertEqual(verdict["verdict"], "regression")
        self.assertEqual(verdict["cases"][0]["first_difference"]["actual"], 10000)
        proof["verdict"] = "pass"
        with self.assertRaises(ValueError):
            gate.judge(approved, IMAGE, "success", json.dumps(proof))

    def test_cancel_skip_fail_and_missing_results_cannot_pass(self):
        for job in ("failure", "cancelled", "skipped", ""):
            with self.assertRaises(ValueError):
                self.judge(self.proof, job)
        for proof in ("", "null", "{}", "x" * 20000):
            with self.assertRaises(ValueError):
                gate.judge(self.approved, IMAGE, "success", proof)

    def test_run_bindings_cannot_transfer_and_rollback_requires_fresh_evidence(self):
        for key in self.proof["manifest"]:
            proof = deepcopy(self.proof)
            proof["manifest"][key] = "foreign"
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.judge(proof)
        rollback = replace(RUN, trusted="f" * 40, run=16)
        approved = gate.approve(rollback, TREE)
        with self.assertRaises(ValueError):
            gate.judge(approved, IMAGE, "success", json.dumps(self.proof))
        self.assertEqual(
            gate.judge(approved, IMAGE, "success", json.dumps(verify(rollback)))["verdict"], "pass"
        )

    def test_incomplete_or_untrusted_evidence_does_not_pass(self):
        for change in (
            lambda p: p["cases"].pop(),
            lambda p: p["cases"].reverse(),
            lambda p: p["cases"][0]["evidence"].update(candidate=None),
            lambda p: p["cases"][0]["evidence"]["candidate"].update(orders=None),
            lambda p: p["cases"][0]["evidence"]["candidate"].update(trace=["private-marker"]),
            lambda p: p["cases"][0]["evidence"]["candidate"]["orders"][0].update(quantity=True),
            lambda p: p.update(complete=False),
        ):
            proof = deepcopy(self.proof)
            change(proof)
            with self.assertRaises(ValueError):
                self.judge(proof)

    def test_mandatory_reader_gap_stays_inconclusive(self):
        with patch.object(Store, "observe", return_value={"issue": "missing_reader"}):
            proof = verify()
        self.assertEqual(self.judge(proof)["verdict"], "inconclusive")
