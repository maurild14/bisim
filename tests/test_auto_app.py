"""M01 and M05 controls: profile dispatch, scaffold, slices, review, repair and budgets."""

import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_repo import Workspace

from bisim import auto_agents, auto_app, auto_patch, auto_profiles, repo_intake
from bisim.auto_jobs import Jobs
from bisim.repo_store import Denied, uid

ROOT = Path(__file__).resolve().parents[1]
EXPRESS = ROOT / "examples" / "bookmarks" / "express"
FLASK = ROOT / "examples" / "bookmarks" / "flask"
E2E = os.getenv("BISIM_PILOT_E2E") == "1"


def node(**extra):
    base = {"shape": "http", "language": "javascript", "frameworks": ["express"]}
    return dict(base, **{"stores": ["sqlite"], **extra})


class Registry(unittest.TestCase):
    def test_detection_and_fail_closed(self):
        self.assertEqual(auto_profiles.detect(node()), "web-app")
        library = {"shape": "library", "language": "javascript"}
        self.assertEqual(auto_profiles.detect(library), "typed-library")
        for other in (node(stores=["postgres"]), node(frameworks=["koa"]), node(language="go")):
            with self.assertRaises(Denied):
                auto_profiles.detect(other)
        summary = auto_profiles.public()["profiles"]["web-app"]
        self.assertEqual(summary["limit"], 17)
        self.assertNotIn("startup", summary)

    def test_scaffold_is_buildable_and_never_overwrites(self):
        with self._tmp() as folder:
            (folder / "app.py").write_text("print('kept')\n")
            written = auto_profiles.scaffold(folder)
            self.assertNotIn("app.py", written)
            self.assertEqual((folder / "app.py").read_text(), "print('kept')\n")
        with self._tmp() as folder:
            auto_profiles.scaffold(folder)
            self.assertTrue(auto_profiles.build_check(folder)["passed"])
            (folder / "app.py").write_text("def broken(:\n")
            report = auto_profiles.build_check(folder)
            self.assertFalse(report["compiled"])
            self.assertEqual(report["errors"], ["app.py"])

    def test_plan_groups_journeys_into_five_ordered_slices(self):
        rules, selected = auto_app.obligations(EXPRESS)
        table = auto_app.routes(EXPRESS)
        slices = auto_app.plan(rules, selected, table)
        self.assertEqual([s["id"] for s in slices], [f"slice-{i}" for i in range(1, 6)])
        self.assertEqual([j for s in slices for j in s["journeys"]], selected)
        self.assertIn({"method": "POST", "path": "/api/bookmarks"}, slices[1]["routes"])

    def _tmp(self):
        import tempfile
        from contextlib import contextmanager

        @contextmanager
        def folder():
            with tempfile.TemporaryDirectory() as name:
                yield Path(name)

        return folder()


class Flow(Workspace):
    """Drive a full web-app job with fake clients. Comparisons are faked unless E2E."""

    def setUp(self):
        super().setUp()
        self.jobs = Jobs()
        self.source = self.root / "express"
        shutil.copytree(EXPRESS, self.source, ignore=shutil.ignore_patterns("node_modules"))
        if E2E and (EXPRESS / "node_modules").is_dir():
            shutil.copytree(EXPRESS / "node_modules", self.source / "node_modules")
        self.request = {
            "action": "start",
            "source": "https://github.com/demo/bookmarks",
            "mode": "migrate",
            "key": uid(),
            "language": "python",
            "profile": "web-app",
            "export": False,
        }
        roles = ("analyst", "author", "reviewer", "scaffold", "integrator", "repair")
        self.settings = {"roles": {r: {"provider": "codex"} for r in roles}}
        original = repo_intake.snapshot

        def pin(value, dest, fetch=False):
            if not fetch:
                return original(value, dest, fetch=False)
            return original(self.source, dest)

        for item in (
            patch.object(repo_intake, "snapshot", pin),
            patch.object(auto_agents, "resolve", return_value=self.settings),
            patch.dict(os.environ, BISIM_REPO_ISOLATION="runsc", BISIM_AUTONOMOUS="1"),
        ):
            item.start()
            self.addCleanup(item.stop)
        if not E2E:
            for item in (
                patch.object(auto_app, "check", side_effect=self.fake_check),
                patch.object(auto_app, "prepare_reference", lambda flow: self.source),
                patch.object(auto_app, "data_check", side_effect=self.fake_data),
            ):
                item.start()
                self.addCleanup(item.stop)
        self.roles = []
        self.broken = set()
        self.data_broken = set()
        self.views = []

    def fake_check(self, flow, journeys, *, candidate=None, label="compare"):
        folder = Path(candidate or flow.project())
        # The pinned reference is the control: it always agrees with itself.
        complete = candidate is not None or (folder / "templates" / "list.html").is_file()
        bad = set(journeys) & self.broken if candidate is None else set()
        failed = [j for j in journeys if not complete or j in bad]
        flow.job.setdefault("rules_digest", "rules")
        return {
            "passed": not failed,
            "findings": [
                {"journey": j, "rule": "fake", "status": "different", "detail": ""} for j in failed
            ],
            "journeys": {j: "different" if j in failed else "matched" for j in journeys},
            "counts": {"matched": len(journeys) - len(failed), "total": len(journeys)},
            "gaps": [],
        }

    def fake_data(self, flow):
        bad = sorted(self.data_broken)
        codes = {j: "migrated_only" if j in bad else "matched" for j in flow.job["obligations"]}
        return {
            "codes": sorted(set(codes.values())),
            "ok": not bad,
            "blocked": False,
            "journeys": {j: {"code": c, "route": "mapping_or_history"} for j, c in codes.items()},
        }

    def launch(self, role, settings, view, **options):
        self.roles.append(role)
        names = {p.relative_to(view).as_posix() for p in view.rglob("*") if p.is_file()}
        self.views.append(names)
        self.assertTrue(
            all(n.startswith(("job/", "reference/", "work/", "evidence/public/")) for n in names)
        )
        project = view / "work/project"
        if role in ("scaffold", "author", "repair"):
            if role == "author" and not (project / "templates/list.html").exists():
                for item in FLASK.rglob("*"):
                    rel = item.relative_to(FLASK)
                    if (
                        item.is_file()
                        and "__pycache__" not in rel.parts
                        and rel.name != "bisim-pilot.json"
                    ):
                        (project / rel).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(item, project / rel)
            marker = project / "tests" / f"test_{role}_{len(self.roles)}.py"
            marker.parent.mkdir(exist_ok=True)
            marker.write_text("import unittest\n")
            if role == "repair":
                self.broken.clear()
                self.data_broken.clear()
        else:
            (view / "work/findings").mkdir(parents=True, exist_ok=True)
            (view / "work/findings/probes.json").write_text("[]")
        return {"role": role}

    def execute(self):
        with patch.object(auto_agents, "launch", side_effect=self.launch):
            return self.jobs.request(self.request, background=False)

    def test_supported_app_reaches_authorship_and_matches(self):
        record = self.execute()
        self.assertEqual(record["state"], "matched", record.get("reason"))
        self.assertEqual(record["profile"], "web-app")
        expected = ["analyst", "scaffold"] + ["author", "reviewer"] * 5 + ["integrator"]
        self.assertEqual(self.roles, expected)
        self.assertLessEqual(record["starts"], 17)
        job = self.jobs.store.read(record["id"])
        self.assertTrue(all(p["result"] for p in job["patches"]))
        self.assertEqual(job["receipt"]["profile"], "web-app")
        # The controller declares every agreed obligation; authors cannot narrow it.
        manifest = json.loads(
            (
                self.jobs.store.folder(record["id"])
                / job["candidate"]["folder"]
                / "bisim-pilot.json"
            ).read_text()
        )
        self.assertEqual(manifest["journeys"], [f"J{i:02}" for i in range(1, 11)])
        # The analyst sees no project; reviewers never see hidden evidence.
        self.assertFalse(any(n.startswith("work/project") for n in self.views[0]))
        self.assertFalse(any("evidence/private" in n for v in self.views for n in v))

    @unittest.skipUnless(E2E and os.getenv("BISIM_COLD_E2E") == "1", "needs Docker and Node")
    def test_export_installs_cold_and_every_interface_reads_one_receipt(self):
        from test_auto_jobs import JobsTests

        self.request["export"] = True
        record = self.execute()
        self.assertEqual(record["state"], "verified", record.get("reason"))
        key = record["id"]
        receipt = record["receipt"]
        self.assertTrue(receipt["artifact_digest"])
        self.assertEqual(self.cli("jobs", "ci", key), record)
        self.assertEqual(JobsTests.read_mcp(self, key)["receipt"], receipt)
        archive = self.jobs.status(key, download=record["revision"])["zip"]
        self.assertTrue(archive)
        # Reload never duplicates spend: the same key returns the same job and starts.
        again = self.execute()
        self.assertEqual((again["id"], again["starts"]), (key, record["starts"]))
        self.assertEqual(again["receipt"], receipt)

    @unittest.skipIf(E2E, "uses the fake comparison")
    def test_repair_reproduces_then_fixes_without_weakening(self):
        self.broken = {"J03"}
        record = self.execute()
        self.assertEqual(record["state"], "matched", record.get("reason"))
        self.assertEqual(self.roles[-2:], ["repair", "reviewer"])
        job = self.jobs.store.read(record["id"])
        self.assertEqual(job["repairs"], 1)
        self.assertEqual(job["attempts"][-1]["purpose"], "repair_review")
        self.assertTrue(job["prior_findings"])

    @unittest.skipIf(E2E, "uses the fake comparison")
    def test_migrated_only_difference_routes_to_repair(self):
        self.data_broken = {"J10"}
        record = self.execute()
        self.assertEqual(record["state"], "matched", record.get("reason"))
        job = self.jobs.store.read(record["id"])
        self.assertEqual(job["prior_findings"][0][0]["rule"], "migrated_only")
        self.assertIn("repair", self.roles)

    @unittest.skipIf(E2E, "uses the fake comparison")
    def test_refused_output_spends_the_start_and_names_the_path(self):
        original = self.launch

        def stray(role, settings, view, **options):
            result = original(role, settings, view, **options)
            if role == "scaffold":
                (view / "work/project/README.md").write_text("Usage notes\n")
                (view / "work/project/Makefile").write_text("all:\n")
            return result

        self.launch = stray
        record = self.execute()
        self.assertEqual(record["state"], "blocked")
        self.assertEqual(record["rejected"], {"code": "path_out_of_scope", "paths": ["Makefile"]})
        job = self.jobs.store.read(record["id"])
        last = job["attempts"][-1]
        self.assertEqual((last["outcome"], last["rejected"]), ("complete", "path_out_of_scope"))
        # A spent, refused start is never an uncertain dispatch.
        self.assertFalse(any(a["outcome"] == "dispatched" for a in job["attempts"]))

    @unittest.skipIf(E2E, "uses the fake comparison")
    def test_client_refusal_is_spent_only_with_durable_evidence(self):
        original = self.launch

        def refused(role, settings, view, **options):
            if role == "scaffold":
                raise auto_agents.AgentError("Remove sensitive files (notes.txt)")
            return original(role, settings, view, **options)

        for state, outcome in (("sent", "complete"), ("unknown", "dispatched")):
            self.request["key"] = uid()
            self.launch = refused
            with patch.object(auto_agents, "reconcile", return_value=state):
                record = self.execute()
            self.assertEqual(record["state"], "blocked")
            last = self.jobs.store.read(record["id"])["attempts"][-1]
            self.assertEqual((last["role"], last["outcome"]), ("scaffold", outcome))
        # An uncertain dispatch blocks resume until the owner accepts it as spent.
        body = {"action": "resume", "id": record["id"], "revision": record["revision"]}
        self.launch = original
        with patch.object(auto_agents, "reconcile", return_value="unknown"):
            with self.assertRaises(Denied):
                self.jobs.request(dict(body), background=False)
            with patch.object(auto_agents, "launch", side_effect=self.launch):
                resumed = self.jobs.request(dict(body, acknowledge=True), background=False)
        # The accepted start stays counted against its role: no silent second scaffold.
        self.assertEqual((resumed["state"], resumed["reason"]), ("blocked", "Role limit."))
        job = self.jobs.store.read(record["id"])
        uncertain = [a for a in job["attempts"] if a["outcome"] == "uncertain"]
        self.assertEqual([a["role"] for a in uncertain], ["scaffold"])
        self.assertGreaterEqual(job["interventions"], 1)

    def test_running_a_candidate_leaves_its_tree_unchanged(self):
        from bisim import pilot_journeys as pj
        from bisim.repo_intake import tree_digest

        with tempfile.TemporaryDirectory() as root:
            project = Path(root) / "p"
            shutil.copytree(FLASK, project, ignore=shutil.ignore_patterns("__pycache__"))
            (project / "helpers.py").write_text("VALUE = 1\n")
            app = project / "app.py"
            app.write_text("import helpers  # noqa: F401\n" + app.read_text())
            before = tree_digest(project)
            server = pj.AppServer(
                pj.load_implementation(project), Path(root) / "db.sqlite", pj.DEFAULT_SEED, root
            )
            try:
                server.start()
            finally:
                server.stop()
            self.assertEqual(tree_digest(project), before)

    def test_unusable_review_probes_become_a_gap(self):
        with tempfile.TemporaryDirectory() as root:
            view = Path(root)
            (view / "work/findings").mkdir(parents=True)
            (view / "work/findings/probes.json").write_text('[{"score": 0.5}, {"route": "/a"}]')
            found = auto_app.findings_of(view)
        self.assertEqual((found["probes"], found["unusable"]), ([{"route": "/a"}], True))

    @unittest.skipIf(E2E, "uses the fake comparison")
    def test_persistent_defect_stops_at_two_repairs(self):
        self.broken = {"J05"}
        original = self.launch

        def stubborn(role, settings, view, **options):
            result = original(role, settings, view, **options)
            self.broken = {"J05"}
            return result

        self.launch = stubborn
        record = self.execute()
        self.assertEqual(record["state"], "difference")
        self.assertLessEqual(self.roles.count("repair"), 2)
        self.assertLessEqual(record["starts"], 17)

    @unittest.skipIf(E2E, "uses the fake comparison")
    def test_web_roles_get_the_build_time_allowance(self):
        original, limits = self.launch, []

        def timed(role, settings, view, **options):
            limits.append(options["timeout"])
            return original(role, settings, view, **options)

        self.launch = timed
        self.assertEqual(self.execute()["state"], "matched")
        self.assertTrue(limits and all(800 < t <= 900 for t in limits), limits)

    @unittest.skipIf(E2E, "uses the fake comparison")
    def test_profile_mismatch_pauses_before_spend(self):
        self.request["profile"] = "typed-library"
        record = self.execute()
        self.assertEqual(record["state"], "blocked")
        self.assertEqual(self.roles, [])
        self.assertEqual(record["detected_profile"], "web-app")
        # A resume carrying the detected profile rebinds the budget under a new grant.
        with patch.object(auto_agents, "launch", side_effect=self.launch):
            resumed = self.jobs.request(
                {
                    "action": "resume",
                    "id": record["id"],
                    "revision": record["revision"],
                    "profile": "web-app",
                },
                background=False,
            )
        self.assertEqual(resumed["state"], "matched", resumed.get("reason"))
        self.assertEqual(resumed["max_starts"], 17)


class DataFindings(unittest.TestCase):
    def test_a_repair_sees_where_data_differs_but_not_withheld_rows(self):
        def found(step, proposed=False):
            first = {"via": "state", "step": step, "path": "projection.sequences.tags"}
            first.update(expected="22", actual="8")
            rows = {"J01": {"code": "matched"}, "J02": {"code": "target_only", "T": first}}
            with patch.object(auto_app, "harness") as harness:
                harness.return_value.proposed = proposed
                (finding,) = auto_app._data_findings(None, {"journeys": rows})
            self.assertEqual(finding["where"]["path"], "projection.sequences.tags")
            return finding.get("expected"), finding.get("actual")

        self.assertEqual(found("start"), ("22", "8"))
        self.assertEqual(found("s02"), (None, None))
        self.assertEqual(found("s02", proposed=True), ("22", "8"))


class Detection(unittest.TestCase):
    def test_my_sqlite_names_are_not_mysql(self):
        from bisim.repo_detect import STORE_SIGNALS

        cases = {
            'import * as db from "./db/mySqliteDB.js"': False,
            'import mysql from "mysql2/promise"': True,
            "mysqlclient==2.2": True,
            "MySQL 8": True,
        }
        for text, expected in cases.items():
            found = bool(re.search(STORE_SIGNALS["mysql"], text, re.IGNORECASE))
            self.assertEqual(found, expected, text)


class Scope(unittest.TestCase):
    """Files outside the approved scope survive: edits to them are refused."""

    def test_out_of_scope_edit_is_refused(self):
        import tempfile

        with tempfile.TemporaryDirectory() as name:
            project = Path(name) / "p"
            project.mkdir()
            (project / "infra").mkdir()
            (project / "infra/settings.yaml").write_text("keep")
            auto_profiles.scaffold(project)
            before = auto_app.files(project)
            after = dict(before, **{"infra/settings.yaml": b"changed"})
            base = repo_intake.tree_digest(project)
            scope = dict(auto_profiles.get("web-app")["scope"], deletions=[])
            with self.assertRaises(Denied) as error:
                auto_patch.integrate(
                    project, [(auto_patch.derive(before, after, base), after)], scope=scope
                )
            self.assertEqual(str(error.exception), "path_out_of_scope")
            gone = {k: v for k, v in before.items() if k != "infra/settings.yaml"}
            with self.assertRaises(Denied) as error:
                auto_patch.integrate(
                    project, [(auto_patch.derive(before, gone, base), gone)], scope=scope
                )
            self.assertEqual((project / "infra/settings.yaml").read_text(), "keep")


class Reconcile(unittest.TestCase):
    """Only durable proof of a never-started client releases a dispatched attempt."""

    def test_unknown_and_sent_stay_blocked(self):
        from bisim import auto_jobs

        for state, expected in (("unsent", True), ("sent", False), ("unknown", False)):
            with patch.object(auto_agents, "reconcile", return_value=state):
                self.assertIs(auto_jobs.unsent({"id": "a" * 64, "provider": "codex"}), expected)
        with patch.object(auto_agents, "reconcile", side_effect=OSError):
            self.assertFalse(auto_jobs.unsent({"id": "a" * 64, "provider": "codex"}))


if __name__ == "__main__":
    unittest.main()
