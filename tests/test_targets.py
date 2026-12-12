"""Cross-folder CLI, viewer and worker round trips without running a store."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim.cli import dispatch, parser
from bisim.disclosure import public_report
from bisim.project import FLASK_STORE, defaults, private_directory, resolve, restore
from bisim.review import Review
from bisim.source import ConfigurationError

PYTHON = "224eceb14938c771fc6211fdb8694308646f6615"
RUNTIME = {
    "image": "sha256:" + "1" * 64,
    "node": "v24.0.1",
    "chromium": "154.0.2.3",
    "python": "3.12.1",
    "flask": "3.1.2",
    "network": "loopback",
    "privileged": False,
    "reader": "sqlite",
}


@patch("bisim.sandbox.Sandbox.__init__", return_value=None)
class TargetTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(Path(temporary.name).resolve() / "state"))
        env.start()
        self.addCleanup(env.stop)
        self.root = Path.cwd()
        self.review = Review(self.root)
        self.args = ["--reference", "4968138", "--candidate", PYTHON, "--target", "flask"]

    def cli(self, *args):
        result, code = dispatch(parser().parse_args(list(args)), True)
        self.assertEqual(code, 0)
        return result

    @patch("bisim.cli.launch")
    @patch("bisim.review.launch")
    @patch("bisim.sandbox.Sandbox.diagnose", return_value=RUNTIME)
    def test_pin_compare_restore_and_repeat(self, *_):
        result = self.cli("init", *self.args, "--write")
        self.assertEqual(result["candidate"]["router"], "flask")
        profile = defaults(private_directory(self.root))
        sources = resolve(self.root, profile)
        self.assertEqual(sources["reference"].router, "pages")
        self.assertEqual(sources["candidate"].router, "flask")
        key = self.cli("compare", "--defer")["id"]
        registry = self.review.registry
        row = registry.get(key)
        plan = row["plan"]
        self.assertEqual(plan["candidate_folder"], FLASK_STORE)
        self.assertEqual(restore(self.root, plan)[0], sources)
        self.assertNotIn(FLASK_STORE, str(public_report(row)))
        registry.cancel(key)
        for repeat in [
            self.cli("repeat", key, "--defer"),
            self.review.dispatch("repeat", {"id": key, "request": "a" * 32}),
        ]:
            self.assertEqual(registry.get(repeat["id"])["plan"], plan)
        other = self.cli("compare", "--target", "same-folder", "--defer")
        self.assertEqual(registry.get(other["id"])["plan"]["candidate"]["router"], "app")

    @patch("bisim.cli.launch")
    @patch("bisim.sandbox.Sandbox.diagnose", return_value=RUNTIME)
    def test_path_and_runtime_are_bounded(self, *_):
        key = self.cli("compare", *self.args, "--defer")["id"]
        for field, value in [("flask", "private-marker"), ("python", None), ("unknown", 0)]:
            row = self.review.registry.get(key)
            row["plan"]["runtime"][field] = value
            with self.assertRaises(ConfigurationError):
                public_report(row)
        row = self.review.registry.get(key)
        row["plan"]["candidate_folder"] = "private-marker"
        with self.assertRaises(ConfigurationError):
            public_report(row)
        with self.assertRaises(ConfigurationError):
            self.cli(
                "init", "--reference", "4968138", "--candidate", "1c9ef49", "--target", "flask"
            )
