"""Exercise the public registry from independent clients in a private directory."""

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from bisim.registry import Registry, RegistryError


class RegistryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.registry = Registry(self.root)
        self.plan = {"flows": ["wholesale", "retail"], "revisions": {"candidate": "v2"}}

    def enqueue(self):
        row, created = self.registry.register(self.plan)
        self.assertTrue(created)
        return row["id"]

    def test_agent_run_ownership_and_event_recovery(self):
        self.enqueue()
        mine, _ = self.registry.register(self.plan, "same", owner="one")
        other, _ = self.registry.register(self.plan, "same", owner="two")
        self.assertNotEqual(mine["id"], other["id"])
        self.assertEqual(self.registry.owned_runs("one"), [mine])
        with self.assertRaises(RegistryError):
            self.registry.owned_run(other["id"], "one")
        with self.assertRaises(RegistryError):
            self.registry.register(self.plan, "new", other["id"], owner="one")
        self.registry.cancel(mine["id"])
        row, events = Registry(self.root).owned_run(mine["id"], "one")
        self.assertEqual(row["state"], "cancelled")
        self.assertEqual([e["stage"] for e in events], ["queued", "cancelled"])
        _, tail = self.registry.owned_run(mine["id"], "one", events[0]["sequence"])
        self.assertEqual(tail, events[1:])

    def test_one_live_worker_per_grant_no_orphaned_registration(self):
        def submit():
            return self.registry.register(self.plan, "request", owner="client", grant="grant")[0]

        with patch("time.time", return_value=1000) as clock:
            with self.assertRaises(RegistryError):
                submit()
            self.assertEqual(self.registry.list_runs(), [])
            self.assertIsNone(self.registry.poll_worker("client", "grant", "first"))
            with self.assertRaises(RegistryError):
                self.registry.poll_worker("client", "grant", "second")
            row = submit()
            self.assertEqual(self.registry.poll_worker("client", "grant", "first"), row["id"])
            clock.return_value += 30
            self.assertFalse(self.registry.worker_ready("client", "grant"))
            self.assertIsNone(self.registry.poll_worker("client", "grant", "second"))
            self.assertEqual(self.registry.get(row["id"])["state"], "cancelled")
            self.registry.stop_worker("client", "first")
            self.assertTrue(self.registry.worker_ready("client", "grant"))
            self.registry.stop_worker("client", "second")
            self.assertFalse(self.registry.worker_ready("client", "grant"))

    def test_retries_are_bound_to_the_plan_and_parent(self):
        first, created = self.registry.register(self.plan, "request")
        self.assertTrue(created)
        self.assertRegex(first["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(first["plan"], self.plan)
        self.assertEqual(first["state"], "queued")
        self.assertIsNone(first["result"])
        self.assertIsNone(first["exit_code"])
        client = Registry(self.root)
        reordered = dict(reversed(self.plan.items()))
        self.assertEqual(client.register(reordered, "request"), (first, False))
        with self.assertRaises(RegistryError):
            client.register({"flows": ["retail"]}, "request")
        with self.assertRaises(RegistryError):
            client.register(self.plan, "request", first["id"])
        repeat, created = client.register(self.plan, "repeat", first["id"])
        self.assertTrue(created)
        self.assertEqual(repeat["parent_id"], first["id"])
        self.assertNotEqual(first["id"], repeat["id"])
        self.assertEqual(self.registry.list_runs(), [repeat, first])
        json.dumps(repeat, allow_nan=False)

    def test_project_scoping_and_safe_errors(self):
        foreign = self.enqueue()
        other = self.root / "second"
        other.mkdir()
        client = Registry(other)
        for token in (foreign, "synthetic-private-marker"):
            with self.assertRaises(RegistryError) as error:
                client.get(token)
            self.assertNotIn(token, str(error.exception))
            with self.assertRaises(RegistryError):
                client.register(self.plan, parent_id=token)
        with self.assertRaises(RegistryError):
            client.register({"amount": float("nan")})
        self.assertEqual(client.list_runs(), [])

    def test_existing_file_link_cannot_redirect_registry_writes(self):
        other = self.root / "other"
        other.mkdir()
        target = self.root / "unrelated"
        target.touch()
        try:
            (other / "runs.sqlite3").hardlink_to(target)
        except OSError:
            self.skipTest("Hard links are unavailable.")
        with self.assertRaises(RegistryError):
            Registry(other)
        self.assertEqual(target.read_bytes(), b"")

    def test_concurrent_retries_and_claims_have_one_winner(self):
        start = Barrier(4, timeout=10)

        def worker(_):
            client = Registry(self.root)
            start.wait()
            row, created = client.register(self.plan, "same-request")
            return created, client.claim(row["id"])

        with ThreadPoolExecutor(max_workers=4) as pool:
            created, claimed = zip(*pool.map(worker, range(4)))
        self.assertEqual(sum(created), 1)
        self.assertEqual(sum(claimed), 1)
        self.assertEqual(len(self.registry.list_runs()), 1)

    def test_queue_is_fifo_and_success_requires_a_claim(self):
        first, second = self.enqueue(), self.enqueue()
        self.assertFalse(self.registry.claim(second))
        with self.assertRaises(RegistryError):
            self.registry.finish(second, {"verdict": "pass"}, 0)
        self.assertTrue(self.registry.claim(first))
        self.assertFalse(self.registry.claim(second))
        self.registry.progress(first, "evaluating")
        self.assertEqual(self.registry.get(first)["stage"], "evaluating")
        result = {"verdict": "regression", "coverage": {"retail": True}}
        final = self.registry.finish(first, result, 1)
        self.assertEqual(final["state"], "finished")
        self.assertEqual(final["exit_code"], 1)
        self.assertEqual(final["result"], result)
        self.assertEqual(Registry(self.root).get(first), final)
        self.assertEqual(self.registry.cancel(first), final)
        self.assertEqual(self.registry.finish(first, {}, 0), final)
        self.assertTrue(self.registry.claim(second))

    def test_preparation_failure_or_queued_cancel_releases_queue(self):
        first, second, third = self.enqueue(), self.enqueue(), self.enqueue()
        error = self.registry.finish(first, {"reason": "launch failed"}, 4)
        self.assertEqual(error["state"], "error")
        cancelled = self.registry.cancel(second)
        self.assertEqual(cancelled["state"], "cancelled")
        self.assertEqual(cancelled["exit_code"], 5)
        self.assertTrue(self.registry.cancelled(second))
        self.assertEqual(self.registry.cancel(second), cancelled)
        self.assertFalse(self.registry.claim(second))
        self.assertTrue(self.registry.claim(third))

    def test_running_cancellation_holds_slot_until_cleanup_and_blocks_pass(self):
        first, second = self.enqueue(), self.enqueue()
        self.registry.claim(first)
        client = Registry(self.root)
        self.assertFalse(client.cancelled(first))
        pending = client.cancel(first)
        self.assertTrue(self.registry.cancelled(first))
        self.assertEqual(pending["state"], "running")
        self.assertEqual(client.cancel(first), pending)
        self.assertFalse(client.claim(second))
        final = self.registry.finish(first, {"verdict": "pass"}, 0)
        self.assertEqual(final["state"], "cancelled")
        self.assertEqual(final["exit_code"], 5)
        self.assertIsNone(final["result"])
        self.assertEqual(client.cancel(first), final)
        self.assertTrue(client.claim(second))

    def test_interruption_preserves_incomplete_coverage_and_rejects_pass(self):
        for verdict in ("inconclusive", "pass"):
            with self.subTest(verdict=verdict):
                run_id = self.enqueue()
                self.registry.claim(run_id)
                result = {"verdict": verdict, "coverage": {"complete": False}}
                row = self.registry.finish(run_id, result, 5)
                self.assertEqual(row["state"], "cancelled")
                self.assertEqual(row["result"], result if verdict == "inconclusive" else None)
                self.assertTrue(self.registry.cancelled(run_id))

    def test_cancelled_run_keeps_a_confirmed_regression_and_unfinished_work(self):
        run_id = self.enqueue()
        self.registry.claim(run_id)
        self.registry.cancel(run_id)
        result = {
            "verdict": "regression",
            "first_difference": {"step": "Save", "expected": 9000, "actual": 10000},
            "coverage": {"complete": False, "unfinished": ["retail"]},
        }
        row = self.registry.finish(run_id, result, 5)
        self.assertEqual(row["state"], "cancelled")
        self.assertEqual(row["exit_code"], 5)
        self.assertEqual(row["result"], result)

    def test_purge_rejects_queue_and_active_run_even_during_cancellation(self):
        queued = self.enqueue()
        with self.assertRaises(RegistryError):
            self.registry.purge(queued)
        self.assertTrue(self.registry.claim(queued))
        self.registry.cancel(queued)
        with self.assertRaises(RegistryError):
            self.registry.purge(queued)
        self.assertEqual(self.registry.get(queued)["state"], "running")

    def test_purge_erases_result_without_reopening_run_or_request_key(self):
        row, _ = self.registry.register(self.plan, "request")
        run_id = row["id"]
        self.registry.claim(run_id)
        result = {"verdict": "pass", "evidence": "synthetic-marker"}
        final = self.registry.finish(run_id, result, 0)
        purged = self.registry.purge(run_id)
        self.assertEqual(purged["state"], "purged")
        self.assertEqual(purged["exit_code"], 2)
        self.assertIsNone(purged["result"])
        self.assertEqual(purged["finished_at"], final["finished_at"])
        self.assertEqual(purged["plan"], self.plan)
        client = Registry(self.root)
        self.assertEqual(client.list_runs(), [purged])
        self.assertEqual(client.purge(run_id), purged)
        self.assertEqual(client.register(self.plan, "request"), (purged, False))
        self.assertFalse(client.claim(run_id))
        self.assertEqual(client.finish(run_id, result, 0), purged)

    def test_invalid_result_cannot_publish_a_partial_record(self):
        run_id = self.enqueue()
        self.registry.claim(run_id)
        with self.assertRaises(RegistryError):
            self.registry.finish(run_id, {"observations": {1, 2}}, 0)
        self.assertEqual(self.registry.get(run_id)["state"], "running")
        final = self.registry.finish(run_id, {"verdict": "inconclusive"}, 2)
        self.assertEqual(final["state"], "finished")
        self.assertEqual(final["exit_code"], 2)

    def test_abandoned_registration_cannot_permanently_block_a_live_worker(self):
        with patch("time.time", return_value=1000) as clock:
            abandoned, waiting = self.enqueue(), self.enqueue()
            clock.return_value += 600
            self.assertFalse(self.registry.claim(waiting))
            clock.return_value += 301
            self.assertTrue(self.registry.claim(waiting))
            self.assertEqual(self.registry.get(abandoned)["stage"], "interrupted")
            self.assertFalse(self.registry.claim(abandoned))

    def test_progress_renews_lease_and_expiry_fences_late_results(self):
        first, second = self.enqueue(), self.enqueue()
        with patch("time.time", return_value=1000) as clock:
            self.assertTrue(self.registry.claim(first))
            clock.return_value += 600
            self.registry.progress(first, "evaluating")
            clock.return_value += 600
            self.assertFalse(self.registry.claim(second))
            clock.return_value += 301
            self.assertTrue(self.registry.claim(second))
            late = self.registry.finish(first, {"verdict": "pass"}, 0)
            self.assertEqual(late["state"], "error")
            self.assertEqual(late["stage"], "interrupted")
            self.assertIsNone(late["result"])
            self.assertEqual(late["exit_code"], 4)
