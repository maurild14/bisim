"""Closed controls for the independent target and imported application generation."""

import os
import secrets
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from test_repo_evaluate import rule, trial

from bisim import repo_database as database
from bisim import repo_evaluate, repo_transfer
from bisim.repo_profile import validate_profile
from bisim.repo_store import Denied
from scripts import qualify_service, qualify_state


class Combined(unittest.TestCase):
    def setUp(self):
        self.plan, self.record = trial([rule("value", 7)], {"run": {"response": {"value": 7}}})
        self.step = self.plan["operations"][0]["cases"][0]["steps"][0]
        self.step["changes"] = ["entries.UPDATE"]
        sides = self.record["sample"]
        sides["T"]["journal"] = {"steps": [[], [[1, "entries", "UPDATE"]]]}
        sides["M"] = deepcopy(sides["T"])
        sides["M"].update(generation="loaded", reset="clean")

    def report(self):
        return repo_evaluate.evaluate(self.plan, self.record, combined=True)

    def test_imported_only_and_duplicate_event(self):
        self.assertEqual(self.report()["verdict"], "pass")
        imported = self.record["sample"]["M"]
        imported["journal"]["steps"][1].append([2, "entries", "UPDATE"])
        finding = self.report()["first_difference"]
        self.assertEqual(finding["side"], "M")
        self.assertEqual(finding["rule"], "change_history")
        imported["journal"]["steps"][1].pop()
        imported["facts"]["run"]["response"]["value"] = 8
        self.assertEqual(self.report()["first_difference"]["side"], "M")
        del self.record["sample"]["M"]
        self.assertEqual(self.report()["verdict"], "inconclusive")

    def test_absent_journal_or_contract_cannot_pass(self):
        self.step.pop("changes")
        self.assertEqual(self.report()["verdict"], "inconclusive")
        self.step["changes"] = ["entries.UPDATE"]
        self.record["sample"]["M"]["journal"] = None
        self.assertEqual(self.report()["verdict"], "inconclusive")

    def readers(self):
        profile, _ = qualify_service.exercise("sha256:" + "a" * 64, "sha256:" + "b" * 64, "c" * 64)
        return validate_profile(profile)["target"]["readers"]

    def test_table_projection_cannot_claim_missing_coverage(self):
        plan = qualify_service.mapping()
        database.check_readers(self.readers(), plan)
        with self.assertRaisesRegex(Denied, "unobserved_table"):
            database.check_readers(self.readers()[:1], plan)
        with (
            self.assertRaisesRegex(Denied, "approved_transfer_required"),
            database.generation(secrets.token_hex(16), "T", self.readers(), None),
        ):
            self.fail("unreviewed data")

    @unittest.skipUnless(
        os.environ.get("BISIM_TRANSFER_E2E") == "1", "requires PostgreSQL 17 and Docker"
    )
    def test_verified_clone_and_independent_ordered_reader(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory).resolve() / "seed.db"
            qualify_state.write_seed(path)
            plan = qualify_service.mapping()
            with repo_transfer._source(path, plan) as (_, rows, proof):
                material = {"plan": plan, "rows": rows, "proof": proof}
            for side in ("T", "M"):
                with database.generation(secrets.token_hex(16), side, self.readers(), material) as (
                    _,
                    cut,
                ):
                    before = cut.read()
                    self.assertEqual(before["bookmarks"], [qualify_state.PROTECTED])
                    cut.db.reopen()
                    cut.db.execute("UPDATE bookmarks SET is_archived=true WHERE owner_id=2")
                    cut.db.execute("UPDATE bookmarks SET is_archived=false WHERE owner_id=2")
                    cut.db.commit()
                    self.assertEqual(before, cut.read())
                    self.assertEqual(database.journal(cut)["count"], 2)
            material["rows"][0][0]["title"] = "changed"
            with (
                self.assertRaisesRegex(Denied, "transfer_drift"),
                database.generation(secrets.token_hex(16), "M", self.readers(), material),
            ):
                self.fail("drift")
