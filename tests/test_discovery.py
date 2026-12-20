"""Discovery through public CLI records, private state and the author projection."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from bisim import cli, discovery_reference

MARKER = "private-fixture-marker"
RULE = "one_release_per_loan"


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / MARKER
        self.project.mkdir()
        self.home = self.root / "private"
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)

    def call(self, *args, code=0, stdin=b""):
        stdout, stderr = io.StringIO(), io.StringIO()
        tokens = ["--project", str(self.project), "flow", *map(str, args), "--json"]
        with (
            redirect_stdout(stdout),
            redirect_stderr(stderr),
            patch("sys.stdin", io.TextIOWrapper(io.BytesIO(stdin))),
        ):
            status = cli.main(tokens)
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn(MARKER, stdout.getvalue())
        result = json.loads(stdout.getvalue())
        self.assertEqual(status, code, result.get("error", result.get("reason")))
        self.assertEqual(result["schema_version"], 2)
        return result

    def test_preview_blocked_writes_and_rejected_rule(self):
        with patch.object(discovery_reference, "_observe", side_effect=AssertionError):
            preview = self.call("explore", "--write-budget", 18)
            self.assertEqual(preview["state"], "draft")
            self.assertFalse(self.home.exists())
            self.call("explore", "--write-budget", 18, "--conf", code=3)
            blocked = self.call(
                "record",
                "--confirm",
                "--role",
                "member",
                "--step",
                MARKER,
                "--write-budget",
                12,
                code=2,
            )
            self.assertEqual(blocked["reason"], "unknown_effect")
            self.assertEqual(self.call("show", blocked["id"], code=2), blocked)
            self.call(
                "explore", "--recording", blocked["id"], "--confirm", "--write-budget", 18, code=3
            )
        incomplete = self.call("explore", "--confirm", "--write-budget", 2, code=2)
        complete = self.call("explore", "--confirm", "--write-budget", 18)
        with patch.object(discovery_reference, "challenge", side_effect=AssertionError):
            self.call("freeze", incomplete["id"], "--confirm", "--rule", RULE, code=3)
            self.call(
                "freeze", complete["id"], "--confirm", "--rule", "one_release_per_request", code=3
            )
            self.call("freeze", complete["id"], "--rule", RULE, code=3)
        with patch.object(
            discovery_reference, "challenge", return_value={"state": "passed", "count": 1}
        ):
            self.call("freeze", complete["id"], "--confirm", "--rule", RULE, code=3)

    def test_demonstration_to_frozen_scope_and_disclosure(self):
        demo = self.call(
            "record",
            "--role",
            "member",
            "--step",
            "other",
            "--step",
            "cancel",
            "--write-budget",
            0,
            "--confirm",
        )
        args = (
            "explore",
            "--recording",
            demo["id"],
            "--prioritize",
            "back",
            "--write-budget",
            18,
            "--confirm",
        )
        exploration = self.call(*args)
        self.assertEqual(exploration, self.call(*args))
        self.assertEqual(exploration["evidence"]["cases"][1]["name"], "back")
        covered = exploration["evidence"]["coverage"]["transitions"]
        self.assertIn(["member", "south", "detail", "cancel", "list"], covered)
        freeze = ("freeze", exploration["id"], "--rule", RULE, "--confirm")
        contract = self.call(*freeze)
        self.assertEqual(contract, self.call(*freeze))
        self.assertEqual(contract, self.call("show", contract["id"]))
        handoff = self.call("handoff", contract["id"])
        self.assertEqual(len(handoff["examples"]), 9)
        self.assertEqual(handoff["examples"][-1]["actions"], ["other", "cancel"])
        self.assertTrue(handoff["uncovered_transitions"])
        for forbidden in (
            "challenge",
            "seed",
            "recording_id",
            "evidence_id",
            demo["id"],
            contract["id"],
        ):
            self.assertNotIn(forbidden, json.dumps(handoff))
        self.call("handoff", exploration["id"], code=3)
        (seed,) = self.home.rglob("*.seed")
        seed.write_bytes(bytes(32))
        self.call("handoff", contract["id"], code=3)
        (saved,) = self.home.rglob(demo["id"] + ".json")
        saved.write_bytes(saved.read_bytes() + b" ")
        self.call("show", demo["id"], code=3)
        self.call(*freeze, code=3)

    def test_record_namespace_cannot_be_moved_inside_project_or_reused_by_another(self):
        record = self.call("suggest", "--save")
        self.project = self.root / "another"
        self.project.mkdir()
        self.call("show", record["id"], code=3)
        with patch.dict(os.environ, BISIM_STATE_HOME=str(self.project / "state")):
            self.call("suggest", "--save", code=3)
            self.assertFalse((self.project / "state").exists())

    def test_reduction_keeps_both_histories(self):
        steps = ["select", "review", "back", "review", "return", "retry"]
        flags = [item for step in steps for item in ("--step", step)]
        report = self.call(
            "reduce", "--role", "librarian", "--write-budget", 32, "--confirm", *flags
        )
        saved = self.call("show", report["id"])["evidence"]
        self.assertEqual(saved["original"]["actions"], steps)
        self.assertEqual(saved["reduced"]["actions"], steps[:-1])
        self.assertEqual(saved["violation"]["observed"], {"north": 0, "south": 1})

    def document(self, name, data):
        path = self.root / name
        path.write_text(json.dumps({"schema_version": 1, **data}), encoding="utf8")
        return path

    def graph(self):
        self.api = self.project / "openapi.json"
        paths = {
            f"/{MARKER}/{i}": {"post": {"operationId": MARKER + str(i), "responses": {}}}
            for i in range(3)
        }
        self.api.write_text(json.dumps({"openapi": "3.1.0", "paths": paths}), encoding="utf8")
        graph = self.call("suggest", "--source", self.project, "--save")
        nodes = [n["id"] for n in graph["graph"]["nodes"] if n["kind"] == "operation"]
        return graph, nodes

    def test_lookup_requires_original_graph_and_approved_ordered_mapping(self):
        source, nodes = self.graph()
        args = ("locate", source["id"], "--source", self.project, "--document", 1)
        name = (MARKER + "0\n").encode()
        self.assertEqual(self.call(*args, stdin=name)["node"], nodes[0])
        self.api.write_text(self.api.read_text() + " ")
        self.call(*args, stdin=name, code=3)
        target = self.call("suggest", "--source", self.project, "--save")
        mapping = (
            "map",
            "--source-graph",
            source["id"],
            "--target-graph",
            target["id"],
            "--from",
            nodes[0],
            "--to",
            nodes[2],
            "--to",
            nodes[1],
        )
        draft = self.call(*mapping)
        self.call("show", draft["id"], code=3)
        approved = self.call(*mapping, "--confirm")
        self.assertEqual(self.call("show", approved["id"])["mapping"]["target"], nodes[:0:-1])

    def test_external_retry_requires_contrast_holdout_and_live_evidence(self):
        graph, nodes = self.graph()

        def observe(actor, branch, values):
            steps = [
                {
                    "operation": nodes[0],
                    "actor": actor,
                    "branch": branch,
                    "checkpoint": i,
                    "effect": "write",
                }
                for i in range(1, len(values) + 1)
            ]
            history = [
                dict(step, observations=[{"slot": 1, "value": value}])
                for step, value in zip(steps, values)
            ]
            file = self.document(
                "runs.json",
                {
                    "graph_digest": graph["graph"]["digest"],
                    "steps": [dict(step, required=[1]) for step in steps],
                    "runs": [
                        {"reset": r, "seed": 1, "clock": 17, "steps": history} for r in (1, 2)
                    ],
                },
            )
            return self.call("review", graph["id"], "--evidence", file)["id"]

        retry = observe(1, 1, [1, 1])
        control = observe(2, 1, [0])
        holdout = observe(1, 2, [1, 1])
        args = ("pin", "--slot", 1, "--retry", retry, "--control", control, "--holdout")
        self.call(*args, observe(3, 1, [1, 1]), "--confirm", code=3)
        self.call(*args[:6], observe(1, 3, [0]), "--holdout", holdout, "--confirm", code=3)
        draft = self.call(*args, holdout)
        self.assertEqual(draft["state"], "draft")
        self.call("show", draft["id"], code=3)
        for unsupported in (retry, observe(1, 2, [1, 2]), observe(1, 2, [1, True])):
            self.call(*args, unsupported, "--confirm", code=3)
        pinned = self.call(*args, holdout, "--confirm")
        self.assertEqual(self.call("show", pinned["id"]), pinned)
        self.assertEqual(pinned["contract"]["rule"], "retry_preserves_slot")
        self.call("handoff", pinned["id"], code=3)
        (saved,) = self.home.rglob(holdout + ".json")
        os.utime(saved, (1, 1))
        self.call("show", pinned["id"], code=3)
        self.call(*args, holdout, "--confirm", code=3)
        self.assertEqual(observe(1, 2, [1, 1]), holdout)
        self.assertEqual(self.call("show", holdout)["state"], "stable")

    def test_study_counts_misses_and_excludes_demonstrations(self):
        roster = self.document("list.json", {"critical": list(range(1, 11)), "demonstrated": [1]})
        sealed = self.call("seal", "--list", roster)
        graph, nodes = self.graph()
        decisions = []
        for i, node in enumerate(nodes[:2], 1):
            step = {"operation": node, "actor": 1, "branch": 1, "checkpoint": 1, "effect": "write"}
            history = [dict(step, observations=[{"slot": 1, "value": True}])]
            evidence = self.document(
                "runs.json",
                {
                    "graph_digest": graph["graph"]["digest"],
                    "steps": [dict(step, required=[1])],
                    "runs": [
                        {"reset": r, "seed": 0, "clock": 0, "steps": history}
                        for r in range(1, 4 - i)
                    ],
                },
            )
            result = self.call(
                "review", graph["id"], "--evidence", evidence, code=0 if i == 1 else 2
            )
            decisions.append(
                {"node": node, "confirmed": True, "critical": i, "evidence": result["id"]}
            )
            self.call("freeze", result["id"], "--confirm", "--rule", RULE, code=3)

        def score(code):
            review = self.document("review.json", {"review_seconds": 120, "decisions": decisions})
            return self.call(
                "score", sealed["id"], "--graph", graph["id"], "--review", review, code=code
            )

        result = score(0)
        self.assertEqual(
            result["overall"], {"critical": 10, "replayed": 1, "suggested": 3, "confirmed": 2}
        )
        self.assertEqual(
            result["without_demonstrations"],
            {"critical": 9, "replayed": 0, "suggested": 2, "confirmed": 1},
        )
        self.assertEqual(result["unreviewed"], 1)
        self.assertEqual(result["unreplayed"], list(range(2, 11)))
        decisions[1]["critical"] = 1
        score(3)
        decisions[1].update(critical=2, evidence=decisions[0]["evidence"])
        score(3)
        decisions[0]["private"] = MARKER
        score(3)
        for file in self.home.rglob("*.json"):
            self.assertNotIn(MARKER.encode(), file.read_bytes())
