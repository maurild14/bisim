"""Opt-in conformance probes. One short-lived, synthetic store per test."""

import json
import os
import secrets
import sqlite3
import subprocess
import tempfile
import time
import unittest
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from bisim.data_evidence import reconcile, review
from bisim.data_readers import ReaderError, open_reader

IMAGES = {
    "postgres": (
        "postgres:17-alpine@sha256:742f40ea20b9ff2ff31db5458d127452988a2164df9e17441e191f3b72252193",
        5432,
        "POSTGRES_PASSWORD",
    ),
    "mysql": (
        "mysql:8.4@sha256:2eefa37102820b382a2655dd5f0d3c237dc9e7101881cf8606f0552b134676ac",
        3306,
        "MYSQL_ROOT_PASSWORD",
    ),
    "mongodb": (
        "mongo:8.0@sha256:a41c17abd625b1417858c7c316906cf295f219a8d2fa19340b96be04b3233908",
        27017,
        "MONGO_INITDB_ROOT_PASSWORD",
    ),
}
LOCATION = "BISIM_READER_CONFORMANCE"


def docker(*args, env=None):
    result = subprocess.run(
        ["docker", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode:
        raise RuntimeError("Disposable reader container failed")
    return result.stdout.strip()


def wait_for(connect):
    deadline = time.monotonic() + 70
    while time.monotonic() < deadline:
        try:
            return connect()
        except Exception:  # noqa: BLE001 - optional drivers use different startup errors
            time.sleep(1)
    raise AssertionError("Disposable server did not become ready")


@unittest.skipUnless(os.getenv("BISIM_READER_E2E") == "1", "Requires disposable Docker servers")
class ReaderLiveTests(unittest.TestCase):
    def start(self, profile):
        image, port, variable = IMAGES[profile]
        admin = secrets.token_hex(20)
        args = []
        command = []
        if profile == "mongodb":
            args = ["-e", "MONGO_INITDB_ROOT_USERNAME=root"]
            command = [
                "bash",
                "-ec",
                (
                    "openssl rand -base64 128 >/tmp/replica.key; "
                    "chmod 400 /tmp/replica.key; chown mongodb /tmp/replica.key; "
                    "exec docker-entrypoint.sh mongod --bind_ip_all --replSet rs --keyFile /tmp/replica.key"
                ),
            ]
        container = docker(
            "run",
            "--pull=never",
            "--rm",
            "-d",
            "--memory=1g",
            "--cpus=1",
            "-p",
            f"127.0.0.1::{port}",
            "-e",
            variable,
            *args,
            image,
            *command,
            env={**os.environ, variable: admin},
        )
        self.addCleanup(docker, "stop", "-t", "3", container)
        address = docker("port", container, str(port))
        self.assertTrue(address.startswith("127.0.0.1:"))
        settings = {
            "port": int(address.split(":")[1]),
            "user": "observer",
            "password": secrets.token_hex(20),
            "database": "synthetic",
        }
        self.enter_patch(patch.dict(os.environ, {LOCATION: json.dumps(settings)}))
        return settings["port"], admin, settings["password"]

    def enter_patch(self, change):
        change.start()
        self.addCleanup(change.stop)

    def test_postgres(self):
        import psycopg

        port, admin, secret = self.start("postgres")

        def connect(name="postgres"):
            return psycopg.connect(
                host="127.0.0.1",
                port=port,
                user="postgres",
                password=admin,
                dbname=name,
                autocommit=True,
                connect_timeout=2,
            )

        with closing(wait_for(connect)) as db:
            db.execute("CREATE DATABASE synthetic")
            db.execute(f"CREATE ROLE observer LOGIN PASSWORD '{secret}'")
        with closing(connect("synthetic")) as db:
            db.execute("CREATE TABLE loans (id int PRIMARY KEY, fee numeric(8,2), payload bytea)")
            db.execute("INSERT INTO loans VALUES(1, 1.20, decode('00ff','hex'))")
            db.execute("CREATE TABLE denied (id int)")
            db.execute(
                "CREATE TABLE times (a timestamp(3) with time zone, b timestamp(0) without time zone)"
            )
            db.execute(
                "INSERT INTO times VALUES ('2025-04-01 14:30:10.123+00','2025-04-01 14:30:10')"
            )
            db.execute("ALTER TABLE denied ENABLE ROW LEVEL SECURITY")
            db.execute("CREATE VIEW computed AS SELECT * FROM loans")
            db.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO observer")
            self.assert_sql("postgres", db)
            with open_reader("postgres", LOCATION) as reader:
                [stamp] = list(reader.rows("times", ["a", "b"]))
                self.assertEqual(stamp["a"].microsecond, 123000)
                self.assertIsNotNone(stamp["a"].tzinfo)
                self.assertIsNone(stamp["b"].tzinfo)
            with open_reader("postgres", LOCATION) as reader, self.assertRaises(ReaderError):
                list(reader.rows("denied", ["id"]))
            db.execute("REVOKE SELECT ON loans FROM observer")
            with open_reader("postgres", LOCATION) as reader, self.assertRaises(ReaderError):
                list(reader.rows("loans", ["id"]))

    def test_mysql(self):
        import pymysql

        port, admin, secret = self.start("mysql")

        def connect():
            return pymysql.connect(
                host="127.0.0.1",
                port=port,
                user="root",
                password=admin,
                autocommit=True,
                connect_timeout=2,
            )

        with closing(wait_for(connect)) as db, db.cursor() as cursor:
            cursor.execute("CREATE DATABASE synthetic")
            cursor.execute("USE synthetic")
            cursor.execute("CREATE USER 'observer'@'%%' IDENTIFIED BY %s", (secret,))
            cursor.execute(
                "CREATE TABLE loans (id int PRIMARY KEY, fee decimal(8,2), payload varbinary(8)) ENGINE=InnoDB"
            )
            cursor.execute("INSERT INTO loans VALUES(1, 1.20, X'00ff')")
            cursor.execute("CREATE VIEW computed AS SELECT * FROM loans")
            cursor.execute("GRANT SELECT ON synthetic.* TO 'observer'@'%'")
            self.assert_sql("mysql", cursor)

    def assert_sql(self, profile, writer):
        with open_reader(profile, LOCATION) as reader:
            metadata = reader.inventory()
            records = list(reader.rows("loans", ["id", "fee", "payload"]))
            self.assertEqual(
                records, [{"id": 1, "fee": Decimal("1.20"), "payload": bytes([0, 255])}]
            )
            self.assertEqual(records[0]["fee"].as_tuple().exponent, -2)
            writer.execute("INSERT INTO loans VALUES(2, NULL, NULL)")
            self.assertEqual(list(reader.rows("loans", ["id"])), [{"id": 1}])
            with self.assertRaises(ReaderError):
                list(reader.rows("computed", ["id"]))
        writer.execute("ALTER TABLE loans ADD COLUMN note text")
        with open_reader(profile, LOCATION) as reader:
            self.assertNotEqual(metadata, reader.inventory())
            self.assertEqual(len(list(reader.rows("loans", ["id"]))), 2)
        binary = "bytea" if profile == "postgres" else "varbinary(8)"
        writer.execute(
            "CREATE TABLE books (tenant text, branch text, loan int, member text, "
            f"fee decimal(8,2), amount bigint, currency text, data_bin {binary}, "
            "label text, ts text, local_ts text, children text, bag text, note text, blank text)"
        )
        if profile == "postgres":
            writer.execute("GRANT SELECT ON books TO observer")
        writer.execute(
            "INSERT INTO books VALUES ('sample','north',1,'A',1.20,42,'USD',%s,%s,"
            "'2026-01-01T01:00:00+01:00','2026-01-01T00:00:00','[1,2,1]','[2,1,1]',NULL,'')",
            (b"binary", "e\u0301"),
        )
        self.assert_reconcile(profile, writer)
        self.benchmark(profile, writer)

    def benchmark(self, profile, writer):
        if os.getenv("BISIM_READER_X6") != "1":
            return
        from scripts.data_benchmark import ENTITIES, run

        if profile == "mongodb":
            for start in range(0, ENTITIES, 2000):
                records = []
                for i in range(start, start + 2000):
                    if i != 11:
                        records.append(
                            {
                                "branch": i // 2 % 2,
                                "loan": i // 4,
                                "child": i % 2,
                                "borrower": 1 - i // 2 if i in (0, 2) else i // 2,
                            }
                        )
                writer.children.insert_many(records)
            writer.children.insert_many(
                [
                    {"branch": 0, "loan": 4, "child": 1, "borrower": 8},
                    {"branch": 0, "loan": ENTITIES, "child": 0, "borrower": 0},
                ]
            )
        else:
            writer.execute("CREATE TABLE children(branch int, loan int, child int, borrower int)")
            if profile == "postgres":
                writer.execute("GRANT SELECT ON children TO observer")
                writer.execute(
                    "INSERT INTO children SELECT i/2%2, i/4, i%2, "
                    "CASE WHEN i IN (0,2) THEN 1-i/2 ELSE i/2 END "
                    "FROM generate_series(0,999999) AS i WHERE i<>11"
                )
            else:
                writer.execute("CREATE TABLE digits(n int)")
                writer.execute("INSERT INTO digits VALUES (0),(1),(2),(3),(4),(5),(6),(7),(8),(9)")
                writer.execute(
                    "INSERT INTO children SELECT (i DIV 2)%2, i DIV 4, i%2, "
                    "CASE WHEN i IN (0,2) THEN 1-(i DIV 2) ELSE i DIV 2 END "
                    "FROM (SELECT a.n+10*b.n+100*c.n+1000*d.n+10000*e.n+100000*f.n AS i "
                    "FROM digits a, digits b, digits c, digits d, digits e, digits f) AS numbers "
                    "WHERE i<>11"
                )
            writer.execute("INSERT INTO children VALUES (0,4,1,8), (0,1000000,0,0)")
        print(json.dumps(run(profile=profile, location=LOCATION)), flush=True)

    def assert_reconcile(self, profile, writer):
        fields = [
            "fee",
            "amount",
            "currency",
            "data_bin",
            "label",
            "ts",
            "local_ts",
            "children",
            "bag",
            "note",
            "blank",
        ]
        mapping = {
            "schema": "mapping/v1",
            "cardinality": "1:1",
            "key": ["tenant", "branch", "loan"],
            "source": {"table": "books", "fields": ["borrower", *fields]},
            "target": {"table": "books", "fields": ["member", *fields]},
            "types": [
                "text",
                "decimal:2",
                "integer",
                "currency",
                "bytes",
                "nfc",
                "instant:0",
                "local:0:UTC",
                "ordered:integer",
                "multiset:integer",
                "text",
                "text",
            ],
            "relationships": [0],
        }
        plan = {
            "schema": "data-plan/v1",
            "stores": [{"source": "sqlite", "target": profile, "checks": {"before": mapping}}],
            "partitions": 100,
            "cutoff": None,
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve() / "library.db"
            with closing(sqlite3.connect(path)) as fixture:
                fixture.execute(
                    "CREATE TABLE books(tenant, branch, loan, borrower, fee, amount, currency,"
                    "data_bin, label, ts, local_ts, children, bag, note, blank)"
                )
                fixture.execute(
                    "INSERT INTO books VALUES ('sample','north',1,'A','1.20',42,'USD',?, ?,"
                    "'2026-01-01T00:00:00Z','2026-01-01T00:00:00','[1,2,1]','[1,1,2]',NULL,'')",
                    (b"binary", "\u00e9"),
                )
                fixture.commit()
            locations = [(str(path), LOCATION)]
            receipt = review(plan, locations)
            result = reconcile(plan, locations, receipt)
            self.assertEqual(result["verdict"], "pass", result["reason"])
            for field, value, expected in [
                ("fee", "1.21", "regression"),
                ("fee", "1.200", "inconclusive"),
                ("amount", 43, "regression"),
                ("currency", "EUR", "regression"),
                ("data_bin", b"other", "regression"),
                ("label", "e", "regression"),
                ("ts", "2026-01-01T00:00:00.1Z", "inconclusive"),
                ("ts", "2026-01-01T00:00:01Z", "regression"),
                ("local_ts", "2026-01-01T01:00:00", "regression"),
                ("children", "[1,1,2]", "regression"),
                ("bag", "[1,2]", "regression"),
                ("note", "", "regression"),
                ("blank", None, "regression"),
                ("branch", "south", "regression"),
                ("loan", None, "inconclusive"),
            ]:
                with self.subTest(profile=profile, field=field, expected=expected):
                    with closing(sqlite3.connect(path)) as fixture:
                        original = fixture.execute(f"SELECT {field} FROM books").fetchone()
                        fixture.execute(f"UPDATE books SET {field}=?", (value,))
                        fixture.commit()
                    result = reconcile(plan, locations, receipt)
                    with closing(sqlite3.connect(path)) as fixture:
                        fixture.execute(f"UPDATE books SET {field}=?", original)
                        fixture.commit()
                    self.assertEqual(result["verdict"], expected, result["reason"])
            if profile == "mongodb":
                writer.books.update_one({}, {"$set": {"member": "a"}})
            else:
                writer.execute("UPDATE books SET member='a'")
            result = reconcile(plan, locations, receipt)
            self.assertEqual(result["verdict"], "regression", result["reason"])
            self.assertEqual(result["checks"][0]["counts"]["relationships"], 1)
            self.assert_settlement(path, plan, locations, profile, writer)

    def assert_settlement(self, path, plan, locations, profile, writer):
        inventory = path.with_name("inventory.db")
        reserved = path.with_name("reserved.db")
        receipt_table = (
            "CREATE TABLE bisim_cutoff(cutoff text, operation text, admission_closed int, "
            "drained int, completed int)"
        )
        for store in (path, inventory, reserved):
            with closing(sqlite3.connect(store)) as db:
                db.execute(receipt_table)
                db.execute("INSERT INTO bisim_cutoff VALUES ('batch','return_copy',1,1,1)")
                if store != path:
                    db.execute("CREATE TABLE stock(tenant,branch,loan,available)")
                    db.execute("INSERT INTO stock VALUES ('sample','north',1,1)")
                db.commit()
        if profile == "mongodb":
            writer.books.update_one({}, {"$set": {"member": "A"}})
            writer.bisim_cutoff.insert_one(
                {
                    "cutoff": "batch",
                    "operation": "return_copy",
                    "admission_closed": 1,
                    "drained": 1,
                    "completed": 0,
                }
            )
        else:
            writer.execute("UPDATE books SET member='A'")
            writer.execute(receipt_table)
            writer.execute("INSERT INTO bisim_cutoff VALUES ('batch','return_copy',1,1,0)")
            if profile == "postgres":
                writer.execute("GRANT SELECT ON bisim_cutoff TO observer")
        locations.append((str(inventory), str(reserved)))
        stock = {"table": "stock", "fields": ["available"]}
        mapping = {
            "schema": "mapping/v1",
            "cardinality": "1:1",
            "key": ["tenant", "branch", "loan"],
            "source": stock,
            "target": stock,
            "types": ["integer"],
            "relationships": [],
        }
        plan["stores"].append(
            {"source": "sqlite", "target": "sqlite", "checks": {"before": mapping}}
        )
        missing = reconcile(plan, locations, review(plan, locations))
        self.assertEqual(missing["reason"], "missing_cutoff")
        plan["cutoff"] = {"token": "batch", "operations": ["return_copy"]}
        receipt = review(plan, locations)
        delayed = reconcile(plan, locations, receipt)
        self.assertEqual(delayed["reason"], "unsettled")
        self.assertEqual(delayed["checks"][1]["verdict"], "pass")
        if profile == "mongodb":
            writer.bisim_cutoff.update_one({}, {"$set": {"completed": 1}})
        else:
            writer.execute("UPDATE bisim_cutoff SET completed=1")
        self.assertEqual(reconcile(plan, locations, receipt)["verdict"], "pass")

    def test_mongodb(self):
        from bson import Decimal128
        from pymongo import MongoClient

        port, admin, secret = self.start("mongodb")
        with MongoClient(
            "127.0.0.1",
            port,
            username="root",
            password=admin,
            directConnection=True,
            serverSelectionTimeoutMS=2000,
        ) as client:
            wait_for(lambda: client.admin.command("ping"))
            client.admin.command(
                "replSetInitiate", {"_id": "rs", "members": [{"_id": 0, "host": "localhost:27017"}]}
            )
            db = client.synthetic
            wait_for(lambda: db.command("createUser", "observer", pwd=secret, roles=["read"]))
            db.loans.insert_many(
                [{"id": 1, "items": [1, 2, 1]}, {"id": 2, "items": None}, {"id": 3}]
            )
            with open_reader("mongodb", LOCATION) as reader:
                rows = sorted(reader.rows("loans", ["id", "items"]), key=lambda item: item["id"])
                self.assertEqual(
                    rows, [{"id": 1, "items": [1, 2, 1]}, {"id": 2, "items": None}, {"id": 3}]
                )
                db.loans.insert_one({"id": 4})
                self.assertEqual(len(list(reader.rows("loans", ["id"]))), 3)
            with open_reader("mongodb", LOCATION) as reader:
                self.assertEqual(len(list(reader.rows("loans", ["id"]))), 4)
            db.books.insert_one(
                {
                    "tenant": "sample",
                    "branch": "north",
                    "loan": 1,
                    "member": "A",
                    "fee": Decimal128("1.20"),
                    "amount": 42,
                    "currency": "USD",
                    "data_bin": b"binary",
                    "label": "e\u0301",
                    "ts": "2026-01-01T01:00:00+01:00",
                    "local_ts": "2026-01-01T00:00:00",
                    "children": [1, 2, 1],
                    "bag": [2, 1, 1],
                    "note": None,
                    "blank": "",
                }
            )
            self.assert_reconcile("mongodb", db)
            self.benchmark("mongodb", db)
