"""Offline checks for the real stateful trial's recipes and trust boundary."""

import hashlib
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bisim.repo_profile import validate_profile, validate_scope
from scripts import qualify_state as trial
from scripts import state_images as images


class StatefulTrialTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_strict_profile_and_all_sequence_checkpoints(self):
        self.assertEqual(trial.LOCK, images.LOCK)
        inputs = json.loads(Path(__file__).with_name("qualification-inputs.json").read_bytes())
        source = next(item for item in inputs["repositories"] if item["id"] == "linkding")
        self.assertEqual(source["commit"], trial.COMMIT)
        profile = validate_profile(
            {
                "schema": "runner-profile/v1",
                "release": "a" * 64,
                "source": trial.source("sha256:" + "b" * 64),
                "target": trial.source("sha256:" + "c" * 64),
            }
        )
        self.assertEqual([r["id"] for r in profile["source"]["readers"]], ["bookmarks", "edges"])
        for browser in (True, False):
            plan = validate_scope(trial.scope(browser), {})
            cases = plan["operations"][0]["cases"]
            self.assertEqual({c["kind"] for c in cases}, {"control", "challenge", "counterexample"})
            for case in cases:
                required = {step["id"] for step in case["steps"]}
                self.assertEqual("ui" in required, browser)
                for path in ("/bookmarks", "/edges"):
                    self.assertEqual(
                        {
                            r["step"]
                            for r in case["rules"]
                            if r["at"] == "commit" and r["path"] == path
                        },
                        required,
                    )
                self.assertIn(
                    ("archive.status", 204), [(r["id"], r["expected"]) for r in case["rules"]]
                )

    def test_mutations_target_only_the_archive_action(self):
        path = self.folder / "bookmarks/api/routes.py"
        path.parent.mkdir(parents=True)
        method = b"        bookmarks.archive_bookmark(bookmark)"
        for scenario in ("lost", "owner"):
            path.write_bytes(method + b"\n        return response\n")
            trial.mutate(self.folder, scenario)
            self.assertNotIn(method, path.read_bytes())
            self.assertTrue(path.read_bytes().endswith(b"        return response\n"))
            path.write_bytes(method + b"\n" + method)
            with self.assertRaises(ValueError):
                trial.mutate(self.folder, scenario)

    def test_failed_request_cannot_count_as_a_hidden_write_discrepancy(self):
        raw = {"R1": 204, "R2": 204, "T": 204}
        diff = {"step": "archive", "at": "commit", "location": "/bookmarks/0/4"}
        report = {
            "verdict": "regression",
            "checks": [{"rule": "archive.status", "raw": raw}],
            "first_difference": diff,
        }
        trial.verify_outcome(report, "lost", 1, replay=True)
        with self.assertRaises(RuntimeError):
            trial.verify_outcome(report, "owner", 1, replay=True)
        raw["T"] = 500
        with self.assertRaises(RuntimeError):
            trial.verify_outcome(report, "lost", 1, replay=True)

    def test_projected_seed_has_no_credentials_and_cannot_replace_data(self):
        path = self.folder / "fixture.sqlite"
        trial.write_seed(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(
                db.execute("SELECT * FROM bookmarks").fetchall(), [tuple(trial.PROTECTED)]
            )
            self.assertEqual(db.execute("SELECT * FROM edges").fetchall(), [(2, 1, 1, "history")])
            self.assertEqual(
                db.execute("SELECT count(*) FROM sqlite_schema WHERE type='table'").fetchone(), (2,)
            )
        with self.assertRaises(FileExistsError):
            trial.write_seed(path)

    def test_dependency_gate_rejects_changed_yanked_and_untrusted_wheels(self):
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            images.packages(b"unexpected")
        url = "https://files.pythonhosted.org/packages/example-1-py3-none-any.whl"
        body = b"synthetic"
        sha = hashlib.sha256(body).hexdigest()
        item = {
            "name": "example",
            "version": "1",
            "wheels": [{"url": url, "hash": "sha256:" + sha}],
        }

        def prepare(vulnerable=False, yanked=False, data=body):
            info = {
                "info": {"version": "1"},
                "vulnerabilities": [{}] if vulnerable else [],
                "urls": [{"url": url, "digests": {"sha256": sha}, "yanked": yanked}],
            }
            with patch.object(images, "fetch", side_effect=[json.dumps(info), data]):
                return images.wheel(self.folder, item, False)

        for kwargs in ({"yanked": True}, {"vulnerable": True}, {"data": b"drift"}):
            with self.assertRaises(ValueError):
                prepare(**kwargs)
        self.assertFalse(list(self.folder.iterdir()))
        self.assertIn(sha, prepare())
