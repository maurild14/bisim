"""Per-project X3 counts. Only the owner can label a suggestion as confirmed."""

import os

from . import inventory

LIMIT = 128


def _load(path, keys):
    data = inventory._json(inventory._read(inventory._local_path(os.fspath(path))).decode("utf8"))
    if data.keys() != keys | {"schema_version"} or type(data["schema_version"]) is not int:
        raise ValueError
    if data["schema_version"] != 1:
        raise ValueError
    return data


def _slots(values):
    if type(values) is not list or len(values) > LIMIT:
        raise ValueError
    if any(type(v) is not int or not 1 <= v <= 65535 for v in values):
        raise ValueError
    if len(values) != len(set(values)):
        raise ValueError
    return sorted(values)


def roster(path):
    data = _load(path, {"critical", "demonstrated"})
    critical = _slots(data["critical"])
    demonstrated = _slots(data["demonstrated"])
    if len(critical) < 10 or not set(demonstrated) < set(critical):
        raise ValueError
    return {"critical": critical, "demonstrated": demonstrated, "critical_count": len(critical)}


def score(study, graph, path, read):
    review = _load(path, {"review_seconds", "decisions"})
    seconds = review["review_seconds"]
    decisions = review["decisions"]
    if type(seconds) is not int or not 1 <= seconds <= 604800:
        raise ValueError
    if type(decisions) is not list or len(decisions) > LIMIT:
        raise ValueError

    # All suggested operations count, even those omitted from the review file.
    nodes = {n["id"] for n in graph["graph"]["nodes"] if n["kind"] == "operation"}
    critical, demos = set(study["critical"]), set(study["demonstrated"])
    seen, matched, replayed = set(), set(), set()
    confirmed = 0
    for row in decisions:
        if type(row) is not dict or row.keys() != {"node", "confirmed", "critical", "evidence"}:
            raise ValueError
        node, slot = row["node"], row["critical"]
        if node not in nodes or node in seen or type(row["confirmed"]) is not bool:
            raise ValueError
        seen.add(node)
        if row["confirmed"]:
            confirmed += 1
        if slot is None:
            if row["evidence"] is not None:
                raise ValueError
            continue
        if not row["confirmed"] or type(slot) is not int or slot not in critical - matched:
            raise ValueError
        matched.add(slot)
        if row["evidence"] is None:
            continue
        result = read(row["evidence"])
        if (
            result["schema"] != "flow-observations/v2"
            or result["graph_id"] != graph["id"]
            or result["evidence"]["steps"][-1]["operation"] != node
        ):
            raise ValueError
        if result["state"] == "stable":
            replayed.add(slot)

    def counts(excluded):
        removed = len(matched & excluded)
        return {
            "critical": len(critical - excluded),
            "replayed": len(replayed - excluded),
            "suggested": len(nodes) - removed,
            "confirmed": confirmed - removed,
        }

    return {
        "review_seconds": seconds,
        "overall": counts(set()),
        "without_demonstrations": counts(demos),
        "unreviewed": len(nodes - seen),
        "unreplayed": sorted(critical - replayed),
        "decisions": sorted(decisions, key=lambda row: row["node"]),
    }
