"""Public scans must reject private artifacts without disclosing their contents."""

import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


class PrivacyTests(unittest.TestCase):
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
