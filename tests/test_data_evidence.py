"""Exercise the public data commands with synthetic records only."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from bisim.cli import main
from bisim.data_demo import viewer_action


@unittest.skipIf(sqlite3.sqlite_version_info < (3, 37), "Needs SQLite 3.37")
class Evidence(unittest.TestCase):
    def run_data(self, *args, code=0):
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            actual = main(["data", *map(str, args), "--json"])
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(actual, code, out.getvalue()[:180])
        report = json.loads(out.getvalue())
        self.assertEqual(report["schema_version"], 2)
        return report

    def test_five_events_match_two_loans_except_when_ownership_changes(self):
        result = self.run_data("demo", "--case", "control")
        self.assertEqual(result["verdict"], "pass")
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["checks"]), 6)
        before = result["checks"][0]
        self.assertEqual((before["source_records"], before["target_records"]), (2, 5))
        swap = self.run_data("demo", "--case", "swap", code=1)
        self.assertEqual(swap["checks"][0]["counts"]["relationships"], 2)
        self.assertEqual(swap["checks"][0]["examples"][0]["kind"], "relationship")

    def test_outcomes_do_not_hide_a_proven_difference(self):
        for case, code, complete in (
            ("delayed", 0, True),
            ("dropped", 1, True),
            ("duplicate", 1, True),
            ("missing-reader", 2, False),
            ("missing-cutoff", 2, False),
            ("swap-gap", 1, False),
        ):
            with self.subTest(case=case):
                report = self.run_data("demo", "--case", case, code=code)
                self.assertEqual(report["complete"], complete)
                self.assertEqual(report["application"], "unverified")
                if case == "delayed":
                    self.assertEqual(report["settlement_retries"], 1)
                if not complete:
                    self.assertEqual(report["checks"][1]["verdict"], "inconclusive")

    def test_viewer_has_no_path_or_arbitrary_query_capability(self):
        for key, value in (("table", "other"), ("location", "store.db"), ("sql", "SELECT 1")):
            draft = {"mapping": viewer_action({})["mapping"]}
            draft["mapping"]["target"][key] = value
            with self.assertRaises(ValueError):
                viewer_action({**draft, "case": "control"})

    def test_editor_checks_embedded_arrays_and_both_directions(self):
        for mapping in viewer_action({})["templates"]:
            for case, verdict in (
                ("control", "pass"),
                ("swap", "regression"),
                ("duplicate", "regression"),
            ):
                with self.subTest(shape=mapping["cardinality"], case=case):
                    report = viewer_action({"mapping": mapping, "case": case})
                    self.assertEqual(report["verdict"], verdict)
                    before = report["checks"][0]
                    if case == "control":
                        self.assertEqual(
                            (before["source_records"], before["target_records"]),
                            {"1:1": (2, 2), "1:N": (2, 5), "N:1": (5, 2)}[mapping["cardinality"]],
                        )

    def fixture(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(root / "private"))
        env.start()
        self.addCleanup(env.stop)
        self.left = root / "source.db"
        self.right = root / "target.db"
        self.plan = root / "private-plan.json"
        self.scope = json.loads(Path("examples/data-plan.json").read_text())
        self.mapping = self.scope["stores"][0]["checks"]["before"]
        self.args = ["--plan", self.plan, "--source", self.left, "--target", self.right]
        self.execute(
            self.left,
            """
            CREATE TABLE loans(tenant,branch,loan,borrower,fee,history);
            INSERT INTO loans VALUES('canary','A',7,'private-marker','1.20','["a","b"]');
        """,
        )
        self.execute(
            self.right,
            """
            CREATE TABLE events(tenant,branch,loan,member,charge,event,position);
            INSERT INTO events VALUES ('canary','A',7,'private-marker','1.20','a',1),
                                      ('canary','A',7,'private-marker','1.20','b',0);
        """,
        )

    def execute(self, path, sql):
        with closing(sqlite3.connect(path)) as db:
            db.executescript(sql)

    def pin(self, code=0):
        self.plan.write_text(json.dumps(self.scope))
        return self.run_data("review", *self.args, code=code).get("id")

    def compare(self, receipt, code=0):
        report = self.run_data("compare", receipt, *self.args, "--confirm", code=code)
        for marker in (
            "private-marker",
            "canary",
            self.left.name,
            "events",
            "member",
            "borrower",
            "private-plan",
        ):
            self.assertNotIn(marker, json.dumps(report))
        return report

    def test_later_reader_outage_preserves_the_completed_checkpoint(self):
        from bisim import data_evidence

        self.fixture()
        self.scope["stores"][0]["checks"].update(delta=self.mapping, after=self.mapping)
        original = data_evidence._check

        def read(*args):
            if mock.call_count == 2:
                raise data_evidence.data_readers.ReaderError("private-marker")
            return original(*args)

        for ordered, code in ((False, 2), (True, 1)):
            if ordered:
                self.mapping["types"][2] = "ordered:text"
            receipt = self.pin()
            with patch.object(data_evidence, "_check", side_effect=read) as mock:
                report = self.compare(receipt, code)
            self.assertFalse(report["complete"])
            self.assertEqual(report["checks"][0]["verdict"], "regression" if ordered else "pass")
            self.assertEqual(report["checks"][1]["reason"], "missing_reader")

    def test_external_review_pins_the_schema_and_mapping(self):
        self.fixture()
        receipt = self.pin()
        self.assertEqual(receipt, self.pin())
        result = self.compare(receipt)
        self.assertEqual(result["verdict"], "pass")
        self.assertNotIn("mapping", result)
        self.mapping["types"][2] = "ordered:text"
        current = self.pin()
        self.compare(receipt, 3)
        diff = self.compare(current, 1)
        self.assertEqual(diff["checks"][0]["examples"][0]["field"], 2)
        self.execute(self.right, "ALTER TABLE events ADD COLUMN fresh INTEGER")
        self.assertEqual(self.compare(current, 2)["reason"], "drift")

    def test_reverse_direction_and_unambiguous_aliases(self):
        self.fixture()
        self.mapping["cardinality"] = "N:1"
        self.mapping["target"], self.mapping["source"] = (
            self.mapping["source"],
            self.mapping["target"],
        )
        self.args[-1], self.args[-3] = self.left, self.right
        self.execute(self.left, "UPDATE loans SET loan=150")
        self.mapping["target"]["key_map"] = [[150, 7]]
        self.assertTrue(self.compare(self.pin())["complete"])
        self.mapping["target"]["key_map"].append([151, 7])
        self.pin(3)

    def test_invalid_and_ambiguous_values_never_pass(self):
        self.fixture()
        receipt = self.pin()
        self.execute(self.left, "UPDATE loans SET fee='1.200'")
        self.assertEqual(self.compare(receipt, 2)["reason"], "invalid_values")
        self.execute(self.left, "UPDATE loans SET fee='1.20'")
        self.execute(self.right, "UPDATE events SET member='other' WHERE position=0")
        self.assertEqual(self.compare(receipt, 2)["reason"], "invalid_values")
        self.args[-1] = self.left
        self.pin(3)

    def test_unknown_duplicate_and_malformed_fields_are_rejected(self):
        self.fixture()
        self.mapping["relationships"] = [False]
        self.pin(3)
        self.mapping["relationships"] = [0]
        self.mapping["extra"] = "private-marker"
        self.pin(3)
        self.plan.write_text('{"schema":"private-marker",' + json.dumps(self.scope)[1:])
        self.run_data("review", *self.args, code=3)

    def test_without_a_key_only_a_multiset_can_pass(self):
        self.fixture()
        self.mapping.update(
            cardinality="multiset",
            key=[],
            relationships=[],
            types=["text"],
            source={"table": "loans", "fields": ["borrower"]},
            target={"table": "events", "fields": ["member"]},
        )
        receipt = self.pin()
        self.assertEqual(self.compare(receipt, 1)["checks"][0]["counts"]["additional"], 1)
        self.execute(self.left, "INSERT INTO loans SELECT * FROM loans")
        report = self.compare(receipt)
        self.assertEqual(report["checks"][0]["claim"], "multiset")
        self.assertEqual(report["checks"][0]["counts"]["source_keys"], 0)
