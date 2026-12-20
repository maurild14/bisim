"""V11 boundary and symbol mining, V12 discovered test commands. Synthetic data only."""

import base64
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

from bisim import auto_library_worker as worker
from bisim.auto_library import Library
from bisim.auto_library_package import deliverable, discover_tests, instructions
from bisim.auto_library_probes import SYMBOLS, UNICODE, _valid, mine, proposed
from bisim.repo_store import Denied

META = ".*+?^${}()|[]\\-"


def reference(args):
    x = args[0]
    if type(x) is str and len(args) == 2 and args[1].get("alternate"):
        return {"value": x.upper()}
    if type(x) is int:
        return {"value": x >= 12}
    if type(x) is str:
        return {"value": "".join("\\" + c if c in META else c for c in x)}
    return {"value": x}


def threshold(args):
    x = args[0]
    return {"value": x > 12} if type(x) is int else reference(args)


def hyphen_only(args):
    x = args[0]
    return {"value": x.replace("-", "\\-")} if type(x) is str else reference(args)


def identity(args):
    return {"value": args[0]}


class Transport:
    identity = "test-worker"

    def __init__(self, candidate):
        self.candidate, self.requests = candidate, []

    def run(self, side, language, request):
        if side == "tests":
            self.requests.append(request)
            return [{"value": True}]
        function = reference if side == "source" else self.candidate
        return [function(args) for args in request["cases"]]


SOURCE = (
    "export default function f(value, options) {\n"
    "  if (value >= 12) return true;\n"
    "  return String(value).replace(/[.*+?^${}()|[\\]\\\\-]/g, '\\\\$&');\n}\n"
)


class Boundaries(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source, self.project = root / "source", root / "target"
        self.source.mkdir()
        (self.source / "license").write_text("Synthetic notice", encoding="utf8")
        (self.source / "index.js").write_text(SOURCE, encoding="utf8")
        (self.source / "index.d.ts").write_text(
            "export default function f(v: string | Uint8Array, o?: C): unknown;\n"
            "interface C { alternate?: boolean }",
            encoding="utf8",
        )
        (self.source / "test.js").write_text("// none", encoding="utf8")
        (self.project / "rewrite").mkdir(parents=True)
        (self.project / "rewrite/__init__.py").write_text("def invoke(x): return x", "utf8")
        (self.project / "README.md").write_text("Example", encoding="utf8")
        (self.project / "test_usage.py").write_text("import unittest", encoding="utf8")

    def library(self, candidate):
        lib = Library(self.source, "python")
        lib._worker = Transport(candidate)
        return lib, lib.capture("seed-marker")

    def test_mining_and_provenance(self):
        lib, ledger = self.library(reference)
        self.assertEqual(lib.info["boundaries"], [12])
        counts = ledger["counts"]
        for tag in ("boundary", "escape", "unicode", "development", "sealed"):
            self.assertGreater(counts["provenance"][tag], 0, tag)
        self.assertEqual(counts["stimuli"], len(ledger["rows"]))
        args = [row["args"] for row in ledger["rows"]]
        for expected in ([11], [12], [13], ["a.b"], ["a-b"], [UNICODE[0]], ["a\r\n"]):
            self.assertIn(expected, args)
        self.assertTrue(any(type(a[0]) is dict for a in args), "bytes")
        self.assertTrue(any(len(a) == 2 for a in args), "options")
        extended = lib.extend(ledger, [{"args": ["different"]}])
        self.assertEqual(extended["rows"][-1]["provenance"], "proposed")
        self.assertEqual(ledger["rows"], extended["rows"][:-1])
        view = json.dumps(lib.contract(ledger), ensure_ascii=False)
        self.assertNotIn("seed-marker", view)
        sealed = next(r for r in ledger["rows"] if r["provenance"] == "sealed")
        self.assertNotIn(sealed["args"][0], view)
        self.assertGreater(ledger["mutation_mismatches"]["off_by_one"], 0)
        self.assertGreater(ledger["mutation_mismatches"]["partial_escape"], 0)

    def test_omissions_are_disclosed(self):
        body = " ".join(f"if (x > {n}) y();" for n in range(2, 14)) + " if (x > 1.5) z();"
        info, _ = mine({"index.js": body.encode()}, "index.js")
        self.assertEqual(info["boundaries"], list(range(2, 10)))
        self.assertEqual(info["omitted"]["boundaries"], 4)
        self.assertEqual(info["omitted"]["non_integer_conditions"], 1)
        self.assertFalse(info["omitted"]["truncated_source"])
        info, _ = mine({"index.js": b"x = () => 5; " + b"/**/" * 20000}, "index.js")
        self.assertEqual(info["boundaries"], [])
        self.assertTrue(info["omitted"]["truncated_source"])

    def test_threshold_off_by_one_is_found_at_twelve(self):
        lib, ledger = self.library(reference)
        self.assertTrue(lib.compare(ledger, self.project)["passed"])
        lib._worker.candidate = threshold
        result = lib.compare(ledger, self.project)
        self.assertFalse(result["passed"])
        self.assertEqual([f["args"] for f in result["findings"]], [[12]])
        self.assertEqual(result["counts"]["differences"], 1)

    def test_hyphen_only_rewrite_is_found(self):
        lib, ledger = self.library(reference)
        lib._worker.candidate = hyphen_only
        result = lib.compare(ledger, self.project)
        self.assertFalse(result["passed"])
        self.assertIn(result["findings"][0]["args"][0], [s for s in SYMBOLS if s != "a-b"])

    def test_identity_is_found(self):
        lib, ledger = self.library(reference)
        lib._worker.candidate = identity
        result = lib.compare(ledger, self.project)
        self.assertFalse(result["passed"])
        self.assertTrue(result["findings"])

    def test_unobservable_boundary_surfaces_as_gap(self):
        (self.source / "index.js").write_text("export default (x) => { if (x < 3) return 1; }")
        lib = Library(self.source, "python")
        lib._worker = Transport(lambda args: {"value": True})
        lib._worker.run = lambda side, language, request: [{"value": True}] * len(request["cases"])
        ledger = lib.capture("seed")
        self.assertEqual(ledger["mutation_mismatches"]["off_by_one"], 0)
        self.assertNotIn("partial_escape", ledger["mutation_mismatches"])
        self.assertIn("surviving_off_by_one", lib.compare(ledger, self.project)["gaps"])

    def test_unicode_admitted_controls_still_rejected(self):
        for text in UNICODE + ["a\r\n", "a\tb"]:
            self.assertTrue(_valid(text), text)
        for text in ["a\x00b", "a\x1b[0m", "a" * 129, "a\u202eb", "a\ud800"]:
            self.assertFalse(_valid(text), repr(text))
        with self.assertRaises(Denied):
            list(proposed([{"args": ["a\x00"]}]))


def py_file(name, body):
    return name, body.encode()


GOOD = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): self.assertTrue(True)\n"
SKIPPED = "import unittest\n@unittest.skip('x')\nclass T(unittest.TestCase):\n    def test_a(self): pass\n"
NODE = "import test from 'node:test';\nimport assert from 'node:assert';\n"
NODE_GOOD = NODE + "test('a', () => assert.ok(true));\n"
NODE_BAD = NODE + "test('a', () => assert.ok(false));\n"
NODE_SKIP = NODE + "test.skip('a', () => {});\n"


class DiscoveredCommands(unittest.TestCase):
    def test_python_layouts(self):
        files = {"README.md": b"x", "rewrite/__init__.py": b"def invoke(x): return x"}
        cases = {
            "root": ({"test_root.py": GOOD}, "python -m unittest test_root"),
            "nested": ({"tests/test_n.py": GOOD}, "python -m unittest tests.test_n"),
            "mixed": (
                {"tests/test_n.py": GOOD, "test_root.py": GOOD, "tests/sub/test_d.py": GOOD},
                "python -m unittest test_root tests.sub.test_d tests.test_n",
            ),
        }
        for name, (tests, command) in cases.items():
            found = discover_tests({**files, **{k: v.encode() for k, v in tests.items()}}, "python")
            self.assertEqual(found["command"], command, name)
            self.assertEqual("python " + " ".join(found["run"]), command)
        with self.assertRaisesRegex(Denied, "missing_candidate_tests"):
            discover_tests(files, "python")
        with self.assertRaisesRegex(Denied, "invalid_package_path"):
            discover_tests({"tests/test-x.py": GOOD.encode()}, "python")

    def test_node_layouts(self):
        for tests, command in [
            ({"a.test.js": 1}, "node --test a.test.js"),
            ({"test/a.js": 1, "tests/b.mjs": 1}, "node --test test/a.js tests/b.mjs"),
            ({"x.test.ts": 1, "test/a.js": 1}, "node --test test/a.js x.test.ts"),
        ]:
            files = {name: b"x" for name in tests} | {"index.ts": b"export default 1"}
            self.assertEqual(discover_tests(files, "typescript")["command"], command)
        with self.assertRaisesRegex(Denied, "missing_candidate_tests"):
            discover_tests({"index.ts": b"export default 1"}, "typescript")

    def test_published_everywhere(self):
        files = {
            "README.md": b"doc",
            "rewrite/__init__.py": b"def invoke(x): return x",
            "tests/test_n.py": GOOD.encode(),
        }
        command = "python -m unittest tests.test_n"
        self.assertTrue(instructions(files, "python").endswith("\n" + command))
        data = deliverable({}, files, {"notices/license": b"n"}, "python", {})
        with zipfile.ZipFile(BytesIO(data)) as archive:
            self.assertIn(command, archive.read("INSTALL.txt").decode())

    def test_compare_runs_the_published_command(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "src").mkdir()
            (root / "src/license").write_text("n")
            (root / "src/index.js").write_text("export default (x) => x")
            lib = Library(root / "src", "python")
            lib._worker = Transport(reference)
            project = root / "p"
            (project / "rewrite").mkdir(parents=True)
            (project / "tests").mkdir()
            (project / "rewrite/__init__.py").write_text("def invoke(x): return x")
            (project / "README.md").write_text("doc")
            (project / "tests/test_n.py").write_text(GOOD)
            ledger = lib.capture("seed")
            self.assertTrue(lib.compare(ledger, project)["passed"])
            request = lib._worker.requests[0]
            self.assertEqual(request["run"], ["-m", "unittest", "tests.test_n"])
            self.assertIn("tests/test_n.py", request["tests"])
            (project / "tests/test_n.py").unlink()
            self.assertIn("missing_candidate_tests", lib.compare(ledger, project)["gaps"])


def put(root, tests):
    for name, body in tests.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(body)


class LocalWorkerScripts(unittest.TestCase):
    """Run the in-container suite runners locally against synthetic layouts."""

    def execute(self, language, tests):
        files = {name: body.encode() for name, body in tests.items()}
        found = discover_tests(files, language)
        request = {
            "tests": {n: base64.b64encode(files[n]).decode() for n in found["write"]},
            "run": found["run"],
        }
        if language == "python":
            script = (
                "import json,sys,base64,subprocess\nfrom pathlib import Path\n"
                "payload=json.load(sys.stdin)\n" + worker._PY_SUITE
            )
            command = [sys.executable, "-I", "-c", script]
        else:
            if not shutil.which("node"):
                self.skipTest("node unavailable")
            script = (
                'import {readFileSync,writeFileSync,mkdirSync} from "node:fs";'
                'import {dirname} from "node:path";'
                'import {execFileSync} from "node:child_process";'
                'import {Buffer} from "node:buffer";'
                'const {tests,run}=JSON.parse(readFileSync(0,"utf8"));'
                + worker._NODE_SUITE
                + "runSuite(tests,run);"
            )
            command = ["node", "--input-type=module", "-e", script]
        with tempfile.TemporaryDirectory() as temp:
            done = subprocess.run(
                command,
                input=json.dumps(request).encode(),
                cwd=temp,
                capture_output=True,
                check=False,
                timeout=60,
            )
        return done.returncode

    def test_python_suites(self):
        self.assertEqual(self.execute("python", {"test_a.py": GOOD}), 0)
        self.assertEqual(self.execute("python", {"tests/test_a.py": GOOD}), 0)
        mixed = {"test_a.py": GOOD, "tests/test_b.py": GOOD, "tests/helper.py": "X = 1\n"}
        self.assertEqual(self.execute("python", mixed), 0)
        self.assertNotEqual(self.execute("python", {"test_a.py": "# nothing\n"}), 0)
        self.assertNotEqual(self.execute("python", {"tests/test_a.py": SKIPPED}), 0)
        failing = GOOD.replace("assertTrue(True)", "assertTrue(False)")
        self.assertNotEqual(self.execute("python", {"test_a.py": failing}), 0)

    def test_node_suites(self):
        self.assertEqual(self.execute("typescript", {"a.test.js": NODE_GOOD}), 0)
        mixed = {"a.test.js": NODE_GOOD, "tests/b.mjs": NODE_GOOD}
        self.assertEqual(self.execute("typescript", mixed), 0)
        self.assertNotEqual(self.execute("typescript", {"a.test.js": NODE}), 0)
        self.assertNotEqual(self.execute("typescript", {"a.test.js": NODE_SKIP}), 0)
        self.assertNotEqual(self.execute("typescript", {"a.test.js": NODE_BAD}), 0)
