"""Exercise real closed SQLite snapshots through preview, transfer and accepted recovery."""

import json
import os
import sqlite3
import unittest
from contextlib import closing

import test_repo

from bisim import repo_mapping
from bisim.repo_store import Denied


class MappingTests(test_repo.Workspace):
    def setUp(self):
        super().setUp()
        self.db = self.root / "frozen.db"
        self.sql("""
            CREATE TABLE orders(owner TEXT, id INTEGER, live BOOLEAN, PRIMARY KEY(owner,id));
            CREATE TABLE actions(owner TEXT, seq INTEGER, purchase INTEGER, UNIQUE(owner,seq),
                FOREIGN KEY(owner,purchase) REFERENCES orders(owner,id));
            INSERT INTO orders VALUES ('east', 10, 0), ('west', 10, 1);
            INSERT INTO actions VALUES ('east', 1, 10), ('west', 1, 10);
        """)

    def sql(self, statements):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(statements)

    def exercise(self, target):
        original = self.db.read_bytes()
        options = ["--store", "postgres"] if target == "postgres" else []
        workspace = self.cli(
            "open", "--mode", "migrate", "--data", "only", "--source", self.source, *options
        )["id"]
        transfer = ("transfer", workspace, "--source", self.db)
        review = self.cli(*transfer)
        proposal = review["suggested_mapping"]
        self.assertEqual(proposal["target"], target)
        orders, actions = proposal["tables"]
        self.assertEqual(orders["key"], ["owner", "source_id"])
        self.assertEqual(orders["columns"]["live"], "boolean")
        self.assertEqual(actions["references"], {"purchase": "orders"})
        self.assertEqual(len(proposal["edits"]), 2)
        self.assertEqual(self.cli(*transfer)["digest"], review["digest"])
        self.cli(*transfer, "--digest", "0" * 64, "--confirm", code=3)
        result = self.cli(*transfer, "--digest", review["digest"], "--confirm")
        self.assertEqual(result["verdict"], "pass")
        self.assertFalse(result["recovery_available"])
        self.assertNotIn("east", json.dumps(result))
        self.assertEqual(result["transfer"]["recovery"]["lost"], 0)
        self.cli("accept", workspace, "--confirm", "--digest", result["transfer_digest"])
        kit = self.cli("recovery", workspace, "--confirm", "--out", self.root / "kit")
        self.assertEqual(kit["boundary"], review["preview"]["boundary"])
        self.assertEqual(self.db.read_bytes(), original)

    def test_automatic_sqlite(self):
        self.exercise("sqlite")

    @unittest.skipUnless(
        os.getenv("BISIM_TRANSFER_E2E") == "1", "requires PostgreSQL 17 and Docker"
    )
    def test_automatic_postgres(self):
        self.exercise("postgres")

    def test_data_drift_and_unsupported_store(self):
        workspace = self.cli("open", "--mode", "migrate", "--data", "only", "--source", self.source)
        args = ("transfer", workspace["id"], "--source", self.db)
        preview = self.cli(*args)
        self.sql("UPDATE orders SET live=1")
        reply = self.cli(*args, "--digest", preview["digest"], "--confirm", code=3)
        self.assertEqual(reply["reason"], "stale_transfer")
        with self.assertRaisesRegex(Denied, "unsupported_store"):
            repo_mapping.destination({"store": "mysql", "data": "only"})
        self.assertEqual(repo_mapping.destination({"data": "move"}), "postgres")

    def test_unsupported_shapes_require_review(self):
        for ddl in (
            "CREATE TABLE items(team TEXT, code INTEGER, live INTEGER)",
            "CREATE TABLE items(team TEXT, code INTEGER, live INTEGER, PRIMARY KEY(team,code), UNIQUE(team,live))",
            "CREATE TABLE items(team TEXT, code INTEGER, live INTEGER, UNIQUE(team,code), FOREIGN KEY(code) REFERENCES items(code))",
            "CREATE TABLE items(team TEXT, code INTEGER, live BLOB, PRIMARY KEY(team,code))",
        ):
            with self.subTest(ddl=ddl):
                self.sql(
                    "DROP TABLE IF EXISTS items; " + ddl + "; INSERT INTO items VALUES ('east',1,0)"
                )
                with self.assertRaises(Denied):
                    repo_mapping.suggest(self.db, "sqlite")
