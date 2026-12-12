"""Exercise source isolation against disposable Git history."""

import hashlib
import io
import os
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bisim.source import ConfigurationError, project_root, snapshot

SHARED = {"lib/catalog.js", "lib/checkout.js", "lib/orders.js"}
PAGES = SHARED | {"pages/index.js", "pages/api/orders.js"}
APP = SHARED | {"app/layout.js", "app/page.js", "app/api/orders/route.js"}


def write_sources(folder, names):
    for name in names:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"require('fs').writeFileSync(__dirname + '/executed', 'yes')")


class SourceTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve() / "synthetic private project"
        self.root.mkdir()
        self.store = self.root / "store"
        self.git("init", "-q")
        write_sources(self.store, PAGES)
        self.git("add", "store")
        self.git("commit", "-qm", "Pages fixture")

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return (
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=fixture@example.invalid",
                    "-c",
                    "core.autocrlf=false",
                    *args,
                ],
                cwd=self.root,
                env=env,
                check=True,
                capture_output=True,
                timeout=15,
            )
            .stdout.strip()
            .decode("ascii")
        )

    def test_revision_is_pinned_and_archive_deterministic_across_a_shallow_clone(self):
        self.assertEqual(project_root(self.store / "lib"), self.root)
        first = snapshot(self.root, "HEAD", "store")
        self.assertEqual(first.revision, self.git("rev-parse", "HEAD"))
        self.assertEqual(first.digest, hashlib.sha256(first.archive).hexdigest())
        description = first.descriptor(True)
        self.assertEqual(description["actions"]["save"], "Save")
        self.assertEqual(
            {key: description[key] for key in ("revision", "router", "sha256", "reader")},
            {
                "revision": first.revision,
                "router": "pages",
                "sha256": first.digest,
                "reader": "sqlite",
            },
        )
        self.assertIsNone(first.descriptor(False)["reader"])
        self.assertNotIn("require", repr(first))
        with tarfile.open(fileobj=io.BytesIO(first.archive)) as archive:
            self.assertEqual(archive.getnames(), sorted(PAGES))
            self.assertTrue(all(member.isfile() for member in archive))

        self.assertFalse(any(self.store.rglob("executed")))
        self.git("rm", "-qr", "store/pages")
        write_sources(self.store, APP - SHARED)
        self.git("add", "store")
        self.git("commit", "-qm", "App fixture")
        second = snapshot(self.root, "HEAD", "store")
        self.assertEqual(second.router, "app")
        self.assertNotEqual(second.digest, first.digest)
        self.assertEqual(snapshot(self.root, "HEAD~1", "store"), first)
        shallow = self.root.parent / "shallow"
        self.git("clone", "-q", "--depth=1", self.root.as_uri(), str(shallow))
        self.assertEqual(snapshot(shallow, "HEAD", "store"), second)
        with self.assertRaises(ConfigurationError):
            snapshot(shallow, "HEAD~1", "store")
        self.assertFalse(any(self.store.rglob("executed")))

    def test_dirty_files_require_opt_in_and_never_include_unrelated_private_files(self):
        committed = snapshot(self.root, "HEAD", "store")
        (self.root / ".env").write_bytes(b"synthetic-private-value")
        (self.store / "lib/orders.js").write_bytes(b"changed")
        local = snapshot(self.root, "HEAD", "store", worktree=True)
        self.assertEqual(local.revision, "worktree:" + local.digest)
        self.assertNotEqual(local.digest, committed.digest)
        self.assertNotIn(b"synthetic-private-value", local.archive)
        private = self.store / ".env"
        private.write_bytes(b"synthetic-private-value")
        self.assertEqual(snapshot(self.root, "HEAD", "store"), committed)
        with self.assertRaises(ConfigurationError):
            snapshot(self.root, "HEAD", "store", worktree=True)
        self.assertEqual(private.read_bytes(), b"synthetic-private-value")
        self.git("add", "store/.env")
        self.git("commit", "-qm", "Unsupported file")
        with self.assertRaises(ConfigurationError):
            snapshot(self.root, "HEAD", "store")

    def test_git_symlink_is_rejected_even_without_host_symlink_privileges(self):
        path = "store/lib/orders.js"
        oid = self.git("rev-parse", "HEAD:" + path)
        self.git("update-index", "--cacheinfo", "120000," + oid + "," + path)
        self.git("commit", "-qm", "Symlink fixture")
        with self.assertRaises(ConfigurationError):
            snapshot(self.root, "HEAD", "store")

    def test_shared_and_oversized_sources_are_rejected(self):
        orders = self.store / "lib/orders.js"
        other = self.root / "shared"
        other.hardlink_to(orders)
        with self.assertRaises(ConfigurationError):
            snapshot(self.root, "HEAD", "store", worktree=True)
        other.unlink()
        orders.write_bytes(b"x" * (256 * 1024 + 1))
        with self.assertRaises(ConfigurationError):
            snapshot(self.root, "HEAD", "store", worktree=True)
        self.git("commit", "-qam", "Oversized fixture")
        with self.assertRaises(ConfigurationError):
            snapshot(self.root, "HEAD", "store")

    def test_worktree_directory_link_cannot_escape_project(self):
        outside = self.root.parent / "outside"
        write_sources(outside, PAGES)
        try:
            (self.root / "alias").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("This account cannot create directory symlinks.")
        with self.assertRaises(ConfigurationError):
            snapshot(self.root, "HEAD", "alias", worktree=True)

    def test_rejects_unsafe_revisions_and_paths_without_echoing_them(self):
        for revision in ("--help", "HEAD:store", "HEAD;echo private", "HEAD\n", "private-missing"):
            with self.subTest(revision=revision):
                with self.assertRaises(ConfigurationError) as error:
                    snapshot(self.root, revision, "store")
                self.assertNotIn("private", str(error.exception))
        for folder in ("../private", "store/../private", "store\\private", str(self.store)):
            for local in (False, True):
                with self.subTest(folder=folder, local=local):
                    with self.assertRaises(ConfigurationError) as error:
                        snapshot(self.root, "HEAD", folder, worktree=local)
                    self.assertNotIn("private", str(error.exception))
