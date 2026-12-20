"""Local automation and read-only consumers of the same decision."""

import base64
import json
import sys
from pathlib import Path

from .repo_store import Denied, new_output, uid

FIELDS = ("provider", "model", "effort")
ROLES = ("analyst", "author", "reviewer")


def register(parser):
    actions = parser.add_subparsers(dest="operation", required=True)
    for name in (
        "start",
        "status",
        "resume",
        "stop",
        "repair",
        "cases",
        "capabilities",
        "recent",
        "download",
        "ci",
        "mcp",
    ):
        cmd = actions.add_parser(name)
        if name == "start":
            cmd.add_argument("source")
            cmd.add_argument("language", nargs="?", default="")
            cmd.add_argument("--mode", choices=("inspect", "compare", "migrate"), default="migrate")
            cmd.add_argument("--target")
            cmd.add_argument("--key")
            cmd.add_argument("--profile", help="Bind the profile shown by inspection")
        elif name not in ("capabilities", "recent"):
            cmd.add_argument("id")
        if name in ("start", "repair"):
            cmd.add_argument(
                "--export",
                action="store_true",
                help="Authorize private packaging and clean installation",
            )
            for prefix in ("", *ROLES):
                for field in FIELDS:
                    cmd.add_argument("--" + (prefix + "-" if prefix else "") + field)
        if name == "cases":
            cmd.add_argument("file", help='JSON list of {"args": [...]} cases')
        if name == "ci":
            cmd.add_argument("--project", action="store_true")
        if name == "download":
            cmd.add_argument("--out", required=True)
        if name == "resume":
            cmd.add_argument(
                "--acknowledge",
                action="store_true",
                help="Accept unconfirmed provider starts as spent before resuming",
            )


def serve_report(jobs, key):
    from .protocol import Stdio, serve

    class Report(Stdio):
        def check(self):
            jobs.status(key)

        def inventory(self):
            return [
                {
                    "name": "read_report",
                    "description": "Read the current scoped automatic decision.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True, "openWorldHint": False},
                }
            ]

        def invoke(self, name, arguments):
            if name != "read_report" or arguments:
                raise Denied("read_only")
            report = jobs.status(key)
            # MCP serializes the payload twice, as text and structured content.
            # Preserve the exact current receipt even when the inventory or log is large.
            if len(json.dumps(report)) > 4500:
                fields = {
                    "schema",
                    "id",
                    "state",
                    "mode",
                    "revision",
                    "project_verified",
                    "counts",
                    "receipt",
                    "reason",
                    "operation",
                    "starts",
                    "gaps",
                    "download",
                }
                report = {k: v for k, v in report.items() if k in fields}
                report["summary_only"] = True
            return report

    serve(Report(), sys.stdin.buffer, sys.stdout.buffer)


def run(args):
    from .auto_agents import AgentError
    from .auto_jobs import Jobs, code

    jobs = Jobs()
    op = args["operation"]
    body = {"action": op}
    if op in ("start", "repair"):
        settings = {k: args[k] for k in FIELDS if args[k]}
        settings["roles"] = {
            role: {k: args[role + "_" + k] for k in FIELDS if args[role + "_" + k]}
            for role in ROLES
        }
        body.update(settings=settings, export=args["export"])
    if op == "start":
        body.update(key=args["key"] or uid(), language=args["language"], mode=args["mode"])
        if args.get("profile"):
            body["profile"] = args["profile"]
        for side in ("source", "target"):
            value = args.get(side)
            if value:
                if "://" not in value:
                    body["local"] = True
                    value = str(Path(value).absolute())
                body[side] = value
    elif "id" in args:
        key = args["id"]
        if op == "mcp":
            serve_report(jobs, key)
            return None, 0
        status = jobs.status(key)
        if op == "ci":
            return status, code(status, args["project"])
        body.update(id=key, revision=status["revision"])
        if op == "resume" and args.get("acknowledge"):
            body["acknowledge"] = True
        if op == "cases":
            body["cases"] = json.loads(Path(args["file"]).read_text(encoding="utf8"))
    try:
        report = jobs.request(body, local=True, background=False)
    except (Denied, AgentError) as exc:
        return {"schema": "automatic-error/v1", "error": str(exc)}, 3
    if op == "download":
        with new_output(args["out"]).open("xb") as f:
            f.write(base64.b64decode(report["zip"], validate=True))
        return status, 0
    if op in ("start", "resume", "repair", "stop", "cases") and report["state"] != "inspected":
        return report, code(report)
    return report, 0
