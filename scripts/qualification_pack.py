"""Generate private, unapproved qualification inputs. Never install or execute a project.

--intake needs no worker. --draft generates new challenge inputs on each invocation.
Keep that output private and freeze it before capture. All expected values are hypotheses.
The operator must check locks, recipes, identities, reset, readers and expected results.
No generated document grants approval or demonstrates an upstream result.

An isolated image must supply offline toolchains and locked dependencies, including
Oniguruma for C1 and an approved npm lock for M1. C3 needs two synthetic actors, an
isolated identity bridge for X-Test-Actor and the browser, and a fixture with one
protected row. M2 also requires a separate PostgreSQL reader and consumer. Attach
these reviewed capabilities before use. Source mutations, recovery injections,
interactive CLI behavior and partial destinations require separate trials.
"""

import argparse
import json
import re
import secrets
import sys
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / "tests" / "qualification-inputs.json"
PAIRS = {
    "C1": ("jq", "gojq"),
    "C2": ("httpbin", "go_httpbin"),
    "C3": ("linkding", "linkding"),
    "M1": ("pretty_bytes", None),
    "M2": ("linkding", None),
}
KINDS = ("control", "counterexample", "challenge")


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate key.")
    return obj


def read(path, limit=65536):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Input is oversized.")
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique)


def inputs(manifest):
    if (
        set(manifest) != {"schema", "repositories"}
        or manifest["schema"] != "qualification-inputs/v1"
    ):
        raise ValueError("Invalid acquisition manifest.")
    repos = {}
    for item in manifest["repositories"]:
        if (
            set(item) != {"github", "id", "commit"}
            or item["id"] in repos
            or not re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+", item["github"])
            or not re.fullmatch(r"[0-9a-f]{40}", item["commit"])
        ):
            raise ValueError("Invalid frozen input.")
        repos[item["id"]] = item
    if set(repos) != {x for pair in PAIRS.values() for x in pair if x}:
        raise ValueError("Missing or unexpected repositories.")
    return repos


def generate(*, draft=False, singleton=False, identities=None, manifest=None):
    repos = inputs(read(MANIFEST) if manifest is None else manifest)
    if identities is not None and (
        not draft
        or set(identities) != {"release", "images"}
        or not re.fullmatch(r"[a-f0-9]{64}", identities.get("release", ""))
        or set(identities["images"]) != set(PAIRS)
        or any(
            set(pair) != {"source", "target"}
            or any(not re.fullmatch("sha256:[a-f0-9]{64}", v) for v in pair.values())
            for pair in identities["images"].values()
        )
    ):
        raise ValueError("Invalid release or image identity.")
    trials = {}
    for key, (left, right) in PAIRS.items():
        args = {
            "mode": "compare" if right else "migrate",
            "data": "move" if key == "M2" else "retain",
        }
        for side, name in (("source", left), ("target", right)):
            if name:
                args[side] = "https://github.com/" + repos[name]["github"]
                args[side + "_ref"] = repos[name]["commit"]
        if key == "M1":
            args.update(language="python")
        if key == "M2":
            args.update(language="go", store="postgres")
        trial = {"open": args, "profile": None, "plan": None, "approval": None}
        if draft:
            profile, plan = recipe(key, singleton)
            if identities:
                profile["release"] = identities["release"]
                for side in ("source", "target"):
                    profile[side]["image"] = identities["images"][key][side]
            trial.update(profile=profile, plan=plan)
        trials[key] = trial
    return {"schema": "qualification/v1", "trials": trials}


def _step(name, binding, **capture):
    return {"id": name, "source": binding, "target": binding, "capture": capture}


def _rule(name, step, path, expected, at="response", **policy):
    return dict(id=name, step=step, path=path, expected=expected, at=at, **policy)


def _single(name, kind, binding, rules):
    return {
        "id": name,
        "kind": kind,
        "actor": "operator",
        "entity": "sample",
        "steps": [_step("invoke", binding)],
        "rules": rules,
    }


def _op(name, cases):
    return {"schema": "operation/v3", "id": name, "cases": cases}


def _command(name, kind, command, stdout, exit_code=0):
    checks = [
        _rule("exit", "invoke", "/exit", exit_code),
        _rule("stdout", "invoke", "/stdout", stdout),
    ]
    if exit_code == 0:
        checks.append(_rule("stderr", "invoke", "/stderr", ""))
    return _single(name, kind, command, checks)


def filters():
    selected = ".items | map(select(.ready == true) | .id)"
    held = secrets.randbelow(900000) + 100000

    def data(*pairs):
        return {"items": [{"id": i, "ready": b} for i, b in pairs]}

    rows = [
        ("multiple", selected, data((2, True), (1, False), (2, True)), [2, 2]),
        ("none", selected, data(), []),
        ("held", selected, data((held, True), (0, False), (held, True)), [held, held]),
        ("empty", selected, data(("", True), (None, True), ("𝛑", True)), ["", None, "𝛑"]),
        ("null", ".", None, None),
        ("boundary", ". + 1", 9007199254740991, 9007199254740992),
    ]
    cases = []
    for i, (tag, expr, value, out) in enumerate(rows):
        body = json.dumps(value, ensure_ascii=False)
        for file in [False, True]:
            binding = (
                {
                    "channel": "file",
                    "argv": ["-c", expr, "sample.json"],
                    "files": {"sample.json": body},
                }
                if file
                else {"channel": "cli", "argv": ["-c", expr], "stdin": body}
            )
            cases.append(
                _command(
                    ("file." if file else "stdin.") + tag,
                    KINDS[i] if i < 3 else "control",
                    binding,
                    json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n",
                )
            )
            cases[-1]["rules"][1].update(
                normalize="json",
                reason="Parse one JSON value while preserving types, order and multiplicity.",
                counterexample='{"unexpected":true}',
            )
    cases.append(
        _command(
            "invalid",
            "counterexample",
            {"channel": "cli", "argv": ["-c", "."], "stdin": "{"},
            "",
            5,
        )
    )
    strict = []
    for kind, val in zip(KINDS, (2, 0, held)):
        command = {
            "channel": "cli",
            "argv": ["--sort-keys", "-c", "."],
            "stdin": json.dumps({"b": val, "a": False}),
        }
        expected = json.dumps({"a": False, "b": val}, separators=(",", ":")) + "\n"
        strict.append(_command("sort." + kind, kind, command, expected))
    return [_op("filter", cases), _op("sort", strict)]


SINGLETON = {
    "normalize": "singleton",
    "reason": "Accept string or singleton list at this field only.",
    "counterexample": ["missing", "extra"],
}


def revise_policy(pack):
    """Change only one reviewed path while preserving all original challenge inputs."""
    if pack["schema"] != "qualification/v1":
        raise ValueError("Invalid prior draft.")
    trial = pack["trials"]["C2"]
    (queries,) = [op for op in trial["plan"]["operations"] if op["id"] == "query"]
    for case in queries["cases"]:
        (rule,) = [r for r in case["rules"] if r["id"] == "tags"]
        if rule["path"] != "/body/args/tag" or rule.get("normalize", "strict") != "strict":
            raise ValueError("Expected a strict tag policy.")
        rule.update(SINGLETON)
    for item in pack["trials"].values():
        item["approval"] = None
    return pack


def echo(singleton):
    held = secrets.token_hex(6)
    queries = []
    bodies = []
    for kind, values, items in zip(
        KINDS, [["blue", "red"], ["blue"], [held, held, "red"]], [[2, 2], [], [held, 0, held]]
    ):
        route = "/get?" + "&".join("tag=" + value for value in values)
        binding = {"channel": "http", "path": route}
        policy = SINGLETON if singleton else {}
        expected = values if len(values) > 1 else values[0]
        queries.append(
            _single(
                "query." + kind,
                kind,
                binding,
                [
                    _rule("status", "invoke", "/status", 200),
                    _rule("tags", "invoke", "/body/args/tag", expected, **policy),
                ],
            )
        )
        body = {"active": False, "missing": None, "items": items}
        request = {"channel": "http", "method": "POST", "path": "/post", "body": body}
        bodies.append(
            _single(
                "echo." + kind,
                kind,
                request,
                [
                    _rule("status", "invoke", "/status", 200),
                    *[
                        _rule(key, "invoke", "/body/json/" + key, value)
                        for key, value in body.items()
                    ],
                ],
            )
        )
        # Explicitly review this echo endpoint as a stateless POST.
        bodies[-1]["steps"][0]["changes"] = []
    return [_op("query", queries), _op("echo", bodies)]


def format_bytes():
    samples = [
        ("1337", "1.34 kB"),
        ("1334", "1.33 kB"),
        ("0", "0 B"),
        ("1", "1 B"),
        ("9", "9 B"),
        ("10", "10 B"),
        ("99", "99 B"),
        ("100", "100 B"),
        ("998", "998 B"),
        ("999", "999 B"),
        ("1000", "1 kB"),
        ("1001", "1 kB"),
        ("1004", "1 kB"),
        ("1006", "1.01 kB"),
        ("1234", "1.23 kB"),
        ("1236", "1.24 kB"),
        ("999000", "999 kB"),
        ("999999", "1000 kB"),
        ("1000000", "1 MB"),
        ("1000001", "1 MB"),
        ("1000000000", "1 GB"),
        ("1000000000000", "1 TB"),
        (" 1337 ", "1.34 kB"),
        ("1e3", "1 kB"),
    ]
    cases = []
    for i, (value, rendered) in enumerate(samples):
        kind = "control" if i % 2 == 0 else "counterexample"
        cases.append(
            _command(
                "argument." + str(i), kind, {"channel": "cli", "argv": [value]}, rendered + "\n"
            )
        )
    for name, argv, stdin, expected in [
        ("stdin", [], "1337\n", "1.34 kB\n"),
        ("precedence", ["1337"], "999\n", "1.34 kB\n"),
        ("empty", [], "", "0 B\n"),
        ("version", ["--version"], "", "3.0.0\n"),
    ]:
        cases.append(
            _command(name, "control", {"channel": "cli", "argv": argv, "stdin": stdin}, expected)
        )
    for i, number in enumerate(secrets.SystemRandom().sample(range(200, 950), 10)):
        # Whole units provide exact hand-computable expectations. No upstream code is invoked.
        unit = 1 if i % 2 else 1000
        command = {"channel": "cli", "stdin": str(number * unit) + "\n"}
        cases.append(
            _command(f"held.{i}", "challenge", command, f"{number} {'B' if unit == 1 else 'kB'}\n")
        )
    return [_op("format", cases)]


def stateful(transfer):
    values = ("Revised", "Repeated value", "Résumé " + secrets.token_hex(6))
    cases = [_sequence(transfer, kind, title) for kind, title in zip(KINDS, values)]
    return [_op("lifecycle", cases)]


def _sequence(transfer, kind, title):
    base = "/api/bookmarks/"
    url = "https://sample.invalid/entry"
    steps = []
    checks = []

    def request(name, method, suffix, status, body=None, actor="owner_a", capture=False):
        binding = {
            "channel": "http",
            "method": method,
            "path": base + suffix,
            "body": body,
            "headers": {"X-Test-Actor": actor},
        }
        steps.append(_step(name, binding, **({"record": "/body/id"} if capture else {})))
        checks.append(_rule(name + ".status", name, "/status", status))

    initial = [[2, url, "Protected", 0]]
    updated = [[1, url, title, 0], *initial]
    request("create", "POST", "", 201, {"url": url, "title": "Original"}, capture=True)
    checks.append(_rule("initial", "create", "/rows", initial, "before"))
    checks.append(
        _rule("created", "create", "/rows", [[1, url, "Original", 0], *initial], "commit")
    )
    request("list", "GET", "", 200)
    checks.append(_rule("visible", "list", "/body/count", 1))
    duplicate = {"url": url, "title": title}
    if transfer:
        duplicate["tag_names"] = ["service", "trial"]
    request("duplicate", "POST", "", 201, duplicate)
    checks.append(_rule("updated", "duplicate", "/rows", updated, "commit"))
    request("archive", "POST", "{record}/archive/", 204)
    checks.append(_rule("archived", "archive", "/rows", [[1, url, title, 1], *initial], "commit"))
    request("archived_list", "GET", "archived/", 200)
    checks.append(_rule("in_archive", "archived_list", "/body/count", 1))
    request("unarchive", "POST", "{record}/unarchive/", 204)
    checks.append(_rule("active", "unarchive", "/rows", updated, "commit"))
    if not transfer:
        browser = {
            "channel": "browser",
            "path": "/bookmarks",
            "body": [
                {"action": "click", "role": "button", "name": "Archive"},
                {"action": "click", "role": "link", "name": "Archived"},
                {"action": "read", "role": "link", "name": title},
            ],
        }
        steps.append(_step("browser", browser))
        checks.append(_rule("ui_title", "browser", "/body/0", title))
        checks.append(
            _rule("ui_archive", "browser", "/rows", [[1, url, title, 1], *initial], "commit")
        )
        request("ui_reset", "POST", "{record}/unarchive/", 204)
        checks.append(_rule("reset", "ui_reset", "/rows", updated, "commit"))
    request("denied", "POST", "{record}/archive/", 404, actor="owner_b")
    checks.append(_rule("protected", "denied", "/rows", updated, "commit"))
    if transfer:
        checks.append(_rule("tags", "duplicate", "/body/tag_names", ["service", "trial"]))
        request("edit", "PATCH", "{record}/", 200, {"title": "After transfer"})
        checks.append(_rule("consumer", "edit", "/consumer/changes", 1, "event"))
        checks.append(
            _rule("edited", "edit", "/rows", [[1, url, "After transfer", 0], *initial], "commit")
        )
    request("delete", "DELETE", "{record}/", 204)
    checks.append(_rule("deleted", "delete", "/rows", initial, "commit"))
    return {
        "id": "sequence." + kind,
        "kind": kind,
        "actor": "owner_a",
        "entity": "entry",
        "steps": steps,
        "rules": checks,
    }


def environments(key):
    if key == "C1":
        return (
            {
                "build": [
                    ["autoreconf", "-fi"],
                    ["./configure", "--disable-shared"],
                    ["make", "-j2"],
                ],
                "invoke": ["./jq"],
            },
            {
                "build": [["go", "build", "-mod=readonly", "-o", "tool", "./cmd/gojq"]],
                "invoke": ["./tool"],
            },
        )
    if key == "C2":
        return (
            {
                "build": [
                    [
                        "python",
                        "-m",
                        "pip",
                        "install",
                        "--no-index",
                        "--no-build-isolation",
                        "--no-deps",
                        "--target",
                        "site",
                        ".",
                    ]
                ],
                "start": [
                    "python",
                    "-m",
                    "flask",
                    "--app",
                    "httpbin.core:app",
                    "run",
                    "--port",
                    "{port}",
                ],
                "ready": "/get",
            },
            {
                "build": [["go", "build", "-mod=readonly", "-o", "tool", "./cmd/go-httpbin"]],
                "start": ["./tool", "-host", "127.0.0.1", "-port", "{port}"],
                "ready": "/get",
            },
        )
    if key == "M1":
        return (
            {
                "build": [
                    ["npm", "ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund"]
                ],
                "invoke": ["node", "cli.js"],
            },
            {
                "build": [
                    ["python", "-m", "venv", "venv"],
                    [
                        "venv/bin/python",
                        "-m",
                        "pip",
                        "install",
                        "--no-index",
                        "--find-links",
                        "/wheelhouse",
                        ".",
                    ],
                ],
                "invoke": ["venv/bin/pretty-bytes"],
            },
        )
    source = {
        "build": [["mkdir", "-p", "data"], ["python", "manage.py", "migrate", "--noinput"]],
        "start": ["python", "manage.py", "runserver", "127.0.0.1:{port}", "--noreload"],
        "ready": "/health",
        "env": {"LD_ENABLE_REFRESH_FAVICONS": "false", "LD_ENABLE_SNAPSHOTS": "false"},
        "seed": [["python", "manage.py", "loaddata", "/fixtures/synthetic.json"]],
        "readers": [
            {
                "id": "rows",
                "kind": "sqlite",
                "file": "data/db.sqlite3",
                "table": "bookmarks_bookmark",
                "columns": ["owner_id", "url", "title", "is_archived"],
                "order": ["owner_id", "url"],
            }
        ],
    }
    target = (
        source
        if key == "C3"
        else {
            "build": [["go", "build", "-mod=readonly", "-o", "service", "."]],
            "start": ["./service", "-port", "{port}"],
            "ready": "/health",
        }
    )
    return source, target


def recipe(key, singleton=False):
    source, target = environments(key)
    profile = {
        "schema": "runner-profile/v1",
        "release": None,
        "source": {"image": None, **source},
        "target": {"image": None, **target},
    }
    if key == "C1":
        operations = filters()
    elif key == "C2":
        operations = echo(singleton)
    elif key == "M1":
        operations = format_bytes()
    else:
        operations = stateful(key == "M2")
    selected = [x["id"] for x in operations]
    scope = {"schema": "scope/v1", "selected": selected, "operations": operations}
    if key.startswith("M"):
        names = (
            ["pyproject.toml", "formatter.py", "test_formatter.py"]
            if key == "M1"
            else ["go.mod", "go.sum", "main.go", "service.go", "service_test.go", "schema.sql"]
        )
        scope["tasks"] = [
            {"id": "rewrite", "files": [*names, "README.md", "LICENSE"], "operations": selected}
        ]
        scope["exclusions"] = (
            {
                "terminal": "Review interactive errors, help and invalid input with the source runtime."
            }
            if key == "M1"
            else {
                "ui": "Service slice only.",
                "administration": "No administration or integrations.",
            }
        )
    return profile, scope


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--intake", action="store_true")
    mode.add_argument("--draft", action="store_true")
    mode.add_argument(
        "--revise-c2", type=Path, help="Use the same inputs with a new singleton policy."
    )
    p.add_argument(
        "--identities",
        type=Path,
        help="Private JSON with driver release and images by trial and side.",
    )
    p.add_argument(
        "--singleton",
        action="store_true",
        help="Draft the C2 compatibility policy for fresh review.",
    )
    args = p.parse_args()
    try:
        if not args.draft and (args.singleton or args.identities):
            p.error("--singleton and --identities require --draft.")
        if args.revise_c2:
            data = revise_policy(read(args.revise_c2, 2**20))
        else:
            data = generate(
                draft=args.draft,
                singleton=args.singleton,
                identities=read(args.identities) if args.identities else None,
            )
    except (ValueError, TypeError, KeyError, OSError, RecursionError):
        p.error("Check acquisition manifest, release and image identities.")
    json.dump(data, sys.stdout, ensure_ascii=True, indent=2)
    print()


if __name__ == "__main__":
    main()
