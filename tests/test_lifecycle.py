"""Run retention, visibility, and safe recovery independent of the transport."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from bisim.registry import Registry, RegistryError

DAY = 86400


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.reg = Registry(self.home)
        self.plan = {"flows": ["retail"], "engine": "0.2.0"}

    def test_local_cursors_are_exclusive_and_recover_in_bounded_pages(self):
        row, _ = self.reg.register(self.plan)
        key = row["id"]
        self.reg.claim(key)
        for index in range(21):
            self.reg.progress(key, f"stage-{index}")
        self.reg.finish(key, {}, 0)
        current, events = self.reg.status(key)
        self.assertEqual(current["state"], "finished")
        self.assertEqual(len(events), 16)
        _, rest = Registry(self.home).status(key, events[-1]["sequence"])
        self.assertEqual([e["sequence"] for e in events + rest], list(range(1, 25)))
        self.assertEqual(rest[-1]["stage"], "finished")
        self.assertEqual(self.reg.status(key, 24), (current, []))
        for after in (-1, True, "4", 2**64):
            with self.assertRaises(RegistryError):
                self.reg.status(key, after)

    def test_auditing_uses_only_fixed_fields_and_public_actor_roles(self):
        marker = "synthetic-private-value"
        row, _ = self.reg.register(self.plan, marker, actor="viewer")
        key = row["id"]
        self.reg.claim(key)
        self.reg.finish(key, {"private": marker}, 0)
        self.reg.audit(key, "read")
        self.reg.audit(key, "export", actor="cli")
        self.reg.audit(key, "deny")
        with self.assertRaises(RegistryError):
            self.reg.audit(key, marker)
        with self.assertRaises(RegistryError):
            self.reg.audit(key, "read", actor=marker)
        self.reg.purge(key)
        history = self.reg.history(key)
        self.assertEqual(history[0]["actor"], "viewer")
        self.assertEqual(
            [event["action"] for event in history],
            ["queued", "running", "finished", "read", "export", "deny", "purged"],
        )
        self.assertEqual(history[4]["destination"], "file")
        self.assertEqual(history[5]["outcome"], "denied")
        self.assertNotIn(marker, json.dumps(history))

    def test_automatic_expiry_revokes_agent_and_operator_evidence_then_metadata(self):
        with patch("time.time", return_value=1000) as clock:
            row, _ = self.reg.register(self.plan, "same", owner="one")
            key = row["id"]
            self.reg.claim(key)
            self.reg.finish(key, {"test": "synthetic-marker"}, 0)
            clock.return_value += 7 * DAY - 1
            self.assertEqual(self.reg.get(key)["result"]["test"], "synthetic-marker")
            clock.return_value += 1
            expired, events = self.reg.owned_run(key, "one")
            self.assertEqual((expired["state"], expired["exit_code"]), ("purged", 2))
            self.assertEqual(events[-1]["stage"], "expired")
            self.assertIsNone(expired["result"])
            self.assertEqual(self.reg.register(self.plan, "same", owner="one"), (expired, False))
            self.assertNotIn(b"synthetic-marker", self.reg.path.read_bytes())
            child, _ = self.reg.register(self.plan, "new", key, owner="one")
            self.reg.cancel(child["id"])
            clock.return_value += 23 * DAY
            with self.assertRaises(RegistryError):
                self.reg.get(key)
            self.assertNotIn(key.encode(), self.reg.path.read_bytes())
            self.assertEqual(len(self.reg.owned_runs("one")), 1)
            self.assertIsNone(self.reg.get(child["id"])["parent_id"])
            with self.assertRaises(RegistryError):
                self.reg.history(key)

    def test_proposal_retention_does_not_follow_a_later_verification(self):
        with patch("time.time", return_value=1000) as clock:
            with self.reg.migration() as (task, *_):
                task.update(id="test", content="private-synthetic")
            clock.return_value += DAY
            with self.reg.migration("test") as (_, _, _, enqueue, _):
                key = enqueue(self.plan)["id"]
            self.reg.claim(key)
            self.reg.finish(key, {"evidence": True}, 0)
            clock.return_value += 6 * DAY
            with self.assertRaises(RegistryError), self.reg.migration("test"):
                pass
            self.assertNotIn(b"private-synthetic", self.reg.path.read_bytes())
            self.assertEqual(self.reg.get(key)["result"], {"evidence": True})
            clock.return_value += DAY
            self.assertIsNone(self.reg.get(key)["result"])

    def test_waiting_agent_jobs_renew_while_worker_remains_responsive(self):
        with patch("time.time", return_value=1000) as clock:
            self.reg.poll_worker("one", "grant", "token")
            keys = [
                self.reg.register(self.plan, req, owner="one", grant="grant")[0]["id"]
                for req in ("first", "second", "third")
            ]
            self.reg.claim(keys[0])
            for _ in range(110):
                clock.return_value += 9
                self.reg.progress(keys[0], "evaluating")
                self.assertEqual(self.reg.poll_worker("one", "grant", "token"), keys[1])
            self.assertEqual(self.reg.get(keys[2])["state"], "queued")
            self.reg.finish(keys[0], {}, 0)
            self.assertTrue(self.reg.claim(keys[1]))
            self.assertFalse(self.reg.claim(keys[2]))

    def test_interrupted_slot_preserves_complete_cases_and_fences_late_workers(self):
        token = "1" * 32
        with patch("time.time", return_value=1000) as clock:
            first = self.reg.register(self.plan)[0]["id"]
            next_run = self.reg.register(self.plan)[0]["id"]
            self.assertTrue(self.reg.claim(first, lease=token))
            self.assertFalse(self.reg.claim(next_run))
            partial = {
                "cases": [{"flow": "wholesale", "verdict": "regression"}],
                "reason": "in_progress",
                "verdict": "regression",
                "coverage": {"complete": False, "unfinished": ["retail"]},
            }
            self.reg.progress(first, "retail.candidate", checkpoint=partial)
            with self.assertRaises(RegistryError):
                self.reg.finish(first, {}, 0, lease="2" * 32)
            self.assertEqual(self.reg.abandoned(), [])
            clock.return_value += 12
            self.assertTrue(self.reg.renew(token))
            clock.return_value += 12
            self.assertEqual(self.reg.get(first)["state"], "running")
            clock.return_value += 5
            restarted = Registry(self.home)
            self.assertFalse(restarted.renew(token))
            self.assertTrue(self.reg.cancelled(first))
            self.assertEqual(restarted.abandoned(), [token])
            stale = self.reg.finish(first, {"verdict": "pass"}, 0, lease=token)
            self.assertEqual((stale["stage"], stale["exit_code"]), ("interrupted", 4))
            self.assertEqual(stale["result"], {**partial, "reason": "interrupted"})
            restarted.released(token)
            self.assertTrue(restarted.claim(next_run))
            self.assertEqual(restarted.abandoned(), [])

    def test_runner_renews_even_while_waiting_for_the_browser(self):
        key = self.reg.register(self.plan)[0]["id"]
        token = "2" * 32
        self.reg.claim(key, lease=token)
        renewed = Event()
        original = self.reg.renew

        def renew(lease):
            self.assertEqual(lease, token)
            result = original(lease)
            renewed.set()
            return result

        with (
            patch.object(self.reg, "renew", side_effect=renew),
            self.reg.heartbeat(token, interval=0.05),
        ):
            self.assertTrue(renewed.wait(timeout=5))
        self.reg.finish(key, {}, 0, lease=token)
        self.assertFalse(self.reg.renew(token))
        self.assertEqual(self.reg.abandoned(), [])
