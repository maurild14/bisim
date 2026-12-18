"""Scoped manual handoff (V09) and guided plan consistency (V10) with controls."""

import io
import json
import os
import sys
import time
from copy import deepcopy
from unittest.mock import patch

from test_repo import Workspace
from test_repo_auto import SOURCE, TARGET, shipping

from bisim import repo_driver
from bisim.repo_agent import feedback, read, transport
from bisim.repo_profile import equivalent_scope
from bisim.repo_store import Denied, uid


def mcp(key, method, name=None, arguments=None):
    from bisim.protocol import MODERN, PREFIX

    packet = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": {
            "_meta": {
                PREFIX + "protocolVersion": MODERN,
                PREFIX + "clientCapabilities": {},
                PREFIX + "clientInfo": {"name": "test", "version": "1"},
            }
        },
    }
    if name:
        packet["params"].update(name=name, arguments=arguments or {})
    source = io.BytesIO((json.dumps(packet) + "\n").encode())
    sink = io.BytesIO()
    with (
        patch.dict(os.environ, BISIM_REPO_TASK=key),
        patch.object(sys, "stdin", io.TextIOWrapper(source)),
        patch.object(sys, "stdout", io.TextIOWrapper(sink)) as stdout,
    ):
        transport({"action": "mcp"})
        stdout.flush()
        return json.loads(sink.getvalue())


class Handoff(Workspace):
    def setUp(self):
        super().setUp()
        for file in self.source.iterdir():
            file.unlink()
        (self.source / "cli.js").write_text(SOURCE)
        (self.target / "main.py").write_text(TARGET)
        env = patch.dict(
            os.environ,
            BISIM_SOURCE_IMAGE="sha256:" + "1" * 64,
            BISIM_TARGET_IMAGE="sha256:" + "2" * 64,
            BISIM_REPO_RELEASE="3" * 64,
        )
        env.start()
        self.addCleanup(env.stop)

    def issue(self, client="cli"):
        key = self.cli(
            "open", "--mode", "migrate", "--language", "Python", "--source", self.source
        )["id"]
        self.cli("auto", key, "--client", client)
        with patch.object(repo_driver, "observe", shipping):
            capture = self.cli("capture", key, "--confirm")
            self.cli("approve", key, "--digest", capture["digest"], "--confirm")
            run = self.cli("run", key, "--client", client, "--confirm")
        return key, run["task"]

    def proposal(self, view, text="print(1)\n"):
        return {
            "schema": "proposal/v1",
            "base": view["base"],
            "changes": [
                {"path": f, "action": "create", "preimage": None, "content": text}
                for f in view["files"]
            ],
        }

    def test_fresh_cli_author_reads_and_submits_assigned_task_only(self):
        key, task = self.issue()
        with patch.dict(os.environ, BISIM_REPO_TASK=task["id"]):
            view = self.cli("task", "read")
            text = json.dumps(view)
            self.assertNotIn(key, text)
            self.assertNotIn("grant", text)
            self.assertNotIn("101", text)
            receipt = self.cli("task", "submit", stdin=json.dumps(self.proposal(view)))
            self.assertEqual(receipt["schema"], "submission/v1")
            # Approval and unrelated reads are not part of this handoff.
            self.cli("approve", key, "--digest", "0" * 64, "--confirm", code=3)
            self.cli("accept", task["id"], "--digest", "0" * 64, "--confirm", code=3)
        for other in (uid(), key):
            with patch.dict(os.environ, BISIM_REPO_TASK=other):
                self.cli("task", "read", code=3)

    def test_fresh_mcp_author_reads_and_submits_assigned_task_only(self):
        _key, task = self.issue("mcp")
        tools = mcp(task["id"], "tools/list")["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["read_task", "submit_task"])
        view = mcp(task["id"], "tools/call", "read_task")["result"]
        self.assertNotIn("grant", json.dumps(view))
        reading = json.loads(view["content"][0]["text"]) if view.get("content") else None
        files = reading["files"]
        proposal = self.proposal({"base": reading["base"], "files": files})
        sent = mcp(task["id"], "tools/call", "submit_task", proposal)["result"]
        self.assertFalse(sent.get("isError"))
        for name in ("accept", "approve", "read_report"):
            reply = mcp(task["id"], "tools/call", name)
            self.assertTrue("error" in reply or reply["result"].get("isError"))
        reply = mcp(uid(), "tools/call", "read_task")
        self.assertTrue("error" in reply or reply["result"].get("isError"))

    def test_grants_are_audience_bound_and_expire(self):
        _, task = self.issue("cli")
        with patch.dict(os.environ, BISIM_REPO_TASK=task["id"]):
            self.assertEqual(read(task["id"], "cli")["schema"], "author-task/v1")
        with self.assertRaises(Denied):
            read(task["id"], "mcp")
        reply = mcp(task["id"], "tools/call", "read_task")
        self.assertTrue("error" in reply or reply["result"].get("isError"))
        with patch("time.time", return_value=time.time() + 10**7), self.assertRaises(Denied):
            read(task["id"], "cli")

    # V10

    def draft(self, *extra):
        return self.cli(
            "open",
            "--mode",
            "compare",
            "--source",
            self.source,
            "--target",
            self.target,
            "--auto",
            *extra,
        )

    def test_omitted_and_blank_targets_are_equivalent(self):
        omitted = self.cli(
            "open", "--mode", "migrate", "--language", "Python", "--source", self.source, "--auto"
        )
        blank = self.cli(
            "open",
            "--mode",
            "migrate",
            "--language",
            "Python",
            "--source",
            self.source,
            "--target",
            "",
            "--framework",
            "  ",
            "--auto",
        )
        self.assertEqual(omitted["plan"], blank["plan"])
        self.assertEqual(omitted["profile"], blank["profile"])
        self.assertEqual(omitted["target"], blank["target"])
        self.cli("open", "--mode", "compare", "--source", self.source, "--target", "", code=3)

    def test_reimport_preserves_nine_checks_and_ignores_order(self):
        draft = self.draft()
        key = draft["id"]
        with patch.object(repo_driver, "observe", shipping):
            first = self.cli("capture", key, "--confirm")
            self.assertEqual(len(first["capture"]["checks"]), 9)
            plan = deepcopy(first["plan"])
            reordered = deepcopy(plan)
            reordered["operations"][0]["cases"].reverse()
            for case in reordered["operations"][0]["cases"]:
                case["rules"].reverse()
            self.assertTrue(equivalent_scope(plan, reordered))
            path = self.root / "plan.json"
            for document in (plan, reordered):
                path.write_text(json.dumps(document))
                again = self.cli("plan", key, "--import", path)
                self.assertEqual(again["digest"], first["digest"])
                self.assertEqual(again["plan"], first["plan"])
            # A changed expectation is a different plan.
            changed = deepcopy(plan)
            changed["operations"][0]["cases"][0]["rules"][0]["expected"] = "different"
            self.assertFalse(equivalent_scope(plan, changed))
            dropped = deepcopy(plan)
            dropped["operations"][0]["cases"][0]["rules"].pop()
            self.assertFalse(equivalent_scope(plan, dropped))

    def test_unstable_reference_blocks_further_authorship(self):
        ws = {
            "task": {"state": "submitted", "remaining": 2},
            "plan": {"tasks": [{"operations": ["one"]}], "operations": []},
            "attempts": [{}],
        }
        gaps = [{"reason": "no_independent_generation", "side": "R2", "operation": "one"}]
        feedback(ws, {"violations": [{"operation": "one"}], "coverage": {"gaps": gaps}})
        self.assertEqual(ws["reason"], "unstable_reference")
        self.assertEqual(ws["authorship_blocked"], "unstable_reference")
        self.assertNotIn("feedback", ws)
        # Candidate-side generation loss is not a reference problem.
        control = dict(ws, plan=ws["plan"], task={"state": "submitted", "remaining": 2})
        control.pop("authorship_blocked")
        gaps[0]["side"] = "T"
        feedback(control, {"violations": [], "coverage": {"gaps": gaps}})
        self.assertNotEqual(control["reason"], "unstable_reference")

    def test_ambiguous_feedback_is_refused(self):
        def state(operations):
            return {
                "task": {"state": "submitted", "remaining": 2},
                "plan": {
                    "tasks": [{"operations": ["a", "b"]}],
                    "operations": [
                        {"id": o, "cases": [{"id": o + "1", "kind": "control"}]} for o in ("a", "b")
                    ],
                },
                "attempts": [{}],
            }, [{"operation": o, "case": o + "1", "rule": "r"} for o in operations]

        ws, violations = state(["a", "b"])
        feedback(ws, {"violations": violations, "coverage": {"gaps": []}})
        self.assertEqual(ws["reason"], "ambiguous_feedback")
        self.assertNotIn("feedback", ws)
        ws, violations = state(["a"])
        feedback(ws, {"violations": violations, "coverage": {"gaps": []}})
        self.assertEqual(ws["reason"], "repair_required")
        self.assertEqual(ws["feedback"]["operation"], "a")
