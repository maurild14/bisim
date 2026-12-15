"""Owner review of synthetic passive hypotheses."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim import discovery_import as importer


class ImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.marker = "synthetic-private-marker"
        self.api = {
            "openapi": "3.1.0",
            "paths": {
                "/one": {
                    "post": {
                        "operationId": self.marker,
                        "responses": {"200": {"links": {"again": {"operationId": "lookup"}}}},
                    }
                },
                "/two": {"get": {"operationId": "lookup"}},
            },
        }
        self.workflow = {
            "arazzo": "1.0.1",
            "sourceDescriptions": [{"name": "library", "url": "./openapi.json", "type": "openapi"}],
            "workflows": [{"steps": [{"operationId": self.marker}, {"operationId": "lookup"}]}],
        }

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf8")

    def test_correlates_declared_routes_tests_and_ordered_workflow(self):
        self.write("openapi.json", self.api)
        self.write("arazzo.json", self.workflow)
        self.write("routes.py", "raise RuntimeError()\n@app.post('/one')\n")
        self.write("tests/test_operations.py", "def test_return():\n    client.post('/one')\n")
        self.write("schema.sql", "CREATE TABLE loans (\n copy_id int REFERENCES copies(id)\n);")
        self.write("crontab", f"0 4 * * * {self.marker}")
        self.write("vendor/openapi.json", "broken")
        graph = importer.discover(self.root)
        self.assertEqual(graph, importer.discover(self.root))
        self.assertEqual(graph["documents"], 6)
        self.assertNotIn(self.marker, json.dumps(graph))
        self.assertNotIn("/one", json.dumps(graph))
        self.assertNotIn(str(self.root), json.dumps(graph))
        operations = [n for n in graph["nodes"] if n["kind"] == "operation"]
        self.assertEqual(len(operations), 2)
        left = importer.operation_id(self.root, self.marker, graph["digest"])
        right = importer.operation_id(self.root, "lookup", graph["digest"])
        forward = [e["evidence"] for e in graph["edges"] if e["from"] == left and e["to"] == right]
        self.assertCountEqual(forward, ["arazzo", "openapi"])
        self.assertEqual(
            {e["evidence"] for e in graph["edges"]}, set(importer.SOURCES.values()) | {"test"}
        )
        self.assertTrue(any(e["relation"] == "references" for e in graph["edges"]))
        self.assertTrue(all(e["position"] > 0 and e["document"] > 0 for e in graph["edges"]))
        self.api["info"] = {"title": "changed"}
        self.write("openapi.json", self.api)
        with self.assertRaisesRegex(ValueError, "^unresolved_operation$"):
            importer.operation_id(self.root, "lookup", graph["digest"])

    def test_dangling_workflow_step_and_external_reference(self):
        self.write("openapi.json", self.api)
        self.workflow["workflows"][0]["steps"].insert(1, {"operationPath": "../external"})
        self.write("arazzo.json", self.workflow)
        graph = importer.discover(self.root)
        self.assertIn("unresolved_operation", graph["gaps"])
        self.assertFalse(
            any(
                e["evidence"] == "arazzo" and e["relation"] == "suggests_next"
                for e in graph["edges"]
            )
        )
        self.workflow["sourceDescriptions"][0]["url"] = "https://outside.invalid/openapi.json"
        self.write("arazzo.json", self.workflow)
        self.assertIn("unresolved_source", importer.discover(self.root)["gaps"])
        self.api["paths"]["/other"] = {"$ref": "https://outside.invalid/spec.json"}
        self.write("openapi.json", json.dumps(self.api).replace("$ref", r"\u0024ref"))
        self.assertIn("unresolved_reference", importer.discover(self.root)["gaps"])

    def test_duplicate_ids_are_unresolved_and_never_bound(self):
        self.api["paths"]["/two"]["get"]["operationId"] = self.marker
        self.write("openapi.json", self.api)
        graph = importer.discover(self.root)
        self.assertIn("ambiguous_operation", graph["gaps"])
        with self.assertRaisesRegex(ValueError, "^unresolved_operation$"):
            importer.operation_id(self.root, self.marker, graph["digest"])

    def test_service_local_operation_ids_require_an_unambiguous_document(self):
        self.write("a/openapi.json", self.api)
        self.write("b/openapi.json", self.api)
        graph = importer.discover(self.root)
        ids = []
        for doc in (1, 2):
            node = importer.operation_id(self.root, self.marker, graph["digest"], document=doc)
            ids.append(node)
            self.assertTrue(any(e["to"] == node and e["document"] == doc for e in graph["edges"]))
        self.assertNotEqual(*ids)
        for doc in (None, 0, True, 3):
            with (
                self.subTest(doc=doc),
                self.assertRaisesRegex(ValueError, "^unresolved_operation$"),
            ):
                importer.operation_id(self.root, self.marker, graph["digest"], document=doc)

    def test_python_literals_and_templates_correlate_without_execution(self):
        self.api["paths"] = {"/loans/{id}": {"get": {"operationId": "lookup"}}}
        self.write("openapi.json", self.api)
        self.write(
            "app.py",
            """# coding: arbitrary-private-codec
raise RuntimeError()
@app.route(
    '/return', methods=['GET', 'POST']
)
def submit(): pass
@app.get('/loans/{id}', name='lookup')
def lookup(): pass
@app.get('/bad' + suffix)
def ignored(): pass
""",
        )
        self.write(
            "tests/test_flow.py",
            f"""class Returns:
    async def test_submit(self):
        # client.get('/not-a-test')
        note = "client.post('/not-a-test')"
        self.client.post('/return')
        await client.get(
            '/loans/1?x={self.marker}'
        )
        client.get('//outside.invalid')
        client.get('/bad' + suffix)
    def helper(self):
        client.post('/not-a-test')
""",
        )
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
        ):
            graph = importer.discover(self.root)
        self.assertNotIn(self.marker, json.dumps(graph))
        self.assertIn("unresolved_route", graph["gaps"])
        self.assertEqual(sum(n["kind"] == "operation" for n in graph["nodes"]), 3)
        exercises = [e for e in graph["edges"] if e["relation"] == "exercises"]
        self.assertEqual([e["position"] for e in exercises], [5, 6])
        lookup = importer.operation_id(self.root, "lookup", graph["digest"])
        self.assertEqual(exercises[1]["to"], lookup)

    def test_ambiguous_templates_leave_an_explicit_gap(self):
        self.api["paths"] = {"/loans/{id}": {"get": {}}, "/{item}/1": {"get": {}}}
        self.write("openapi.json", self.api)
        self.write("test_lookup.py", "def test_lookup():\n    client.get('/loans/1')\n")
        graph = importer.discover(self.root)
        self.assertIn("ambiguous_route", graph["gaps"])
        self.assertFalse(any(e["relation"] == "exercises" for e in graph["edges"]))

    def test_workflow_dependencies_do_not_resolve_conflicting_references(self):
        self.api["paths"]["/one"]["post"]["responses"]["200"]["links"]["again"].update(
            operationRef="https://outside.invalid"
        )
        workflow = self.workflow["workflows"][0]
        workflow["dependsOn"] = [self.marker, "not_found"]
        workflow["steps"][1]["operationPath"] = "not_local"
        self.workflow["workflows"].append(
            {"workflowId": self.marker, "steps": [{"operationId": "lookup"}]}
        )
        self.write("arazzo.json", self.workflow)
        self.write("openapi.json", self.api)
        graph = importer.discover(self.root)
        self.assertNotIn(self.marker, json.dumps(graph))
        self.assertIn("unresolved_workflow", graph["gaps"])
        self.assertIn("unresolved_reference", graph["gaps"])
        self.assertIn("unresolved_operation", graph["gaps"])
        self.assertFalse(any(e["relation"] == "suggests_next" for e in graph["edges"]))
        dependencies = [e for e in graph["edges"] if e["relation"] == "depends_on"]
        self.assertEqual(len(dependencies), 1)
        self.assertEqual(dependencies[0]["position"], 1)
        self.assertEqual(dependencies[0]["document"], 1)

    def test_malformed_document_shapes_fail_without_echoing_the_input(self):
        for paths in ({"/bad": []}, {"/bad": {"post": []}}, {"/bad": {"post": self.marker}}):
            self.write("openapi.json", {**self.api, "paths": paths})
            with self.assertRaisesRegex(ValueError, "^discovery_input_blocked$"):
                importer.discover(self.root)
        self.write("openapi.json", self.api)
        for workflows in ({}, [{"steps": {}}], [{"steps": [], "dependsOn": self.marker}]):
            self.write("arazzo.json", {**self.workflow, "workflows": workflows})
            with self.assertRaisesRegex(ValueError, "^discovery_input_blocked$"):
                importer.discover(self.root)

    def test_unknown_effects_in_non_http_metadata_stay_passive(self):
        self.write(
            "schema.sql",
            "CREATE TABLE IF NOT EXISTS loans (\n"
            " copy_id int REFERENCES copies(id), -- REFERENCES ignored(id)\n"
            " user_id int REFERENCES users(id)\n);",
        )
        self.write("crontab", f"# @daily {self.marker}\n@weekly {self.marker}\n")
        graph = importer.discover(self.root)
        self.assertNotIn(self.marker, json.dumps(graph))
        relations = [edge["relation"] for edge in graph["edges"]]
        self.assertEqual(relations.count("references"), 2)
        self.assertEqual(relations.count("schedules"), 1)
        self.assertFalse(any(n["kind"] == "operation" for n in graph["nodes"]))

    def test_limits_and_error_messages(self):
        self.write("openapi.json", '{"openapi":"3.0.0","paths":{},"paths":{}}')
        with self.assertRaisesRegex(ValueError, "^discovery_input_blocked$"):
            importer.discover(self.root)
        for invalid in [float("inf"), float("nan"), {"$ref": self.marker, "deep": []}]:
            if isinstance(invalid, dict):
                for _ in range(33):
                    invalid["deep"] = [invalid["deep"]]
            self.write("openapi.json", {**self.api, "x": invalid})
            with self.assertRaisesRegex(ValueError, "^discovery_input_blocked$"):
                importer.discover(self.root)
        self.write("openapi.json", self.api)
        with (
            patch.object(importer, "LIMIT", 1),
            self.assertRaisesRegex(ValueError, "^discovery_input_blocked$"),
        ):
            importer.discover(self.root)
        for name in ("FILE_BYTES", "MAX_ENTRIES", "TOTAL_BYTES", "MAX_MARKERS"):
            with (
                self.subTest(name=name),
                patch.object(importer.inventory, name, 0),
                self.assertRaisesRegex(ValueError, "^discovery_input_blocked$"),
            ):
                importer.discover(self.root)

    def test_rejects_hard_link_to_metadata(self):
        self.write("ignored.json", self.api)
        try:
            os.link(self.root / "ignored.json", self.root / "openapi.json")
        except PermissionError:
            self.skipTest("Hard links unavailable in this test environment.")
        with self.assertRaisesRegex(ValueError, "^discovery_input_blocked$"):
            importer.discover(self.root)

    def test_mappings_keep_order_and_kinds(self):
        self.write("a/openapi.json", self.api)
        self.write("b/openapi.json", self.api)
        graph = importer.discover(self.root)
        services = [n["id"] for n in graph["nodes"] if n["kind"] == "service"]
        operations = [n["id"] for n in graph["nodes"] if n["kind"] == "operation"]
        mapped = importer.review_mapping(graph, graph, services, services[:1])
        self.assertEqual(mapped["source"], services)
        with self.assertRaisesRegex(ValueError, "^invalid_mapping$"):
            importer.review_mapping(graph, graph, services[:1], services * 2)
        retry = importer.review_mapping(graph, graph, operations[:1], operations[:1] * 2)
        self.assertEqual(retry["target"], operations[:1] * 2)
        sequence = operations[::-1]
        self.assertEqual(
            importer.review_mapping(graph, graph, operations[:1], sequence)["target"], sequence
        )
        for ids in [[], ["absent"], services * 2, operations, [services[0], operations[0]]]:
            with self.assertRaisesRegex(ValueError, "^invalid_mapping$"):
                importer.review_mapping(graph, graph, ids, services)


if __name__ == "__main__":
    unittest.main()
