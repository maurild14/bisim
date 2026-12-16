"""Resolve dependencies before an operator freezes a scope."""

from collections import defaultdict
from graphlib import TopologicalSorter

from .repo_store import require


def order_tasks(tasks, operations):
    """Collapse mutually dependent tasks into a single unit for explicit review.

    Both the graph and output are bounded by Scope's 64-task limit. Reachability
    therefore fits in a small table, with no recursion or external graph library.
    """
    owners = defaultdict(list)
    requirements = {op.id: op.requires for op in operations}
    by_id = {task.id: task for task in tasks}
    require(len(by_id) == len(tasks), "duplicate_task")
    for task in tasks:
        require(
            task.id not in task.requires
            and len(task.operations) == len(set(task.operations))
            and set(task.requires) <= by_id.keys()
            and set(task.operations) <= requirements.keys(),
            "invalid_dependency",
        )
        for op in task.operations:
            owners[op].append(task.id)
    edges = {}
    for task in tasks:
        dependencies = [
            owner
            for op in task.operations
            for prerequisite in requirements[op]
            for owner in owners[prerequisite]
            if owner != task.id
        ]
        edges[task.id] = list(dict.fromkeys([*task.requires, *dependencies]))

    reachable = {name: {name, *deps} for name, deps in edges.items()}
    for via in by_id:
        for paths in reachable.values():
            if via in paths:
                paths.update(reachable[via])
    group = {
        name: next(other for other in by_id if other in paths and name in reachable[other])
        for name, paths in reachable.items()
    }
    members = defaultdict(list)
    for name, task in by_id.items():
        members[group[name]].append(task)
    dag = {
        key: list(
            dict.fromkeys(
                group[dep] for item in items for dep in edges[item.id] if group[dep] != key
            )
        )
        for key, items in members.items()
    }
    ordered = []
    for key in TopologicalSorter(dag).static_order():
        items = members[key]
        task = by_id[key]
        data = task.export()
        data["requires"] = dag[key]
        if len(items) > 1:
            for field in ("files", "deletes", "operations"):
                data[field] = [value for item in items for value in getattr(item, field)]
            data["operations"] = list(dict.fromkeys(data["operations"]))
            data["context"] = "\n".join(f"{item.id} · {item.context}" for item in items)
            data["max_bytes"] = min(524288, sum(item.max_bytes for item in items))
            require(len(data["context"]) <= 4096 and len(data["files"]) <= 128, "cycle_too_large")
        ordered.append(type(task).model_validate(data))
    return ordered


def assigned_hints(components, hints):
    """Prefer exact evidence and the closest component root for each location."""
    by_path = defaultdict(list)
    roots = defaultdict(list)
    for c in components:
        roots[c["root"]].append(c["id"])
        for path in c["evidence"]:
            by_path[path].append(c["id"])
    assigned = defaultdict(list)
    for row in hints:
        scores = defaultdict(int)
        for ref in row["source"]:
            path = ref.get("path")
            if not path:
                continue
            owners = by_path.get(path)
            if not owners:
                folder = path.rpartition("/")[0]
                while folder and folder not in roots:
                    folder = folder.rpartition("/")[0]
                owners = roots.get(folder or ".", ())
            for owner in owners:
                scores[owner] += 1
        if scores:
            assigned[max(scores, key=scores.get)].append(row["id"])
    return assigned
