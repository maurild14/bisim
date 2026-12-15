"""Local data reviews. A mapping cannot select its own input locations."""

import re
import time
from pathlib import Path

from . import rehearsal
from .data_demo import CASES, demo
from .data_evidence import reconcile, review
from .data_readers import ReaderError
from .inventory import _json
from .project import state_directory
from .source import ConfigurationError

TTL = 7 * 86400


def register(commands):
    data = commands.add_parser("data", help="Reconcile synthetic database snapshots")
    actions = data.add_subparsers(dest="action", required=True)
    run = actions.add_parser("demo", help="Compare two loans against five events")
    run.add_argument("--case", choices=CASES, default="swap")
    preview = actions.add_parser("review", help="Pin a mapping and inspect independent schemas")
    check = actions.add_parser("compare", help="Read only the reviewed data scope")
    check.add_argument("id", help="Local schema review ID")
    check.add_argument(
        "--confirm",
        action="store_true",
        required=True,
        help="Approve this mapping and confirm frozen synthetic inputs",
    )
    for cmd in (preview, check):
        cmd.add_argument("--plan", type=Path, required=True)
        for side in ("source", "target"):
            cmd.add_argument(
                "--" + side,
                action="append",
                required=True,
                metavar="LOCATION",
                help="One offline SQLite file or private reader reference per store",
            )
    for cmd in (run, check):
        cmd.add_argument("--view", action="store_true", help="Open this sanitized report locally")


def _read(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError
    return _json(raw.decode("utf-8"))


def _external(args):
    plan = _read(args.plan, 131072)
    locations = list(zip(args.source, args.target, strict=True))
    root = state_directory("data-reviews-v1", [args.project.resolve()])
    now = time.time()
    for path in root.glob("*.json"):
        if (
            re.fullmatch("[a-f0-9]{64}", path.stem)
            and not path.is_symlink()
            and path.is_file()
            and now - path.stat().st_mtime >= TTL
        ):
            path.unlink(missing_ok=True)
    if args.action == "review":
        receipt = review(plan, locations)
        rehearsal.save(root, receipt)
        return {
            "schema": "data-review/v1",
            "schema_version": 2,
            "engine": receipt["engine"],
            "id": receipt["id"],
            "state": "review",
            "reason": "schemas_pinned",
            "required_capabilities": ["read_only_snapshot"],
            "next_action": "approve_mapping",
            "stores": len(locations),
            "partitions": plan["partitions"],
        }
    if not re.fullmatch("[a-f0-9]{64}", args.id):
        raise ValueError
    path = root / (args.id + ".json")
    receipt = _read(path, 8192)
    if receipt["id"] != args.id or not 0 <= now - path.stat().st_mtime < TTL:
        raise ValueError
    return reconcile(plan, locations, receipt)


def dispatch(args):
    try:
        result = demo(args.case) if args.action == "demo" else _external(args)
    except ReaderError:
        raise ConfigurationError(
            "Reader unavailable. Check the frozen snapshot and profile."
        ) from None
    except (ValueError, TypeError, OSError, KeyError, IndexError, RecursionError, OverflowError):
        raise ConfigurationError(
            "Check the data plan, independent inputs and current review ID."
        ) from None
    return result, {"regression": 1, "inconclusive": 2}.get(result.get("verdict"), 0)


def display(result):
    if result["state"] == "review":
        return f"Schema review · {result['stores']} store pairs\nReview the mapping before comparison.\n{result['id']}"
    lines = [f"Data · {result['verdict']} · application unverified"]
    for check in result["checks"]:
        counts = check["counts"]
        lines.append(
            f"{check['checkpoint']} · {check['store']} · {check['reason']} · "
            f"{counts['source_rows']} source / {counts['target_rows']} target"
        )
        for item in check["examples"][:1]:
            lines.append(
                f"  {item['kind']} · partition {item['partition']} · item {item['ordinal']}"
            )
    return "\n".join([*lines, result["next_action"].replace("_", " ")])
