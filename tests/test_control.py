"""S01, S02 and S06: durable control decisions against a real PostgreSQL 17."""

import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from bisim.control_state import LIFECYCLE, advance, replay
from bisim.repo_store import Denied, uid

PIN = "https://github.com/demo/app/commit/" + "a" * 40


def body(**over):
    return {"mode": "inspect", "source": PIN, "language": "", **over}


def migration(**over):
    return body(
        mode="migrate", language="python", settings={"provider": "codex"}, export=True, **over
    )


class Reducer(unittest.TestCase):
    def test_lifecycle_accepts_only_legal_transitions(self):
        self.assertEqual(advance("queued", "running"), "running")
        for prior, following in (("stopped", "running"), ("completed", "running"), (None, "done")):
            with self.assertRaises(Denied):
                advance(prior, following)

    def test_every_local_state_has_one_shared_lifecycle(self):
        from bisim import auto_jobs

        self.assertLessEqual(auto_jobs.ACTIVE, LIFECYCLE.keys())
        self.assertEqual(LIFECYCLE["difference"], ("completed", "different"))
        job = {"state": "cancelled", "events": [{"chain": ""}], "intent": {}}
        with self.assertRaises(Denied):
            auto_jobs.event(job, "Revived", "running")

    def test_replay_rejects_an_altered_history(self):
        rows = [(1, "queued"), (2, "running"), (3, "completed")]
        self.assertEqual(replay(rows), "completed")
        with self.assertRaises(Denied):
            replay([rows[0], rows[2]])


@unittest.skipUnless(os.getenv("BISIM_CONTROL_E2E") == "1", "requires Docker PostgreSQL 17")
class Plane(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from control_fixture import postgres

        server = postgres()
        cls.owner, cls.dsn = server.__enter__()
        cls.addClassCleanup(server.__exit__, None, None, None)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.lab = self.make()

    def make(self, **kw):
        from control_fixture import Lab

        lab = Lab(self.owner, self.dsn, self.folder, **kw)
        self.addCleanup(lab.control.close)
        return lab

    def submit(self, tenant="north", data=None, key=None):
        return self.lab.control.submit(self.lab.users[tenant], key or uid(), data or body())

    def lease(self, token=None, **kw):
        self.token = token or self.lab.worker(**kw)
        return self.lab.control.claim(self.token)

    def sync(self, lease, **kw):
        return self.lab.control.sync(self.token, lease["fence"], **kw)

    def test_identical_retries_return_one_job_and_changed_bodies_conflict(self):
        key = uid()
        with ThreadPoolExecutor(8) as pool:
            rows = list(pool.map(lambda _: self.submit(key=key), range(16)))
        self.assertEqual(len({r["id"] for r in rows}), 1)
        self.assertEqual(self.lab.sql("SELECT count(*) FROM bisim_control.outbox"), [(1,)])
        with self.assertRaisesRegex(Denied, "key_conflict"):
            self.submit(key=key, data=body(source=PIN.replace("a" * 40, "b" * 40)))

    def test_commands_need_the_expected_revision_and_run_once(self):
        job, user = self.submit(), self.lab.users["north"]
        with self.assertRaisesRegex(Denied, "stale_revision"):
            self.lab.control.command(
                user, job["id"], uid(), job["revision"] + 1, {"action": "stop"}
            )
        key = uid()
        first = self.lab.control.command(user, job["id"], key, job["revision"], {"action": "stop"})
        again = self.lab.control.command(user, job["id"], key, job["revision"], {"action": "stop"})
        self.assertEqual((first["state"], first["revision"]), ("stopped", again["revision"]))
        with self.assertRaisesRegex(Denied, "key_conflict"):
            self.lab.control.command(user, job["id"], key, job["revision"], {"action": "resume"})

    def test_events_resume_after_a_cursor(self):
        job, user = self.submit(), self.lab.users["north"]
        lease = self.lease()
        self.sync(lease, events=[{"source": "1", "message": "Pinning"}] * 2)
        rows = self.lab.control.events(user, job["id"], 0)["events"]
        self.assertEqual([r["seq"] for r in rows], [1, 2, 3])
        tail = self.lab.control.events(user, job["id"], 2)
        self.assertEqual([r["message"] for r in tail["events"]], ["Pinning"])
        self.assertEqual(tail["cursor"], 3)

    def test_expired_worker_is_fenced_and_work_is_redelivered_once(self):
        job = self.submit()
        old = self.lease()
        dead = self.token
        self.assertIsNone(self.lab.control.claim(self.lab.worker()))
        self.lab.control.offset += 61
        self.assertEqual(self.lab.control.tick("north", job["id"])["state"], "queued")
        new = self.lease()
        self.assertEqual(new["generation"], old["generation"] + 1)
        with self.assertRaisesRegex(Denied, "lease_lost"):
            self.lab.control.sync(dead, old["fence"], observations=[{"fact": "f", "digest": "d"}])
        self.assertEqual(self.lab.sql("SELECT count(*) FROM bisim_control.observations"), [(0,)])

    def test_repeated_crashes_stop_redelivery(self):
        job = self.submit()
        for _ in range(3):
            self.assertIsNotNone(self.lease())
            self.lab.control.offset += 61
            state = self.lab.control.tick("north", job["id"])
        self.assertEqual((state["state"], state["reason"]), ("waiting", "delivery_limit"))

    def test_uncertain_start_waits_for_the_owner_and_never_charges_twice(self):
        job, user = self.submit(data=migration()), self.lab.users["north"]
        lease = self.lease()
        charge = {"id": "c" * 64, "role": "author", "state": "reserved"}
        self.sync(lease, charges=[charge])
        self.sync(lease, charges=[charge | {"state": "dispatched"}])
        self.sync(lease, charges=[charge | {"state": "dispatched"}])
        self.lab.control.offset += 61
        view = self.lab.control.tick("north", job["id"])
        self.assertEqual((view["state"], view["reason"]), ("waiting", "uncertain_start"))
        self.assertIsNone(self.lab.control.claim(self.lab.worker()))
        with self.assertRaisesRegex(Denied, "uncertain_start"):
            self.lab.control.command(user, job["id"], uid(), view["revision"], {"action": "resume"})
        self.lab.control.command(
            user, job["id"], uid(), view["revision"], {"action": "resume", "acknowledge": True}
        )
        lease = self.lease()
        self.assertEqual([c["id"] for c in lease["charges"]], ["c" * 64])
        with self.assertRaisesRegex(Denied, "duplicate_dispatch"):
            self.sync(lease, charges=[charge | {"state": "dispatched"}])
        self.assertEqual(
            self.lab.sql("SELECT state, count(*) FROM bisim_control.charges GROUP BY 1"),
            [("uncertain", 1)],
        )

    def test_reservation_without_dispatch_is_released_on_recovery(self):
        job = self.submit(data=migration())
        lease = self.lease()
        self.sync(lease, charges=[{"id": "c" * 64, "role": "author", "state": "reserved"}])
        self.lab.control.offset += 61
        self.assertEqual(self.lab.control.tick("north", job["id"])["state"], "queued")
        self.assertEqual(self.lab.sql("SELECT state FROM bisim_control.charges"), [("released",)])

    def test_dispatch_needs_a_reservation_within_the_daily_limit(self):
        self.lab = self.make(max_daily_starts=1)
        self.submit(data=migration())
        lease = self.lease()
        row = {"id": "a" * 64, "role": "author"}
        with self.assertRaisesRegex(Denied, "reservation_required"):
            self.sync(lease, charges=[row | {"state": "dispatched"}])
        self.sync(lease, charges=[row | {"state": "reserved"}])
        with self.assertRaisesRegex(Denied, "daily_start_limit"):
            self.sync(lease, charges=[{"id": "b" * 64, "role": "author", "state": "reserved"}])

    def test_conflicting_observation_blocks_release_forever(self):
        job = self.submit()
        lease = self.lease()
        fact = {"fact": "case-1/candidate/1", "digest": "x"}
        self.sync(lease, observations=[fact, fact])
        self.sync(lease, observations=[fact | {"digest": "y"}])
        done = self.lab.control.finish(
            self.token, lease["fence"], {"state": "verified", "eligibility": "verified"}
        )
        self.assertEqual((done["eligibility"], done["state"]), ("disputed", "waiting"))
        view = self.lab.control.view(self.lab.users["north"], job["id"])
        self.assertFalse(view["download"])

    def test_claim_matches_runtime_capability_provider_and_engine(self):
        self.submit(data=migration())
        for wrong in (
            {"capabilities": ["inspect"]},
            {"providers": ["claude"]},
            {"runtimes": ["desktop"]},
            {"tenant": "south"},
        ):
            self.assertIsNone(self.lease(**wrong), wrong)
        self.assertIsNotNone(self.lease())
        self.lab.control.offset += 61
        self.lab.control.coordinate()
        # A different controller version never continues this job.
        self.assertIsNone(self.lease(engine="e2"))
        self.assertIsNotNone(self.lease(engine="e1"))

    def test_concurrent_workers_never_share_a_job(self):
        for _ in range(12):
            self.submit()
        tokens = [self.lab.worker() for _ in range(6)]
        with ThreadPoolExecutor(6) as pool:
            leases = list(pool.map(self.lab.control.claim, tokens * 4))
        got = [row["id"] for row in leases if row]
        self.assertEqual((len(got), len(set(got))), (10, 10))  # max_running stops at ten

    # S02

    def test_tenants_cannot_read_start_or_download_across_the_boundary(self):
        job, south = self.submit(), self.lab.users["south"]
        calls = (
            lambda: self.lab.control.view(south, job["id"]),
            lambda: self.lab.control.events(south, job["id"], 0),
            lambda: self.lab.control.download(south, job["id"], 1),
            lambda: self.lab.control.command(south, job["id"], uid(), 1, {"action": "stop"}),
        )
        for call in calls:
            with self.assertRaisesRegex(Denied, "record_unavailable"):
                call()
        self.assertEqual(self.lab.control.recent(south)["jobs"], [])
        # A token that names another tenant is not that tenant's grant.
        kind, _, rest = south.split(".", 2)
        with self.assertRaisesRegex(Denied, "sign_in"):
            self.lab.control.recent(f"{kind}.north.{rest}")

    def test_row_policies_hold_without_application_filters(self):
        import psycopg

        self.submit()
        with psycopg.connect(self.dsn) as db:
            for role, tenant, expected in (
                ("bisim_app", "north", 1),
                ("bisim_app", "south", 0),
                ("bisim_app", "", 0),
            ):
                with db.transaction():
                    db.execute("SET LOCAL ROLE " + role)
                    db.execute("SELECT set_config('bisim.tenant', %s, true)", (tenant,))
                    count = db.execute("SELECT count(*) FROM bisim_control.jobs").fetchone()[0]
                    self.assertEqual(count, expected, (role, tenant))
            for role, query in (
                ("bisim_scheduler", "SELECT request FROM bisim_control.jobs"),
                ("bisim_scheduler", "SELECT * FROM bisim_control.access_grants"),
                ("bisim_app", "SELECT * FROM bisim_control.workers"),
                (None, "SELECT * FROM bisim_control.jobs"),
            ):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
                    if role:
                        db.execute("SET LOCAL ROLE " + role)
                    db.execute(query)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
                db.execute("SET LOCAL ROLE bisim_app")
                db.execute("SELECT set_config('bisim.tenant', 'south', true)")
                db.execute(
                    "INSERT INTO bisim_control.outbox(tenant,job,kind,at) VALUES('north','x','x',0)"
                )

    def test_expired_revoked_and_narrow_grants_start_nothing(self):
        for token in (self.lab.grant("north", ttl=-1), self.lab.grant("north", ["read"])):
            with self.assertRaises(Denied):
                self.lab.control.submit(token, uid(), body())
        job = self.submit()
        user = self.lab.users["north"]
        self.lab.sql(
            "UPDATE bisim_control.access_grants SET revoked=1 WHERE id=%s", (self.lab.ids[user],)
        )
        # Withdrawing the submitting grant also stops queued work before any claim.
        self.assertIsNone(self.lease())
        self.assertEqual(self.lab.control.tick("north", job["id"])["reason"], "grant_expired")

    def test_grant_revoked_during_work_fences_the_worker(self):
        self.submit()
        lease = self.lease()
        self.lab.sql("UPDATE bisim_control.access_grants SET expires=0")
        with self.assertRaisesRegex(Denied, "grant_expired"):
            self.sync(lease, events=[{"source": "1", "message": "late"}])

    def test_lost_device_cannot_claim_or_return_an_artifact(self):
        job = self.submit()
        lease = self.lease()
        self.lab.sql("UPDATE bisim_control.workers SET revoked=1")
        for call in (
            lambda: self.lab.control.claim(self.token),
            lambda: self.lab.control.put(self.token, lease["fence"], "bundle", b"late"),
            lambda: self.lab.control.finish(self.token, lease["fence"], {"state": "verified"}),
        ):
            with self.assertRaisesRegex(Denied, "invalid_worker"):
                call()
        self.assertEqual(self.lab.control.tick("north", job["id"])["state"], "queued")

    def test_private_repositories_need_authorization_and_never_reach_a_model(self):
        private = body(private=True)
        with self.assertRaisesRegex(Denied, "repository_not_authorized"):
            self.submit(data=private)
        self.lab.sql(
            "INSERT INTO bisim_control.repositories VALUES('north','demo/app',7,%s)", (2**40,)
        )
        with self.assertRaisesRegex(Denied, "private_code_disclosure"):
            self.submit(data=migration(private=True))
        with self.assertRaisesRegex(Denied, "repository_not_authorized"):
            self.submit("south", private)
        self.submit(data=private)
        lease = self.lease()
        self.assertEqual(lease["installation"], {"project": "demo/app", "installation": 7})
        self.lab.sql("UPDATE bisim_control.repositories SET expires=0")
        with self.assertRaisesRegex(Denied, "repository_not_authorized"):
            self.sync(lease)

    def test_objects_are_encrypted_resumable_and_bound_to_their_tenant(self):
        self.submit()
        lease = self.lease()
        data = os.urandom(700_000) + b"synthetic-canary"
        first = self.lab.control.put(self.token, lease["fence"], "checkpoint", data, stop_after=1)
        self.assertEqual(first["missing"], [1, 2])
        with self.assertRaisesRegex(Denied, "artifact_unavailable"):
            self.lab.control.get(self.token, lease["fence"], first["digest"])
        done = self.lab.control.put(self.token, lease["fence"], "checkpoint", data)
        self.assertEqual(done["missing"], [])
        self.assertEqual(self.lab.control.get(self.token, lease["fence"], done["digest"]), data)
        files = [p for p in self.lab.folder.rglob("*") if p.is_file()]
        self.assertTrue(files and all(b"synthetic-canary" not in p.read_bytes() for p in files))
        with self.assertRaises(Denied):
            self.lab.control.objects.read("south", done["digest"], 3)
        raw = bytearray(files[0].read_bytes())
        raw[-1] ^= 1
        files[0].write_bytes(raw)
        with self.assertRaisesRegex(Denied, "artifact_changed"):
            self.lab.control.get(self.token, lease["fence"], done["digest"])

    # S06

    def finished(self, tenant="north"):
        job = self.submit(tenant)
        lease = self.lease()
        self.lab.control.put(self.token, lease["fence"], "checkpoint", b"working copy")
        bundle = self.lab.control.put(self.token, lease["fence"], "bundle", b"zip bytes")
        receipt = {"artifact_digest": bundle["digest"], "revoked": False}
        report = {"state": "verified", "eligibility": "verified", "receipt": receipt}
        self.lab.control.finish(self.token, lease["fence"], report)
        return self.lab.control.view(self.lab.users[tenant], job["id"])

    def test_verified_job_downloads_exact_bytes_under_a_current_grant(self):
        job, user = self.finished(), self.lab.users["north"]
        self.assertTrue(job["download"])
        self.assertEqual(self.lab.control.download(user, job["id"], job["revision"]), b"zip bytes")
        with self.assertRaisesRegex(Denied, "stale_revision"):
            self.lab.control.download(user, job["id"], job["revision"] - 1)
        self.lab.sql("UPDATE bisim_control.access_grants SET revoked=1")
        with self.assertRaisesRegex(Denied, "sign_in"):
            self.lab.control.download(user, job["id"], job["revision"])

    def test_revocation_is_irreversible(self):
        job, user = self.finished(), self.lab.users["north"]
        gone = self.lab.control.command(
            user, job["id"], uid(), job["revision"], {"action": "revoke"}
        )
        self.assertEqual((gone["eligibility"], gone["download"]), ("revoked", False))
        with self.assertRaises(Denied):
            self.lab.control.command(user, job["id"], uid(), gone["revision"], {"action": "resume"})

    def test_saturated_tenant_does_not_starve_another(self):
        for _ in range(30):
            self.submit("north")
        for _ in range(5):
            self.submit("south")
        token, order = self.lab.worker(), []
        while lease := self.lab.control.claim(token):
            order.append(lease["tenant"])
            self.lab.control.finish(token, lease["fence"], {"state": "inspected"})
        self.assertEqual(len(order), 35)
        self.assertEqual(order[:10].count("south"), 5, order[:10])

    def test_weights_share_capacity(self):
        self.lab.sql("UPDATE bisim_control.tenants SET weight=3 WHERE tenant='north'")
        for _ in range(20):
            self.submit("north")
            self.submit("south")
        token, order = self.lab.worker(), []
        for _ in range(16):
            lease = self.lab.control.claim(token)
            order.append(lease["tenant"])
            self.lab.control.finish(token, lease["fence"], {"state": "inspected"})
        self.assertIn(order.count("north"), (11, 12, 13))

    def test_full_queue_applies_backpressure_to_one_tenant_only(self):
        self.lab = self.make(max_queued=3)
        for _ in range(3):
            self.submit()
        with self.assertRaisesRegex(Denied, "queue_full"):
            self.submit()
        self.submit("south")

    def test_retention_expires_eligibility_before_erasing_objects(self):
        job, user = self.finished(), self.lab.users["north"]
        self.lab.sql("UPDATE bisim_control.access_grants SET expires=%s", (2**40,))
        count = len([p for p in self.lab.folder.rglob("*") if p.is_file()])
        self.lab.control.offset += 86401
        self.lab.control.sweep()
        left = [p for p in self.lab.folder.rglob("*") if p.is_file()]
        self.assertEqual((count, len(left)), (2, 1))  # the working copy is gone
        self.assertTrue(self.lab.control.view(user, job["id"])["download"])
        self.lab.control.offset += 7 * 86400
        self.lab.control.sweep()
        view = self.lab.control.view(user, job["id"])
        self.assertEqual((view["eligibility"], view["download"]), ("expired", False))
        self.assertEqual([p for p in self.lab.folder.rglob("*") if p.is_file()], [])
        self.assertIn("receipt", view["report"])
        self.lab.control.offset += 30 * 86400
        self.lab.control.sweep()
        with self.assertRaisesRegex(Denied, "record_unavailable"):
            self.lab.control.view(user, job["id"])

    def test_an_active_job_keeps_its_working_copy(self):
        self.submit()
        lease = self.lease()
        done = self.lab.control.put(self.token, lease["fence"], "checkpoint", b"evidence")
        self.lab.sql("UPDATE bisim_control.artifacts SET expires=0")
        self.lab.control.sweep()
        self.assertEqual(
            self.lab.control.get(self.token, lease["fence"], done["digest"]), b"evidence"
        )

    def test_cancellation_fences_running_work(self):
        job = self.submit()
        lease = self.lease()
        view = self.lab.control.view(self.lab.users["north"], job["id"])
        self.lab.control.command(
            self.lab.users["north"], job["id"], uid(), view["revision"], {"action": "stop"}
        )
        with self.assertRaisesRegex(Denied, "lease_lost"):
            self.sync(lease)

    def test_metrics_raise_alerts_for_age_stalls_and_unknown_spend(self):
        self.submit(data=migration())
        calm = self.lab.control.metrics()
        self.assertEqual(calm["alerts"], [])
        lease = self.lease()
        self.submit()
        row = {"id": "c" * 64, "role": "author"}
        self.sync(lease, charges=[row | {"state": "reserved"}])
        self.sync(lease, charges=[row | {"state": "dispatched"}])
        self.lab.control.offset += 700
        found = self.lab.control.metrics()
        self.assertEqual(set(found["alerts"]), {"queue_age", "stalled_work"})
        self.lab.control.coordinate()
        self.assertIn("unknown_spend", self.lab.control.metrics()["alerts"])
        self.assertEqual(found["tenants"]["north"]["running"], 1)

    def test_cost_per_success_counts_failed_attempts(self):
        for state in ("verified", "difference"):
            self.submit(data=migration())
            lease = self.lease()
            row = {"id": uid() * 2, "role": "author"}
            self.sync(lease, charges=[row | {"state": "reserved"}])
            self.sync(lease, charges=[row | {"state": "dispatched"}])
            self.sync(lease, charges=[row | {"state": "settled", "cost": 1.5}])
            report = {
                "state": state,
                "eligibility": "verified" if state == "verified" else "blocked",
            }
            if state == "verified":
                done = self.lab.control.put(self.token, lease["fence"], "bundle", b"z")
                report["receipt"] = {"artifact_digest": done["digest"], "revoked": False}
            self.lab.control.finish(self.token, lease["fence"], report)
        self.assertEqual(self.lab.control.metrics()["cost_per_success"], 3.0)

    def ended(self, report, data=None, checkpoint=True):
        job = self.submit(data=data or migration())
        lease = self.lease()
        if checkpoint:
            self.lab.control.put(self.token, lease["fence"], "checkpoint", b"working copy")
        return self.lab.control.finish(self.token, lease["fence"], report) | {"key": job["id"]}

    def command(self, job, **body):
        user = self.lab.users["north"]
        return self.lab.control.command(user, job["id"], uid(), job["revision"], body)

    def test_unavailable_actions_keep_a_verified_download(self):
        job = self.finished()
        for action in ({"action": "repair"}, {"action": "cases", "cases": []}):
            with self.subTest(action), self.assertRaises(Denied):
                self.command(job, **action)
        self.assertTrue(self.lab.control.view(self.lab.users["north"], job["id"])["download"])

    def test_repair_needs_a_live_working_copy_and_permission_to_start(self):
        report = {"state": "difference", "repairable": True}
        with self.assertRaisesRegex(Denied, "working_copy_expired"):
            self.command(self.ended(report, checkpoint=False), action="repair")
        job = self.ended(report)
        self.assertEqual(self.command(job, action="repair")["state"], "queued")
        job, narrow = self.ended(report), self.lab.grant("north", scopes=("read", "operate"))
        with self.assertRaisesRegex(Denied, "not_authorized"):
            self.lab.control.command(
                narrow, job["id"], uid(), job["revision"], {"action": "repair"}
            )

    def test_resume_applies_the_detected_profile_and_new_providers(self):
        from bisim.auto_profiles import PROFILES

        job = self.ended({"state": "blocked", "detected_profile": "web-app"})
        with self.assertRaisesRegex(Denied, "profile_changed"):
            self.command(job, action="resume", profile="typed-library")
        settings = {"roles": {"author": {"provider": "claude"}}}
        self.command(job, action="resume", profile="web-app", settings=settings)
        row = self.lab.sql("SELECT max_starts,providers FROM bisim_control.jobs")[0]
        self.assertEqual(row, (PROFILES["web-app"]["limit"], ["claude"]))
        lease = self.lease()
        self.assertAlmostEqual(lease["remaining"], PROFILES["web-app"]["seconds"], delta=5)

    def test_failed_commit_keeps_the_previous_working_copy(self):
        self.submit()
        lease = self.lease()
        first = self.lab.control.put(self.token, lease["fence"], "checkpoint", b"first")
        real = self.lab.control._seal

        def lost(*args):
            real(*args)
            raise ConnectionError

        with patch.object(self.lab.control, "_seal", lost), self.assertRaises(ConnectionError):
            self.lab.control.put(self.token, lease["fence"], "checkpoint", b"second")
        found = self.lab.control.get(self.token, lease["fence"], first["digest"])
        self.assertEqual(found, b"first")
        # Once committed, the superseded copy goes away even while the job runs.
        self.lab.control.put(self.token, lease["fence"], "checkpoint", b"second")
        self.lab.control.sweep()
        self.assertEqual(self.lab.sql("SELECT count(*) FROM bisim_control.artifacts")[0][0], 1)

    def test_ordinary_database_owner_can_provision_every_tenant(self):
        import psycopg
        from control_fixture import ROOT

        self.lab.sql("DROP DATABASE IF EXISTS plain")
        self.lab.sql("DROP ROLE IF EXISTS plain_owner")
        self.lab.sql("CREATE ROLE plain_owner LOGIN PASSWORD 'lab-only'")
        self.lab.sql("CREATE DATABASE plain OWNER plain_owner")
        dsn = " ".join(
            p for p in self.owner.split() if not p.startswith(("user=", "password=", "dbname="))
        )
        dsn += " dbname=plain user=plain_owner password=lab-only"
        with psycopg.connect(dsn, autocommit=True) as db:
            db.execute((ROOT / "scripts/control.sql").read_text())
            db.execute("INSERT INTO bisim_control.tenants(tenant) VALUES('north')")
            count = db.execute("SELECT count(*) FROM bisim_control.tenants").fetchone()[0]
        self.assertEqual(count, 1)

    def test_one_retention_failure_does_not_stop_other_tenants(self):
        north, south = self.finished("north"), self.finished("south")
        self.lab.control.offset += 8 * 86400
        key = self.lab.control.objects.keys.pop("north")
        with self.assertRaisesRegex(Denied, "retention_incomplete"):
            self.lab.control.sweep()
        rows = dict(self.lab.sql("SELECT tenant,count(*) FROM bisim_control.artifacts GROUP BY 1"))
        self.assertEqual(rows, {"north": 2})
        self.assertIn("retention_overdue", self.lab.control.metrics()["alerts"])
        self.lab.control.objects.keys["north"] = key
        self.lab.control.sweep()
        self.assertEqual(self.lab.sql("SELECT count(*) FROM bisim_control.artifacts")[0][0], 0)
        self.assertNotEqual(north["id"], south["id"])

    def test_waiting_job_without_a_working_copy_expires(self):
        job = self.submit()
        self.lab.sql("UPDATE bisim_control.access_grants SET revoked=1")
        self.assertEqual(self.lab.control.tick("north", job["id"])["state"], "waiting")
        self.lab.control.sweep()
        self.assertEqual(self.lab.control.tick("north", job["id"])["state"], "waiting")
        self.lab.control.offset += 86401
        self.lab.control.sweep()
        self.assertEqual(self.lab.control.tick("north", job["id"])["state"], "stopped")
        self.lab.control.offset += 31 * 86400
        self.lab.control.sweep()
        self.assertEqual(self.lab.sql("SELECT count(*) FROM bisim_control.jobs")[0][0], 0)

    def test_acknowledged_spend_stops_alerting_and_costs_share_one_window(self):
        job = self.submit(data=migration())
        lease = self.lease()
        row = {"id": "c" * 64, "role": "author"}
        self.sync(lease, charges=[row | {"state": "reserved"}])
        self.sync(lease, charges=[row | {"state": "dispatched"}])
        self.lab.control.offset += 61
        view = self.lab.control.tick("north", job["id"])
        self.assertIn("unknown_spend", self.lab.control.metrics()["alerts"])
        self.command({**view, "id": job["id"]}, action="resume", acknowledge=True)
        self.assertNotIn("unknown_spend", self.lab.control.metrics()["alerts"])
        self.lab.sql("UPDATE bisim_control.charges SET cost=5, state='settled'")
        self.assertEqual(self.lab.control.metrics()["cost"], 5)
        self.lab.control.offset += 8 * 86400
        self.assertEqual(self.lab.control.metrics()["cost"], 0)

    def test_trace_context_is_opaque_and_follows_the_lease(self):
        job = self.submit()
        lease = self.lease()
        self.assertRegex(lease["trace"], "^00-[0-9a-f]{32}-[0-9a-f]{16}-01$")
        self.assertEqual(
            lease["trace"], self.lab.control.view(self.lab.users["north"], job["id"])["trace"]
        )

    def test_disabling_new_jobs_keeps_receipts_and_downloads(self):
        job, user = self.finished(), self.lab.users["north"]
        os.environ["BISIM_AUTONOMOUS"] = "0"
        self.addCleanup(os.environ.pop, "BISIM_AUTONOMOUS", None)
        with self.assertRaisesRegex(Denied, "automatic_starts_disabled"):
            self.submit(data=migration())
        self.submit()  # Inspection stays available.
        self.assertEqual(self.lab.control.download(user, job["id"], job["revision"]), b"zip bytes")

    def test_history_replays_to_the_stored_state_without_effects(self):
        job = self.finished()
        rows = self.lab.control.events(self.lab.users["north"], job["id"], 0)["events"]
        self.assertEqual(replay((r["seq"], r["state"]) for r in rows), job["state"])
        self.assertTrue(threading.active_count() < 40)


if __name__ == "__main__":
    unittest.main()
