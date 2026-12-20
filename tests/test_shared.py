"""Shared checkout, durable policy enforcement and isolated Docker controls."""

import os
import secrets
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

try:
    from bisim.shared import LocalCoordinator
    from bisim.shared_queue import DAY, LEASE, LINK, WAIT, Policy, digest
    from bisim.shared_runner import run_once
except ModuleNotFoundError as error:
    if error.name != "cryptography":
        raise
    raise unittest.SkipTest("Install the shared extra.") from None

from bisim.sandbox import Sandbox
from bisim.source import ConfigurationError, snapshot

ROOT = Path(__file__).resolve().parents[1]
STORE = ("north", "store")
SECOND = ("north", "second")
OTHER = ("south", "store")
RUNTIME = {
    "image": "sha256:" + "a" * 64,
    "chromium": "158.0.0",
    "python": "3.12.0",
    "flask": "3.1.0",
    "node": "v24.0.0",
    "network": "loopback",
    "reader": "sqlite",
    "privileged": False,
}


def observe(source, flow, *, reader):
    total = 9000 if flow == "wholesale" else 10000
    return {
        "review": total,
        "confirmation": total,
        "orders": [{"amount": total, "quantity": 1, "currency": "USD", "sku": "SKU-01"}]
        if reader
        else None,
    }


def observations():
    return {
        flow: [observe(None, flow, reader=True) for _ in range(3)]
        for flow in ("wholesale", "retail")
    }


class LocalPool(unittest.TestCase):
    runtime = RUNTIME

    def setUp(self):
        private = TemporaryDirectory()
        self.addCleanup(private.cleanup)
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(Path(private.name).resolve()))
        env.start()
        self.addCleanup(env.stop)
        self.credentials = {scope: secrets.token_bytes(32) for scope in (STORE, SECOND, OTHER)}
        self.runner = self.credentials[STORE]
        self.backup = secrets.token_bytes(32)
        self.keys = {org: secrets.token_bytes(32) for org in ("north", "south")}
        self.proof, self.peer, self.foreign = (secrets.token_bytes(32) for _ in range(3))
        self.sessions = {
            self.proof: ("north", "member"),
            self.peer: ("north", "peer"),
            self.foreign: ("south", "member"),
        }
        self.projects = {
            scope: Policy(frozenset({"member", "peer"}), frozenset({digest(key)}))
            for scope, key in self.credentials.items()
        }
        self.projects[STORE] = replace(
            self.projects[STORE], runners=frozenset({digest(self.runner), digest(self.backup)})
        )
        self.pool = self.restart()

    def restart(self, **options):
        return LocalCoordinator(
            ROOT,
            self.keys,
            self.projects,
            self.sessions.__getitem__,
            runtime=self.runtime,
            **options,
        )

    def submit(self, request="example", fixture="fix"):
        return self.pool.submit(STORE, self.proof, request, fixture)

    def status(self, job):
        return self.pool.status(STORE, self.proof, job)

    def read(self, job):
        return self.pool.read(STORE, self.proof, job, self.pool.link(STORE, self.proof, job))


class SharedTests(LocalPool):
    @classmethod
    def setUpClass(cls):
        # Reuse only immutable Git fixtures in the policy tests. Docker reads Git afresh.
        fixtures = patch("bisim.project.snapshot", lru_cache(maxsize=8)(snapshot))
        fixtures.start()
        cls.addClassCleanup(fixtures.stop)

    def setUp(self):
        super().setUp()
        sandbox = patch("bisim.shared_runner.Sandbox")
        self.addCleanup(sandbox.stop)
        self.stub = sandbox.start().return_value
        self.stub.diagnose.return_value = RUNTIME
        self.stub.observe.side_effect = observe
        clock = patch("bisim.shared_queue.time.time", return_value=DAY * 5)
        self.addCleanup(clock.stop)
        self.now = clock.start()

    def test_no_remote_mode_or_reused_identity(self):
        with self.assertRaises(ConfigurationError):
            self.restart(remote=True)
        with self.assertRaises(ConfigurationError):
            replace(self.projects[STORE], evidence_ttl=8 * DAY)
        self.projects[SECOND] = self.projects[STORE]
        with self.assertRaises(ConfigurationError):
            self.restart()
        self.projects.pop(SECOND)
        self.keys["south"] = self.keys["north"]
        with self.assertRaises(ConfigurationError):
            self.restart()

    def test_membership_is_rechecked_for_every_resource(self):
        job = self.submit()
        run_once(self.restart(), STORE, self.runner, ROOT)
        link = self.pool.link(STORE, self.proof, job)
        for scope, proof in (
            (SECOND, self.proof),
            (OTHER, self.foreign),
            (STORE, self.peer),
            (STORE, self.foreign),
            (STORE, self.runner),
        ):
            with self.assertRaises(PermissionError):
                self.pool.status(scope, proof, job)
            with self.assertRaises(PermissionError):
                self.pool.link(scope, proof, job)
            with self.assertRaises(PermissionError):
                self.pool.read(scope, proof, job, link)
        del self.sessions[self.proof]
        with self.assertRaises(PermissionError):
            self.pool.read(STORE, self.proof, job, link)
        with self.assertRaises(PermissionError):
            self.submit("new")

    def test_project_identities_are_copied_and_checked_before_use(self):
        members = {"member"}
        runners = {digest(self.runner)}
        self.projects[STORE] = Policy(members, runners)
        self.pool = self.restart()
        members.add("peer")
        runners.add(digest(self.backup))
        job = self.submit()
        with self.assertRaises(PermissionError):
            self.pool.submit(STORE, self.peer, "peer", "fix")
        with self.assertRaises(PermissionError):
            self.pool.claim(STORE, self.backup)
        for identity in (
            ["north", "member"],
            {"north": "org", "member": "user"},
            ("north", " "),
            ("", "member"),
            ("north", None),
        ):
            self.sessions[self.proof] = identity
            with self.assertRaises(PermissionError):
                self.status(job)
        for member in ("", " ", " member", None):
            with self.assertRaises(ConfigurationError):
                Policy({member}, runners)

    def test_removing_a_member_fences_running_and_waiting_jobs(self):
        self.submit()
        self.submit("next")
        lease = self.pool.claim(STORE, self.runner)
        self.projects[STORE] = replace(self.projects[STORE], members=frozenset({"peer"}))
        current = self.restart()
        with self.assertRaises(PermissionError):
            current.renew(STORE, self.runner, lease)
        self.assertIsNone(current.claim(STORE, self.backup))
        with self.assertRaises(PermissionError):
            self.pool.finish(STORE, self.runner, lease, observations())

    def test_one_use_links_expire_and_cannot_be_replayed(self):
        job = self.submit()
        self.assertTrue(run_once(self.pool, STORE, self.runner, ROOT))
        self.assertFalse(run_once(self.pool, STORE, self.runner, ROOT))
        old = self.pool.link(STORE, self.proof, job)
        self.now.return_value += LINK
        with self.assertRaises(PermissionError):
            self.pool.read(STORE, self.proof, job, old)
        token = self.pool.link(STORE, self.proof, job)
        report = self.pool.read(STORE, self.proof, job, token)
        self.assertEqual(report["result"]["verdict"], "pass")
        self.assertNotIn("folder", report["plan"])
        with self.assertRaises(PermissionError):
            self.pool.read(STORE, self.proof, job, token)

    def test_concurrent_admission_billing_and_fifo_survive_restart(self):
        self.projects[STORE] = replace(
            self.projects[STORE], pending=1, price_cents=3, daily_cents=6
        )
        self.pool = self.restart()
        with ThreadPoolExecutor(2) as workers:
            ids = list(workers.map(self.submit, ["same", "same"]))
        self.assertEqual(ids[0], ids[1])
        with self.assertRaisesRegex(OverflowError, "queue"):
            self.submit("later")
        with self.assertRaises(ValueError):
            self.submit("same", "discount")
        lease = self.pool.claim(STORE, self.runner)
        second = self.submit("later")
        self.pool = self.restart()
        self.assertIsNone(self.pool.claim(STORE, self.backup))
        self.assertEqual(lease.job, ids[0])
        self.pool.finish(STORE, self.runner, lease, None)
        self.assertEqual(self.pool.claim(STORE, self.backup).job, second)
        with self.assertRaisesRegex(OverflowError, "budget"):
            self.submit("third")
        other = self.pool.submit(OTHER, self.foreign, "third", "fix")
        self.assertNotEqual(other, second)
        self.now.return_value += DAY
        self.assertEqual(self.status(self.submit("third")), "queued")

    def test_runner_slot_lease_renewal_and_expiry(self):
        job = self.submit()
        later = self.submit("next")
        with ThreadPoolExecutor(2) as workers:
            leases = list(
                workers.map(
                    lambda key: self.restart().claim(STORE, key), [self.runner, self.backup]
                )
            )
        self.assertEqual(leases.count(None), 1)
        key, wrong = (self.runner, self.backup) if leases[0] else (self.backup, self.runner)
        lease = leases[0] or leases[1]
        self.assertEqual(lease.job, job)
        for scope, actor in [(STORE, wrong), (SECOND, key), (OTHER, self.credentials[OTHER])]:
            with self.assertRaises(PermissionError):
                self.pool.renew(scope, actor, lease)
            with self.assertRaises(PermissionError):
                self.pool.finish(scope, actor, lease, observations())
        with self.assertRaises(PermissionError):
            self.pool.claim(STORE, self.proof)
        with self.assertRaises(PermissionError):
            self.pool.renew(STORE, key, replace(lease, secret=secrets.token_bytes(32)))
        self.now.return_value += LEASE - 1
        self.pool.renew(STORE, key, lease)
        self.now.return_value += LEASE
        with self.assertRaises(PermissionError):
            self.pool.finish(STORE, key, lease, observations())
        self.assertEqual(self.status(job), "interrupted")
        self.assertEqual(self.pool.claim(STORE, wrong).job, later)

    def test_two_slots_require_distinct_runner_credentials(self):
        self.projects[STORE] = replace(self.projects[STORE], concurrency=2)
        self.pool = self.restart()
        first, second = self.submit(), self.submit("second")
        self.assertEqual(self.pool.claim(STORE, self.runner).job, first)
        self.assertIsNone(self.pool.claim(STORE, self.runner))
        self.assertEqual(self.pool.claim(STORE, self.backup).job, second)
        self.projects[STORE] = replace(
            self.projects[STORE], runners=frozenset({digest(self.backup)})
        )
        self.pool = self.restart()
        self.assertEqual(self.status(first), "interrupted")
        self.assertEqual(self.status(second), "running")

    def test_changed_plan_and_unfiltered_evidence_are_rejected(self):
        job = self.submit()
        lease = self.pool.claim(STORE, self.runner)
        with self.assertRaises(PermissionError):
            changed = replace(lease, plan={**lease.plan, "flows": ["wholesale"]})
            self.pool.finish(STORE, self.runner, changed, observations())
        data = observations()
        data["wholesale"][2]["issue"] = "private-marker"
        with self.assertRaises(ConfigurationError):
            self.pool.finish(STORE, self.runner, lease, data)
        with self.assertRaises(PermissionError):
            self.read(job)
        self.assertNotIn(b"private-marker", self.pool._queues[STORE].path.read_bytes())

    def test_missing_reader_never_passes_or_skips_retail(self):
        job = self.submit()
        lease = self.pool.claim(STORE, self.runner)
        data = observations()
        with self.assertRaises(ValueError):
            self.pool.finish(STORE, self.runner, lease, {"wholesale": data["wholesale"]})
        data["wholesale"][2]["orders"] = None
        self.pool.finish(STORE, self.runner, lease, data)
        result = self.read(job)["result"]
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertEqual(result["cases"][1]["verdict"], "pass")

    def test_runtime_change_fails_closed(self):
        job = self.submit()
        self.stub.diagnose.return_value = {**RUNTIME, "node": "v25.0.0"}
        with self.assertRaises(ConfigurationError):
            run_once(self.pool, STORE, self.runner, ROOT)
        self.stub.observe.assert_not_called()
        self.assertEqual(self.status(job), "error")
        with self.assertRaises(PermissionError):
            self.read(job)

    def test_engine_restart_interrupts_old_leases_and_unblocks_new_work(self):
        first, queued = self.submit(), self.submit("waiting")
        lease = self.pool.claim(STORE, self.runner)
        previous = self.pool
        with (
            patch("bisim.shared.__version__", "999.0.0"),
            patch("bisim.project.__version__", "999.0.0"),
        ):
            self.pool = self.restart()
            with self.assertRaises(PermissionError):
                self.pool.renew(STORE, self.runner, lease)
            with self.assertRaises(PermissionError):
                self.pool.finish(STORE, self.runner, lease, observations())
            self.assertEqual(self.status(first), "interrupted")
            self.assertEqual(self.status(queued), "interrupted")
            current = self.submit("approved")
            self.assertTrue(run_once(self.pool, STORE, self.backup, ROOT))
            self.assertEqual(self.read(current)["plan"]["engine"], "999.0.0")
        with self.assertRaises(PermissionError):
            previous.finish(STORE, self.runner, lease, observations())

    def test_only_pinned_flask_source_reaches_the_candidate(self):
        with self.assertRaises(ValueError):
            self.submit(fixture="HEAD")
        job = self.submit(fixture="flask")
        run_once(self.pool, STORE, self.runner, ROOT)
        self.assertEqual(
            [call.args[0].router for call in self.stub.observe.call_args_list],
            ["pages", "pages", "flask"] * 2,
        )
        plan = self.read(job)["plan"]
        self.assertNotIn("candidate_folder", plan)
        self.assertEqual(plan["candidate"]["router"], "flask")

    def test_ciphertext_is_private_and_bound_to_job_and_organization(self):
        first, second = self.submit("private-request"), self.submit("next")
        for _ in range(2):
            run_once(self.pool, STORE, self.runner, ROOT)
        path = self.pool._queues[STORE].path
        link = self.pool.link(STORE, self.proof, first)
        contents = path.read_bytes()
        for marker in (
            b"private-request",
            self.proof,
            self.runner,
            link,
            self.keys["north"],
            b"wholesale",
            b"SKU-01",
            b"confirmation",
            b"matched",
        ):
            self.assertNotIn(marker, contents)
        self.keys["north"] = secrets.token_bytes(32)
        with self.assertRaises(ConfigurationError):
            self.restart().read(STORE, self.proof, first, link)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "UPDATE jobs SET report=(SELECT report FROM jobs WHERE id=?) WHERE id=?",
                (second, first),
            )
        with self.assertRaises(ConfigurationError):
            self.pool.read(STORE, self.proof, first, link)

    def test_wrong_key_restart_preserves_links_admissions_and_budget(self):
        self.projects[STORE] = replace(self.projects[STORE], daily_cents=2)
        self.pool = self.restart()
        first = self.submit()
        run_once(self.pool, STORE, self.runner, ROOT)
        link = self.pool.link(STORE, self.proof, first)
        with patch.dict(self.keys, north=secrets.token_bytes(32)):
            with self.assertRaises(ConfigurationError):
                self.restart().submit(STORE, self.proof, "wrong", "fix")
            with self.assertRaises(ConfigurationError):
                self.restart().link(STORE, self.proof, first)
        self.pool = self.restart()
        report = self.pool.read(STORE, self.proof, first, link)
        self.assertEqual(report["result"]["verdict"], "pass")
        second = self.submit("correct")
        self.assertEqual(self.pool.claim(STORE, self.runner).job, second)
        with self.assertRaises(OverflowError):
            self.submit("over")

    def test_empty_queue_authenticates_its_key_and_project_on_restart(self):
        with (
            patch.dict(self.keys, north=secrets.token_bytes(32)),
            self.assertRaises(ConfigurationError),
        ):
            self.restart()
        path = self.pool._queues[STORE].path
        path.write_bytes(self.pool._queues[SECOND].path.read_bytes())
        with self.assertRaises(ConfigurationError):
            self.restart()

    def test_retention_invalidates_access_and_removes_audit(self):
        self.projects[STORE] = replace(self.projects[STORE], evidence_ttl=10, metadata_ttl=20)
        self.pool = self.restart()
        job = self.submit()
        run_once(self.pool, STORE, self.runner, ROOT)
        link = self.pool.link(STORE, self.proof, job)
        self.now.return_value += 10
        with self.assertRaises(PermissionError):
            self.pool.read(STORE, self.proof, job, link)
        self.assertEqual(self.status(job), "purged")
        self.assertEqual(job, self.submit())
        self.now.return_value += 10
        with self.assertRaises(PermissionError):
            self.status(job)
        with closing(sqlite3.connect(self.pool._queues[STORE].path)) as db:
            for table in ("jobs", "audit"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
        queued = self.submit()
        self.now.return_value += WAIT
        self.assertEqual(self.status(queued), "expired")


@unittest.skipUnless(os.getenv("BISIM_SHARED_E2E") == "1", "Needs local Linux Docker.")
class SharedDockerTests(LocalPool):
    def setUp(self):
        self.runtime = Sandbox().diagnose()
        super().setUp()

    def test_historical_discount_and_flask_control_in_distinct_organizations(self):
        for scope, proof, fixture, verdict in (
            (STORE, self.proof, "discount", "regression"),
            (OTHER, self.foreign, "flask", "pass"),
        ):
            job = self.pool.submit(scope, proof, "same-request", fixture)
            with ThreadPoolExecutor(1) as workers:
                done = workers.submit(
                    run_once, self.restart(), scope, self.credentials[scope], ROOT
                )
                self.assertTrue(done.result())
            token = self.pool.link(scope, proof, job)
            report = self.pool.read(scope, proof, job, token)
            self.assertEqual(
                report["plan"]["candidate"]["router"], "flask" if fixture == "flask" else "app"
            )
            result = report["result"]
            self.assertEqual(result["verdict"], verdict)
            self.assertTrue(result["coverage"]["complete"])
            wholesale, retail = result["cases"]
            self.assertEqual(retail["verdict"], "pass")
            self.assertEqual(
                wholesale["evidence"]["candidate"]["orders"][0]["amount"],
                9000 if fixture == "flask" else 10000,
            )
