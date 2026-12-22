"""Synthetic accounts only. Never launch a provider or submit a prompt."""

import http.client
import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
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
        self.binary = binary.start()
        self.binary.return_value = None
        self.addCleanup(binary.stop)
        self.accounts = local_accounts.Accounts()
        self.addCleanup(self.accounts.close)

    def change(self, provider, action="connect"):
        return self.accounts.change({"provider": provider, "action": action})

    def catalog(self):
        return self.accounts.request(Catalog(), {"action": "capabilities"})

    def test_claude_private_to_one_viewer_and_worker_required(self):
        self.binary.side_effect = lambda name, root: "synthetic" if name == "claude" else None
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
            self.assertEqual(self.change("claude", "api"), {"changed": True})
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
        self.binary.side_effect = None
        other = local_accounts.Accounts().request(Catalog(), {"action": "capabilities"})
        self.assertEqual(other["providers"][1]["local"], "connect")
        self.change("claude", "disconnect")
        self.assertEqual(self.catalog()["providers"][1]["state"], "setup")

    def test_global_codex_instructions_are_screened_without_logging_content(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, BISIM_PRIVATE_MARKERS="fixture-private"),
        ):
            home = Path(folder)
            (home / "AGENTS.md").write_text("Use concise explanations.")
            auto_agents.rooms.screen_codex_instructions(home)
            (home / "AGENTS.override.md").write_text("fixture-private")
            with self.assertRaises(AgentError) as refused:
                auto_agents.rooms.screen_codex_instructions(home)
            self.assertNotIn("fixture-private", str(refused.exception))

    def test_only_explicit_sign_in_starts_official_login(self):
        self.binary.return_value = "synthetic"
        for name, args in (("claude", ["auth", "login", "--claudeai"]), ("codex", ["login"])):
            with patch.object(subprocess, "run") as run:
                self.change(name)
            command, kwargs = run.call_args
            self.assertEqual(command[0], ["synthetic", *args])
            self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
            self.assertNotIn("ANTHROPIC_API_KEY", kwargs["env"])
            with patch.object(subprocess, "run") as run:
                self.change(name, "disconnect")
                self.change(name, "enable")
                run.assert_not_called()

    def test_native_catalog_auth_and_efforts_are_account_bound(self):
        self.binary.return_value = "synthetic"
        profile = {
            "authMethod": "claude.ai",
            "loggedIn": True,
            "apiProvider": "firstParty",
            "email": "synthetic-identity",
            "subscriptionType": "test",
        }
        entry = {
            "value": "default",
            "resolvedModel": "claude-sonnet-5-6",
            "supportsEffort": True,
            "supportedEffortLevels": ["low", "high", "invalid"],
            "description": "private",
        }
        init = {
            "type": "control_response",
            "response": {
                "request_id": "catalog",
                "response": {
                    "account": {"subscriptionType": "test", "apiProvider": "firstParty"},
                    "models": [
                        entry,
                        dict(entry, value="sonnet"),
                        dict(entry, resolvedModel="invalid"),
                    ],
                },
            },
        }

        def answer(args, **opts):
            self.assertNotIn("ANTHROPIC_API_KEY", opts["env"])
            self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", opts["env"])
            if "status" in args:
                result = profile
            else:
                self.assertEqual(json.loads(opts["input"])["request"], {"subtype": "initialize"})
                result = init
            return SimpleNamespace(returncode=0, stdout=json.dumps(result).encode())

        models = {
            "identity": "synthetic-identity",
            "data": [
                {
                    "model": "gpt-test",
                    "isDefault": True,
                    "supportedReasoningEfforts": [{"reasoningEffort": "low"}],
                }
            ],
        }

        class Resolve:
            def automatic(self, data):
                if data["action"] == "recheck":
                    return auto_agents.unchanged(data["plan"], tries=1)
                return auto_agents.resolve(data["settings"])

        with (
            patch.dict(
                os.environ,
                ANTHROPIC_API_KEY="ignored",
                CLAUDE_CODE_OAUTH_TOKEN="ignored",
                OPENAI_API_KEY="ignored",
            ),
            patch.object(auto_agents.rooms, "worker", return_value=["synthetic"]),
            patch.object(auto_providers, "_query", return_value="1.2.3"),
            patch.object(auto_providers.session, "_signed_in", return_value=True),
            patch.object(auto_providers.session, "_codex_catalog", return_value=models),
            patch.object(subprocess, "run", side_effect=answer),
        ):
            catalog = self.catalog()
            self.assertEqual([p["connection"] for p in catalog["providers"]], ["local", "local"])
            self.assertNotIn("synthetic-identity", json.dumps(catalog))
            self.assertNotIn("_binding", json.dumps(catalog))
            row = catalog["providers"][1]
            self.assertEqual(len(row["models"]), 1)
            self.assertEqual(row["models"][0]["efforts"], ["low", "high"])
            data = {
                "action": "start",
                "settings": {
                    "provider": "claude",
                    "effort": "low",
                    "catalog_revision": catalog["catalog_revision"],
                },
            }
            plan = self.accounts.request(Resolve(), data)
            self.assertEqual(plan["roles"]["reviewer"]["model"], "claude-sonnet-5-6")
            recheck = {"action": "recheck", "plan": plan}
            self.assertTrue(self.accounts.request(Resolve(), recheck))
            profile["email"] = "another-account"
            self.assertFalse(self.accounts.request(Resolve(), recheck))
            with self.assertRaisesRegex(AgentError, "changed"):
                self.accounts.request(Resolve(), data)
            profile["authMethod"] = "api_key"
            self.assertEqual(self.catalog()["providers"][1]["models"], [])
            self.change("codex", "disconnect")
            self.assertEqual(self.catalog()["providers"][0]["local"], "enable")
            self.change("codex", "enable")
            self.assertEqual(self.catalog()["providers"][0]["local"], "disconnect")
        self.assertFalse(auto_providers.adapter("claude").configured())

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

        with patch.object(local_accounts, "login") as login:
            self.change("codex", "enable")
            login.assert_not_called()
            original = local_accounts.profile("codex")
            self.accounts.request(Queue(), {"action": "start"})
            self.assertTrue(started.wait(3))
            self.change("codex", "disconnect")
            proceed.set()
            self.assertTrue(finished.wait(3))
            self.assertEqual(observed, [original])

    def test_failure_cancel_and_managed_accounts(self):
        with patch.object(local_accounts, "ask_key", side_effect=[None, "invalid"]):
            self.assertEqual(self.change("claude", "api"), {"changed": False})
            with self.assertRaises(AgentError):
                self.change("claude", "api")
        self.binary.return_value = "synthetic"
        with (
            patch.object(subprocess, "run", side_effect=OSError("private")),
            self.assertRaisesRegex(AgentError, "^Sign-in did not finish"),
        ):
            self.change("codex")
        self.assertEqual(set(self.accounts.values), {"salt"})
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
        body = {"provider": "claude", "action": "api"}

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
