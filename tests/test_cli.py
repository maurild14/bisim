"""Black-box checks for safe preview, errors and public CLI output."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim.project import private_directory
from bisim.registry import Registry


class CliTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name) / "private-state"
        self.env = dict(os.environ, BISIM_STATE_HOME=str(self.home))

    def invoke(self, *args, code=0):
        process = subprocess.run(
            [sys.executable, "-m", "bisim", *args, "--json"],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(process.returncode, code, process.stderr)
        self.assertNotIn(str(self.home), process.stdout)
        self.assertEqual(process.stderr, "")
        result = json.loads(process.stdout)
        self.assertEqual(result["schema_version"], 1)
        return result

    def test_preview_does_not_write_or_execute(self):
        self.env["DOCKER_HOST"] = "tcp://invalid.invalid:1"
        plan = self.invoke("init", "--reference", "HEAD")
        self.assertFalse(plan["saved"])
        self.assertFalse(self.home.exists())
        self.assertEqual(plan["reference"]["reader"], "sqlite")
        self.assertEqual(plan["candidate"]["router"], "app")
        for side in ("reference", "candidate"):
            self.assertEqual(plan[side]["lifecycle"]["reset"], "fresh SQLite volume")
            self.assertEqual(plan[side]["actions"]["save"], "Confirm purchase")

    def test_errors_never_echo_user_supplied_input(self):
        for args in [
            ("inspect", "private-value"),
            ("init", "--reference", "private-value"),
            ("compare", "--flow", "private-value"),
            ("private-value",),
        ]:
            with self.subTest(args=args):
                error = self.invoke(*args, code=3)
                self.assertNotIn("private-value", str(error))

    def test_writes_and_deletion_require_explicit_flags(self):
        self.invoke("init", "--reference", "HEAD", "--w", code=3)
        self.invoke("purge", "bogus", "--conf", code=3)
        self.assertFalse(self.home.exists())

    def test_list_rejects_unrecognized_progress_before_disclosure(self):
        with patch.dict(os.environ, self.env):
            registry = Registry(private_directory(Path.cwd()))
            row, _ = registry.register({"flows": ["wholesale"]})
            self.assertTrue(registry.claim(row["id"]))
            registry.progress(row["id"], "wholesale.reference")
            self.assertEqual(self.invoke("list")["runs"][0]["stage"], "wholesale.reference")
            registry.progress(row["id"], "private-marker")
            reply = self.invoke("list", code=3)
            self.assertIn("withheld", reply["error"])
            self.assertNotIn("private-marker", str(reply))

    def test_missing_isolation_blocks_execution(self):
        self.env["DOCKER_HOST"] = "tcp://invalid.invalid:1"
        self.invoke("compare", "--reference", "HEAD", code=3)
        self.assertEqual(self.invoke("list")["runs"], [])

    def test_initialization_is_idempotent_and_keeps_user_choices(self):
        initial = self.invoke("init", "--reference", "HEAD", "--write")
        second = self.invoke("init", "--reference", "HEAD", "--write")
        self.assertEqual(initial, second)
        self.assertTrue(self.home.exists())
        self.assertTrue(initial["saved"])
        self.assertEqual(self.invoke("list")["runs"], [])
