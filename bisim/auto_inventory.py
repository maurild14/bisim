"""Bounded static inventory. No repository text is executable configuration."""

import json
from collections import Counter
from pathlib import PurePosixPath

from .repo_discover import discover
from .repo_store import require
from .repo_technologies import SUFFIXES


def inventory(paths, inputs):
    source = inputs["source"]
    entries = source["files"]
    components = source["components"]
    roles = Counter(row["role"] for row in entries)
    omissions = Counter(row["reason"] for row in source["omitted"])
    languages = Counter(
        SUFFIXES[suffix].name
        for row in entries
        if (suffix := PurePosixPath(row["path"]).suffix) in SUFFIXES
    )
    operations = discover(paths, inputs)
    # Bound graph construction even if every file is a package.
    limit = 256
    nodes = []
    local_names = {}
    edges = {}
    for item in components[:limit]:
        root = PurePosixPath(item["root"])
        name = item["id"]
        entry = item["entrypoint"]
        manifests = [p for p in item["evidence"] if p != entry]
        score = 4 * bool(entry) + 3 * bool(manifests)
        if {"examples", "example", "scripts", "tools", "docs", "test", "tests", "benchmarks"} & set(
            root.parts
        ):
            score -= 10
        if any(
            row["role"] == "test" and PurePosixPath(row["path"]).is_relative_to(root)
            for row in entries
        ):
            score += 2
        manifest = paths["source"] / root / "package.json"
        if manifest.is_file() and manifest.stat().st_size <= 262144:
            try:
                doc = json.loads(manifest.read_bytes())
                if type(doc.get("name")) is str:
                    local_names.setdefault(doc["name"], set()).add(name)
                edges[name] = set(doc.get("dependencies", {})) | set(
                    doc.get("peerDependencies", {})
                )
            except (TypeError, ValueError, AttributeError, RecursionError):
                pass
        nodes.append(
            {
                "id": name,
                "rank": score,
                "language": item["language"],
                "shape": item["architecture"],
                "frameworks": item["frameworks"],
                "stores": item["stores"],
                "disposition": "unverified",
                "entry": bool(entry),
            }
        )
    nodes.sort(key=lambda n: -n["rank"])
    for n in nodes:
        n["requires"] = sorted(
            {i for dep in edges.get(n["id"], ()) for i in local_names.get(dep, ())}
        )
    return {
        "files": len(entries),
        "components": len(components),
        "omitted": len(source["omitted"]),
        "languages": list(languages) or ["unknown"],
        "roles": dict(roles),
        "omissions": dict(omissions),
        "graph": nodes,
        "truncated": len(components) > limit,
        "operations": [{k: o[k] for k in ("id", "status")} for o in operations],
        "source_pin": source["pin"],
        "revision": source["revision"],
        "notices": len(source["notices"]),
        "gaps": source["gaps"],
    }


def selected(info, report):
    nodes = report["graph"]
    require(not report["truncated"], "select_smaller_component")
    require(nodes and nodes[0]["entry"], "no_supported_entrypoint")
    best = nodes[0]
    require(len(nodes) == 1 or best["rank"] > nodes[1]["rank"], "multiple_products_select_subtree")
    require(not best["requires"], "workspace_dependencies_need_prepared_cache")
    return next(c for c in info["components"] if c["id"] == best["id"])
