"""A8 on the Field Paper checkout with a Python server and a read-only SQLite observer."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from bisim.coordinator import execute
from bisim.disclosure import public_report
from bisim.project import DEFAULT_STORE, FLASK_STORE, make_plan, resolve
from bisim.registry import Registry
from bisim.sandbox import Sandbox
from bisim.source import ConfigurationError, freeze, snapshot

ROOT = Path(__file__).resolve().parents[1]
PAGES = "4968138589ce6ce2147d1168fc5ed8fe22587bc8"
FLASK = "224eceb14938c771fc6211fdb8694308646f6615"


class FlaskSourceTests(unittest.TestCase):
    def test_committed_and_local_sources_use_the_same_bounded_layout(self):
        source = snapshot(ROOT, FLASK, FLASK_STORE)
        self.assertEqual(source.router, "flask")
        self.assertEqual(source.save_action, "Place order")
        self.assertEqual(set(source.files()), {"checkout.py", "templates/checkout.html"})
        self.assertEqual(source.descriptor(True)["reader"], "sqlite")
        self.assertIsNone(source.descriptor(False)["reader"])
        self.assertIn("python3 -I -B", source.descriptor(True)["lifecycle"]["start"])
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            folder = root / FLASK_STORE
            for name, data in source.files().items():
                path = folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            local = snapshot(root, "HEAD", FLASK_STORE, worktree=True)
            self.assertEqual(local.digest, source.digest)
            self.assertEqual(local.revision, "worktree:" + source.digest)
            (folder / "checkout.py").write_bytes(b"changed")
            self.assertNotEqual(
                snapshot(root, "HEAD", FLASK_STORE, worktree=True).digest, source.digest
            )
            (folder / "sitecustomize.py").write_bytes(b"unexpected")
            with self.assertRaises(ConfigurationError):
                snapshot(root, "HEAD", FLASK_STORE, worktree=True)

    def test_no_mixed_or_partial_layout(self):
        files = {"checkout.py": b"", "templates/checkout.html": b""}
        with self.assertRaises(ConfigurationError):
            freeze({**files, "lib/orders.js": b""})
        with self.assertRaises(ConfigurationError):
            freeze({"checkout.py": b""})


@unittest.skipUnless(os.getenv("BISIM_E2E") == "1", "requires isolated Chromium runtime")
class CrossLanguageCheckoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runner = Sandbox()
        cls.runtime = cls.runner.diagnose()
        cls.stores = resolve(
            ROOT,
            {
                "folder": DEFAULT_STORE,
                "candidate_folder": FLASK_STORE,
                "reference": PAGES,
                "candidate": FLASK,
            },
        )

    def run_checkout(self, *, flows=("wholesale",), missing=(), edit=None, code=0):
        stores = dict(self.stores)
        if edit:
            files = stores["candidate"].files()
            before, after = edit
            self.assertEqual(files["checkout.py"].count(before), 1)
            files["checkout.py"] = files["checkout.py"].replace(before, after)
            stores["candidate"] = freeze(files)
        plan = make_plan(
            stores,
            DEFAULT_STORE,
            "compare",
            flows,
            missing,
            self.runtime,
            candidate_folder=FLASK_STORE,
        )
        with TemporaryDirectory() as temp:
            registry = Registry(Path(temp))
            row, _ = registry.register(plan)
            report = public_report(execute(registry, row["id"], stores, self.runner))
        self.assertEqual(report["exit_code"], code, report["result"]["reason"])
        return report["result"]

    def test_correct_wholesale_and_retail(self):
        result = self.run_checkout(flows=("wholesale", "retail"))
        self.assertEqual(result["verdict"], "pass")
        self.assertTrue(result["coverage"]["complete"])
        self.assertEqual(len(result["cases"]), 2)
        for case, amount in zip(result["cases"], (9000, 10000)):
            for evidence in case["evidence"].values():
                self.assertEqual(evidence["review"], amount)
                self.assertEqual(evidence["confirmation"], amount)
                self.assertEqual(evidence["trace"][4]["network"]["status"], 201)
                self.assertEqual(
                    evidence["orders"],
                    [{"amount": amount, "currency": "USD", "sku": "SKU-01", "quantity": 1}],
                )

    def test_faults_are_visible_only_in_persistence(self):
        insert = b"        db.execute(INSERT, (amount, CURRENCY, SKU, QUANTITY))"
        for edit, field, expected, actual, saved in (
            (
                (b'amount = quote(tier)["total"]', b"amount = SUBTOTAL"),
                "amount",
                9000,
                10000,
                [10000],
            ),
            ((insert, insert + b"\n" + insert), "count", 1, 2, [9000, 9000]),
        ):
            with self.subTest(field=field):
                result = self.run_checkout(edit=edit, code=1)
                self.assertEqual(result["verdict"], "regression")
                self.assertEqual(
                    result["first_difference"],
                    {"step": "Save", "field": field, "expected": expected, "actual": actual},
                )
                case = result["cases"][0]
                self.assertTrue(case["screenshots_match"])
                candidate = case["evidence"]["candidate"]
                self.assertEqual(candidate["confirmation"], 9000)
                self.assertEqual([row["amount"] for row in candidate["orders"]], saved)

    def test_missing_reader_never_passes(self):
        for side in ("reference", "candidate"):
            with self.subTest(side=side):
                result = self.run_checkout(missing=[side], code=2)
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertEqual(result["reason"], "missing_reader")
                self.assertFalse(result["coverage"]["complete"])
                evidence = result["cases"][0]["evidence"]
                self.assertIsNone(evidence[side]["orders"])
                if side == "reference":
                    self.assertIsNone(evidence["candidate"])
                else:
                    self.assertEqual(evidence["candidate"]["confirmation"], 9000)
