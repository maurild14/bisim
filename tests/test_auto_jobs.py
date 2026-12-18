"""Unpaid controls for replay, rollback, author grants, redelivery and interruption."""

import io
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_auto_library import Double
from test_repo import Workspace
from test_repo_compare import scope

from bisim import auto_agents, repo_intake, repo_profile
from bisim.auto_jobs import Jobs, code
from bisim.repo_store import Denied, uid
from scripts.repository_driver import _stage


class JobsTests(Workspace):
    def setUp(self):
        super().setUp()
        self.jobs = Jobs()
        self.request = {
            "action": "start",
            "source": "https://github.com/demo/synthetic",
            "mode": "migrate",
            "key": uid(),
            "language": "python",
            "export": True,
        }
        self.fixture = self.root / "reference"
        self.fixture.mkdir()
        (self.fixture / "license").write_text("Public notice")
        (self.fixture / "index.js").write_text(
            "export default function check(input) {return new URL(input.trim())}"
        )
        (self.fixture / "index.d.ts").write_text("interface Options { alternate?: boolean }")
        self.worker = Double()
        self.settings = {
            "roles": {role: {"provider": "codex"} for role in ("analyst", "author", "reviewer")}
        }
        original = repo_intake.snapshot

        def pin(value, dest, fetch=False):
            if not fetch:
                return original(value, dest, fetch=False)
            return original(self.fixture if value == self.request["source"] else self.target, dest)

        for item in (
            patch.object(repo_intake, "snapshot", pin),
            patch.object(auto_agents, "resolve", return_value=self.settings),
            patch("bisim.auto_library.Worker", return_value=self.worker),
            patch.dict(os.environ, BISIM_REPO_ISOLATION="runsc", BISIM_AUTONOMOUS="1"),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.roles = []

    def launch(self, role, settings, view, **options):
        self.roles.append(role)
        self.assertFalse((view / "evidence/private").exists())
        if role == "author":
            project = view / "work/project"
            (project / "rewrite").mkdir(exist_ok=True)
            (project / "rewrite/__init__.py").write_text("def invoke(x):return True")
            (project / "README.md").write_text("Read me")
            (project / "test_use.py").write_text("assert True")
        else:
            (view / "work/findings/probes.json").write_text("[]")
        return {"role": role}

    def execute(self):
        with patch.object(auto_agents, "launch", side_effect=self.launch):
            return self.jobs.request(self.request, background=False)

    def test_policy_delivery_is_current_across_consumers(self):
        record = self.execute()
        self.assertEqual(record["state"], "verified", record.get("reason"))
        self.assertEqual(record["receipt"]["accepted_by"], "policy")
        self.assertEqual(self.roles, ["analyst", "author", "reviewer"])
        key = record["id"]
        self.assertEqual(self.cli("jobs", "ci", key), record)
        mcp = self.read_mcp(key)
        self.assertEqual(mcp["receipt"], record["receipt"])
        self.assertEqual(mcp["revision"], record["revision"])
        self.cli("jobs", "ci", key, "--project", code=2)
        self.assertTrue(self.jobs.status(key, download=record["revision"])["zip"])
        archive = self.jobs.store.folder(key) / "delivery.zip"
        original = archive.read_bytes()
        archive.write_bytes(b"altered")
        self.assertEqual(self.execute()["state"], "disputed")
        archive.write_bytes(original)
        self.assertEqual(code(Jobs().status(key)), 2)
        self.assertEqual(len(self.roles), 3)
        with self.assertRaises(Denied):
            self.jobs.status(key, download=record["revision"])
        self.assertTrue(self.read_mcp(key)["receipt"]["revoked"])

    def read_mcp(self, key):
        from bisim.auto_cli import serve_report
        from bisim.protocol import MODERN, PREFIX

        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "read_report",
                "arguments": {},
                "_meta": {
                    PREFIX + "protocolVersion": MODERN,
                    PREFIX + "clientCapabilities": {},
                    PREFIX + "clientInfo": {"name": "test", "version": "1"},
                },
            },
        }
        source = io.BytesIO((json.dumps(request) + "\n").encode())
        output = io.BytesIO()
        with (
            patch.object(sys, "stdin", io.TextIOWrapper(source)),
            patch.object(sys, "stdout", io.TextIOWrapper(output)),
        ):
            serve_report(self.jobs, key)
            result = json.loads(output.getvalue())
            self.assertNotIn("error", result)
            return result["result"]["structuredContent"]

    def test_compare_requires_separate_repair_authorization(self):
        self.request.update(mode="compare", target="https://github.com/demo/rewrite")
        (self.target / "rewrite").mkdir()
        (self.target / "rewrite/__init__.py").write_text("def invoke(x):return False")
        (self.target / "README.md").write_text("Example")
        (self.target / "test_use.py").write_text("assert True")
        self.worker.fault = "swallow"
        report = self.execute()
        self.assertEqual(report["state"], "difference", report.get("reason"))
        self.assertEqual(self.roles, [])
        self.assertTrue(report["repairable"])

        def repair(role, *args, **kwargs):
            if role == "author":
                self.worker.fault = None
            return self.launch(role, *args, **kwargs)

        grant = {
            "action": "repair",
            "id": report["id"],
            "revision": report["revision"],
            "export": True,
        }
        with patch.object(auto_agents, "launch", side_effect=repair):
            fixed = self.jobs.request(grant, background=False)
            self.assertEqual(fixed["state"], "verified", fixed.get("reason"))
            self.assertEqual(self.jobs.request(grant, background=False), fixed)
        self.assertEqual(self.roles, ["reviewer", "author", "reviewer"])
        self.assertTrue(fixed["prior_findings"])

    def test_private_marker_refuses_before_reservation(self):
        marker = "synthetic-private-canary"
        with (self.fixture / "index.js").open("a") as fp:
            fp.write("// " + marker)
        with patch.dict(os.environ, BISIM_PRIVATE_MARKERS=marker):
            report = self.execute()
        self.assertEqual(report["state"], "blocked")
        self.assertNotIn(marker, json.dumps(report))
        self.assertEqual(report["starts"], 0)
        self.assertEqual(self.roles, [])

    def test_missing_acknowledgement_and_two_workers(self):
        job = self.jobs.create(self.request)
        key = job["id"]
        with (
            patch.object(auto_agents, "launch", side_effect=OSError) as client,
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            list(pool.map(self.jobs.run, [key, key]))
            r = self.jobs.request(self.request, background=False)
            self.assertEqual(client.call_count, 1)
            self.assertFalse(r["resumable"])
            self.assertEqual(r["starts"], 1)
            self.assertEqual(r["attempts"][0]["outcome"], "dispatched")
        with self.assertRaisesRegex(Denied, "key_conflict"):
            self.jobs.create(dict(self.request, language="go"))

    def test_seven_start_limit_does_not_expand_on_redelivery(self):
        concerns = iter(["missing_option", "hardcoding", "missing_entry"])

        def unresolved(role, settings, view, **options):
            result = self.launch(role, settings, view, **options)
            if role == "author":
                (view / "work/project/README.md").write_text(f"Revision {len(self.roles)}")
            elif role == "reviewer":
                (view / "work/findings/gaps.json").write_text(json.dumps([next(concerns)]))
            return result

        with patch.object(auto_agents, "launch", side_effect=unresolved):
            report = self.jobs.request(self.request, background=False)
            self.assertEqual(report["state"], "blocked")
            self.assertFalse(report["resumable"])
            self.assertFalse(report["download"])
            self.assertEqual(report["starts"], 7)
            self.assertEqual(report["author_starts"], 3)
            self.assertEqual(self.jobs.request(self.request, background=False), report)
            self.assertEqual(len(self.roles), 7)

    def test_equivalent_plan_preserves_learning(self):
        ws = {
            "plan": repo_profile.Scope.model_validate(scope()).export(),
            "automation": {"learn": True},
            "state": "draft",
            "grant": "test-marker",
        }
        repo_profile.prepare(ws, {}, {"action": "plan", "document": ws["plan"]})
        self.assertTrue(ws["automation"]["learn"])
        self.assertEqual(ws["grant"], "test-marker")

    def test_cancel_and_expiry(self):
        job = self.jobs.create(self.request)
        request = {"action": "stop", "id": job["id"], "revision": job["revision"]}
        self.assertEqual(code(self.jobs.change(request)), 5)
        self.assertEqual(code(self.jobs.change(request)), 5)
        with patch.object(auto_agents, "launch") as client:
            self.jobs.run(job["id"])
            client.assert_not_called()
        with patch("time.time", return_value=time.time() + 86400 * 8), self.assertRaises(Denied):
            Jobs().status(job["id"])

    def test_lost_queue_dispatch_is_recoverable(self):
        job = self.jobs.create(self.request)
        with patch("time.time", return_value=time.time() + 100):
            abandoned = Jobs().status(job["id"])
            self.assertTrue(abandoned["resumable"])
            command = {"action": "resume", "id": job["id"], "revision": abandoned["revision"]}
            with patch.object(auto_agents, "launch", side_effect=self.launch):
                result = self.jobs.request(command, background=False)
            self.assertEqual(result["state"], "verified", result.get("reason"))
            self.assertEqual(result["starts"], 3)

    def test_disabled_switch_and_local_path(self):
        with patch.dict(os.environ, BISIM_AUTONOMOUS="0"):
            with self.assertRaisesRegex(Denied, "disabled"):
                self.jobs.create(self.request)
            record = self.jobs.request(dict(self.request, mode="inspect"), background=False)
            self.assertEqual(record["state"], "inspected")
            self.assertNotIn(str(self.root), json.dumps(record))
        with self.assertRaises(Denied):
            self.jobs.create(dict(self.request, source=str(self.source)))

    def test_portable_stage_mode_and_modified_bytes(self):
        for suffix in ("bat", "cmd", "com", "exe", "sh", "js"):
            (self.fixture / ("sample." + suffix)).write_bytes(b"inert")
        info = repo_intake.snapshot(self.fixture, self.root / "snapshot")
        dest = self.root / "snapshot"
        self.assertTrue(_stage(dest, info["digest"], {}))
        (dest / "sample.cmd").write_bytes(b"other")
        self.assertNotEqual(repo_intake.tree_digest(dest), info["digest"])

    def test_browser_stimulus_uses_actions(self):
        def identity(value, read, action):
            return repo_profile._stimulus(
                repo_profile.Case.model_validate(
                    {
                        "id": "case",
                        "kind": "challenge",
                        "actor": "person",
                        "entity": "unit",
                        "steps": [
                            {
                                "id": "test",
                                "target": {"channel": "cli"},
                                "source": {
                                    "channel": "browser",
                                    "body": [
                                        {"action": action, "label": "Item", "value": value},
                                        {"action": "read", "handle": read},
                                    ],
                                },
                            }
                        ],
                        "rules": [
                            {
                                "id": "check",
                                "at": "response",
                                "step": "test",
                                "path": "/body",
                                "expected": "value",
                            }
                        ],
                    }
                )
            )

        self.assertEqual(identity("x", "a", "click"), identity("y", "b", "click"))
        self.assertNotEqual(identity("x", "a", "fill"), identity("y", "b", "fill"))
