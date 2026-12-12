"""Opt-in acceptance with real client binaries, synthetic model turns and real checkout runs."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path

import live_claude
import live_codex
from live_dialogue import Dialogue, ModelServer, wholesale_decisions

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = "4968138"
CANDIDATE = "1c9ef49"


def isolated_environment(base: Path) -> dict:
    home = base / "home"
    home.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "PATHEXT",
            "COMSPEC",
            "SYSTEMROOT",
            "WINDIR",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "SYSTEMDRIVE",
            "NUMBER_OF_PROCESSORS",
            "PROCESSOR_ARCHITECTURE",
            "LANG",
            "LC_ALL",
        }
    }
    env.update(
        PATH=os.pathsep.join((str(Path(sys.executable).parent), os.environ["PATH"])),
        HOME=str(home),
        USERPROFILE=str(home),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        DISABLE_AUTOUPDATER="1",
        PYTHONUTF8="1",
    )
    for key, folder in {
        "APPDATA": "roaming",
        "LOCALAPPDATA": "local",
        "XDG_STATE_HOME": "state",
        "CLAUDE_CONFIG_DIR": "claude",
        "CODEX_HOME": "codex",
        "BISIM_STATE_HOME": "private",
        "TEMP": "temp",
        "TMP": "temp",
        "TMPDIR": "temp",
    }.items():
        path = home / folder
        path.mkdir(exist_ok=True, mode=0o700)
        env[key] = str(path)
    return env


class ModelServerTests(unittest.TestCase):
    def test_disconnect_is_quiet_but_handler_errors_still_fail_the_test(self):
        diagnostics = io.StringIO()
        with redirect_stderr(diagnostics):
            for error in (ConnectionResetError, ValueError):
                with ModelServer(("127.0.0.1", 0), None) as server:
                    try:
                        raise error("private fixture value")
                    except error:
                        server.handle_error(None, None)
                    self.assertEqual(server.failed, error is ValueError)
        self.assertEqual(diagnostics.getvalue(), "")


@unittest.skipUnless(os.getenv("BISIM_CLIENT_E2E") == "1", "requires installed clients and Docker")
class ClientTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "checkout"
        self.env = isolated_environment(base)
        self.exe = shutil.which("bisim", path=self.env["PATH"])
        self.assertTrue(self.exe, "Install the agents extra into the active virtual environment.")
        clone = subprocess.run(
            ["git", "clone", "--quiet", "--no-hardlinks", str(ROOT), str(self.root)],
            cwd=base,
            env=self.env,
            capture_output=True,
            check=False,
            timeout=45,
        )
        self.assertEqual(clone.returncode, 0, "Unable to clone the local pilot history.")
        self.call("init", "--reference", REFERENCE, "--candidate", CANDIDATE, "--write")

    def call(self, *args, code=0):
        proc = subprocess.run(
            [self.exe, *args, "--json"],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            timeout=90,
            check=False,
        )
        self.assertEqual(proc.stderr, b"", "Unexpected CLI diagnostics")
        result = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, code, result.get("error") or args[0])
        self.assertNotIn(str(self.root), str(result))
        return result

    def wait(self, run_id):
        deadline = time.monotonic() + 225
        while time.monotonic() < deadline:
            row = self.call("inspect", run_id)
            if row["exit_code"] is not None:
                return row
            time.sleep(1)
        self.fail("The independent project worker did not finish.")

    def worker(self, client):
        process = subprocess.Popen(
            [self.exe, "worker", client],
            cwd=self.root,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
        )

        def stop():
            if process.poll() is None:
                self.call("revoke", client, "--confirm")
                process.wait(timeout=45)

        self.addCleanup(stop)
        for _ in range(5):
            self.assertIsNone(process.poll(), "The worker stopped before registration.")
            report = self.call("doctor", "--client", client)
            if report["worker_ready"]:
                return process, report
        self.fail("The client could not discover the worker.")

    def incompatible(self, client, engine):
        # Exercise the installed server with an unsupported request before
        # allowing real clients to negotiate their own protocol revisions.
        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": "2099-01-01",
                    "io.modelcontextprotocol/clientCapabilities": {},
                },
                "name": "start_comparison",
                "arguments": {"flows": ["wholesale"], "request_id": "incompatible"},
            },
        }
        proc = subprocess.run(
            [self.exe, "mcp", "--client", client, "--engine", engine],
            input=json.dumps(request).encode() + b"\n",
            env=self.env,
            cwd=self.root,
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout)["error"]["code"], -32022)
        self.assertEqual(self.call("list")["runs"], [])

    def scenario(self, client, session):
        def tool(name, **args):
            found, value = session(self.root, self.env, name, args)
            self.assertIn(name, found)
            self.assertNotIn("error", value, name)
            return value

        def install(method):
            preview = self.call("connect", client, method)
            self.assertEqual(preview["action"], "install")
            self.assertFalse(preview["confirmed"])
            for expected in ("install", "unchanged"):
                result = self.call("connect", client, method, "--confirm")
                self.assertEqual(result["action"], expected)

        self.assertEqual(self.call("doctor", "--client", client, code=3)["status"], "absent")
        install("skill")
        install("mcp")
        worker, report = self.worker(client)
        self.assertTrue(report["verified_call"])
        self.assertTrue(report["skill_installed"])
        self.assertTrue(report["client_version"])
        self.incompatible(client, report["engine"])
        capabilities = tool("get_capabilities")
        self.assertEqual(sorted(capabilities["permissions"]), report["tools"])
        self.assertEqual(len(tool("list_flows")["flows"]), 2)

        request = {"flows": ["wholesale"], "request_id": "wholesale-checkout"}
        _, denial = session(self.root, self.env, "start_comparison", request, deny=True)
        self.assertEqual(denial, {"error": "permission_denied"})
        self.assertEqual(self.call("list")["runs"], [])
        found, receipt = session(self.root, self.env, "start_comparison", request, skill=True)
        self.assertEqual(sorted(found), report["tools"])
        self.assertIn("run_id", receipt, receipt.get("error"))
        first = receipt["run_id"]
        self.assertIsNone(
            self.call("inspect", first)["exit_code"], "Client must close during a run."
        )
        self.assertEqual(tool("list_runs")["runs"][0]["run_id"], first)
        self.assertEqual(tool("start_comparison", **request)["run_id"], first)
        self.assertEqual(len(self.call("list")["runs"]), 1)

        saved = self.wait(first)
        self.assertEqual(saved["exit_code"], 1, saved["result"].get("reason"))
        status = tool("get_status", run_id=first)
        self.assertEqual(status["verdict"], "regression")
        self.assertEqual(status["events"][-1]["stage"], "finished")
        self.assertEqual(status["coverage"]["omitted"], ["retail"])
        explanation = tool("explain_difference", run_id=first, flow="wholesale")
        expected = {"step": "Save", "field": "amount", "expected": 9000, "actual": 10000}
        self.assertEqual(explanation["first_difference"], expected)
        self.assertEqual(status["first_difference"], saved["result"]["first_difference"])
        self.assertTrue(explanation["screenshots_match"])
        repeat = tool("repeat_comparison", run_id=first, request_id="repeat-checkout")
        self.assertEqual(repeat["parent_id"], first)
        repeated = self.wait(repeat["run_id"])
        self.assertEqual(repeated["result"]["first_difference"], expected)
        cancellation = tool("start_comparison", flows=["retail"], request_id="cancel-control")
        for _ in range(2):
            tool("cancel_comparison", run_id=cancellation["run_id"])
        self.assertEqual(self.wait(cancellation["run_id"])["exit_code"], 5)

        self.call("connect", client, "mcp", "--read-only", "--confirm")
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertEqual(tool("get_status", run_id=first)["first_difference"], expected)
        limited, _ = session(self.root, self.env, None, {})
        self.assertNotIn("start_comparison", limited)
        self.call("revoke", client, "--confirm")
        self.assertEqual(
            self.call("doctor", "--client", client, code=3)["status"], "awaiting_approval"
        )
        tools, withheld = session(self.root, self.env, "get_status", {"run_id": first})
        self.assertFalse(tools)
        self.assertNotIn("first_difference", withheld)

        # Change the migration under review. A new grant starts with no agent
        # history, while the operator retains access to the first comparison.
        fixed = client == "codex"
        candidate = "9944233" if fixed else "bf82756"
        self.call("init", "--reference", REFERENCE, "--candidate", candidate, "--write")
        self.call("connect", client, "mcp", "--confirm")
        replacement, _ = self.worker(client)
        self.assertEqual(tool("list_runs")["runs"], [])
        _, denied = session(self.root, self.env, "get_status", {"run_id": first})
        self.assertIn("error", denied)
        flows = ["wholesale", "retail"] if fixed else ["wholesale"]
        check = tool("start_comparison", flows=flows, request_id="wholesale-checkout")
        self.assertNotEqual(check["run_id"], first)
        trial = self.wait(check["run_id"])
        actual = tool("get_status", run_id=trial["id"])
        if fixed:
            self.assertEqual(actual["verdict"], "pass")
            self.assertEqual(
                actual["coverage"], {"complete": True, "unfinished": [], "omitted": []}
            )
            self.assertEqual(
                [
                    case["evidence"]["candidate"]["orders"][0]["amount"]
                    for case in trial["result"]["cases"]
                ],
                [9000, 10000],
            )
        else:
            self.assertEqual(actual["verdict"], "regression")
            self.assertEqual(
                actual["first_difference"],
                {"step": "Save", "field": "count", "expected": 1, "actual": 2},
            )
            self.assertTrue(trial["result"]["cases"][0]["screenshots_match"])
            observed = tool("explain_difference", run_id=trial["id"], flow="wholesale")[
                "observations"
            ]
            self.assertEqual(observed["candidate"]["order_count"], 2)
            self.assertIsNone(observed["candidate"]["stored_amount"])
        for method in ("mcp", "skill"):
            self.call("disconnect", client, method, "--confirm")
        self.assertEqual(replacement.wait(timeout=15), 0)
        self.assertFalse(session(self.root, self.env, None, {})[0])
        self.assertEqual(self.call("inspect", first), saved)
        standalone = self.call("compare", "--candidate", CANDIDATE, "--flow", "wholesale", code=1)
        self.assertEqual(standalone["result"]["first_difference"], expected)
        report.update(
            native_skill=True,
            recovered=True,
            deduplicated=True,
            repeated=True,
            denied=True,
            revoked=True,
            cancelled=True,
            disconnected=True,
            standalone=True,
            first_difference=expected,
            incompatible_rejected=True,
            fresh_grant_isolated=True,
            additional_case="fixed and retail" if fixed else "duplicate order",
            model="local scripted response",
        )
        if output := os.getenv("BISIM_DIAGNOSTICS"):
            target = Path(output).resolve()
            self.assertFalse(target.is_relative_to(ROOT))
            target.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = target / f"{client}.json"
            with path.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, indent=2)

    def test_codex(self):
        self.scenario("codex", live_codex.session)

    def test_claude(self):
        self.scenario("claude", live_claude.session)

    def dialogue(self, client, session, decide):
        self.call("init", "--reference", REFERENCE, "--candidate", "6e4c39e", "--write")
        for method in ("skill", "mcp"):
            self.call("connect", client, method, "--confirm")
        self.worker(client)
        turn = Dialogue(decide)
        _, result = session(self.root, self.env, None, {}, skill=True, dialogue=turn)
        runs = self.call("list")["runs"]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["exit_code"], 1)
        self.assertIn(runs[0]["id"], result["answer"])
        for term in ("Save", "USD 90", "USD 100", "retail"):
            self.assertIn(term, result["answer"])
        self.assertEqual(sum(tool == "start_comparison" for tool, _ in turn.calls), 1)
        self.assertEqual(turn.calls[-1][0], "explain_difference")
        return result

    def test_codex_single_prompt(self):
        self.dialogue("codex", live_codex.session, wholesale_decisions().send)

    def test_claude_single_prompt(self):
        self.dialogue("claude", live_claude.session, wholesale_decisions().send)
