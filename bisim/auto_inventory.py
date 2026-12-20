"""Bounded static inventory. No repository text is executable configuration."""

import json
import re
from collections import Counter
from pathlib import PurePosixPath

from . import inventory as static
from .repo_discover import _yaml, discover
from .repo_intake import LIMITS
from .repo_store import require
from .repo_technologies import SUFFIXES

COMPOSE = {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}
IMPORT = re.compile(
    r"^\s*(?:from\s+([A-Za-z_][\w]*)[\w.]*\s+import\b|import\s+([A-Za-z_][\w]*)"
    r"|(?:import|export)\b[^'\"]*?from\s+['\"]([^'\"./][^'\"]*)['\"]"
    r"|.*\brequire\(\s*['\"]([^'\"./][^'\"]*)['\"]\s*\))",
    re.MULTILINE,
)
IMPORT_FILES = 200


def _services(paths, entries):
    """Service definitions read straight from compose files, bounded by the pilot limit."""
    found, gaps = [], set()
    for row in entries:
        path = PurePosixPath(row["path"])
        if path.name not in COMPOSE:
            continue
        try:
            if row["size"] > static.FILE_BYTES:
                raise ValueError
            doc = _yaml(static._read(paths["source"] / path).decode("utf-8-sig"))
            names = list(doc["services"])
        except (OSError, ValueError, TypeError, KeyError, RecursionError, UnicodeError):
            gaps.add("unreadable_document")
            continue
        found.extend(
            {"id": str(path.parent / name), "file": str(path), "basis": "evidence"}
            for name in names
        )
    if len(found) > LIMITS["services"]:
        gaps.add("truncated_services")
    return found[: LIMITS["services"]], gaps


def _imports(paths, entries, roots):
    """Top-level import names per component. Read from files, never resolved or executed."""
    seen = {name: set() for name in roots.values()}
    count = 0
    for row in entries:
        path = PurePosixPath(row["path"])
        if path.suffix not in (".py", ".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs"):
            continue
        if row["role"] in ("test", "documentation") or row["size"] > 65536:
            continue
        owner = next(
            (
                roots[r]
                for r in sorted(roots, key=lambda r: len(r.parts), reverse=True)
                if path.is_relative_to(r)
            ),
            None,
        )
        if owner is None:
            continue
        count += 1
        if count > IMPORT_FILES:
            return seen, {"truncated_imports"}
        try:
            text = static._read(paths["source"] / path).decode("utf-8-sig")
        except (OSError, UnicodeError):
            continue
        for match in IMPORT.finditer(text):
            name = next(g for g in match.groups() if g)
            seen[owner].add(name.split("/")[0] if not name.startswith("@") else name)
    return seen, set()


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
    imports, import_gaps = _imports(
        paths, entries, {PurePosixPath(c["root"]): c["id"] for c in components[:limit]}
    )
    graph_edges = []
    by_id = {c["id"]: c for c in components}
    for n in nodes:
        item = by_id[n["id"]]
        root = PurePosixPath(item["root"])
        under = [row for row in entries if PurePosixPath(row["path"]).is_relative_to(root)]
        n["requires"] = sorted(
            {i for dep in edges.get(n["id"], ()) for i in local_names.get(dep, ())}
        )
        n["basis"] = "evidence" if item["evidence"] else "inference"
        n["surfaces"] = {
            "manifests": sum(row["role"] == "manifest" for row in under),
            "locks": sum(row["role"] == "lock" for row in under),
            "tests": sum(row["role"] == "test" for row in under),
            "schemas": sum(row["role"] == "migration" for row in under),
        }
        n["imports"] = sorted(imports.get(n["id"], ()))[:50]
        graph_edges += [
            {"from": n["id"], "to": other, "basis": "evidence", "via": "manifest"}
            for other in n["requires"]
        ]
        graph_edges += [
            {"from": n["id"], "to": other, "basis": "inference", "via": "import"}
            for name in n["imports"]
            for other in sorted(local_names.get(name, ()))
            if other != n["id"] and other not in n["requires"]
        ]
    services, service_gaps = _services(paths, entries)
    gaps = set(source["gaps"]) | import_gaps | service_gaps
    if not any(n["entry"] for n in nodes) and not services:
        gaps.add("no_runnable_components")
    return {
        "edges": graph_edges,
        "services": services,
        "runnable": sum(n["entry"] for n in nodes) + len(services),
        "files": len(entries),
        "components": len(components),
        "omitted": len(source["omitted"]),
        "languages": list(languages) or ["unknown"],
        "roles": dict(roles),
        "omissions": dict(omissions),
        "graph": nodes,
        "truncated": len(components) > limit,
        "operations": [
            {
                "id": o["id"],
                "status": o["status"],
                "basis": "evidence"
                if any(
                    e["origin"] in ("openapi", "arazzo", "manifest")
                    for e in o["source"] + o["target"]
                )
                else "inference",
            }
            for o in operations
        ],
        "source_pin": source["pin"],
        "revision": source["revision"],
        "notices": len(source["notices"]),
        "gaps": sorted(gaps),
    }


def selected(info, report):
    nodes = report["graph"]
    require(not report["truncated"], "select_smaller_component")
    require(nodes and nodes[0]["entry"], "no_supported_entrypoint")
    best = nodes[0]
    # Several server files in one package are one application: its start command is proposed
    # and proven later. Equal candidates in other folders, and libraries, stay ambiguous.
    root = {c["id"]: c["root"] for c in info["components"]}
    rivals = [
        n
        for n in nodes[1:]
        if n["rank"] >= best["rank"]
        and not (n["shape"] == best["shape"] == "http" and root[n["id"]] == root[best["id"]])
    ]
    require(not rivals, "multiple_products_select_subtree")
    require(not best["requires"], "workspace_dependencies_need_prepared_cache")
    return next(c for c in info["components"] if c["id"] == best["id"])
