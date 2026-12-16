"""Compile a reviewed library profile and apply data-only, base-relative proposals."""

import sqlite3
from copy import deepcopy

from . import application_runtime as runtime
from .rehearsal import fingerprint

# The writer and its readback share one release contract. Neither can be
# integrated alone. The independent consumer and challenge job run afterwards.
_GRAPH = {
    "schema.loans": (),
    "service.return": ("schema.loans", "contract.release"),
    "contract.release": ("service.availability",),
    "service.availability": ("service.return",),
    "flow.availability": ("service.availability",),
    "job.controls": ("service.return", "flow.availability"),
}


def groups(graph):
    """Tarjan components in prerequisite-first order for a bounded profile graph."""
    if not 1 <= len(graph) <= 128:
        raise ValueError("invalid_dependency_graph")
    index, low, stack, active, result = {}, {}, [], set(), []

    def visit(node):
        if node not in graph:
            raise ValueError("unsupported_dependency")
        index[node] = low[node] = len(index)
        stack.append(node)
        active.add(node)
        for dependency in graph[node]:
            if dependency not in index:
                visit(dependency)
                low[node] = min(low[node], low[dependency])
            elif dependency in active:
                low[node] = min(low[node], index[dependency])
        if low[node] == index[node]:
            members = []
            while node in active:
                member = stack.pop()
                active.remove(member)
                members.append(member)
            result.append(sorted(members))

    for node in graph:
        if node not in index:
            visit(node)
    return result


def template(target="blank"):
    if target not in ("blank", "partial"):
        raise ValueError("unsupported_target")
    return {
        "schema": "application-spec/v2",
        "target": target,
        "runtime": "sqlite",
        "version": "3",
        "framework": "sql",
        "constraints": ["local_only", "synthetic_only", "no_extensions"],
        "retained": ["reference", "schema", "reader"],
        "files": list(runtime.FILES),
        "deletes": [],
        "max_attempts": 3,
        "seconds": 900,
        "max_bytes": 2048,
    }


def base_tree(plan):
    if plan["target"] == "partial":
        runtime.validate(runtime.PARTIAL)
        return dict(runtime.PARTIAL)
    if plan["target"] == "blank":
        return {}
    raise ValueError("unsupported_target")


def _validate(spec):
    defaults = template()
    if type(spec) is not dict or spec.keys() != defaults.keys():
        raise ValueError("invalid_application_spec")
    for name in ("schema", "runtime", "version", "framework", "constraints", "retained"):
        if spec[name] != defaults[name]:
            raise ValueError("unsupported_dependency")
    for key, limit in (("max_attempts", 10), ("seconds", 3600), ("max_bytes", 2048)):
        if type(spec[key]) is not int or not 1 <= spec[key] <= limit:
            raise ValueError("invalid_budget")
    tree = base_tree(spec)
    for name in ("files", "deletes"):
        names = spec[name]
        if (
            type(names) is not list
            or len(names) > len(runtime.FILES)
            or any(path not in runtime.FILES for path in names)
            or len(names) != len(set(names))
        ):
            raise ValueError("invalid_file_grant")
    if not spec["files"] or not set(spec["deletes"]) <= tree.keys() & set(spec["files"]):
        raise ValueError("invalid_file_grant")
    # In this finite grammar the shortest conforming pair must be reachable
    # from the approved base. Count only statements that require a change.
    required = {k: v for k, v in runtime.recipe("correct").items() if tree.get(k) != v}
    if not required.keys() <= set(spec["files"]):
        raise ValueError("invalid_file_grant")
    if sum(len(sql.encode("ascii")) for sql in required.values()) > spec["max_bytes"]:
        raise ValueError("invalid_budget")


def _tasks(spec, base, inputs):
    checks = {
        "schema.loans": ("schema", [], ["loans_key", "fresh_fixture"]),
        "contract.release": ("operation", ["baseline"], ["response", "committed_release"]),
        "flow.availability": ("availability", ["availability"], ["readback"]),
        "job.controls": (
            "controls",
            [case for case in runtime.CASES if case not in ("baseline", "availability")],
            ["all_cases", "complete_observations"],
        ),
    }
    tasks, owner = [], {}
    for members in groups(_GRAPH):
        [(name, cases, evidence)] = [checks[m] for m in members if m in checks]
        dependencies = {owner[d] for m in members for d in _GRAPH[m] if d not in members}
        owner.update(dict.fromkeys(members, name))
        author = name == "operation"
        tasks.append(
            {
                "id": name,
                "components": members,
                "requires": sorted(dependencies),
                "files": list(spec["files"]) if author else [],
                "max_bytes": spec["max_bytes"] if author else 0,
                "base": base,
                "inputs": inputs,
                "cases": cases,
                "evidence": evidence,
                "recovery": "discard_candidate_keep_source",
            }
        )
    return tasks


def build(spec):
    """Compile from the allowlisted spec, never from an author's obligations."""
    _validate(spec)
    spec = deepcopy(spec)
    base = fingerprint(base_tree(spec))
    inputs = fingerprint(
        {
            "contract": runtime.CONTRACT,
            "cases": list(runtime.CASES),
            "sqlite": sqlite3.sqlite_version,
            "spec": spec,
        }
    )
    return {
        "schema": "application-plan/v2",
        "spec": spec,
        "target": spec["target"],
        "sqlite": sqlite3.sqlite_version,
        "base": base,
        "files": list(spec["files"]),
        "max_attempts": spec["max_attempts"],
        "seconds": spec["seconds"],
        "cases": list(runtime.CASES),
        "tasks": _tasks(spec, base, inputs),
    }


def _check(plan):
    if type(plan) is not dict or plan != build(plan.get("spec")):
        raise ValueError("changed_application_plan")


def context(plan):
    """Construct the disclosure independently from the verifier's task graph."""
    _check(plan)
    tree = base_tree(plan)
    return {
        "schema": "application-context/v2",
        "base": plan["base"],
        "base_tree": tree,
        "scope": deepcopy(plan["spec"]),
        "contract": deepcopy(runtime.CONTRACT),
        "cases": list(runtime.PUBLIC),
        "instructions": (
            "Submit a JSON bundle containing only changed files. Replace the placeholders "
            "with complete statements from the contract. A delete needs an explicit grant "
            "in scope.deletes and must omit content. Both files are required to pass."
        ),
        "bundle_template": {
            "schema": "application-bundle/v2",
            "base": plan["base"],
            "changes": [
                {"op": "replace" if path in tree else "add", "path": path, "content": "<SQL>"}
                for path in plan["files"]
            ],
        },
    }


def bundle(plan, tree):
    """Produce the minimal change set in stable path order."""
    runtime.validate(tree)
    original = base_tree(plan)
    changes = []
    for path in sorted(tree.keys() | original.keys()):
        if path not in tree:
            changes.append({"op": "delete", "path": path})
        elif tree[path] != original.get(path):
            op = "replace" if path in original else "add"
            changes.append({"op": op, "path": path, "content": tree[path]})
    proposal = {"schema": "application-bundle/v2", "base": plan["base"], "changes": changes}
    apply(plan, proposal)
    return proposal


def apply(plan, proposal):
    """Apply to a private copy only. No filesystem objects or executable modes exist."""
    _check(plan)
    if (
        type(proposal) is not dict
        or proposal.keys() != {"schema", "base", "changes"}
        or proposal["schema"] != "application-bundle/v2"
        or type(proposal["changes"]) is not list
        or not 1 <= len(proposal["changes"]) <= len(runtime.FILES)
    ):
        raise ValueError("invalid_application_bundle")
    tree = base_tree(plan)
    if proposal["base"] != plan["base"] or plan["base"] != fingerprint(tree):
        raise ValueError("changed_base")
    seen = set()
    remaining = plan["spec"]["max_bytes"]
    for change in proposal["changes"]:
        if type(change) is not dict or change.get("path") not in plan["files"]:
            raise ValueError("outside_file_grant")
        path = change["path"]
        if path in seen:
            raise ValueError("duplicate_change")
        seen.add(path)
        if change.get("op") == "delete":
            if change.keys() != {"op", "path"} or path not in plan["spec"]["deletes"]:
                raise ValueError("unapproved_delete")
            del tree[path]
            continue
        if (
            change.keys() != {"op", "path", "content"}
            or change["op"] != ("replace" if path in tree else "add")
            or type(change["content"]) is not str
            or change["content"] == tree.get(path)
        ):
            raise ValueError("invalid_change")
        content = change["content"]
        if not content.isascii() or len(content) > remaining:
            raise ValueError("invalid_application_content")
        remaining -= len(content)
        tree[path] = content
    runtime.validate(tree)
    return tree
