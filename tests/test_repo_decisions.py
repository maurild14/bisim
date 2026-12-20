"""Permanent controls from the 23d24a4 review. Synthetic observations exercise policy only."""

import json
import os
import time
from unittest.mock import patch

import test_repo_compare as compare

from bisim import repo_driver, repo_profile


def wrong(profile, path, role, case, **kwargs):
    reading = compare.observe(profile, path, role, case, **kwargs)
    if role == "T" and case["kind"] == "challenge":
        reading["facts"]["read"]["response"]["stdout"] = "different"
    return reading


class DecisionTests(compare.Base):
    def install(self, key, doc):
        compare.CompareTests.install(self, key, doc)

    def start(self):
        with patch.object(repo_driver, "observe", compare.observe):
            return compare.CompareTests.start(self)

    def test_passing_replay_cannot_clear_a_failure_in_ci(self):
        key = self.start()
        with patch.object(repo_driver, "observe", wrong):
            run = self.cli("run", key, "--confirm", code=1)
            part = self.cli("replay", run["id"], "--case", "control", "--confirm")
            red = self.cli("replay", run["id"], "--case", "challenge", "--confirm", code=1)
        junit = self.root / "result.xml"
        ci = self.cli("ci", part["id"], "--junit", junit, code=2)
        self.cli("ci", part["id"], "--project", code=2)
        self.cli("ci", red["id"], code=1)
        self.cli("ci", run["id"], code=1)
        self.assertIn("diagnostic_replay", junit.read_text())
        out = self.root / "report.json"
        self.cli("export", part["id"], "--report-only", "--out", out)
        self.assertEqual(part["case"], "control")
        self.assertEqual(len(ci["case"]), 64)
        self.assertEqual(ci["case"], json.loads(out.read_text())["case"])
        for report in (part, ci, json.loads(out.read_text())):
            self.assertEqual(report["parent"], run["id"])
            self.assertFalse(report["coverage"]["complete"])
            self.assertEqual(report["reason"], "diagnostic_replay")

    def test_contradictory_replay_revokes_until_new_full_run(self):
        key = self.start()
        with patch.object(repo_driver, "observe", compare.observe):
            good = self.cli("run", key, "--confirm")
            self.cli("accept", good["id"], "--digest", good["digest"], "--confirm")
        with patch.object(repo_driver, "observe", wrong):
            self.cli("replay", good["id"], "--case", "challenge", "--confirm", code=1)
            self.assertEqual(self.cli("status", key)["reason"], "disputed")
            self.cli("ci", good["id"], code=2)
            red = self.cli("run", key, "--confirm", code=1)
            self.assertNotEqual(red["id"], good["id"])

    def test_restored_export_never_revives_an_old_retest(self):
        key = self.start()
        with patch.object(repo_driver, "observe", compare.observe):
            good = self.cli("run", key, "--confirm")
            self.cli("accept", good["id"], "--digest", good["digest"], "--confirm")
            out = self.root / "artifact"
            export = self.cli("export", good["id"], "--out", out)
            retest = self.cli("verify", export["id"], "--confirm")
            path = out / "main.py"
            raw = path.read_bytes()
            path.write_text("changed")
            self.cli("ci", retest["id"], code=2)
            path.write_bytes(raw)
            fresh = self.cli("run", key, "--confirm")
            self.cli("accept", fresh["id"], "--digest", fresh["digest"], "--confirm")
            self.cli("ci", retest["id"], code=2)
            self.cli("ci", good["id"], code=2)
            self.assertNotIn("delivery", self.cli("status", key))

    def test_inspect_paginates_uneven_trees_and_omissions(self):
        for index in range(105):
            (self.target / f"public-{index}.txt").write_text("simple")
            (self.source / f"omitted-{index}.db").write_text("synthetic")
        key = self.opened()["id"]
        target = self.cli("inspect", key, "--page", 1, "--side", "target")
        self.assertEqual(len(target["page"]["files"]), 7)
        source = self.cli("inspect", key, "--page", 1, "--side", "source")
        self.assertFalse(source["page"]["files"])
        self.assertEqual(source["inventory"]["source"]["omitted_count"], 105)
        self.assertEqual(len(source["inventory"]["source"]["omitted"]), 5)

    def reviewed_component(self, disposition):
        key = self.opened()["id"]
        op = self.cli("discover", key)["discoveries"][0]["id"]
        doc = compare.scope()
        doc["operations"][0]["id"] = op
        doc.update(selected=[op], inventory_reviewed=True, components={"component-1": disposition})
        if disposition == "retire":
            doc["retirement_reasons"] = {"component-1": "Old tool retired."}
        with patch.object(repo_driver, "observe", compare.observe):
            self.install(key, doc)
            return key, self.cli("run", key, "--confirm")

    def test_retirement_keeps_rationale_outside_migration_coverage(self):
        _, run = self.reviewed_component("retire")
        self.assertFalse(run["project_verified"])
        self.assertEqual(run["coverage"]["component_operations"], {"component-1": []})
        self.assertIn("Old tool retired.", json.dumps(run))
        ci = self.cli("ci", run["id"], "--project", code=2)
        self.assertEqual(ci["coverage"]["components"]["retire"], 1)
        self.assertNotIn("Old tool retired.", json.dumps(ci))

    def test_stale_evidence_clears_the_project_badge(self):
        key, run = self.reviewed_component("migrate")
        self.cli("ci", run["id"], "--project")
        changed = self.root / "scope"
        changed.write_text(json.dumps(compare.scope()))
        self.cli("plan", key, "--import", changed)
        for report in (self.cli("show", run["id"]), self.cli("ci", run["id"], "--project", code=2)):
            self.assertEqual(report["state"], "stale")
            self.assertIsNone(report["verdict"])
            self.assertFalse(report["coverage"]["complete"])
            self.assertFalse(report["project_verified"])

    def test_failed_verification_revokes_identical_candidate_and_previous_retest(self):
        key = self.start()
        with patch.object(repo_driver, "observe", compare.observe):
            good = self.cli("run", key, "--confirm")
            accept = ("accept", good["id"], "--digest", good["digest"], "--confirm")
            self.cli(*accept)
            export = self.cli("export", good["id"], "--out", self.root / "release")
            retest = self.cli("verify", export["id"], "--confirm")
        with patch.object(repo_driver, "observe", wrong):
            bad = self.cli("verify", export["id"], "--confirm", code=1)
            self.cli("ci", bad["id"], code=1)
            self.assertNotIn("accepted", self.cli("status", key))
            self.cli("ci", good["id"], code=2)
            self.cli("ci", retest["id"], code=2)
            self.cli(*accept, code=3)
            fresh = self.cli("run", key, "--confirm", code=1)
            self.assertNotEqual(fresh["id"], good["id"])
            self.cli(*accept, code=3)

    def test_deadline_preserves_completed_cases_and_distinguishes_missing_evidence(self):
        for broken in (True, False):
            key = self.start()
            clock = [time.time()]

            def slow(profile, path, role, case, broken=broken, clock=clock, **kwargs):
                reading = compare.observe(profile, path, role, case, **kwargs)
                if broken and role == "T" and case["kind"] == "control":
                    reading["facts"]["read"]["response"]["stdout"] = "different"
                if case["kind"] == "counterexample":
                    clock[0] += 1900
                return reading

            code = 1 if broken else 2
            with (
                patch.object(repo_driver, "observe", slow),
                patch("time.time", side_effect=lambda clock=clock: clock[0]),
            ):
                result = self.cli("run", key, "--confirm", code=code)
            self.assertEqual(result["reason"], "deadline")
            self.assertEqual(result["verdict"], "regression" if broken else "inconclusive")
            state = self.cli("status", key)
            self.assertEqual(state["history"], [result["id"]])
            self.assertEqual(state["progress"]["completed"], 1)
            report = self.cli("ci", result["id"], code=code)
            self.assertFalse(report["coverage"]["complete"])
            if broken:
                self.assertEqual(result["first_difference"]["case"], "control")
            self.cli("accept", result["id"], "--digest", result["digest"], "--confirm", code=3)

    def test_interruption_retains_finished_cases_without_reauthorizing_the_scope(self):
        key = self.start()

        def interrupted(profile, path, role, case, **kwargs):
            if case["kind"] == "counterexample":
                raise KeyboardInterrupt
            reading = compare.observe(profile, path, role, case, **kwargs)
            if role == "T":
                reading["facts"]["read"]["response"]["stdout"] = "wrong"
            return reading

        with patch.object(repo_driver, "observe", interrupted):
            self.cli("run", key, "--confirm", code=5)
        status = self.cli("status", key)
        report = self.cli("show", status["history"][0])
        self.assertEqual(report["reason"], "worker_interrupted")
        self.assertEqual(report["verdict"], "regression")
        self.assertFalse(report["coverage"]["complete"])
        self.cli("resume", key, "--confirm", code=3)

    def test_query_cannot_reapprove_old_capture_after_engine_or_environment_change(self):
        for changed in (
            patch.object(repo_profile, "engine", return_value="a" * 64),
            patch.dict(os.environ, BISIM_OBSERVER_IMAGE="sha256:" + "b" * 64),
            patch.dict(os.environ, BISIM_REPO_RELEASE="c" * 64),
        ):
            key = self.start()
            with changed, patch.object(repo_driver, "observe", compare.observe):
                plan = self.cli("plan", key)
                self.assertNotIn("baseline", plan)
                self.cli("approve", key, "--digest", plan["digest"], "--confirm", code=3)
                fresh = self.cli("capture", key, "--confirm")
                self.cli("approve", key, "--digest", fresh["digest"], "--confirm")
