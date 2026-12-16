"""Composite evidence failures and conservative sequence reduction at the public evaluator."""

import json
import unittest
from copy import deepcopy

from bisim import repo_evaluate as engine
from bisim.rehearsal import canonical


def rule(key, value, *, at="response", step="run", path="/value", normalize="strict"):
    return {
        "id": key,
        "expected": value,
        "step": step,
        "at": at,
        "path": path,
        "normalize": normalize,
    }


def trial(rules, facts, *, steps=("run",), name="sample", kind="control"):
    case = {
        "id": name,
        "kind": kind,
        "actor": "actor",
        "entity": "item",
        "steps": [{"id": k} for k in steps],
        "rules": rules,
    }
    plan = {"operations": [{"id": "act", "cases": [case]}], "selected": ["act"]}
    recordings = {
        name: {
            role: {
                "generation": name + role,
                "reset": "reset." + name + role,
                "artifact": "artifact",
                "facts": deepcopy(facts),
                "gaps": [],
            }
            for role in ("R1", "R2", "T")
        }
    }
    return plan, recordings


def output(expected, observed, method="strict"):
    plan, readings = trial(
        [rule("check", expected, normalize=method)], {"run": {"response": {"value": expected}}}
    )
    readings["sample"]["T"]["facts"]["run"]["response"]["value"] = observed
    return engine.evaluate(plan, readings)


class CompositeTests(unittest.TestCase):
    def test_typed_numbers_are_not_tagged_objects(self):
        for value, other in [
            ("9007199254740993", "9007199254740992"),
            ("1.20", "1.2"),
            ("2.50e-5", "2.5e-5"),
        ]:
            with self.subTest(value=value):
                self.assertEqual(output(value, value, "json")["verdict"], "pass")
                self.assertEqual(output(value, other, "json")["verdict"], "regression")
                tag = "decimal" if "." in value else "bigint"
                for fake in [{tag: value}, {"$numeric": tag, "value": value}, value]:
                    result = output(value, json.dumps(fake), "json")
                    self.assertEqual(result["verdict"], "regression")
                    diff = result["first_difference"]
                    self.assertNotEqual(diff["expected"], diff["observed"])
                    canonical(result)
        for bad in ('{"x":1,"x":1}', "NaN", "Infinity", "[1,]"):
            self.assertEqual(output("1", bad, "json")["verdict"], "inconclusive")

    def test_strict_object_order_and_nested_locations(self):
        x = {"a": 1, "b": False}
        y = {"b": False, "a": 1}
        self.assertEqual(output(x, y)["verdict"], "regression")
        self.assertEqual(output(x, y, "object")["verdict"], "pass")
        self.assertEqual(
            output({"a/b~": 1}, {"a/b~": True})["first_difference"]["location"], "/value/a~1b~0"
        )
        self.assertEqual(
            output({"a": 1}, {"a": 1, "more": 0})["first_difference"]["location"], "/value/more"
        )
        self.assertEqual(
            output([False, False], [False])["first_difference"]["location"], "/value/length"
        )

    def test_empty_needs_a_distinct_completed_nonempty_control(self):
        for empty, nonempty in [([], [0]), ({}, {"a": None})]:
            plan, reads = trial(
                [rule("items", empty)],
                {"run": {"response": {"value": empty}}},
                kind="counterexample",
            )
            self.assertEqual(engine.evaluate(plan, reads)["verdict"], "inconclusive")
            control, positive = trial(
                [rule("items", nonempty)],
                {"run": {"response": {"value": nonempty}}},
                name="positive",
            )
            plan["operations"][0]["cases"].extend(control["operations"][0]["cases"])
            reads.update(positive)
            result = engine.evaluate(plan, reads)
            self.assertEqual(result["verdict"], "pass", result)
            reads["positive"]["T"]["facts"].clear()
            self.assertEqual(engine.evaluate(plan, reads)["verdict"], "inconclusive")

    def test_missing_initial_reader_does_not_erase_unrelated_commit(self):
        rules = [
            rule("seed", 0, at="before", path="/a"),
            rule("seedb", 0, at="before", path="/b"),
            rule("save", 1, at="commit", path="/a"),
            rule("saveb", 1, at="commit", path="/b"),
        ]
        plan, reads = trial(
            rules, {"run": {"before": {"a": 0, "b": 0}, "commit": {"a": 1, "b": 1}}}
        )
        row = reads["sample"]["T"]["facts"]["run"]
        row["commit"] = {"a": 0, "b": 0}
        del row["before"]["b"]
        result = engine.evaluate(plan, reads)
        self.assertEqual([f["rule"] for f in result["violations"]], ["save"])
        self.assertFalse(result["coverage"]["complete"])
        row["before"]["a"] = 2
        self.assertEqual(engine.evaluate(plan, reads)["verdict"], "inconclusive")

    def test_late_before_is_not_initial_or_a_license_to_guess(self):
        rules = [
            rule("seed", 0, at="before", step="late", path="/a"),
            rule("save", 1, at="commit", path="/a"),
        ]
        facts = {"run": {"commit": {"a": 1}}, "late": {"before": {"a": 0}}}
        plan, reads = trial(rules, facts, steps=("run", "late"))
        reads["sample"]["T"]["facts"]["run"]["commit"]["a"] = 0
        self.assertEqual(engine.evaluate(plan, reads)["verdict"], "inconclusive")

    def test_reused_receipts_and_missing_observations_fail_closed(self):
        plan, reads = trial([rule("check", 1)], {"run": {"response": {"value": 1}}})
        target = reads["sample"]["T"]
        target["generation"] = target["reset"]
        self.assertEqual(engine.evaluate(plan, reads)["verdict"], "inconclusive")
        target["generation"] = "fresh"
        target.pop("facts")
        self.assertEqual(engine.evaluate(plan, reads)["verdict"], "inconclusive")

    def test_earliest_checkpoint_across_cases_and_distinct_receipts(self):
        plan, reads = trial(
            [rule("late", 1, step="second")],
            {"second": {"response": {"value": 1}}},
            steps=("first", "second"),
        )
        other, fresh = trial([rule("early", 1)], {"run": {"response": {"value": 1}}}, name="z")
        reads["sample"]["T"]["facts"]["second"]["response"]["value"] = 0
        fresh["z"]["T"]["facts"]["run"]["response"]["value"] = 0
        plan["operations"][0]["cases"].extend(other["operations"][0]["cases"])
        reads.update(fresh)
        result = engine.evaluate(plan, reads)
        self.assertEqual([v["rule"] for v in result["violations"]], ["early", "late"])
        reads["z"]["T"]["reset"] = reads["sample"]["T"]["reset"]
        self.assertEqual(engine.evaluate(plan, reads)["verdict"], "inconclusive")

    def test_minimize_requires_four_reproductions_and_preserves_prerequisites(self):
        rules = [rule(name, 1, step=name) for name in ("init", "save", "read")]
        plan, reads = trial(
            rules,
            {s: {"response": {"value": 1}} for s in ("init", "save", "read")},
            steps=("init", "save", "read"),
        )
        reads["sample"]["T"]["facts"]["save"]["response"]["value"] = 2
        result = engine.evaluate(plan, reads)
        case = plan["operations"][0]["cases"][0]
        calls = []

        def replay(new):
            calls.append(len(new["steps"]))
            local = deepcopy(reads)
            for rec in local["sample"].values():
                rec["generation"] += str(len(calls))
                rec["reset"] += str(len(calls))
            return engine.evaluate(
                {"operations": [{"id": "act", "cases": [new]}], "selected": ["act"]}, local
            )

        mini = engine.minimize(case, result["first_difference"], replay)
        self.assertEqual(calls, [3, 3, 2, 2])
        self.assertEqual(mini["retained_steps"], ["init", "save"])
        self.assertEqual(len(set(mini["replay_digests"])), 4)
        self.assertIsNone(engine.minimize(case, result["first_difference"], lambda _: result))
        self.assertEqual([r["step"] for r in mini["case"]["rules"]], ["init", "save"])
        self.assertEqual(len(case["steps"]), 3)
        self.assertIsNone(
            engine.minimize(
                case,
                result["first_difference"],
                lambda _: dict(result, coverage={"complete": False}),
            )
        )
