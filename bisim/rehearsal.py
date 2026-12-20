"""Phase one. A passive descriptor never becomes authority to execute code."""

import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import adapters, evaluator, harness, inventory
from .project import state_directory
from .registry import EVIDENCE_TTL
from .source import ConfigurationError

CHANNELS = ("command", "file", "image", "http", "browser")
SIDES = ("source", "target")
LIMIT = 2 * 1024 * 1024


def canonical(value) -> bytes:
    """JCS subset for bounded records with ASCII field names and exact JSON integers."""

    def validate(item, depth):
        if depth > 16:
            raise ValueError
        if type(item) is dict:
            for name, child in item.items():
                if not name.isascii():
                    raise ValueError
                validate(child, depth + 1)
        elif type(item) is list:
            for child in item:
                validate(child, depth + 1)
        elif type(item) is int:
            if abs(item) >= 2**53:
                raise ValueError
        elif item is not None and type(item) not in (bool, str):
            raise ValueError

    validate(value, 0)
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if len(data) > LIMIT:
        raise ValueError
    return data


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def engine():
    modules = (inventory, evaluator, adapters, harness)
    sources = [Path(__file__), *(Path(module.__file__) for module in modules)]
    return fingerprint([hashlib.sha256(path.read_bytes()).hexdigest() for path in sources])


def _record(schema, state, reason, action, capabilities, **fields):
    record = dict(
        schema_version=2,
        schema=schema + "/v2",
        engine=engine(),
        state=state,
        reason=reason,
        next_action=action,
        required_capabilities=capabilities,
        **fields,
    )
    return {"id": fingerprint(record), **record}


def directory(*projects):
    roots = [
        Path(path).resolve()
        for path in projects
        if path and not path.startswith(("image:", "endpoint:"))
    ]
    return retire_evidence(state_directory("migration-v2", roots))


def retire_evidence(root):
    """Remove only verifier-owned evidence names, never an adapter or user file."""
    now = time.time()
    for path in root.iterdir():
        if not re.fullmatch(r"(?:[a-f0-9]{64}\.json|challenge-[a-f0-9]{64}\.seed)", path.name):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        if now - path.stat().st_mtime >= EVIDENCE_TTL:
            path.unlink(missing_ok=True)
    return root


def failure(message, code):
    cancelled = code == 5
    reason = message if re.fullmatch("[a-z_]+", message) else "unavailable"
    return _record(
        "error",
        "cancelled" if cancelled else "error",
        "interrupted" if cancelled else reason,
        "install_adapter" if reason == "adapter_not_installed" else "check_inputs",
        [],
        error=message,
    )


def display(record):
    lines = []
    if record["schema"] == "project/v2":
        lines.append("Inventory only. Project execution is disabled.")
        for name in SIDES:
            side = record[name]
            if side is None:
                continue
            lines.append(f"{name.title()} · {side['kind']} · {len(side['components'])} components")
            for component in side["components"]:
                markers = ", ".join(component["evidence"])
                lines.append(
                    f"  {component['id']}  {component['ecosystem']} · {component['status']} · {markers}"
                )
            for edge in side["edges"]:
                lines.append(f"  {edge['from']} -> {edge['to']} · {edge['evidence']}")
            lines.extend("  " + warning for warning in side["warnings"])
            lines.append("  Confirm " + ", ".join(side["questions"]))
    elif record["schema"] == "adapter-grant/v2":
        lines.append(f"{record['adapter']} · {record['state']}")
    else:
        plan = record.get("plan", record)
        lines.append(f"{plan['operation']['id']} · {plan['channel']} · {plan['case']} · synthetic")
        if "decision" in record:
            decision = record["decision"]
            lines.append(decision["verdict"])
            for item in decision["violations"]:
                lines.append(
                    f"  {item['rule']} · expected {item['expected']} · observed {item['observed']}"
                )
            for gap in decision["coverage"]["gaps"]:
                lines.append(f"  {gap['side']} · {gap['rule']} · {gap['reason']}")
        else:
            for side, pin in plan["pins"].items():
                lines.append(f"  {side} · {pin['adapter']} · {pin['digest']}")
            lines.append(
                "Required checks: "
                + ", ".join(rule["rule"] for rule in plan["operation"]["required"])
            )
            if plan["write"]:
                lines.append("One synthetic HTTP return per fresh tenant.")
            lines.append("Preview only. Add --confirm to run.")
    return "\n".join([*lines, record["id"]])


def save(root, record):
    target = root / (record["id"] + ".json")
    data = canonical(record)
    if target.is_symlink():
        raise ValueError
    if target.is_file():
        if target.stat().st_size != len(data) or target.read_bytes() != data:
            raise ValueError
        return
    with NamedTemporaryFile(dir=root, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
    try:
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def load(root, key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError
    path = root / (key + ".json")
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > LIMIT
        or path.stat().st_nlink != 1
        or not 0 <= time.time() - path.stat().st_mtime < EVIDENCE_TTL
    ):
        raise ValueError
    raw = path.read_bytes()
    record = json.loads(raw.decode("utf-8"))
    # Exact encoding also excludes repeated keys, alternate encodings and nonfinite numbers.
    if (
        type(record) is not dict
        or canonical(record) != raw
        or record.pop("id") != key
        or fingerprint(record) != key
    ):
        raise ValueError
    if record["engine"] != engine() or record["schema_version"] != 2:
        raise ValueError
    if record["schema"] == "run/v2":
        _check_plan(record["plan"])
        decision = evaluator.evaluate(record["plan"]["operation"], *record["evidence"])
        if (
            canonical(decision) != canonical(record["decision"])
            or record["reason"] != decision["verdict"]
        ):
            raise ValueError
    elif record["schema"] != "project/v2":
        raise ValueError
    return {"id": key, **record}


def inspect(
    source,
    target=None,
    *,
    source_rev=None,
    target_rev=None,
    source_component=None,
    target_component=None,
):
    if target is None and (target_rev is not None or target_component is not None):
        raise ValueError
    left = inventory.inspect(source, source_rev, source_component)
    right = inventory.inspect(target, target_rev, target_component) if target is not None else None
    return _record(
        "project",
        "inventory",
        "execution_blocked",
        "review_components",
        [],
        source=left,
        target=right,
    )


def _match(folder, name):
    # Bind only the operation implementation. Never run a checkout, its build, or its hooks.
    base = Path(folder).absolute()
    path = base / adapters.program(name).name
    if (
        base.resolve() != base
        or path.resolve() != path
        or not path.is_file()
        or path.stat().st_nlink != 1
    ):
        raise ValueError
    with path.open("rb") as stream:
        if hashlib.sha256(stream.read(16385)).hexdigest() != adapters.digest(name):
            raise ValueError


def _scope(channel, case, write):
    if (
        channel not in CHANNELS
        or case not in adapters.CASES
        or type(write) is not bool
        or (write and channel != "http")
        or (case != "control" and channel != "command")
    ):
        raise ValueError
    required = [{"rule": "available", "type": "integer", "expected": 1}]
    capabilities = ["reset", "invoke", "observe"]
    if channel in ("http", "browser"):
        required.append({"rule": "persisted", "type": "cardinality", "expected": 1})
        capabilities.append("independent_reader")
    if write:
        capabilities.append("isolated_write")
    operation = {
        "schema": "operation/v2",
        "id": "library.return" if channel == "command" or write else "library.availability",
        "required": required,
    }
    evaluator.rules(operation)
    return operation, capabilities


def preview(channel="command", case="control", *, write=False, source=None, target=None):
    operation, capabilities = _scope(channel, case, write)
    project = None
    if source is not None or target is not None:
        if channel != "command" or not source or not target:
            raise ValueError
        project = inspect(source, target)
        for folder, name in zip((source, target), adapters.NAMES):
            _match(folder, name)
    pins = {}
    for side, name in zip(SIDES, adapters.NAMES):
        if channel == "command":
            pins[side] = {
                "adapter": name,
                "digest": adapters.digest(name),
                "identity": adapters.identity(name),
            }
        else:
            pins[side] = {
                "adapter": channel,
                "digest": harness.fingerprint(channel, side, allow_write=write),
            }
    return _record(
        "plan",
        "ready",
        "synthetic_only",
        "confirm_example",
        capabilities,
        channel=channel,
        case=case,
        write=write,
        operation=operation,
        pins=pins,
        project=project["id"] if project else None,
    )


def _check_plan(plan):
    operation, capabilities = _scope(plan["channel"], plan["case"], plan["write"])
    expected = _record(
        "plan",
        "ready",
        "synthetic_only",
        "confirm_example",
        capabilities,
        channel=plan["channel"],
        case=plan["case"],
        write=plan["write"],
        operation=operation,
        pins=plan["pins"],
        project=plan["project"],
    )
    if canonical(plan) != canonical(expected):
        raise ValueError
    for side, name in zip(SIDES, adapters.NAMES):
        adapter = name if plan["channel"] == "command" else plan["channel"]
        if plan["pins"][side]["adapter"] != adapter:
            raise ValueError


def execute(root, plan):
    _check_plan(plan)
    channel = plan["channel"]
    evidence = []
    for label, side in (("reference", "source"), ("repeat", "source"), ("target", "target")):
        pin = plan["pins"][side]
        if channel == "command":
            facts = adapters.run(
                root,
                pin["adapter"],
                plan["case"] if side == "target" else "control",
                expected_digest=pin["digest"],
                expected_identity=pin["identity"],
            )
        else:
            facts = harness.run(channel, side, expected=pin["digest"], allow_write=plan["write"])
        evidence.append({"schema": "evidence/v2", "side": label, "facts": facts})
    decision = evaluator.evaluate(plan["operation"], *evidence)
    verdict = decision["verdict"]
    action = {
        "regression": "inspect_difference",
        "inconclusive": "check_required_evidence",
        "pass": "review_scope",
    }[verdict]
    result = _record(
        "run",
        "finished",
        verdict,
        action,
        plan["required_capabilities"],
        plan=plan,
        attempt=secrets.token_hex(16),
        decision=decision,
        evidence=evidence,
    )
    save(root, result)
    return result


def viewer_action(project, payload):
    """The session can inspect its own checkout or run the two local demonstrations."""
    try:
        if payload == {}:
            return inspect(str(project))
        if payload not in (
            {"case": "control"},
            {"case": "missing"},
            {"case": "changed"},
            {"case": "http"},
        ):
            raise ValueError
        case = payload["case"]
        plan = preview("http") if case == "http" else preview(case=case)
        return execute(directory(str(project)), plan)
    except adapters.AdapterError:
        raise ConfigurationError(
            "Install both trusted adapters with the project CLI first."
        ) from None
    except (ValueError, OSError):
        raise ConfigurationError("Check the inventory limits and local example runtime.") from None


def register(commands):
    group = commands.add_parser("project", help="Inspect projects or rehearse a trusted example")
    sub = group.add_subparsers(dest="action", required=True)
    scan = sub.add_parser("inspect", help="Read bounded metadata without running project code")
    compare = sub.add_parser("compare", help="Preview or run a pinned synthetic comparison")
    for side in SIDES:
        scan.add_argument("--" + side, required=side == "source")
        scan.add_argument("--" + side + "-rev", help="Full Git commit")
        scan.add_argument("--" + side + "-component", help="Relative component directory")
        compare.add_argument("--" + side, help="Directory with the exact reviewed program")
    scan.add_argument("--save", action="store_true")
    compare.add_argument("--channel", choices=CHANNELS, default="command")
    compare.add_argument("--case", choices=adapters.CASES, default="control")
    compare.add_argument(
        "--allow-write", action="store_true", help="One synthetic HTTP return per reset"
    )
    compare.add_argument("--confirm", action="store_true")
    adapter = sub.add_parser("adapter", help="Manage trusted stdio examples")
    adapter.add_argument("change", choices=("install", "revoke"))
    adapter.add_argument("name", choices=adapters.NAMES)
    adapter.add_argument("--confirm", action="store_true", required=True)
    show = sub.add_parser("show", help="Recheck one saved inventory or result")
    show.add_argument("id")
    for parser in (show, compare, scan):
        parser.add_argument(
            "--view", action="store_true", help="Open this record in the private viewer"
        )


def dispatch(args):
    try:
        if args.action == "adapter":
            root = directory()
            name = args.name
            if args.change == "install":
                adapters.install(root, name)
                state, action = "installed", "preview_example"
            else:
                adapters.revoke(root, name)
                state, action = "revoked", "review_catalog"
            return _record("adapter-grant", state, "operator_request", action, [], adapter=name), 0
        if args.action == "show":
            record = load(directory(), args.id)
        elif args.action == "inspect":
            record = inspect(
                args.source,
                args.target,
                source_rev=args.source_rev,
                target_rev=args.target_rev,
                source_component=args.source_component,
                target_component=args.target_component,
            )
            if args.save:
                save(directory(args.source, args.target), record)
        else:
            record = preview(
                args.channel,
                args.case,
                write=args.allow_write,
                source=args.source,
                target=args.target,
            )
            if args.confirm:
                record = execute(directory(args.source, args.target), record)
        code = {"regression": 1, "inconclusive": 2}.get(record["reason"], 0)
        return record, code
    except adapters.AdapterError as error:
        raise ConfigurationError(str(error)) from None
    except (ValueError, KeyError, TypeError, OSError, RecursionError, RuntimeError):
        raise ConfigurationError(
            "Check the project input, trusted fixture, runtime and private record."
        ) from None
