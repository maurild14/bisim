"""Public repo commands. The instrumented boundary never runs imported code."""

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bisim.cli import main


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "one"
        self.target = self.root / "two"
        for folder in self.source, self.target:
            folder.mkdir()
            (folder / "main.py").write_text('raise AssertionError("never execute on host")')
            (folder / "requirements.txt").write_text("")
        home = patch.dict(os.environ, BISIM_STATE_HOME=str(self.root / "state"))
        home.start()
        self.addCleanup(home.stop)

    def cli(self, *args, code=0, stdin=""):
        out = io.StringIO()
        with redirect_stdout(out), patch("sys.stdin", io.TextIOWrapper(io.BytesIO(stdin.encode()))):
            rc = main(["repo", *map(str, args), "--json"])
        reply = json.loads(out.getvalue())
        self.assertEqual(rc, code, reply)
        self.assertIn("schema", reply)
        self.assertNotIn(str(self.root), str(reply))
        return reply

    def opened(self):
        return self.cli(
            "open", "--mode", "compare", "--source", self.source, "--target", self.target
        )


class RepositoryTests(Workspace):
    def test_passive_pins_and_unavailable_execution(self):
        first = self.opened()
        inspected = self.cli("inspect", first["id"])
        self.assertEqual(first["pins"], inspected["pins"])
        self.assertTrue(inspected["inventory"]["source"]["components"])
        (self.target / "main.py").write_text("pass")
        self.assertNotEqual(self.opened()["pins"], first["pins"])
        self.cli("run", first["id"], "--confirm", code=3)
        self.cli("doctor", first["id"], code=2)
        self.cli("capture", first["id"], code=3)
        self.cli("cancel", first["id"], code=5)
        self.cli("approve", first["id"], "--digest", "bad", "--confirm", code=3)

    def test_preview_and_blank_plan(self):
        preview = self.cli(
            "open",
            "--mode",
            "migrate",
            "--language",
            "go",
            "--source",
            "https://github.com/example/project",
        )
        self.assertEqual(preview["reason"], "fetch_required")
        blank = self.cli("open", "--mode", "migrate", "--language", "go", "--source", self.source)
        self.assertEqual(blank["target"]["language"], "go")
        self.assertIsNone(blank["pins"]["target"])
        self.assertFalse(self.cli("plan", blank["id"])["coverage"]["complete"])
        self.cli("open", "--mode", "compare", "--source", self.source, code=3)
