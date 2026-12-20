"""Subscription author protocol. No account, project code or network required."""

import json
import os
import tempfile
import time
import unittest
from contextlib import nullcontext
from pathlib import Path, PurePosixPath
from unittest.mock import MagicMock, patch

from bisim import repo_codex as client
from bisim.repo_agent import feedback
from bisim.repo_store import Denied


class SubscriptionTests(unittest.TestCase):
    def setUp(self):
        self.task = {
            "files": ["app.py"],
            "context": "Read a synthetic number and print its square.",
            "feedback": None,
            "unit": "app",
            "operations": ["square"],
            "max_bytes": 4096,
            "deletes": [],
            "preimages": {"app.py": "a" * 64},
            "base": "b" * 64,
            "secret": "hidden_marker",
            "challenges": ["reserved_marker"],
        }

    def test_exact_synthetic_disclosure(self):
        sent = client.request(self.task)
        for field in (b"reserved_marker", b"hidden_marker", b"a" * 64, b"b" * 64):
            self.assertNotIn(field, sent)
        with patch.dict(os.environ, BISIM_PRIVATE_MARKERS="PrivateWord"):
            for private in (
                "token=abc123",
                "test@example.invalid",
                "privateword",
                str(PurePosixPath("/", "home", "someone", "file")),
            ):
                with self.assertRaisesRegex(Denied, "disclosure_denied"):
                    client.request({**self.task, "context": private})
        with self.assertRaisesRegex(Denied, "manual_delete_required"):
            client.request({**self.task, "deletes": ["other.py"]})

    def test_process_never_receives_auth_key_or_workspace(self):
        proc = MagicMock()
        proc.poll.return_value = 0
        proc.returncode = 0

        def launch(cmd, **kwargs):
            self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
            self.assertNotIn("BISIM_STATE_HOME", kwargs["env"])
            for flag in (
                "read-only",
                "--ephemeral",
                "--ignore-user-config",
                "shell_tool",
                "unified_exec",
                "plugins",
                "hooks",
            ):
                self.assertIn(flag, cmd)
            output = Path(cmd[cmd.index("--output-last-message") + 1])
            output.write_text(json.dumps({"files": [{"path": "app.py", "content": "pass"}]}))
            return proc

        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(
                os.environ,
                OPENAI_API_KEY="fake",
                BISIM_CODEX_MODEL="gpt-test",
                BISIM_STATE_HOME="private",
            ),
            patch.object(client.session, "_executable", return_value="codex"),
            patch.object(client.session, "_signed_in", return_value=True),
            patch.object(client.subprocess, "Popen", side_effect=launch),
        ):
            result = client.author(self.task, Path(root), time.time() + 15, nullcontext)
            self.assertEqual(list(Path(root).iterdir()), [])
            self.assertEqual(result["changes"][0]["action"], "replace")
            self.assertEqual(result["changes"][0]["preimage"], "a" * 64)
            self.assertEqual(result["base"], "b" * 64)
            proc.stdin.write.assert_called_once_with(client.request(self.task))

    def test_author_cannot_set_preimage_or_extra_paths(self):
        for files in (
            [],
            [{"path": "app.py", "content": "pass", "preimage": None}],
            [{"path": "other.py", "content": "pass"}],
            [{"path": "app.py", "content": "pass"}] * 2,
        ):
            with self.assertRaises(Denied):
                client.proposal(self.task, {"files": files})

    def test_no_new_paid_attempt_for_missing_worker_evidence(self):
        ws = {
            "task": {"state": "submitted"},
            "plan": {"tasks": [{"operations": ["square"]}]},
            "attempts": [{}],
        }
        feedback(ws, {"violations": [], "coverage": {"gaps": [{"reason": "worker_unavailable"}]}})
        self.assertEqual(ws["reason"], "verification_incomplete")
        self.assertEqual(ws["task"]["state"], "submitted")
