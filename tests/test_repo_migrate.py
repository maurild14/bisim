"""A scoped artifact author cannot decide its own result."""

import json
import os
from unittest.mock import patch

import test_repo_compare as compare

from bisim import repo_driver


class MigrationTests(compare.Base):
    def test_draft_tasks_are_not_authority(self):
        (self.source / "cli.js").write_text("console.log(process.argv)")
        (self.source / "package.json").write_text('{"bin":"cli.js"}')
        key = self.cli("open", "--mode", "migrate", "--language", "go", "--source", self.source)[
            "id"
        ]
        preview = self.cli("plan", key)
        draft = preview["draft_scope"]
        self.assertTrue(draft["tasks"])
        self.assertTrue(any(path.endswith("go.mod") for path in draft["tasks"][0]["files"]))
        self.assertNotIn("digest", preview)
        self.cli("run", key, "--confirm", code=3)
        doc = compare.scope()
        doc.update(components={"component-1": "retire"}, inventory_reviewed=True)
        path = self.root / "scope"
        path.write_text(json.dumps(doc))
        self.cli("plan", key, "--import", path, code=3)
        doc["retirement_reasons"] = {"component-1": "Obsolete demo reviewed for removal"}
        path.write_text(json.dumps(doc))
        self.cli("plan", key, "--import", path)

    def test_blank_and_partial_delivery(self):
        with patch.object(repo_driver, "observe", compare.observe):
            for partial in (False, True):
                other = self.target / "unrelated.txt"
                other.write_text("untouched")
                args = ["--target", self.target] if partial else []
                key = self.cli(
                    "open",
                    "--mode",
                    "migrate",
                    "--language",
                    "python",
                    "--source",
                    self.source,
                    *args,
                )["id"]
                doc = compare.scope()
                doc["tasks"] = [
                    {"id": "package", "files": ["tool.py", "README.md"], "operations": ["read"]}
                ]
                compare.CompareTests.install(self, key, doc)
                task = self.cli("run", key, "--confirm")["task"]
                self.assertEqual(task["id"], self.cli("run", key, "--confirm")["task"]["id"])
                proposal = {
                    "schema": "proposal/v1",
                    "base": task["base"],
                    "changes": [
                        {"path": path, "action": "create", "preimage": None, "content": "test"}
                        for path in doc["tasks"][0]["files"]
                    ],
                }
                with patch.dict(os.environ, BISIM_REPO_TASK=task["id"]):
                    author = self.cli("task", "read")
                    self.assertNotIn("challenge", json.dumps(author))
                    change = proposal["changes"][0]
                    change["path"] = "../outside"
                    self.cli("task", "submit", code=3, stdin=json.dumps(proposal))
                    change["path"] = "tool.py"
                    self.cli("task", "submit", stdin=json.dumps(proposal))
                run = self.cli("resume", key, "--confirm")
                self.cli("accept", run["id"], "--digest", "bad", "--confirm", code=3)
                self.cli("accept", run["id"], "--digest", run["digest"], "--confirm")
                out = self.root / key
                delivery = self.cli("export", run["id"], "--out", out)
                self.cli("export", run["id"], "--out", out, code=3)
                self.assertTrue((out / "tool.py").exists())
                self.assertFalse((self.target / "tool.py").exists())
                if partial:
                    self.assertEqual((out / "unrelated.txt").read_text(), "untouched")
                self.cli("verify", delivery["id"], "--confirm")
                (out / "tool.py").write_text("edited")
                self.cli("verify", delivery["id"], "--confirm", code=3)
                self.assertNotIn("accepted", self.cli("status", key))
                self.cli("accept", run["id"], "--digest", run["digest"], "--confirm", code=3)
                # Recheck the already submitted bytes without reopening the author task.
                fresh = self.cli("run", key, "--confirm")
                self.assertNotEqual(run["id"], fresh["id"])
                self.assertEqual(fresh["verdict"], "pass")
                self.cli("accept", fresh["id"], "--digest", fresh["digest"], "--confirm")
