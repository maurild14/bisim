"""V14: pinned URLs, bounded expansion, explicit omissions and the multi-component inventory."""

import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

from bisim import auto_inventory
from bisim import repo_intake as intake

BASE = "https://github.com/example/tool"
LFS = b"version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 9\n"


def blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


class FakeGitHub:
    """Offline stand-in for the metadata and archive downloads. Branches can move."""

    def __init__(self, files, extra=(), prefix=None):
        self.set(files, extra, prefix)
        self.branches = {}
        self.calls = []

    def set(self, files, extra=(), prefix=None):
        self.files, self.extra = files, list(extra)
        self.prefix = prefix

    def __call__(self, url, limit):
        self.calls.append(url)
        if "/commits/" in url:
            ref = url.rsplit("/", 1)[1]
            return json.dumps({"sha": self.branches.get(ref, ref)}).encode()
        if "/git/trees/" in url:
            tree = [
                {"path": p, "sha": blob(d), "mode": "100644", "size": len(d)}
                for p, d in self.files.items()
            ]
            return json.dumps({"truncated": False, "tree": tree + self.extra}).encode()
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            for path, data in self.files.items():
                archive.writestr(
                    (self.prefix or "tool-" + url.rsplit("/", 1)[1]) + "/" + path, data
                )
        return out.getvalue()


class V14Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.n = 0

    def dest(self):
        self.n += 1
        return self.root / f"snap{self.n}"

    def snap(self, fake, url=BASE, **kw):
        with patch.object(intake, "_get", fake):
            return intake.snapshot(url, self.dest(), fetch=True, **kw)

    def local(self, files, **kw):
        src = self.root / f"src{self.n}"
        for name, body in files.items():
            file = src / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(body if isinstance(body, bytes) else body.encode())
        self.n += 1
        dest = self.root / f"out{self.n}"
        return dest, intake.snapshot(src, dest, **kw)

    def report(self, dest, record):
        return auto_inventory.inventory({"source": dest}, {"source": record})

    def test_root_commit_and_subtree_pin_to_one_sha(self):
        sha = "b" * 40
        files = {"api/app.py": b"x = 1", "web/index.js": b"y", "README.md": b"hi"}
        fake = FakeGitHub(files)
        fake.branches["main"] = sha
        root = self.snap(fake, ref="main")
        commit = self.snap(fake, BASE + "/commit/" + sha)
        subtree = self.snap(fake, BASE + "/tree/main/api")
        self.assertEqual(root["revision"], sha)
        self.assertEqual(commit["revision"], sha)
        self.assertEqual(subtree["revision"], sha)
        self.assertEqual(root["pin"], commit["pin"])
        self.assertEqual([f["path"] for f in subtree["files"]], ["app.py"])
        self.assertNotEqual(subtree["digest"], root["digest"])
        self.assertTrue(all(len(x["digest"]) == 64 for x in (root, commit, subtree)))

    def test_moving_branch_keeps_first_pin(self):
        fake = FakeGitHub({"a.py": b"one"})
        fake.branches["main"] = "1" * 40
        first = self.snap(fake, ref="main")
        fake.set({"a.py": b"two"})
        fake.branches["main"] = "2" * 40
        second = self.snap(fake, ref="main")
        self.assertEqual(first["revision"], "1" * 40)
        self.assertEqual(second["revision"], "2" * 40)
        self.assertNotEqual(first["pin"], second["pin"])
        self.assertEqual((self.root / "snap1/a.py").read_bytes(), b"one")

    def test_archive_of_another_commit_is_refused(self):
        fake = FakeGitHub({"a.py": b"one"}, prefix="tool-" + "9" * 40)
        fake.branches["main"] = "1" * 40
        with self.assertRaises(ValueError) as caught:
            self.snap(fake, ref="main")
        self.assertEqual(str(caught.exception), "pin_mismatch")
        self.assertFalse((self.root / "snap1").exists())

    def test_redirects_are_https_to_github_hosts_and_bounded(self):
        handler = intake._Redirect()
        request = urllib.request.Request("https://api.github.com/x")
        for target in (
            "http://codeload.github.com/a",
            "https://evil.example/a",
            "https://codeload.github.com.evil.example/a",
            "https://codeload.github.com:8443/a",
            "https://user@codeload.github.com/a",
        ):
            with self.subTest(target=target), self.assertRaises(ValueError):
                handler.redirect_request(request, None, 302, "", {}, target)
        ok = handler.redirect_request(request, None, 302, "", {}, "https://codeload.github.com/a")
        self.assertEqual(ok.full_url, "https://codeload.github.com/a")
        self.assertLessEqual(handler.max_redirections, 3)

    def test_path_traversal_and_collisions_are_refused(self):
        for name in ("../escape", "a/../b", "/abs", "a\\b", "a/./b"):
            fake = FakeGitHub({"ok": b"1"})
            fake.branches["main"] = "1" * 40
            original = fake.__call__

            def evil(url, limit, name=name, original=original, fake=fake):
                if "codeload" not in url:
                    return original(url, limit)
                out = io.BytesIO()
                with zipfile.ZipFile(out, "w") as archive:
                    archive.writestr("tool-" + "1" * 40 + "/" + name, b"1")
                return out.getvalue()

            with self.subTest(name=name), self.assertRaises(ValueError):
                self.snap(evil, ref="main")
        fake = FakeGitHub({"A.py": b"1", "a.py": b"2"})
        with self.assertRaises(ValueError):
            self.snap(fake, ref="1" * 40)

    def test_lfs_pointers_and_submodules_are_omissions(self):
        fake = FakeGitHub(
            {"model.bin": LFS, "app.py": b"pass", ".gitmodules": b"[submodule]"},
            extra=[{"path": "vendor/lib", "sha": "c" * 40, "mode": "160000"}],
        )
        record = self.snap(fake, ref="1" * 40)
        reasons = {(o["path"], o["reason"]) for o in record["omitted"]}
        self.assertIn(("model.bin", "lfs"), reasons)
        self.assertIn(("vendor/lib", "submodule"), reasons)
        self.assertIn((".gitmodules", "submodule"), reasons)
        self.assertTrue({"lfs", "submodule"} <= set(record["gaps"]))
        self.assertFalse(any("vendor/lib" in u for u in fake.calls if "codeload" in u))
        self.assertEqual(
            self.report(self.root / "snap1", record)["omissions"]["lfs"],
            1,
        )

    def test_each_pilot_limit_trips_separately_and_is_reported(self):
        files = {f"f{i}.py": b"123456" for i in range(5)}
        cases = {
            "pilot_files": (2, "truncated_files"),
            "pilot_bytes": (13, "truncated_bytes"),
            "seconds": (-1, "truncated_time"),
        }
        for limit, (value, reason) in cases.items():
            with self.subTest(limit=limit), patch.dict(intake.LIMITS, {limit: value}):
                dest, record = self.local(files)
                self.assertIn(reason, record["gaps"])
                others = {"truncated_files", "truncated_bytes", "truncated_time"} - {reason}
                self.assertFalse(others & set(record["gaps"]))
                kept = {f["path"] for f in record["files"]}
                skipped = {o["path"] for o in record["omitted"] if o["reason"] == reason}
                self.assertEqual(kept | skipped, set(files))
                self.assertFalse(kept & skipped)
                self.assertTrue(skipped)
                for name in skipped:
                    self.assertFalse((dest / name).exists())
        _, whole = self.local(files)
        self.assertFalse([g for g in whole["gaps"] if g.startswith("truncated")])

    def test_service_limit_and_monorepo_inventory(self):
        compose = "services:\n" + "".join(f"  s{i}:\n    image: x\n" for i in range(6))
        dest, record = self.local(
            {
                "api/package.json": json.dumps(
                    {"name": "api", "dependencies": {"shared": "1"}, "main": "server.js"}
                ),
                "api/package-lock.json": "{}",
                "api/server.js": "const s = require('shared');\napp.get('/ping', f)",
                "api/tests/ping.test.js": "test('ping', () => {})",
                "shared/package.json": json.dumps({"name": "shared"}),
                "svc/pyproject.toml": '[project]\nname="svc"',
                "svc/main.py": "import shared\nimport flask",
                "svc/migrations/001.sql": "create table t (id int);",
                "docker-compose.yml": compose,
            }
        )
        report = self.report(dest, record)
        ids = {n["id"] for n in report["graph"]}
        self.assertGreaterEqual(len(ids), 3)
        self.assertEqual(len(report["services"]), 4)
        self.assertIn("truncated_services", report["gaps"])
        api = next(n for n in report["graph"] if n["surfaces"]["locks"])
        self.assertEqual(api["surfaces"]["tests"], 1)
        self.assertEqual(api["basis"], "evidence")
        self.assertIn("shared", api["imports"])
        via = {(e["via"], e["basis"]) for e in report["edges"]}
        self.assertIn(("manifest", "evidence"), via)
        self.assertTrue(all(e["basis"] in ("evidence", "inference") for e in report["edges"]))
        self.assertTrue(all(o["basis"] in ("evidence", "inference") for o in report["operations"]))
        self.assertGreater(report["runnable"], 0)
        _, small = self.local({"docker-compose.yml": "services:\n  a:\n    image: x\n"})
        self.assertNotIn(
            "truncated_services", self.report(self.root / f"out{self.n}", small)["gaps"]
        )

    def test_docs_only_repository_has_explicit_gap(self):
        dest, record = self.local({"README.md": "# Docs", "docs/guide.md": "text"})
        report = self.report(dest, record)
        self.assertEqual(report["runnable"], 0)
        self.assertEqual(report["services"], [])
        self.assertIn("no_runnable_components", report["gaps"])
        self.assertFalse(any(n["entry"] for n in report["graph"]))

    def test_passive_inspection_never_executes_or_installs(self):
        def forbidden(*args, **kwargs):
            raise AssertionError("input code or tool executed")

        files = {
            "setup.py": b"raise SystemExit('executed')",
            "package.json": b'{"scripts":{"postinstall":"never"}}',
            "app.py": b"import os\nos.system('never')",
        }
        fake = FakeGitHub(files)
        fake.branches["main"] = "1" * 40
        with (
            patch("subprocess.run", forbidden),
            patch("subprocess.Popen", forbidden),
            patch("subprocess.check_output", forbidden),
            patch("os.system", forbidden),
            patch("socket.socket", side_effect=AssertionError),
        ):
            record = self.snap(fake, ref="main")
            report = self.report(self.root / "snap1", record)
            dest, local = self.local(files)
            self.report(dest, local)
        self.assertEqual(report["source_pin"], record["pin"])
        self.assertTrue(os.path.isfile(self.root / "snap1/setup.py"))
        self.assertTrue(subprocess.run is not forbidden)


if __name__ == "__main__":
    unittest.main()
