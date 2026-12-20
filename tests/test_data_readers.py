"""Read-only broker controls, independent of optional driver installations."""

import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from bisim.data_readers import CAPABILITIES, ReaderError, open_reader


class ReaderTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name).resolve() / "fixture.db"
        self.execute("""
            CREATE TABLE parent (id INTEGER PRIMARY KEY AUTOINCREMENT);
            CREATE TABLE loan (
                id INTEGER REFERENCES parent, title TEXT DEFAULT 'book', data BLOB,
                computed INT GENERATED ALWAYS AS (id+1) STORED
            );
            CREATE VIEW receipt AS SELECT * FROM loan;
            CREATE INDEX lookup ON loan(title);
            CREATE TRIGGER audit AFTER DELETE ON loan BEGIN SELECT 0; END;
            INSERT INTO loan VALUES (5, NULL, X'00ff');
        """)

    def execute(self, script):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(script)

    def test_explicit_postgres_timestamp_precision_keeps_zone_semantics(self):
        from unittest.mock import MagicMock

        from bisim.data_server_reader import PostgresSnapshot

        db = MagicMock()
        db.info.server_version = 170001
        db.cursor.return_value.__enter__.return_value.__iter__.return_value = [
            ("r", "times", False, False, name, datatype, False, "", False)
            for name, datatype in (
                ("a", "timestamp(3) with time zone"),
                ("b", "timestamp(0) without time zone"),
                ("bad", "timestamp(9) with time zone"),
            )
        ]
        reader = PostgresSnapshot(db, "test")
        with patch.object(reader, "_scan", return_value=[{"a": 1, "b": 2}]):
            self.assertEqual(list(reader.rows("times", ["a", "b"])), [{"a": 1, "b": 2}])
            with self.assertRaises(ReaderError):
                list(reader.rows("times", ["bad"]))

    def test_inspect_and_project_only_stored_facts(self):
        before = self.path.read_bytes()
        with open_reader("sqlite", self.path) as reader:
            identity = reader.identity
            schema = reader.inventory()
            self.assertEqual(
                {obj["name"] for obj in schema["objects"]},
                {"parent", "loan", "sqlite_sequence", "receipt", "lookup", "audit"},
            )
            self.assertEqual(
                list(reader.rows("loan", ["id", "title", "data"])),
                [{"id": 5, "title": None, "data": bytes([0, 255])}],
            )
            for table, fields in [
                ("receipt", ["id"]),
                ("loan", ["computed"]),
                ("loan", ["rowid"]),
                ("loan", ["id", "id"]),
                ("loan", ["missing"]),
                ("loan", []),
                ("sqlite_sequence", ["name"]),
                ("sqlite_schema", ["sql"]),
                ("loan", ["id; DELETE FROM loan"]),
                ("loan JOIN parent", ["id"]),
            ]:
                with self.subTest(table=table, fields=fields), self.assertRaises(ReaderError):
                    list(reader.rows(table, fields))
        with self.assertRaises(ReaderError):
            list(reader.rows("loan", ["id"]))
        self.assertEqual(before, self.path.read_bytes())
        self.execute("ALTER TABLE loan ADD COLUMN changed INTEGER")
        with open_reader("sqlite", self.path) as reader:
            self.assertEqual(identity, reader.identity)
            self.assertNotEqual(schema, reader.inventory())

    def test_registry_state_and_sidecars_are_off_limits(self):
        with (
            patch.dict(os.environ, BISIM_STATE_HOME=str(self.path.parent)),
            self.assertRaises(ReaderError),
            open_reader("sqlite", self.path),
        ):
            self.fail()
        sidecar = self.path.with_name("fixture.db-wal")
        sidecar.touch()
        with self.assertRaises(ReaderError), open_reader("sqlite", self.path):
            self.fail()
        sidecar.unlink()
        self.execute("CREATE TABLE runs(request_hash,plan,state)")
        with (
            self.assertRaisesRegex(ReaderError, "registry_denied"),
            open_reader("sqlite", self.path),
        ):
            self.fail()

    def test_inventory_limits_and_broken_utf8_fail_closed(self):
        with (
            patch("bisim.data_readers.MAX_OBJECTS", 2),
            self.assertRaisesRegex(ReaderError, "inventory_limit"),
            open_reader("sqlite", self.path),
        ):
            self.fail()
        self.execute("INSERT INTO loan(title) VALUES(CAST(X'FF' AS TEXT))")
        with (
            open_reader("sqlite", self.path) as reader,
            self.assertRaisesRegex(ReaderError, "incomplete_read"),
        ):
            list(reader.rows("loan", ["title"]))

    def test_no_ambient_or_external_connection_strings(self):
        name = "BISIM_READER_TEST"
        private = {"port": 5000, "database": "loans", "user": "reader", "password": "synthetic"}
        for config in (
            {**private, "host": "server"},
            {**private, "port": True},
            {**private, "database": "x y"},
        ):
            with (
                patch.dict(os.environ, {name: json.dumps(config)}),
                self.assertRaises(ReaderError) as error,
                open_reader("postgres", name),
            ):
                self.fail()
            self.assertNotIn("synthetic", str(error.exception))
        with self.assertRaises(ReaderError), open_reader("postgres", "DATABASE_URL"):
            self.fail()
        with self.assertRaises(ReaderError), open_reader("sqlserver", name):
            self.fail()
        self.assertFalse(CAPABILITIES["sqlserver"]["comparison"])
        self.assertFalse(any(c["write"] or c["cdc"] for c in CAPABILITIES.values()))
