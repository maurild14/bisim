"""The external test pack is pinned data, never a source of execution authority."""

import json
import subprocess
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path

from scripts.qualification_pack import PAIRS, generate, revise_policy


class QualificationPackTests(unittest.TestCase):
    def test_policy_reuses_frozen_challenges_but_requires_review(self):
        draft = generate(draft=True)
        draft["trials"]["C2"]["approval"] = "a" * 64
        old = json.loads(json.dumps(draft))
        revised = revise_policy(draft)
        query = revised["trials"]["C2"]
        self.assertIsNone(query["approval"])
        self.assertEqual(revised["trials"]["M1"], old["trials"]["M1"])
        old_operations = old["trials"]["C2"]["plan"]["operations"]
        self.assertEqual(query["plan"]["operations"][1], old_operations[1])
        for current, prior in zip(
            query["plan"]["operations"][0]["cases"], old_operations[0]["cases"]
        ):
            self.assertEqual(current["steps"], prior["steps"])
            self.assertEqual(current["rules"][1]["normalize"], "singleton")
        with self.assertRaises(ValueError):
            revise_policy(revised)

    @unittest.skipUnless(find_spec("pydantic"), "Requires the repo extra")
    def test_drafts_use_runtime_validators_and_cover_every_critical_rule(self):
        from bisim.repo_profile import validate_profile, validate_scope

        # These identities are syntax fixtures. No worker receives them.
        identities = {
            "release": "a" * 64,
            "images": {
                key: {"source": "sha256:" + "b" * 64, "target": "sha256:" + "c" * 64}
                for key in PAIRS
            },
        }
        for singleton in (True, False):
            trials = generate(draft=True, singleton=singleton, identities=identities)["trials"]
            for name, trial in trials.items():
                with self.subTest(trial=name, compatibility=singleton):
                    validate_profile(trial["profile"])
                    validate_scope(trial["plan"], {})
                    self.assertIsNone(trial["approval"])
            queries = trials["C2"]["plan"]["operations"][0]["cases"]
            for case in queries:
                rule = case["rules"][1]
                self.assertEqual(rule["path"], "/body/args/tag")
                self.assertEqual(rule.get("normalize") == "singleton", singleton)
            invalid = trials["M1"]["plan"]
            invalid["operations"][0]["cases"] = [
                case for case in invalid["operations"][0]["cases"] if case["kind"] != "challenge"
            ]
            with self.assertRaises(ValueError):
                validate_scope(invalid, {})

    def test_clean_intake_cli_has_all_frozen_inputs_and_no_approval(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "qualification_pack.py"
        doc = json.loads(subprocess.check_output([sys.executable, "-I", str(script), "--intake"]))
        self.assertEqual(doc["schema"], "qualification/v1")
        trials = doc["trials"]
        self.assertEqual(set(trials), {"C1", "C2", "C3", "M1", "M2"})
        pins = set()
        for item in trials.values():
            self.assertIsNone(item["approval"])
            self.assertIsNone(item["profile"])
            self.assertIsNone(item["plan"])
            for side in ("source", "target"):
                if side in item["open"]:
                    self.assertTrue(item["open"][side].startswith("https://github.com/"))
                    pins.add(item["open"][side + "_ref"])
        self.assertEqual(len(pins), 6)
        self.assertEqual(trials["C3"]["open"]["source_ref"], trials["M2"]["open"]["source_ref"])
        self.assertNotIn("target", trials["M1"]["open"])

    def test_unapproved_drafts_have_separate_controls_and_holdouts(self):
        trials = generate(draft=True)["trials"]
        for trial in trials.values():
            self.assertIsNone(trial["approval"])
            self.assertIsNone(trial["profile"]["release"])
            for side in ("source", "target"):
                self.assertIsNone(trial["profile"][side]["image"])
            for op in trial["plan"]["operations"]:
                self.assertEqual(
                    {c["kind"] for c in op["cases"]}, {"control", "counterexample", "challenge"}
                )
        inputs = trials["M1"]["plan"]["operations"][0]["cases"]
        self.assertGreaterEqual(len({json.dumps(c["steps"][0]["source"]) for c in inputs}), 30)
        self.assertGreaterEqual(sum(c["kind"] == "challenge" for c in inputs), 10)
        self.assertTrue(all(c["rules"] for c in inputs))
        self.assertNotEqual(generate(draft=True)["trials"]["M1"]["plan"], trials["M1"]["plan"])

    def test_refuse_unreviewed_identity_and_invalid_manifest(self):
        with self.assertRaises(ValueError):
            generate(draft=True, identities={"release": "unknown"})
        with self.assertRaises(ValueError):
            generate(manifest={"schema": "qualification-inputs/v1", "repositories": []})
