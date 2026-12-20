"""Public plan controls. Suggestions and cycle resolution never grant file access."""

import json

import test_repo_compare as compare


class PlanningTests(compare.Base):
    def migrate(self):
        return self.cli(
            "open",
            "--mode",
            "migrate",
            "--language",
            "go",
            "--runtime",
            "1.25",
            "--source",
            self.source,
        )["id"]

    def plan(self, tasks, *, code=0, doc=None):
        key = self.migrate()
        file = self.root / "scope"
        file.write_text(json.dumps({**(doc or compare.scope()), "tasks": tasks}))
        return self.cli("plan", key, "--import", file, code=code)

    def task(self, name, *requires, operation="read"):
        return {
            "id": name,
            "files": [f"{name}.go"],
            "operations": [operation],
            "requires": list(requires),
            "context": "Implement " + name,
            "max_bytes": 1024,
        }

    def test_cycle_becomes_one_reviewed_unit_with_external_edges(self):
        tasks = [
            self.task("ui", "api"),
            self.task("api", "model", "contract"),
            self.task("model", "api"),
            self.task("contract"),
        ]
        result = self.plan(tasks)
        ordered = result["plan"]["tasks"]
        self.assertEqual([x["id"] for x in ordered], ["contract", "api", "ui"])
        self.assertEqual(ordered[1]["files"], ["api.go", "model.go"])
        self.assertEqual(ordered[1]["requires"], ["contract"])
        self.assertEqual(ordered[1]["max_bytes"], 2048)
        self.assertIn("Implement model", ordered[1]["context"])
        self.assertNotIn("task", result)
        self.cli("run", result["id"], "--confirm", code=3)
        self.assertEqual(self.plan(ordered)["plan"]["tasks"], ordered)

    def test_dependency_order_is_inferred_from_operation_prerequisites(self):
        doc = compare.scope()
        op = compare.scope()["operations"][0]
        op.update(id="update", requires=["read"])
        for case in op["cases"]:
            case["id"] += ".update"
        doc["operations"].append(op)
        doc["selected"].append("update")
        plan = self.plan([self.task("writer", operation="update"), self.task("reader")], doc=doc)[
            "plan"
        ]
        self.assertEqual(plan["tasks"][1]["requires"], ["reader"])

    def test_invalid_file_overlaps_missing_and_unreachable_dependencies(self):
        first = self.task("model")
        for other in (
            self.task("api", "missing"),
            self.task("api", "api"),
            dict(self.task("api"), files=["model.go/server.go"]),
        ):
            self.plan([first, other], code=3)

    def test_nested_component_owns_its_own_hints(self):
        child = self.source / "worker"
        child.mkdir()
        (child / "go.mod").write_text("module example.invalid/worker")
        (child / "main.go").write_text("package main\nfunc main(){}")
        (child / "README.md").write_text("$ worker --version")
        (self.source / "README.md").write_text("$ root --version")
        plan = self.cli("plan", self.migrate())
        proposals = plan["draft_scope"]["tasks"]
        self.assertGreaterEqual(len(proposals), 2)
        self.assertTrue(all("1.25" in t["context"] for t in proposals))
        self.assertFalse(set(proposals[0]["operations"]) & set(proposals[1]["operations"]))
