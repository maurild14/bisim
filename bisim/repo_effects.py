"""Bind declared mutations to immutable reader checkpoints, independently of HTTP."""

from collections import Counter

from .repo_store import digest, require


def _index(rows, reader):
    columns = reader["columns"]
    keys = [columns.index(k) for k in reader.get("identity") or reader["order"]]
    result = {}
    for row in rows:
        require(type(row) is list and len(row) == len(columns), "invalid_row")
        key = [row[i] for i in keys]
        require(all(type(v) in (int, str) and v != "" for v in key), "ambiguous_identity")
        result[digest(key)] = row
    require(len(result) == len(rows), "ambiguous_identity")
    return result


def _changes(before, after, reader):
    initial = _index(before, reader)
    final = _index(after, reader)
    changes = []
    for key in sorted(initial.keys() | final.keys()):
        old, new = initial.get(key), final.get(key)
        if digest(old) != digest(new):
            action = "INSERT" if old is None else "DELETE" if new is None else "UPDATE"
            changes.append([action, old, new])
    return changes


def contracts(case, profile=None, *, learning=False):
    """Validate expected deltas before allowing a run. Only full projections qualify."""
    sides = profile or {}
    target = sides.get("target", {}).get("readers", [])
    source = {r["id"]: r for r in sides.get("source", {}).get("readers", [])}
    available = {r["table"]: r for r in target}
    combined = any(r["kind"] == "postgres" for r in target)
    projections = {}
    for rule in case["rules"]:
        if rule["at"] not in ("before", "commit") or rule.get("normalize", "strict") != "strict":
            continue
        path = rule["path"]
        if path.count("/") == 1 and type(rule["expected"]) is list:
            key = (rule["step"], rule["at"], path[1:])
            require(key not in projections, "ambiguous_projection")
            projections[key] = rule["expected"]
    expected = {}
    first = case["steps"][0]["id"]
    previous = None
    for step in case["steps"]:
        declared = step.get("changes")
        require(not combined or declared is not None, "change_contract_required")
        tables = {event.split(".")[0] for event in declared or []}
        methods = {
            binding.get("method", "GET")
            for binding in (step.get("source", {}), step.get("target", {}))
            if binding.get("channel") == "http"
        }
        # An omitted or empty change list cannot turn a write into a response-only test.
        writes = bool(methods & {"DELETE", "PUT", "PATCH"}) or (
            "POST" in methods and (declared != [] or bool(source or target))
        )
        if combined or writes or declared is not None:
            tables.update(available)
            require(source.keys() == {r["id"] for r in target}, "missing_effect_reader")
            if profile is None and not tables:
                tables.update(
                    name for key, at, name in projections if key == first and at == "before"
                )
            require(tables or not writes, "missing_effect_reader")
        for table in sorted(tables):
            reader = available.get(table)
            name = reader["id"] if reader else table
            require(
                profile is None or (reader and name in source and len(available) == len(target)),
                "missing_effect_reader",
            )
            before = projections.get((first, "before", name))
            require(before is not None, "missing_initial_read")
            if previous and declared is not None:
                before = projections.get((previous, "commit", name))
                require(before is not None, "missing_previous_read")
            after = projections.get((step["id"], "commit", name))
            require(after is not None, "missing_commit_read")
            if reader and declared is not None and not learning:
                changes = _changes(before, after, reader)
                require(
                    Counter(f"{table}.{action}" for action, _, _ in changes)
                    == Counter(event for event in declared if event.startswith(table + ".")),
                    "unproven_change",
                )
                expected[step["id"], table] = changes
        previous = step["id"]
    return expected
