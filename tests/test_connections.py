"""Exercise private approvals without real client settings or service calls."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from bisim.connections import Access, configure, revoke
from bisim.project import private_directory, save_profile
from bisim.source import ConfigurationError


class ConnectionTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "project"
        self.root.mkdir()
        self.home = base / "private"
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.profile = {"reference": "1" * 40, "candidate": "2" * 40, "folder": "store"}

    def test_preview_cancel_install_repeat_and_disconnect(self):
        preview = configure(self.root, "codex", "skill")
        self.assertEqual(preview["action"], "install")
        self.assertFalse(self.home.exists())
        self.assertEqual(list(self.root.iterdir()), [])
        configure(self.root, "codex", "skill", confirm=True)
        again = configure(self.root, "codex", "skill", confirm=True)
        self.assertEqual(again["action"], "unchanged")
        self.assertNotIn(str(self.root), json.dumps(again))
        for _ in range(2):
            configure(self.root, "codex", "skill", confirm=True, remove=True)
        self.assertFalse((self.root / ".agents/skills/bisim/SKILL.md").exists())

    def test_private_approval_dies_on_revoke_and_never_revives(self):
        with self.assertRaises(ConfigurationError):
            configure(self.root, "codex", "mcp", confirm=True)
        save_profile(private_directory(self.root), self.profile)
        configure(self.root, "codex", "mcp", confirm=True)
        old = Access(self.root, "codex")
        old.check(write=True)
        configure(self.root, "codex", "mcp", confirm=True)
        old.check(write=True)
        with self.assertRaises(ConfigurationError):
            Access(self.root, "claude").check()
        revoke(self.root, "codex", confirm=True)
        with self.assertRaises(ConfigurationError):
            old.check()
        configure(self.root, "codex", "mcp", confirm=True, read_only=True)
        with self.assertRaises(ConfigurationError):
            old.check()
        new = Access(self.root, "codex")
        new.check()
        with self.assertRaises(ConfigurationError):
            new.check(write=True)
        save_profile(private_directory(self.root), {**self.profile, "candidate": "3" * 40})
        with self.assertRaises(ConfigurationError):
            new.check()

    def test_read_only_downgrade_preserves_history_and_invalidates_writer(self):
        save_profile(private_directory(self.root), self.profile)
        configure(self.root, "codex", "mcp", confirm=True)
        writer = Access(self.root, "codex")
        configure(self.root, "codex", "mcp", confirm=True, read_only=True)
        reader = Access(self.root, "codex")
        self.assertEqual(reader.owner, writer.owner)
        with self.assertRaises(ConfigurationError):
            writer.check()
        with self.assertRaises(ConfigurationError):
            reader.check(write=True)

    def test_preview_exposes_a_permission_change_without_rewriting_client_files(self):
        save_profile(private_directory(self.root), self.profile)
        initial = configure(self.root, "codex", "mcp", confirm=True, read_only=True)
        self.assertEqual(initial["access_change"], "grant")
        preview = configure(self.root, "codex", "mcp")
        self.assertEqual(preview["action"], "unchanged")
        self.assertEqual(preview["access_change"], "replace")
        self.assertTrue(Access(self.root, "codex").read_only)
        keep = configure(self.root, "codex", "mcp", read_only=True)
        self.assertEqual(keep["access_change"], "unchanged")
        self.assertEqual(
            configure(self.root, "codex", "mcp", remove=True)["access_change"], "revoke"
        )

    def test_an_unowned_registration_survives_disconnect(self):
        from bisim.installation import plan_change

        plan_change(self.root, "codex", "skill", False, False, False).apply()
        configure(self.root, "codex", "skill", confirm=True)
        configure(self.root, "codex", "skill", confirm=True, remove=True)
        self.assertTrue((self.root / ".agents/skills/bisim/SKILL.md").is_file())

    def test_upgrade_only_replaces_a_recognized_owned_skill_after_confirmation(self):
        path = self.root / ".agents/skills/bisim/SKILL.md"
        configure(self.root, "codex", "skill", confirm=True)
        before = path.read_bytes()
        with patch("bisim.installation._SKILL", before + b"New instructions.\n"):
            preview = configure(self.root, "codex", "skill")
            self.assertEqual(preview["action"], "update")
            self.assertEqual(path.read_bytes(), before)
            configure(self.root, "codex", "skill", confirm=True)
            self.assertNotEqual(path.read_bytes(), before)
            self.assertEqual(configure(self.root, "codex", "skill")["action"], "unchanged")
        path.write_bytes(before + b"Manual edit.\n")
        with self.assertRaises(ConfigurationError):
            configure(self.root, "codex", "skill", confirm=True)
        self.assertTrue(path.read_bytes().endswith(b"Manual edit.\n"))
