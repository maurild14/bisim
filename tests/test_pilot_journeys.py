"""Pilot journeys J01-J10: frozen rules, comparison, coverage, mutants and durable evidence.

The unit tests run on fakes. The end-to-end class drives the real Express reference and Flask
candidate in a browser and needs `npm ci` in examples/bookmarks/express plus `pip install flask`.
Run it with BISIM_PILOT_E2E=1.
"""

import copy
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

from bisim import pilot_journeys as pj

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "examples" / "bookmarks" / "express"
CANDIDATE = ROOT / "examples" / "bookmarks" / "flask"
HAVE_PROFILE = importlib.util.find_spec("pydantic") is not None
RULES = pj.FrozenRules()
JOURNEYS = RULES.journeys
ALL = list(JOURNEYS)


def fake_run(journey, mutate_rule=None):
    """A synthetic run: one observation per ruled step, optionally mutating one rule's step."""
    observations = []
    for step in journey["steps"]:
        if step["rule"] is None:
            continue
        observation = {
            "step": step["id"],
            "rule": step["rule"],
            "actor": step["actor"],
            "channel": "api",
            "status": 200,
            "fields": {"value": step["id"]},
        }
        if step["rule"] == mutate_rule:
            observation["fields"] = {"value": "mutated"}
            mutate_rule = None
        observations.append(observation)
    return {"status": "ok", "error": None, "reader_missing": False, "observations": observations}


def fake_reference():
    return {jid: fake_run(journey) for jid, journey in JOURNEYS.items()}


def fake_mutants(selected=ALL, wrong_rule=(), crashed=(), survive=()):
    out = {}
    for jid, journey in JOURNEYS.items():
        fault = journey["fault"]
        intended = journey["intended_rule"]
        runs = {}
        for name in selected:
            runs[name] = fake_run(JOURNEYS[name])
        if fault in crashed:
            runs = {
                name: {"status": "error", "error": "startup_failed", "observations": []}
                for name in selected
            }
        elif fault in wrong_rule and jid in runs:
            other = next(r for r in journey["rules"] if r != intended)
            runs[jid] = fake_run(journey, other)
        elif fault not in survive and jid in runs:
            runs[jid] = fake_run(journey, intended)
        out[fault] = runs
    return out


class FrozenRulesTests(unittest.TestCase):
    def test_ten_journeys_with_prd_rejections(self):
        self.assertEqual(ALL, [f"J{i:02d}" for i in range(1, 11)])
        self.assertEqual(
            JOURNEYS["J09"]["required_rejection"], "Identical 204 with wrong-owner deletion"
        )
        for journey in JOURNEYS.values():
            self.assertIn(journey["intended_rule"], journey["rules"])
            self.assertEqual(journey["fault"], journey["id"])
            self.assertTrue(journey["critical"])

    def test_digest_is_stable_and_changes_with_rules(self):
        again = pj.FrozenRules()
        self.assertEqual(RULES.digest, again.digest)
        self.assertEqual(RULES.digest, pj.digest(pj.build_rules()))
        doc = RULES.doc
        doc["journeys"][5]["rules"]["J06.R1"] += " Changed."
        self.assertNotEqual(pj.FrozenRules(doc).digest, RULES.digest)

    def test_returned_document_is_a_copy(self):
        doc = RULES.doc
        doc["journeys"].clear()
        self.assertEqual(len(RULES.doc["journeys"]), 10)
        RULES.verify()

    def test_every_ruled_step_names_a_rule_of_its_journey(self):
        for journey in JOURNEYS.values():
            for step in journey["steps"]:
                if step["rule"] is not None:
                    self.assertIn(step["rule"], journey["rules"])
        self.assertEqual(len(RULES.obligations()), 49)


class NormalizationTests(unittest.TestCase):
    def setUp(self):
        self.base = self.make()

    @staticmethod
    def make():
        return {
            "step": "s1",
            "rule": "J01.R1",
            "actor": "alice",
            "headers": {"cookie_value": "abc123"},
            "fields": {"bookmark": {"title": "T", "created_at": "2026-01-02T03:04:05Z"}},
        }

    def test_only_approved_fields_are_normalized(self):
        a = pj.normalize(self.base, RULES.doc)
        other = copy.deepcopy(self.base)
        other["headers"]["cookie_value"] = "zzz999"
        other["fields"]["bookmark"]["created_at"] = "2030-09-09T09:09:09Z"
        self.assertEqual(a, pj.normalize(other, RULES.doc))
        other["fields"]["bookmark"]["title"] = "Other"
        self.assertEqual(
            pj.first_difference(a, pj.normalize(other, RULES.doc)),
            ("fields.bookmark.title", "value"),
        )

    def test_malformed_or_absent_approved_fields_stay_visible(self):
        other = copy.deepcopy(self.base)
        other["fields"]["bookmark"]["created_at"] = None
        found = pj.first_difference(
            pj.normalize(self.base, RULES.doc), pj.normalize(other, RULES.doc)
        )
        self.assertEqual(found, ("fields.bookmark.created_at", "null"))
        del other["fields"]["bookmark"]["created_at"]
        found = pj.first_difference(
            pj.normalize(self.base, RULES.doc), pj.normalize(other, RULES.doc)
        )
        self.assertEqual(found, ("fields.bookmark.created_at", "missing"))
        other["fields"]["bookmark"]["created_at"] = "not a timestamp"
        found = pj.first_difference(
            pj.normalize(self.base, RULES.doc), pj.normalize(other, RULES.doc)
        )
        self.assertEqual(found, ("fields.bookmark.created_at", "value"))

    def test_difference_kinds(self):
        diff = pj.first_difference
        self.assertEqual(diff({"a": 1}, {}), ("a", "missing"))
        self.assertEqual(diff({"a": None}, {"a": 1}), ("a", "null"))
        self.assertEqual(diff({"a": [1]}, {"a": [1, 2]}), ("a", "shape"))
        self.assertEqual(diff({"a": "1"}, {"a": 1}), ("a", "shape"))
        self.assertEqual(diff({"a": {"b": 1}}, {"a": [1]}), ("a", "shape"))
        self.assertEqual(diff({"a": 2}, {"a": 2.0}), ("a", "precision"))
        self.assertEqual(diff({"a": 1.0}, {"a": 1.0004}), ("a", "precision"))
        self.assertEqual(diff({"a": 1}, {"a": 2}), ("a", "value"))
        self.assertEqual(diff({"a": True}, {"a": 1}), ("a", "shape"))
        self.assertIsNone(diff({"a": [1, {"b": None}]}, {"a": [1, {"b": None}]}))


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.journey = JOURNEYS["J04"]
        self.doc = RULES.doc

    def compare(self, candidate, reference=None):
        reference = reference or fake_run(self.journey)
        return pj.compare_journey(self.journey, self.doc, reference, candidate)

    def test_match_exercises_every_rule(self):
        result = self.compare(fake_run(self.journey))
        self.assertEqual(result["status"], "matched")
        self.assertEqual(set(result["rules"].values()), {"matched"})

    def test_first_violated_rule_is_reported(self):
        result = self.compare(fake_run(self.journey, "J04.R2"))
        self.assertEqual((result["status"], result["rule"]), ("different", "J04.R2"))
        self.assertEqual(result["rules"]["J04.R2"], "different")
        self.assertEqual(result["rules"]["J04.R1"], "matched")

    def test_missing_reader_makes_journey_missing(self):
        run = fake_run(self.journey)
        run["reader_missing"] = True
        result = self.compare(run)
        self.assertEqual(result["status"], "missing")
        self.assertEqual(result["detail"]["reason"], "reader_missing")
        self.assertEqual(set(result["rules"].values()), {"unexercised"})

    def test_execution_error_and_unsupported(self):
        crashed = {"status": "error", "error": "startup_failed", "observations": []}
        self.assertEqual(self.compare(crashed)["status"], "missing")
        unsupported = {"status": "unsupported", "error": None, "observations": []}
        self.assertEqual(self.compare(unsupported)["status"], "unsupported")

    def test_missing_null_and_shape_in_a_step_are_distinct(self):
        kinds = set()
        for change in (
            lambda o: o.pop("fields"),
            lambda o: o.update(fields=None),
            lambda o: o.update(fields=[1]),
        ):
            run = fake_run(self.journey)
            change(run["observations"][0])
            kinds.add(self.compare(run)["detail"]["kind"])
        self.assertEqual(kinds, {"missing", "null", "shape"})

    def test_extra_or_missing_step_is_a_difference(self):
        run = fake_run(self.journey)
        run["observations"].pop()
        self.assertEqual(self.compare(run)["status"], "different")


class VerdictTests(unittest.TestCase):
    def test_clean_candidate_with_all_mutants_killed_is_full(self):
        verdict = pj.evaluate(RULES, ALL, fake_reference(), fake_reference(), fake_mutants())
        self.assertTrue(verdict["approved"])
        self.assertTrue(verdict["coverage"]["full"])
        self.assertEqual(verdict["coverage"]["blockers"], [])
        self.assertEqual(verdict["coverage"]["exercised"], verdict["coverage"]["obligations"])
        self.assertEqual({m["outcome"] for m in verdict["mutants"].values()}, {"killed"})

    def test_no_mutant_sweep_is_never_full(self):
        verdict = pj.evaluate(RULES, ALL, fake_reference(), fake_reference())
        self.assertTrue(verdict["approved"])
        self.assertFalse(verdict["coverage"]["full"])
        self.assertIn("mutants_not_run", verdict["coverage"]["blockers"])

    def test_pagination_excluded_blocks_full_coverage_and_mutant_survives(self):
        selected = [j for j in ALL if j != "J06"]
        verdict = pj.evaluate(
            RULES, selected, fake_reference(), fake_reference(), fake_mutants(selected)
        )
        self.assertTrue(verdict["approved"])
        self.assertFalse(verdict["coverage"]["full"])
        self.assertEqual(verdict["mutants"]["J06"]["outcome"], "surviving")
        self.assertEqual(verdict["mutants"]["J06"]["reason"], "journey_not_exercised")
        blockers = verdict["coverage"]["blockers"]
        self.assertIn("obligation_unexercised:J06.R1", blockers)
        self.assertIn("mutant_surviving:J06", blockers)

    def test_mutant_detected_by_wrong_rule_survives(self):
        mutants = fake_mutants(wrong_rule={"J03"})
        verdict = pj.evaluate(RULES, ALL, fake_reference(), fake_reference(), mutants)
        item = verdict["mutants"]["J03"]
        self.assertEqual((item["outcome"], item["reason"]), ("surviving", "wrong_rule"))
        self.assertFalse(verdict["coverage"]["full"])

    def test_undetected_mutant_survives_and_crash_is_uncertain(self):
        mutants = fake_mutants(survive={"J08"}, crashed={"J02"})
        verdict = pj.evaluate(RULES, ALL, fake_reference(), fake_reference(), mutants)
        self.assertEqual(verdict["mutants"]["J08"]["outcome"], "surviving")
        self.assertEqual(verdict["mutants"]["J02"]["outcome"], "uncertain")
        self.assertIn("mutant_uncertain:J02", verdict["coverage"]["blockers"])
        self.assertFalse(verdict["coverage"]["full"])

    def test_clean_difference_or_missing_reader_prevents_approval(self):
        candidate = fake_reference()
        candidate["J05"] = fake_run(JOURNEYS["J05"], "J05.R3")
        verdict = pj.evaluate(RULES, ALL, fake_reference(), candidate, fake_mutants())
        self.assertFalse(verdict["approved"])
        self.assertEqual(verdict["journeys"]["J05"]["rule"], "J05.R3")
        candidate = fake_reference()
        candidate["J03"]["reader_missing"] = True
        verdict = pj.evaluate(RULES, ALL, fake_reference(), candidate, fake_mutants())
        self.assertFalse(verdict["approved"])
        self.assertFalse(verdict["coverage"]["full"])
        self.assertEqual(verdict["journeys"]["J03"]["status"], "missing")
        self.assertIn("reader_missing:J03", verdict["coverage"]["blockers"])

    def test_empty_selection_is_not_approved(self):
        self.assertFalse(pj.evaluate(RULES, [], fake_reference(), fake_reference())["approved"])

    def test_changed_rules_cannot_be_evaluated(self):
        rules = pj.FrozenRules()
        rules._text = rules._text.replace(b"Session remains", b"Session stays")
        with self.assertRaises(RuntimeError):
            pj.evaluate(rules, ALL, fake_reference(), fake_reference())


@unittest.skipUnless(HAVE_PROFILE, "repo_profile needs the pydantic extra")
class StimulusTests(unittest.TestCase):
    def click(self, step_id, actor="alice", selector="#go", reads=("rows",)):
        return {
            "id": step_id,
            "actor": actor,
            "op": "click",
            "rule": None,
            "selector": selector,
            "reads": list(reads),
        }

    def test_one_click_with_different_reads_is_one_stimulus(self):
        steps = [self.click("a", reads=("rows",)), self.click("b", reads=("tags", "pager"))]
        self.assertEqual(pj.count_stimuli(steps), {"inputs": 2, "distinct": 1})

    def test_other_selector_or_actor_is_another_stimulus(self):
        steps = [self.click("a"), self.click("b", selector="#other"), self.click("c", actor="bob")]
        self.assertEqual(pj.count_stimuli(steps), {"inputs": 3, "distinct": 3})

    def test_readers_and_cookie_captures_are_not_stimuli(self):
        steps = [
            {"id": "r", "actor": "reader", "op": "reader", "rule": "J01.R1"},
            {"id": "c", "actor": "alice", "op": "save_cookie", "rule": None, "var": "x"},
        ]
        self.assertEqual(pj.count_stimuli(steps), {"inputs": 0, "distinct": 0})

    def test_frozen_journeys_repeat_inputs(self):
        counts = pj.count_stimuli(JOURNEYS["J02"]["steps"])
        self.assertLess(counts["distinct"], counts["inputs"])


class ReproducerTests(unittest.TestCase):
    def plan(self):
        names = [
            ("s1", "alice"),
            ("s2", "bob"),
            ("s3", "alice"),
            ("s4", "carol"),
            ("s5", "alice"),
            ("s6", "alice"),
            ("s7", "alice"),
        ]
        return [{"id": i, "actor": a, "op": "api", "rule": "J00.R1"} for i, a in names]

    def test_prefix_actor_and_step_minimization_keeps_the_rule(self):
        steps = self.plan()
        calls = []

        def reproduces(plan):
            ids = [s["id"] for s in plan]
            calls.append(ids)
            return "J00.R1" if "s1" in ids and "s5" in ids else None

        found = pj.minimize_reproducer(steps, 4, "J00.R1", reproduces, budget=20)
        self.assertEqual([s["id"] for s in found["steps"]], ["s1", "s5"])
        self.assertTrue(found["verified"])
        self.assertEqual({s["actor"] for s in found["steps"]}, {"alice"})
        self.assertLessEqual(found["attempts"], 20)
        self.assertEqual(calls[0], ["s1", "s2", "s3", "s4", "s5"])
        self.assertEqual(len(steps), 7)

    def test_budget_is_respected(self):
        found = pj.minimize_reproducer(self.plan(), 6, "J00.R1", lambda plan: "J00.R1", budget=3)
        self.assertLessEqual(found["attempts"], 3)
        self.assertTrue(found["exhausted"])

    def test_unverified_prefix_falls_back_to_the_original(self):
        steps = self.plan()
        found = pj.minimize_reproducer(steps, 2, "J00.R1", lambda plan: None)
        self.assertFalse(found["verified"])
        self.assertEqual(found["steps"], steps)

    def test_record_keeps_original_witness_and_minimized_plan(self):
        journey = copy.deepcopy(JOURNEYS["J06"])
        comparison = {"rule": "J06.R1", "detail": {"step": "s02", "index": 1}}
        record = pj.reproducer_record(
            journey,
            comparison,
            lambda plan: "J06.R1" if any(s["id"] == "s02" for s in plan) else None,
        )
        self.assertEqual(record["original"]["steps"], [s["id"] for s in journey["steps"]])
        self.assertEqual(record["minimized"]["steps"], ["s02"])
        self.assertEqual(record["minimized"]["actors"], ["alice"])
        self.assertNotEqual(record["original"]["digest"], record["minimized"]["digest"])

    def test_step_index_follows_step_ids_not_observation_positions(self):
        journey = JOURNEYS["J01"]
        comparison = {"rule": "J01.R4", "detail": {"step": "s10", "index": 8}}
        record = pj.reproducer_record(journey, comparison, lambda plan: "J01.R4")
        self.assertTrue(record["verified"])
        self.assertLess(len(record["minimized"]["steps"]), len(journey["steps"]))


class JournalTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.env = {"python": "x", "seed_digest": "s"}

    def payload(self, candidate=None, mutants=None):
        return {
            "selected": ALL,
            "reference": fake_reference(),
            "candidate": candidate or fake_reference(),
            "mutants": mutants,
            "reproducers": {},
        }

    def record(self, journal, digest="c" * 64, candidate=None):
        payload = self.payload(candidate, fake_mutants())
        verdict = pj.evaluate(
            RULES, ALL, payload["reference"], payload["candidate"], payload["mutants"]
        )
        return journal.record(RULES, digest, "r" * 64, self.env, payload, verdict)

    def different(self):
        candidate = fake_reference()
        candidate["J06"] = fake_run(JOURNEYS["J06"], "J06.R1")
        return candidate

    def test_reload_reproduces_the_verdict_from_stored_evidence(self):
        first = self.record(pj.Journal(self.directory))
        self.assertTrue(first["released"])
        again = pj.Journal(self.directory).effective("c" * 64)
        self.assertEqual(first, again)
        entry = json.loads((self.directory / "journal.json").read_text())["entries"][0]
        self.assertTrue(pj.Journal(self.directory).verify_entry(entry))
        self.assertEqual(entry["rules_digest"], RULES.digest)
        self.assertEqual(entry["environment"], self.env)

    def test_unknown_candidate_has_no_approval(self):
        self.record(pj.Journal(self.directory))
        other = pj.Journal(self.directory).effective("d" * 64)
        self.assertEqual(
            (other["entries"], other["approved"], other["released"]), (0, False, False)
        )

    def test_later_different_result_does_not_replace_an_earlier_difference(self):
        journal = pj.Journal(self.directory)
        self.record(journal, candidate=self.different())
        state = self.record(journal)
        self.assertEqual(state["entries"], 2)
        self.assertFalse(state["approved"])
        self.assertFalse(state["released"])
        self.assertTrue(state["conflict"])
        self.assertEqual(state["first_difference"], 1)

    def test_later_difference_after_approval_blocks_release(self):
        journal = pj.Journal(self.directory)
        self.assertTrue(self.record(journal)["released"])
        state = self.record(journal, candidate=self.different())
        self.assertFalse(state["approved"])
        self.assertFalse(state["released"])
        self.assertTrue(state["conflict"])
        self.assertEqual(state["first_difference"], 2)

    def test_tampered_observations_or_verdict_block_approval(self):
        journal = pj.Journal(self.directory)
        self.record(journal)
        blob = next((self.directory / "observations").glob("*.json"))
        original = blob.read_bytes()
        blob.write_bytes(original.replace(b'"status":200', b'"status":201', 1))
        self.assertFalse(pj.Journal(self.directory).effective("c" * 64)["approved"])
        blob.write_bytes(original)
        self.assertTrue(pj.Journal(self.directory).effective("c" * 64)["approved"])
        path = self.directory / "journal.json"
        data = json.loads(path.read_text())
        data["entries"][0]["verdict"]["approved"] = False
        path.write_text(json.dumps(data))
        self.assertFalse(pj.Journal(self.directory).effective("c" * 64)["verified"])

    def test_removed_history_breaks_the_chain(self):
        journal = pj.Journal(self.directory)
        self.record(journal, candidate=self.different())
        self.record(journal, digest="e" * 64)
        path = self.directory / "journal.json"
        data = json.loads(path.read_text())
        data["entries"].pop(0)
        path.write_text(json.dumps(data))
        self.assertFalse(pj.Journal(self.directory).effective("e" * 64)["approved"])


class ReaderTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "data.sqlite"

    def make(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(
                """
                CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT, display_name TEXT,
                  password_sha256 TEXT);
                CREATE TABLE bookmarks(id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INT,
                  title TEXT, url TEXT, archived INT DEFAULT 0, created_at TEXT);
                CREATE TABLE tags(id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INT, name TEXT);
                CREATE TABLE bookmark_tags(bookmark_id INT, tag_id INT);
                CREATE TABLE sessions(token TEXT, user_id INT);
                INSERT INTO users VALUES (1, 'alice', 'A', 'x');
                INSERT INTO bookmarks VALUES (9, 1, 'T', 'https://e.test', 0, 'now');
                INSERT INTO tags VALUES (1, 1, 'reading');
                INSERT INTO bookmark_tags VALUES (9, 1);
                INSERT INTO sessions VALUES ('t', 1);
                """
            )
            db.commit()

    def test_projection_reads_committed_rows(self):
        self.make()
        found = pj.read_committed(self.path)
        self.assertEqual(found["bookmarks"]["alice"][0]["tags"], ["reading"])
        self.assertEqual(found["tag_counts"], {"alice": {"reading": 1}})
        self.assertEqual(found["sessions"], {"alice": 1})
        self.assertEqual(found["sequence"], 9)
        self.assertEqual((found["orphan_links"], found["foreign_links"]), (0, 0))

    def test_reader_is_read_only(self):
        self.make()
        before = self.path.read_bytes()
        pj.read_committed(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_or_broken_database_raises(self):
        with self.assertRaises(pj.ReaderError):
            pj.read_committed(self.path)
        self.path.write_bytes(b"not a database")
        with self.assertRaises(pj.ReaderError):
            pj.read_committed(self.path)

    def scenario(self, reader):
        scenario = pj.Scenario.__new__(pj.Scenario)
        scenario.reader, scenario.db, scenario.reader_missing = reader, self.path, False
        scenario.server = None
        return scenario

    def test_reader_failure_marks_the_run_missing(self):
        for reader in (None, pj.read_committed):
            scenario = self.scenario(reader)
            step = {"id": "s1", "rule": "J03.R3", "actor": "reader", "op": "reader"}
            observation = scenario.execute(step)
            self.assertIsNone(observation["reader"])
            self.assertTrue(scenario.reader_missing)

    def test_working_reader_does_not_mark_the_run(self):
        self.make()
        scenario = self.scenario(pj.read_committed)
        step = {"id": "s1", "rule": "J03.R3", "actor": "reader", "op": "reader"}
        self.assertIsNotNone(scenario.execute(step)["reader"])
        self.assertFalse(scenario.reader_missing)


class ImplementationTests(unittest.TestCase):
    def make(self, manifest):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / "app.py").write_text("print()\n")
        (root / pj.MANIFEST).write_text(json.dumps(manifest))
        return root

    def test_manifest_limits_runtime_and_entry(self):
        good = self.make({"kind": "python", "entry": "app.py", "journeys": ["J01"]})
        self.assertEqual(pj.load_implementation(good).journeys, ("J01",))
        for manifest in (
            {"kind": "shell", "entry": "app.py"},
            {"kind": "python", "entry": "../app.py"},
            {"kind": "python", "entry": "missing.py"},
            {"kind": "python", "entry": ""},
        ):
            with self.assertRaises(pj.RunError):
                pj.load_implementation(self.make(manifest))
        with self.assertRaises(pj.RunError):
            pj.load_implementation(good, "x; rm")

    def test_unsupported_journey_is_reported(self):
        impl = pj.load_implementation(
            self.make({"kind": "python", "entry": "app.py", "journeys": []})
        )
        runner = pj.Runner(SimpleNamespace(), seed=ROOT / "missing")
        self.addCleanup(runner.close)
        self.assertEqual(runner.run(impl, JOURNEYS["J01"])["status"], "unsupported")

    def test_tree_digest_ignores_dependencies_and_data_but_not_source_or_fault(self):
        root = self.make({"kind": "python", "entry": "app.py"})
        first = pj.tree_digest(root)
        (root / "node_modules").mkdir()
        (root / "node_modules" / "x.js").write_text("1")
        (root / "data.sqlite").write_text("1")
        self.assertEqual(pj.tree_digest(root), first)
        self.assertNotEqual(pj.tree_digest(root, "J06"), first)
        (root / "app.py").write_text("print(1)\n")
        self.assertNotEqual(pj.tree_digest(root), first)

    def test_sanitize_removes_paths(self):
        drive = "C:" + "\\" + "Us" + "ers" + "\\" + "someone" + "\\" + "x.py"
        unix = "/ho" + "me/" + "me" + "/y"
        text = pj.sanitize(f"failed in {drive} and {unix}")
        self.assertNotIn("someone", text)
        self.assertNotIn("/me/", text)
        self.assertIn("<path>", text)


def e2e_ready():
    if os.environ.get("BISIM_PILOT_E2E") != "1":
        return "set BISIM_PILOT_E2E=1 to run the browser journeys"
    if not (REFERENCE / "node_modules" / "express").is_dir():
        return "run `npm ci` in examples/bookmarks/express first"
    if importlib.util.find_spec("flask") is None:
        return "run `pip install flask` first"
    if not (ROOT / "viewer" / "node_modules" / "@playwright").is_dir():
        return "run `npm ci` in viewer first"
    return None


@unittest.skipIf(e2e_ready(), e2e_ready() or "")
class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.evidence = Path(cls.directory.name) / "evidence"
        cls.browser = pj.BrowserClient()
        cls.addClassCleanup(cls.browser.close)
        started = time.monotonic()
        cls.report = pj.run_pilot(REFERENCE, CANDIDATE, cls.evidence, browser=cls.browser, budget=6)
        cls.seconds = time.monotonic() - started

    def test_all_ten_journeys_match_on_clean_controls(self):
        self.assertEqual(
            {j: r["status"] for j, r in self.report["journeys"].items()},
            {j: "matched" for j in ALL},
        )
        self.assertTrue(self.report["approved"])

    def test_reference_matches_itself(self):
        report = pj.run_pilot(
            REFERENCE,
            REFERENCE,
            Path(self.directory.name) / "self",
            browser=self.browser,
            mutants=False,
        )
        self.assertEqual({r["status"] for r in report["journeys"].values()}, {"matched"})
        self.assertTrue(report["approved"])
        self.assertFalse(report["released"], "no fault sweep, no release")

    def test_every_seeded_fault_fails_for_its_intended_rule(self):
        for fault, item in self.report["mutants"].items():
            with self.subTest(fault=fault):
                self.assertEqual(item["outcome"], "killed", item)
                self.assertEqual(item["intended_rule"], JOURNEYS[fault]["intended_rule"])

    def test_full_coverage_release_and_minimized_reproducers(self):
        coverage = self.report["coverage"]
        self.assertTrue(coverage["full"], coverage["blockers"])
        self.assertEqual(coverage["exercised"], coverage["obligations"])
        self.assertLess(coverage["stimuli"]["distinct"], coverage["stimuli"]["inputs"])
        self.assertTrue(self.report["released"])
        for fault in ALL:
            record = self.report["reproducers"][fault][fault]
            self.assertTrue(record["verified"], fault)
            self.assertLess(len(record["minimized"]["steps"]), len(record["original"]["steps"]))
            self.assertEqual(
                record["original"]["steps"], [s["id"] for s in JOURNEYS[fault]["steps"]]
            )

    def test_evidence_survives_a_reload(self):
        state = pj.Journal(self.evidence).effective(self.report["candidate_digest"])
        self.assertEqual(state, self.report["evidence"])
        self.assertTrue(state["released"])
        text = (self.evidence / "journal.json").read_text()
        self.assertNotIn("Users", text)

    def test_missing_reader_prevents_approval_and_never_replaces_earlier_evidence(self):
        before = pj.Journal(self.evidence).effective(self.report["candidate_digest"])
        self.assertTrue(before["released"])
        report = pj.run_pilot(
            REFERENCE,
            CANDIDATE,
            self.evidence,
            browser=self.browser,
            journeys=["J03"],
            mutants=False,
            reader=None,
        )
        self.assertFalse(report["approved"])
        self.assertEqual(report["journeys"]["J03"]["status"], "missing")
        self.assertFalse(report["released"])
        state = pj.Journal(self.evidence).effective(self.report["candidate_digest"])
        self.assertFalse(state["approved"])
        self.assertFalse(state["released"])
        self.assertTrue(state["conflict"])
        self.assertEqual(state["entries"], 2)

    def test_pagination_excluded_blocks_full_coverage(self):
        report = pj.run_pilot(
            REFERENCE,
            CANDIDATE,
            Path(self.directory.name) / "subset",
            browser=self.browser,
            journeys=["J05", "J07"],
        )
        self.assertTrue(report["approved"])
        self.assertEqual(report["mutants"]["J06"]["outcome"], "surviving")
        self.assertFalse(report["coverage"]["full"])
        self.assertFalse(report["released"])

    def test_cli_exit_code_blocks_a_faulty_candidate(self):
        evidence = Path(self.directory.name) / "cli"
        base = [
            sys.executable,
            "-I",
            str(ROOT / "scripts" / "pilot_compare.py"),
            "--reference",
            str(REFERENCE),
            "--candidate",
            str(CANDIDATE),
            "--evidence",
            str(evidence),
            "--journeys",
            "J06",
        ]
        done = subprocess.run(
            [*base, "--fault", "J06"], capture_output=True, text=True, timeout=300, check=False
        )
        self.assertEqual(done.returncode, 1, done.stderr)
        report = json.loads(done.stdout)
        self.assertEqual(report["journeys"]["J06"]["rule"], "J06.R1")
        self.assertFalse(report["released"])
        self.assertNotIn(str(ROOT), done.stdout)

    def test_zz_report_wall_time(self):
        print(f"\npilot full run: {self.seconds:.0f}s", file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
