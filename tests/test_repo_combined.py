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
from bisim.repo_profile import validate_profile, validate_scope
from bisim.repo_store import Denied
from scripts import qualify_service, qualify_state


class Combined(unittest.TestCase):
    def setUp(self):
        self.before = [[1, 2, 1], [2, 2, 8]]
        self.after = [[1, 2, 7], [2, 2, 8]]
        self.plan, self.record = trial(
            [
                rule("value", 7),
                rule("initial", self.before, at="before", path="/items"),
                rule("stored", self.after, at="commit", path="/items"),
            ],
            {
                "run": {
                    "response": {"value": 7},
                    "before": {"items": self.before},
                    "commit": {"items": self.after},
                }
            },
        )
        reader = {
            "id": "items",
            "table": "entries",
            "kind": "postgres",
            "columns": ["owner", "id", "value"],
            "order": ["owner", "id"],
            "identity": ["owner", "id"],
        }
        self.profile = {
            "source": {"readers": [dict(reader, kind="sqlite")]},
            "target": {"readers": [reader]},
        }
        self.step = self.plan["operations"][0]["cases"][0]["steps"][0]
        self.step["changes"] = ["entries.UPDATE"]
        sides = self.record["sample"]
        sides["T"]["journal"] = {
            "steps": [[], [[1, "entries", "UPDATE", self.before[0], self.after[0]]]]
        }
        sides["M"] = deepcopy(sides["T"])
        sides["M"].update(generation="loaded", reset="clean")

    def report(self):
        return repo_evaluate.evaluate(self.plan, self.record, combined=True, profile=self.profile)

    def test_response_and_action_do_not_cover_rows(self):
        # A11. The owner and neighboring row are part of the claim.
        row = self.record["sample"]["M"]["facts"]["run"]
        row["commit"]["items"][1][2] = 99
        self.assertEqual(self.report()["first_difference"]["location"], "/items/1/2")
        row["before"]["items"][1][2] = 99
        self.assertEqual(self.report()["verdict"], "inconclusive")
        self.plan["operations"][0]["cases"][0]["rules"] = [rule("value", 7)]
        self.assertEqual(self.report()["verdict"], "inconclusive")

    def test_journal_depends_on_its_cut_not_the_other_response(self):
        # A12. An invalid starting state withholds a duplicate on that side only.
        sides = self.record["sample"]
        sides["M"]["journal"]["steps"][1].append([2, "entries", "UPDATE"])
        sides["M"]["facts"]["run"]["before"]["items"][1][2] = 99
        self.assertEqual(self.report()["verdict"], "inconclusive")
        sides["M"]["facts"]["run"]["before"]["items"] = self.before
        del sides["T"]["facts"]["run"]["response"]
        result = self.report()
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(result["first_difference"]["side"], "M")
        self.assertFalse(result["coverage"]["complete"])
        del sides["T"]["facts"]["run"]["before"]
        self.assertEqual(self.report()["verdict"], "regression")

    def test_journal_checks_identity_and_old_and_new_values(self):
        change = self.record["sample"]["M"]["journal"]["steps"][1][0]
        change[3][0] = 2
        self.assertEqual(self.report()["verdict"], "regression")
        del change[3:]
        self.assertEqual(self.report()["verdict"], "inconclusive")

    def test_interrupted_journal_retains_completed_duplicate(self):
        case = self.plan["operations"][0]["cases"][0]
        case["steps"].append({"id": "later", "changes": []})
        case["rules"].append(rule("final", self.after, at="commit", path="/items", step="later"))
        self.record["sample"]["M"]["journal"]["steps"][1].append([2, "entries", "UPDATE"])
        result = self.report()
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(result["first_difference"]["rule"], "change_history")
        self.assertFalse(result["coverage"]["complete"])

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
        profile, scope = qualify_service.exercise(
            "sha256:" + "a" * 64, "sha256:" + "b" * 64, "c" * 64
        )
        validate_scope(scope, {"profile": validate_profile(profile)})
        database.check_readers(self.readers(), plan)
        incomplete = self.readers()
        incomplete[1]["columns"].remove("tag_name")
        with self.assertRaisesRegex(Denied, "invalid_projection"):
            database.check_readers(incomplete, plan)
        with self.assertRaisesRegex(Denied, "unobserved_table"):
            database.check_readers(self.readers()[:1], plan)
        with (
            self.assertRaisesRegex(Denied, "approved_transfer_required"),
            database.generation(secrets.token_hex(16), "T", self.readers(), None),
        ):
            self.fail("unreviewed data")

    def test_only_bounded_schema_statements_enter_psql(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            schema = root / "schema.sql"
            plan = qualify_service.mapping()
            reviewed = repo_transfer.application_schema(plan)
            schema.write_text(reviewed)
            self.assertEqual(repo_transfer._installation(plan, root), repo_transfer._ddl(plan))
            for sql in (
                "",
                reviewed + "SELECT 1;",
                reviewed.replace("TEXT", "TEXT DEFAULT 'x'"),
                reviewed.replace("BIGINT", "\\echo untrusted"),
            ):
                schema.write_text(sql)
                with self.assertRaisesRegex(ValueError, "invalid_schema"):
                    repo_transfer._installation(plan, root)

    @unittest.skipUnless(
        os.environ.get("BISIM_TRANSFER_E2E") == "1", "requires PostgreSQL 17 and Docker"
    )
    def test_verified_clone_and_independent_ordered_reader(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory).resolve() / "seed.db"
            qualify_state.write_seed(path)
            plan = qualify_service.mapping()
            schema = path.parent / "schema.sql"
            schema.write_text(repo_transfer.application_schema(plan))
            with repo_transfer._source(path, plan) as (_, rows, proof):
                material = {"plan": plan, "rows": rows, "proof": proof}
            for side in ("T", "M"):
                with database.generation(
                    secrets.token_hex(16), side, self.readers(), material, root=path.parent
                ) as (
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
                    self.assertEqual(
                        database.journal(cut)["steps"][1][0][3], qualify_state.PROTECTED
                    )
            schema.write_text(schema.read_text().replace('"title" TEXT', '"title" BOOLEAN'))
            with (
                self.assertRaisesRegex(ValueError, "unverified_generation"),
                database.generation(
                    secrets.token_hex(16), "T", self.readers(), material, root=path.parent
                ),
            ):
                self.fail("schema-only mutation reached application startup")
            material["rows"][0][0]["title"] = "changed"
            with (
                self.assertRaisesRegex(Denied, "transfer_drift"),
                database.generation(secrets.token_hex(16), "M", self.readers(), material),
            ):
                self.fail("drift")
