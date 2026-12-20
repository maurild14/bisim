"""Exercise the public offline API with a reviewed, synthetic two-table snapshot."""

import io
import json
import os
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bisim import repo_transfer
from bisim.cli import main


def plan(target="sqlite"):
    return {
        "schema": "offline-transfer/v1",
        "target": target,
        "interrupt": "after",
        "recovery": "reverse",
        "budget_ms": 60000,
        "chunk": 2,
        "tables": [
            {
                "source": "orders",
                "target": "purchases",
                "columns": {
                    "tenant": "text",
                    "number": "integer",
                    "active": "boolean",
                    "title": "text",
                },
                "projection": {
                    "tenant": "shop",
                    "number": "sku",
                    "active": "live",
                    "title": "label",
                },
                "mapping": {"tenant": "shop", "number": "sku", "active": "live", "title": "label"},
                "key": ["tenant", "number"],
                "references": {},
            },
            {
                "source": "actions",
                "target": "events",
                "columns": {"tenant": "text", "ordinal": "integer", "purchase": "integer"},
                "projection": {"tenant": "shop", "ordinal": "n", "purchase": "sku"},
                "mapping": {"tenant": "shop", "ordinal": "n", "purchase": "sku"},
                "key": ["tenant", "ordinal"],
                "references": {"purchase": "purchases"},
            },
        ],
        "edits": [
            {"table": "purchases", "key": ["a", 10], "column": "active", "value": True},
            {"table": "purchases", "key": ["b", 10], "column": "title", "value": "new"},
        ],
    }


class TransferTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name).resolve() / "frozen.db"
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("""
                CREATE TABLE orders(shop TEXT, sku INTEGER, live INTEGER, label TEXT,
                    PRIMARY KEY(shop,sku));
                CREATE TABLE actions(shop TEXT, n INTEGER, sku INTEGER,
                    PRIMARY KEY(shop,n), FOREIGN KEY(shop,sku) REFERENCES orders(shop,sku));
                INSERT INTO orders VALUES ('a',10,0,'private-Δ'),('b',10,1,'other'),('a',11,0,'');
                INSERT INTO actions VALUES ('a',1,10),('b',1,10),('a',2,10);
            """)
        self.original = self.source.read_bytes()

    def test_private_kit_rebuilds_renamed_columns_and_requires_fresh_review(self):
        spec = plan()
        with repo_transfer._source(self.source, spec) as (_, rows, proof):
            material = {"plan": spec, "rows": rows, "proof": proof}
        result = repo_transfer.verify(self.source, spec, confirm=True, digest=proof["digest"])
        dest = self.source.parent / "recovery"
        receipt = repo_transfer.recovery_kit(dest, material, result)
        self.assertNotIn("private", json.dumps(receipt))
        self.assertEqual(receipt["boundary"], proof["boundary"])
        self.assertNotEqual(receipt["preview"], receipt["original"])
        replay = repo_transfer.verify(
            dest / "seed.db",
            json.loads((dest / "transfer.json").read_text(encoding="utf-8")),
            confirm=True,
            digest=receipt["preview"],
        )
        self.assertEqual(replay["verdict"], "pass")
        with self.assertRaises(FileExistsError):
            repo_transfer.recovery_kit(dest, material, result)
        rows[0][0]["label"] = "edited"
        with self.assertRaisesRegex(ValueError, "transfer_drift"):
            repo_transfer.recovery_kit(dest.parent / "changed", material, result)

    def execute(self, spec):
        review = repo_transfer.preview(self.source, spec)
        result = repo_transfer.verify(self.source, spec, confirm=True, digest=review["digest"])
        self.assertEqual(self.original, self.source.read_bytes())
        self.assertNotIn("private", json.dumps([result, review]))
        self.assertNotIn(str(self.source), json.dumps([result, review]))
        return result

    def controls(self, target):
        for interrupt, method, resumed in (
            ("before", "reverse", 0),
            ("after", "forward", 1),
            ("none", "gap", None),
        ):
            with self.subTest(interrupt=interrupt, method=method):
                spec = plan(target)
                spec.update(interrupt=interrupt, recovery=method)
                result = self.execute(spec)
                self.assertEqual(
                    result["verdict"], "inconclusive" if method == "gap" else "pass", result
                )
                self.assertEqual(result["resume_index"], resumed)
                self.assertEqual(result["rows"], 6)
                self.assertEqual(result["application"], "unverified")
                self.assertEqual(len(result["checks"]), 3)
                for i, proof in enumerate(result["checks"]):
                    self.assertEqual(proof["step"], i)
                    self.assertEqual(len({proof[side] for side in ("R1", "R2", "T", "M")}), 1)
                if method != "gap":
                    self.assertEqual(result["recovery"]["lost"], 0)
                    self.assertEqual(result["recovery"]["available"], 2)
                else:
                    self.assertIn("history_gap", result["gaps"])

    def test_sqlite(self):
        self.controls("sqlite")

    def test_import_only_lost_write_and_unstable_reference(self):
        apply = repo_transfer._apply
        for mode in ("imported", "reference"):

            def fault(db, table, edit, source, mode=mode):
                if mode == "reference" and source:
                    return
                if mode == "imported" and not source and db.observe("SELECT ordinal FROM progress"):
                    return
                apply(db, table, edit, source)

            with self.subTest(mode=mode), patch.object(repo_transfer, "_apply", fault):
                result = self.execute(plan())
                if mode == "reference":
                    self.assertEqual(result["verdict"], "inconclusive")
                    self.assertIn("unstable_reference", result["gaps"])
                else:
                    self.assertEqual(result["verdict"], "regression")
                    self.assertEqual(result["differences"][0]["side"], "M")
                    self.assertEqual(result["differences"][0]["step"], 1)
                    proof = result["checks"][1]
                    self.assertEqual(proof["T"], proof["R1"])
                    self.assertNotEqual(proof["M"], proof["T"])
                self.assertFalse(result["recovery"])

    def test_documented_cli_rehearsal(self):
        root = self.source.parent
        directory = root / "source"
        directory.mkdir()
        ddl = "CREATE TABLE items (team TEXT, number INTEGER, live INTEGER, PRIMARY KEY(team, number))"
        (directory / "schema.sql").write_text(ddl)
        dbpath = root / "frozen-example.db"
        with closing(sqlite3.connect(dbpath)) as db:
            db.execute(ddl)
            db.executemany("INSERT INTO items VALUES (?,?,?)", [("east", 1, 0), ("west", 1, 1)])
            db.commit()
        docs = Path(__file__).resolve().parents[1] / "docs/engineering/repo-transfer.md"
        document = docs.read_text(encoding="utf-8").split("```json\n", 1)[1].split("```", 1)[0]
        plan_file = root / "transfer.json"
        plan_file.write_text(document, encoding="utf-8")

        def cli(*args, code=0):
            raw = io.StringIO()
            with redirect_stdout(raw):
                rc = main(["repo", *map(str, args), "--json"])
            self.assertNotIn(str(root), raw.getvalue())
            reply = json.loads(raw.getvalue())
            self.assertEqual(rc, code, reply)
            return reply

        with patch.dict(os.environ, BISIM_STATE_HOME=str(root / "private")):
            workspace = cli("open", "--mode", "migrate", "--data", "only", "--source", directory)
            args = ("transfer", workspace["id"], "--source", dbpath, "--import", plan_file)
            preview = cli(*args)
            self.assertEqual(preview["preview"]["rows"], 2)
            cli(*args, "--confirm", "--digest", "0" * 64, code=3)
            result = cli(*args, "--digest", preview["digest"], "--confirm")
            self.assertEqual(result["verdict"], "pass")
            self.assertEqual(result["transfer"]["recovery"]["lost"], 0)
            self.assertEqual(result["transfer"]["application"], "unverified")
            self.assertEqual(cli("status", workspace["id"])["transfer"], result["transfer"])
            self.assertFalse(result["recovery_available"])
            self.assertEqual(result["recovery_target"], "sqlite")
            dest = root / "recovered"
            kit = ("recovery", workspace["id"], "--out", dest, "--confirm")
            cli(*kit, code=3)
            accept = ("accept", workspace["id"], "--confirm", "--digest")
            cli(*accept, preview["digest"], code=3)
            reviewed = cli(*accept, result["transfer_digest"])
            self.assertTrue(reviewed["recovery_available"])
            self.assertIsNone(reviewed["verdict"])
            self.assertEqual(cli(*kit)["boundary"], preview["preview"]["boundary"])
            self.assertTrue((dest / "seed.db").is_file())
            repeat = cli(*args, "--digest", preview["digest"], "--confirm")
            self.assertFalse(repeat["recovery_available"])
            cli(*accept, result["transfer_digest"], code=3)

    def test_equal_count_owner_swap_blocks_modifying_tests(self):
        spec = plan()
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript(
                "ALTER TABLE orders ADD COLUMN other TEXT;"
                "UPDATE orders SET other=CASE shop WHEN 'a' THEN 'b' ELSE 'a' END;"
            )
        self.original = self.source.read_bytes()
        table = spec["tables"][0]
        table["columns"]["neighbor"] = "text"
        table["projection"]["neighbor"] = "other"
        table["mapping"]["neighbor"] = "shop"
        table["mapping"]["tenant"] = "other"
        with patch.object(repo_transfer, "_apply") as apply:
            result = self.execute(spec)
            self.assertEqual(result["verdict"], "regression")
            self.assertEqual(result["rows"], 6)
            self.assertEqual(result["differences"][0]["table"], 0)
            apply.assert_not_called()

    @unittest.skipUnless(
        os.getenv("BISIM_TRANSFER_E2E") == "1", "Requires PostgreSQL 17 and Docker"
    )
    def test_postgres(self):
        self.controls("postgres")

    def test_projection_independent_and_recovery_withheld(self):
        spec = plan()
        spec["tables"][0]["mapping"]["title"] = "shop"
        result = self.execute(spec)
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(result["differences"][0]["table"], 0)
        self.assertFalse(result["recovery"])
        self.assertFalse(result["complete"])

    def test_denied_and_stale(self):
        spec = plan()
        digest = repo_transfer.preview(self.source, spec)["digest"]
        with self.assertRaises(ValueError):
            repo_transfer.verify(self.source, spec)
        spec["tables"][0]["mapping"]["title"] = "shop"
        with self.assertRaises(ValueError):
            repo_transfer.verify(self.source, spec, confirm=True, digest=digest)
        for bad in ({"target": "mysql"}, {"extra": 1}, {"chunk": True}):
            with self.assertRaises(ValueError):
                repo_transfer.preview(self.source, {**spec, **bad})
        for bad in ("a;DROP TABLE actions", "progress", "a/b"):
            spec["tables"][0]["target"] = bad
            with self.assertRaises(ValueError):
                repo_transfer.preview(self.source, spec)
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("CREATE VIEW unreviewed AS SELECT * FROM actions;")
        with self.assertRaises(ValueError):
            repo_transfer.preview(self.source, plan())

    def test_stale_prefix_rejected(self):
        original = repo_transfer._SQLite.reconnect

        def corrupt(db):
            original(db)
            if hasattr(db, "reader") and db.observe(
                "SELECT 1 FROM sqlite_schema WHERE name='progress'"
            ):
                db.execute("UPDATE progress SET seal='stale'")
                db.commit()

        with patch.object(repo_transfer._SQLite, "reconnect", corrupt):
            result = self.execute(plan())
            self.assertIn("unverified_prefix", result["gaps"])
            self.assertFalse(result["recovery"])
