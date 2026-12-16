"""Bounded suggestions for owner review. A match here is never proof of behavior."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import PurePosixPath
from urllib.parse import unquote

from . import inventory
from .discovery_import import METHODS, _local_route
from .rehearsal import fingerprint
from .repo_intake import safe_path

LIMIT = 500
DOCUMENTS = 512
ROLES = {
    "button",
    "link",
    "checkbox",
    "radio",
    "combobox",
    "option",
    "textbox",
    "heading",
    "status",
    "row",
    "cell",
    "tab",
    "switch",
    "searchbox",
    "spinbutton",
}
LABELS = {
    "http": "HTTP endpoint",
    "workflow": "API workflow",
    "job": "Scheduled job",
    "browser": "Browser control",
    "test": "Integration test",
    "file": "File operation",
    "cli": "Command",
    "schema": "Schema change",
    "recording": "Recorded sequence",
}
HTTP = re.compile(
    r"""\b(?:\w+\.)?(get|post|put|patch|delete|head|options|trace|route|path|HandleFunc|Handle)\s*\(\s*["']([^"'\r\n]{1,512})["']""",
    re.IGNORECASE,
)
TEST = re.compile(
    r"""\b(?:def\s+(test_\w+)|func\s+(Test\w+)|(?:it|test|describe)\s*\(\s*['"]([^'"]{1,120})['"])"""
)
DDL = re.compile(
    r"\b(create|alter|drop)\s+(table|index|trigger|view)\s+(?:if\s+not\s+exists\s+)?(\w+)",
    re.IGNORECASE,
)
CONTROL = re.compile(
    r"""<(button|input|select|form|textarea|a)\b([^>]{0,256})>([^<]{0,100})""", re.IGNORECASE
)
CLI = re.compile(
    r"""(?:^\s*\$\s+|\b(?:add_argument|option|argument)\(\s*["']|^\s*usage:\s*)([a-z0-9_.-]+)""",
    re.IGNORECASE,
)
CRON = re.compile(r"^(?:@(?:daily|hourly|monthly|yearly|weekly|reboot)\s+|(?:[\d*/,-]+\s+){5})\S")
TEXT = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".cjs",
    ".mjs",
    ".java",
    ".cs",
    ".rb",
    ".php",
    ".rs",
    ".go",
    ".c",
    ".cpp",
    ".cc",
    ".cxx",
    ".kt",
    ".kts",
    ".swift",
    ".dart",
    ".html",
    ".htm",
    ".vue",
    ".svelte",
    ".sql",
    ".md",
    ".rst",
    ".txt",
    ".sh",
    ".json",
    ".yaml",
    ".yml",
}


def _check(ok):
    if not ok:
        raise ValueError("invalid_recording")


def _text(value):
    return isinstance(value, str) and re.fullmatch("[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}", value)


def _step(step):
    _check(type(step) is dict)
    if step == {"action": "back"}:
        return
    action = step.get("action")
    _check(action in ("click", "read", "fill"))
    keys = {"action"}
    if action == "fill":
        _check(_text(step.get("value")))
        keys.add("value")
    if "handle" in step:
        _check(_text(step["handle"]))
        keys.add("handle")
    else:
        _check(_text(step.get("role")) and step["role"] in ROLES and _text(step.get("name")))
        keys.update(("role", "name"))
    _check(keys == step.keys())


def _record(draft):
    _check(type(draft) is dict and draft.keys() == {"actor", "reset", "steps"})
    _check(_text(draft["actor"]) and draft["reset"] == "fresh")
    _check(type(draft["steps"]) is list and len(draft["steps"]) <= 32)
    for step in draft["steps"]:
        _step(step)


def recording_step(draft, step):
    """Edit a local semantic recording without executing the action or approving a binding."""
    if step == {"action": "cancel"}:
        return None
    _record(draft)
    if step == {"action": "retry"}:
        return draft
    if step == {"action": "undo"}:
        return {**draft, "steps": draft["steps"][:-1]}
    _step(step)
    _check(len(draft["steps"]) < 32)
    return {**draft, "steps": [*draft["steps"], step]}


def _yaml(raw):
    # Read scalar text only. Forbid aliases, tags and duplicate keys before construction.
    try:
        import yaml
    except ImportError:
        raise ValueError from None
    try:
        depth = 0
        for count, event in enumerate(yaml.parse(raw, Loader=yaml.BaseLoader)):
            if count >= 10000 or getattr(event, "anchor", None) or getattr(event, "tag", None):
                raise ValueError
            if isinstance(event, yaml.events.CollectionStartEvent):
                depth += 1
                if depth > 32:
                    raise ValueError
            elif isinstance(event, yaml.events.CollectionEndEvent):
                depth -= 1

        def read(node):
            if isinstance(node, yaml.ScalarNode):
                return node.value
            if isinstance(node, yaml.SequenceNode):
                return [read(v) for v in node.value]
            if not isinstance(node, yaml.MappingNode):
                raise TypeError
            return inventory._unique([(read(k), read(v)) for k, v in node.value])

        return read(yaml.compose(raw, Loader=yaml.BaseLoader))
    except yaml.YAMLError:
        raise ValueError from None


def _resolve(docs, name, item):
    """Follow bounded local JSON pointers in files already admitted by the broker."""
    for _ in range(12):
        if not isinstance(item, dict):
            raise TypeError
        if "$ref" not in item:
            return name, item
        file, _, pointer = item["$ref"].partition("#")
        if file:
            path = PurePosixPath(name).parent / safe_path(file.removeprefix("./"))
            name = str(path)
        item = docs[name]
        if pointer:
            pointer = unquote(pointer, errors="strict")
            if not pointer.startswith("/"):
                raise ValueError
            for token in pointer.split("/")[1:]:
                key = token.replace("~1", "/").replace("~0", "~")
                item = item[int(key)] if type(item) is list else item[key]
    raise ValueError


def _route(path):
    if not _local_route(path):
        raise ValueError
    return re.sub(r"(?<=/)(?:<[^/]+>|:\w+|\{[^/]+\})(?=/|$)", "{}", path)


class _Full(Exception):
    pass


class _Side:
    def __init__(self):
        self.rows = defaultdict(list)
        self.gaps = set()
        self.docs = {}
        self.names = {}
        self.labels = {}
        self.routes = set()
        self.count = 0

    def add(self, kind, key, path, position, basis, signature=None):
        if self.count >= LIMIT:
            raise _Full
        self.count += 1
        ident = kind + "." + fingerprint([kind, key])[:20]
        if kind == "http" and key[0] in METHODS:
            self.labels[ident] = key[0].upper() + " endpoint"
            self.routes.add(tuple(key))
        evidence = {"path": path, "line": position, "origin": basis}
        self.rows[ident].append((evidence, signature))

    def scan(self, root, record):
        budget = inventory.TOTAL_BYTES * 2
        count = 0

        # Prefer interface documents over large implementation trees.
        def priority(row):
            name = row["path"].lower()
            first = any(k in name for k in ("openapi", "swagger", "arazzo", "route", "urls.py"))
            return not first, row["role"] != "entrypoint", name

        for row in sorted(record["files"], key=priority):
            path = PurePosixPath(row["path"])
            if path.suffix not in TEXT and path.name not in ("crontab", "Procfile", "Makefile"):
                continue
            if row["role"] in ("lock", "assets"):
                continue
            if row["size"] > min(inventory.FILE_BYTES, budget):
                self.gaps.add("discovery_limit")
                continue
            count += 1
            if count > DOCUMENTS:
                raise _Full
            budget -= row["size"]
            try:
                raw = inventory._read(root / path).decode("utf-8-sig")
                if path.suffix in (".json", ".yaml", ".yml"):
                    doc = inventory._json(raw) if path.suffix == ".json" else _yaml(raw)
                    if isinstance(doc, dict):
                        self.docs[str(path)] = doc
                    if path.name == "package.json" and doc.get("bin"):
                        self.add("cli", "entrypoint", str(path), None, "manifest")
                else:
                    self.hints(row, raw)
            except (OSError, ValueError, AttributeError, TypeError, RecursionError, OverflowError):
                self.gaps.add("unreadable_document")
        for path, doc in self.docs.items():
            if "openapi" in doc:
                self.openapi(path, doc)
        for path, doc in self.docs.items():
            if "arazzo" in doc:
                self.workflows(path, doc)

    def openapi(self, path, doc):
        if not re.fullmatch(r"3\.[01]\.\d+", str(doc["openapi"])) or not isinstance(
            doc.get("paths"), dict
        ):
            self.gaps.add("unsupported_specification")
            return
        for route, entry in doc["paths"].items():
            try:
                origin, entry = _resolve(self.docs, path, entry)
                for method in METHODS:
                    if method not in entry:
                        continue
                    definition, op = _resolve(self.docs, origin, entry[method])
                    key = [method, _route(route)]
                    if "operationId" in op:
                        ref = (path, op["operationId"])
                        if ref in self.names:
                            self.names[ref] = None
                            self.gaps.add("ambiguous_operation")
                        else:
                            self.names[ref] = key
                    contract = {
                        k: op[k]
                        for k in ("parameters", "requestBody", "responses", "security")
                        if k in op
                    }
                    self.add("http", key, definition, None, "openapi", fingerprint(contract))
            except (TypeError, KeyError, AttributeError, ValueError, IndexError, RecursionError):
                self.gaps.add("unresolved_reference")

    def workflows(self, path, doc):
        try:
            if not re.fullmatch(r"1\.0\.\d+", str(doc["arazzo"])):
                raise ValueError
            sources = [
                str(PurePosixPath(path).parent / safe_path(source["url"].removeprefix("./")))
                for source in doc["sourceDescriptions"]
                if source["type"] == "openapi"
            ]
            if len(sources) != 1 or sources[0] not in self.docs:
                raise ValueError
            for flow in doc["workflows"]:
                actions = [self.names[sources[0], s["operationId"]] for s in flow["steps"]]
                if not actions or not all(actions):
                    raise ValueError
                self.add("workflow", actions, path, None, "arazzo")
        except (TypeError, KeyError, AttributeError, ValueError, RecursionError):
            self.gaps.add("unresolved_workflow")

    def hints(self, row, raw):
        path = row["path"]
        if row["role"] == "entrypoint":
            self.add("cli", "entrypoint", path, None, "entrypoint")
        for pos, line in enumerate(raw.splitlines(), 1):
            if len(line) > 4096:
                self.gaps.add("line_limit")
                continue

            def hint(kind, key, pos=pos):
                self.add(kind, key, path, pos, "static")

            for match in HTTP.finditer(line):
                method, route = match.groups()
                method = method.lower()
                if method in ("handlefunc", "handle") and " " in route:
                    method, route = route.split(" ", 1)
                    method = method.lower()
                if method == "path" and not route.startswith("/"):
                    route = "/" + route
                route = route.partition("?")[0]
                if not _local_route(route):
                    continue
                methods = [method]
                if method == "route":
                    methods = re.findall(
                        r"""['"](GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|TRACE)['"]""",
                        line,
                        re.IGNORECASE,
                    )
                    if not methods:
                        methods = ["unknown" if "methods" in line else "get"]
                for m in methods:
                    hint("http", [m.lower(), _route(route)])
            for match in TEST.finditer(line):
                hint("test", next(x for x in match.groups() if x))
            for match in DDL.finditer(line):
                hint("schema", list(match.groups()))
            for match in CONTROL.finditer(line):
                hint("browser", list(match.groups()))
            if ("cron" in path.lower() and CRON.match(line.strip())) or re.search(
                r"@(?:scheduled|shared_task|app\.task)\b", line, re.IGNORECASE
            ):
                hint("job", line.strip())
            if match := CLI.search(line):
                hint("cli", match[1])
                if "<" in line or ">" in line:
                    hint("file", match[1])


def _status(a, b):
    if not a:
        return "candidate-only"
    if not b:
        return "missing"
    if len(a) > 1 and len(b) > 1:
        return "ambiguous"
    if len(a) > 1:
        return "many-to-one"
    if len(b) > 1:
        return "one-to-many"
    if a[0][1] and b[0][1] and a[0][1] != b[0][1]:
        return "ambiguous"
    return "matched"


def discover(paths, inputs, recordings=None):
    """Build a review draft without returning arbitrary file contents or action values."""
    if recordings is not None:
        _check(type(recordings) is dict and recordings.keys() == {"schema", "source", "target"})
        _check(recordings["schema"] == "recordings/v1")
    sides = {}
    gaps = set()
    for name in ("source", "target"):
        side = sides[name] = _Side()
        if recordings is not None:
            items = recordings[name]
            _check(type(items) is list and len(items) <= 32)
            for i, item in enumerate(items, 1):
                _record(item)
                _check(item["steps"])
                side.add("recording", item, None, i, "imported_claim")
        if name in inputs and name in paths:
            try:
                side.scan(paths[name], inputs[name])
            except _Full:
                side.gaps.add("discovery_limit")
            if not side.rows:
                side.gaps.add("no_recognized_operations")
        gaps.update(name + "." + gap for gap in side.gaps)

    left, right = sides["source"].rows, sides["target"].rows
    rows = []
    for key in sorted(left.keys() | right.keys()):
        a, b = left[key], right[key]
        kind = key.split(".")[0]
        status = _status(a, b)
        basis = "Static interface hint. Confirm actors, effects and bindings."
        if kind == "recording":
            basis = "Imported claim. Replay with independent observations."
        elif status == "ambiguous":
            basis = "Conflicting signatures or multiple declarations. Review the mapping."
        elif kind == "http":
            basis = "Method and route shape. Confirm inputs, outputs and state transitions."
        rows.append(
            {
                "id": key,
                "label": sides["source"].labels.get(
                    key, sides["target"].labels.get(key, LABELS[kind])
                )
                + " "
                + key[-6:],
                "status": status,
                "basis": basis,
                "source": [r[0] for r in a],
                "target": [r[0] for r in b],
            }
        )
    if len(rows) + len(gaps) > LIMIT:
        gaps.add("discovery_limit")
    rows = rows[: LIMIT - len(gaps)]
    for gap in sorted(gaps):
        rows.append(
            {
                "id": "gap." + gap,
                "label": "Unverified surface",
                "status": "unsupported",
                "basis": gap,
                "source": [],
                "target": [],
            }
        )
    return rows
