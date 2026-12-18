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

from . import repo_technologies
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


class Lookup(Record):
    table: Name
    local: Name
    remote: Name
    columns: dict[Name, Name] = Field(min_length=1, max_length=64)


class Reader(Record):
    id: Name
    kind: Literal["sqlite", "postgres"]
    file: str = ""
    table: Name
    columns: list[Name] = Field(min_length=1, max_length=64)
    order: list[Name] = Field(min_length=1, max_length=8)
    identity: list[Name] = Field(default_factory=list, max_length=8)
    booleans: list[Name] = Field(default_factory=list, max_length=64)
    lookup: Lookup | None = None


Digest = Annotated[str, Field(pattern="^sha256:[0-9a-f]{64}$")]
MAX_SERVICES = 4


class Node(Record):
    name: Name
    image: Digest
    port: int = Field(ge=1024, le=65535)
    start: Command = []
    health: Command = []
    http: str = Field(default="", pattern=r"^(/[A-Za-z0-9._~/-]{0,255})?$")
    depends_on: list[Name] = Field(default=[], max_length=MAX_SERVICES)
    env: dict[str, str] = {}


class Action(Record):
    node: Name
    argv: Command = Field(min_length=1)


class Probe(Action):
    expect: str = Field(default="", max_length=4096)


class Graph(Record):
    schema_id: Literal["service-graph/v1"] = Field(default="service-graph/v1", alias="schema")
    nodes: list[Node] = Field(min_length=1, max_length=64)
    probe: Probe
    seed: list[Action] = Field(default=[], max_length=16)
    reset: list[Action] = Field(default=[], max_length=16)
    deadline_ms: int = Field(default=30000, ge=100, le=120000)


class Environment(Record):
    image: Annotated[str, Field(pattern="^sha256:[0-9a-f]{64}$")]
    root: str = "."
    build: list[Command] = Field(default=[], max_length=16)
    start: Command = []
    ready: str = ""
    port: int | None = Field(default=None, ge=1024, le=65535)
    seed: list[Command] = Field(default=[], max_length=16)
    invoke: Command = []
    env: dict[str, str] = {}
    locks: dict[str, Hash] = {}
    readers: list[Reader] = Field(default=[], max_length=4)
    graph: Graph | None = None


class Profile(Record):
    schema_id: Literal["runner-profile/v1"] = Field(alias="schema")
    release: Hash
    source: Environment
    target: Environment

    def export(self):
        data = super().export()
        for side in ("source", "target"):
            if data[side].get("graph") is None:
                data[side].pop("graph", None)
        return data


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
    return repo_technologies.profile(ws)


def validate_profile(data):
    profile = Profile.model_validate(data)
    for env in (profile.source, profile.target):
        if env.root != ".":
            safe_path(env.root)
        if env.graph:
            check_graph(env.graph)
        else:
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
            if reader.lookup:
                require(
                    reader.kind == "sqlite"
                    and reader.lookup.local in reader.columns
                    and reader.lookup.local not in reader.lookup.columns
                    and reader.lookup.columns.keys() <= set(reader.columns),
                    "invalid_projection",
                )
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
    layout = repo_technologies.layout(ws["target"]["language"])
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


def _stimulus(case):
    """Only hash inputs consumed by the source. Exclude labels and output selectors."""
    inputs = []
    for step in case.steps:
        b = step.source
        if b.channel in ("browser", "http"):
            headers = {key.casefold(): value for key, value in b.headers.items()}
            require(len(headers) == len(b.headers), "duplicate_header")
            body = b.body
            if b.channel == "browser":
                require(isinstance(body, list), "invalid_browser_actions")
                body = []
                for action in b.body:
                    require(isinstance(action, dict), "invalid_browser_actions")
                    kind = action.get("action")
                    if kind == "read":
                        continue
                    require(kind in ("back", "click", "fill"), "invalid_browser_actions")
                    body.append(
                        {
                            key: value
                            for key, value in action.items()
                            if key != "value" or kind == "fill"
                        }
                    )
            inputs.append(
                [b.channel, b.method if b.channel == "http" else "GET", b.path, headers, body]
            )
        else:
            inputs.append(["invoke", b.argv, b.stdin, b.files])
    return digest(inputs)


def validate_scope(data, ws, *, learning=False):
    from .repo_effects import contracts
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
        inputs = {}
        for case in op.cases:
            require(case.id not in ids, "duplicate_case")
            ids.add(case.id)
            if case.kind != "example":
                require(
                    inputs.setdefault(_stimulus(case), case.kind) == case.kind, "duplicate_stimulus"
                )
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
                control_rules.setdefault((r.id, r.step, r.at, r.path), set()).add(case.kind)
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
            contracts(case.export(), ws.get("profile"), learning=learning)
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


def equivalent_scope(left, right):
    """Compare plans by content. Order of independent items and files never matters."""

    def norm(value, key=None):
        if key in ("body", "expected", "counterexample", "headers", "files"):
            return value  # Opaque data keeps its own order.
        if isinstance(value, dict):
            return {k: norm(v, k) for k, v in sorted(value.items())}
        if isinstance(value, list):
            items = [norm(v) for v in value]
            # Steps and arguments are sequential. Other lists are unordered sets.
            if key in ("steps", "argv"):
                return items
            return sorted(items, key=lambda item: json.dumps(item, sort_keys=True))
        return value

    return norm(left) == norm(right)


def capture_identity(ws):
    """Pin the exact execution and review context independently of the observations."""
    from . import repo_driver
    from .repo_store import Denied

    worker = os.getenv("BISIM_REPO_RELEASE")
    if os.getenv("BISIM_REPO_DRIVER"):
        try:
            repo_driver.installed(worker)
        except (Denied, OSError):
            worker = "invalid"
    return digest(
        [
            engine(),
            worker,
            bool(os.getenv("BISIM_REPO_DRIVER")),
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
            ws.get("discoveries"),
            ws.get("fix"),
            ws.get("imported"),
            ws.get("automation"),
        ]
    )


def commitment(ws):
    return digest([capture_identity(ws), ws.get("baseline")])


def valid_capture(ws):
    return bool(
        ws.get("baseline")
        and ws["baseline"].get("identity") == capture_identity(ws)
        and ws["baseline"]["verdict"] == "pass"
    )


def prepare(ws, paths, args):
    action = args["action"]
    data = args.get("document")
    if action == "approve":
        require(
            args["confirm"] and ws.get("digest") == args["digest"] and valid_capture(ws),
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
            if ws.get("baseline") and not valid_capture(ws):
                invalidate(ws)
                ws["reason"] = "stale_capture"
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
    if action in ("plan", "profile") and ws.get(action):
        normalized = (
            validate_profile(data)
            if action == "profile"
            else validate_scope(data, ws, learning=ws.get("automation", {}).get("learn", False))
        )
        if json.dumps(normalized) == json.dumps(ws[action]) or (
            action == "plan" and equivalent_scope(normalized, ws[action])
        ):
            return
    learning = bool(action == "profile" and ws.get("automation", {}).get("learn"))
    if not learning:
        ws.pop("automation", None)
    if action == "profile":
        ws["profile"] = validate_profile(data)
        if ws.get("plan"):
            validate_scope(ws["plan"], ws, learning=learning)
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
    invalidate(ws)


def invalidate(ws):
    for key in (
        "grant",
        "baseline",
        "partial_capture",
        "transfer_accepted",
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
        "authorship_blocked",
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


# --- V15: bounded service graphs -------------------------------------------------


class GraphFault(Exception):
    """A typed startup diagnosis. The code is never replaced by a generic error."""

    def __init__(self, code, node="", detail=""):
        super().__init__(code)
        self.code, self.node, self.detail = code, node, detail

    def export(self):
        return {"diagnosis": self.code, "node": self.node, "detail": self.detail}


def to_graph(env):
    """Convert a legacy single environment into a one-node graph."""
    if env.graph:
        return env.graph
    node = Node(
        name="app",
        image=env.image,
        port=env.port or 8080,
        start=env.start,
        http=env.ready if env.ready.startswith("/") else "",
        health=[] if env.ready.startswith("/") else ["true"],
        env=env.env,
    )
    probe = Probe(node="app", argv=env.invoke or ["true"])
    return Graph(nodes=[node], probe=probe, seed=[Action(node="app", argv=c) for c in env.seed])


def check_graph(graph):
    names = [n.name for n in graph.nodes]
    require(len(graph.nodes) <= MAX_SERVICES, "too_many_services")
    require(len(set(names)) == len(names), "duplicate_service")
    require(all(n.http or n.health for n in graph.nodes), "missing_health_check")
    require(
        all(
            re.fullmatch("[A-Z][A-Z0-9_]{0,63}", k)
            and not re.search("SECRET|TOKEN|PASSWORD|KEY|PROXY", k)
            for n in graph.nodes
            for k in n.env
        ),
        "environment_denied",
    )
    refs = [*graph.seed, *graph.reset, graph.probe]
    require(all(a.node in names for a in refs), "unknown_service")
    # A dangling depends_on is a runtime diagnosis, not a schema error.
    return graph


def start_order(graph):
    """Dependency order. Absent targets raise missing_dependency before any start."""
    names = {n.name for n in graph.nodes}
    for node in graph.nodes:
        for dep in node.depends_on:
            if dep not in names:
                raise GraphFault("missing_dependency", node.name, dep)
    try:
        order = TopologicalSorter({n.name: n.depends_on for n in graph.nodes}).static_order()
    except Exception as exc:
        raise GraphFault("unbootable", "", "dependency_cycle") from exc
    by_name = {n.name: n for n in graph.nodes}
    return [by_name[k] for k in order]


class Clock:
    def now(self):
        import time

        return time.monotonic()

    def sleep(self, seconds):
        import time

        time.sleep(seconds)


def _poll(runner, node, clock, deadline_s):
    """Wait for one node. Diagnose by what is observable once the deadline passes."""
    end = clock.now() + deadline_s
    while True:
        if not runner.alive(node.name):
            raise GraphFault("unbootable", node.name, "process_exited")
        if runner.healthy(node):
            return
        if clock.now() >= end:
            break
        clock.sleep(min(0.25, max(0.0, end - clock.now())))
    ports = sorted(runner.listening(node.name))
    if ports and node.port not in ports:
        raise GraphFault("incorrect_port", node.name, f"declared={node.port} listening={ports}")
    raise GraphFault("late_readiness", node.name, f"deadline_ms={int(deadline_s * 1000)}")


def _observe(runner, graph, clock):
    code, out = runner.run(graph.probe.node, graph.probe.argv)
    if code != 0:
        node = next(n for n in graph.nodes if n.name == graph.probe.node)
        ports = sorted(runner.listening(node.name))
        if ports and node.port not in ports:
            raise GraphFault("incorrect_port", node.name, f"declared={node.port} listening={ports}")
        raise GraphFault("unbootable", node.name, "probe_failed")
    require(not graph.probe.expect or graph.probe.expect in out, "probe_mismatch")
    return hashlib.sha256(out.encode()).hexdigest()


def _apply(runner, actions, kind):
    for action in actions:
        code, _ = runner.run(action.node, action.argv)
        if code != 0:
            raise GraphFault("unbootable", action.node, kind + "_failed")


def run_graph(graph, runner, clock=None):
    """Start in order, wait for readiness, probe, then seed and reset twice.

    Returns {"state": digest, ...}. Two cold starts agree when `state` matches.
    Raises GraphFault with a distinct code for every failure class.
    """
    clock = clock or Clock()
    check_graph(graph)
    order = start_order(graph)
    started = set()
    try:
        for node in order:
            failed = [d for d in node.depends_on if d not in started]
            if failed:
                raise GraphFault("missing_dependency", node.name, failed[0])
            try:
                runner.start(node)
            except GraphFault:
                raise
            except Exception as exc:
                dependents = any(node.name in n.depends_on for n in graph.nodes)
                raise GraphFault(
                    "missing_dependency" if dependents else "unbootable", node.name, "start_failed"
                ) from exc
            try:
                _poll(runner, node, clock, graph.deadline_ms / 1000)
            except GraphFault as fault:
                if fault.code == "unbootable" and any(
                    node.name in n.depends_on for n in graph.nodes
                ):
                    raise GraphFault("missing_dependency", node.name, fault.detail) from fault
                raise
            started.add(node.name)
        baseline = _observe(runner, graph, clock)
        seen = []
        for _ in range(2):
            _apply(runner, graph.seed, "seed")
            seen.append(_observe(runner, graph, clock))
            _apply(runner, graph.reset, "reset")
            if graph.reset:
                require(_observe(runner, graph, clock) == baseline, "reset_incomplete")
        require(seen[0] == seen[1], "seed_not_repeatable")
        ports = {n.name: n.port for n in graph.nodes}
        return {
            "state": digest(
                {
                    "ports": ports,
                    "images": {n.name: n.image for n in graph.nodes},
                    "seeded": seen[0],
                    "baseline": baseline,
                }
            ),
            "order": [n.name for n in order],
        }
    finally:
        runner.stop()


def isolation_flags(runtime=None):
    """Flags for every graph container. Network and volume are added per run."""
    flags = [
        "--pull=never",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=10001:10001",
        "--log-driver=none",
        "--memory=512m",
        "--memory-swap=512m",
        "--cpus=1",
        "--pids-limit=128",
        "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=64m",
    ]
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY"):
        flags += ["--env", key + "=", "--env", key.lower() + "="]
    return ([f"--runtime={runtime}"] if runtime else []) + flags


class DockerRunner:
    """Execute a graph with Docker. Images must already be present (no pulls)."""

    def __init__(self, runtime=None, docker="docker", timeout=30):
        import secrets

        self.runtime, self.docker, self.timeout = runtime, docker, timeout
        self.tag = "bisim-graph-" + secrets.token_hex(8)
        self.network, self.volume, self.names = self.tag, self.tag, {}
        self.made = False

    def _docker(self, *args, check=True):
        import subprocess

        from .workload_env import clean_env

        done = subprocess.run(
            [self.docker, *args],
            capture_output=True,
            text=True,
            timeout=self.timeout,
            check=False,
            env=clean_env(),
        )
        if check and done.returncode:
            raise RuntimeError("docker_failed")
        return done

    def start(self, node):
        require(re.fullmatch("sha256:[0-9a-f]{64}", node.image), "unpinned_image")
        if not self.made:
            self._docker("network", "create", "--internal", self.network)
            self._docker("volume", "create", self.volume)
            self.made = True
        name = f"{self.tag}-{node.name}"
        args = ["run", "-d", "--rm", *isolation_flags(self.runtime), "--name", name]
        args += ["--network", self.network, "--network-alias", node.name]
        args += ["--mount", f"type=volume,src={self.volume},dst=/data,volume-nocopy"]
        for key, value in node.env.items():
            args += ["--env", f"{key}={value}"]
        args += [node.image, *node.start]
        self._docker(*args)
        self.names[node.name] = name

    def run(self, node, argv):
        done = self._docker("exec", self.names[node], *argv, check=False)
        return done.returncode, done.stdout

    def alive(self, node):
        done = self._docker("inspect", "-f", "{{.State.Running}}", self.names[node], check=False)
        return done.stdout.strip() == "true"

    def healthy(self, node):
        if node.health:
            return self.run(node.name, node.health)[0] == 0
        script = (
            "import sys,urllib.request as u\n"
            f"sys.exit(0 if u.urlopen('http://127.0.0.1:{node.port}{node.http}',timeout=2).status<500 else 1)"
        )
        return self.run(node.name, ["python3", "-c", script])[0] == 0

    def listening(self, node):
        _, out = self.run(node, ["cat", "/proc/net/tcp", "/proc/net/tcp6"])
        ports = set()
        for line in out.splitlines():
            cols = line.split()
            if len(cols) > 3 and cols[3] == "0A" and ":" in cols[1]:
                ports.add(int(cols[1].rsplit(":", 1)[1], 16))
        return ports

    def stop(self):
        for name in self.names.values():
            self._docker("rm", "-f", name, check=False)
        if self.made:
            self._docker("network", "rm", self.network, check=False)
            self._docker("volume", "rm", self.volume, check=False)
        self.names, self.made = {}, False
