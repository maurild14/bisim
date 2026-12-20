"""Synthetic rehearsals and grant-scoped CLI and MCP clients."""

import json
import sys
from pathlib import Path

from . import transfer, transfer_verify
from . import transfer_plan as plans
from .inventory import _json
from .project import private_directory
from .registry import Registry
from .rehearsal import canonical
from .source import ConfigurationError, project_root


def register(commands):
    parser = commands.add_parser("transfer", help="Rehearse a synthetic data transfer and recovery")
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("plan", "recipe", "demo", "check"):
        sub = actions.add_parser(
            name,
            help={
                "plan": "Preview a synthetic library plan",
                "recipe": "Write a sample proposal",
                "demo": "Reproduce swapped loans and run the correction",
                "check": "Verify one proposal from standard input without authorizing export",
            }[name],
        )
        for field, choices, default in [
            ("target", plans.TARGETS, "sqlite"),
            ("mode", plans.MODES, "combined"),
            ("interrupt", plans.INTERRUPTS, "after"),
            ("recovery", plans.RECOVERY, "reverse"),
        ]:
            sub.add_argument("--" + field, choices=choices, default=default)
        for budget in ("pause", "recovery"):
            sub.add_argument("--" + budget + "-ms", type=int, default=60000)
        if name == "recipe":
            sub.add_argument("--case", choices=plans.SAMPLES, default="correct")
        if name in ("demo", "check"):
            sub.add_argument(
                "--confirm", action="store_true", help="Allow a disposable PostgreSQL 17 container"
            )
    sub = actions.add_parser("replay", help="Recheck a transfer kit from standard input")
    sub.add_argument("--confirm", action="store_true", help="Allow disposable PostgreSQL 17")
    sub = actions.add_parser("incremental", help="Run the isolated PostgreSQL 18 experiment")
    sub.add_argument("--case", choices=("clean", "gap"), default="clean")
    sub.add_argument("--confirm", action="store_true", required=True)
    for name in ("read", "submit", "mcp"):
        actions.add_parser(
            name,
            help={
                "read": "Read approved synthetic context",
                "submit": "Submit one proposal from stdin",
                "mcp": "Serve read and submit over stdio",
            }[name],
        ).add_argument("token")


def _registry(args):
    return Registry(private_directory(project_root(args.project), create=False))


def _input(limit=8192):
    raw = sys.stdin.buffer.read(limit + 1)
    plans.require(len(raw) <= limit)
    data = _json(raw.decode("utf-8-sig"))
    canonical(data)
    if "schema_version" in data:
        plans.require(data.pop("schema_version") == 2)
    return data


def serve_task(args):
    from .protocol import Stdio, serve

    registry = _registry(args)

    class Author(Stdio):
        def check(self):
            transfer.read(registry, args.token, probe=True)

        def inventory(self):
            schema = _json(
                Path(__file__).with_name("schemas").joinpath("transfer-bundle.json").read_bytes()
            )
            return [
                {
                    "name": "read_transfer",
                    "description": "Read the approved transfer context.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True, "openWorldHint": False},
                },
                {
                    "name": "submit_transfer",
                    "description": "Submit one bundle for review.",
                    "inputSchema": schema,
                    "annotations": {
                        "readOnlyHint": False,
                        "destructiveHint": False,
                        "idempotentHint": True,
                        "openWorldHint": False,
                    },
                },
            ]

        def invoke(self, name, arguments):
            if name == "read_transfer" and not arguments:
                return transfer.read(registry, args.token)
            if name == "submit_transfer":
                return transfer.submit(registry, args.token, arguments)
            raise ValueError

    serve(Author(), sys.stdin.buffer, sys.stdout.buffer)
    return 0


def dispatch(args):
    try:
        action = args.action
        if action == "replay":
            result = transfer.replay(_input(65536), args.confirm)
            return result, {"pass": 0, "regression": 1, "inconclusive": 2}[result["verdict"]]
        if action == "incremental":
            from .transfer_incremental import run

            report = run(args.case)
            return report, {"pass": 0, "regression": 1, "inconclusive": 2}[report["verdict"]]
        if action == "read":
            return transfer.read(_registry(args), args.token), 0
        if action == "submit":
            return transfer.submit(_registry(args), args.token, _input()), 0
        plan = plans.build(
            args.target, args.mode, args.interrupt, args.recovery, args.pause_ms, args.recovery_ms
        )
        if action == "plan":
            return plan, 0
        if action == "recipe":
            return plans.recipe(plan, args.case), 0
        if args.target == "postgres" and not args.confirm:
            raise ConfigurationError("Review the disposable PostgreSQL profile and use --confirm.")
        if action == "check":
            result = transfer_verify.verify(plan, _input())
            return result, {"pass": 0, "regression": 1, "inconclusive": 2}[result["verdict"]]
        failure = transfer_verify.verify(plan, plans.recipe(plan, "swap"))
        correction = transfer_verify.verify(plan, plans.recipe(plan))
        ok = failure["verdict"] == "regression" and correction["verdict"] == "pass"
        return {
            "schema": "transfer-demo/v2",
            "plan": plan,
            "state": "unreviewed",
            "failure": failure,
            "correction": correction,
        }, 0 if ok else 2
    except (ValueError, KeyError, IndexError, RecursionError, TypeError, OSError):
        raise ConfigurationError("Invalid transfer input or unavailable evidence.") from None


def display(report):
    if report["schema"] != "transfer-demo/v2":
        return json.dumps(report, indent=2)
    failure, control = report["failure"], report["correction"]
    if not failure["differences"]:
        return "Hold. Could not reproduce the mismatch. Check the local runner."
    first = failure["differences"][0]
    return "\n".join(
        [
            f"Hold at {first['stage']} · {first['rule']} · {first['key']}",
            f"Expected {first['expected']} · observed {first['observed']}",
            f"Correction · {control['reconciled']}/{control['total']} loans · {control['chunks']} chunks · {control['reason']}",
            f"{control['recommendation'].title()} for this rehearsal only. No approval granted.",
        ]
    )
