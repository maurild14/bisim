"""Simulate login checks and desktop launches without accessing an account or opening a window."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from bisim import session
from bisim.source import ConfigurationError

TASK = "Review the approved order. Run bisim proposal abc wholesale def --json."


def _status(stdout=b"", stderr=b"", code=0):
    return subprocess.CompletedProcess([], code, stdout, stderr)


class AccountDefaultTests(unittest.TestCase):
    def lookup(self, result):
        with patch.object(subprocess, "Popen") as start, patch.object(session, "Timer") as timer:
            client = start.return_value.__enter__.return_value
            client.stdin = Mock()
            client.stdout = [
                b'{"id":1,"result":{"userAgent":"test"}}',
                b'{"method":"statusChanged"}',
                json.dumps({"id": 2, "result": result}).encode(),
            ]
            try:
                return session._codex_default("codex", Path("project"), {})
            finally:
                self.assertEqual(
                    start.call_args.args[0],
                    ["codex", "app-server", "-c", "model_provider='openai'"],
                )
                requests = [json.loads(call.args[0]) for call in client.stdin.write.call_args_list]
                self.assertEqual(
                    [request["method"] for request in requests],
                    ["initialize", "initialized", "model/list"],
                )
                client.stdin.close.assert_called_once()
                timer.assert_called_once_with(6, client.kill)
                timer.return_value.cancel.assert_called_once()

    def test_select_signed_in_default_and_effort_without_starting_a_thread(self):
        result = {
            "data": [
                {"model": "custom", "isDefault": False},
                {"model": "account-model.1", "isDefault": True, "defaultReasoningEffort": "medium"},
            ]
        }
        self.assertEqual(
            self.lookup(result),
            ["--model", "account-model.1", "-c", "model_reasoning_effort='medium'"],
        )

    def test_missing_or_invalid_default_fails_closed(self):
        for result in (
            None,
            {},
            {"data": []},
            {"data": [{"model": "custom"}]},
            {"data": [{"isDefault": True, "model": "--invalid"}]},
        ):
            with self.subTest(result=result), self.assertRaises(ConfigurationError):
                self.lookup(result)

    def test_unknown_effort_is_never_copied_to_configuration(self):
        model = {"isDefault": True, "model": "account-model", "defaultReasoningEffort": "bad'value"}
        self.assertEqual(self.lookup({"data": [model]}), ["--model", "account-model"])


class SessionTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(
            patch.dict(
                os.environ,
                {
                    "DISPLAY": ":1",
                    "OPENAI_API_KEY": "private",
                    "ANTHROPIC_API_KEY": "private",
                    "CODEX_API_KEY": "private",
                    "CLAUDE_CODE_OAUTH_TOKEN": "private",
                    "ANTHROPIC_BASE_URL": "private",
                    "UNRELATED": "private",
                    "BISIM_STATE_HOME": "test-state",
                },
            )
        )
        self.exe = stack.enter_context(
            patch.object(session, "_executable", side_effect=lambda name, _: name)
        )
        self.check = stack.enter_context(patch.object(subprocess, "run"))
        self.default = stack.enter_context(
            patch.object(session, "_codex_default", return_value=["--model", "account-default"])
        )
        self.start = stack.enter_context(patch.object(subprocess, "Popen"))
        self.start.return_value.wait.side_effect = subprocess.TimeoutExpired([], 0.25)
        stack.enter_context(patch.object(session, "Thread"))

    def test_codex_new_console_uses_project_and_one_prompt_argument(self):
        self.check.return_value = _status(stderr=b"Logged in using ChatGPT\n")
        with (
            patch.object(session, "_windows_tab", return_value=[]),
            patch.object(session, "_WINDOWS", True),
            patch.object(subprocess, "CREATE_NEW_CONSOLE", 16, create=True),
        ):
            session.launch_session(self.root, "codex", TASK)
        self.assertEqual(self.check.call_args.args[0], ["codex", "login", "status"])
        self.assertTrue(self.check.call_args.kwargs["capture_output"])
        self.assertEqual(
            self.start.call_args.args[0],
            [
                "codex",
                "-c",
                "model_provider='openai'",
                "--model",
                "account-default",
                "--sandbox",
                "read-only",
                "--ask-for-approval",
                "on-request",
                TASK,
            ],
        )
        self.assertEqual(self.start.call_args.kwargs["creationflags"], 16)
        for call in [self.start, self.check]:
            options = call.call_args.kwargs
            self.assertEqual(options["cwd"], self.root)
            self.assertNotIn("private", options["env"].values())
            self.assertEqual(options["env"]["BISIM_STATE_HOME"], "test-state")
            self.assertFalse(options.get("shell"))

    def test_claude_opens_interactive_linux_terminal(self):
        self.check.return_value = _status(
            b'{"loggedIn":true,"authMethod":"claude.ai","apiProvider":"firstParty"}'
        )
        with (
            patch.object(session, "_WINDOWS", False),
            patch.object(session.sys, "platform", "linux"),
        ):
            session.launch_session(self.root, "claude", TASK)
        self.assertEqual(self.check.call_args.args[0], ["claude", "auth", "status", "--json"])
        self.assertEqual(
            self.start.call_args.args[0], ["gnome-terminal", "--wait", "--", "claude", TASK]
        )
        self.assertTrue(self.start.call_args.kwargs["start_new_session"])
        self.default.assert_not_called()

    def test_codex_config_is_per_process_and_limits_the_tool_to_one_attempt(self):
        if sys.version_info >= (3, 11):
            import tomllib
        else:
            import tomli as tomllib

        scope = ("c" * 32, "wholesale", "a" * 32)
        self.check.return_value = _status(stderr=b"Logged in using ChatGPT")
        with (
            patch.object(session, "_terminal", return_value=([], {})),
            patch.object(session, "_windows_tab", return_value=[]),
        ):
            session.launch_session(self.root, "codex", TASK, proposal=scope)
        args = self.start.call_args.args[0]
        self.assertEqual(args[-3], "-c")
        self.assertEqual(args[-1], TASK)
        config = tomllib.loads(args[-2])["mcp_servers"]["bisim_repair"]
        self.assertEqual(config["cwd"], str(self.root))
        self.assertEqual(config["command"], sys.executable)
        self.assertEqual(config["args"], ["-I", "-m", "bisim", "proposal", *scope, "--mcp"])
        self.assertEqual(config["env_vars"], ["BISIM_STATE_HOME", "LOCALAPPDATA", "XDG_STATE_HOME"])
        self.assertNotIn("private", json.dumps(config["args"]))
        self.assertEqual(list(self.root.iterdir()), [])
        with self.assertRaises(ConfigurationError):
            session.proposal_config(self.root, scope[0], "wholesale", "--help")

    def test_api_key_unknown_and_missing_sign_in_leave_session_closed(self):
        for client, status in [
            ("codex", _status(stderr=b"API key configured - private")),
            ("codex", _status(stderr=b"Logged in using ChatGPT", code=1)),
            ("claude", _status(b'{"loggedIn":true,"authMethod":"api_key"}')),
            (
                "claude",
                _status(b'{"loggedIn":true,"authMethod":"claude.ai","apiProvider":"bedrock"}'),
            ),
            ("claude", _status(b'{"loggedIn":false}')),
            ("claude", _status(b"private")),
        ]:
            self.check.return_value = status
            with (
                patch.object(session, "_terminal", return_value=([], {})),
                self.assertRaises(ConfigurationError) as rejected,
            ):
                session.launch_session(self.root, client, TASK)
            self.assertNotIn("private", str(rejected.exception))
        self.start.assert_not_called()
        self.default.assert_not_called()

    def test_no_model_means_no_terminal(self):
        self.check.return_value = _status(stderr=b"Logged in using ChatGPT")
        self.default.side_effect = ConfigurationError("No account default")
        with (
            patch.object(session, "_terminal", return_value=([], {})),
            self.assertRaises(ConfigurationError),
        ):
            session.launch_session(self.root, "codex", TASK)
        self.start.assert_not_called()

    def test_named_terminal_preserves_config_and_handles_its_successful_exit(self):
        scope = ("c" * 32, "wholesale", "a" * 32)
        self.check.return_value = _status(stderr=b"Logged in using ChatGPT")
        self.start.return_value.wait.side_effect = None
        self.start.return_value.wait.return_value = 0
        with (
            tempfile.TemporaryDirectory() as home,
            patch.dict(os.environ, {"LOCALAPPDATA": home, "TERM": "dumb"}),
            patch.object(session, "_WINDOWS", True),
            patch.object(subprocess, "CREATE_NEW_CONSOLE", 16, create=True),
        ):
            alias = Path(home) / "Microsoft/WindowsApps/wt.exe"
            alias.parent.mkdir(parents=True)
            alias.touch()
            session.launch_session(self.root, "codex", TASK, proposal=scope)
            command = self.start.call_args.args[0]
            self.assertEqual(command[:4], [str(alias), "-w", "new", "new-tab"])
            self.assertIn("Bisim – Codex repair", command)
            self.assertIn("--suppressApplicationTitle", command)
            self.assertNotIn("TERM", self.start.call_args.kwargs["env"])
            self.assertFalse(any('"' in arg for arg in command))
            self.assertEqual(command[-2], session.proposal_config(self.root, *scope))
            for part in ("project;other", 'key="value"'):
                self.assertEqual(session._windows_tab(self.root, "codex", os.environ, [part]), [])

    def test_no_unattended_fallback_or_prompt_flags(self):
        with (
            patch.object(session, "_WINDOWS", False),
            patch.object(session.sys, "platform", "linux"),
            patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}),
        ):
            for client, text in [("codex", TASK), ("other", TASK), ("claude", "--print")]:
                with self.assertRaises(ConfigurationError):
                    session.launch_session(self.root, client, text)
        self.check.assert_not_called()
        self.start.assert_not_called()

    def test_failed_launch_and_login_timeout_are_sanitized(self):
        self.check.side_effect = [
            subprocess.TimeoutExpired("private", 1),
            _status(b"Logged in using ChatGPT"),
        ]
        self.start.side_effect = OSError("private")
        with patch.object(session, "_terminal", return_value=([], {})):
            for _ in range(2):
                with self.assertRaises(ConfigurationError) as rejected:
                    session.launch_session(self.root, "codex", TASK)
                self.assertNotIn("private", str(rejected.exception))
        self.start.assert_called_once()


class ExecutableDiscovery(unittest.TestCase):
    def test_ignore_shims_relative_paths_and_project_binaries(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(session, "_WINDOWS", True):
            root = Path(folder).resolve() / "checkout"
            root.mkdir()
            (root / "codex.exe").touch()
            (Path(folder) / "codex.cmd").touch()
            with patch.object(os, "get_exec_path", return_value=[".", str(root), folder]):
                self.assertIsNone(session._executable("codex", root))
                package = Path(folder) / "node_modules/@openai/codex/node_modules/@openai"
                exe = package / "codex-win32-x64/vendor/platform/bin/codex.exe"
                exe.parent.mkdir(parents=True)
                exe.touch()
                exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
                self.assertEqual(session._executable("codex", root), str(exe))
