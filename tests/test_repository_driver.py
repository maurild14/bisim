"""The standalone worker must refuse unqualified hosts before reading a checkout."""

import hashlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim.repo_intake import tree_digest
from scripts import repository_driver as driver


class WorkerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve()
        (self.path / "app").write_text("synthetic")
        self.profile = {
            "root": ".",
            "image": "sha256:" + "b" * 64,
            "locks": {},
            "invoke": ["tool"],
            "readers": [],
            "env": {},
            "seed": [],
            "build": [],
            "start": [],
            "ready": "",
        }
        self.msg = {
            "protocol": "driver/v1",
            "job": "d" * 32,
            "generation": "c" * 32,
            "side": "R1",
            "resource": tree_digest(self.path),
            "release": hashlib.sha256(Path(driver.__file__).read_bytes()).hexdigest(),
            "deadline_ms": int(time.time() * 1000) + 30000,
            "limit": 1048576,
            "action": "describe",
            "request_id": "e" * 32,
            "input_ref": "a" * 32,
            "input": {"profile": self.profile, "path": str(self.path), "channels": ["cli"]},
        }
        env = patch.dict(
            os.environ, BISIM_OBSERVER_IMAGE="sha256:" + "a" * 64, BISIM_REPO_ISOLATION="runsc"
        )
        env.start()
        self.addCleanup(env.stop)

    def test_plain_docker_refused_before_provision(self):
        with patch.object(
            driver,
            "_command",
            side_effect=[
                (0, b"unix:///var/run/docker.sock", b""),
                (0, b'{"OSType":"linux","Runtimes":{"runc":{}}}', b""),
            ],
        ) as cmd:
            reply = driver.Worker().respond(self.msg)
            self.assertEqual(reply["status"], "gap")
            self.assertIn("runsc_required", reply["gaps"])
            self.assertEqual(cmd.call_count, 2)

    def test_valid_sequence_and_changed_replay(self):
        worker = driver.Worker()
        with patch.object(worker, "execute", return_value={}) as execute:
            original = worker.respond(self.msg)
            self.assertEqual(original["status"], "ok")
            self.assertEqual(worker.respond(self.msg), original)
            execute.assert_called_once()
            reply = worker.respond(dict(self.msg, side="T"))
            self.assertEqual(reply["status"], "gap")
            self.assertNotIn("synthetic", json.dumps(reply))
            self.assertNotIn(str(self.path), json.dumps(reply))

    def test_cannot_skip_lifecycle_or_reuse_job(self):
        for changes in (
            {"job": "../bad"},
            {"deadline_ms": 0},
            {"action": "invoke"},
            {"release": "b" * 64},
            {"limit": 2**30},
        ):
            with patch.object(driver, "_command") as cmd:
                self.assertEqual(
                    driver.Worker().respond(dict(self.msg, **changes))["status"], "gap"
                )
                cmd.assert_not_called()

    def test_transport_and_lease_cleanup(self):
        commands = []

        def docker(argv, timeout, data=b""):
            commands.append(argv)
            if "context" in argv:
                return 0, b"unix:///var/run/docker.sock", b""
            if "info" in argv:
                return 0, b'{"OSType":"linux","Runtimes":{"runsc":{}}}', b""
            if "image" in argv:
                return 0, driver.pack({"Id": argv[5], "Os": "linux", "Config": {}}), b""
            if "run" in argv:
                self.assertIn("--runtime=runsc", argv)
                self.assertIn("--read-only", argv)
                self.assertIn("--pull=never", argv)
                self.assertNotIn(str(self.path), str(argv))
                if "probe" in argv:
                    return 0, b'{"ready":true}', b""
                if "artifact" in argv:
                    return 0, driver.pack({"artifact": "9" * 64}), b""
                if "stage" in argv:
                    self.assertIn(b"synthetic", data)
                if "tool" in argv:
                    return 1, b"private", b"error"
                return 0, b"{}", b""
            return 0, b"", b""

        worker = driver.Worker()
        with patch.object(driver, "_command", side_effect=docker):
            for i, action in enumerate(driver.ORDER):
                inputs = {}
                if action in ("describe", "provision"):
                    inputs = self.msg["input"]
                if action == "invoke":
                    inputs = {
                        "channel": "cli",
                        "argv": ["--input"],
                        "stdin": "x",
                        "files": {},
                        "outputs": [],
                    }
                result = worker.respond(
                    dict(self.msg, action=action, request_id=f"{i:032x}", input=inputs)
                )
                self.assertEqual(result["status"], "ok", (action, result["gaps"]))
                if action == "invoke":
                    self.assertEqual(result["observed_refs"]["exit"], 1)
                elif action == "build":
                    self.assertEqual(result["receipt"], "9" * 64)
        self.assertFalse(worker.used)
        self.assertTrue(any("ls" in argv and "volume" in argv for argv in commands))

    def test_handoff_rechecks_tree_and_locks(self):
        self.assertIn(b"synthetic", driver._stage(self.path, self.msg["resource"], {}))
        with self.assertRaisesRegex(driver.Gap, "lock_drift"):
            driver._stage(self.path, self.msg["resource"], {"app": "3" * 64})
        (self.path / "app").write_text("changed")
        with self.assertRaisesRegex(driver.Gap, "stale_tree"):
            driver._stage(self.path, self.msg["resource"], {})

    def test_reader_helper_committed_rows_and_missing_table(self):
        # Exercise trusted observer code alone against a new synthetic local database.
        import sqlite3
        import subprocess
        import sys
        from contextlib import closing

        with closing(sqlite3.connect(self.path / "sample.db")) as db:
            db.executescript("CREATE TABLE items(n INT); INSERT INTO items VALUES (2),(1),(2);")
            db.execute("INSERT INTO items VALUES (4)")
            spec = {
                "id": "result",
                "file": "sample.db",
                "table": "items",
                "columns": ["n"],
                "order": ["n"],
            }

            def read(table):
                return subprocess.run(
                    [sys.executable, "-I", "-c", driver._HELPER, "sqlite"],
                    check=False,
                    cwd=self.path,
                    capture_output=True,
                    input=driver.pack([dict(spec, table=table)]),
                    timeout=5,
                )

            self.assertEqual(driver.parse(read("items").stdout), {"result": [[1], [2], [2]]})
            self.assertNotEqual(read("absent").returncode, 0)

            db.rollback()
            db.executescript("""CREATE TABLE pairs(owner TEXT,n INT,ready INT);
                INSERT INTO pairs VALUES ('first',2,1),('second',2,0);""")
            spec.update(
                columns=["owner", "n", "ready"],
                order=["owner", "n"],
                identity=["owner", "n"],
                booleans=["ready"],
            )
            rows = driver.parse(read("pairs").stdout)["result"]
            self.assertIs(rows[0][2], True)
            self.assertIs(rows[1][2], False)
            db.executescript("INSERT INTO pairs VALUES ('first',2,1);")
            self.assertNotEqual(read("pairs").returncode, 0)
            db.executescript("DELETE FROM pairs; INSERT INTO pairs VALUES ('first',2,3);")
            self.assertNotEqual(read("pairs").returncode, 0)
            db.executescript("""
                CREATE TABLE parents(id INTEGER PRIMARY KEY,owner INTEGER, name TEXT);
                INSERT INTO parents VALUES(1,2,'protected'),(2,1,'active');
                CREATE TABLE links(parent_id INTEGER, item_id INTEGER);
                INSERT INTO links VALUES(1,1),(2,2);
            """)
            spec.update(
                columns=["owner", "item_id", "parent_id", "label"],
                order=["owner", "parent_id"],
                identity=["owner", "parent_id"],
                booleans=[],
                lookup={
                    "table": "parents",
                    "local": "parent_id",
                    "remote": "id",
                    "columns": {"owner": "owner", "label": "name"},
                },
            )
            self.assertEqual(
                driver.parse(read("links").stdout)["result"],
                [[1, 2, 2, "active"], [2, 1, 1, "protected"]],
            )
            spec["lookup"]["remote"] = "name"
            self.assertNotEqual(read("links").returncode, 0)
