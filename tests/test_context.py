"""Run the documentation checker against disposable repositories."""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "context.py"
GUIDE = (
    "# Bisim\nPrivacy and security\nLet the design speak for itself\nUse English.\n"
    "## Start here\n[Documentation](docs/README.md)\n"
)
PLAN = "".join(f"## Phase {number}\n" for number in range(1, 6))


class ContextTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        script = self.root / "scripts" / "context.py"
        script.parent.mkdir()
        shutil.copyfile(SCRIPT, script)
        self.source = self.root / "AGENTS.md"
        self.mirror = self.root / "CLAUDE.md"
        self.source.write_bytes(GUIDE.encode())
        self.mirror.write_bytes(GUIDE.encode())

        docs = self.root / "docs"
        docs.mkdir()
        self.plan = docs / "implementation.md"
        self.plan.write_text(PLAN, encoding="utf-8")
        self.index = docs / "README.md"
        self.index.write_text("[Start](implementation.md#phase-1)\n", encoding="utf-8")

    def check(self, *args, error=None):
        result = subprocess.run(
            [sys.executable, "-I", "scripts/context.py", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if error is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)

    def test_links_can_point_to_runtime_source_and_examples(self):
        for name in (
            "bisim/cli.py",
            "runtime/reader.cjs",
            "examples/wholesale.json",
            "examples/python-store/checkout.py",
            "examples/python-store/templates/checkout.html",
            "tests/clients/package-lock.json",
        ):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            self.index.write_text(
                f"[Plan](implementation.md)\n[Source](../{name})\n", encoding="utf-8"
            )
            self.check()
            path.unlink()
            self.check(error="broken local link")

    def test_sync_preserves_exact_bytes_and_skips_rewrites(self):
        self.source.write_bytes(GUIDE.replace("\n", "\r\n").encode())
        self.check(error="--sync")
        self.assertEqual(self.mirror.read_bytes(), GUIDE.encode())
        self.check("--sync")
        self.assertEqual(self.mirror.read_bytes(), self.source.read_bytes())
        os.utime(self.mirror, (1000000000, 1000000000))
        timestamp = self.mirror.stat().st_mtime_ns
        self.check("--sync")
        self.assertEqual(self.mirror.stat().st_mtime_ns, timestamp)

    def test_missing_mirror_requires_explicit_sync(self):
        self.mirror.unlink()
        self.check(error="--sync")
        self.assertFalse(self.mirror.exists())
        self.check("--sync")
        self.check()

    def test_sync_never_follows_a_symlink(self):
        self.mirror.unlink()
        try:
            self.mirror.symlink_to(self.plan)
        except OSError:
            self.skipTest("This environment does not allow symbolic links.")
        self.check("--sync", error="regular files")
        self.assertEqual(self.plan.read_text(encoding="utf-8"), PLAN)

    def test_sync_replaces_a_hard_link_without_changing_its_target(self):
        self.mirror.unlink()
        self.mirror.hardlink_to(self.plan)
        self.check("--sync")
        self.assertEqual(self.mirror.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.plan.read_text(encoding="utf-8"), PLAN)

    def test_principles_must_appear_before_the_first_section(self):
        for phrase in ("Privacy and security", "Let the design speak for itself", "English"):
            with self.subTest(phrase=phrase):
                self.source.write_bytes((GUIDE.replace(phrase, "") + phrase).encode())
                self.check("--sync", error=phrase)
                self.assertEqual(self.mirror.read_bytes(), GUIDE.encode())

    def test_missing_duplicate_and_reordered_phases(self):
        for order in ("1234", "123455", "13245"):
            with self.subTest(order=order):
                self.plan.write_text("".join(f"## Phase {n}\n" for n in order), encoding="utf-8")
                self.check(error="phases 1 through 5")

    def test_local_links_are_case_sensitive_and_cannot_leave_the_repo(self):
        for target in ("Implementation.md", "missing.md", "../../outside.md"):
            with self.subTest(target=target):
                self.index.write_text(f"[Link]({target})", encoding="utf-8")
                self.check(error="broken local link")

    def test_same_page_and_cross_page_anchors(self):
        self.index.write_text(
            "# Start here\n[Here](#start-here) [Plan](implementation.md#phase-2)",
            encoding="utf-8",
        )
        self.check()
        self.index.write_text("[Plan](implementation.md#phase-6)", encoding="utf-8")
        self.check(error="missing heading")

    def test_nested_docs_must_be_linked_directly_from_the_index(self):
        page = self.index.parent / "product" / "pilot.md"
        page.parent.mkdir()
        page.write_text("# Pilot", encoding="utf-8")
        self.plan.write_text(PLAN + "[Pilot](product/pilot.md)", encoding="utf-8")
        self.check(error="Link docs/product/pilot.md directly")
        with self.index.open("a", encoding="utf-8") as index:
            index.write("[Pilot](product/pilot.md)")
        self.check()


if __name__ == "__main__":
    unittest.main()
