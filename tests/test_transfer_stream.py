"""Snapshot, change stream and reconciliation. Set BISIM_STREAM_E2E=1 for PostgreSQL 17."""

import os
import secrets
import sqlite3
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import psycopg
from psycopg import sql

from bisim import transfer_stream as stream
from bisim.repo_store import Denied
from bisim.transfer_postgres import IMAGE

LIVE = os.environ.get("BISIM_STREAM_E2E") == "1"
NASTY = '\'); DROP TABLE orders; -- \\N \t \n "\u00e1\u6f22\U0001f600" [integer]:1 null'


def _docker(*args):
    proc = subprocess.run(
        ["docker", *args], check=False, capture_output=True, text=True, timeout=60
    )
    if proc.returncode:
        raise RuntimeError("docker_failed")
    return proc.stdout.strip()


class Server:
    """One disposable PostgreSQL 17 server on a loopback port, shared by a test module."""

    def __init__(self):
        self.password = secrets.token_hex(16)
        self.container = _docker(
            *("run", "--rm", "--pull=never", "--detach", "--label=org.bisim.stream=1"),
            *("--publish=127.0.0.1::5432", "--memory=448m", "--cpus=2", "--log-driver=none"),
            "--tmpfs=/var/lib/postgresql/data:rw,nosuid,nodev,size=320m",
            f"--env=POSTGRES_PASSWORD={self.password}",
            *(IMAGE, "postgres", "-c", "wal_level=logical", "-c", "shared_buffers=24MB"),
            *("-c", "max_connections=60", "-c", "min_wal_size=32MB", "-c", "max_wal_size=64MB"),
            *("-c", "fsync=off", "-c", "max_replication_slots=12"),
        )
        try:
            port = _docker("port", self.container, "5432/tcp").rsplit(":", 1)[1]
            self.base = f"host=127.0.0.1 port={port} connect_timeout=5"
            for _ in range(120):
                try:
                    with self.admin() as db:
                        db.execute(
                            sql.SQL("CREATE ROLE writer LOGIN PASSWORD {}").format(self.password)
                        )
                    break
                except psycopg.OperationalError:
                    time.sleep(0.5)
            else:
                raise RuntimeError("database_start_failed")
        except BaseException:
            self.close()
            raise

    def dsn(self, database, role="postgres"):
        return f"{self.base} dbname={database} user={role} password={self.password}"

    def admin(self, database="postgres"):
        return psycopg.connect(self.dsn(database), autocommit=True)

    def create(self, database, script):
        with self.admin() as db:
            db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        with self.admin(database) as db:
            db.execute(script)
        return self.dsn(database)

    def drop(self, *databases):
        with self.admin() as db:
            for slot in db.execute("SELECT slot_name FROM pg_replication_slots").fetchall():
                db.execute("SELECT pg_drop_replication_slot(%s)", slot)
            for name in databases:
                db.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} (FORCE)").format(sql.Identifier(name))
                )

    def close(self):
        _docker("rm", "--force", self.container)


SERVER = None


def setUpModule():
    global SERVER
    if LIVE:
        SERVER = Server()
        unittest.addModuleCleanup(SERVER.close)


# --- pgoutput messages built by hand, following the PostgreSQL 17 protocol chapter ---


def _tuple(values):
    out = struct.pack("!h", len(values))
    for value in values:
        if value is None:
            out += b"n"
        elif value is Ellipsis:
            out += b"u"
        else:
            data = value.encode()
            out += b"t" + struct.pack("!i", len(data)) + data
    return out


def _begin(end, xid=7):
    return b"B" + struct.pack("!qqi", end - 8, 0, xid)


def _commit(end):
    return b"C" + struct.pack("!bqqq", 0, end - 8, end, 0)


def _relation(columns=(("id", 23), ("note", 25)), name="orders"):
    out = b"R" + struct.pack("!i", 5) + b"public\0" + name.encode() + b"\0f"
    out += struct.pack("!h", len(columns))
    for column, kind in columns:
        out += b"\1" + column.encode() + b"\0" + struct.pack("!ii", kind, -1)
    return out


def _change(kind, old=None, new=None):
    out = kind + struct.pack("!i", 5)
    if old is not None:
        out += b"O" + _tuple(old)
    if new is not None:
        out += b"N" + _tuple(new)
    return out


RELATIONS = {"public.orders": [("id", 23), ("note", 25)]}


class DecoderTests(unittest.TestCase):
    def decode(self, *messages):
        return stream.decode(messages, RELATIONS)

    def test_text_null_and_key_changes_survive_as_values(self):
        (tx,) = self.decode(
            _begin(100),
            _relation(),
            _change(b"I", new=("1", NASTY)),
            _change(b"U", old=("1", NASTY), new=("2", None)),
            _change(b"D", old=("2", None)),
            _commit(100),
        )
        self.assertEqual((tx.start, tx.end), (92, 100))
        self.assertEqual(
            tx.changes,
            [
                ("public.orders", None, {"id": "1", "note": NASTY}),
                ("public.orders", {"id": "1", "note": NASTY}, {"id": "2", "note": None}),
                ("public.orders", {"id": "2", "note": None}, None),
            ],
        )

    def test_unchanged_toast_takes_the_old_value_or_blocks(self):
        old = ("1", "large")
        (tx,) = self.decode(
            _begin(9), _relation(), _change(b"U", old=old, new=("2", ...)), _commit(9)
        )
        self.assertEqual(tx.changes[0][2], {"id": "2", "note": "large"})
        for broken in (
            _change(b"U", new=("2", ...)),
            _change(b"U", old=("1", ...), new=("2", ...)),
        ):
            with self.assertRaisesRegex(Denied, "unsupported_replica_identity"):
                self.decode(_begin(9), _relation(), broken, _commit(9))

    def test_drift_truncate_and_damage_block(self):
        insert = _change(b"I", new=("1", "a"))
        cases = {
            "unsupported_truncate": [_begin(9), b"T" + struct.pack("!ibi", 1, 0, 5), _commit(9)],
            "schema_drift": [_begin(9), _relation((("id", 20), ("note", 25))), _commit(9)],
            "schema_drift ": [_begin(9), _relation(name="other"), _commit(9)],
            "invalid_stream": [_begin(9), _relation(), insert],
            "invalid_stream ": [_relation(), insert, _commit(9)],
            "invalid_stream  ": [_begin(9), insert, _commit(9)],
            "invalid_stream   ": [_begin(9), _relation(), insert[:-1], _commit(9)],
            "invalid_stream    ": [_begin(9), _relation(), insert + b"x", _commit(9)],
            "invalid_stream     ": [_begin(9), _commit(9), _begin(9), _commit(9)],
            "invalid_stream      ": [b"?"],
        }
        for code, messages in cases.items():
            with self.subTest(code=code), self.assertRaisesRegex(Denied, f"^{code.strip()}$"):
                self.decode(*messages)


class PlanTests(unittest.TestCase):
    def setUp(self):
        table = {"source": "public.a", "target": "public.b", "columns": {"id": "key", "x": "y"}}
        self.plan = {"tables": [table], "excluded": ["public.log"]}

    def test_a_plan_inverts_back_to_itself(self):
        stream.validate_plan(self.plan)
        inverse = stream.invert_plan(self.plan, excluded=["public.log"])
        self.assertEqual(inverse["tables"][0]["columns"], {"key": "id", "y": "x"})
        self.assertEqual(stream.invert_plan(inverse, excluded=["public.log"]), self.plan)

    def test_ambiguous_or_unsafe_plans_are_refused(self):
        table = self.plan["tables"][0]
        for broken in (
            {},
            {"tables": [], "excluded": []},
            {"tables": [table, table], "excluded": []},
            {"tables": [{**table, "columns": {"id": "k", "x": "k"}}], "excluded": []},
            {"tables": [{**table, "source": 'public.a"; DROP'}], "excluded": []},
            {"tables": [{**table, "source": "a"}], "excluded": []},
            {"tables": [{**table, "sql": "SELECT 1"}], "excluded": []},
            {"tables": [table], "excluded": ["public.a"]},
        ):
            with self.subTest(plan=broken), self.assertRaisesRegex(Denied, "invalid_plan"):
                stream.validate_plan(broken)

    def test_only_listed_versions_qualify(self):
        stream.require_version(170004)
        for version in (160009, 180000, 90600):
            with self.assertRaisesRegex(Denied, "unsupported_version"):
                stream.require_version(version)


LITE = """
CREATE TABLE customers(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);
CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL
  REFERENCES customers(id), note TEXT, amount REAL, payload BLOB);
INSERT INTO customers VALUES (1,'ada'),(40,'bob');
DELETE FROM customers WHERE id=40;
INSERT INTO orders VALUES (1,1,'one',1.5,x'00ff'),(2,1,NULL,2.0,NULL),(7,1,'x',0.1,x'');
"""
LITE_PLAN = {
    "tables": [
        {
            "source": "main.customers",
            "target": "public.people",
            "columns": {"id": "id", "name": "n"},
        },
        {
            "source": "main.orders",
            "target": "public.purchases",
            "columns": {
                "id": "id",
                "customer_id": "person",
                "note": "memo",
                "amount": "amount",
                "payload": "payload",
            },
        },
    ],
    "excluded": [],
}


class SqliteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.live = Path(folder.name, "live.db")
        self.copy = Path(folder.name, "copy.db")
        self.writer = sqlite3.connect(self.live)
        self.addCleanup(lambda: self.writer.close())
        self.writer.executescript(LITE)

    def test_online_backup_ignores_uncommitted_and_later_writes(self):
        self.writer.execute("PRAGMA journal_mode=WAL")
        self.writer.execute("INSERT INTO orders VALUES (8,1,'open',1,NULL)")
        first = stream.sqlite_backup(self.live, self.copy)
        self.writer.commit()
        with sqlite3.connect(self.copy) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM orders").fetchone(), (3,))
        db.close()
        self.assertRegex(first, "^[0-9a-f]{64}$")
        self.assertNotEqual(first, stream.sqlite_backup(self.live, self.copy))

    def test_freeze_rejects_every_write_and_survives_reconnection(self):
        tables = ["main.customers", "main.orders"]
        self.assertFalse(stream.sqlite_frozen(self.live, tables))
        stream.sqlite_freeze(self.live, tables)
        stream.sqlite_freeze(self.live, tables)
        self.assertTrue(stream.sqlite_frozen(self.live, tables))
        self.writer.close()
        self.writer = sqlite3.connect(self.live)
        for statement in (
            "INSERT INTO orders VALUES (9,1,'late',1,NULL)",
            "REPLACE INTO orders VALUES (1,1,'late',1,NULL)",
            "UPDATE orders SET note='late'",
            "DELETE FROM orders",
        ):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "bisim_fenced"):
                self.writer.execute(statement)
        self.writer.rollback()
        stream.sqlite_thaw(self.live, tables)
        self.writer.execute("UPDATE orders SET note='again'")


SOURCE = """
CREATE TABLE customers(id serial PRIMARY KEY, name text NOT NULL);
CREATE TABLE orders(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  customer_id int NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  note text, amount numeric(12,2), payload bytea, tags text[], at timestamptz);
CREATE TABLE stock(shop int, code text, qty int NOT NULL, PRIMARY KEY (shop, code));
ALTER TABLE customers REPLICA IDENTITY FULL;
ALTER TABLE orders REPLICA IDENTITY FULL;
ALTER TABLE stock REPLICA IDENTITY FULL;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO writer;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO writer;
INSERT INTO customers(name) SELECT 'c' || i FROM generate_series(1, 12) i;
INSERT INTO orders(customer_id, note, amount, payload, tags, at)
  SELECT 1 + i % 12, 'n' || i, i / 4.0, decode('00ff', 'hex'), ARRAY['a,b','"'], now()
  FROM generate_series(1, 30) i;
INSERT INTO stock SELECT i % 3, 'k' || i, i FROM generate_series(1, 25) i;
"""
TARGET = """
CREATE SCHEMA shop;
CREATE TABLE shop.people(person int GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, label text NOT NULL);
CREATE TABLE shop.purchases(
  number bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  person int NOT NULL REFERENCES shop.people(person) ON DELETE CASCADE,
  memo text, amount numeric(12,2), payload bytea, tags text[], at timestamptz);
CREATE TABLE shop.stock(shop int, code text, qty bigint NOT NULL, PRIMARY KEY (shop, code));
ALTER TABLE shop.people REPLICA IDENTITY FULL;
ALTER TABLE shop.purchases REPLICA IDENTITY FULL;
ALTER TABLE shop.stock REPLICA IDENTITY FULL;
GRANT USAGE ON SCHEMA shop TO writer;
"""
PLAN = {
    "tables": [
        {
            "source": "public.customers",
            "target": "shop.people",
            "columns": {"id": "person", "name": "label"},
        },
        {
            "source": "public.orders",
            "target": "shop.purchases",
            "columns": {
                "id": "number",
                "customer_id": "person",
                "note": "memo",
                "amount": "amount",
                "payload": "payload",
                "tags": "tags",
                "at": "at",
            },
        },
        {
            "source": "public.stock",
            "target": "shop.stock",
            "columns": {"shop": "shop", "code": "code", "qty": "qty"},
        },
    ],
    "excluded": [],
}


class Interrupted(Exception):
    pass


class Live(unittest.TestCase):
    """Two fresh databases in the shared server."""

    source, target, plan = SOURCE, TARGET, PLAN

    def setUp(self):
        self.old = SERVER.create("old_app", self.source)
        self.addCleanup(SERVER.drop, "old_app", "new_app")
        self.new = SERVER.create("new_app", self.target)
        self.db = SERVER.admin("old_app")
        self.addCleanup(self.db.close)
        self.out = SERVER.admin("new_app")
        self.addCleanup(self.out.close)

    def open(self, **options):
        options = {"name": "move", "writer": "writer", "batch": 7, **options}
        transfer = stream.Stream(self.old, self.new, options.pop("plan", self.plan), **options)
        self.addCleanup(transfer.close)
        return transfer

    def interrupt(self, stage, after=1, action=lambda: None):
        seen = []

        def hook(found):
            if found == stage:
                seen.append(found)
                if len(seen) == after:
                    action()
                    raise Interrupted

        return hook

    def writer(self, database="old_app"):
        db = psycopg.connect(SERVER.dsn(database, "writer"), autocommit=True)
        self.addCleanup(db.close)
        return db

    def finish(self, transfer):
        transfer.fence()
        transfer.drain()
        report = transfer.reconcile()
        self.assertTrue(report["pass"], report)
        return report

    def blocked(self, code, call):
        with self.assertRaisesRegex(Denied, f"^{code}$"):
            call()


@unittest.skipUnless(LIVE, "set BISIM_STREAM_E2E=1")
class StreamTests(Live):
    def test_snapshot_and_changes_meet_without_gap_or_overlap(self):
        writer = self.writer()
        batches = []

        def during(stage):
            if stage == "copied":  # Committed while later ranges are still being read.
                batches.append(stage)
                writer.execute(
                    "INSERT INTO orders(customer_id, note) VALUES (1, %s)", (f"w{len(batches)}",)
                )
                writer.execute("UPDATE stock SET qty=qty+1 WHERE code='k24'")

        move = self.open(hook=during)
        self.assertEqual(move.start()["status"], "streaming")
        self.assertGreater(len(batches), 8)
        copied = self.out.execute("SELECT count(*) FROM shop.purchases").fetchone()[0]
        self.assertEqual(copied, 30)  # The snapshot, not the later writes.
        writer.execute("UPDATE orders SET note=%s, payload=NULL WHERE id=3", (NASTY,))
        writer.execute("UPDATE orders SET note=%s WHERE id=4", ("x" * 9000,))
        writer.execute(
            "UPDATE orders SET note=(SELECT string_agg(md5(i::text), '') FROM"
            " generate_series(1, 2000) i) WHERE id=5"
        )
        writer.execute("UPDATE orders SET amount=9.5 WHERE id=5")  # Unchanged TOAST value.
        writer.execute("UPDATE stock SET code='moved', shop=9 WHERE code='k1'")
        writer.execute("DELETE FROM customers WHERE id=2")  # Cascades to orders.
        self.finish(move)
        memo = self.out.execute("SELECT memo FROM shop.purchases WHERE number=3").fetchone()[0]
        self.assertEqual(memo, NASTY)
        move.enable_writes()
        new = self.writer("new_app")
        new.execute("INSERT INTO shop.purchases(person, memo) VALUES (1, 'first')")

    def test_overlapping_transactions_apply_in_commit_order(self):
        move = self.open()
        move.start()
        first, second = self.writer(), self.writer()
        first.autocommit = False
        first.execute("UPDATE stock SET qty=100 WHERE code='k2'")
        second.execute("UPDATE stock SET qty=200 WHERE code='k3'")
        self.assertEqual(move.drain()["applied"], 1)
        first.execute("UPDATE stock SET qty=qty+1 WHERE code='k3'")  # Sees the later commit.
        first.commit()
        self.assertEqual(move.drain()["applied"], 1)
        rows = self.out.execute("SELECT qty FROM shop.stock WHERE code IN ('k2','k3') ORDER BY 1")
        self.assertEqual(rows.fetchall(), [(100,), (201,)])
        self.finish(move)

    def test_redelivery_after_a_lost_acknowledgement_changes_nothing(self):
        self.open().start()
        self.writer().execute("INSERT INTO orders(customer_id, note) VALUES (1, 'once')")
        with self.assertRaises(Interrupted):
            self.open(hook=self.interrupt("applied")).drain()
        again = self.open()
        before = again.status()["position"]
        result = again.drain()
        self.assertEqual((result["applied"], result["skipped"]), (0, 1))
        self.assertGreaterEqual(again.status()["position"], before)
        self.assertEqual(again.drain()["skipped"], 0)  # Now the source knows.
        once = "SELECT count(*) FROM shop.purchases WHERE memo='once'"
        self.assertEqual(self.out.execute(once).fetchone(), (1,))
        self.finish(again)

    def test_an_interrupted_apply_keeps_neither_rows_nor_offset(self):
        move = self.open()
        move.start()
        before = move.status()["position"]
        self.writer().execute("INSERT INTO orders(customer_id, note) VALUES (1, 'whole')")
        with patch.object(move, "_set", side_effect=Interrupted), self.assertRaises(Interrupted):
            move.apply()
        self.assertEqual(move.status()["position"], before)
        query = "SELECT count(*) FROM shop.purchases WHERE memo='whole'"
        self.assertEqual(self.out.execute(query).fetchone(), (0,))
        self.finish(move)
        self.assertEqual(self.out.execute(query).fetchone(), (1,))

    def test_an_interrupted_copy_resumes_after_its_last_batch(self):
        writer = self.writer()

        def changes():
            # One change per region: already copied, not yet copied, and across both.
            writer.execute("UPDATE customers SET name='late' WHERE id IN (1, 12)")
            writer.execute("DELETE FROM customers WHERE id=3")
            writer.execute("UPDATE stock SET shop=7, code='jump' WHERE code='k5'")
            writer.execute("INSERT INTO orders(customer_id, note) VALUES (1, 'between')")

        with self.assertRaises(Interrupted):
            self.open(hook=self.interrupt("copied", 4, changes)).start()
        rows = "SELECT relation, copied FROM bisim_stream.progress ORDER BY relation"
        before = dict(self.out.execute(rows).fetchall())
        self.assertEqual(before, {"shop.people": 12, "shop.purchases": 14})
        self.blocked("not_ready", self.open().apply)
        batches = []
        again = self.open(hook=batches.append)
        again.start()
        after = dict(self.out.execute(rows).fetchall())
        self.assertEqual(after["shop.people"], 12)  # Finished ranges are not read again.
        self.assertLess(batches.count("copied"), 9)
        self.finish(again)

    def test_a_crash_before_the_first_batch_starts_cleanly(self):
        with self.assertRaises(Interrupted):
            self.open(hook=self.interrupt("snapshot")).start()
        move = self.open()
        self.assertEqual(move.start()["generation"], 1)
        self.finish(move)

    def test_history_gaps_block_until_an_explicit_reseed(self):
        def advance(slot):
            self.writer().execute("INSERT INTO orders(customer_id, note) VALUES (1, 'lost')")
            self.db.execute("SELECT pg_replication_slot_advance(%s, pg_current_wal_lsn())", (slot,))

        def remove(slot):
            self.db.execute("SELECT pg_drop_replication_slot(%s)", (slot,))

        def expire(slot):
            self.db.execute("ALTER SYSTEM SET max_slot_wal_keep_size='1MB'")
            self.db.execute("SELECT pg_reload_conf()")
            try:
                for _ in range(8):
                    self.db.execute("SELECT pg_logical_emit_message(true, 'fill', 'x')")
                    self.db.execute("SELECT pg_switch_wal()")
                    self.db.execute("CHECKPOINT")
                status = self.db.execute("SELECT wal_status FROM pg_replication_slots").fetchone()
                self.assertEqual(status, ("lost",))
            finally:
                self.db.execute("ALTER SYSTEM RESET max_slot_wal_keep_size")
                self.db.execute("SELECT pg_reload_conf()")

        move = self.open()
        move.start()
        for generation, damage in enumerate((advance, remove, expire), 1):
            with self.subTest(damage=damage.__name__):
                damage(f"bisim_move_{generation}")
                self.blocked("history_gap", move.apply)
                self.assertEqual(move.status()["status"], "blocked")
                for call in (self.open().start, self.open().drain, move.reconcile):
                    self.blocked("history_gap", call)
                self.blocked("history_gap", move.enable_writes)
                self.assertEqual(move.reseed()["generation"], generation + 1)
        move.fence()
        remove(f"bisim_move_{generation + 1}")
        self.blocked("history_gap", move.drain)
        move.unfence()  # A broken stream cannot keep its source closed.
        self.writer().execute("INSERT INTO stock VALUES (1, 'reopened', 1)")
        move.reseed()
        self.finish(move)

    def test_schema_drift_blocks_before_the_next_batch(self):
        move = self.open()
        for statement in (
            "ALTER TABLE orders ADD extra int",
            "ALTER TABLE orders ALTER amount TYPE numeric(14,2)",
            "CREATE TABLE surprise(id int PRIMARY KEY)",
            "ALTER TABLE stock REPLICA IDENTITY DEFAULT",
        ):
            with self.subTest(statement=statement):
                move.start()
                self.db.execute(statement)
                self.writer().execute("INSERT INTO orders(customer_id) VALUES (1)")
                before = self.out.execute("SELECT count(*) FROM shop.purchases").fetchone()
                self.blocked("schema_drift", move.apply)
                self.db.execute(
                    "ALTER TABLE orders DROP COLUMN IF EXISTS extra,"
                    " ALTER amount TYPE numeric(12,2);"
                    "DROP TABLE IF EXISTS surprise; ALTER TABLE stock REPLICA IDENTITY FULL"
                )
                self.blocked("schema_drift", move.apply)  # Undoing the change is not enough.
                after = self.out.execute("SELECT count(*) FROM shop.purchases").fetchone()
                self.assertEqual(before, after)
                move.reseed()

    def test_schema_drift_blocks_between_copy_batches(self):
        def drift():
            self.out.execute("ALTER TABLE shop.stock ADD extra int")

        with self.assertRaises(Interrupted):
            self.open(hook=self.interrupt("copied", 2, drift)).start()
        self.blocked("schema_drift", self.open().start)

    def test_a_truncate_blocks_the_stream(self):
        move = self.open()
        move.start()
        self.db.execute("TRUNCATE stock")
        self.blocked("unsupported_truncate", move.apply)
        self.assertEqual(move.reseed()["status"], "streaming")
        self.finish(move)

    def test_unsupported_sources_have_distinct_refusals(self):
        cases = {
            "unsupported_no_primary_key": "CREATE TABLE x(id int)",
            "unsupported_unlogged": "CREATE UNLOGGED TABLE x(id int PRIMARY KEY)",
            "unsupported_partitioned": "CREATE TABLE x(id int PRIMARY KEY) PARTITION BY HASH(id)",
            "unsupported_view": "CREATE VIEW x AS SELECT 1 AS id",
            "unsupported_replica_identity": "CREATE TABLE x(id int PRIMARY KEY)",
            "unsupported_generated_column": "CREATE TABLE x(id int PRIMARY KEY, n int"
            " GENERATED ALWAYS AS (id * 2) STORED)",
            "unsupported_large_object": "CREATE TABLE x(id int PRIMARY KEY, body oid)",
        }
        self.out.execute("CREATE TABLE shop.x(id int PRIMARY KEY)")
        extra = {"source": "public.x", "target": "shop.x", "columns": {"id": "id"}}
        plan = {"tables": [*PLAN["tables"], extra], "excluded": []}
        for code, statement in cases.items():
            with self.subTest(code=code):
                self.db.execute(statement)
                self.blocked(code, self.open(plan=plan, name="x").start)
                kind = "VIEW" if "VIEW" in statement else "TABLE"
                self.db.execute(f"DROP {kind} x")
        self.db.execute("CREATE TABLE x(id int PRIMARY KEY)")
        self.blocked("unreviewed_object", self.open().start)
        self.assertEqual(
            self.open(plan={**PLAN, "excluded": ["public.x"]}).start()["status"], "streaming"
        )
        self.db.execute("SELECT lo_create(0)")
        self.blocked("schema_drift", self.open(plan={**PLAN, "excluded": ["public.x"]}).apply)
        self.blocked("unsupported_large_object", self.open(name="other").start)

    def test_generated_keys_continue_above_gaps_and_unused_values(self):
        writer = self.writer()
        self.db.execute("SELECT setval('customers_id_seq', 900)")
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            writer.execute("INSERT INTO orders(customer_id) VALUES (77)")  # Burns order id 31.
        move = self.open()
        move.start()
        self.db.execute(
            "INSERT INTO orders(id, customer_id) OVERRIDING SYSTEM VALUE VALUES (4000, 1)"
        )
        report = self.finish(move)
        self.assertEqual(
            report["sequences"], {"shop.people.person": 900, "shop.purchases.number": 4000}
        )
        move.enable_writes()
        new = self.writer("new_app")
        person = new.execute("INSERT INTO shop.people(label) VALUES ('p') RETURNING person")
        self.assertEqual(person.fetchone(), (901,))
        number = new.execute("INSERT INTO shop.purchases(person) VALUES (1) RETURNING number")
        self.assertEqual(number.fetchone(), (4001,))

    def test_lag_is_reported_and_the_retention_limit_blocks(self):
        move = self.open()
        move.start()
        before = move.monitor()
        self.assertTrue(before["within_limit"])
        self.writer().execute(
            "INSERT INTO orders(customer_id, note) SELECT 1, repeat(md5(i::text), 20)"
            " FROM generate_series(1, 3000) i"
        )
        after = move.monitor()
        self.assertGreater(after["lag_bytes"], before["lag_bytes"] + 2**20)
        tight = self.open(max_retained=2**20)
        self.assertFalse(tight.monitor()["within_limit"])
        self.blocked("retention_limit", tight.apply)
        move.drain()  # A reviewed larger limit continues without a reseed.
        self.finish(move)

    def test_writes_stay_closed_until_every_comparison_passes_at_the_fence(self):
        move = self.open()
        move.start()
        new = self.writer("new_app")
        insert = "INSERT INTO shop.stock VALUES (50, 'early', 1)"
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            new.execute(insert)
        with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
            self.out.execute(insert)  # Even the owner is rejected.
        self.blocked("reconciliation_required", move.enable_writes)
        self.blocked("not_fenced", move.reconcile)
        self.writer().execute("INSERT INTO stock VALUES (1, 'tail', 1)")
        move.fence()
        self.blocked("not_drained", move.reconcile)
        move.drain()

        def tamper(*statements):
            with self.out.transaction():
                self.out.execute("SET LOCAL session_replication_role=replica")
                for statement in statements:
                    self.out.execute(statement)

        for damage, repair, part, name in (
            (
                "UPDATE shop.people SET label='other' WHERE person=1",
                "UPDATE shop.people SET label='c1' WHERE person=1",
                "rows",
                "shop.people",
            ),
            (
                "INSERT INTO shop.stock VALUES (60, 'extra', 0)",
                "DELETE FROM shop.stock WHERE shop=60",
                "aggregates",
                "shop.stock",
            ),
            (
                "DELETE FROM shop.people WHERE person=1",
                "INSERT INTO shop.people VALUES (1, 'c1')",
                "relations",
                "shop.purchases(person)",
            ),
        ):
            with self.subTest(part=part):
                tamper(damage)
                report = move.reconcile()
                self.assertFalse(report["pass"])
                self.assertFalse(report[part][name]["pass"])
                self.blocked("reconciliation_required", move.enable_writes)
                tamper(repair)
        self.assertTrue(move.reconcile()["pass"])
        first = move.enable_writes()
        self.assertEqual(first, {"epoch": 2, "repeated": False})
        self.assertEqual(move.enable_writes(), {"epoch": 2, "repeated": True})
        new.execute(insert)
        for call in (move.apply, move.reseed, move.unfence):
            self.blocked("writes_enabled", call)
        self.assertEqual(stream.authority(self.old), {"epoch": 2, "writable": False})
        self.assertEqual(stream.authority(self.new), {"epoch": 2, "writable": True})

    def test_the_fence_waits_for_admitted_writes_and_rejects_the_rest(self):
        move = self.open()
        move.start()
        admitted, stale = self.writer(), self.writer()
        admitted.autocommit = stale.autocommit = False
        stale.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        stale.execute("SELECT count(*) FROM stock")
        admitted.execute("INSERT INTO stock VALUES (1, 'admitted', 1)")
        fencer = threading.Thread(target=move.fence)
        fencer.start()
        time.sleep(0.5)
        self.assertTrue(fencer.is_alive())
        admitted.commit()
        fencer.join(20)
        self.assertFalse(fencer.is_alive())
        with self.assertRaises(psycopg.Error):
            stale.execute("INSERT INTO stock VALUES (1, 'stale', 1)")
        stale.rollback()
        with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
            self.db.execute("INSERT INTO stock VALUES (1, 'owner', 1)")
        move.drain()
        self.assertTrue(move.reconcile()["pass"])
        found = self.out.execute("SELECT count(*) FROM shop.stock WHERE code='admitted'")
        self.assertEqual(found.fetchone(), (1,))
        move.unfence()
        self.writer().execute("INSERT INTO stock VALUES (1, 'reopened', 1)")
        self.blocked("reconciliation_required", move.enable_writes)

    def test_the_inverse_stream_needs_two_closed_and_equal_sides(self):
        move = self.open()
        move.start()
        back = stream.Stream(
            self.new, self.old, stream.invert_plan(PLAN), name="back", writer="writer", batch=7
        )
        self.addCleanup(back.close)
        self.blocked("not_fenced", back.start_inverse)
        self.writer().execute("INSERT INTO stock VALUES (1, 'unsent', 1)")
        move.fence()
        self.blocked("seed_mismatch", back.start_inverse)
        self.finish(move)
        self.assertEqual(back.start_inverse()["status"], "streaming")
        self.blocked("seeded_stream", back.reseed)  # It would empty the old database.
        # An aborted switch discards the journal and can prepare another one.
        back.retire()
        move.unfence()
        self.writer().execute("INSERT INTO stock VALUES (1, 'second try', 1)")
        self.finish(move)
        self.assertEqual(back.start_inverse()["generation"], 2)
        move.enable_writes()
        self.writer("new_app").execute("INSERT INTO shop.purchases(person, memo) VALUES (1,'n')")
        self.finish(back)
        back.enable_writes()
        row = self.db.execute("SELECT id FROM orders WHERE note='n'").fetchone()
        self.assertEqual(row, (31,))


@unittest.skipUnless(LIVE, "set BISIM_STREAM_E2E=1")
class SqliteLiveTests(Live):
    source = "SELECT 1"
    target = """
    CREATE TABLE people(id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, n text NOT NULL);
    CREATE TABLE purchases(id bigserial PRIMARY KEY, person bigint NOT NULL REFERENCES people(id),
      memo text, amount double precision, payload bytea);
    """

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.live = Path(folder.name, "live.db")
        self.copy = Path(folder.name, "copy.db")
        self.lite = sqlite3.connect(self.live, isolation_level=None)
        self.addCleanup(self.lite.close)
        self.lite.executescript(LITE)

    def open(self, **options):
        options = {"name": "lite", "writer": "writer", "batch": 2, **options}
        transfer = stream.SqliteTransfer(self.live, self.copy, self.new, LITE_PLAN, **options)
        self.addCleanup(transfer.close)
        return transfer

    def test_a_second_reconciliation_catches_writes_made_after_the_backup(self):
        with self.assertRaises(Interrupted):
            self.open(hook=self.interrupt("copied")).start()
        move = self.open()
        move.start()
        self.lite.execute("INSERT INTO orders VALUES (8,1,'after backup',3,NULL)")
        self.lite.execute("UPDATE orders SET note='edited' WHERE id=2")
        self.lite.execute("DELETE FROM orders WHERE id=7")
        self.blocked("not_fenced", move.drain)
        move.fence()
        with self.assertRaises(sqlite3.IntegrityError):
            self.lite.execute("INSERT INTO orders VALUES (9,1,'too late',3,NULL)")
        self.blocked("not_drained", move.reconcile)
        self.assertEqual(move.drain()["applied"], 3)
        report = move.reconcile()
        self.assertTrue(report["pass"], report)
        # AUTOINCREMENT already used 40 before that customer was deleted.
        self.assertEqual(report["sequences"], {"public.people.id": 40, "public.purchases.id": 8})
        move.enable_writes()
        new = self.writer("new_app")
        row = new.execute("INSERT INTO people(n) VALUES ('next') RETURNING id").fetchone()
        self.assertEqual(row, (41,))

    def test_a_replaced_backup_or_changed_schema_cannot_resume(self):
        with self.assertRaises(Interrupted):
            self.open(hook=self.interrupt("copied")).start()
        self.lite.execute("INSERT INTO orders VALUES (8,1,'other',3,NULL)")
        stream.sqlite_backup(self.live, self.copy)
        self.blocked("history_gap", self.open().start)
        move = self.open()
        move.reseed()
        self.lite.execute("ALTER TABLE orders ADD extra TEXT")
        move.fence()
        self.blocked("schema_drift", move.drain)


if __name__ == "__main__":
    unittest.main()
