"""Reviewed data contracts. A profile can select a release, never a host command."""

from __future__ import annotations

import hashlib
import json
import os
import re
from graphlib import TopologicalSorter
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from .repo_discover import discover
from .repo_intake import safe_path
from .repo_planning import assigned_hints, order_tasks
from .repo_store import digest, require

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]{0,63}$")]
Hash = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
Command = Annotated[list[str], Field(max_length=128)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_max_length=65536)

    def export(self):
        return self.model_dump(by_alias=True, mode="json")


class Reader(Record):
    id: Name
    kind: Literal["sqlite", "postgres"]
    file: str = ""
    table: Name
    columns: list[Name] = Field(min_length=1, max_length=64)
    order: list[Name] = Field(min_length=1, max_length=8)
    identity: list[Name] = Field(default_factory=list, max_length=8)
    booleans: list[Name] = Field(default_factory=list, max_length=64)


class Environment(Record):
    image: Annotated[str, Field(pattern="^sha256:[0-9a-f]{64}$")]
    root: str = "."
    build: list[Command] = Field(default=[], max_length=16)
    start: Command = []
    ready: str = ""
    seed: list[Command] = Field(default=[], max_length=16)
    invoke: Command = []
    env: dict[str, str] = {}
    locks: dict[str, Hash] = {}
    readers: list[Reader] = Field(default=[], max_length=4)


class Profile(Record):
    schema_id: Literal["runner-profile/v1"] = Field(alias="schema")
    release: Hash
    source: Environment
    target: Environment


class Binding(Record):
    channel: Literal["cli", "file", "http", "browser", "library", "event"]
    argv: Command = []
    stdin: str = ""
    files: dict[str, str] = {}
    outputs: list[str] = []
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    path: str = "/"
    body: JsonValue = None
    headers: dict[str, str] = {}


class Step(Record):
    id: Name
    source: Binding
    target: Binding
    capture: dict[Name, str] = {}
    changes: (
        list[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,29}\.(INSERT|UPDATE|DELETE)$")]]
        | None
    ) = Field(default=None, max_length=60)


class Rule(Record):
    id: Name
    step: Name
    at: Literal["before", "response", "commit", "event"]
    path: str
    expected: JsonValue
    normalize: Literal["strict", "singleton", "object", "boolean", "json"] = "strict"
    reason: str = ""
    counterexample: JsonValue = None


class Case(Record):
    id: Name
    actor: Name
    entity: Name
    kind: Literal["control", "counterexample", "challenge", "example"]
    steps: list[Step] = Field(min_length=1, max_length=64)
    rules: list[Rule] = Field(min_length=1, max_length=128)


class Operation(Record):
    schema_id: Literal["operation/v3"] = Field(alias="schema")
    id: Name
    requires: list[Name] = []
    owner: Name = "reviewer"
    criticality: Literal["required", "optional"] = "required"
    cases: list[Case] = Field(min_length=1, max_length=256)


class Work(Record):
    id: Name
    requires: list[Name] = []
    files: list[str] = Field(min_length=1, max_length=128)
    deletes: list[str] = []
    operations: list[Name] = Field(min_length=1)
    max_bytes: int = Field(default=262144, ge=1, le=524288)
    context: str = Field(default="", max_length=4096)


class Scope(Record):
    schema_id: Literal["scope/v1"] = Field(alias="schema")
    selected: list[Name] = Field(min_length=1, max_length=128)
    operations: list[Operation] = Field(min_length=1, max_length=128)
    components: dict[Name, Literal["migrate", "retain", "replace", "retire", "blocked"]] = {}
    retirement_reasons: dict[Name, str] = {}
    exclusions: dict[Name, str] = {}
    tasks: list[Work] = Field(default=[], max_length=64)
    client: Literal["cli", "mcp", "codex", "claude"] = "cli"
    attempts: int = Field(default=3, ge=1, le=3)
    minutes: int = Field(default=30, ge=1, le=120)
    max_starts: int = Field(default=0, ge=0, le=12)
    share_context: bool = False
    inventory_reviewed: bool = False


def engine():
    folder = Path(__file__).parent
    return digest(
        [[p.name, hashlib.sha256(p.read_bytes()).hexdigest()] for p in sorted(folder.glob("*.py"))]
    )


def template(ws):
    def side(info, role):
        entries = [c for c in info.get("components", []) if c.get("entrypoint")]
        invoke = []
        if len(entries) == 1:
            entry = entries[0]
            command = {"python": "python3", "javascript": "node"}.get(entry["kind"])
            if command:
                invoke = [command, entry["entrypoint"]]
        return {
            "image": os.environ.get(f"BISIM_{role}_IMAGE", ""),
            "invoke": invoke,
            "locks": {f["path"]: f["sha256"] for f in info.get("files", []) if f["role"] == "lock"},
        }

    return {
        "schema": "runner-profile/v1",
        "release": os.environ.get("BISIM_REPO_RELEASE", ""),
        "source": side(ws["inputs"]["source"], "SOURCE"),
        "target": side(ws["inputs"].get("target", {}), "TARGET"),
    }


def validate_profile(data):
    profile = Profile.model_validate(data)
    for env in (profile.source, profile.target):
        if env.root != ".":
            safe_path(env.root)
        require(env.invoke or (env.start and env.ready.startswith("/")), "missing_entrypoint")
        require(
            all(
                re.fullmatch("[A-Z][A-Z0-9_]{0,63}", k)
                and not re.search("SECRET|TOKEN|PASSWORD|KEY|PROXY", k)
                for k in env.env
            ),
            "environment_denied",
        )
        require(len({r.id for r in env.readers}) == len(env.readers))
        for reader in env.readers:
            require(
                set(reader.order) <= set(reader.columns)
                and len(reader.columns) == len(set(reader.columns))
                and set(reader.booleans) <= set(reader.columns)
                and set(reader.identity) <= set(reader.order)
                and (not reader.identity or len(set(reader.identity)) == len(reader.identity) >= 2),
                "invalid_projection",
            )
        if any(r.kind == "postgres" for r in env.readers):
            require(
                env is profile.target
                and env.start
                and not env.seed
                and all(r.kind == "postgres" and not r.file for r in env.readers),
                "postgres_requires_transfer",
            )
        for path in (*env.locks, *(r.file for r in env.readers if r.kind == "sqlite")):
            safe_path(path)
    return profile.export()


def ordered(items):
    graph = {x.id: x.requires for x in items}
    require(
        len(graph) == len(items)
        and all(
            len(deps) == len(set(deps)) and set(deps) <= graph.keys() for deps in graph.values()
        ),
        "invalid_dependency",
    )
    by_id = {x.id: x for x in items}
    return [by_id[key] for key in TopologicalSorter(graph).static_order()]


def work_order(ws):
    """Offer an editable starting point. Nothing in this draft grants file access."""
    components = ws["inputs"]["source"]["components"]
    hints = assigned_hints(components, ws["discoveries"])
    contract = ", ".join(f"{key} {value}" for key, value in ws["target"].items() if value)
    language = (ws["target"]["language"] or "").casefold()
    layout = {
        "python": ["pyproject.toml", "main.py", "tests/test_main.py"],
        "go": ["go.mod", "main.go", "main_test.go"],
        "javascript": ["package.json", "index.js", "test/index.test.js"],
        "rust": ["Cargo.toml", "src/main.rs", "tests/application.rs"],
    }.get(language, [])
    draft = {
        "schema": "scope/v1",
        "operations": [],
        "selected": [],
        "tasks": [],
        "components": {c["id"]: "blocked" for c in components},
    }
    target = ws["inputs"].get("target", {})
    sizes = {item["path"]: item["size"] for item in target.get("files", [])}
    for component in components[:64]:
        if not layout or component["kind"] == "unknown" or ws["target"]["data"] == "only":
            continue
        remaining = 128 - len(draft["selected"])
        relevant = sorted(
            hints[component["id"]],
            key=lambda key: not key.startswith(("http.", "cli.", "browser.")),
        )[:remaining]
        if not relevant:
            continue
        prefix = component["id"] + "/" if len(components) > 1 else ""
        files = [prefix + name for name in [*layout, "README.md"]]
        cost = sum(sizes.get(name, 0) for name in files)
        if cost >= 262144:
            continue
        draft["tasks"].append(
            {
                "id": component["id"],
                "operations": relevant,
                "requires": [],
                "files": files,
                "max_bytes": cost + 262144,
                "context": f"Target · {contract}. Build an independent implementation with installation instructions and tests. Preserve unrelated files and notices. Never invoke the original program or verifier.",
            }
        )
        draft["components"][component["id"]] = "migrate"
        draft["selected"] = list(dict.fromkeys(draft["selected"] + relevant))
    return draft


def validate_scope(data, ws):
    from .repo_evaluate import equal, project

    scope = Scope.model_validate(data)
    retired = {key for key, value in scope.components.items() if value == "retire"}
    require(
        retired == scope.retirement_reasons.keys()
        and all(reason.strip() for reason in scope.retirement_reasons.values())
        and (not retired or scope.inventory_reviewed),
        "retirement_review_required",
    )
    scope.operations = ordered(scope.operations)
    selected = set(scope.selected)
    require(len(selected) == len(scope.selected) and selected <= {op.id for op in scope.operations})
    require(not selected.intersection(scope.exclusions))
    ids = set()
    for op in scope.operations:
        if op.id in selected:
            require(set(op.requires) <= selected, "unselected_dependency")
        by_kind = {case.kind for case in op.cases}
        require({"challenge", "control", "counterexample"} <= by_kind, "missing_control")
        control_rules = {}
        for case in op.cases:
            require(case.id not in ids, "duplicate_case")
            ids.add(case.id)
            steps = {step.id for step in case.steps}
            require(
                len(steps) == len(case.steps) and len({r.id for r in case.rules}) == len(case.rules)
            )
            require({r.step for r in case.rules} == steps, "missing_step_rule")
            for step in case.steps:
                for b in (step.source, step.target):
                    require(
                        b.path.startswith("/") and not b.path.startswith("//") and "#" not in b.path
                    )
                    for path in (*b.files, *b.outputs):
                        safe_path(path)
            for r in case.rules:
                require(r.path.startswith("/") and len(r.path) <= 512)
                control_rules.setdefault((r.id, r.at), set()).add(case.kind)
                if r.normalize != "strict":
                    require(
                        r.reason.strip() and r.counterexample is not None,
                        "normalizer_review_required",
                    )
                    require(
                        not equal(
                            project(r.expected, r.normalize), project(r.counterexample, r.normalize)
                        ),
                        "weak_normalizer",
                    )
                if r.at == "commit":
                    require(
                        any(
                            other.at == "before"
                            and other.path.split("/")[1] == r.path.split("/")[1]
                            for other in case.rules
                        ),
                        "missing_initial_read",
                    )
        require(
            all(
                {"control", "counterexample", "challenge"} <= kinds
                for kinds in control_rules.values()
            ),
            "uncovered_rule",
        )
    require(len(ids) <= 512, "case_limit")
    scope.tasks = order_tasks(scope.tasks, scope.operations)
    paths = set()
    for task in scope.tasks:
        require(
            set(task.operations) <= selected and task.max_bytes >= len(task.files),
            "unreachable_task",
        )
        for name in task.files + task.deletes:
            key = safe_path(name).casefold()
            require(
                key not in paths
                and not set(key.split("/")).intersection(
                    {".git", ".codex", ".claude", ".env", ".bisim", ".github", "node_modules"}
                ),
                "protected_path",
            )
            paths.add(key)
    for path in paths:
        parts = path.split("/")
        require(
            all("/".join(parts[:i]) not in paths for i in range(1, len(parts))), "file_conflict"
        )
    if scope.client in ("codex", "claude"):
        require(scope.share_context and scope.max_starts >= len(scope.tasks), "disclosure_required")
    return scope.export()


def commitment(ws):
    return digest(
        [
            engine(),
            os.getenv("BISIM_OBSERVER_IMAGE"),
            os.getenv("BISIM_REPO_ISOLATION", "runsc"),
            os.getenv("BISIM_CODEX_MODEL") if ws["plan"]["client"] == "codex" else None,
            ws["id"],
            ws["pins"],
            [i["pin"] for i in ws["inputs"].values()],
            ws["target"],
            ws.get("profile"),
            ws["plan"],
            hashlib.sha256(json.dumps(ws["plan"], separators=(",", ":")).encode()).hexdigest(),
            ws.get("baseline"),
            ws.get("discoveries"),
            ws.get("fix"),
            ws.get("imported"),
        ]
    )


def prepare(ws, paths, args):
    action = args["action"]
    data = args.get("document")
    if action == "approve":
        require(
            args["confirm"]
            and ws.get("digest") == args["digest"]
            and ws.get("baseline", {}).get("verdict") == "pass",
            "stable_capture_required",
        )
        require(commitment(ws) == args["digest"], "stale_scope")
        if ws["mode"] == "migrate" or ws.get("fix"):
            require(
                ws["plan"]["tasks"]
                and set(ws["plan"]["selected"])
                == {op for task in ws["plan"]["tasks"] for op in task["operations"]},
                "tasks_required",
            )
        require(ws["state"] in ("draft", "ready"), "preview_required")
        import time

        ws.setdefault("deadline", int(time.time()) + 60 * ws["plan"]["minutes"])
        ws.update(
            state="ready", grant=args["digest"], reason="approved", next="Run the approved scope."
        )
        return
    if action == "plan" and data is None:
        if ws.get("plan"):
            ws["digest"] = commitment(ws)
            ws["next"] = (
                "Approve this digest." if ws.get("baseline") else "Capture both source controls."
            )
        else:
            if not ws.get("discovered"):
                ws["discoveries"] = discover(paths, ws["inputs"])
                ws["discovered"] = True
            ws.update(
                reason="scope_required",
                next="Import operations, controls and challenges with plan --import.",
            )
        return
    if action == "profile":
        ws["profile"] = validate_profile(data)
    if action == "discover" or not ws.get("discovered"):
        ws["discoveries"] = discover(paths, ws["inputs"], data if action == "discover" else None)
        ws["discovered"] = True
    if action == "plan":
        ws["plan"] = validate_scope(data, ws)
        if "target" in ws["inputs"]:
            sizes = {file["path"]: file["size"] for file in ws["inputs"]["target"]["files"]}
            for task in ws["plan"]["tasks"]:
                total = sum(sizes.get(path, 0) for path in task["files"] + task["deletes"])
                require(total < task["max_bytes"], "unreachable_task")
                require(all(path in sizes for path in task["deletes"]), "missing_preimage")
    for key in (
        "grant",
        "baseline",
        "task",
        "candidate",
        "digest",
        "deadline",
        "delivery",
        "progress",
        "last",
        "accepted",
        "review_diff",
        "starts",
        "completed",
        "author_error",
        "feedback",
    ):
        ws.pop(key, None)
    ws.update(
        state="draft",
        attempts=[],
        reason="preview",
        next="Review bindings and capture the source."
        if ws.get("plan")
        else "Import a reviewed scope.",
    )
    if ws.get("plan"):
        ws["digest"] = commitment(ws)
