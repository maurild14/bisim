"""Public scans must reject private artifacts without disclosing their contents."""

import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


class PrivacyTests(unittest.TestCase):
    @unittest.skipUnless(Path("bisim/web/viewer.js").is_file(), "build the local viewer first")
    def test_transfer_source_is_reproducible_and_standalone(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("first.zip", "second.zip"):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "scripts/privacy.py",
                        "--transfer-source",
                        str(root / name),
                    ],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(result.returncode, 0)
            self.assertEqual((root / "first.zip").read_bytes(), (root / "second.zip").read_bytes())
            with zipfile.ZipFile(root / "first.zip") as archive:
                for entry in archive.infolist():
                    self.assertNotIn(".git", entry.filename)
                    self.assertFalse(entry.extra or entry.comment)
                    self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                archive.extractall(root)
            demo = subprocess.run(
                [sys.executable, "-S", "-m", "bisim", "transfer", "demo", "--json"],
                cwd=root,
                capture_output=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(demo.returncode, 0)
            self.assertIn(b'"borrower_unchanged"', demo.stdout)
            self.assertNotIn(os.fsencode(directory), demo.stdout)

    @unittest.skipUnless(Path("bisim/web/viewer.js").is_file(), "build the local viewer first")
    def test_application_archive_is_reproducible_and_runs_without_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def build(name, marker="synthetic-private-account"):
                return subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "scripts/privacy.py",
                        "--application-source",
                        str(root / name),
                    ],
                    env=dict(os.environ, BISIM_PRIVATE_MARKERS=marker),
                    capture_output=True,
                    timeout=30,
                    check=False,
                )

            self.assertNotEqual(build("blocked.zip", "application_runtime.py").returncode, 0)
            self.assertFalse((root / "blocked.zip").exists())
            self.assertEqual(build("a.zip").returncode, 0)
            self.assertEqual(build("b.zip").returncode, 0)
            self.assertEqual((root / "a.zip").read_bytes(), (root / "b.zip").read_bytes())
            with zipfile.ZipFile(root / "a.zip") as archive:
                for item in archive.infolist():
                    self.assertNotIn(".git", item.filename)
                    self.assertFalse(item.extra or item.comment)
                    self.assertEqual(item.date_time, (1980, 1, 1, 0, 0, 0))
                archive.extractall(root)
            demo = subprocess.run(
                [sys.executable, "-S", "-m", "bisim", "application", "demo", "--json"],
                cwd=root,
                capture_output=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(demo.returncode, 0)
            self.assertIn(b'"state": "unreviewed"', demo.stdout)

    def scan(self, name, body, code):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "example.whl"
            with zipfile.ZipFile(archive, "w") as wheel:
                wheel.writestr(name, body)
            result = subprocess.run(
                [sys.executable, "-I", "scripts/privacy.py", "--wheel", str(archive)],
                env=dict(os.environ, BISIM_PRIVATE_MARKERS="synthetic-private-account"),
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(result.returncode, code)
            output = result.stdout + result.stderr
            self.assertNotIn(b"synthetic-private-account", output)
            self.assertNotIn(os.fsencode(directory), output)
            self.assertNotIn(name.encode(), output)

    def test_public_and_private_wheel(self):
        self.scan("bisim/demo.py", b"print(42)", 0)
        self.scan("bisim/marker.txt", b"Synthetic-Private-Account", 1)
        self.scan("bisim/synthetic-private-account.txt", b"public", 1)
        self.scan("bisim/identity.png", b"invalid", 1)
        self.scan("bisim/web/notices.txt", b"synthetic@" + b"gmail.com", 1)
        self.scan("bisim/path.txt", b"C:" + b"/Users" + b"/fixture", 1)

    def test_data_kit_is_reproducible_and_runs_without_git_or_installed_bisim(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def build(name, marker="synthetic-private-account"):
                return subprocess.run(
                    [sys.executable, "-I", "scripts/privacy.py", "--data-source", str(root / name)],
                    env=dict(os.environ, BISIM_PRIVATE_MARKERS=marker),
                    capture_output=True,
                    timeout=20,
                    check=False,
                )

            self.assertEqual(build("a.zip").returncode, 0)
            self.assertEqual(build("b.zip").returncode, 0)
            self.assertEqual((root / "a.zip").read_bytes(), (root / "b.zip").read_bytes())
            self.assertNotEqual(build("blocked.zip", "data_demo.py").returncode, 0)
            self.assertFalse((root / "blocked.zip").exists())
            self.assertNotEqual(build("a.zip").returncode, 0)
            with zipfile.ZipFile(root / "a.zip") as archive:
                for entry in archive.infolist():
                    self.assertNotIn(".git", entry.filename)
                    self.assertFalse(entry.extra or entry.comment)
                    self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                archive.extractall(root)
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    "-c",
                    (
                        "import sys; sys.path.insert(0,'.'); from bisim.data_demo import demo; "
                        "print(demo('swap')['verdict'])"
                    ),
                ],
                cwd=root,
                capture_output=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(result.stdout.strip(), b"regression")

    def test_history_scan_never_echoes_account_markers(self):
        private = "synthetic-private-account"
        result = subprocess.run(
            [sys.executable, "-I", "scripts/privacy.py", "--history"],
            env=dict(
                os.environ,
                BISIM_PRIVATE_MARKERS=private,
                GIT_AUTHOR_NAME=private,
                GIT_AUTHOR_EMAIL="test@example.invalid",
                GIT_COMMITTER_NAME="Test",
                GIT_COMMITTER_EMAIL="test@example.invalid",
            ),
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(private.encode(), result.stdout + result.stderr)
        self.assertIn(b"Hold publication", result.stderr)
