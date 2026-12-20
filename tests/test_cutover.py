"""Approval, read ramp, switchover and recovery. Set BISIM_STREAM_E2E=1 for the real loop."""

import http.client
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import psycopg

from bisim import cutover, transfer_stream
from bisim.repo_store import Denied, digest

sys.path.insert(0, os.path.dirname(__file__))
import test_transfer_stream as databases

ARTIFACT, ENVIRONMENT = "a" * 64, "b" * 64
PLAN = {
    "tables": [{"source": "public.a", "target": "public.b", "columns": {"id": "id"}}],
    "excluded": [],
}
INVERSE = {
    "plan": digest(transfer_stream.invert_plan(PLAN)),
    "artifact": ARTIFACT,
    "environment": ENVIRONMENT,
    "applied": 1,
    "pass": True,
}
# Run every step with the default ten minutes and 1,000 requests. It takes about an hour.
FULL = os.environ.get("BISIM_CUTOVER_FULL") == "1"
LAB = {"seconds": 5, "requests": 10, "reason": "unit test"}


class World:
    """Both fake databases live in one file, so a killed process leaves them behind."""

    def __init__(self, path):
        self.path = Path(path)
        if not self.path.exists():
            self.save({"old": True, "new": False, "forward": None, "back": None, "log": []})

    def load(self):
        return json.loads(self.path.read_text())

    def save(self, value):
        self.path.write_text(json.dumps(value))

    def set(self, log=None, **values):
        state = {**self.load(), **values}
        if log:
            state["log"].append(log)
        if state["old"] and state["new"]:
            raise AssertionError("two write authorities")
        self.save(state)


class FakeStream:
    def __init__(self, world, name, source, target, plan):
        self.world, self.name, self.plan = world, name, plan
        self.source, self.target = source, target
        self.reconciles, self.within, self.fail = True, True, None

    def _check(self):
        if self.fail:
            raise Denied(self.fail)

    def status(self):
        return {"status": self.world.load()[self.name] or "not_started"}

    def start(self):
        self.world.set(**{self.name: "streaming"})

    start_inverse = start

    def drain(self):
        self._check()
        return {"applied": 0, "skipped": 0, "position": 1}

    def monitor(self):
        self._check()
        return {"within_limit": self.within, "lag_bytes": 0, "retained_bytes": 0}

    def fence(self):
        self.world.set(f"{self.name} fence", **{self.source: False})

    def unfence(self):
        if self.status()["status"] == "enabled":
            raise Denied("writes_enabled")
        self.world.set(f"{self.name} unfence", **{self.source: True})

    def reconcile(self):
        return {"pass": self.reconciles, "position": 1, "rows": {"b": {"target": 3}}}

    def enable_writes(self):
        if self.status()["status"] == "enabled":
            return {"epoch": 2, "repeated": True}
        self.world.set(f"{self.name} enable", **{self.name: "enabled", self.target: True})
        return {"epoch": 2, "repeated": False}

    def retire(self):
        if self.status()["status"] not in ("enabled", "not_started"):
            self.world.set(**{self.name: "retired"})


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Fixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.world = World(self.folder / "world.json")
        self.forward = FakeStream(self.world, "forward", "old", "new", PLAN)
        self.back = FakeStream(self.world, "back", "new", "old", transfer_stream.invert_plan(PLAN))
        self.clock = Clock()
        self.sent = []
        self.answers = {"old": (200, b'{"a": 1, "b": 2}'), "new": (200, b'{"b":2,"a":1}')}
        self.delay = {"old": 0.010, "new": 0.010}
        self.ticks = 0.0
        patcher = patch.object(cutover, "_request", self.send)
        patcher.start()
        self.addCleanup(patcher.stop)

    def send(self, base, method, path, body, key):
        side = "old" if base.endswith(":1001") else "new"
        self.sent.append((side, method, path))
        self.ticks += self.delay[side]
        return self.answers[side]

    def open(self, **options):
        options = {
            "kind": "lab",
            "operator": "operator-1",
            "observe": lambda: {"artifact": ARTIFACT, "environment": ENVIRONMENT},
            "inverse": INVERSE,
            "effects": [],
            "forward": self.forward,
            "reverse": self.back,
            "old_url": "http://127.0.0.1:1001",
            "new_url": "http://127.0.0.1:1002",
            "pending": lambda: 0,
            "lab": LAB,
            "clock": self.clock,
            "timer": lambda: self.ticks,
            "drain_seconds": 0.2,
            **options,
        }
        controller = cutover.Controller(self.folder / "cutover.db", **options)
        self.addCleanup(controller.close)
        return controller

    def approve(self, controller, role="operator", identity="operator-1", **changes):
        values = {
            "artifact": ARTIFACT,
            "environment": ENVIRONMENT,
            "inverse": digest(INVERSE),
            "operator": "operator-1",
            "not_before": 0,
            "not_after": 10_000,
            **changes,
        }
        return controller.approve(role, identity, **values)

    def traffic(self, controller, count=10, seconds=5):
        for number in range(count):
            controller.handle("GET", "/item", key=f"r{number}")
        self.clock.now += seconds

    def ready(self, **options):
        controller = self.open(**options)
        self.approve(controller)
        controller.prepare()
        controller.shadow()
        for _ in range(5):
            self.traffic(controller)
            self.assertEqual(controller.advance_reads()["decision"], "advance")
        self.assertEqual(controller.stage, "ready")
        return controller

    def denied(self, code, call):
        with self.assertRaisesRegex(Denied, f"^{code}$"):
            call()


class DecisionTests(unittest.TestCase):
    def samples(self, count=1000, old_errors=0, new_errors=0, old=100.0, new=100.0, wrong=0):
        return [
            (number >= old_errors, number >= new_errors, old, new, number < wrong)
            for number in range(count)
        ]

    def decide(self, samples, seconds=600):
        return cutover.evaluate(samples, seconds, dict(cutover.THRESHOLDS))

    def test_each_threshold_has_a_passing_and_a_failing_side(self):
        cases = (
            ("advance", [], {}, 600),
            ("pause", ["insufficient_time"], {}, 599),
            ("pause", ["insufficient_requests"], {"count": 999}, 600),
            ("advance", [], {"new_errors": 5}, 600),  # Exactly 0.5 points.
            ("stop", ["error_rate"], {"new_errors": 6}, 600),
            ("advance", [], {"old_errors": 20, "new_errors": 25}, 600),
            ("advance", [], {"new": 120.0}, 600),
            ("stop", ["latency"], {"new": 120.1}, 600),
            ("stop", ["integrity"], {"wrong": 1, "count": 3}, 1),
            ("stop", ["error_rate"], {"new_errors": 50, "count": 100}, 1),
            ("pause", ["insufficient_time", "insufficient_requests"], {"count": 0}, 1),
        )
        for decision, reasons, options, seconds in cases:
            with self.subTest(options=options, seconds=seconds):
                result = self.decide(self.samples(**options), seconds)
                self.assertEqual((result["decision"], result["reasons"]), (decision, reasons))

    def test_routing_is_stable_grows_by_step_and_matches_its_share(self):
        keys = [f"key-{number}" for number in range(20_000)]
        before = set()
        for percent in cutover.STEPS:
            chosen = {key for key in keys if cutover.routes_new(key, percent)}
            self.assertEqual(chosen, {key for key in keys if cutover.routes_new(key, percent)})
            self.assertLessEqual(before, chosen)
            self.assertAlmostEqual(len(chosen) / len(keys) * 100, percent, delta=1)
            before = chosen
        self.assertFalse(any(cutover.routes_new(key, 0) for key in keys))


class AuthorityTests(unittest.TestCase):
    def setUp(self):
        self.subject = {
            "kind": "lab",
            "artifact": ARTIFACT,
            "environment": ENVIRONMENT,
            "operator": "operator-1",
            "inverse": digest(INVERSE),
        }
        self.approval = {
            **{name: value for name, value in self.subject.items() if name != "kind"},
            "role": "operator",
            "identity": "operator-1",
            "not_before": 10,
            "not_after": 20,
            "revoked": False,
        }

    def denied(self, code, subject, approvals, now=15):
        with self.assertRaisesRegex(Denied, f"^{code}$"):
            cutover.authorize(subject, approvals, now)

    def test_every_bound_component_matters(self):
        cutover.authorize(self.subject, [self.approval], 15)
        self.denied("missing_authority", self.subject, [])
        for name in ("artifact", "environment", "inverse", "operator"):
            with self.subTest(name=name):
                self.denied("authority_changed", {**self.subject, name: "c" * 64}, [self.approval])
                self.denied("missing_authority", {**self.subject, name: None}, [self.approval])
        self.denied("authority_expired", self.subject, [self.approval], now=9)
        self.denied("authority_expired", self.subject, [self.approval], now=20)
        self.denied("authority_revoked", self.subject, [{**self.approval, "revoked": True}])
        self.denied(
            "authority_changed", self.subject, [{**self.approval, "identity": "operator-2"}]
        )

    def test_production_needs_two_different_identities(self):
        subject = {**self.subject, "kind": "production"}
        owner = {**self.approval, "role": "owner", "identity": "owner-1"}
        cutover.authorize(subject, [self.approval, owner], 15)
        self.denied("separate_owner_required", subject, [self.approval])
        self.denied("missing_authority", subject, [owner])
        self.denied(
            "separate_owner_required",
            subject,
            [self.approval, {**owner, "identity": "operator-1"}],
        )
        self.denied("separate_owner_required", subject, [self.approval, {**owner, "not_after": 14}])


class RampTests(Fixture):
    def test_missing_authority_alone_prevents_every_traffic_change(self):
        controller = self.open()
        self.denied("missing_authority", controller.prepare)
        approval = self.approve(controller)
        controller.prepare()
        controller.revoke(approval)
        self.denied("authority_revoked", controller.shadow)
        self.approve(controller)
        controller.shadow()
        self.traffic(controller)
        with patch.object(
            controller, "observe", lambda: {"artifact": "c" * 64, "environment": ENVIRONMENT}
        ):
            self.denied("authority_changed", controller.advance_reads)
        self.assertEqual(controller.percent, 0)
        self.assertEqual(controller.advance_reads()["decision"], "advance")
        self.clock.now = 10_000
        self.denied("authority_expired", controller.advance_reads)
        self.assertEqual(controller.percent, 1)

    def test_missing_synchronization_alone_prevents_every_traffic_change(self):
        controller = self.open()
        self.approve(controller)
        self.denied("missing_synchronization", controller.shadow)
        controller.prepare()
        controller.forward = None
        self.denied("missing_synchronization", controller.shadow)
        controller.forward = self.forward
        controller.shadow()
        self.traffic(controller)
        for name, value, code in (
            ("fail", "history_gap", "history_gap"),
            ("within", False, "retention_limit"),
        ):
            with self.subTest(code=code), patch.object(self.forward, name, value):
                self.denied(code, controller.advance_reads)
        self.world.set(forward="blocked")
        self.denied("missing_synchronization", controller.advance_reads)
        self.assertEqual(controller.percent, 0)
        self.world.set(forward="streaming")
        self.assertEqual(controller.advance_reads()["decision"], "advance")

    def test_a_changed_or_failed_inverse_is_not_authority(self):
        for broken in (None, {**INVERSE, "pass": False}, {**INVERSE, "plan": "c" * 64}):
            with self.subTest(inverse=broken):
                controller = self.open(inverse=broken)
                self.approve(controller)
                self.denied("untested_inverse", controller.prepare)
                controller.close()
                (self.folder / "cutover.db").unlink()

    def test_production_is_never_executed_even_with_both_approvals(self):
        controller = self.open(kind="production", lab=None)
        self.approve(controller)
        self.denied("separate_owner_required", controller.prepare)
        self.approve(controller, "owner", "owner-1")
        self.denied("production_not_executed", controller.prepare)
        self.denied("production_not_executed", controller.shadow)
        self.assertEqual(self.world.load()["log"], [])
        self.denied("lab_setting_refused", lambda: self.open(kind="production"))

    def test_only_safe_reads_are_shadowed(self):
        controller = self.open()
        self.approve(controller)
        controller.prepare()
        controller.shadow()
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            self.assertEqual(controller.handle(method, "/item", key="k")[1], self.answers["old"][1])
        self.assertEqual(
            [item for item in self.sent if item[0] == "new"],
            [("new", "GET", "/item"), ("new", "HEAD", "/item")],
        )

    def test_default_steps_need_ten_minutes_and_a_thousand_requests(self):
        controller = self.open(lab=None)
        self.approve(controller)
        controller.prepare()
        controller.shadow()
        self.traffic(controller, 999, 600)
        self.assertEqual(controller.advance_reads()["reasons"], ["insufficient_requests"])
        self.traffic(controller, 1, 0)
        self.assertEqual(controller.advance_reads()["decision"], "advance")
        self.traffic(controller, 1000, 599)
        self.assertEqual(controller.advance_reads()["reasons"], ["insufficient_time"])
        self.assertEqual(controller.percent, 1)
        self.assertFalse(controller.report()["lab"])

    def test_regressions_send_every_read_back(self):
        def errors():
            self.answers["new"] = (500, b"")

        def slow():
            self.delay["new"] = 0.0121

        for reason, damage in (("error_rate", errors), ("latency", slow)):
            with self.subTest(reason=reason):
                controller = self.ready()
                damage()
                self.traffic(controller)
                result = controller.advance_reads()
                self.assertEqual((result["decision"], result["reasons"]), ("stop", [reason]))
                self.assertEqual((controller.stage, controller.percent), ("rolled_back", 0))
                self.denied("reads_incomplete", controller.switch)
                controller.close()
                (self.folder / "cutover.db").unlink()
                self.answers["new"], self.delay["new"] = self.answers["old"], 0.010

    def test_a_real_difference_rolls_back_at_once_but_lag_does_not(self):
        controller = self.ready()
        good, self.answers["new"] = self.answers["new"], (200, b'{"a":0}')

        def catch_up():
            self.answers["new"] = good

        with patch.object(self.forward, "drain", catch_up):
            controller.handle("GET", "/item", key="k")
        self.assertEqual(controller.stage, "ready")
        self.answers["new"] = (200, b'{"a":0}')
        controller.handle("GET", "/item", key="k")
        self.assertEqual((controller.stage, controller.percent), ("rolled_back", 0))
        self.sent.clear()
        controller.handle("GET", "/item", key="k")
        self.assertEqual(self.sent, [("old", "GET", "/item")])

    def test_only_loopback_endpoints_are_driven(self):
        for url in (
            "http://192.0.2.1:80",
            "https://127.0.0.1:1",
            "http://localhost:1",
            "http://127.0.0.1:1/path",
            "http://user@127.0.0.1:1",
            "http://127.0.0.1",
        ):
            with self.subTest(url=url):
                self.denied("endpoint_not_loopback", lambda url=url: self.open(new_url=url))


class SwitchTests(Fixture):
    def test_authority_moves_once_and_returns_once(self):
        controller = self.ready()
        controller.handle("POST", "/item", key="before")
        self.assertEqual(controller.switch()["repeated"], False)
        self.assertEqual(controller.switch()["repeated"], True)
        controller.handle("POST", "/item", key="after")
        self.assertEqual([s for s, m, _ in self.sent if m == "POST"], ["old", "new"])
        self.clock.now += 30
        controller.revert("rehearsal")
        self.assertEqual(controller.revert("again")["repeated"], True)
        controller.handle("POST", "/item", key="last")
        self.assertEqual(self.sent[-1][0], "old")
        self.assertEqual(
            self.world.load()["log"],
            ["forward fence", "forward enable", "back fence", "back enable"],
        )

    def test_a_controller_killed_at_any_point_resumes_without_repeating(self):
        stages = ("draining", "fenced", "reconciled", "journaling", "enabled", "switched")
        stages += ("reverting", "returned", "reverted")
        script = (
            "import os, sys; sys.path.insert(0, 'tests'); import test_cutover as t\n"
            "class Case(t.Fixture):\n"
            "    def runTest(self):\n"
            "        self.folder = t.Path(sys.argv[1])\n"
            "        self.world.path = self.folder / 'world.json'\n"
            "        self.clock.now = 2000.0\n"
            "        die = lambda stage: os._exit(9) if stage == sys.argv[2] else None\n"
            "        c = self.open(hook=die)\n"
            "        c.switch(); c.revert('drill')\n"
            "t.unittest.TextTestRunner().run(Case())\n"
        )
        for stage in stages:
            with self.subTest(stage=stage):
                self.clock.now = 1000.0
                self.ready().close()
                child = subprocess.run(
                    [sys.executable, "-c", script, str(self.folder), stage],
                    check=False,
                    capture_output=True,
                    timeout=60,
                )
                self.assertEqual(child.returncode, 9, child.stderr[-2000:])
                self.clock.now = 2010.0
                resumed = self.open()
                if stage in stages[:6]:
                    if stage != "switched":
                        self.assertNotEqual(resumed.stage, "switched")
                        self.assertEqual(resumed.handle("POST", "/x", key="k")[0], 503)
                    resumed.switch()
                resumed.revert("drill")
                self.assertEqual(
                    self.world.load()["log"],
                    ["forward fence", "forward enable", "back fence", "back enable"],
                )
                resumed.close()
                for name in ("cutover.db", "world.json"):
                    (self.folder / name).unlink()
                self.world = World(self.folder / "world.json")
                self.forward.world = self.back.world = self.world

    def test_failed_gates_reopen_the_old_writer(self):
        def mismatch(controller):
            self.forward.reconciles = False

        def queue(controller):
            controller.pending = lambda: 1

        def expiry(controller):
            def hook(stage):
                if stage == "journaling":
                    self.clock.now = 10_000

            controller.hook = hook

        for code, damage in (
            ("reconciliation_failed", mismatch),
            ("drain_timeout", queue),
            ("authority_expired", expiry),
        ):
            with self.subTest(code=code):
                controller = self.ready()
                damage(controller)
                self.denied(code, controller.switch)
                self.assertEqual((controller.stage, controller.percent), ("aborted", 0))
                state = self.world.load()
                self.assertEqual((state["old"], state["new"]), (True, False))
                self.assertNotIn("forward enable", state["log"])
                controller.handle("POST", "/item", key="k")
                self.assertEqual(self.sent[-1][0], "old")
                controller.close()
                (self.folder / "cutover.db").unlink()
                self.forward.reconciles, self.clock.now = True, 1000.0

    def test_missing_components_stop_before_the_drain(self):
        controller = self.ready()
        for name, code in (
            ("reverse", "missing_inverse_journal"),
            ("pending", "missing_queue_evidence"),
            ("forward", "missing_synchronization"),
        ):
            with self.subTest(name=name), patch.object(controller, name, None):
                self.denied(code, controller.switch)
        self.assertEqual((controller.stage, self.world.load()["log"]), ("ready", []))
        controller.switch()

    def test_irreversible_effects_need_an_approved_compensation(self):
        email = {"name": "receipt email", "reversible": False, "compensation": None}
        undo = {**email, "compensation": "send a correction"}
        refund = {"name": "cache", "reversible": True, "compensation": None}
        for effects, approved, code in (
            (None, [], "effects_undeclared"),
            ([email], [], "irreversible_effect"),
            ([undo], [], "compensation_not_approved"),
            ([undo], [digest(email)], "compensation_not_approved"),
            ([undo, refund], [digest(undo)], None),
        ):
            with self.subTest(code=code):
                controller = self.ready(effects=effects)
                self.approve(controller, compensations=approved)
                if code:
                    self.denied(code, controller.switch)
                    self.assertTrue(self.world.load()["old"])
                else:
                    controller.switch()
                controller.close()
                (self.folder / "cutover.db").unlink()

    def test_recovery_works_after_expiry_and_a_failed_one_can_be_cancelled(self):
        controller = self.ready()
        controller.switch()
        self.clock.now = 20_000
        self.back.fail = "history_gap"
        self.denied("history_gap", lambda: controller.revert("drill"))
        self.assertEqual(controller.handle("POST", "/x", key="k")[0], 503)
        controller.cancel_revert()
        self.assertEqual(controller.handle("POST", "/x", key="k")[0], 200)
        self.assertEqual(self.sent[-1][0], "new")
        self.back.fail = None
        controller.revert("drill")
        self.assertTrue(self.world.load()["old"])


class RecordTests(Fixture):
    def test_decisions_are_append_only_and_bound_to_one_configuration(self):
        controller = self.ready()
        with closing(sqlite3.connect(self.folder / "cutover.db")) as db:
            for statement in ("UPDATE events SET kind='switched'", "DELETE FROM events"):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "append_only"):
                    db.execute(statement)
            db.rollback()
        second = self.open()
        self.assertEqual(second.stage, "ready")
        second.roll_back_reads("operator")
        self.denied("stale_controller", controller.switch)
        self.assertEqual(self.world.load()["log"], [])
        self.denied("rehearsal_changed", lambda: self.open(lab={**LAB, "requests": 1}))

    def test_an_edited_event_is_detected(self):
        self.ready().close()
        with closing(sqlite3.connect(self.folder / "cutover.db")) as db:
            db.execute("DROP TRIGGER events_update")
            db.execute("UPDATE events SET body='{}' WHERE kind='rolled_back' OR seq=2")
            db.commit()
        self.denied("damaged_history", self.open)

    def test_the_report_counts_lost_and_duplicated_writes_and_recovery(self):
        found = {"before": 1, "after": 1}
        controller = self.ready(count_write=lambda side, key: found[key])
        controller.handle("POST", "/item", key="before")
        controller.switch()
        controller.handle("POST", "/item", key="after")
        controller.handle("POST", "/item", key="after")
        self.assertFalse(controller.report()["pass"])  # Recovery was not rehearsed yet.

        def slow(stage):
            if stage == "returned":
                self.clock.now += 899

        controller.hook = slow
        controller.revert("drill")
        report = controller.report()
        self.assertEqual(report["writes"], {"acknowledged": 2, "lost": 0, "duplicated": 0})
        self.assertEqual(report["recovery_seconds"], 899)
        self.assertEqual(report["lab"], LAB)
        self.assertTrue(report["pass"])
        for key, count, field in (("before", 0, "lost"), ("after", 2, "duplicated")):
            with self.subTest(field=field), patch.dict(found, {key: count}):
                report = controller.report()
                self.assertEqual(report["writes"][field], 1)
                self.assertFalse(report["pass"])
        controller.count_write = None
        self.assertIsNone(controller.report()["writes"]["lost"])
        self.assertFalse(controller.report()["pass"])

    def test_a_slow_recovery_does_not_pass(self):
        controller = self.ready(count_write=lambda side, key: 1)
        controller.switch()

        def slow(stage):
            if stage == "returned":
                self.clock.now += 900

        controller.hook = slow
        controller.revert("drill")
        self.assertFalse(controller.report()["pass"])


OLD = """
CREATE TABLE orders(id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  request text NOT NULL UNIQUE, item text NOT NULL);
ALTER TABLE orders REPLICA IDENTITY FULL;
GRANT SELECT, INSERT, UPDATE, DELETE ON orders TO writer;
INSERT INTO orders(request, item) SELECT 'seed-' || i, 'item ' || i FROM generate_series(1, 200) i;
"""
NEW = """
CREATE TABLE purchases(number bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  token text NOT NULL UNIQUE, product text NOT NULL);
ALTER TABLE purchases REPLICA IDENTITY FULL;
GRANT SELECT ON purchases TO writer;
"""
SHOP = {
    "tables": [
        {
            "source": "public.orders",
            "target": "public.purchases",
            "columns": {"id": "number", "request": "token", "item": "product"},
        }
    ],
    "excluded": [],
}


class Service:
    """A small order API. Each version uses its own table and the unprivileged writer role."""

    def __init__(self, dsn, read, write):
        class Handler(BaseHTTPRequestHandler):
            def reply(self, status, value):
                body = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def run(self, query, values):
                try:
                    with psycopg.connect(dsn) as db:
                        row = db.execute(query, values).fetchone()
                    time.sleep(0.1)  # A fixed cost keeps loopback noise out of the p95 ratio.
                    self.reply(200 if row else 404, list(row or ()))
                except psycopg.Error:
                    self.reply(500, [])

            def do_GET(self):
                self.run(read, (self.path.rsplit("/", 1)[1],))

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.run(write, (data["request"], data["item"]))

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@unittest.skipUnless(databases.LIVE, "set BISIM_STREAM_E2E=1")
class RehearsalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = databases.Server()
        cls.addClassCleanup(cls.server.close)

    def probe(self, dsn):
        with psycopg.connect(dsn, autocommit=True) as db:
            db.execute("INSERT INTO purchases(token, product) VALUES ('probe', 'probe')")

    def test_a_post_switch_order_survives_an_interrupted_recovery_exactly_once(self):
        server = self.server
        names = ("old_app", "new_app", "old_drill", "new_drill")
        self.addCleanup(server.drop, *names)
        old, new, old_drill, new_drill = (
            server.create(name, script) for name, script in zip(names, (OLD, NEW) * 2, strict=True)
        )
        inverse = cutover.rehearse_inverse(
            old_drill,
            new_drill,
            SHOP,
            writer="writer",
            probe=self.probe,
            artifact=ARTIFACT,
            environment=ENVIRONMENT,
        )
        self.assertEqual((inverse["pass"], inverse["applied"]), (True, 1))
        server.drop("old_drill", "new_drill")

        old_service = Service(
            server.dsn("old_app", "writer"),
            "SELECT id, request, item FROM orders WHERE id=%s",
            "INSERT INTO orders(request, item) VALUES (%s, %s) ON CONFLICT (request)"
            " DO UPDATE SET request=EXCLUDED.request RETURNING id, request, item",
        )
        self.addCleanup(old_service.close)
        new_service = Service(
            server.dsn("new_app", "writer"),
            "SELECT number, token, product FROM purchases WHERE number=%s",
            "INSERT INTO purchases(token, product) VALUES (%s, %s) ON CONFLICT (token)"
            " DO UPDATE SET token=EXCLUDED.token RETURNING number, token, product",
        )
        self.addCleanup(new_service.close)

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        reads = {"old": (old, "orders", "request"), "new": (new, "purchases", "token")}

        def count_write(side, key):
            dsn, table, column = reads[side]
            with psycopg.connect(dsn) as db:
                query = f"SELECT count(*) FROM {table} WHERE {column}=%s"
                return db.execute(query, (key,)).fetchone()[0]

        def streams(**hooks):
            forward = transfer_stream.Stream(old, new, SHOP, name="forward", writer="writer")
            back = transfer_stream.Stream(
                new,
                old,
                transfer_stream.invert_plan(SHOP),
                name="back",
                writer="writer",
                **hooks,
            )
            self.addCleanup(forward.close)
            self.addCleanup(back.close)
            return forward, back

        def open_controller(forward, back):
            controller = cutover.Controller(
                Path(folder.name, "cutover.db"),
                kind="lab",
                operator="operator-1",
                observe=lambda: {"artifact": ARTIFACT, "environment": ENVIRONMENT},
                inverse=inverse,
                effects=[],
                forward=forward,
                reverse=back,
                old_url=old_service.url,
                new_url=new_service.url,
                pending=lambda: 0,
                count_write=count_write,
                lab=None
                if FULL
                else {"seconds": 1, "requests": 60, "reason": "loopback regression test"},
            )
            self.addCleanup(controller.close)
            return controller

        armed = []

        def lose_acknowledgement(stage):
            if stage == "applied" and armed:
                armed.clear()
                raise databases.Interrupted

        controller = open_controller(*streams(hook=lose_acknowledgement))
        now = time.time()
        controller.approve(
            "operator",
            "operator-1",
            artifact=ARTIFACT,
            environment=ENVIRONMENT,
            inverse=digest(inverse),
            operator="operator-1",
            not_before=now - 1,
            not_after=now + 7200,
        )
        controller.prepare()

        stop = threading.Event()
        acknowledged, refused, doubles = [], [], []
        looks = {"seen": 0, "missed": 0}

        def write(worker):
            number = 0
            while not stop.is_set():
                key = f"w{worker}-{number}"
                body = json.dumps({"request": key, "item": f"item {key}"}).encode()
                status, _ = controller.handle("POST", "/orders", body, key=key)
                if status == 200:
                    acknowledged.append(key)
                    number += 1
                    time.sleep(FULL)  # Bound the rows of the long run.
                else:
                    refused.append(status)
                    time.sleep(0.05)

        def watch():
            while not stop.is_set():
                try:
                    states = [transfer_stream.authority(dsn) for dsn in (old, new)]
                except Denied:
                    looks["missed"] += 1
                    time.sleep(0.2)
                    continue
                looks["seen"] += 1
                # The reads are not simultaneous: only one shared epoch proves an overlap.
                if all(s["writable"] for s in states) and states[0]["epoch"] == states[1]["epoch"]:
                    doubles.append(states)
                # Poll fast around the transfer and slowly during the long read ramp.
                time.sleep(0.5 if FULL and controller.stage == "reads" else 0.02)

        def read(count):
            todo = iter(range(count))
            lock = threading.Lock()

            def work():
                while True:
                    with lock:
                        number = next(todo, None)
                    if number is None:
                        return
                    path = f"/orders/{number % 200 + 1}"
                    controller.handle("GET", path, key=f"reader-{time.time_ns()}")

            pool = [threading.Thread(target=work) for _ in range(4)]
            [thread.start() for thread in pool]
            [thread.join() for thread in pool]

        workers = [threading.Thread(target=write, args=(n,), daemon=True) for n in range(3)]
        workers.append(threading.Thread(target=watch, daemon=True))
        [thread.start() for thread in workers]
        try:
            percents = []
            controller.shadow()
            for attempt in range(20):
                if controller.stage == "ready":
                    break
                if controller.stage == "rolled_back":  # Only machine noise may retry.
                    self.assertEqual(controller.last["reasons"], ["latency"])
                    self.assertLess(attempt, 15)
                    percents = []
                    controller.shadow()
                read(1000 if FULL else 60)
                time.sleep(0.2)
                if FULL:
                    began = controller.events[controller.step - 1]["at"]
                    time.sleep(max(0, began + 601 - time.time()))
                # A clock correction can shorten a step. A pause then gathers more data.
                if controller.advance_reads()["decision"] != "pause":
                    percents.append(controller.percent)
            self.assertEqual(percents, [1, 10, 50, 100, 100])
            before = len(acknowledged)
            controller.switch()
            with self.assertRaises(psycopg.Error), psycopg.connect(old) as db:
                db.execute("INSERT INTO orders(request, item) VALUES ('rogue', 'rogue')")
            body = json.dumps({"request": "post-switch", "item": "late order"}).encode()
            status, data = controller.handle("POST", "/orders", body, key="post-switch")
            self.assertEqual(status, 200)
            number = json.loads(data)[0]
            time.sleep(1)
            self.assertGreater(len(acknowledged), before)
        finally:
            stop.set()
            [thread.join(30) for thread in workers]
        self.assertEqual(count_write("old", "post-switch"), 0)  # Control: only the new side.
        self.assertEqual(count_write("new", "post-switch"), 1)

        armed.append(True)  # Commit the replay, then die before acknowledging it.
        with self.assertRaises(databases.Interrupted):
            controller.revert("drill")
        self.assertEqual(count_write("old", "post-switch"), 1)
        self.assertEqual(controller.stage, "reverting")
        controller.close()

        controller = open_controller(*streams())
        controller.revert("drill")
        self.assertEqual(count_write("old", "post-switch"), 1)
        status, data = controller.handle("GET", f"/orders/{number}", key="check")
        self.assertEqual(json.loads(data), [number, "post-switch", "late order"])
        body = json.dumps({"request": "back", "item": "after recovery"}).encode()
        status, data = controller.handle("POST", "/orders", body, key="back")
        self.assertEqual(status, 200)
        self.assertGreater(json.loads(data)[0], number)  # No generated key is reused.
        with self.assertRaises(psycopg.Error), psycopg.connect(new) as db:
            db.execute("INSERT INTO purchases(token, product) VALUES ('rogue', 'rogue')")

        report = controller.report()
        self.assertTrue(report["pass"], report)
        self.assertEqual(report["writes"]["acknowledged"], len(set(acknowledged)) + 2)
        self.assertLess(report["recovery_seconds"], 900)
        self.assertEqual(doubles, [])
        # An absent observer proves nothing.
        self.assertGreater(looks["seen"], 20)
        self.assertLess(looks["missed"], looks["seen"] / 20)
        self.assertLessEqual(set(refused), {503})
        with server.admin("old_app") as db:
            slots = db.execute("SELECT count(*) FROM pg_replication_slots").fetchone()
        self.assertEqual(slots, (0,))
        print(
            f"\nrehearsal: {report['volume_rows']} rows, {report['writes']}, "
            f"{looks}, {report['mirrored_reads']} mirrored reads, "
            f"{len(refused)} retried, recovery {report['recovery_seconds']:.1f}s"
        )


class RequestTests(unittest.TestCase):
    def test_a_dead_endpoint_is_an_error_and_not_an_exception(self):
        with patch.object(http.client.HTTPConnection, "request", side_effect=OSError):
            status, data = cutover._request("http://127.0.0.1:9", "GET", "/", None, "k")
        self.assertEqual((status, data), (599, b""))


if __name__ == "__main__":
    unittest.main()
