"""Exercise project-local changes with clean, disposable client homes."""

import json
import os
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bisim import __version__
from bisim.installation import plan_change, present
from bisim.source import ConfigurationError


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / "project space"
        self.root.mkdir()
        self.home = base / "home"
        self.home.mkdir()
        self.local = self.home / ".claude"
        env = patch.dict(
            os.environ,
            HOME=str(self.home),
            USERPROFILE=str(self.home),
            CLAUDE_CONFIG_DIR=str(self.local),
            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        )
        env.start()
        self.addCleanup(env.stop)

    def plan(self, client="codex", method="mcp", shared=False, remove=False, owned=False):
        return plan_change(self.root, client, method, shared, remove, owned)

    def test_one_skill_installation_per_client_with_a_shared_source(self):
        contents = []
        for client, folder in (("codex", ".agents"), ("claude", ".claude")):
            path = self.root / folder / "skills/bisim/SKILL.md"
            change = self.plan(client, "skill")
            self.assertEqual(change.target, path.relative_to(self.root).as_posix())
            self.assertFalse(path.parent.exists())
            change.apply()
            contents.append(path.read_bytes())
            self.assertTrue(present(self.root, client, "skill", False))
            sibling = path.with_name("notes.txt")
            sibling.write_text("keep", encoding="utf-8")
            self.plan(client, "skill", remove=True, owned=True).apply()
            self.assertFalse(path.exists())
            self.assertEqual(sibling.read_bytes(), b"keep")
        self.assertEqual(contents[0], contents[1])
        self.assertIn(b"name: bisim", contents[0])
        self.assertNotIn(str(self.root).encode(), contents[0])

    def test_preview_is_inert_and_reinstall_does_not_rewrite(self):
        for client, method, shared in (
            ("codex", "mcp", False),
            ("claude", "mcp", True),
            ("codex", "skill", False),
            ("claude", "skill", False),
        ):
            with self.subTest(client=client, method=method):
                change = self.plan(client, method, shared)
                path = self.root / change.target
                self.assertEqual(change.action, "install")
                self.assertFalse(path.exists())
                change.apply()
                self.assertTrue(present(self.root, client, method, shared))
                first = path.stat().st_mtime_ns
                again = self.plan(client, method, shared, owned=True)
                self.assertEqual(again.action, "unchanged")
                again.apply()
                self.assertEqual(path.stat().st_mtime_ns, first)
                self.plan(client, method, shared, remove=True, owned=False).apply()
                self.assertTrue(path.exists())
                self.plan(client, method, shared, remove=True, owned=True).apply()
                self.assertFalse(path.exists())
                self.assertEqual(self.plan(client, method, shared, remove=True).action, "unchanged")
        self.assertEqual(list(self.home.iterdir()), [])

    def test_codex_preserves_existing_settings_and_new_comments_byte_for_byte(self):
        path = self.root / ".codex/config.toml"
        path.parent.mkdir()
        original = b'# local\r\n[mcp_servers.other]\r\ncommand = "other"'
        path.write_bytes(original)
        self.plan().apply()
        self.assertIn(original, path.read_bytes())
        self.assertIn(__version__.encode(), path.read_bytes())
        self.assertNotIn(str(self.root).encode(), path.read_bytes())
        with path.open("ab") as stream:
            stream.write(b"\n# new setting\n[features]\ncustom = true\n")
        self.plan(remove=True, owned=True).apply()
        self.assertEqual(
            path.read_bytes(), original + b"\n# new setting\n[features]\ncustom = true\n"
        )

    def test_shared_configuration_is_opt_in_portable_and_selective(self):
        path = self.root / ".mcp.json"
        original = b'{ "other":1, "mcpServers" : { "keep":{"command":"existing"} } }\n'
        path.write_bytes(original)
        self.plan("claude", shared=True).apply()
        config = json.loads(path.read_bytes())
        self.assertEqual(
            config["mcpServers"]["bisim"],
            {
                "type": "stdio",
                "command": "bisim",
                "args": ["mcp", "--client", "claude", "--engine", __version__],
            },
        )
        self.assertFalse(self.local.exists())
        self.plan("claude", shared=True, remove=True, owned=True).apply()
        self.assertEqual(path.read_bytes(), original)

    def test_edit_after_preview_blocks_application(self):
        change = self.plan()
        path = self.root / change.target
        path.parent.mkdir()
        path.write_bytes(b"# concurrent edit")
        with self.assertRaises(ConfigurationError):
            change.apply()
        self.assertEqual(path.read_bytes(), b"# concurrent edit")

    def test_empty_or_absent_shared_table_round_trips(self):
        path = self.root / ".mcp.json"
        for original in (b"{}", b'{"mcpServers": {}}', b'{"features": ["abc"]}\r\n'):
            with self.subTest(original=original):
                path.write_bytes(original)
                self.plan("claude", shared=True).apply()
                self.plan("claude", shared=True, remove=True, owned=True).apply()
                self.assertEqual(path.read_bytes(), original)

    def test_shared_removal_preserves_new_sibling_servers(self):
        path = self.root / ".mcp.json"
        self.plan("claude", shared=True).apply()
        registration = json.loads(path.read_bytes())["mcpServers"]["bisim"]
        keep = {"command": "other", "args": ["bisim", "{a}"]}
        path.write_text(
            json.dumps({"mcpServers": {"other": keep, "bisim": registration}}), encoding="utf-8"
        )
        self.plan("claude", shared=True, remove=True, owned=True).apply()
        self.assertEqual(json.loads(path.read_bytes()), {"mcpServers": {"other": keep}})

    def test_only_claude_mcp_registration_may_be_shared(self):
        for client, method in (("codex", "mcp"), ("codex", "skill"), ("claude", "skill")):
            with self.assertRaises(ConfigurationError):
                self.plan(client, method, shared=True)
        self.assertFalse(any(self.root.iterdir()))

    def test_codex_keeps_a_section_added_directly_after_the_managed_block(self):
        path = self.root / ".codex/config.toml"
        path.parent.mkdir()
        path.write_bytes(b"setting = 1")
        self.plan().apply()
        with path.open("ab") as stream:
            stream.write(b"[mcp_servers.other]\ncommand = 'helper'\n")
        self.plan(remove=True, owned=True).apply()
        self.assertEqual(
            path.read_bytes(), b"setting = 1\n[mcp_servers.other]\ncommand = 'helper'\n"
        )

    def test_modified_or_conflicting_files_are_never_overwritten(self):
        for client, method, shared, content in (
            ("codex", "skill", False, b"private-marker"),
            ("codex", "mcp", False, b'[mcp_servers.bisim]\ncommand="private-marker"'),
            ("claude", "mcp", True, b'{"mcpServers":{"bisim":{"command":"private-marker"}}}'),
        ):
            change = self.plan(client, method, shared)
            path = self.root / change.target
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            self.assertFalse(present(self.root, client, method, shared))
            for remove in (True, False):
                with self.assertRaises(ConfigurationError) as raised:
                    self.plan(client, method, shared, remove=remove, owned=True)
                self.assertNotIn("private-marker", str(raised.exception))
                self.assertEqual(path.read_bytes(), content)

    def test_malformed_configs_are_never_repaired_implicitly(self):
        for client, content in (
            ("codex", b"[mcp_servers.bisim"),
            ("codex", b"mcp_servers = 1"),
            ("claude", b'{"mcpServers":{}, "mcpServers":{}}'),
            ("claude", b'{"mcpServers":[]}'),
            ("claude", b'{"other":NaN}'),
            ("claude", b"{"),
        ):
            path = self.root / (".mcp.json" if client == "claude" else ".codex/config.toml")
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(content)
            with self.assertRaises(ConfigurationError):
                self.plan(client, shared=client == "claude")
            self.assertEqual(path.read_bytes(), content)

    def test_linked_file_is_not_replaced(self):
        outside = self.home / "other"
        outside.touch()
        (self.root / ".mcp.json").hardlink_to(outside)
        with self.assertRaises(ConfigurationError):
            self.plan("claude", shared=True)
        self.assertEqual(outside.read_bytes(), b"")

    def test_linked_directory_is_rejected_even_after_preview(self):
        change = self.plan("codex", "skill")
        try:
            (self.root / ".agents").symlink_to(self.home, target_is_directory=True)
        except OSError:
            self.skipTest("This account cannot create directory symlinks.")
        with self.assertRaises(ConfigurationError):
            change.apply()
        self.assertEqual(list(self.home.iterdir()), [])

    def test_claude_local_preview_never_launches_an_existing_server(self):
        with patch("subprocess.run") as run:
            self.assertEqual(self.plan("claude").target, "claude-local")
            self.assertFalse(self.local.exists())
            self.local.mkdir()
            (self.local / ".claude.json").write_text(
                json.dumps(
                    {
                        "projects": {
                            self.root.as_posix(): {"mcpServers": {"bisim": {"command": "other"}}}
                        }
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ConfigurationError):
                self.plan("claude")
            run.assert_not_called()

    def test_local_settings_cannot_be_written_inside_the_project(self):
        with (
            patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.root / "home")),
            self.assertRaises(ConfigurationError),
        ):
            self.plan("claude")
        self.assertFalse(any(self.root.iterdir()))

    def test_failed_native_operation_keeps_subprocess_details_private(self):
        with (
            patch("shutil.which", return_value=str(self.home / "claude")),
            patch("subprocess.run", side_effect=OSError("private-marker")),
            self.assertRaises(ConfigurationError) as raised,
        ):
            self.plan("claude").apply()
        self.assertNotIn("private-marker", str(raised.exception))
        self.assertFalse(self.local.exists())

    @unittest.skipUnless(
        os.getenv("BISIM_CLIENT_E2E") == "1" and shutil.which("claude"), "requires Claude Code"
    )
    def test_real_claude_cli_local_project_scope_and_removal(self):
        self.plan("claude").apply()
        self.assertTrue(present(self.root, "claude", "mcp", False))
        self.assertEqual(self.plan("claude", owned=True).action, "unchanged")
        other = self.root.parent / "other"
        other.mkdir()
        self.assertFalse(present(other, "claude", "mcp", False))
        self.assertFalse((self.root / ".mcp.json").exists())
        self.plan("claude", remove=True, owned=True).apply()
        self.assertFalse(present(self.root, "claude", "mcp", False))
