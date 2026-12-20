"""Offline review of bounded operator-reported histories."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from bisim import discovery_import, discovery_observations


class ObservationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve() / "synthetic-private-marker.json"
        self.graph = discovery_import.demo_import()
        self.op = next(n["id"] for n in self.graph["nodes"] if n["kind"] == "operation")
        step = {"operation": self.op, "actor": 1, "branch": 1, "checkpoint": 1, "effect": "read"}
        observed = [{**step, "observations": [{"slot": 1, "value": True}, {"slot": 2, "value": 0}]}]
        self.data = {
            "schema_version": 1,
            "graph_digest": self.graph["digest"],
            "steps": [{**step, "required": [2, 1]}],
            "runs": [
                {"reset": r, "clock": 12, "seed": 17, "steps": copy.deepcopy(observed)}
                for r in (1, 2)
            ],
        }

    def review(self):
        self.path.write_text(json.dumps(self.data), encoding="utf8")
        return discovery_observations.review(self.graph, self.path)

    def test_matching_reports_have_normalized_projection_and_sanitized_metadata(self):
        self.data["runs"][1]["steps"][0]["observations"].reverse()
        evidence = self.review()
        self.assertEqual(evidence["state"], "stable")
        self.assertEqual(evidence["provenance"], "operator_supplied")
        self.assertEqual(evidence["steps"][0]["required"], [1, 2])
        for word in ("clock", "reset", "seed", self.path.name):
            self.assertNotIn(word, json.dumps(evidence))

    def test_documented_example_and_wire_limits(self):
        root = Path(__file__).resolve().parents[1]
        schema = json.loads((root / "bisim/schemas/flow-observations.json").read_bytes())
        self.assertEqual(
            schema["properties"]["steps"]["maxItems"], discovery_observations.MAX_STEPS
        )
        definitions = schema["$defs"]
        for kind, key in (("planned", "required"), ("observed", "observations")):
            self.assertEqual(
                definitions[kind]["properties"][key]["maxItems"], discovery_observations.MAX_SLOTS
            )
        text = (root / "docs/engineering/discovery.md").read_text(encoding="utf8")
        example = text.split("```json\n", 1)[1].split("```", 1)[0]
        self.data = json.loads(
            example.replace("REPLACE_WITH_GRAPH_DIGEST", self.graph["digest"]).replace(
                '"n1"', json.dumps(self.op)
            )
        )
        self.assertEqual(self.review()["state"], "stable")

    def test_incomplete_controls(self):
        for field, val, reason in [
            ("reset", 1, "reused_reset"),
            ("clock", 15, "different_controls"),
            ("seed", 0, "different_controls"),
        ]:
            with self.subTest(field=field):
                run = self.data["runs"][1]
                original = run[field]
                run[field] = val
                self.assertEqual(self.review()["reason"], reason)
                run[field] = original
        self.data["runs"].pop()
        self.assertEqual(self.review()["reason"], "missing_run")

    def test_unknown_effect_and_missing_observation_block_even_when_both_match(self):
        for run in self.data["runs"]:
            run["steps"][0]["observations"] = []
            run["steps"][0]["effect"] = "unknown"
        self.assertEqual(self.review()["reason"], "unknown_effect")
        for run in self.data["runs"]:
            run["steps"][0]["effect"] = "read"
        self.assertEqual(self.review()["reason"], "observation_scope_mismatch")

    def test_typed_values_and_ordered_history(self):
        self.data["runs"][1]["steps"][0]["observations"][0]["value"] = 1
        self.assertEqual(self.review()["reason"], "unstable_reference")
        for run in self.data["runs"]:
            run["steps"].append({**run["steps"][0], "actor": 2})
        self.data["steps"].append({**self.data["steps"][0], "actor": 2})
        self.data["runs"][1]["steps"].reverse()
        self.assertEqual(self.review()["reason"], "history_mismatch")

    def test_invalid_contract_never_echoes_raw_input(self):
        data = self.data
        wrong_node = next(n["id"] for n in self.graph["nodes"] if n["kind"] != "operation")
        for mutate in [
            lambda d: d.update(private="synthetic-private-marker"),
            lambda d: d.update(graph_digest="0" * 64),
            lambda d: d["steps"][0].update(checkpoint=True),
            lambda d: d["steps"][0].update(operation=wrong_node),
            lambda d: d["steps"][0].update(required=[]),
            lambda d: d["steps"][0].update(required=[1, 1]),
            lambda d: d["runs"][0]["steps"][0]["observations"][0].update(
                value="synthetic-private-marker"
            ),
            lambda d: d["runs"][0]["steps"][0]["observations"][0].update(value=65536),
        ]:
            self.data = copy.deepcopy(data)
            mutate(self.data)
            with self.assertRaisesRegex(ValueError, "^invalid_observations$"):
                self.review()
        self.path.write_text('{"runs":[],"runs":[]}', encoding="utf8")
        with self.assertRaisesRegex(ValueError, "^invalid_observations$"):
            discovery_observations.review(self.graph, self.path)
