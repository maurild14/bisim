"""Completion, fencing and interruption controls for both guided worker counts."""

import os
import time
from unittest.mock import patch

import test_repo_compare as compare
from test_repo_decisions import wrong

from bisim import repo_driver, repo_service
from bisim.repo_store import Store


class Completion(compare.Base):
    install = compare.CompareTests.install

    def start(self):
        with patch.object(repo_driver, "observe", compare.observe):
            return compare.CompareTests.start(self)

    def assert_partial(self, key, reason):
        status = self.cli("status", key)
        self.assertEqual(status["progress"]["completed"], 3)
        run = self.cli("show", status["history"][-1])
        self.assertEqual(run["reason"], reason)
        self.assertEqual(run["verdict"], "regression")
        self.assertEqual(run["first_difference"]["case"], "challenge")
        self.assertFalse(run["project_verified"])
        self.assertFalse(run["coverage"]["complete"])
        self.assertNotIn("private", run)
        item = Store().read(run["id"])
        case = item["private"]["challenge"]["completion"]
        self.assertEqual(set(case["observed_us"]), {"R1", "R2", "T"})
        self.assertEqual(case["lease"], item["private"]["control"]["completion"]["lease"])
        self.assertEqual(len(case["lease"]), 32)
        self.cli("ci", run["id"], code=1)
        self.cli("accept", run["id"], "--digest", run["digest"], "--confirm", code=3)

    def test_cancel_after_final_return_before_poll(self):
        original = repo_service.observe_cases
        for workers in ("1", "2"):
            with self.subTest(workers=workers), patch.dict(os.environ, BISIM_REPO_WORKERS=workers):
                key = self.start()

                def cancel(*args, key=key, **kwargs):
                    for result in original(*args, **kwargs):
                        if result[1]["id"] == "challenge":
                            self.cli("cancel", key, code=5)
                        yield result

                with (
                    patch.object(repo_driver, "observe", wrong),
                    patch.object(repo_service, "observe_cases", cancel),
                ):
                    self.cli("run", key, "--confirm", code=5)
                self.assert_partial(key, "cancelled")

    def test_deadline_after_final_validation_before_storage(self):
        original = repo_service.save_case
        for workers in ("1", "2"):
            with self.subTest(workers=workers), patch.dict(os.environ, BISIM_REPO_WORKERS=workers):
                key = self.start()
                clock = [time.time()]

                def delay(
                    store,
                    ws,
                    checkpoint,
                    op,
                    total,
                    case,
                    readings,
                    observed,
                    deadline,
                    clock=clock,
                ):
                    if case == "challenge":
                        clock[0] = deadline + 1
                    original(store, ws, checkpoint, op, total, case, readings, observed, deadline)

                with (
                    patch.object(repo_driver, "observe", wrong),
                    patch.object(repo_service, "save_case", delay),
                    patch("time.time", side_effect=lambda clock=clock: clock[0]),
                ):
                    self.cli("run", key, "--confirm", code=1)
                self.assert_partial(key, "deadline")

    def test_late_discrepancy_cannot_create_a_regression(self):
        for workers in ("1", "2"):
            with self.subTest(workers=workers), patch.dict(os.environ, BISIM_REPO_WORKERS=workers):
                key = self.start()
                clock = [time.time()]

                def delay(profile, path, role, case, clock=clock, **kwargs):
                    reading = wrong(profile, path, role, case, **kwargs)
                    if case["id"] == "challenge" and role == "T":
                        clock[0] += 1900
                    return reading

                with (
                    patch.object(repo_driver, "observe", delay),
                    patch("time.time", side_effect=lambda clock=clock: clock[0]),
                ):
                    result = self.cli("run", key, "--confirm", code=2)
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertIn(
                    {"reason": "late_observation", "case": "challenge"},
                    result["coverage"]["gaps"],
                )
                self.assertNotIn("challenge", Store().read(result["id"])["private"])

    def test_cancel_during_observation_fences_late_worker(self):
        key = self.start()

        def cancel(profile, path, role, case, **kwargs):
            if role == "T" and case["id"] == "challenge":
                repo_service.execute({"action": "cancel", "id": key})
            return wrong(profile, path, role, case, **kwargs)

        with patch.object(repo_driver, "observe", cancel):
            self.cli("run", key, "--confirm", code=5)
        status = self.cli("status", key)
        self.assertEqual(status["state"], "cancelled")
        self.assertEqual(status["progress"]["completed"], 2)
        self.assertNotIn("challenge", Store().read(status["history"][0])["private"])
