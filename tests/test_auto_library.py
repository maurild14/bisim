"""Controller contracts without Docker, external code, or providers."""

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from bisim.auto_library import Library, _finding
from bisim.auto_library_package import WHEEL, prepare
from bisim.auto_library_probes import proposed
from bisim.auto_library_worker import _observe
from bisim.repo_store import Denied
from scripts.auto_library_benchmark import benchmark


class Double:
    """Independent test transport. The worker sees only the call arguments."""

    identity = "test-worker"
    fault = None
    calls = 0

    def run(self, side, language, request):
        if side == "tests":
            assert request["tests"]
            return [{"value": True}]
        self.calls += 1
        if side != "source":
            assert "files" not in request
        assert "expected" not in request and "rows" not in request
        results = []
        for args in request["cases"]:
            x = args[0]
            if type(x) is str:
                on = len(args) == 2 and args[1].get("alternate", False)
                y = {"value": bool(x.strip()) and (on or "/" in x)}
            else:
                y = {"error": "TypeError"}
            results.append(y)
        if self.fault == "unstable" and self.calls % 2:
            results[0] = {"value": "test marker"}
        if self.fault == "swallow" and side != "source":
            results = [{"value": False} if "error" in r else r for r in results]
        if self.fault == "delivery" and side == "delivery":
            results[0] = {"value": None}
        return results


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source = root / "source"
        self.source.mkdir()
        (self.source / "license").write_text("Synthetic notice", encoding="utf8")
        (self.source / "index.js").write_text(
            "export default function check(input, {alternate=false}) { return new URL(input.trim()) }",
            encoding="utf8",
        )
        (self.source / "index.d.ts").write_text(
            "interface Config { alternate?: boolean }", encoding="utf8"
        )
        (self.source / "test.js").write_text(
            'import call from "./index.js"; call("private_marker")', encoding="utf8"
        )
        self.project = root / "target"
        (self.project / "rewrite").mkdir(parents=True)
        (self.project / "rewrite/__init__.py").write_text(
            "def invoke(x): return x", encoding="utf8"
        )
        (self.project / "README.md").write_text("Example", encoding="utf8")
        (self.project / "test_usage.py").write_text("assert True", encoding="utf8")
        self.lib = Library(self.source, "python")
        self.lib._worker = Double()

    def test_mined_and_sealed(self):
        ledger = self.lib.capture("seed-marker")
        self.assertEqual(self.lib.worker.calls, 2)
        self.assertGreater(ledger["counts"]["sealed"], 24)
        self.assertGreater(ledger["counts"]["options"], 0)
        view = self.lib.contract(ledger)
        self.assertFalse(view["options"][0]["default"])
        self.assertEqual(view["literal_examples"], 1)
        self.assertNotIn("private_marker", json.dumps(view))
        self.assertNotIn("seed-marker", json.dumps(view))
        sealed = next(r for r in ledger["rows"] if r["origin"] == "sealed")
        self.assertNotIn(sealed["args"][0], json.dumps(view))
        failing = _finding(sealed, {"value": "another_marker"})
        self.assertIsNone(failing["args"])
        self.assertNotIn("another_marker", json.dumps(failing))

    def test_monotonic_evidence_and_staleness(self):
        original = self.lib.capture("seed")
        proposals = [{"args": ["different"]}]
        revised = self.lib.extend(original, proposals)
        self.assertEqual(original["rows"], revised["rows"][:-1])
        self.assertIs(self.lib.extend(revised, proposals), revised)
        self.assertEqual(self.lib.worker.calls, 4)
        self.lib.worker.identity = "new-worker"
        with self.assertRaisesRegex(Denied, "recapture_required"):
            self.lib.compare(original, self.project)
        self.lib.worker.identity = "test-worker"
        revised["rows"].pop()
        with self.assertRaisesRegex(Denied, "recapture_required"):
            self.lib.contract(revised)

    def test_unstable_reference_and_candidate(self):
        self.lib.worker.fault = "unstable"
        with self.assertRaisesRegex(Denied, "unstable_reference"):
            self.lib.capture("seed")
        self.lib.worker.fault = None
        ledger = self.lib.capture("seed")
        self.lib.worker.fault = "unstable"
        result = self.lib.compare(ledger, self.project)
        self.assertFalse(result["passed"])
        self.assertIn("unstable_candidate", result["gaps"])
        self.assertEqual(result["findings"], [])

    def test_sensitivity_and_type_error(self):
        ledger = self.lib.capture("seed")
        self.assertTrue(all(ledger["mutation_mismatches"].values()))
        self.lib.worker.fault = "swallow"
        result = self.lib.compare(ledger, self.project)
        self.assertEqual(result["findings"][0]["classification"], "exception")
        self.assertFalse(result["passed"])

    def test_package_and_clean_failure(self):
        ledger = self.lib.capture("seed")
        self.assertTrue(self.lib.compare(ledger, self.project)["passed"])
        challenge = [self.lib.challenge(ledger)]
        data, test = self.lib.deliver(ledger, self.project, challenge)
        self.assertGreater(test["fresh"], 0)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIn(WHEEL, archive.namelist())
            self.assertIn("notices/license", archive.namelist())
            self.assertNotIn("rows", json.loads(archive.read("evidence.json")))
        self.lib.worker.fault = "delivery"
        with self.assertRaisesRegex(Denied, "delivery_failed"):
            self.lib.deliver(ledger, self.project, challenge)
        self.lib.notices = {}
        with self.assertRaisesRegex(Denied, "missing_notice"):
            self.lib.deliver(ledger, self.project, challenge)

    def test_refusals(self):
        for value in [{"$bytes": "bad"}, {"$integer": "1.1"}, {"$missing": True}]:
            with self.assertRaisesRegex(Denied, "invalid_proposal"):
                list(proposed([{"args": [value]}]))
        with self.assertRaisesRegex(Denied, "unexpected_dependency"):
            prepare({"rewrite/__init__.py": b"import subprocess"}, "python", {})
        with self.assertRaisesRegex(Denied, "source_independence"):
            prepare(
                {"rewrite/__init__.py": b"def invoke(x): return open('reference.js').read()"},
                "python",
                {},
            )
        with self.assertRaisesRegex(Denied, "unexpected_dependency"):
            prepare({"index.ts": b'import {spawn} from "node:child_process"'}, "typescript", {})
        with self.assertRaisesRegex(Denied, "invalid_observation"):
            _observe(b'{"error":"private_marker"}')
        (self.source / "package.json").write_text('{"dependencies":{"test":"1"}}', encoding="utf8")
        with self.assertRaisesRegex(Denied, "runtime_dependencies_unavailable"):
            Library(self.source, "python")

    def test_benchmark_dimensions(self):
        first = benchmark("seed-one")
        second = benchmark("seed-two")
        self.assertNotEqual(first["url"], second["url"])
        self.assertEqual(len(first["url"]), 143)
        self.assertEqual(len(first["newline"]), 25)
