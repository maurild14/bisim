"""The C1/C2 recipes are ordinary public CLI inputs with real negative controls."""

import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import prepare_pairs, qualify_pairs
from scripts.qualification_pack import echo, filters


class PairTests(unittest.TestCase):
    def test_changed_lock_never_enters_networked_stage(self):
        with TemporaryDirectory() as root, patch.object(prepare_pairs, "build_image") as build:
            folder = Path(root)
            (folder / "requirements.txt").write_text("unreviewed-input")
            with self.assertRaisesRegex(ValueError, "lock changed"):
                prepare_pairs.prepare("httpbin", folder)
            build.assert_not_called()

    def test_input_pin_before_toolchain_or_mutation(self):
        with TemporaryDirectory() as root, patch.object(prepare_pairs, "prepare") as provision:
            folder = Path(root).resolve()
            (folder / "go.mod").write_text("module synthetic\n")
            with self.assertRaisesRegex(ValueError, "materialization"):
                prepare_pairs.assemble("gojq", folder, folder, fault=True)
            provision.assert_not_called()
            self.assertEqual(len(list(folder.iterdir())), 1)

    def test_immutable_receipts(self):
        with TemporaryDirectory() as root:
            file = Path(root) / "receipt.json"
            qualify_pairs.record(file, ["original"])
            with self.assertRaises(FileExistsError):
                qualify_pairs.record(file, ["another"])
            self.assertEqual(file.read_text(), '["original"]')

    @unittest.skipUnless(find_spec("pydantic"), "Requires repository extra")
    def test_scope_roundtrip_and_policy_changes(self):
        from bisim.repo_profile import validate_scope

        for pair, probes in (("C1", filters()), ("C2", echo(False))):
            cases = {}
            for mode in ("strict", "compatible", "fault", "swapped"):
                doc = qualify_pairs.group(pair, probes, mode)
                cases[mode] = validate_scope(doc, {})["operations"][0]["cases"]
                self.assertEqual(len(cases[mode]), 4 if pair == "C1" and mode == "fault" else 3)
            self.assertEqual(cases["compatible"], cases["fault"][:3])
            if pair == "C2":
                for prior, revised in zip(cases["strict"], cases["compatible"]):
                    self.assertEqual(prior["steps"], revised["steps"])
                    changed = [
                        (a["path"], b["normalize"])
                        for a, b in zip(prior["rules"], revised["rules"])
                        if a != b
                    ]
                    self.assertEqual(changed, [("/body/args/tag", "singleton")])
            else:
                self.assertEqual(cases["compatible"], cases["swapped"])
                for row in cases["strict"]:
                    self.assertEqual(
                        {s["source"]["channel"] for s in row["steps"]}, {"cli", "file"}
                    )

    def test_reject_unrelated_regression_and_incomplete_result(self):
        result = {
            "coverage": {"complete": True},
            "verdict": "regression",
            "checks": [{"matched": False}],
            "violations": [{"path": "/body/args/tag", "expected": "blue", "observed": ["blue"]}],
        }
        qualify_pairs.validate_outcome("C2", "strict", result)
        for mode in ("fault", "compatible", "swapped"):
            with self.assertRaises(ValueError):
                qualify_pairs.validate_outcome("C2", mode, result)
        result["coverage"]["complete"] = False
        with self.assertRaises(ValueError):
            qualify_pairs.validate_outcome("C2", "strict", result)

    def test_frozen_input_revision_used_for_acquisition(self):
        with TemporaryDirectory() as root, patch.object(prepare_pairs, "snapshot") as call:
            call.return_value = {"revision": "wrong"}
            with self.assertRaisesRegex(ValueError, "revision"):
                prepare_pairs.acquire("go-httpbin", Path(root))
            self.assertTrue(call.call_args.kwargs["fetch"])
            self.assertEqual(len(call.call_args.kwargs["ref"]), 40)

    def test_sorted_key_discrepancy_does_not_hide_invalid_json_regression(self):
        violations = [
            {
                "case": "c1." + kind,
                "step": "action2",
                "path": "/exit",
                "expected": 0,
                "observed": 2,
            }
            for kind in ("control", "challenge", "counterexample")
        ]
        result = {
            "coverage": {"complete": True},
            "checks": [{"matched": False} for _ in violations],
            "verdict": "regression",
            "violations": violations,
        }
        qualify_pairs.validate_outcome("C1", "strict", result)
        violations.append({**violations[0], "step": "action4", "expected": 5})
        with self.assertRaises(ValueError):
            qualify_pairs.validate_outcome("C1", "strict", result)
