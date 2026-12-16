import json
import unittest

from bisim import application_plan as planner
from bisim import application_runtime as runtime
from bisim.rehearsal import fingerprint


class ApplicationPlan(unittest.TestCase):
    def test_cycle_is_one_task_with_prerequisites_first(self):
        graph = {"flow": ["a", "schema"], "a": ["b"], "b": ["a", "schema"], "schema": []}
        self.assertEqual(planner.groups(graph), [["schema"], ["a", "b"], ["flow"]])
        with self.assertRaisesRegex(ValueError, "^unsupported_dependency$"):
            planner.groups({"flow": ["missing"]})

        spec = planner.template()
        plan = planner.build(spec)
        self.assertEqual(plan, planner.build(json.loads(json.dumps(spec))))
        schema, operation, availability, controls = plan["tasks"]
        self.assertEqual(operation["requires"], [schema["id"]])
        self.assertEqual(operation["files"], plan["files"])
        self.assertIn("service.return", operation["components"])
        self.assertIn("service.availability", operation["components"])
        self.assertEqual(availability["requires"], [operation["id"]])
        self.assertIn(availability["id"], controls["requires"])
        self.assertEqual([case for t in plan["tasks"] for case in t["cases"]], plan["cases"])
        for check in (schema, availability, controls):
            self.assertEqual(check["files"], [])
            self.assertEqual(check["base"], plan["base"])

    def test_only_closed_profile_can_issue_a_task(self):
        for change in (
            {"runtime": "custom"},
            {"version": "4"},
            {"target": "remote"},
            {"framework": "shell"},
            {"dependencies": []},
            {"retained": ["reader"]},
            {"constraints": []},
            {"seconds": True},
            {"seconds": 3601},
            {"max_attempts": 0},
            {"max_bytes": 2049},
            {"deletes": ["return.sql"]},
            {"files": ["return.sql"] * 2},
            {"files": []},
            {"files": [[]]},
            {"files": ["hooks/install"]},
            {"files": ["requirements.txt"]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                planner.build({**planner.template(), **change})

    def test_preview_keeps_private_cases_out_and_cannot_edit_scope(self):
        spec = planner.template("partial")
        plan = planner.build(spec)
        spec["files"].clear()
        preview = planner.context(plan)
        self.assertEqual(preview["cases"], list(runtime.PUBLIC))
        self.assertNotIn("holdout", json.dumps(preview))
        proposal = preview["bundle_template"]
        for change in proposal["changes"]:
            change["content"] = runtime.recipe("correct")[change["path"]]
        self.assertEqual(planner.apply(plan, proposal), runtime.recipe("correct"))
        preview["scope"]["files"].clear()
        self.assertEqual(plan["spec"]["files"], list(runtime.FILES))
        plan["spec"]["constraints"].append("private_marker")
        with self.assertRaises(ValueError) as caught:
            planner.context(plan)
        self.assertNotIn("private_marker", str(caught.exception))

    def test_changes_are_pinned_and_minimal(self):
        candidate = runtime.recipe("correct")
        blank = planner.build(planner.template())
        partial = planner.build(planner.template("partial"))
        self.assertNotEqual(blank["base"], partial["base"])
        for plan, ops in ((blank, ["add", "add"]), (partial, ["add", "replace"])):
            changes = planner.bundle(plan, candidate)
            self.assertEqual([change["op"] for change in changes["changes"]], ops)
            self.assertEqual(planner.apply(plan, changes), candidate)
            self.assertEqual(plan["base"], fingerprint(planner.base_tree(plan)))
        with self.assertRaisesRegex(ValueError, "changed_base"):
            planner.apply(blank, changes)
        branch = planner.bundle(partial, runtime.recipe("branch"))
        self.assertEqual(len(branch["changes"]), 1)
        with self.assertRaises(ValueError):
            planner.bundle(partial, runtime.PARTIAL)

    def test_delete_requires_a_reviewed_grant_and_cannot_establish_a_pass(self):
        spec = planner.template("partial")
        with self.assertRaisesRegex(ValueError, "unapproved_delete"):
            planner.bundle(planner.build(spec), {})
        spec["deletes"] = ["return.sql"]
        plan = planner.build(spec)
        changes = planner.bundle(plan, {})
        self.assertEqual(changes["changes"], [{"op": "delete", "path": "return.sql"}])
        tree = planner.apply(plan, changes)
        self.assertEqual(tree, {})
        self.assertEqual(runtime.verify(tree)["verdict"], "inconclusive")
        self.assertIn("return.sql", planner.base_tree(plan))

    def test_bundle_cannot_widen_grant_or_smuggle_non_sql_payloads(self):
        plan = planner.build(planner.template())
        proposal = planner.bundle(plan, runtime.recipe("correct"))
        first = proposal["changes"][0]
        for invalid in (
            {"schema": "application-bundle/v3"},
            {"approved": True},
            {"changes": []},
            {"changes": [first, first]},
            {"changes": [None]},
            {"changes": [{**first, "op": "symlink"}]},
            {"changes": [{**first, "mode": "executable"}]},
            {"changes": [{**first, "op": "replace"}]},
            {"changes": [{**first, "content": first["content"] + "-- private_marker"}]},
            {"changes": [{**first, "content": "\ud800"}]},
            {"changes": [{**first, "content": 1}]},
        ):
            with self.assertRaises(ValueError) as caught:
                planner.apply(plan, {**proposal, **invalid})
            self.assertNotIn("private_marker", str(caught.exception))
        for path in (
            "../return.sql",
            "return.sql.",
            "RETURN.SQL",
            "return.sql:stream",
            "/return.sql",
            "bisim/registry.py",
            "reference/return.sql",
            "return.sql\x00",
        ):
            with self.assertRaisesRegex(ValueError, "outside_file_grant"):
                planner.apply(plan, {**proposal, "changes": [{**first, "path": path}]})
        # A grant that omits a required change cannot reach acceptance, even on a partial base.
        for target in ("partial", "blank"):
            for name in runtime.FILES:
                with self.assertRaisesRegex(ValueError, "invalid_file_grant"):
                    planner.build({**planner.template(target), "files": [name]})

    def test_budget_counts_all_changed_bytes(self):
        candidate = runtime.recipe("correct")
        size = sum(len(content.encode()) for content in candidate.values())
        enough = planner.build({**planner.template(), "max_bytes": size})
        with self.assertRaisesRegex(ValueError, "invalid_budget"):
            planner.build({**planner.template(), "max_bytes": size - 1})
        self.assertEqual(planner.apply(enough, planner.bundle(enough, candidate)), candidate)
        # A longer, grammatical proposal still cannot exceed the approved cap.
        longer = dict(candidate)
        longer["return.sql"] = longer["return.sql"].replace(
            "SET released = 1", "SET released = released + 1"
        )
        with self.assertRaisesRegex(ValueError, "invalid_application_content"):
            planner.bundle(enough, longer)
