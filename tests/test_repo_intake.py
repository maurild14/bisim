"""Public passive repository broker tests. No project command is executed."""

import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from bisim import repo_intake as intake


class IntakeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.src = self.root / "source"
        self.src.mkdir()
        self.dest = self.root / "copy"

    def write(self, path, body):
        file = self.src / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(body.encode())

    def test_g02_local_untracked_edits_and_digest(self):
        def git(*args):
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
            return subprocess.check_output(["git", *args], cwd=self.src, env=env).decode().strip()

        self.write("logic.py", "pass")
        git("init", "-q")
        git("add", ".")
        git(
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "fixture",
        )
        pin = git("rev-parse", "HEAD")
        self.write("logic.py", "raise SystemExit")
        self.write("note", "not in git")
        self.write(".git/config", "invalid configuration")
        self.write(".env", "private-marker")
        with patch("subprocess.Popen", side_effect=AssertionError):
            local = intake.snapshot(self.src, self.dest)
        self.assertEqual(local["untracked"], ["note"])
        self.assertNotIn("private-marker", json.dumps(local))
        self.assertFalse((self.dest / ".env").exists())
        self.assertEqual((self.dest / "logic.py").read_bytes(), b"raise SystemExit")
        committed = intake.snapshot(self.src, self.root / "pin", ref=pin)
        self.assertEqual(committed["revision"], pin)
        self.assertEqual((self.root / "pin/logic.py").read_bytes(), b"pass")
        self.assertEqual(local["digest"], intake.tree_digest(self.dest))
        (self.dest / "logic.py").write_bytes(b"pass")
        self.assertNotEqual(local["digest"], intake.tree_digest(self.dest))
        self.assertEqual((self.src / "logic.py").read_bytes(), b"raise SystemExit")

    def test_g02_url_preview_and_denials(self):
        with patch("socket.socket", side_effect=AssertionError):
            result = intake.snapshot("https://github.com/example/tool.git", self.dest)
            self.assertEqual(result["gaps"], ["fetch_required"])
            for url in (
                "http://github.com/a/b",
                "https://github.com:443/a/b",
                "https://example@github.com/a/b",
                "https://github.com/a/b?token=s",
                "https://github.com/a/..",
                "https://github.com/a/b/extra",
            ):
                with self.assertRaises(ValueError):
                    intake.snapshot(url, self.dest, fetch=True)
        self.assertFalse(self.dest.exists())

    def test_github_permalink_preview_keeps_ref_and_component_consistent(self):
        url = "https://github.com/example/tool"
        pin = "1" * 40
        with patch("socket.socket", side_effect=AssertionError):
            result = intake.snapshot(url + "/tree/main/src/my%20app/", self.dest)
            self.assertEqual(result["project"], "example/tool")
            self.assertEqual(result["ref"], "main")
            self.assertEqual(result["component"], "src/my app")
            self.assertEqual(intake.snapshot(url + "/commit/" + pin, self.dest)["ref"], pin)
            explicit = intake.snapshot(url + "/tree/new/feature/api", self.dest, ref="new/feature")
            encoded = intake.snapshot(url + "/tree/new%2Ffeature/api", self.dest)
            self.assertEqual(encoded, explicit)
            self.assertEqual(explicit["component"], "api")
            for suffix, args in (
                ("/commit/main", {}),
                ("/commit/" + pin, {"ref": "other"}),
                ("/tree/main/api", {"component": "different"}),
                ("/tree/main/%2e%2e/sibling", {}),
                ("/tree/main?token=secret", {}),
                ("/tree/main/api", {"ref": "other"}),
            ):
                with self.assertRaises(ValueError):
                    intake.snapshot(url + suffix, self.dest, fetch=True, **args)

    def test_g02_github_tree_identity_and_archive_integrity(self):
        base = "https://github.com/example/tool"
        pin = "1" * 40
        blob = hashlib.sha1(b"blob 3\0abc", usedforsecurity=False).hexdigest()

        def requests(path="logic", content=b"abc"):
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, "w") as out:
                out.writestr("tool-" + pin + "/" + path, content)
            return [
                json.dumps({"sha": pin}).encode(),
                json.dumps(
                    {
                        "truncated": False,
                        "tree": [
                            {"path": "logic", "sha": blob, "mode": "100644", "size": 3},
                            {"path": "nested", "sha": pin, "mode": "160000"},
                        ],
                    }
                ).encode(),
                archive.getvalue(),
            ]

        with patch.object(intake, "_get", side_effect=requests()):
            result = intake.snapshot(base, self.dest, ref="release", fetch=True)
        commit, listing, archive = requests()
        truncated = json.dumps({"truncated": True, "tree": []}).encode()
        with patch.object(intake, "_get", side_effect=[commit, truncated, listing, archive]):
            retried = intake.snapshot(base, self.root / "retried", ref=pin, fetch=True)
        self.assertEqual(result["pin"], retried["pin"])
        self.assertEqual(result["revision"], pin)
        self.assertIn("submodule", result["gaps"])
        self.assertEqual((self.dest / "logic").read_bytes(), b"abc")
        for args in [("logic", b"bad"), ("../escape",), ("wrong",)]:
            with patch.object(intake, "_get", side_effect=requests(*args)):
                with self.assertRaises(ValueError):
                    intake.snapshot(base, self.root / "bad", fetch=True)
                self.assertFalse((self.root / "bad").exists())

    def test_g02_unsafe_names_special_files_and_collisions(self):
        for name in (
            "",
            "/tmp",
            ".",
            "..",
            "a/.git/config",
            "a/b.",
            "C:/abc",
            "abc:stream",
            "aux.txt",
            "x\\y",
            "file\n",
            "x//file",
            "x/../file",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                intake.safe_path(name)
        with self.assertRaises(ValueError):
            intake.snapshot(self.src, self.src / "bad")

    def test_g02_hardlink(self):
        self.write("x", "source")
        try:
            os.link(self.src / "x", self.src / "alias")
        except PermissionError:
            self.skipTest("Hard links require permission")
        with self.assertRaises(ValueError):
            intake.snapshot(self.src, self.dest)
        self.assertFalse(self.dest.exists())

    @unittest.skipUnless(os.name == "posix", "POSIX filesystem")
    def test_g02_posix_files(self):
        self.write("task", "source")
        task = self.src / "task"
        digest = intake.tree_digest(self.src)
        task.chmod(0o755)
        self.assertNotEqual(digest, intake.tree_digest(self.src))
        (self.src / "Task").touch()
        with self.assertRaises(ValueError):
            intake.snapshot(self.src, self.dest)
        (self.src / "Task").unlink()
        (self.src / "link").symlink_to(task)
        with self.assertRaises(ValueError):
            intake.snapshot(self.src, self.dest)

    def test_g03_components_are_separate_and_large_files_remain_pinned(self):
        self.write("pyproject.toml", '[project]\nname="synthetic"')
        self.write("package.json", '{"scripts":{"start":"never-run"}}')
        self.write("requirements.txt", "A" * 78429)
        self.write("Makefile", "")
        self.write("other/configure.ac", "")
        self.write("service/go.mod", "module synthetic")
        self.write("service/cmd/a/main.go", "package main")
        self.write("service/cmd/b/main.go", "package main")
        self.write("service/migrations/01.sql", "")
        self.write("ui/pnpm-lock.yaml", "")
        self.write("NOTICE", "")
        self.write("helper", "version https://git-lfs.github.com/spec/v1\n")
        with patch("subprocess.Popen", side_effect=AssertionError):
            report = intake.snapshot(self.src, self.dest)
        self.assertTrue(
            {"python", "javascript", "c", "go"} <= {c["kind"] for c in report["components"]}
        )
        self.assertTrue(
            {"migration", "lock", "notice", "entrypoint"} <= {f["role"] for f in report["files"]}
        )
        self.assertTrue({"parse_limit", "lfs"} <= set(report["gaps"]))
        self.assertEqual((self.dest / "requirements.txt").stat().st_size, 78429)
        self.assertEqual(report["notices"], ["NOTICE"])
        self.assertEqual(
            len(
                {
                    c["entrypoint"]
                    for c in report["components"]
                    if c["kind"] == "go" and c["entrypoint"]
                }
            ),
            2,
        )
        page = intake.page(report, limit=1)
        self.assertTrue(page["cursor"])
        self.assertNotEqual(intake.page(report, page["cursor"], limit=1)["files"], page["files"])
        selected = intake.snapshot(self.src, self.root / "selected", component="service")
        self.assertFalse((self.root / "selected/Makefile").exists())
        with self.assertRaises(ValueError):
            intake.page(selected, page["cursor"])

    def test_g03_unknown_and_nested_repository(self):
        self.write("source.new", "opaque")
        self.write("other/.git", "gitdir: ../../never")
        self.write("other/main", "unreviewed")
        report = intake.snapshot(self.src, self.dest)
        self.assertEqual(report["components"][0]["kind"], "unknown")
        self.assertIn("submodule", report["gaps"])
        self.assertFalse((self.dest / "other").exists())
