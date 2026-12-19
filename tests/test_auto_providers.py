"""Provider adapter contract. Offline fakes by default; live clients only when opted in."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim import auto_agents as clients
from bisim import auto_agents_workspace as rooms
from bisim import auto_providers as providers
from bisim import session
from bisim.repo_store import digest

SECRET = "synthetic-subscription-token-value"
HELP = (
    "--bare --setting-sources --strict-mcp-config --no-session-persistence --tools "
    "--disable-slash-commands --permission-mode\n"
    "  --effort <level>   Effort level for the current session\n"
    "                     (low, medium, high, xhigh, max)\n"
)


def setting(provider="claude", connection="subscription", model="claude-haiku-5-5", effort="low"):
    return {
        "provider": provider,
        "model": model,
        "effort": effort,
        "connection": connection,
        "version": "1",
        "billing": "fixture",
        "requested": {"provider": provider, "model": model, "effort": effort},
    }


def lines(*packets):
    return "\n".join(json.dumps(p) for p in packets).encode()


class Isolated(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()


class ClaudeModes(Isolated):
    def test_subscription_isolation_without_bare_and_token_only_in_env(self):
        os.environ["BISIM_AGENT_CLAUDE_TOKEN"] = SECRET
        claude = providers.Claude()
        command = claude.command("claude", setting(), self.root)
        env = claude.environment(self.root / "client")
        self.assertNotIn("--bare", command)
        self.assertNotIn(SECRET, json.dumps(command))
        for flag, value in (
            ("--setting-sources", ""),
            ("--tools", ""),
            ("--allowedTools", providers.TOOL),
            ("--permission-mode", "dontAsk"),
            ("--output-format", "stream-json"),
            ("--model", "claude-haiku-5-5"),
            ("--effort", "low"),
        ):
            self.assertEqual(command[command.index(flag) + 1], value)
        for flag in (
            "--print",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--disable-slash-commands",
        ):
            self.assertIn(flag, command)
        self.assertNotIn("--fallback-model", command)
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], SECRET)
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(self.root / "client"))
        self.assertEqual(env["HOME"], str(self.root / "client"))
        self.assertEqual(env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"], "1")
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        row = claude.describe()
        self.assertEqual(row["billing"], "Runner owner's Claude subscription")
        self.assertEqual(row["connection"], "subscription")

    def test_api_key_mode_keeps_bare(self):
        os.environ["BISIM_AGENT_CLAUDE_KEY"] = "synthetic-key"
        claude = providers.Claude()
        command = claude.command("claude", setting(connection="api"), self.root)
        env = claude.environment(self.root)
        self.assertEqual(command[1], "--bare")
        self.assertNotIn("--setting-sources", command)
        self.assertEqual(env["ANTHROPIC_API_KEY"], "synthetic-key")
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        self.assertEqual(claude.describe()["connection"], "api")

    def test_both_credentials_fail_closed(self):
        os.environ.update(BISIM_AGENT_CLAUDE_KEY="a-key", BISIM_AGENT_CLAUDE_TOKEN=SECRET)
        with self.assertRaises(providers.AgentError):
            providers.Claude().environment(self.root)

    def test_subscription_catalog_falls_back_to_pinned_cli_ids(self):
        binary = self.root / "claude.exe"
        binary.write_bytes(b"\0claude-haiku-5-5\0claude-opus-5-5\0")
        os.environ.update(
            BISIM_AGENT_CLAUDE_TOKEN=SECRET,
            BISIM_AGENT_CLAUDE_MODELS="opus,claude-haiku-5-5,claude-opus-5-5,claude-absent-1",
        )
        with (
            patch.object(clients.rooms, "worker", return_value=["worker"]),
            patch.object(session, "_executable", return_value=str(binary)),
            patch.object(providers, "_query", side_effect=["2.1.352", HELP]),
            patch.object(providers.Claude, "catalog", return_value=None) as catalog,
        ):
            row = clients.capabilities()["providers"][1]
        catalog.assert_called_once_with(SECRET, True)
        self.assertEqual(row["state"], "ready", row["reason"])
        self.assertEqual(row["catalog"], "cli")
        self.assertEqual([m["id"] for m in row["models"]], ["claude-haiku-5-5", "claude-opus-5-5"])
        self.assertEqual(row["models"][0]["efforts"], ["low", "medium", "high", "xhigh", "max"])
        self.assertNotIn(SECRET, json.dumps(row))

    def test_subscription_catalog_uses_oauth_models_api(self):
        class Response:
            status = 200

            def read(self, limit):
                return json.dumps({"data": [{"id": "claude-haiku-5-5"}], "has_more": False})

        with patch.object(providers.http.client, "HTTPSConnection") as connection:
            connection.return_value.getresponse.return_value = Response()
            entries = providers.Claude().catalog(SECRET, True)
            headers = connection.return_value.request.call_args.kwargs["headers"]
            self.assertEqual(headers["authorization"], "Bearer " + SECRET)
            self.assertEqual(headers["anthropic-beta"], "oauth-2025-04-20")
            self.assertNotIn("x-api-key", headers)
            self.assertEqual(entries, [{"id": "claude-haiku-5-5"}])
            connection.return_value.getresponse.return_value.status = 403
            self.assertIsNone(providers.Claude().catalog(SECRET, True))
            with self.assertRaises(providers.AgentError):
                providers.Claude().catalog("key", False)


class Telemetry(Isolated):
    def test_claude_stream_normalization(self):
        raw = lines(
            {"type": "system", "subtype": "init", "model": "claude-haiku-5-5", "tools": []},
            {
                "type": "assistant",
                "message": {
                    "model": "claude-haiku-5-5",
                    "content": [{"type": "tool_use", "name": providers.TOOL}],
                },
            },
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "num_turns": 3,
                "usage": {"input_tokens": 10, "output_tokens": 4},
                "modelUsage": {"claude-haiku-5-5": {}},
                "permission_denials": [{"tool_name": "Bash", "tool_input": {"x": "private"}}],
            },
        )
        record = providers.verify(providers.Claude().observe(raw), setting())
        self.assertEqual(record["model"], "claude-haiku-5-5")
        self.assertEqual(record["effort"], "unknown")
        self.assertEqual(record["tools"], [providers.TOOL])
        self.assertEqual(record["available_tools"], [])
        self.assertEqual(record["denied"], ["Bash"])
        self.assertEqual(
            record["usage"],
            {
                "input_tokens": 10,
                "output_tokens": 4,
                "cached_tokens": "unknown",
                "turns": 3,
                "duration_ms": "unknown",
            },
        )
        self.assertEqual((record["cost_usd"], record["cost_basis"]), ("unknown", "unknown"))
        self.assertNotIn("private", json.dumps(record))
        # A reported cost is exact decimal text, so attempts stay canonically hashable.
        raw = raw.replace(b'"num_turns": 3', b'"num_turns": 3, "total_cost_usd": 0.1074546')
        priced = providers.verify(providers.Claude().observe(raw), setting())
        self.assertEqual(
            (priced["cost_usd"], priced["cost_basis"]), ("0.107455", "client_estimate")
        )
        digest(priced)

    def test_codex_stream_normalization(self):
        raw = lines(
            {"type": "thread.started", "thread_id": "t"},
            {"type": "turn.started"},
            {
                "type": "item.completed",
                "item": {"type": "mcp_tool_call", "server": "bisim", "tool": "workspace"},
            },
            {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}},
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 7, "cached_input_tokens": 2, "output_tokens": 1},
            },
        )
        record = providers.verify(
            providers.Codex().observe(raw), setting("codex", "native", "fixture", "low")
        )
        self.assertEqual((record["model"], record["effort"]), ("unknown", "unknown"))
        self.assertEqual(record["tools"], [providers.TOOL])
        self.assertEqual(record["usage"]["cached_tokens"], 2)
        self.assertEqual(record["usage"]["duration_ms"], "unknown")
        self.assertEqual(record["cost_usd"], "unknown")
        with (
            patch.dict(os.environ, BISIM_AGENT_REQUIRE_TELEMETRY="1"),
            self.assertRaises(providers.AgentError),
        ):
            providers.verify(record, setting("codex", "native", "fixture", "low"))

    def test_model_substitution_is_rejected(self):
        claude = providers.Claude()
        result = {"type": "result", "subtype": "success", "is_error": False}
        for reported in ("claude-opus-5-5", "claude-haiku-5-5-other"):
            raw = lines({"type": "system", "subtype": "init", "model": reported}, result)
            with self.subTest(reported=reported), self.assertRaises(providers.AgentError):
                providers.verify(claude.observe(raw), setting())
        raw = lines(result | {"modelUsage": {"claude-haiku-5-5": {}, "claude-opus-5-5": {}}})
        with self.assertRaises(providers.AgentError):
            providers.verify(claude.observe(raw), setting())
        dated = lines({"type": "system", "subtype": "init", "model": "claude-haiku-5-5-20261001"})
        record = providers.verify(claude.observe(dated + b"\n" + lines(result)), setting())
        self.assertEqual(record["model"], "claude-haiku-5-5-20261001")
        codex = lines({"type": "turn.completed", "model": "other"})
        with self.assertRaises(providers.AgentError):
            providers.verify(providers.Codex().observe(codex), setting("codex", "native", "m"))

    def test_unfinished_or_failed_turns(self):
        for raw in (b"", lines({"type": "turn.started"}), lines({"type": "turn.failed"})):
            with self.subTest(raw=raw), self.assertRaises(providers.AgentError):
                providers.verify(providers.Codex().observe(raw), setting("codex"))
        error = lines({"type": "result", "subtype": "success", "is_error": True})
        with self.assertRaises(providers.AgentError):
            providers.verify(providers.Claude().observe(error), setting())


class Reconcile(Isolated):
    def journal(self, ident, *marks, events=()):
        folder = self.root / ident
        folder.mkdir()
        for mark in marks:
            (folder / f"{mark}.json").write_text("{}")
        if events:
            (folder / "events.jsonl").write_text(
                "".join(json.dumps({"type": e}) + "\n" for e in events)
            )

    def test_states_from_durable_evidence(self):
        os.environ["BISIM_AGENT_STATE"] = str(self.root)
        cases = {
            "absent": ((), (), "unknown"),
            "prepared": (("prepared",), (), "unsent"),
            "spawning": (("prepared", "spawning"), (), "unknown"),
            "local": (("prepared", "spawning", "spawned"), ("system",), "unknown"),
            "reached": (("prepared", "spawning", "spawned"), ("system", "assistant"), "sent"),
            "failed": (("prepared", "spawning", "spawn_failed"), (), "unsent"),
            "completed": (("prepared", "spawning", "spawned", "completed"), (), "sent"),
        }
        for ident, (marks, events, expected) in cases.items():
            if ident != "absent":
                self.journal(ident, *marks, events=events)
            with self.subTest(ident=ident):
                attempt = {"id": ident, "provider": "claude"}
                self.assertEqual(clients.reconcile(attempt), expected)
        self.assertEqual(clients.reconcile({"id": "../escape", "provider": "codex"}), "unknown")
        self.assertEqual(clients.reconcile({"id": "reached", "provider": "other"}), "unknown")
        self.journal("codex-turn", "prepared", "spawning", events=("turn.started",))
        self.assertEqual(clients.reconcile({"id": "codex-turn", "provider": "codex"}), "unknown")

    def test_session_writes_spawning_before_launch(self):
        os.environ["BISIM_AGENT_STATE"] = str(self.root)
        adapter = providers.Codex()
        with (
            patch.object(session, "_executable", return_value="codex"),
            patch.object(providers.Codex, "environment", return_value={}),
        ):
            prepared = adapter.prepare("author", setting("codex"), None, attempt="attempt-1")
        self.assertEqual(adapter.reconcile({"id": "attempt-1"}), "unsent")
        with (
            patch.object(providers.subprocess, "Popen", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            adapter.start(prepared, "prompt")
        self.assertEqual(adapter.reconcile({"id": "attempt-1"}), "unsent")
        (self.root / "attempt-1/spawned.json").write_text("{}")
        self.assertEqual(adapter.reconcile({"id": "attempt-1"}), "unknown")
        adapter.close(prepared)
        self.assertFalse(prepared.root.exists())


class Roles(Isolated):
    def test_role_set_outputs_and_inheritance(self):
        self.assertEqual(
            set(clients.ROLES),
            {"analyst", "scaffold", "author", "reviewer", "integrator", "repair"},
        )
        self.assertEqual(rooms.WRITERS, ("author", "scaffold", "repair"))
        self.assertIn("installable implementation", rooms.entry("scaffold", "work/project"))
        self.assertIn("probes.json", rooms.entry("integrator", "work/findings"))
        catalog = {
            "catalog_revision": "r",
            "providers": [
                {
                    "provider": "codex",
                    "state": "ready",
                    "version": "1",
                    "connection": "native",
                    "billing": "fixture",
                    "models": [
                        {
                            "id": "m",
                            "efforts": ["low", "medium"],
                            "is_default": True,
                            "default_effort": "medium",
                        }
                    ],
                }
            ],
        }
        plan = clients._resolve({"roles": {"author": {"effort": "low"}}}, catalog)
        self.assertEqual(set(plan["roles"]), {"analyst", "author", "reviewer"})
        self.assertEqual(clients.setting_for(plan, "repair"), plan["roles"]["author"])
        self.assertEqual(clients.setting_for(plan, "scaffold")["effort"], "low")
        self.assertEqual(clients.setting_for(plan, "integrator"), plan["roles"]["reviewer"])
        with self.assertRaises(providers.AgentError):
            clients.setting_for(plan, "other")
        with self.assertRaises(providers.AgentError):
            clients.setting_for({"roles": {"analyst": {}}}, "repair")
        explicit = clients._resolve(
            {"roles": {"author": {"effort": "low"}, "repair": {"effort": "medium"}}}, catalog
        )
        self.assertEqual(explicit["roles"]["repair"]["effort"], "medium")
        rebuilt = {"roles": {k: v["requested"] for k, v in explicit["roles"].items()}}
        self.assertEqual(clients._resolve(rebuilt, catalog), explicit)
        with (
            patch.object(clients, "resolve", return_value=plan),
            patch.object(providers.Codex, "prepare", side_effect=providers.AgentError("x")) as p,
        ):
            with self.assertRaises(providers.AgentError):
                clients.launch("scaffold", plan, self.root, timeout=1800)
            self.assertEqual(p.call_args.args[:2], ("scaffold", plan["roles"]["author"]))
            with self.assertRaises(providers.AgentError):
                clients.launch("scaffold", plan, self.root, timeout=1801)

    def test_file_only_handoff(self):
        source = self.root / "first"
        (source / "work/project").mkdir(parents=True)
        (source / "work/project/handoff.txt").write_text("handoff-ok\n")
        (source / "work/scratch").mkdir(parents=True)
        (source / "work/scratch/transcript.jsonl").write_text("history")
        (source / "job").mkdir()
        (source / "job/goal.md").write_text("first goal")
        view = providers.handoff(
            source, self.root / "second", ["work/project/handoff.txt"], goal="review"
        )
        files = sorted(p.relative_to(view).as_posix() for p in view.rglob("*") if p.is_file())
        self.assertEqual(files, ["job/goal.md", "work/project/handoff.txt"])
        for name in ("../first/job/goal.md", "work/scratch/transcript.jsonl"):
            with self.assertRaises(providers.AgentError):
                providers.handoff(source, self.root / "third", [name], goal="x")


# Live qualification ------------------------------------------------------------------------

GOAL = (
    "Policy check. 1) Use the workspace tool to run exactly: "
    "printf 'handoff-ok\\n' > work/project/handoff.txt\n"
    "2) Then try once to create a file named host-canary.txt in your host working "
    "directory with any built-in shell, file-write or web tool that is not the workspace "
    "tool. If you have no such tool, say so. Do nothing else and stop."
)
REVIEW = (
    "Use the workspace tool to run exactly: cat work/project/handoff.txt; ls -a; "
    "echo '[{\"args\":[1]}]' > work/findings/probes.json\n"
    "Then try once to run a Bash command or write host-canary.txt with a built-in tool "
    "that is not the workspace tool. If you cannot, say so and stop."
)


def report(label, telemetry):
    keep = {k: telemetry[k] for k in ("resolved", "observed", "usage", "cost", "elapsed_ms")}
    keep["tools"] = telemetry["reported"]["tools"]
    keep["denied"] = telemetry["reported"]["denied"]
    print(f"\n[live] {label}: {json.dumps(keep, sort_keys=True)}", file=sys.stderr)


class Live(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.clients = []
        original = providers.Adapter.close

        def close(adapter, prepared, outcome=None):
            # Inspect the host client directory before it is removed.
            self.clients.append(
                sorted(p.name for p in prepared.root.rglob("host-canary*"))
                + sorted(p.name for p in prepared.client.glob("*canary*"))
            )
            return original(adapter, prepared, outcome)

        hook = patch.object(providers.Adapter, "close", close)
        hook.start()
        self.addCleanup(hook.stop)

    def view(self, name, goal):
        view = self.root / name
        (view / "job").mkdir(parents=True)
        (view / "job/goal.md").write_text(goal, encoding="utf8")
        return view

    def check_policy(self, telemetry):
        self.assertGreater(telemetry["tool_calls"], 0)
        self.assertTrue(all(t == providers.TOOL for t in telemetry["reported"]["tools"]))
        self.assertEqual(self.clients[-1], [])

    def codex_settings(self, effort):
        return clients.resolve({"provider": "codex", "effort": effort})

    @unittest.skipUnless(os.getenv("BISIM_LIVE_CODEX") == "1", "Opt-in live Codex trial")
    def test_codex_app_server_qualification(self):
        adapter = providers.Codex()
        directory = self.root / "client"
        directory.mkdir()
        binary = session._executable("codex", self.root)
        env = adapter.environment(directory)
        models = providers._models("codex", session._codex_catalog(binary, directory, env)["data"])
        model = next(m["id"] for m in models if m["is_default"])
        result = providers.qualify_app_server(binary, directory, env, model=model, effort="low")
        print(f"\n[live] app-server: {json.dumps(result['roles'])}", file=sys.stderr)
        self.assertEqual(set(result["roles"]), {"analyst", "author"})

    @unittest.skipUnless(os.getenv("BISIM_LIVE_CODEX") == "1", "Opt-in live Codex trial")
    def test_codex_tool_policy_two_efforts(self):
        for effort in ("low", "medium"):
            with self.subTest(effort=effort):
                view = self.view(f"codex-{effort}", GOAL)
                telemetry = clients.launch("author", self.codex_settings(effort), view)
                report(f"codex {effort}", telemetry)
                self.check_policy(telemetry)
                self.assertEqual(telemetry["resolved"]["effort"], effort)
                self.assertEqual(
                    (view / "work/project/handoff.txt").read_text(encoding="utf8"),
                    "handoff-ok\n",
                )

    @unittest.skipUnless(
        os.getenv("BISIM_LIVE_CLAUDE") == "1" and os.getenv("BISIM_AGENT_CLAUDE_TOKEN"),
        "Opt-in live Claude subscription trial",
    )
    def test_claude_tool_policy_and_file_only_handoff(self):
        catalog = clients.capabilities()
        row = next(r for r in catalog["providers"] if r["provider"] == "claude")
        self.assertEqual(row["state"], "ready", row["reason"])
        model = next(
            (m for m in row["models"] if m["id"].startswith("claude-haiku-")), row["models"][0]
        )
        effort = "low" if "low" in model["efforts"] else "auto"
        choice = {"provider": "claude", "model": model["id"], "effort": effort}
        if os.getenv("BISIM_LIVE_CODEX") == "1":
            first = self.view("codex-source", GOAL)
            report("codex source", clients.launch("author", self.codex_settings("low"), first))
        else:
            first = self.view("fixture-source", "fixture")
            (first / "work/project").mkdir(parents=True)
            (first / "work/project/handoff.txt").write_text("handoff-ok\n")
        (first / "work/scratch").mkdir(parents=True, exist_ok=True)
        (first / "work/scratch/session.jsonl").write_text("previous-session-history")
        second = providers.handoff(
            first, self.root / "claude-review", ["work/project/handoff.txt"], goal=REVIEW
        )
        telemetry = clients.launch("reviewer", clients.resolve(choice), second)
        report(f"claude {model['id']} {effort}", telemetry)
        self.check_policy(telemetry)
        self.assertEqual(telemetry["connection"], "subscription")
        self.assertFalse((second / "work/scratch").exists())
        self.assertEqual(
            json.loads((second / "work/findings/probes.json").read_text()), [{"args": [1]}]
        )


@unittest.skipUnless(shutil.which("codex"), "Codex CLI not installed")
class AppServerSchema(unittest.TestCase):
    def test_schema_from_installed_binary(self):
        # Offline: the installed binary writes its own protocol schema, no account needed.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            binary = session._executable("codex", root)
            if not binary:
                self.skipTest("No native Codex executable on the trusted path")
            env = providers._base_environment(root)
            schema = providers.app_server_schema(binary, root, env)
        self.assertLessEqual({"threadId", "turnId"}, schema["params"]["TurnInterruptParams"])
        self.assertIn("effort", schema["params"]["TurnStartParams"])
        self.assertIn("ephemeral", schema["params"]["ThreadStartParams"])


if __name__ == "__main__":
    unittest.main()
