"""Permanent A8–A10 controls, adapted from the 23d24a4 repository audit."""

import hashlib
import io
import json
import os
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import MagicMock, patch

import test_repo
from test_repo_compare import pack, scope
from test_repo_evaluate import output, rule

from bisim import repo_auto, repo_evaluate, repo_profile
from bisim.repo_store import Denied, uid
from scripts.repository_driver import _HELPER
from scripts.workbench import image_id


def http(text):
    connection = MagicMock()
    response = connection.return_value.getresponse.return_value
    response.status = 200
    response.getheaders.return_value = [("Content-Type", "application/json")]
    response.getheader.return_value = "application/json"
    response.read.return_value = text.encode()
    source = io.TextIOWrapper(io.BytesIO(b'{"path":"/"}'))
    dest = io.TextIOWrapper(io.BytesIO())
    with (
        patch("http.client.HTTPConnection", connection),
        patch("sys.argv", ["observer", "http", "1"]),
        patch("sys.stdin", source),
        patch("sys.stdout", dest),
    ):
        exec(_HELPER, {})  # noqa: S102 - only the trusted, fixed observer.
    return json.loads(dest.buffer.getvalue())


def deletion():
    profile = pack()
    profile["source"]["readers"] = [
        {
            "kind": "sqlite",
            "id": "items",
            "table": "tasks",
            "columns": ["id"],
            "order": ["id"],
            "file": "tasks.db",
        }
    ]
    doc = scope()
    observations = {}
    for key, case in enumerate(doc["operations"][0]["cases"], start=1):
        binding = {"channel": "http", "method": "DELETE", "path": f"/tasks/{key}"}
        case["steps"] = [
            {"id": "remove", "source": binding, "target": binding, "changes": ["tasks.DELETE"]}
        ]
        rows = [[1], [2], [3]]
        kept = [row for row in rows if row[0] != key]
        case["rules"] = [
            rule("status", 204, step="remove", path="/status"),
            rule("initial", rows, step="remove", at="before", path="/items"),
            rule("removed", kept, step="remove", at="commit", path="/items"),
        ]
        observations[case["id"]] = {
            role: {
                "generation": uid(),
                "reset": uid(),
                "artifact": "a" * 64,
                "gaps": [],
                "facts": {
                    "remove": {
                        "response": {"status": 204},
                        "before": {"items": rows},
                        "commit": {"items": kept},
                    }
                },
            }
            for role in ("R1", "R2", "T")
        }
    return repo_profile.validate_profile(profile), doc, observations


class EvidenceTests(unittest.TestCase):
    def test_json_http_observer_preserves_numbers_and_escapes_reserved_literals(self):
        for text, tag in (
            ("1.00", "decimal"),
            ("9007199254740993", "bigint"),
            ("1.3e-4", "decimal"),
        ):
            original = http(text)["body"]
            self.assertEqual(original, {"$" + tag: text})
            for key in (tag, "$" + tag, "$key:" + ("$" + tag).encode().hex()):
                obj = http(json.dumps({key: text}))["body"]
                self.assertEqual(output(original, obj)["verdict"], "regression")
            self.assertNotEqual(
                http("[" + text + "]")["body"], http(json.dumps([original]))["body"]
            )
        for bad in ('{"a":1,"a":2}', "NaN", "Infinity"):
            with self.assertRaises(ValueError):
                http(bad)
        self.assertFalse(http("")["has_body"])
        self.assertTrue(http("null")["has_body"])
        self.assertIsNone(http("")["body"])
        self.assertIsNone(http("null")["body"])
        self.assertEqual(output(http(""), http("null"))["verdict"], "regression")

    def test_204_cannot_prove_delete(self):
        profile, doc, observed = deletion()
        plan = repo_profile.validate_scope(doc, {"profile": profile})
        self.assertEqual(repo_evaluate.evaluate(plan, observed, profile=profile)["verdict"], "pass")
        observed["counterexample"]["T"]["facts"]["remove"]["commit"] = {"items": [[1], [2], [3]]}
        run = repo_evaluate.evaluate(plan, observed, profile=profile)
        self.assertEqual(run["verdict"], "regression")
        self.assertEqual(sum(r["matched"] for r in run["checks"]), 8)
        self.assertEqual(run["first_difference"]["expected"], [[1], [3]])
        for case in doc["operations"][0]["cases"]:
            case["rules"] = case["rules"][:1]
        with self.assertRaisesRegex(Denied, "missing_initial_read"):
            repo_profile.validate_scope(doc, {"profile": profile})
        unchecked = repo_evaluate.evaluate(doc, observed, profile=profile)
        self.assertEqual(unchecked["verdict"], "inconclusive")
        self.assertFalse(unchecked["coverage"]["complete"])

    def test_author_example_redacts_challenge_rows_and_unrelated_keys(self):
        profile, doc, _ = deletion()
        op = doc["operations"][0]
        for case in op["cases"]:
            for check in case["rules"][1:]:
                for row in check["expected"]:
                    if row[0] == 2:
                        row[0] = 987654
            case["rules"].append(
                {"at": "response", "step": "remove", "path": "/body", "expected": "private-body"}
            )
        samples = repo_auto._examples(op, profile)
        self.assertEqual(len(samples), 2)
        self.assertEqual(samples[0]["effects"][0]["key"], {"id": 1})
        self.assertNotIn("effects", samples[1])
        for private in ("/tasks/3", "987654", "private-body"):
            self.assertNotIn(private, json.dumps(samples))

    def test_wrong_reader_or_unchanged_rows_do_not_cover_write(self):
        profile, doc, _ = deletion()
        case = doc["operations"][0]["cases"][0]
        case["rules"][-1]["expected"] = [[1], [2], [3]]
        with self.assertRaisesRegex(Denied, "unproven_change"):
            repo_profile.validate_scope(doc, {"profile": profile})
        case["rules"][-1]["path"] = "/items/0"
        with self.assertRaisesRegex(Denied, "missing_commit_read"):
            repo_profile.validate_scope(doc, {"profile": profile})

    def test_post_without_readers_requires_an_explicit_stateless_contract(self):
        profile, doc, _ = deletion()
        profile["source"]["readers"] = []
        profile["target"]["readers"] = []
        for case in doc["operations"][0]["cases"]:
            step = case["steps"][0]
            for side in ("source", "target"):
                step[side]["method"] = "POST"
            step.pop("changes")
            case["rules"] = case["rules"][:1]
        with self.assertRaisesRegex(Denied, "missing_effect_reader"):
            repo_profile.validate_scope(doc, {"profile": profile})
        for case in doc["operations"][0]["cases"]:
            case["steps"][0]["changes"] = []
        repo_profile.validate_scope(doc, {"profile": profile})

    def test_omission_and_no_write_contract_cannot_mask_mutations(self):
        profile, doc, _ = deletion()
        case = doc["operations"][0]["cases"][0]
        case["steps"][0]["changes"] = []
        with self.assertRaisesRegex(Denied, "unproven_change"):
            repo_profile.validate_scope(doc, {"profile": profile})
        case["rules"][-1]["expected"] = [[1], [2], [3]]
        repo_profile.validate_scope(doc, {"profile": profile})
        case["steps"][0].pop("changes")
        case["rules"] = case["rules"][:1]
        for method in ("PATCH", "DELETE", "PUT", "POST"):
            case["steps"][0]["source"]["method"] = method
            with self.assertRaisesRegex(Denied, "missing_initial_read"):
                repo_profile.validate_scope(doc, {"profile": profile})


class ImportedScope(test_repo.Workspace):
    def test_case_labels_cannot_multiply_one_input(self):
        key = self.opened()["id"]
        doc = scope()
        cases = doc["operations"][0]["cases"]
        for i, case in enumerate(cases):
            case["steps"] = deepcopy(cases[0]["steps"])
            case["rules"] = deepcopy(cases[0]["rules"])
            case["actor"] = "person" + str(i)
            case["steps"][0]["source"]["path"] = f"/unused/{i}"
        path = self.root / "scope.json"
        path.write_text(json.dumps(doc))
        result = self.cli("plan", key, "--import", path, code=3)
        self.assertEqual(result["reason"], "duplicate_stimulus")


_SERVICE = """from http.server import BaseHTTPRequestHandler, HTTPServer
import sqlite3, sys
db = sqlite3.connect("tasks.db")
db.execute("CREATE TABLE tasks(id INTEGER PRIMARY KEY)")
db.executemany("INSERT INTO tasks VALUES (?)", [(1,), (2,), (3,)])
db.commit()
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
    def do_DELETE(self):
        key = int(self.path.split("/")[-1])
        if key != 0:
            db.execute("DELETE FROM tasks WHERE id = ?", (key,))
            db.commit()
        self.send_response(204)
        self.end_headers()
HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
"""


@unittest.skipUnless(
    os.getenv("BISIM_REPO_SQLITE_E2E") == "1", "requires local Python Docker image"
)
class DeleteTrial(test_repo.Workspace):
    def test_generated_http_delete_preserves_exact_rows(self):
        driver = Path(__file__).resolve().parents[1] / "scripts" / "repository_driver.py"
        image = image_id("python:3.12-slim")
        self.source.joinpath("main.py").write_text(_SERVICE)
        self.target.joinpath("main.py").write_text(_SERVICE.replace("key != 0", "key != 2"))
        with patch.dict(
            os.environ,
            BISIM_REPO_DRIVER=str(driver),
            BISIM_REPO_RELEASE=hashlib.sha256(driver.read_bytes()).hexdigest(),
            BISIM_OBSERVER_IMAGE=image,
            BISIM_SOURCE_IMAGE=image,
            BISIM_TARGET_IMAGE=image,
            BISIM_REPO_WORKERS="2",
        ):
            draft = self.cli(
                "open",
                "--mode",
                "compare",
                "--source",
                self.source,
                "--target",
                self.target,
                "--auto",
            )
            key = draft["id"]
            self.assertEqual(draft["reason"], "generated_draft")
            self.assertEqual(
                draft["plan"]["operations"][0]["cases"][0]["steps"][0]["changes"], ["tasks.DELETE"]
            )
            captured = self.cli("capture", key, "--confirm")
            self.assertTrue(captured["automation"]["source_derived"])
            self.cli("approve", key, "--digest", captured["digest"], "--confirm")
            result = self.cli("run", key, "--confirm", code=1)
            self.assertEqual(result["verdict"], "regression")
            status = [c for c in result["checks"] if c["path"] == "/status"]
            self.assertEqual([c["raw"] for c in status], [{"R1": 204, "R2": 204, "T": 204}] * 3)
            self.assertEqual(len(result["violations"]), 1)
            first = result["first_difference"]
            self.assertEqual((first["at"], first["path"]), ("commit", "/tasks"))
            self.assertEqual(first["expected"], [[1], [3]])
            self.assertEqual(first["observed"], [[1], [2], [3]])
            self.assertFalse(result["project_verified"])
