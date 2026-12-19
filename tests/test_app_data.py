"""Application data: inference, delivered schema and importer, four-way diagnosis, recovery.

Browser journeys run with BISIM_PILOT_E2E=1. PostgreSQL 17 installation runs with
BISIM_DATA_E2E=1. All data is synthetic.
"""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from bisim import app_data as ad
from bisim import pilot_journeys as pj

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "examples" / "bookmarks" / "express"
CANDIDATE = ROOT / "examples" / "bookmarks" / "flask"
SINCE = "2026-01-01T00:00:00Z"

SHOP = """
CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL);
CREATE TABLE orders(id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL
  REFERENCES users(id) ON DELETE CASCADE, total NUMERIC(10,2) NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'paid')),
  paid INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE lines(order_id INTEGER NOT NULL, sku TEXT NOT NULL, PRIMARY KEY(order_id, sku));
CREATE INDEX orders_owner ON orders(owner_id);
CREATE TABLE sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
INSERT INTO users VALUES (1, 'ana', 'aa11'), (2, 'ben', 'bb22');
INSERT INTO orders VALUES (1, 1, 19.99, 'open', 0, '2024-03-02T09:00:00Z'),
  (4, 2, 1.5, 'paid', 1, '2024-03-02T23:30:00Z'), (9, 1, 3, 'open', 0, '2024-01-01T00:00:00Z');
DELETE FROM orders WHERE id = 9;
INSERT INTO lines VALUES (1, 'pen'), (4, 'ink'), (77, 'lost');
"""


def make_db(path, script=SHOP):
    db = sqlite3.connect(path)
    db.executescript(script)
    db.commit()
    db.close()
    return Path(path)


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bisim-data-test-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.src = make_db(self.tmp / "src.sqlite")
        self.schema = ad.infer(self.src)


class InferenceTests(Scratch):
    def test_declared_evidence(self):
        orders = self.schema["tables"]["orders"]
        self.assertEqual(orders["primary_key"], ["id"])
        self.assertTrue(orders["autoincrement"] and orders["generated_key"])
        self.assertEqual(orders["foreign_keys"][0]["on_delete"], "CASCADE")
        self.assertEqual(orders["foreign_keys"][0]["references"], ["id"])
        self.assertEqual(orders["checks"], ["status IN ('open', 'paid')"])
        self.assertEqual(
            orders["indexes"], [{"name": "orders_owner", "columns": ["owner_id"], "unique": False}]
        )
        total = next(c for c in orders["columns"] if c["name"] == "total")
        self.assertEqual((total["class"], total["default"]), ("numeric(10,2)", "0"))
        self.assertEqual(self.schema["tables"]["users"]["unique"], [["username"]])
        self.assertFalse(self.schema["tables"]["users"]["autoincrement"])
        self.assertEqual(self.schema["tables"]["lines"]["primary_key"], ["order_id", "sku"])
        self.assertEqual(self.schema["observed"]["sequences"], {"orders": 9})

    def test_inference_is_separate_from_evidence(self):
        inferred = self.schema["inferred"]
        self.assertEqual(inferred["kinds"]["orders.created_at"], "timestamp_utc")
        self.assertEqual(inferred["kinds"]["orders.paid"], "flag")
        self.assertEqual(inferred["kinds"]["users.password_hash"], "credential_hash")
        self.assertEqual(inferred["session_tables"], ["sessions"])
        self.assertEqual(inferred["owners"], {"orders": "owner_id", "sessions": "user_id"})
        relations = {r["from"]: r for r in inferred["relationships"]}
        self.assertEqual(relations["orders.owner_id"]["basis"], "declared")
        self.assertEqual(relations["lines.order_id"]["basis"], "name_and_values")
        self.assertEqual(relations["lines.order_id"]["orphans"], 1)
        # An inferred relationship never becomes an installed constraint.
        self.assertEqual(self.schema["tables"]["lines"]["foreign_keys"], [])

    def test_projection_is_read_only_ordered_and_deterministic(self):
        before = hashlib.sha256(self.src.read_bytes()).hexdigest()
        first = ad.project(self.src)
        self.assertEqual(first, ad.project(self.src, self.schema))
        self.assertEqual([r["id"] for r in first["tables"]["orders"]], [1, 4])
        self.assertEqual(first["sequences"], {"orders": 9})
        self.assertEqual(hashlib.sha256(self.src.read_bytes()).hexdigest(), before)
        with self.assertRaises(ad.DataError):
            ad.project(self.tmp / "missing.sqlite")

    def test_normalization_hides_only_run_values(self):
        state = {
            "projection": {
                "tables": {
                    "t": [
                        {
                            "at": "2026-12-18T10:00:00Z",
                            "seed": "2024-03-02T09:00:00Z",
                            "token": "0123456789abcdef0123456789abcdef",
                            "hash": "ab" * 32,
                            "local": "2026-12-18 10:00:00+0200",
                            "key": "form:" + "1" * 8 + "-1111-1111-1111-" + "1" * 12,
                        },
                    ]
                }
            }
        }
        row = ad.normalize_state(state, SINCE)["projection"]["tables"]["t"][0]
        self.assertEqual(row["at"], "<now>")
        self.assertEqual(row["seed"], "2024-03-02T09:00:00Z")
        self.assertEqual(row["token"], "<random>")
        self.assertEqual(row["hash"], "ab" * 32, "credential hashes stay visible")
        self.assertEqual(row["local"], "2026-12-18 10:00:00+0200", "timezone faults stay visible")
        self.assertEqual(row["key"], "form:<random>")


class InstallTests(Scratch):
    def test_sqlite_round_trip_with_data_cascade_and_first_insertion(self):
        target = self.tmp / "blank.sqlite"
        result = ad.install(self.schema, "sqlite", target, rows=ad.project(self.src))
        self.assertTrue(result["matches"], result)
        self.assertEqual(result["sequences"], {"orders": 9})
        db = sqlite3.connect(target)
        db.execute("PRAGMA foreign_keys = ON")
        new = db.execute("INSERT INTO orders(owner_id, created_at) VALUES (2, 'x')").lastrowid
        self.assertEqual(new, 10, "first insertion continues after deleted history")
        row = db.execute("SELECT total, status, paid FROM orders WHERE id = 10").fetchone()
        self.assertEqual(row, (0, "open", 0), "defaults installed")
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("INSERT INTO orders(owner_id, status, created_at) VALUES (2, 'bad', 'x')")
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("INSERT INTO users(username, password_hash) VALUES ('ana', 'x')")
        db.execute("DELETE FROM users WHERE id = 1")
        self.assertEqual(
            db.execute("SELECT COUNT(*) FROM orders WHERE owner_id = 1").fetchone(),
            (0,),
            "ON DELETE CASCADE installed",
        )
        db.close()

    def test_blank_storage_only_and_differences_are_reported(self):
        with self.assertRaises(ad.DataError):
            ad.install(self.schema, "sqlite", self.src)
        broken = json.loads(json.dumps(self.schema))
        expected = ad.shape(broken)
        broken["tables"]["orders"]["columns"][2]["default"] = None
        found = ad.install(broken, "sqlite", self.tmp / "b.sqlite")
        self.assertTrue(found["matches"])
        self.assertTrue(ad._differences(expected, ad.shape(ad.infer(self.tmp / "b.sqlite"))))
        with self.assertRaises(ad.DataError):
            ad.ddl(self.schema, "oracle")

    def test_postgres_types_follow_inference(self):
        text = "\n".join(ad.ddl(self.schema, "postgres"))
        self.assertIn('"created_at" timestamptz NOT NULL', text)
        self.assertIn('"total" numeric(10,2) NOT NULL DEFAULT 0', text)
        self.assertIn('"id" bigint GENERATED BY DEFAULT AS IDENTITY', text)
        self.assertIn("ON DELETE CASCADE", text)
        self.assertIn('CREATE INDEX "orders_owner" ON "orders" ("owner_id")', text)


class MigratorTests(Scratch):
    def migrate(self, *flags, fault="", source=None, target="dst.sqlite"):
        script = self.tmp / "import_data.py"
        script.write_text(ad.migrator_source(self.schema, fault=fault), encoding="utf8")
        out = self.tmp / target
        args = {"dry_run": "--dry-run" in flags, "reset_sessions": "--reset-sessions" in flags}
        return ad.run_migrator(script, source or self.src, out, **args), out

    def test_standalone_stdlib_script(self):
        text = ad.migrator_source(self.schema)
        imports = {line.split()[1] for line in text.splitlines() if line.startswith("import ")}
        self.assertLessEqual(imports, {"argparse", "json", "os", "sqlite3", "sys"})
        self.assertNotIn("bisim", text.lower().replace("bisim_", ""))
        script = self.tmp / "import_data.py"
        script.write_text(text, encoding="utf8")
        done = subprocess.run(
            [sys.executable, "-I", str(script), "--help"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 0)
        self.assertIn("--dry-run", done.stdout)

    def test_dry_run_writes_nothing(self):
        result, out = self.migrate("--dry-run")
        self.assertTrue(result["ok"] and result["dry_run"])
        self.assertEqual(result["counts"]["orders"], 2)
        self.assertFalse(out.exists())

    def test_import_preserves_ids_hashes_and_sequence(self):
        result, out = self.migrate()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["sequences"], {"orders": 9})
        source, copied = ad.project(self.src), ad.project(out)
        self.assertEqual(copied, source)
        db = sqlite3.connect(out)
        self.assertEqual(
            db.execute("INSERT INTO orders(owner_id, created_at) VALUES (1, 'x')").lastrowid, 10
        )
        db.close()
        again, _ = self.migrate()
        self.assertEqual(again["error"], "target_not_blank")

    def test_sessions_require_explicit_reset(self):
        db = sqlite3.connect(self.src)
        db.execute("INSERT INTO sessions VALUES ('t0k3n', 1)")
        db.commit()
        db.close()
        refused, out = self.migrate()
        self.assertEqual(
            (refused["ok"], refused["error"], refused["exit"]),
            (False, "incompatible_credentials", 3),
        )
        self.assertFalse(out.exists())
        reset, out = self.migrate("--reset-sessions")
        self.assertTrue(reset["ok"] and reset["reset_sessions"])
        self.assertEqual(ad.project(out)["tables"]["sessions"], [])
        self.assertEqual(
            ad.project(out)["tables"]["users"], ad.project(self.src)["tables"]["users"]
        )

    def test_missing_credentials_are_refused(self):
        other = make_db(
            self.tmp / "other.sqlite",
            SHOP.replace("password_hash", "pin").replace(
                "(1, 'ana', 'aa11'), (2, 'ben', 'bb22')", "(1, 'ana', '1'), (2, 'ben', '2')"
            ),
        )
        result, _ = self.migrate(source=other)
        self.assertEqual(result["error"], "incompatible_credentials")

    def test_seeded_migrator_faults(self):
        dropped, _out = self.migrate(fault="drop:lines")
        self.assertEqual(dropped["imported"]["lines"], 0)
        reset, out2 = self.migrate(fault="reset_sequence", target="reset.sqlite")
        self.assertEqual(reset["sequences"], {"orders": 0})
        db = sqlite3.connect(out2)
        reused = db.execute("INSERT INTO orders(owner_id, created_at) VALUES (1, 'x')").lastrowid
        self.assertEqual(reused, 5, "a lost key history reuses a deleted key")
        db.close()
        with self.assertRaises(ad.DataError):
            ad.migrator_source(self.schema, fault="rm -rf")


def state(after, reader=None, tables=None):
    return {
        "after": after,
        "state": {
            "reader": reader or {"orphan_links": 0, "foreign_links": 0},
            "projection": {"tables": tables or {}, "sequences": {}},
        },
    }


USERS = [{"id": 1, "username": "ana"}, {"id": 2, "username": "ben"}]
JOURNEY = {
    "id": "J99",
    "rules": {"J99.R1": "Delete only own rows."},
    "steps": [{"id": "s01", "actor": "ben", "op": "api", "rule": "J99.R1"}],
}


def run(rows, status=204, errors=(), ok=True):
    if not ok:
        return {
            "status": "error",
            "error": "startup_failed",
            "observations": [],
            "states": [],
            "log_errors": list(errors),
        }
    return {
        "status": "ok",
        "error": None,
        "reader_missing": False,
        "observations": [{"step": "s01", "rule": "J99.R1", "actor": "ben", "status": status}],
        "states": [
            state("start", tables={"users": USERS, "items": [{"id": 5, "owner_id": 1}]}),
            state("s01", tables={"users": USERS, "items": rows}),
        ],
        "log_errors": list(errors),
    }


KEPT = [{"id": 5, "owner_id": 1}]
SCHEMA_ERR = "sqlite3.IntegrityError: NOT NULL constraint failed: items.flag"


class DiagnoseTests(unittest.TestCase):
    def code(self, repeat=None, **sides):
        runs = {"R1": run(KEPT), "R2": run(KEPT), "T": run(KEPT), "M": run(KEPT), **sides}
        return ad.diagnose(JOURNEY, {"normalizers": []}, runs, SINCE, repeat=repeat)

    def test_clean_controls_match(self):
        self.assertEqual(self.code()["code"], "matched")

    def test_control_failure_is_infrastructure(self):
        verdict = self.code(R2=run(KEPT, ok=False))
        self.assertEqual(
            (verdict["code"], verdict["route"], verdict["side"]),
            ("infrastructure", "blocked", "R2"),
        )

    def test_missing_reader_is_incomplete(self):
        broken = run(KEPT)
        broken["reader_missing"] = True
        self.assertEqual(self.code(T=broken)["code"], "incomplete")

    def test_divergent_references_block_repair(self):
        verdict = self.code(R2=run(KEPT, status=200))
        self.assertEqual((verdict["code"], verdict["route"]), ("reference_divergent", "blocked"))

    def test_target_and_migrated_only(self):
        self.assertEqual(self.code(T=run(KEPT, status=500))["code"], "target_only")
        self.assertEqual(self.code(M=run(KEPT, status=500))["code"], "migrated_only")

    def test_wrong_owner_deletion_with_identical_response(self):
        verdict = self.code(T=run([]), M=run([]))
        self.assertEqual(verdict["code"], "shared")
        self.assertEqual(verdict["T"]["via"], "state")
        self.assertTrue(verdict["T"]["response_identical"])
        self.assertEqual(verdict["invariants"]["T"][0]["invariant"], "foreign_write")

    def test_shared_schema_needs_a_reproduced_error(self):
        failing = {
            "T": run(KEPT, errors=[SCHEMA_ERR], ok=False),
            "M": run(KEPT, status=500, errors=[SCHEMA_ERR]),
        }
        self.assertEqual(self.code(**failing)["code"], "shared")
        verdict = self.code(repeat=failing, **failing)
        self.assertEqual((verdict["code"], verdict["route"]), ("shared_schema", "ddl_repair"))
        other = {"T": run(KEPT), "M": run(KEPT, errors=["sqlite3.OperationalError: locked"])}
        self.assertEqual(self.code(repeat=other, **failing)["code"], "shared")

    def test_invariants_reject_errors_shared_by_every_side(self):
        everyone = {side: run([]) for side in ("R1", "R2", "T", "M")}
        verdict = self.code(**everyone)
        self.assertEqual(verdict["code"], "invariant")
        self.assertEqual(verdict["sides"], ["M", "R1", "R2", "T"])
        orphans = run(KEPT)
        orphans["states"][1]["state"]["reader"]["orphan_links"] = 2
        self.assertEqual(
            self.code(R1=orphans, R2=orphans, T=orphans, M=orphans)["code"], "invariant"
        )


class FakeServer:
    made: ClassVar[list] = []

    def __init__(self, impl, db, seed, workdir):
        self.db, self.base, self.port, self.calls = Path(db), "http://fake", 0, []
        FakeServer.made.append(self)

    def start(self):
        self.calls.append("start")

    def stop(self):
        self.calls.append("stop")

    def restart(self):
        self.calls.append("restart")

    def alive(self):
        return True


class ServerFactoryTests(Scratch):
    def test_runner_uses_factory_prepare_and_observe(self):
        impl = pj.load_implementation(CANDIDATE)
        runner = pj.Runner(
            None, server_factory=FakeServer, observe=ad.observe, workdir=self.tmp / "runs"
        )
        steps = [
            {"id": "s01", "actor": "process", "op": "restart", "rule": "J01.R1"},
            {"id": "s02", "actor": "reader", "op": "reader", "rule": "J01.R1"},
        ]
        result = runner.run(
            impl,
            {"id": "J01"},
            steps,
            prepare=lambda db: __import__("shutil").copyfile(self.src, db),
        )
        self.assertEqual(FakeServer.made[-1].calls, ["start", "restart", "stop"])
        self.assertEqual([s["after"] for s in result["states"]], ["start", "s01"])
        self.assertEqual(result["states"][0]["state"]["projection"], ad.project(self.src))
        self.assertTrue(result["reader_missing"], "the bookmark reader cannot read this app")
        plain = pj.Runner(None, server_factory=FakeServer, workdir=self.tmp / "plain")
        self.assertNotIn("states", plain.run(impl, {"id": "J01"}, steps[:1]))


def e2e_ready():
    if os.environ.get("BISIM_PILOT_E2E") != "1":
        return "set BISIM_PILOT_E2E=1 to run the four-way journeys"
    if not (REFERENCE / "node_modules" / "express").is_dir():
        return "run `npm ci` in examples/bookmarks/express first"
    if not (ROOT / "viewer" / "node_modules" / "@playwright").is_dir():
        return "run `npm ci` in viewer first"
    return None


@unittest.skipIf(e2e_ready(), e2e_ready() or "")
class FourWayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.browser = pj.BrowserClient()
        cls.addClassCleanup(cls.browser.close)
        cls.count = 0

    def four(self, journeys=None, **options):
        type(self).count += 1
        evidence = Path(self.directory.name) / f"run-{self.count}"
        return ad.four_way(
            REFERENCE, CANDIDATE, evidence, journeys=journeys, browser=self.browser, **options
        )

    def test_clean_controls_pass_all_journeys(self):
        report = self.four()
        self.assertEqual(
            {j: v["code"] for j, v in report["journeys"].items()},
            {j: "matched" for j in pj.FrozenRules().journeys},
        )
        self.assertTrue(report["ok"])
        self.assertTrue(report["schema"]["install"]["matches"])
        self.assertTrue(report["migration"]["dry_run"]["ok"])
        self.assertFalse(report["migration"]["dry_run"]["wrote"])
        self.assertTrue(report["migration"]["result"]["ok"])

    def test_wrong_owner_deletion_with_identical_response(self):
        verdict = self.four(["J09"], fault="wrong_owner_delete")["journeys"]["J09"]
        self.assertEqual(verdict["code"], "shared")
        for side in ("T", "M"):
            self.assertEqual((verdict[side]["via"], verdict[side]["step"]), ("state", "s03"))
            self.assertTrue(verdict[side]["response_identical"])
            self.assertEqual(verdict["invariants"][side][0]["invariant"], "foreign_write")

    def test_bad_seeded_value_is_target_only(self):
        verdict = self.four(["J02"], fault="seed_bad_value")["journeys"]["J02"]
        self.assertEqual((verdict["code"], verdict["T"]["step"]), ("target_only", "start"))
        self.assertIn(".url", verdict["T"]["path"])

    def test_duplicate_write_is_caught(self):
        verdict = self.four(["J03"], fault="duplicate_insert")["journeys"]["J03"]
        self.assertEqual(verdict["code"], "shared")
        self.assertEqual(verdict["T"]["step"], "s02")

    def test_local_timestamp_is_caught_in_state(self):
        verdict = self.four(["J03"], fault="local_timestamp")["journeys"]["J03"]
        self.assertEqual(verdict["code"], "shared")
        self.assertIn("created_at", verdict["T"]["path"])

    def test_shared_schema_routes_to_ddl_repair(self):
        report = self.four(["J01", "J03"], fault="schema_no_default")
        verdict = report["journeys"]["J03"]
        self.assertEqual((verdict["code"], verdict["route"]), ("shared_schema", "ddl_repair"))
        self.assertIn("NOT NULL constraint failed: bookmarks.archived", verdict["errors"][0])
        self.assertEqual(report["journeys"]["J01"]["code"], "target_only")

    def test_migrated_only_faults(self):
        dropped = self.four(
            ["J02"], migrator=lambda s: ad.migrator_source(s, fault="drop:bookmark_tags")
        )["journeys"]["J02"]
        self.assertEqual(
            (dropped["code"], dropped["route"]), ("migrated_only", "mapping_or_history")
        )
        reset = self.four(
            ["J10"], migrator=lambda s: ad.migrator_source(s, fault="reset_sequence")
        )["journeys"]["J10"]
        self.assertEqual(reset["code"], "migrated_only")
        self.assertIn("sequences.bookmarks", reset["M"]["path"])

    def test_control_failure_is_infrastructure(self):
        class Broken(pj.AppServer):
            def start(self, timeout=20):
                if self.impl.kind == "node":
                    raise pj.RunError("startup_failed")
                super().start(timeout)

        report = self.four(["J01"], server_factory=Broken)
        self.assertEqual(report["journeys"]["J01"]["code"], "infrastructure")
        self.assertTrue(report["blocked"])

    def test_recovery_loses_no_accepted_edit(self):
        work = Path(self.directory.name)
        good = ad.recovery(CANDIDATE, work / "recover")
        self.assertTrue(good["ok"], good)
        self.assertEqual((good["accepted"], good["backup_after"], good["lost"]), (4, 1, []))
        self.assertEqual(good["missing_after_restore"], [1, 2, 3], "restore really lost them")
        lossy = ad.recovery(CANDIDATE, work / "lossy", lossy=True)
        self.assertFalse(lossy["ok"])
        self.assertEqual(lossy["lost"], [3])


@unittest.skipUnless(os.environ.get("BISIM_DATA_E2E") == "1", "requires PostgreSQL 17 (Docker)")
class PostgresInstallTests(Scratch):
    def test_install_round_trip_timezone_precision_first_insert_and_cascade(self):
        from bisim.transfer_postgres import server

        rows = ad.project(self.src)
        with server() as pg:
            db = pg.database()
            try:
                result = ad.install(self.schema, "postgres", db, rows=rows)
                self.assertTrue(result["matches"], result)
                self.assertEqual(result["sequences"], {"orders": 9, "users": 2})
                with self.assertRaises(ad.DataError):
                    ad.install(self.schema, "postgres", db)
                db.execute("SET LOCAL TIME ZONE 'Pacific/Auckland'")
                db.execute(
                    "INSERT INTO orders(owner_id, created_at) VALUES (1, '2026-01-01T00:00:00Z')"
                )
                db.execute("INSERT INTO users(username, password_hash) VALUES ('cy', 'cc33')")
                db.commit()
                found = db.observe(
                    "SELECT id, total::text, status, to_char(created_at AT TIME ZONE 'UTC',"
                    " 'YYYY-MM-DD HH24:MI') FROM orders ORDER BY id"
                )
                self.assertEqual(
                    found,
                    [
                        (1, "19.99", "open", "2024-03-02 09:00"),
                        (4, "1.50", "paid", "2024-03-02 23:30"),
                        (10, "0.00", "open", "2026-01-01 00:00"),
                    ],
                )
                self.assertEqual(db.observe("SELECT max(id) FROM users"), [(3,)])
                self.assertEqual(
                    db.observe("SELECT password_hash FROM users WHERE id = 1"), [("aa11",)]
                )
                db.execute("DELETE FROM users WHERE id = 1")
                db.commit()
                self.assertEqual(db.observe("SELECT count(*) FROM orders"), [(1,)])
            finally:
                db.close()
            lossy = json.loads(json.dumps(rows))
            lossy["tables"]["orders"][0]["total"] = 19.994
            db = pg.database()
            try:
                result = ad.install(self.schema, "postgres", db, rows=lossy)
            finally:
                db.close()
            self.assertFalse(result["matches"])
            self.assertEqual(result["data_differences"][0]["kind"], "precision")


if __name__ == "__main__":
    unittest.main()
