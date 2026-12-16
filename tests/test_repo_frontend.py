"""The static-site adapter reads markup passively and delegates actions to the worker."""

import hashlib
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from test_repo import Workspace

from scripts.workbench import image_id

PAGE = """
<main>
  <output data-testid="total">0</output>
  <button onclick="document.querySelector('output').value=++count">Add</button>
</main>
<script>let count=0;</script>
"""


class Frontend(Workspace):
    def setUp(self):
        super().setUp()
        self.source = self.root / "site"
        self.target = self.root / "rewrite"
        for folder in (self.source, self.target):
            folder.mkdir()
            (folder / "index.html").write_text(PAGE)
        env = patch.dict(
            os.environ,
            BISIM_SOURCE_IMAGE="sha256:" + "1" * 64,
            BISIM_TARGET_IMAGE="sha256:" + "2" * 64,
            BISIM_REPO_RELEASE="3" * 64,
        )
        env.start()
        self.addCleanup(env.stop)

    def compare(self, code=0):
        return self.cli(
            "open",
            "--mode",
            "compare",
            "--source",
            self.source,
            "--target",
            self.target,
            "--auto",
            code=code,
        )

    def test_site_and_migration(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            draft = self.compare()
            migrated = self.cli(
                "open", "--mode", "migrate", "--source", self.source, "--language", "go", "--auto"
            )
        self.assertIsNone(draft["verdict"])
        self.assertEqual(draft["automation"]["detected"]["source"]["language"], "html")
        self.assertIn("http.server", draft["profile"]["target"]["start"])
        cases = draft["plan"]["operations"][0]["cases"]
        self.assertEqual([len(c["steps"][0]["source"]["body"]) for c in cases], [1, 2, 3])
        self.assertEqual(
            cases[1]["steps"][0]["source"]["body"][0],
            {"role": "button", "action": "click", "name": "Add"},
        )
        self.assertEqual(
            migrated["profile"]["target"]["start"], ["env", "PORT={port}", "./application"]
        )
        context = migrated["plan"]["tasks"][0]["context"]
        self.assertNotIn("querySelector", context)
        self.assertNotIn("total", context)

    def test_internal_link_and_back(self):
        (self.source / "index.html").write_text('<main>Home</main><a href="./info.html">More</a>')
        (self.source / "info.html").write_text("<main>Inventory</main>")
        cases = self.compare()["plan"]["operations"][0]["cases"]
        actions = cases[-1]["steps"][0]["source"]["body"]
        self.assertEqual([a["action"] for a in actions], ["click", "back", "read"])

    def test_missing_scope_and_storage_require_review(self):
        for markup in (
            '<main>Home</main><a href="https://example.org/">Remote</a>',
            '<main>Home</main><a href="../info.html">Remote</a>',
            PAGE + "<script>localStorage.clear()</script>",
            PAGE + "<button>Add</button>",
            PAGE + "<form></form>",
        ):
            with self.subTest(page=markup[:30]):
                (self.source / "index.html").write_text(markup)
                self.assertIsNone(self.compare(2)["verdict"])

    @unittest.skipUnless(os.getenv("BISIM_FRONTEND_E2E"), "requires a reviewed Chromium observer")
    def test_real_browser_comparison(self):
        (self.target / "index.html").write_text(PAGE.replace("++count", "count+=2"))
        driver = Path(__file__).resolve().parents[1] / "scripts" / "repository_driver.py"
        image = image_id("python:3.12-slim")
        with patch.dict(
            os.environ,
            BISIM_REPO_DRIVER=str(driver),
            BISIM_REPO_RELEASE=hashlib.sha256(driver.read_bytes()).hexdigest(),
            BISIM_OBSERVER_IMAGE=image_id(os.environ["BISIM_FRONTEND_E2E"]),
            BISIM_SOURCE_IMAGE=image,
            BISIM_TARGET_IMAGE=image,
        ):
            key = self.compare()["id"]
            captured = self.cli("capture", key, "--confirm")
            self.assertTrue(captured["automation"]["source_derived"])
            self.assertEqual(len(captured["capture"]["checks"]), 6)
            self.cli("approve", key, "--digest", captured["digest"], "--confirm")
            run = self.cli("run", key, "--confirm", code=1)
            self.assertEqual(run["verdict"], "regression")
            self.assertEqual(sum(check["matched"] for check in run["checks"]), 4)
            self.assertEqual(run["first_difference"]["path"], "/body")
            self.assertEqual(
                {item["case"] for item in run["checks"] if not item["matched"]},
                {"interface.counterexample", "interface.challenge"},
            )
            self.assertFalse(run["project_verified"])
