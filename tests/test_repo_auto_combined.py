"""Run real HTTP applications on SQLite and PostgreSQL with generated profiles and cases."""

import hashlib
import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import test_repo

from bisim import repo_mapping, repo_transfer
from scripts.workbench import image_id

SEED = """
CREATE TABLE entries(owner INTEGER, item INTEGER, value INTEGER, PRIMARY KEY(owner,item));
INSERT INTO entries VALUES (1,1,12),(1,2,14),(1,3,16),(2,2,18);
"""
SOURCE = f"""
import sqlite3
db = sqlite3.connect('tasks.db')
db.executescript({SEED!r})
def remove(item):
    with db:
        db.execute("DELETE FROM entries WHERE owner=1 AND item=?", (item,))
"""
TARGET = """
import os, psycopg
def remove(item):
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        db.execute("DELETE FROM entries WHERE owner=1 AND item=%s", (item,))
"""
SERVER = """
from http.server import HTTPServer, BaseHTTPRequestHandler
import sys
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
    def do_DELETE(self):
        remove(int(self.path.rsplit('/',1)[1]))
        self.send_response(204)
        self.end_headers()
HTTPServer(('127.0.0.1', int(sys.argv[1])), Handler).serve_forever()
"""


@unittest.skipUnless(os.getenv("BISIM_COMBINED_E2E") == "1", "requires reviewed Docker images")
class AutoCombined(test_repo.Workspace):
    def setUp(self):
        super().setUp()
        driver = Path(__file__).resolve().parents[1] / "scripts" / "repository_driver.py"
        source_image = image_id("python:3.12-slim")
        env = patch.dict(
            os.environ,
            BISIM_REPO_DRIVER=str(driver),
            BISIM_REPO_RELEASE=hashlib.sha256(driver.read_bytes()).hexdigest(),
            BISIM_SOURCE_IMAGE=source_image,
            BISIM_TARGET_IMAGE=image_id("bisim-psycopg:trial"),
            BISIM_OBSERVER_IMAGE=source_image,
        )
        env.start()
        self.addCleanup(env.stop)
        self.db = self.root / "frozen.db"
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(SEED)
        plan = repo_mapping.suggest(self.db, "postgres")
        (self.target / "schema.sql").write_text(repo_transfer.application_schema(plan))
        (self.source / "main.py").write_text(SOURCE + SERVER)

    def compare(self, target, code):
        (self.target / "main.py").write_text(target + SERVER)
        key = self.cli(
            "open",
            "--mode",
            "compare",
            "--data",
            "move",
            "--store",
            "postgres",
            "--source",
            self.source,
            "--target",
            self.target,
        )["id"]
        transfer = ("transfer", key, "--source", self.db)
        preview = self.cli(*transfer)
        moved = self.cli(*transfer, "--digest", preview["digest"], "--confirm")
        self.assertEqual(moved["transfer"]["recovery"]["lost"], 0)
        self.assertFalse(moved["recovery_available"])
        draft = self.cli("auto", key)
        self.assertTrue(draft["automation"]["learn"])
        baseline = self.cli("capture", key, "--confirm")
        self.assertTrue(baseline["automation"]["source_derived"])
        self.cli("approve", key, "--confirm", "--digest", baseline["digest"])
        result = self.cli("run", key, "--confirm", code=code)
        self.assertFalse(result["project_verified"])
        self.assertEqual(len([c for c in result["checks"] if c["rule"] == "change_history"]), 6)
        return key, result

    def test_combined_delete(self):
        key, result = self.compare(TARGET, 0)
        self.assertEqual(result["verdict"], "pass")
        self.assertTrue(result["coverage"]["complete"])
        kit = ("recovery", key, "--out", self.root / "kit", "--confirm")
        self.cli(*kit, code=3)
        self.cli("accept", result["id"], "--digest", result["digest"], "--confirm")
        self.assertEqual(self.cli(*kit)["recovery"]["lost"], 0)

    def test_combined_wrong_owner_same_http(self):
        key, result = self.compare(TARGET.replace("owner=1", "owner=2"), 1)
        self.assertEqual(result["first_difference"]["at"], "commit")
        self.assertTrue(all(c["matched"] for c in result["checks"] if c["at"] == "response"))
        self.assertFalse(self.cli("status", key)["recovery_available"])

    def test_blank_migration_and_rechecked_delivery(self):
        key = self.cli(
            "open",
            "--mode",
            "migrate",
            "--source",
            self.source,
            "--data",
            "move",
            "--store",
            "postgres",
            "--language",
            "python",
        )["id"]
        transfer = ("transfer", key, "--source", self.db)
        preview = self.cli(*transfer)
        self.cli(*transfer, "--digest", preview["digest"], "--confirm")
        self.cli("auto", key)
        baseline = self.cli("capture", key, "--confirm")
        review = self.cli("approve", key, "--digest", baseline["digest"], "--confirm", "--run")
        with patch.dict(os.environ, BISIM_REPO_TASK=review["task"]["id"]):
            context = self.cli("task", "read")["context"]
            examples = json.loads(context.split(" Synthetic examples ")[1])
            self.assertEqual([ex["status"] for ex in examples], [204, 204])
            self.assertEqual(examples[1]["effects"][0]["key"], {"owner": 1, "item": 2})
            self.assertNotIn("/entries/3", context)
            files = {
                "main.py": TARGET + SERVER.replace("sys.argv[1]", 'os.environ["PORT"]'),
                "schema.sql": (self.target / "schema.sql").read_text(),
                "README.md": "Apply schema.sql. Set DATABASE_URL and PORT. Run python main.py.",
                "pyproject.toml": (
                    '[project]\nname="entries"\nversion="0.1"\n'
                    'dependencies=["psycopg[binary]==3.3.10"]\n'
                ),
                "tests/test_main.py": (
                    "import http.client, os\n"
                    'conn = http.client.HTTPConnection("127.0.0.1", int(os.environ["PORT"]))\n'
                    'conn.request("GET", "/")\n'
                    "assert conn.getresponse().status == 200\n"
                ),
            }
            proposal = {
                "schema": "proposal/v1",
                "base": None,
                "changes": [
                    {"path": name, "action": "create", "preimage": None, "content": content}
                    for name, content in files.items()
                ],
            }
            self.cli("task", "submit", stdin=json.dumps(proposal))
        decision = self.cli("resume", key, "--confirm")
        delivered = self.cli(
            "accept",
            decision["id"],
            "--digest",
            decision["digest"],
            "--confirm",
            "--deliver",
            self.root / "delivered",
        )
        self.assertTrue(delivered["delivery"])
        self.assertEqual(delivered["verdict"], "pass")
        self.assertEqual(len(delivered["checks"]), 21)
        self.cli("ci", delivered["id"], "--project", code=2)
        kit = self.cli("recovery", key, "--out", self.root / "kit", "--confirm")
        self.assertEqual(kit["recovery"]["lost"], 0)
