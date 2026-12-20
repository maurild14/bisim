"""X9 controls using only coordinator-owned databases."""

import os
import sqlite3
import unittest
from unittest.mock import patch

from bisim import transfer_offline as offline
from bisim import transfer_plan, transfer_postgres, transfer_verify
from bisim.rehearsal import canonical

PROPOSAL = "a" * 64
QUERY = "SELECT branch, local, borrower, released FROM loans ORDER BY branch, local"
UPDATE = "UPDATE loans SET released = 1 WHERE branch = 'north' AND local = 17"
LOANS = [
    ("north", 17, "S-08", 0),
    ("north", 41, "S-09", 0),
    ("south", 17, "S-32", 0),
    ("south", 41, "S-33", 0),
]


class OfflineTests(unittest.TestCase):
    def test_atomic_resume_and_complete_inventory(self):
        generations = set()
        boundaries = set()
        for mode, expected in (("none", None), ("before", 1), ("after", 2)):
            with (
                self.subTest(mode=mode),
                offline.rehearse("sqlite", "preserve", PROPOSAL, mode) as run,
            ):
                evidence = run.evidence
                canonical(evidence)
                generations.add(evidence["generation"])
                boundaries.add(evidence["boundary"])
                self.assertEqual(evidence["resume_index"], expected)
                self.assertIs(evidence["resumed"], expected is not None)
                self.assertTrue(evidence["generated_keys"])
                self.assertEqual(run.migrated.observe(QUERY), LOANS)
                self.assertEqual(run.migrated.observe("PRAGMA foreign_key_check"), [])
                self.assertEqual(run.migrated.observe("SELECT * FROM history"), [])
                self.assertEqual(
                    [(c["stage"], c["rows"]) for c in evidence["chunks"]],
                    [("branches", 2), ("loans", 2), ("loans", 2), ("history", 0)],
                )
                for chunk in evidence["chunks"]:
                    self.assertEqual(chunk["proposal"], PROPOSAL)
                    self.assertEqual(chunk["generation"], evidence["generation"])
                    self.assertEqual(chunk["boundary"], evidence["boundary"])
                roots = run.root
            self.assertFalse(roots.exists())
        self.assertEqual(len(generations), 3)
        self.assertEqual(len(boundaries), 1)

    def test_observer_sees_only_committed_writes_and_clones_are_fresh(self):
        with offline.rehearse("sqlite", "preserve", PROPOSAL) as run:
            for frozen in run.source, run.snapshot, run.migrated:
                with self.assertRaises(sqlite3.OperationalError):
                    frozen.execute(UPDATE)
            for side in ("R", "R", "T", "M", "M"):
                with run.clone(side) as db:
                    db.execute(UPDATE)
                    self.assertEqual(db.observe(QUERY), LOANS)
                    with self.assertRaises(ValueError):
                        db.fence()
                    db.commit()
                    self.assertEqual(db.observe(QUERY)[0][-1], 1)
                    with self.assertRaises(sqlite3.IntegrityError):
                        db.execute(
                            "INSERT INTO history(branch,local,event) VALUES('north',92,'returned')"
                        )
            self.assertEqual(run.source.observe(QUERY), LOANS)
            self.assertEqual(run.migrated.observe(QUERY), LOANS)

    def test_recovery_refuses_unprovable_prefix(self):
        reconnect = offline._SQLite.reconnect
        for tamper in (
            "DELETE FROM progress WHERE ordinal = 1",
            "UPDATE progress SET seal = 'stale' WHERE ordinal = 1",
            "UPDATE generation SET seal = 'other'",
            "UPDATE loans SET borrower = 'S-32' WHERE local = 17",
        ):

            def corrupt(db, query=tamper):
                reconnect(db)
                if hasattr(db, "reader") and db.observe(
                    "SELECT 1 FROM sqlite_schema WHERE name = 'progress'"
                ):
                    db.execute(query)
                    db.commit()

            with (
                self.subTest(query=tamper),
                patch.object(offline._SQLite, "reconnect", corrupt),
                self.assertRaisesRegex(ValueError, "unverified_generation"),
                offline.rehearse("sqlite", "preserve", PROPOSAL, "after"),
            ):
                self.fail("Accepted a corrupt checkpoint")

    def test_prior_receipts_cannot_resume_a_mapping_change(self):
        with offline.rehearse("sqlite", "swap", PROPOSAL, "before") as run:
            self.assertEqual(run.migrated.observe(QUERY)[0][2], "S-32")
            with run.clone("T") as control:
                self.assertEqual(control.observe(QUERY), LOANS)
            prior = run.evidence["chunks"]
        with offline.rehearse("sqlite", "preserve", "b" * 64, "after") as run:
            self.assertEqual(run.migrated.observe(QUERY), LOANS)
            self.assertNotEqual(prior[0]["generation"], run.evidence["generation"])
            pin = {
                key: run.evidence[key]
                for key in ("boundary", "generation", "mapping", "proposal", "target")
            }
            parts = list(offline._parts(offline._rows(run.snapshot), "preserve"))
            with self.assertRaisesRegex(ValueError, "unverified_generation"):
                offline._reconcile(run.migrated, pin, parts, prior)

    def test_reject_unknown_profiles_and_remote_docker(self):
        with patch.object(transfer_postgres, "_docker", return_value="tcp://remote") as docker:
            for profile in (
                ("mysql", "preserve", PROPOSAL),
                ("postgres", "custom", PROPOSAL),
                ("postgres", "swap", "unknown"),
                ("postgres", "swap", PROPOSAL, "unsafe"),
            ):
                with self.assertRaises(ValueError), offline.rehearse(*profile):
                    self.fail("Started an unknown transfer")
            docker.assert_not_called()
            with (
                self.assertRaisesRegex(ValueError, "offline_unavailable"),
                offline.rehearse("postgres", "preserve", PROPOSAL),
            ):
                self.fail("Started a remote transfer")
            self.assertLessEqual(docker.call_count, 1)

    @unittest.skipUnless(
        os.getenv("BISIM_TRANSFER_E2E") == "1", "Requires Docker and PostgreSQL 17"
    )
    def test_postgres_schema_drift_blocks_before_writes(self):
        load = offline._backfill
        for mutation in (
            "ALTER TABLE loans ADD CONSTRAINT silent CHECK (released = 0)",
            "DROP INDEX loans_borrower",
            "ALTER TABLE loans ALTER COLUMN borrower SET DEFAULT 'S-08'",
            "GRANT INSERT ON loans TO observer",
            "ALTER SEQUENCE loans_id_seq RESTART WITH 1",
            "CREATE VIEW unreviewed AS SELECT * FROM history",
        ):

            def drift(db, *args, mutation=mutation):
                proof = load(db, *args)
                db.execute(mutation)
                db.commit()
                return proof

            plan = transfer_plan.build(target="postgres")
            with (
                self.subTest(mutation=mutation),
                patch.object(offline, "_backfill", drift),
                patch.object(offline, "_probe", wraps=offline._probe) as probe,
            ):
                report = transfer_verify.verify(plan, transfer_plan.recipe(plan))
                self.assertEqual(report["recommendation"], "hold")
                self.assertEqual(report["checks"], [])
                probe.assert_not_called()

    @unittest.skipUnless(
        os.getenv("BISIM_TRANSFER_E2E") == "1", "Requires Docker and PostgreSQL 17"
    )
    def test_postgres_history_and_actual_clone(self):
        from contextlib import closing

        with transfer_postgres.server() as server, closing(server.database()) as base:
            records = {
                "branches": [("north",), ("south",)],
                "loans": LOANS,
                "history": [("north", 17, "created"), ("south", 17, "created")],
            }
            pin = {"mapping": "preserve"}
            offline._backfill(base, "postgres", records, pin, "before")
            base.fence()
            run = offline._Run(None, server, None, None, base, {})
            with run.clone("M") as db:
                self.assertEqual(
                    db.observe("SELECT * FROM progress"), base.observe("SELECT * FROM progress")
                )
                self.assertEqual(
                    db.observe("SELECT * FROM history"), base.observe("SELECT * FROM history")
                )
                db.execute("INSERT INTO history(branch,local,event) VALUES ('north',17,'returned')")
                db.commit()
                self.assertEqual(db.observe("SELECT MAX(id) FROM history"), [(3,)])
                self.assertEqual(base.observe("SELECT MAX(id) FROM history"), [(2,)])

    @unittest.skipUnless(
        os.getenv("BISIM_TRANSFER_E2E") == "1", "Requires Docker and PostgreSQL 17"
    )
    def test_postgres_full_rehearsals(self):
        for mode, expected in (("none", None), ("before", 1), ("after", 2)):
            with self.subTest(mode=mode):
                plan = transfer_plan.build(target="postgres", interrupt=mode)
                report = transfer_verify.verify(plan, transfer_plan.recipe(plan))
                self.assertEqual(report["verdict"], "pass", report["gaps"])
                self.assertEqual(report["transfer"]["resume_index"], expected)
                self.assertTrue(report["transfer"]["generated_keys"])
                self.assertEqual(report["reconciled"], 4)
                self.assertEqual(len(report["checks"]), 5)
                self.assertEqual([r["passed"] for r in report["recovery"]], [True, True])
