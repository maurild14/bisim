"""Bounded synthetic probes. Never import project modules into the controller."""

import re
from pathlib import PurePosixPath

from .repo_discover import DOCUMENTS, TEXT, _Full, _Side
from .repo_store import require

_KINDS = ("control", "counterexample", "challenge")
_INTEGER = re.compile(r"(?:>=|<=|==|>|<)\s*([1-9][0-9]{0,7})\b")
_STDIN = re.compile(
    r"\b(?:sys\.stdin|process\.stdin|os\.Stdin|std::cin|input\(\)|readLine\(\)|Console\.ReadLine|STDIN|stdin\.read)\b"
)
_OPTION = re.compile(r"""(?:add_argument|\.option)\(\s*["'](--[a-zA-Z][a-zA-Z0-9-]{0,40})["']""")
_SQLITE = re.compile(r"""["']([a-zA-Z0-9_./-]{1,120}\.(?:db|sqlite3?))["']""")
_TABLE = re.compile(
    r"(?i)\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?([a-z]\w*)\s*\(([^()]{1,2048})(?:\(([^()]{1,240})\)\s*)?\)"
)
_COLUMN = re.compile(r"(?i)^([a-z]\w{0,29})\s+(?:int(?:eger)?|text|bool(?:ean)?|real)\b")
_PATH = re.compile(r"(?:/[A-Za-z0-9_.~-]+|/\{\})*/?")
_JS = """import {pathToFileURL} from 'node:url';
const {default:call}=await import(pathToFileURL(process.argv[1]));
if(typeof call!=='function') throw Error();
const value=await call(process.argv[2]);
if(value===undefined) throw Error();
process.stdout.write(JSON.stringify(value)+'\\n');"""
_PY = """import importlib.util,json,sys
spec=importlib.util.spec_from_file_location('subject',sys.argv[1])
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print(json.dumps(getattr(module,sys.argv[2])(sys.argv[3]),ensure_ascii=False,separators=(',',':'),allow_nan=False))"""


def _source(root, info, entry):
    budget = 1024 * 1024
    texts = []
    for item in sorted(info["files"], key=lambda r: r["path"] != entry)[:DOCUMENTS]:
        name = item["path"]
        if (
            PurePosixPath(name).suffix not in TEXT
            or item["role"] in ("lock", "documentation", "ci", "test", "assets")
            or item["size"] > min(budget, 65536)
            or re.search(r"(?:^|/)(?:tests?|examples?|vendor|dist|benchmarks?)(?:[./_]|$)", name)
        ):
            continue
        budget -= item["size"]
        texts.append((root / name).read_bytes().decode("utf-8", "replace"))
    return "\n".join(texts)


def _readers(text):
    """Only infer a single unambiguous SQLite store with simple full-row projections."""
    files = set(_SQLITE.findall(text))
    tables = _TABLE.findall(text)
    if not files and not tables:
        return []
    require(len(files) == 1 and 1 <= len(tables) <= 4, "review_database_schema")
    result = []
    for name, ddl, composite in tables:
        columns = []
        keys = []
        if composite:
            match = re.search(r"(?i),\s*primary\s+key\s*$", ddl)
            require(match, "review_database_identity")
            keys = [k.strip() for k in composite.split(",")]
            ddl = ddl[: match.start()]
        for definition in ddl.split(","):
            column = _COLUMN.match(definition.strip())
            require(column, "review_database_columns")
            columns.append(column[1])
            if "primary key" in definition.casefold():
                keys.append(column[1])
        require(
            1 <= len(keys) <= 8 and len(set(keys)) == len(keys) and set(keys) <= set(columns),
            "review_database_identity",
        )
        owner = next(
            (k for k in ("owner_id", "tenant_id", "owner", "tenant") if k in columns), None
        )
        order = ([owner] if owner and owner not in keys and len(keys) == 1 else []) + keys
        result.append(
            {
                "id": name,
                "kind": "sqlite",
                "file": next(iter(files)),
                "table": name,
                "columns": columns,
                "order": order,
                "identity": order if len(order) > 1 else [],
            }
        )
    return result


def _library(env, detail, text):
    entry = detail["entrypoint"]
    require(entry, "review_library_entrypoint")
    module = "./" + str(PurePosixPath(entry).relative_to(detail["root"]))
    if detail["language"] in ("javascript", "typescript"):
        env["invoke"] = ["node", "--input-type=module", "-e", _JS, "--", module]
    elif detail["language"] == "python":
        names = re.findall(r"(?m)^def ([a-zA-Z]\w*)\(\s*\w+\s*(?::\s*str)?\s*\)", text)
        require(len(names) == 1, "review_library_export")
        env["invoke"] = ["python3", "-I", "-c", _PY, module, names[0]]
    else:
        require(False, "review_library_adapter")


def _arguments(text, library):
    if not library:
        boundary = _INTEGER.search(text)
        n = int(boundary[1]) if boundary else 1
        return [[str(v)] for v in (n - 1, n, n + 1)]
    # Use multiple independent inputs per role, with the final batch reserved.
    return [
        ["123", "hello", "https://example.org/a", "0", "0.1", "http:example"],
        ["", "-1.5e2", "//example.org", " 80 ", "NaN", "custom:example"],
        ["  ", "1e309", "0x10", "HTTP://example.org", "ftp://example.org", "12px"],
    ]


def _rule(step, name, at, key, value=None):
    return {"id": name, "step": step, "at": at, "path": "/" + key, "expected": value}


def _input(text, value, library):
    if library:
        return {"channel": "library", "argv": [value]}
    if _STDIN.search(text) and not re.search(r"\b(?:argv|args|Args|argparse)\b", text):
        return {"channel": "cli", "stdin": value + "\n"}
    options = set(_OPTION.findall(text))
    prefix = sorted(options) if len(options) == 1 else []
    return {"channel": "cli", "argv": [*prefix, value]}


def _case(name, kind, bindings, readers=(), changes=None):
    steps, rules = [], []
    for i, binding in enumerate(bindings):
        step = "step" + str(i + 1)
        steps.append({"id": step, "source": binding, "target": binding, "changes": changes})
        if binding["channel"] in ("http", "browser"):
            fields = ["status", "body"]
            if binding["channel"] == "http":
                fields.append("has_body")
        else:
            fields = ["exit", "stdout", "stderr"]
        rules.extend(_rule(step, step + "." + k, "response", k) for k in fields)
        for reader in readers:
            key = reader["id"]
            rules.extend(
                _rule(step, step + "." + at + "." + key, at, key, []) for at in ("before", "commit")
            )
    return {
        "id": name + "." + kind,
        "kind": kind,
        "actor": "operator",
        "entity": "subject",
        "steps": steps,
        "rules": rules,
    }


def _http(routes, text, profile, readers, combined):
    paths = [
        p for p in routes if _PATH.fullmatch(p[1]) and ".." not in p[1] and p[1].count("{}") <= 1
    ]
    if "do_DELETE" in text and len(readers) == 1 and not any(m == "delete" for m, _ in paths):
        paths.append(("delete", "/" + readers[0]["table"] + "/{}"))
    if not paths:
        paths.append(("get", profile["source"]["ready"]))
    eligible = [
        (method, path)
        for method, path in paths
        if method == "get"
        and path.rstrip("/") not in ("/ready", "/health", "/healthz", "/live", "/ping")
        or readers
        and (
            method in ("delete", "patch", "put")
            and "{}" in path
            or method == "post"
            and "{}" not in path
        )
    ]
    eligible.sort(
        key=lambda pair: (
            pair[0] != "delete",
            "{}" not in pair[1],
            pair[1] in ("/health", "/ready"),
            pair,
        )
    )
    require(eligible, "review_http_inputs")
    operations = []
    for index, (method, path) in enumerate(eligible[:4], 1):
        name = "request" + str(index)
        cases = []
        changes = [] if combined else None
        if method != "get":
            selected = [r for r in readers if "/" + r["table"] + "/" in path]
            if not selected and len(readers) == 1:
                selected = readers
            require(len(selected) == 1, "review_write_binding")
            action = {"delete": "DELETE", "post": "INSERT", "put": "UPDATE", "patch": "UPDATE"}[
                method
            ]
            changes = [selected[0]["id"] + "." + action]
        for n, kind in enumerate(_KINDS, 1):
            route = (
                path.replace("{}", str(n))
                if "{}" in path
                else path + ("", "?page=2", "?page=0")[n - 1]
            )
            bind = {"channel": "http", "method": method.upper(), "path": route}
            if method in ("post", "put", "patch"):
                reader = selected[0]
                fields = [key for key in reader["columns"] if key not in reader["order"]]
                require(fields, "review_http_payload")
                bind["path"] = path.replace("{}", str(n))
                bind["body"] = {
                    key: n * 10
                    if key in {"count", "number", "value", "amount", "quantity", "price"}
                    else n % 2 == 1
                    if key in {"done", "active", "archived"}
                    else "example-" + str(n)
                    for key in fields
                }
            cases.append(_case(name, kind, [bind], readers, changes))
        operations.append({"schema": "operation/v3", "id": name, "cases": cases})
    return operations


def generate(ws, paths, profile, details):
    from .repo_frontend import frontend

    operations = frontend(ws, paths, profile, details)
    if operations is not None:
        return operations
    texts = {
        side: _source(paths[side], info, details[side]["entrypoint"])
        for side, info in ws["inputs"].items()
    }
    source = texts["source"]
    routes = []
    if profile["source"].get("start") or ("HTTPServer(" in source and "do_GET" in source):
        side = _Side()
        try:
            side.scan(paths["source"], ws["inputs"]["source"])
        except _Full:
            require(False, "select_component")
        routes = sorted(side.routes)
        for role, text in texts.items():
            env = profile[role]
            if "HTTPServer(" in text and "sys.argv[1]" in text and "do_GET" in text:
                entry = details[role]["entrypoint"]
                require(entry and entry.endswith(".py"), "review_http_entrypoint")
                env.update(
                    start=[
                        "python3",
                        str(PurePosixPath(entry).relative_to(details[role]["root"])),
                        "{port}",
                    ],
                    ready="/",
                    invoke=[],
                )
            require(env.get("start"), "review_http_server")
            if env["ready"] == "/" and routes and ("get", "/") not in routes:
                env["ready"] = next(
                    (
                        path
                        for m, path in routes
                        if m == "get"
                        and _PATH.fullmatch(path)
                        and "{" not in path
                        and ".." not in path
                    ),
                    "/",
                )
        if "target" not in texts:
            profile["target"]["ready"] = profile["source"]["ready"]
            require(profile["target"].get("start"), "review_http_server")
        moving = ws["target"]["data"] == "move"
        if moving:
            plan = ws.get("imported", {}).get("plan")
            require(plan and plan["target"] == "postgres", "postgres_transfer_required")
            files = set(_SQLITE.findall(source))
            require(len(files) == 1, "review_database_binding")
            readers = []
            target = []
            for table in plan["tables"]:
                reader = {"kind": "sqlite", "table": table["source"], "file": next(iter(files))}
                readers.append(reader)
                keys = table["key"]
                cols = list(table["projection"])
                reader.update(
                    id=table["target"],
                    columns=[table["projection"][k] for k in cols],
                    order=[table["projection"][k] for k in keys],
                    booleans=[
                        table["projection"][k] for k in cols if table["columns"][k] == "boolean"
                    ],
                )
                reader["identity"] = reader["order"]
                target.append(
                    {
                        "kind": "postgres",
                        "id": reader["id"],
                        "table": reader["id"],
                        "columns": cols,
                        "order": keys,
                        "identity": keys,
                        "booleans": [k for k in cols if table["columns"][k] == "boolean"],
                    }
                )
        else:
            readers = _readers(source)
            target = _readers(texts["target"]) if "target" in texts else readers
            require(target == readers, "review_database_mapping")
            require(
                readers or not any(item.get("stores") for item in details.values()),
                "review_database_binding",
            )
        profile["source"]["readers"] = readers
        profile["target"]["readers"] = target
        return _http(routes, source, profile, readers, moving)
    require(ws["target"]["data"] == "retain", "review_database_binding")
    for side, text in texts.items():
        if details[side]["architecture"] == "library":
            _library(profile[side], details[side], text)
        require(not profile[side].get("start"), "review_channel_mapping")
    library = details["source"]["architecture"] == "library"
    name = "function" if library else "command"
    args = _arguments(source, library)
    readers = _readers(source)
    require(
        readers or not any(item.get("stores") for item in details.values()),
        "review_database_binding",
    )
    if readers:
        require(
            "target" not in texts or _readers(texts["target"]) == readers, "review_database_mapping"
        )
        for env in ("source", "target"):
            profile[env]["readers"] = readers
    cases = [
        _case(
            name,
            kind,
            [_input(source, v, library) for v in values],
            readers,
        )
        for kind, values in zip(_KINDS, args, strict=True)
    ]
    if "target" in texts:
        for case, values in zip(cases, args, strict=True):
            for step, value in zip(case["steps"], values, strict=True):
                step["target"] = _input(
                    texts["target"], value, details["target"]["architecture"] == "library"
                )
    return [{"schema": "operation/v3", "id": name, "cases": cases}]
