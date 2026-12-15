"""Passive, bounded discovery of operation hypotheses in stable local checkouts."""

import hashlib
import io
import json
import math
import os
import re
import stat
import tokenize
from pathlib import Path

from . import inventory

METHODS = ("get", "post", "put", "patch", "delete", "head", "options", "trace")
LIMIT = 2048
SOURCES = {
    "openapi.json": "openapi",
    "arazzo.json": "arazzo",
    "routes.py": "route",
    "app.py": "route",
    "main.py": "route",
    "schema.sql": "schema",
    "crontab": "schedule",
}


def _documents(root):
    remaining = inventory.MAX_ENTRIES
    size = 0
    found = []
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                remaining -= 1
                if remaining < 0:
                    raise ValueError
                if entry.name.startswith(".") or entry.name.casefold() in inventory.SKIP:
                    continue
                info = entry.stat(follow_symlinks=False)
                if inventory._link(info):
                    continue
                path = Path(entry.path)
                if stat.S_ISDIR(info.st_mode):
                    if len(path.relative_to(root).parts) > inventory.MAX_DEPTH:
                        raise ValueError
                    pending.append(path)
                    continue
                source = SOURCES.get(entry.name)
                if re.fullmatch(r"test_[\w-]+\.py", entry.name):
                    source = "test"
                if source and stat.S_ISREG(info.st_mode):
                    size += info.st_size
                    if len(found) >= inventory.MAX_MARKERS or size > inventory.TOTAL_BYTES:
                        raise ValueError
                    found.append((path, source))
    documents = []
    size = 0
    for path, kind in sorted(found, key=lambda item: item[0].relative_to(root).as_posix()):
        data = inventory._read(path)
        size += len(data)
        if size > inventory.TOTAL_BYTES:
            raise ValueError
        documents.append((path.relative_to(root), kind, data.decode("utf8")))
    return documents


def _local_route(path):
    return (
        isinstance(path, str)
        and path.startswith("/")
        and not path.startswith("//")
        and len(path) <= 1024
        and path.count("/") <= 32
        and not re.search(r"[\s\\?#\x00-\x1f]", path)
    )


def _literal(token):
    # No evaluation, escape decoding, interpolation or implicit concatenation.
    if len(token) >= 2 and token[0] in "\"'" and token[-1] == token[0] and "\\" not in token:
        return token[1:-1]
    return ""


def _statements(raw):
    """Tokenize text directly. Never load a codec named in a source comment."""
    line = []
    for token in tokenize.generate_tokens(io.StringIO(raw).readline):
        if token.type == tokenize.NEWLINE:
            if line:
                yield line[0].start, [t.string for t in line]
                line = []
        elif token.type not in (
            tokenize.COMMENT,
            tokenize.NL,
            tokenize.INDENT,
            tokenize.DEDENT,
            tokenize.ENDMARKER,
        ):
            line.append(token)


def _methods(tokens):
    if tokens[3] in METHODS:
        return [tokens[3]]
    if tokens[3] != "route":
        return []
    if tokens[6:] in ([")"], [",", ")"]):
        return ["get"]
    if tokens[6:10] != [",", "methods", "=", "["] or tokens[-2:] != ["]", ")"]:
        return []
    names = [_literal(t).lower() for t in tokens[10:-2:2]]
    if not all(name in METHODS for name in names) or any(t != "," for t in tokens[11:-2:2]):
        return []
    return names


class _Graph:
    def __init__(self):
        self.nodes = {}
        self.edges = []
        self.gaps = {"partial_grammar"}
        self.operations = {}
        self.api_documents = {}
        self.templates = {}
        self.comparisons_left = 100_000
        self.documents = 0

    def node(self, kind, *key):
        key = kind, *key
        if key not in self.nodes:
            if len(self.nodes) >= LIMIT:
                raise ValueError
            self.nodes[key] = {"id": f"n{len(self.nodes) + 1}", "kind": kind}
        return self.nodes[key]["id"]

    def edge(self, start, end, relation, kind, doc, position):
        if len(self.edges) >= LIMIT:
            raise ValueError
        self.edges.append(
            {
                "from": start,
                "to": end,
                "relation": relation,
                "evidence": kind,
                "document": doc,
                "position": position,
            }
        )

    def operation(self, scope, method, route):
        key = ("operation", scope, method, route)
        if key not in self.nodes and "{" in route:
            parts = tuple(
                None if re.fullmatch(r"\{[^{}]+\}", part) else part for part in route.split("/")
            )
            self.templates.setdefault((scope, method, len(parts)), []).append((parts, route))
        return self.node(*key)

    def exercised(self, scope, method, route):
        exact = self.nodes.get(("operation", scope, method, route))
        if exact:
            return exact["id"]
        parts = route.split("/")
        match = None
        for template, path in self.templates.get((scope, method, len(parts)), []):
            if not self.comparisons_left:
                self.gaps.add("template_limit")
                return None
            self.comparisons_left -= 1
            if all(v != "" if p is None else v == p for p, v in zip(template, parts)):
                if match is not None:
                    self.gaps.add("ambiguous_route")
                    return None
                match = path
        if match is None:
            self.gaps.add("test_only_operation")
        return self.node("operation", scope, method, match or route)

    def openapi(self, scope, doc, spec):
        if not re.fullmatch(r"3\.[01]\.\d+", spec.get("openapi", "")):
            self.gaps.add("unsupported_version")
            return
        self.api_documents[scope] = doc
        links = []
        ordinal = 0
        for route, item in spec["paths"].items():
            if not _local_route(route):
                self.gaps.add("unresolved_route")
                continue
            if type(item) is not dict:
                raise ValueError
            if "$ref" in item:
                continue
            for method in METHODS:
                if method not in item:
                    continue
                ordinal += 1
                op = item[method]
                if type(op) is not dict:
                    raise ValueError
                if "$ref" in op:
                    continue
                node = self.operation(scope, method, route)
                self.edge(self.node("service", scope), node, "declares", "openapi", doc, ordinal)
                name = op.get("operationId")
                if isinstance(name, str) and name and len(name.encode("utf8")) <= 256:
                    key = scope, name
                    if key in self.operations:
                        self.gaps.add("ambiguous_operation")
                        self.operations[key] = None
                    else:
                        self.operations[key] = node
                elif name is not None:
                    self.gaps.add("unresolved_operation")
                for response in op.get("responses", {}).values():
                    if "$ref" in response:
                        continue
                    for link in response.get("links", {}).values():
                        if "operationRef" in link or "$ref" in link:
                            continue
                        links.append((node, link.get("operationId"), ordinal))
        for node, name, ordinal in links:
            target = self.operations.get((scope, name))
            if target:
                self.edge(node, target, "suggests_next", "openapi", doc, ordinal)
            else:
                self.gaps.add("unresolved_operation")

    def arazzo(self, scope, doc, spec):
        if not re.fullmatch(r"1\.0\.\d+", spec.get("arazzo", "")):
            self.gaps.add("unsupported_version")
            return
        # The single source must already have been read in this directory.
        # Never resolve an arbitrary sourceDescription URL or operationPath.
        sources = spec["sourceDescriptions"]
        if type(sources) is not list or type(spec["workflows"]) is not list:
            raise ValueError
        if (
            len(sources) != 1
            or scope not in self.api_documents
            or sources[0].get("type") != "openapi"
            or sources[0].get("url") not in ("openapi.json", "./openapi.json")
        ):
            self.gaps.add("unresolved_source")
            return
        workflows = {}
        for index, workflow in enumerate(spec["workflows"]):
            node = self.node("workflow", doc, index)
            key = workflow.get("workflowId")
            if isinstance(key, str) and key:
                if key in workflows:
                    self.gaps.add("ambiguous_workflow")
                    workflows[key] = None
                else:
                    workflows[key] = node
        for index, workflow in enumerate(spec["workflows"]):
            node = self.node("workflow", doc, index)
            dependencies = workflow.get("dependsOn", [])
            if type(dependencies) is not list or type(workflow["steps"]) is not list:
                raise ValueError
            for dependency in dependencies:
                prior = workflows.get(dependency)
                if not prior or node == prior:
                    self.gaps.add("unresolved_workflow")
                else:
                    self.edge(node, prior, "depends_on", "arazzo", doc, index + 1)
            previous = None
            for position, step in enumerate(workflow["steps"], 1):
                target = self.operations.get((scope, step.get("operationId")))
                if "operationPath" in step or "workflowId" in step or "$ref" in step:
                    target = None
                if target:
                    self.edge(node, target, "includes_step", "arazzo", doc, position)
                    if previous:
                        self.edge(previous, target, "suggests_next", "arazzo", doc, position)
                else:
                    self.gaps.add("unresolved_operation")
                if any(k in step or k in workflow for k in ("onFailure", "onSuccess")):
                    self.gaps.add("conditional_workflow")
                    previous = None
                else:
                    previous = target

    def python(self, scope, doc, kind, raw):
        if kind == "test" and scope.name == "tests" and ("service", scope.parent) in self.nodes:
            scope = scope.parent
        test = None
        test_indent = 0
        for (number, indent), tokens in _statements(raw):
            if kind == "route":
                if (
                    len(tokens) < 7
                    or tokens[0] != "@"
                    or tokens[2] != "."
                    or tokens[3] not in (*METHODS, "route")
                    or tokens[4] != "("
                ):
                    continue
                route = _literal(tokens[5])
                methods = _methods(tokens)
                if tokens[6] not in [",", ")"] or not _local_route(route) or not methods:
                    self.gaps.add("unresolved_route")
                    continue
                for method in methods:
                    self.edge(
                        self.node("service", scope),
                        self.operation(scope, method, route),
                        "declares",
                        kind,
                        doc,
                        number,
                    )
                continue
            if test and indent <= test_indent:
                test = None
            if tokens[0] == "async":
                tokens = tokens[1:]
            if len(tokens) >= 3 and tokens[0] == "def" and tokens[1].startswith("test_"):
                test_indent = indent
                test = self.node("test", doc, number)
                self.edge(self.node("service", scope), test, "declares", kind, doc, number)
                continue
            if not test:
                continue
            for i in range(len(tokens) - 5):
                if tokens[i : i + 2] != ["client", "."] or tokens[i + 3] != "(":
                    continue
                method = tokens[i + 2]
                if method not in METHODS:
                    continue
                route = _literal(tokens[i + 4]).partition("?")[0]
                if tokens[i + 5] not in [",", ")"] or not _local_route(route):
                    self.gaps.add("unresolved_route")
                    continue
                operation = self.exercised(scope, method, route)
                if operation:
                    self.edge(test, operation, "exercises", kind, doc, number)

    def lines(self, scope, doc, kind, raw):
        service = self.node("service", scope)
        table = None
        for number, line in enumerate(raw.splitlines(), 1):
            if kind == "schema":
                statement = line.partition("--")[0]
                match = re.match(
                    r"\s*CREATE\s+TABLE\s+(?:IF NOT EXISTS\s+)?(\w+)\s*\(", statement, re.IGNORECASE
                )
                if match:
                    table = self.node("entity", scope, match[1].lower())
                    self.edge(service, table, "declares", kind, doc, number)
                if table:
                    for name in re.findall(r"\bREFERENCES\s+(\w+)\s*\(", statement, re.IGNORECASE):
                        self.edge(
                            table,
                            self.node("entity", scope, name.lower()),
                            "references",
                            kind,
                            doc,
                            number,
                        )
                if ";" in statement:
                    table = None
            elif kind == "schedule" and re.match(
                r"^(?:(?:[\d*/,-]+\s+){5}|@(?:hourly|daily|weekly|monthly|yearly|reboot)\s+)\S",
                line.strip(),
            ):
                self.edge(
                    service, self.node("schedule", doc, number), "schedules", kind, doc, number
                )

    def result(self):
        return {
            "nodes": list(self.nodes.values()),
            "edges": self.edges,
            "documents": self.documents,
            "gaps": sorted(self.gaps),
            "digest": self.digest,
        }


def _graph(documents):
    graph = _Graph()
    graph.documents = len(documents)
    digest = hashlib.sha256()
    for path, kind, raw in documents:
        for field in (path.as_posix(), kind, raw):
            digest.update(hashlib.sha256(field.encode("utf8")).digest())
    graph.digest = digest.hexdigest()
    # Read declarations before test files. Resolve IDs only in the local service.
    for doc, (path, kind, raw) in sorted(
        enumerate(documents, 1), key=lambda entry: {"openapi": 0, "route": 1}.get(entry[1][1], 2)
    ):
        scope = path.parent
        if kind in {"openapi", "arazzo"}:
            spec = inventory._json(raw)
            if _inspect_json(spec):
                graph.gaps.add("unresolved_reference")
            if kind == "openapi":
                graph.openapi(scope, doc, spec)
            else:
                graph.arazzo(scope, doc, spec)
        elif kind in {"route", "test"}:
            try:
                graph.python(scope, doc, kind, raw)
            except (tokenize.TokenError, SyntaxError):
                graph.gaps.add("incomplete_python")
        else:
            graph.lines(scope, doc, kind, raw)
    return graph


def _inspect_json(document):
    references = False
    pending = [(document, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > 32 or (isinstance(value, float) and not math.isfinite(value)):
            raise ValueError
        if isinstance(value, dict):
            if "$ref" in value or "operationRef" in value:
                references = True
            pending.extend((child, depth + 1) for child in value.values())
        elif isinstance(value, list):
            pending.extend((child, depth + 1) for child in value)
    return references


def _local_graph(source):
    try:
        return _graph(_documents(inventory._local_path(os.fspath(source))))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError):
        raise ValueError("discovery_input_blocked") from None


def discover(source):
    """Inspect a stable local folder without executing or following references."""
    return _local_graph(source).result()


def operation_id(source, operation_name, expected_digest, *, document=None):
    """Resolve a privately supplied OpenAPI operationId against an exact inventory."""
    graph = _local_graph(source)
    if document is not None and (type(document) is not int or document < 1):
        raise ValueError("unresolved_operation")
    matches = [
        node
        for (scope, name), node in graph.operations.items()
        if name == operation_name and (document is None or graph.api_documents[scope] == document)
    ]
    if graph.digest != expected_digest or len(matches) != 1 or matches[0] is None:
        raise ValueError("unresolved_operation")
    return matches[0]


def demo_import():
    """Exercise the real import path on the bundled synthetic return declaration."""
    api = {
        "openapi": "3.1.0",
        "info": {"title": "Library returns", "version": "1.0"},
        "paths": {
            "/return": {
                "post": {
                    "operationId": "returnCopy",
                    "responses": {"200": {"description": "Received"}},
                }
            },
            "/loans": {
                "get": {"operationId": "checkLoans", "responses": {"200": {"description": "Loans"}}}
            },
        },
    }
    workflow = {
        "arazzo": "1.0.1",
        "info": {"title": "Return a loan", "version": "1.0"},
        "sourceDescriptions": [{"name": "library", "type": "openapi", "url": "openapi.json"}],
        "workflows": [
            {
                "workflowId": "return",
                "steps": [
                    {"stepId": "submit", "operationId": "returnCopy"},
                    {"stepId": "read", "operationId": "checkLoans"},
                ],
            }
        ],
    }
    return _graph(
        [
            (Path("openapi.json"), "openapi", json.dumps(api)),
            (Path("arazzo.json"), "arazzo", json.dumps(workflow)),
        ]
    ).result()


def review_mapping(source_graph, target_graph, source_ids, target_ids):
    """Validate an operator-selected service collapse or ordered operation binding."""

    def kinds(graph, ids):
        if type(ids) is not list or not 1 <= len(ids) <= 16:
            raise ValueError("invalid_mapping")
        nodes = {node["id"]: node["kind"] for node in graph["nodes"]}
        if any(type(key) is not str or key not in nodes for key in ids):
            raise ValueError("invalid_mapping")
        return {nodes[key] for key in ids}

    selected = kinds(source_graph, source_ids)
    if selected != kinds(target_graph, target_ids) or selected not in ({"service"}, {"operation"}):
        raise ValueError("invalid_mapping")
    if len(set(source_ids)) != len(source_ids) or (
        selected == {"service"} and len(set(target_ids)) != len(target_ids)
    ):
        raise ValueError("invalid_mapping")
    return {"source": list(source_ids), "target": list(target_ids), "kind": next(iter(selected))}
