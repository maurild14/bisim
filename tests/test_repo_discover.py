"""G07. Treat repository hints and recorded claims as unverified operations."""

import json
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from bisim.repo_discover import discover, recording_step
from bisim.repo_intake import snapshot


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.inputs = {}
        self.paths = {}

    def side(self, side, **files):
        folder = self.root / side
        folder.mkdir()
        for name, value in files.items():
            file = folder / name
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_text(value, encoding="utf-8")
        self.paths[side] = self.root / (side + "-tree")
        self.inputs[side] = snapshot(folder, self.paths[side])

    def test_distinct_hypotheses_and_gaps(self):
        self.side(
            "source",
            **{
                "service.py": '@svc.post("/items/{key}")\n',
                "README.md": "$ tool --help\n$ tool < input > output",
                "tests/test_app.py": "def test_operation(): pass",
                "worker.sql": "CREATE TABLE users (id int);",
                "crontab": "@hourly tool",
                "index.html": "<button>PRIVATE_MARKER</button>",
            },
        )
        self.side(
            "target",
            **{
                "api.ts": 'api.post("/items/:id", fn)\napi.get("/extra", fn)',
                "second.ts": 'api.post("/items/:id", fn)',
            },
        )
        with (
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("socket.socket", side_effect=AssertionError),
        ):
            rows = discover(self.paths, self.inputs)
        self.assertTrue({"one-to-many", "candidate-only", "missing"} <= {r["status"] for r in rows})
        self.assertTrue(
            {"http", "test", "schema", "job", "browser", "cli", "file"}
            <= {r["id"].split(".")[0] for r in rows}
        )
        self.assertNotIn("PRIVATE_MARKER", json.dumps(rows))
        self.assertEqual(rows, discover(self.paths, self.inputs))

    @unittest.skipUnless(find_spec("yaml"), "repo extra required for YAML")
    def test_local_refs_json_yaml_workflow_and_blocked_external_refs(self):
        self.side(
            "source",
            **{
                "api.yaml": "openapi: 3.1.0\npaths:\n  /list:\n    $ref: './defs.json#/list'\n  /other:\n    $ref: 'https://example.invalid/never'\n",
                "defs.json": '{"list":{"get":{"operationId":"listItems"}}}',
                "workflow.yaml": "arazzo: 1.0.1\nsourceDescriptions:\n  - url: api.yaml\n    type: openapi\nworkflows:\n  - workflowId: read\n    steps:\n      - operationId: listItems\n",
                "unsafe.yaml": "openapi: 3.1.0\npaths: &loop [*loop]",
            },
        )
        self.side(
            "target",
            **{
                "api.json": '{"openapi":"3.1.0","paths":{"/list":{"get":{"operationId":"listItems"}}}}'
            },
        )
        with patch("socket.socket", side_effect=AssertionError):
            rows = discover(self.paths, self.inputs)
        self.assertTrue(any(r["id"].startswith("workflow.") for r in rows))
        self.assertTrue(any(r["status"] == "matched" for r in rows))
        self.assertTrue(any(r["status"] == "unsupported" for r in rows))

    def test_limit_withheld_and_unclassified(self):
        self.side(
            "source", **{"routes.ts": "".join(f'app.get("/route{i}", fn)\n' for i in range(520))}
        )
        rows = discover(self.paths, self.inputs)
        self.assertEqual(len(rows), 500)
        self.assertTrue(any("limit" in r["basis"] for r in rows))

    def test_recording_is_claim_only(self):
        self.side("source", **{"invalid.openapi.json": '{"openapi":"3","paths":{},"paths":{}}'})
        draft = {"actor": "operator", "reset": "fresh", "steps": []}
        click = {"action": "click", "role": "button", "name": "PRIVATE_MARKER"}
        draft = recording_step(draft, click)
        self.assertEqual(recording_step(draft, {"action": "retry"}), draft)
        self.assertFalse(recording_step(draft, {"action": "undo"})["steps"])
        self.assertIsNone(recording_step(draft, {"action": "cancel"}))
        document = {"schema": "recordings/v1", "source": [draft], "target": [draft]}
        rows = discover(self.paths, self.inputs, document)
        self.assertNotIn("PRIVATE_MARKER", json.dumps(rows))
        self.assertTrue(any("claim" in r["basis"] for r in rows))
        for unsafe in (
            {"action": "click", "selector": "*"},
            {"action": "script"},
            {"action": "fill", "handle": "x"},
        ):
            with self.assertRaises(ValueError):
                recording_step(draft, unsafe)
