"""Automatic planning uses synthetic stimuli and the normal authorization path."""

import hashlib
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from test_repo import Workspace

from bisim import repo_driver
from bisim.repo_agent import feedback, read
from bisim.repo_cli import WorkspaceViewer
from bisim.repo_store import uid
from scripts.workbench import image_id

SOURCE = "console.log(Number(process.argv[2]) >= 100 ? 0 : 15);\n"
TARGET = "import sys\nprint(0 if int(sys.argv[1]) > 100 else 15)\n"


def shipping(profile, path, role, case, **kwargs):
    facts = {}
    for step in case["steps"]:
        amount = int(step["source"]["argv"][0])
        charge = 0 if amount > 100 or amount == 100 and role != "T" else 15
        facts[step["id"]] = {"response": {"exit": 0, "stdout": f"{charge}\n", "stderr": ""}}
    return {"generation": uid(), "reset": uid(), "artifact": "1" * 64, "facts": facts, "gaps": []}


class Auto(Workspace):
    def setUp(self):
        super().setUp()
        for file in self.source.iterdir():
            file.unlink()
        (self.source / "cli.js").write_text(SOURCE)
        (self.target / "main.py").write_text(TARGET)
        env = patch.dict(
            os.environ,
            BISIM_SOURCE_IMAGE="sha256:" + "1" * 64,
            BISIM_TARGET_IMAGE="sha256:" + "2" * 64,
            BISIM_REPO_RELEASE="3" * 64,
        )
        env.start()
        self.addCleanup(env.stop)

    def boundary(self):
        draft = self.cli(
            "open", "--mode", "compare", "--source", self.source, "--target", self.target, "--auto"
        )
        key = draft["id"]
        self.assertIsNone(draft["verdict"])
        self.assertNotIn("baseline", draft)
        self.assertEqual(draft["profile"]["source"]["invoke"], ["node", "cli.js"])
        cases = draft["plan"]["operations"][0]["cases"]
        self.assertEqual([c["steps"][0]["source"]["argv"][0] for c in cases], ["99", "100", "101"])
        self.cli("capture", key, code=3)
        self.cli("approve", key, "--digest", draft["digest"], "--confirm", code=3)
        captured = self.cli("capture", key, "--confirm")
        self.assertTrue(captured["automation"]["source_derived"])
        self.assertEqual(len(captured["capture"]["checks"]), 9)
        self.cli("approve", key, "--digest", draft["digest"], "--confirm", code=3)
        run = self.cli("approve", key, "--digest", captured["digest"], "--confirm", "--run", code=1)
        self.assertEqual(sum(c["matched"] for c in run["checks"]), 8)
        self.assertEqual(run["first_difference"]["case"], "command.counterexample")
        self.assertEqual(run["first_difference"]["path"], "/stdout")
        self.assertFalse(run["project_verified"])
        self.cli("replay", run["id"], "--case", "command.counterexample", "--confirm", code=1)

    def test_audit_shipping_threshold(self):
        with patch.object(repo_driver, "observe", shipping):
            self.boundary()

    @unittest.skipUnless(
        os.getenv("BISIM_REPO_AUTO_E2E") == "1", "requires reviewed Node and Python images"
    )
    def test_audit_shipping_in_disposable_jobs(self):
        driver = Path(__file__).resolve().parents[1] / "scripts" / "repository_driver.py"
        with patch.dict(
            os.environ,
            BISIM_REPO_DRIVER=str(driver),
            BISIM_REPO_RELEASE=hashlib.sha256(driver.read_bytes()).hexdigest(),
            BISIM_OBSERVER_IMAGE=image_id("python:3.12-slim"),
            BISIM_SOURCE_IMAGE=image_id("node:24-slim"),
            BISIM_TARGET_IMAGE=image_id("python:3.12-slim"),
            BISIM_REPO_WORKERS="2",
        ):
            self.boundary()

    def test_missing_images_return_actionable_preview_and_no_authority(self):
        key = self.opened()["id"]
        with (
            patch.dict(os.environ, BISIM_TARGET_IMAGE=""),
            patch.object(repo_driver, "observe") as worker,
        ):
            preview = self.cli("auto", key, code=2)
            self.assertEqual(preview["reason"], "worker_images_required")
            self.assertTrue(preview["draft_scope"]["operations"])
            self.assertNotIn("plan", self.cli("status", key))
            worker.assert_not_called()
        draft = WorkspaceViewer().request({"action": "auto", "id": key})
        self.assertEqual(draft["state"], "draft")
        self.assertEqual(self.cli("auto", key, code=3)["reason"], "fresh_draft_required")

    def test_native_client_requires_consent_and_separate_approval(self):
        key = self.cli("open", "--mode", "migrate", "--language", "C#", "--source", self.source)[
            "id"
        ]
        self.cli("auto", key, "--client", "codex", code=3)
        with (
            patch("bisim.session.launch_session") as launch,
            patch.object(repo_driver, "observe", shipping),
        ):
            draft = self.cli("auto", key, "--client", "codex", "--share-context")
            self.assertIn("Program.cs", draft["plan"]["tasks"][0]["files"])
            self.cli("capture", key, "--confirm")
            self.cli("run", key, "--client", "codex", "--confirm", code=3)
            launch.assert_not_called()

    def test_private_handoff_excludes_challenge_and_source_text(self):
        key = self.cli(
            "open", "--mode", "migrate", "--language", "Python", "--source", self.source, "--auto"
        )["id"]
        with patch.object(repo_driver, "observe", shipping):
            capture = self.cli("capture", key, "--confirm")
            self.cli("approve", key, "--digest", capture["digest"], "--confirm")
            pending = self.cli("run", key, "--confirm")
        context = read(pending["task"]["id"])["context"]
        self.assertIn('"99"', context)
        self.assertNotIn('"101"', context)
        self.assertNotIn("console.log", context)

    def test_independent_input_transports_and_catalog(self):
        (self.target / "main.py").write_text("import sys\nprint(sys.stdin.readline())")
        with patch.dict(
            os.environ, BISIM_TARGET_IMAGE="", BISIM_TOOLCHAIN_PYTHON="sha256:" + "b" * 64
        ):
            draft = self.cli("auto", self.opened()["id"])
        self.assertEqual(draft["profile"]["target"]["image"], "sha256:" + "b" * 64)
        step = draft["plan"]["operations"][0]["cases"][0]["steps"][0]
        self.assertEqual(step["target"]["stdin"], "99\n")
        self.assertEqual(step["source"]["argv"], ["99"])

    def test_failed_transport_can_be_repaired_only_before_capture(self):
        key = self.opened()["id"]
        self.cli("auto", key)

        def failure(*args, **kw):
            reply = shipping(*args, **kw)
            reply["facts"]["step1"]["response"]["exit"] = 1
            return reply

        with patch.object(repo_driver, "observe", failure):
            failed = self.cli("capture", key, "--confirm", code=2)
        self.assertNotIn("baseline", failed)
        self.assertEqual(failed["automation"]["adjustment"], "try_standard_input")
        self.assertEqual(
            failed["plan"]["operations"][0]["cases"][0]["steps"][0]["source"]["stdin"], "99\n"
        )
        self.cli("approve", key, "--digest", failed["digest"], "--confirm", code=3)

    def test_unresolved_storage_never_becomes_a_response_only_pass(self):
        (self.source / "cli.js").write_text("const db = require('sqlite3');" + SOURCE)
        result = self.cli("auto", self.opened()["id"], code=2)
        self.assertEqual(result["reason"], "review_database_binding")
        self.assertIsNone(result["verdict"])

    def test_automatic_mutation_probes_include_full_composite_keys(self):
        app = """import sqlite3
from flask import Flask
db=sqlite3.connect("inventory.db")
db.execute("CREATE TABLE items(owner TEXT, number INTEGER, title TEXT, PRIMARY KEY(owner,number))")
app=Flask(__name__)
@app.get("/health")
def health(): return "ok"
@app.patch("/items/<int:number>")
def change(number): return "changed"
"""
        for folder in (self.source, self.target):
            for file in folder.iterdir():
                file.unlink()
            (folder / "main.py").write_text(app)
        draft = self.cli("auto", self.opened()["id"])
        self.assertEqual(draft["profile"]["source"]["readers"][0]["identity"], ["owner", "number"])
        case = draft["plan"]["operations"][0]["cases"][0]
        self.assertEqual(case["steps"][0]["changes"], ["items.UPDATE"])
        self.assertEqual(case["steps"][0]["source"]["body"], {"title": "example-1"})
        self.assertEqual({r["at"] for r in case["rules"]}, {"response", "before", "commit"})

    def test_only_repeated_candidate_setup_failures_can_request_another_turn(self):
        for reason, side, second, repair in (
            ("build_failed", "T", "build_failed", True),
            ("schema_required", "T", "schema_required", True),
            ("invalid_schema", "T", "invalid_schema", True),
            ("build_failed", "R2", "build_failed", False),
            ("build_failed", "T", "worker_timeout", False),
            ("build_failed", "T", "invalid_schema", False),
            ("build_failed", "T", "missing_or_invalid_observation", False),
        ):
            with self.subTest(reason=reason, side=side, second=second):
                ws = {
                    "task": {"state": "submitted", "remaining": 2},
                    "plan": {"tasks": [{"operations": ["one"]}], "operations": []},
                    "automation": {"source_derived": True},
                    "attempts": [{}],
                }
                gaps = [
                    {"reason": reason, "side": "T", "case": "control"},
                    {"reason": second, "side": side, "case": "challenge", "detail": "private"},
                ]
                feedback(ws, {"violations": [], "coverage": {"gaps": gaps}})
                if repair:
                    self.assertEqual(ws["feedback"], {"basis": reason})
                    self.assertEqual(ws["reason"], "repair_required")
                else:
                    self.assertNotIn("feedback", ws)
                    self.assertEqual(ws["reason"], "verification_incomplete")
                    self.assertEqual(ws["attempts"][0]["state"], "submitted")

    def test_catalog_cannot_download_arbitrary_names(self):
        from scripts.workbench import configure_catalog

        with patch("scripts.workbench.subprocess.run") as run:
            with self.assertRaises(ValueError):
                configure_catalog("python,unknown/tool")
            run.assert_not_called()

    def test_auto_accept_export_and_verify(self):
        def clean(profile, path, role, case, **kw):
            return shipping(profile, path, "R1", case)

        key = self.opened()["id"]
        self.cli("auto", key)
        with patch.object(repo_driver, "observe", clean):
            captured = self.cli("capture", key, "--confirm")
            run = self.cli("approve", key, "--confirm", "--digest", captured["digest"], "--run")
            output = self.root / "delivery"
            result = self.cli(
                "accept", run["id"], "--digest", run["digest"], "--confirm", "--deliver", output
            )
        self.assertTrue(result["delivery"])
        self.assertEqual(result["verdict"], "pass")
        self.assertFalse(result["project_verified"])
        self.assertEqual((output / "main.py").read_text(), TARGET)

    def test_no_error_or_unstable_oracle(self):
        for failure in ("error", "constant", "unstable", "missing"):

            def observed(profile, path, role, case, failure=failure, **kw):
                entry = shipping(profile, path, role, case)
                response = entry["facts"]["step1"]["response"]
                if failure == "error":
                    response["exit"] = 1
                if failure == "constant" or failure == "unstable" and role == "R2":
                    response["stdout"] = "usage"
                if failure == "missing":
                    del response["stderr"]
                return entry

            with self.subTest(failure=failure), patch.object(repo_driver, "observe", observed):
                key = self.opened()["id"]
                self.cli("auto", key)
                result = self.cli("capture", key, "--confirm", code=2)
                self.assertEqual(result["verdict"], "inconclusive")
                self.assertNotIn("baseline", self.cli("status", key))

    def test_manifest_exports_are_invoked_inside_worker_only(self):
        for folder in (self.source, self.target):
            for path in folder.iterdir():
                path.unlink()
            (folder / "index.js").write_text("throw new Error('do not execute');")
            (folder / "package.json").write_text(json.dumps({"exports": {"default": "./index.js"}}))
        with patch("subprocess.Popen", side_effect=AssertionError):
            draft = self.cli("auto", self.opened()["id"])
        self.assertEqual(draft["profile"]["source"]["invoke"][-1], "./index.js")
        self.assertEqual(draft["plan"]["selected"], ["function"])
