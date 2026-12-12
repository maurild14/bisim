"""A gate can accept only the two complete cases produced under its own policy."""

import json
import os
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bisim.sandbox import Sandbox
from bisim.source import ConfigurationError
from scripts import advisory as gate
from scripts import github_advisory as gh

BASE = "4968138589ce6ce2147d1168fc5ed8fe22587bc8"
FIX = "994423313e840a6bf1331ee2197fb993ae1cd762"
LOST = "1c9ef4974a7130da15570a503ce5e9c1de97f43a"
TREE = "b3babbced6da2584594f422380c9a479f5a00c2b"
IMAGE = "sha256:" + "1" * 64
RUN = gate.Review("pilot/checkout", "e" * 40, BASE, FIX, 15, 1)


class Store:
    def diagnose(self):
        return {
            "image": IMAGE,
            "network": "loopback",
            "privileged": False,
            "reader": "sqlite",
            "node": "v24.0.0",
            "chromium": "144.0.0.0",
        }

    def observe(self, source, flow, *, reader):
        price = 9000 if flow == "wholesale" else 10000
        stored = 10000 if source.revision == LOST else price
        return {
            "confirmation": price,
            "review": price,
            "orders": [{"amount": stored, "quantity": 1, "currency": "USD", "sku": "SKU-01"}]
            if reader
            else None,
        }


def verify(review=RUN, runner=None):
    approval = gate.approve(review, gate.store_tree(review.candidate))
    return gate.verify(approval, runner or Store(), IMAGE)


class GateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.approved = gate.approve(RUN, TREE)
        cls.proof = verify()

    def judge(self, proof, job="success"):
        return gate.judge(self.approved, IMAGE, job, json.dumps(proof))

    def test_complete_pass_and_private_values_omitted(self):
        self.assertEqual(self.judge(self.proof)["verdict"], "pass")
        self.assertNotIn("folder", json.dumps(self.proof))
        self.assertNotIn("trace", json.dumps(self.proof))
        self.assertNotIn("screenshot", json.dumps(self.proof))

    def test_privacy_failure_prevents_output_even_when_checkout_passes(self):
        execute = gate.execute

        def compromised(*args):
            row = execute(*args)
            row["result"]["cases"][0]["evidence"]["candidate"]["private"] = "private-marker"
            return row

        with (
            patch.object(gate, "execute", side_effect=compromised),
            self.assertRaises(ConfigurationError) as blocked,
        ):
            verify()
        self.assertNotIn("private-marker", str(blocked.exception))

    def test_target_policy_refuses_unreviewed_code_and_wrong_origin(self):
        for tree in ("1" * 40, "", TREE.upper()):
            with self.assertRaises(ValueError):
                gate.approve(RUN, tree)
        with self.assertRaises(ValueError):
            gate.approve(replace(RUN, reference=LOST), TREE)
        with self.assertRaises(ValueError):
            gate.verify(self.approved, Store(), "sha256:" + "c" * 64)

    def test_regression_cannot_become_a_pass_by_relabelling_the_result(self):
        request = replace(RUN, candidate=LOST)
        proof = verify(request)
        approved = gate.approve(request, gate.store_tree(LOST))
        verdict = gate.judge(approved, IMAGE, "success", json.dumps(proof))
        self.assertEqual(verdict["verdict"], "regression")
        self.assertEqual(verdict["cases"][0]["first_difference"]["actual"], 10000)
        proof["verdict"] = "pass"
        with self.assertRaises(ValueError):
            gate.judge(approved, IMAGE, "success", json.dumps(proof))

    def test_cancel_skip_fail_and_missing_results_cannot_pass(self):
        for job in ("failure", "cancelled", "skipped", ""):
            with self.assertRaises(ValueError):
                self.judge(self.proof, job)
        for proof in ("", "null", "{}", "x" * 20000):
            with self.assertRaises(ValueError):
                gate.judge(self.approved, IMAGE, "success", proof)

    def test_run_bindings_cannot_transfer_and_rollback_requires_fresh_evidence(self):
        for key in self.proof["manifest"]:
            proof = deepcopy(self.proof)
            proof["manifest"][key] = "foreign"
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.judge(proof)
        rollback = replace(RUN, trusted="f" * 40, run=16)
        approved = gate.approve(rollback, TREE)
        with self.assertRaises(ValueError):
            gate.judge(approved, IMAGE, "success", json.dumps(self.proof))
        self.assertEqual(
            gate.judge(approved, IMAGE, "success", json.dumps(verify(rollback)))["verdict"], "pass"
        )

    def test_incomplete_or_untrusted_evidence_does_not_pass(self):
        for change in (
            lambda p: p["cases"].pop(),
            lambda p: p["cases"].reverse(),
            lambda p: p["cases"][0]["evidence"].update(candidate=None),
            lambda p: p["cases"][0]["evidence"]["candidate"].update(orders=None),
            lambda p: p["cases"][0]["evidence"]["candidate"].update(trace=["private-marker"]),
            lambda p: p["cases"][0]["evidence"]["candidate"]["orders"][0].update(quantity=True),
            lambda p: p.update(complete=False),
        ):
            proof = deepcopy(self.proof)
            change(proof)
            with self.assertRaises(ValueError):
                self.judge(proof)

    def test_mandatory_reader_gap_stays_inconclusive(self):
        with patch.object(Store, "observe", return_value={"issue": "missing_reader"}):
            proof = verify()
        self.assertEqual(self.judge(proof)["verdict"], "inconclusive")

    @unittest.skipUnless(
        os.getenv("BISIM_ADVISORY_E2E") == "1", "requires isolated Chromium runtime"
    )
    def test_historical_advisories(self):
        for revision, expected in (
            (FIX, "pass"),
            (LOST, "regression"),
            ("fcccaeb668cade97ab481d8ce986ce63f18976a1", "inconclusive"),
        ):
            with self.subTest(revision=revision):
                request = replace(RUN, trusted=gate.object_id("HEAD"), candidate=revision)
                approval = gate.approve(request, gate.store_tree(revision))
                box = Sandbox()
                proof = gate.verify(approval, box, box.image)
                verdict = gate.judge(approval, box.image, "success", json.dumps(proof))
                self.assertEqual(verdict["verdict"], expected)
                self.assertEqual(verdict["coverage"]["complete"], expected != "inconclusive")
                if expected == "regression":
                    self.assertEqual(verdict["cases"][0]["first_difference"]["actual"], 10000)


class GitHubAdvisoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name) / "job"
        self.summary = Path(tmp.name) / "summary"
        self.env = {
            "GITHUB_REPOSITORY": RUN.repository,
            "GITHUB_EVENT_NAME": "workflow_run",
            "GITHUB_WORKFLOW_SHA": BASE,
            "GITHUB_WORKFLOW_REF": f"{RUN.repository}/{gh.WORKFLOW}@refs/heads/main",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_SHA": BASE,
            "GITHUB_RUN_ID": "15",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_OUTPUT": str(self.output),
            "GITHUB_STEP_SUMMARY": str(self.summary),
            "IMAGE": IMAGE,
            "REPORT_JOB": "success",
            "REPORT_ATTEMPT": "1",
            "VERIFY_JOB": "success",
            "PREVIOUS": "",
        }
        self.review = replace(RUN, trusted=BASE, pull=42)
        self.pr = {
            "number": 42,
            "base": {"sha": BASE, "ref": "main", "repo": {"id": 123}},
            "head": {"sha": FIX},
            "state": "open",
        }
        self.event = {
            "repository": {"full_name": RUN.repository, "default_branch": "main", "id": 123},
            "action": "requested",
            "workflow_run": {
                "event": "pull_request",
                "path": ".github/workflows/checkout-request.yml",
                "repository": {"full_name": RUN.repository},
                "pull_requests": [self.pr],
                "head_sha": FIX,
            },
        }
        self.tip = BASE
        self.posts = []
        self.previous = []
        patches = [
            patch.object(gh, "request", side_effect=self.api),
            patch.object(gh, "object_id", return_value=BASE),
            patch.dict(os.environ, self.env),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def api(self, repo, endpoint, body=None):
        self.assertEqual(repo, RUN.repository)
        if body:
            self.posts.append((endpoint, body))
            return {}
        if endpoint == "git/ref/heads/main":
            return {"object": {"sha": self.tip}}
        if endpoint == "pulls/42":
            return self.pr
        if endpoint == "git/commits/" + FIX:
            return {"sha": FIX, "tree": {"sha": "a" * 40}}
        for digest, folder, child in (("a" * 40, "examples", "b" * 40), ("b" * 40, "store", TREE)):
            if endpoint == "git/trees/" + digest:
                return {
                    "sha": digest,
                    "truncated": False,
                    "tree": [
                        {"path": folder, "type": "tree", "sha": child},
                        {"path": "private-marker", "type": "blob", "sha": "c" * 40},
                    ],
                }
        if endpoint.startswith("actions/workflows/advisory.yml/runs?"):
            return {"workflow_runs": self.previous}
        self.fail("Unexpected network request.")

    def test_preparation_verification_report_and_separate_status(self):
        review = gh.review_event(self.env, self.event)
        self.assertEqual(review, self.review)
        self.assertTrue(gh.run("prepare", review))
        self.assertEqual(self.output.read_text().strip(), f"tree={TREE}")
        with patch.object(gh, "Sandbox", return_value=Store()), patch.dict(os.environ, TREE=TREE):
            self.assertTrue(gh.run("verify", review))
        proof = self.output.read_text().splitlines()[-1].removeprefix("proof=")
        self.assertNotIn("private-marker", proof)
        with patch.dict(os.environ, PROOF=proof):
            self.assertTrue(gh.run("report", review))
        summary = self.summary.read_text(encoding="utf-8")
        self.assertIn("wholesale | pass | complete", summary)
        self.assertIn("retail | pass | complete", summary)
        self.assertNotIn("private-marker", summary)
        self.assertEqual(self.posts, [])
        self.assertTrue(gh.run("status", review))
        self.assertEqual(self.posts[0][0], f"statuses/{FIX}")
        self.assertEqual(self.posts[0][1]["state"], "success")
        self.assertEqual(
            self.posts[0][1]["target_url"], "https://github.com/pilot/checkout/actions/runs/15"
        )

    def test_wrong_branch_verifier_or_repo_and_injected_sha_blocked(self):
        for key, value in (
            ("GITHUB_REF", "refs/heads/topic"),
            ("GITHUB_SHA", FIX),
            ("GITHUB_WORKFLOW_SHA", FIX),
            ("GITHUB_REPOSITORY", "foreign/repo"),
            ("GITHUB_EVENT_NAME", "pull_request"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                gh.review_event({**self.env, key: value}, self.event)
        self.pr["head"]["sha"] = "HEAD\nprivate-marker"
        with self.assertRaises(ValueError):
            gh.review_event(self.env, self.event)

    def test_require_one_pull_bound_to_the_actual_request(self):
        for change in (
            {"event": "push"},
            {"path": ".github/workflows/ci.yml"},
            {"repository": {"full_name": "foreign/fork"}},
            {"head_sha": LOST},
            {"pull_requests": []},
            {"pull_requests": [self.pr, self.pr]},
            {"pull_requests": [{**self.pr, "base": {"repo": {"id": 55}}}]},
        ):
            event = {**self.event, "workflow_run": {**self.event["workflow_run"], **change}}
            with self.subTest(change=change), self.assertRaises(ValueError):
                gh.review_event(self.env, event)
        self.assertEqual(self.posts, [])

    def test_stale_base_candidate_or_closed_pr_cannot_publish(self):
        self.tip = LOST
        with self.assertRaises(ValueError):
            gh.run("status", self.review)
        self.tip = BASE
        self.pr["head"]["sha"] = LOST
        with self.assertRaises(ValueError):
            gh.run("status", self.review)
        self.pr["head"]["sha"] = FIX
        self.pr["state"] = "closed"
        with self.assertRaises(ValueError):
            gh.run("status", self.review)
        self.assertEqual(self.posts, [])

    def test_cancelled_or_skipped_validation_publishes_failure(self):
        for job in ("failure", "skipped", "cancelled", ""):
            with patch.dict(os.environ, REPORT_JOB=job):
                self.assertFalse(gh.run("status", self.review))
            self.assertEqual(self.posts[-1][1]["state"], "failure")

    def test_status_only_rerun_cannot_reuse_a_previous_attempt(self):
        self.assertFalse(gh.run("status", replace(self.review, attempt=2)))
        self.assertEqual(self.posts[-1][1]["state"], "failure")

    def test_dispatch_never_posts_a_status(self):
        self.env["GITHUB_EVENT_NAME"] = "workflow_dispatch"
        self.event["inputs"] = {"reference": BASE, "candidate": FIX}
        review = gh.review_event(self.env, self.event)
        self.assertTrue(gh.run("prepare", review))
        with self.assertRaises(ValueError):
            gh.run("status", review)
        self.assertEqual(self.posts, [])

    def test_only_the_same_completed_trusted_pr_can_skip_repeated_work(self):
        self.previous.append(
            {
                "id": 13,
                "head_sha": BASE,
                "head_branch": "main",
                "event": "workflow_run",
                "path": gh.WORKFLOW,
                "conclusion": "success",
                "status": "completed",
                "display_title": f"Checkout PR 42 at {FIX}",
            }
        )
        self.assertTrue(gh.run("prepare", self.review))
        self.assertIn("previous=13", self.output.read_text())
        with patch.dict(os.environ, PREVIOUS="13", PROOF=""):
            self.assertTrue(gh.run("report", self.review))
            self.assertIn("/runs/13", self.summary.read_text())
            self.previous[0]["head_sha"] = LOST
            with self.assertRaises(ValueError):
                gh.run("report", self.review)
        self.assertIsNone(gh.duplicate(replace(self.review, attempt=2)))

    def test_api_failure_does_not_expose_response_information(self):
        event = self.output.with_suffix(".json")
        event.write_text(json.dumps(self.event))
        with (
            patch.dict(os.environ, GITHUB_EVENT_PATH=str(event)),
            patch("sys.argv", ["advisory", "report"]),
            patch.object(gh, "request", side_effect=ValueError("private-marker")),
        ):
            self.assertEqual(gh.main(), 1)
        self.assertNotIn("private-marker", self.summary.read_text())
        self.assertEqual(self.posts, [])
