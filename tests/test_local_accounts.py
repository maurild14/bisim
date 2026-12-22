"""Synthetic accounts only. Never launch a provider or submit a prompt."""

import http.client
import json
import os
import subprocess
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim import auto_agents, auto_jobs, auto_providers, local_accounts
from bisim.auto_agents_workspace import AgentError
from bisim.viewer import Server


class Catalog:
    def automatic(self, data):
        return auto_agents.capabilities()


class Connections(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, dict.fromkeys(local_accounts.NAMES.values(), ""))
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("BISIM_AGENT_CLAUDE_TOKEN", None)
        os.environ.pop("BISIM_AGENT_IMAGE", None)
        binary = patch.object(local_accounts.session, "_executable", return_value="synthetic")
        binary.start()
        self.addCleanup(binary.stop)
        self.accounts = local_accounts.Accounts()
        self.addCleanup(self.accounts.close)

    def change(self, provider, action="connect"):
        return self.accounts.change({"provider": provider, "action": action})

    def catalog(self):
        return self.accounts.request(Catalog(), {"action": "capabilities"})

    def test_claude_private_to_one_viewer_and_worker_required(self):
        key = "sk-ant-" + "api" + "x" * 25
        model = {
            "id": "claude-test",
            "capabilities": {"effort": {"supported": True, "high": {"supported": True}}},
        }
        with (
            patch.object(local_accounts, "ask_key", return_value=key),
            patch.object(
                auto_providers,
                "_query",
                side_effect=[
                    "1.0.0",
                    " ".join(auto_providers.API_FLAGS) + " --effort <level> (low, high)",
                ],
            ),
            patch.object(auto_providers.Claude, "catalog", return_value=[model]) as lookup,
        ):
            self.assertEqual(self.change("claude"), {"changed": True})
            catalog = self.catalog()
            lookup.assert_called_once_with(key, False)
        self.assertNotIn(key, json.dumps(catalog))
        self.assertFalse(auto_providers.adapter("claude").configured())
        row = catalog["providers"][1]
        self.assertEqual(row["local"], "disconnect")
        self.assertEqual(row["models"][0]["efforts"], ["high"])
        self.assertEqual(row["state"], "restricted")
        with self.assertRaises(AgentError):
            auto_agents._resolve({"provider": "claude"}, catalog)
        other = local_accounts.Accounts().request(Catalog(), {"action": "capabilities"})
        self.assertEqual(other["providers"][1]["local"], "connect")
        self.change("claude", "disconnect")
        self.assertEqual(self.catalog()["providers"][1]["state"], "setup")

    def test_codex_runs_login_in_a_disposable_home(self):
        with patch.object(subprocess, "run") as run:
            self.change("codex")
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["synthetic", "login"])
        home = Path(kwargs["env"]["CODEX_HOME"])
        self.assertTrue(home.is_dir())
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        self.assertNotIn("BISIM_AGENT_CLAUDE_KEY", kwargs["env"])
        self.change("codex", "disconnect")
        self.assertFalse(home.exists())

    def test_background_job_keeps_only_its_original_login(self):
        started = threading.Event()
        proceed = threading.Event()
        finished = threading.Event()
        observed = []

        class Queue:
            def automatic(self, data):
                return auto_jobs.Jobs.request(self, data, local=True)

            def create(self, data, local):
                return {"state": "queued", "id": "test"}

            def run(self, job):
                started.set()
                proceed.wait(3)
                try:
                    observed.append(auto_providers.adapter("codex").home())
                finally:
                    finished.set()

        with patch.object(local_accounts, "login"):
            self.change("codex")
            original = self.accounts.values[local_accounts.NAMES["codex"]].path
            self.accounts.request(Queue(), {"action": "start"})
            self.assertTrue(started.wait(3))
            self.change("codex", "disconnect")
            self.change("codex")
            proceed.set()
            self.assertTrue(finished.wait(3))
            self.assertEqual(observed, [original])

    def test_failure_cancel_and_managed_accounts(self):
        with patch.object(local_accounts, "ask_key", side_effect=[None, "invalid"]):
            self.assertEqual(self.change("claude"), {"changed": False})
            with self.assertRaises(AgentError):
                self.change("claude")
        with (
            patch.object(subprocess, "run", side_effect=OSError("private")),
            self.assertRaisesRegex(AgentError, "^ChatGPT sign-in did not finish"),
        ):
            self.change("codex")
        self.assertFalse(self.accounts.values)
        with patch.dict(os.environ, {"BISIM_AGENT_CLAUDE_KEY": "managed"}):
            for action in ("connect", "disconnect"):
                with self.assertRaises(AgentError):
                    self.change("claude", action)

    def test_loopback_requires_session_and_refuses_credentials(self):
        server = Server(None, repository=Catalog())
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        headers = {"Origin": server.origin, "Content-Type": "application/json"}
        body = {"provider": "claude", "action": "connect"}

        def send():
            connection = http.client.HTTPConnection(server.host, timeout=3)
            try:
                connection.request("POST", "/api/connection", json.dumps(body), headers)
                response = connection.getresponse()
                self.assertNotIn(b"private", response.read())
                return response.status
            finally:
                connection.close()

        with patch.object(local_accounts, "ask_key", return_value=None) as prompt:
            self.assertEqual(send(), 403)
            headers["X-Bisim-Session"] = server.session
            body["credential"] = "private"
            self.assertEqual(send(), 422)
            prompt.assert_not_called()
            del body["credential"]
            self.assertEqual(send(), 200)
            prompt.assert_called_once()
