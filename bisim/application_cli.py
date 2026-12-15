"""Local author transport. Review authority stays in the authenticated viewer."""

import os
import sys
from pathlib import Path

from . import application as app
from . import application_plan as plans
from . import application_runtime as runtime
from .application_store import identifier, require
from .inventory import _json
from .project import private_directory, state_directory
from .registry import Registry
from .rehearsal import canonical
from .source import ConfigurationError, project_root


def register(commands):
    command = commands.add_parser("application", help="Delegate and verify library returns")
    actions = command.add_subparsers(dest="action", required=True)
    for name in ("template", "plan", "recipe", "demo", "scaffold"):
        p = actions.add_parser(
            name,
            help={
                "template": "Print an editable synthetic specification",
                "plan": "Validate a specification from standard input",
                "recipe": "Generate a sample bundle without reading a grant",
                "demo": "Reproduce a discrepancy and verify a correction locally",
                "scaffold": "Create a fresh synthetic base for a downloaded patch",
            }[name],
        )
        if name != "plan":
            p.add_argument("--target", choices=("blank", "partial"), default="blank")
        if name == "scaffold":
            p.add_argument("--tree", type=Path, required=True)
        if name in ("recipe", "demo"):
            options = ("branch", "dependency", "repeat")
            p.add_argument(
                "--case",
                choices=(*options, "correct") if name == "recipe" else options,
                default="branch",
            )
    for name, description in (
        ("read", "Read approved context"),
        ("submit", "Submit a JSON bundle on standard input"),
        ("mcp", "Serve one authorized task over standard streams"),
    ):
        actions.add_parser(name, help=description).add_argument("token")
    check = actions.add_parser("check", help="Recheck the exact accepted tree on disk")
    check.add_argument("id")
    check.add_argument("--tree", type=Path, required=True)


def _input():
    data = sys.stdin.buffer.read(8193)
    require(len(data) <= 8192, "Expected at most 8192 bytes of JSON.")
    result = _json(data.decode("utf-8-sig"))
    canonical(result)
    if "schema_version" in result:
        require(result.pop("schema_version") == 2)
    return result


def _registry(args):
    # A signed-in session works from an empty directory. Its environment contains
    # only an opaque project namespace for this transport, never a checkout path.
    key = os.environ.get("BISIM_APPLICATION_NAMESPACE")
    if key and args.action in ("read", "submit"):
        return Registry(state_directory(identifier(key, 64), [], create=False))
    return Registry(private_directory(project_root(args.project), create=False))


def serve_task(args):
    from .protocol import Stdio, serve

    class Tools(Stdio):
        def check(self):
            app.read(registry, args.token, "mcp", probe=True)

        def inventory(self):
            schema = _json(
                Path(__file__).with_name("schemas").joinpath("application-bundle.json").read_bytes()
            )
            return [
                {
                    "name": "read_application",
                    "description": "Read the approved SQL task.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True, "openWorldHint": False},
                },
                {
                    "name": "submit_application",
                    "description": "Submit one bundle for independent verification.",
                    "inputSchema": schema,
                    "annotations": {
                        "readOnlyHint": False,
                        "destructiveHint": False,
                        "openWorldHint": False,
                        "idempotentHint": True,
                    },
                },
            ]

        def invoke(self, name, arguments):
            if name == "read_application" and not arguments:
                return app.read(registry, args.token, "mcp")
            if name == "submit_application":
                return app.submit(registry, args.token, arguments, "mcp")
            raise ValueError

    registry = _registry(args)
    serve(Tools(), sys.stdin.buffer, sys.stdout.buffer)
    return 0


def dispatch(args):
    try:
        op = args.action
        if op == "plan":
            return plans.build(_input())
        if op in ("template", "recipe", "demo", "scaffold"):
            spec = plans.template(args.target)
            if op == "template":
                return spec
            plan = plans.build(spec)
            if op == "scaffold":
                root = Path(os.path.abspath(args.tree))
                require(root.parent.resolve(strict=True) == root.parent)
                root.mkdir(mode=0o700)
                for path, contents in plans.base_tree(plan).items():
                    with (root / path).open("xb") as out:
                        out.write(contents.encode("ascii"))
                require(app.read_tree(root) == plans.base_tree(plan))
                return {
                    "schema": "application-base/v2",
                    "base": plan["base"],
                    "target": args.target,
                }
            tree = runtime.recipe(args.case)
            proposal = plans.bundle(plan, tree)
            if op == "recipe":
                return proposal
            failure = runtime.verify(plans.apply(plan, proposal))
            correction = plans.bundle(plan, runtime.recipe("correct"))
            control = runtime.verify(
                plans.apply(plan, correction), failure["differences"][0]["case"]
            )
            require(
                failure["verdict"] == "regression" and app._passed(control, plan),
                "Could not reproduce both controls.",
            )
            return {
                "schema": "application-demo/v2",
                "engine": app.engine(),
                "target": args.target,
                "failure": failure,
                "correction": control,
                "state": "unreviewed",
            }
        registry = _registry(args)
        if op == "read":
            return app.read(registry, args.token)
        if op == "submit":
            return app.submit(registry, args.token, _input())
        return app.check_integrated(registry, args.id, args.tree)
    except (ValueError, KeyError, IndexError, RecursionError, TypeError, OSError):
        raise ConfigurationError("Invalid application input or unavailable evidence.") from None
