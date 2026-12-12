"""Reviewable patches over a private pilot checkout."""

import tempfile
import unittest
from pathlib import Path

from bisim.project import DEFAULT_STORE
from bisim.repair_patch import apply_patch, approved_source, editable, propose
from bisim.source import ConfigurationError, freeze, snapshot

FILE = "lib/checkout.js"


class PatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = snapshot(Path.cwd(), "1c9ef49", DEFAULT_STORE)
        cls.fix = snapshot(Path.cwd(), "9944233", DEFAULT_STORE).files()[FILE].decode()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.store = self.root / DEFAULT_STORE
        for name, data in self.base.files().items():
            path = self.store / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(data)

    def test_disposable_candidate_and_exact_approved_application(self):
        change = propose(self.base, FILE, self.fix)
        before = self.base.files()
        self.assertEqual((self.store / FILE).read_bytes(), before[FILE])
        self.assertEqual(change.candidate.files(), {**before, FILE: self.fix.encode()})
        self.assertTrue(change.diff.startswith("--- a/examples/store/lib/checkout.js\n"))
        self.assertTrue(apply_patch(self.root, self.base, FILE, change))
        self.assertEqual(snapshot(self.root, "", DEFAULT_STORE, worktree=True), change.candidate)
        self.assertFalse(apply_patch(self.root, self.base, FILE, change))

    def test_no_arbitrary_disclosure_or_out_of_scope_patch(self):
        private = freeze({**self.base.files(), FILE: b"private-marker"})
        self.assertNotIn(FILE, editable(private))
        with self.assertRaises(ConfigurationError):
            approved_source(private, FILE)
        for name in [
            "lib/catalog.js",
            "../tests/x",
            "/tmp/test",
            "lib\\checkout.js",
            "lib/../lib/checkout.js",
        ]:
            with self.assertRaises(ConfigurationError):
                propose(self.base, name, self.fix)
        for text in ["", "x" * 33000, "\x00\n", "test\u202e\n", approved_source(self.base, FILE)]:
            with self.assertRaises(ConfigurationError):
                propose(self.base, FILE, text)

    def test_preserve_concurrent_edits_and_reject_shared_files(self):
        change = propose(self.base, FILE, self.fix)
        other = self.store / "lib/orders.js"
        other.write_bytes(b"pending")
        self.assertFalse(apply_patch(self.root, self.base, FILE, change))
        self.assertEqual(other.read_bytes(), b"pending")
        other.write_bytes(self.base.files()["lib/orders.js"])
        outside = self.root / "shared"
        outside.hardlink_to(self.store / FILE)
        self.assertFalse(apply_patch(self.root, self.base, FILE, change))
        self.assertEqual(outside.read_bytes(), self.base.files()[FILE])
