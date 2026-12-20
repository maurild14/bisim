"""Local verifier and project-scoped connections."""

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

from . import __version__
from .connections import CLIENTS, configure, revoke
from .coordinator import FLOWS, execute
from .disclosure import public_report, public_summary
from .project import (
    DEFAULT_STORE,
    FLASK_STORE,
    STEPS,
    defaults,
    import_flow,
    make_plan,
    private_directory,
    resolve,
    restore,
    save_profile,
)
from .registry import Registry, RegistryError
from .rehearsal import register
from .sandbox import Sandbox
from .source import ConfigurationError, project_root
from .worker import launch, listen


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        # Apply to subcommands too. Never abbreviate --write or --confirm.
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message):
        # argparse normally echoes arbitrary (and possibly sensitive) inputs.
        raise ConfigurationError("Invalid arguments. Run bisim --help for usage.")


def parser() -> Parser:
    from .application_cli import register as register_application
    from .data_cli import register as register_data
    from .discovery_cli import register as register_flows
    from .transfer_cli import register as register_transfer

    cli = Parser(
        prog="bisim",
        description="Inspect projects, rehearse migrations or compare checkout revisions.",
        epilog="Add --json for one structured response. Terminal output never uses color.",
    )
    cli.add_argument("--version", action="version", version=f"bisim {__version__}")
    cli.add_argument("--project", type=Path, default=Path.cwd(), help="Git checkout to verify")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("repo", help="Compare or migrate independent repositories")
    commands.add_parser("control", help="Operate a managed control plane")
    register(commands)
    register_flows(commands)
    register_data(commands)
    register_application(commands)
    register_transfer(commands)
    view = commands.add_parser("view", help="Open the private project viewer in your browser")
    view.add_argument("id", nargs="?", help="Open one run directly")
    view.add_argument("--flow", choices=FLOWS, help="Select one case in the run")
    view.add_argument(
        "--session",
        choices=CLIENTS,
        action="append",
        default=[],
        help="Enable supervised repair in this interactive project client (repeatable)",
    )
    proposal = commands.add_parser("proposal", help="Read or submit one authorized project task")
    proposal.add_argument("id")
    proposal.add_argument("flow", choices=FLOWS)
    proposal.add_argument("attempt")
    proposal.add_argument("--submit", action="store_true", help="Read replacement UTF-8 from stdin")
    proposal.add_argument(
        "--mcp", action="store_true", help="Serve this authorized Codex task over stdio"
    )
    migration = commands.add_parser("migration", help="Read or submit one approved migration task")
    migration.add_argument("id")
    migration.add_argument("--submit", action="store_true", help="Read one replacement from stdin")
    doctor = commands.add_parser("doctor", help="Check runtime or agent connectivity")
    doctor.add_argument("--client", choices=CLIENTS, help="Probe a project connection")
    for name in ("connect", "disconnect"):
        cmd = commands.add_parser(name, help=f"Preview or {name} one project integration")
        cmd.add_argument("client", choices=CLIENTS)
        cmd.add_argument("method", choices=["skill", "mcp"])
        cmd.add_argument("--shared", action="store_true", help="Claude project .mcp.json only")
        cmd.add_argument("--confirm", action="store_true", help="Apply the project change")
        if name == "connect":
            cmd.add_argument(
                "--read-only", action="store_true", help="Deny comparison and cancellation tools"
            )
    cmd = commands.add_parser("revoke", help="Disable an MCP grant without editing client files")
    cmd.add_argument("client", choices=CLIENTS)
    cmd.add_argument("--confirm", action="store_true")
    worker = commands.add_parser("worker", help="Run the project worker in a separate terminal")
    worker.add_argument("client", choices=CLIENTS)
    server = commands.add_parser("mcp", help="Serve authorized requests over stdio")
    server.add_argument("--client", choices=CLIENTS, required=True)
    server.add_argument("--engine", required=True)
    commands.add_parser("list", help="List private runs for this project")
    for command, description in [
        ("init", "Preview the two adapters and optionally save the resolved revisions"),
        ("capture", "Check two clean reference observations for independent review"),
        ("compare", "Compare the selected candidate to two fresh references"),
        ("repeat", "Start a new run linked to an earlier one"),
    ]:
        cmd = commands.add_parser(command, help=description)
        if command != "repeat":
            cmd.add_argument(
                "--reference", required=command == "init", help="Reference Git revision"
            )
            cmd.add_argument("--store", help="Store path relative to the Git root")
        else:
            cmd.add_argument("id", help="Prior comparison ID")
        if command != "capture":
            cmd.add_argument("--candidate", help="Candidate Git revision")
        if command in ("init", "compare"):
            cmd.add_argument(
                "--target",
                choices=("flask", "same-store"),
                help="Use the bundled Python / Flask candidate or the reference store path",
            )
        if command == "init":
            cmd.add_argument("--write", action="store_true", help="Save these revisions privately")
            continue
        if command != "repeat":
            cmd.add_argument(
                "--flow", action="append", choices=FLOWS, help="Select a flow (repeatable)"
            )
            cmd.add_argument(
                "--without-reader",
                action="append",
                choices=["reference"] if command == "capture" else ["reference", "candidate"],
                help="Exercise a missing reader on this side",
            )
        if command == "compare":
            cmd.add_argument(
                "--worktree", action="store_true", help="Use a private copy of local store changes"
            )
        if command == "capture":
            cmd.add_argument("--import-flow", type=Path, help="Import a checkout/v1 JSON test")
        cmd.add_argument("--request-id", help="Deduplicate registration of this exact plan")
        cmd.add_argument("--defer", action="store_true", help="Return after queuing a local worker")
    for command, description in [
        ("inspect", "Read one result"),
        ("cancel", "Stop one run"),
        ("purge", "Delete evidence for a terminal run"),
    ]:
        cmd = commands.add_parser(command, help=description)
        cmd.add_argument("id", help="Run ID")
        if command == "inspect":
            cmd.add_argument(
                "--export", type=Path, help="Create a sanitized JSON report outside the project"
            )
        if command == "purge":
            cmd.add_argument("--confirm", required=True, action="store_true")
    return cli


def _export(root: Path, target: Path, report: dict) -> None:
    if target.resolve().is_relative_to(root) or target.suffix.lower() != ".json":
        raise ConfigurationError("Export a new JSON file outside the project.")
    data = json.dumps({"schema_version": 1, **report}, allow_nan=False, indent=2).encode()
    try:
        fd = os.open(target, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as output:
            output.write(data + b"\n")
    except OSError:
        raise ConfigurationError("Choose a new, writable export filename.") from None


def _submit(root: Path, reg: Registry, args, machine: bool) -> tuple[dict, int]:
    parent = None
    if args.command == "repeat":
        previous = reg.get(args.id)
        parent = previous["id"]
        old = previous["plan"]
        if old["mode"] == "migration":
            raise ConfigurationError("Review the migration in the viewer before a fresh plan.")
        if old["mode"] == "repair":
            raise ConfigurationError(
                "This was a disposable proposal. Compare the reviewed working copy instead."
            )
        if old["mode"] == "capture" and args.candidate:
            raise ConfigurationError("A capture has no candidate.")
        stores, settings = restore(root, old, args.candidate)
        mode, flows = old["mode"], old["flows"]
        missing = [side for side in stores if not old[side]["reader"]]
    else:
        mode = args.command
        settings = defaults(reg.path.parent)
        if getattr(args, "target", None) == "flask":
            settings["candidate_folder"] = FLASK_STORE
        elif getattr(args, "target", None) == "same-store" or args.store:
            settings.pop("candidate_folder", None)
        for key, value in [
            ("folder", args.store),
            ("reference", args.reference),
            ("candidate", getattr(args, "candidate", None)),
        ]:
            if value is not None:
                settings[key] = value
        use_copy = getattr(args, "worktree", False)
        if use_copy and args.candidate:
            raise ConfigurationError("Select a candidate revision or --worktree.")
        stores = resolve(root, settings, worktree=use_copy, capture=mode == "capture")
        flows = list(dict.fromkeys(args.flow or FLOWS))
        missing = args.without_reader or []
        if mode == "capture" and args.import_flow:
            if args.flow:
                raise ConfigurationError("Use one imported flow or select flows by name.")
            flows = [import_flow(args.import_flow)]

    box = Sandbox()
    plan = make_plan(
        stores,
        settings["folder"],
        mode,
        flows,
        missing,
        box.diagnose(),
        candidate_folder=settings.get("candidate_folder"),
    )
    row, created = reg.register(plan, args.request_id, parent)
    run_id = row["id"]
    if args.defer:
        if created:
            launch(root, reg, run_id)
        summary = public_summary(row)
        return {"id": summary["id"], "state": summary["state"], "registered": True}, 0
    if created:
        box.cancelled = lambda: reg.cancelled(run_id)
        show = None if machine else lambda stage: print(f"{run_id}  {stage}", file=sys.stderr)
        row = execute(reg, run_id, stores, box, show)
    else:
        while row["exit_code"] is None:
            time.sleep(0.25)
            row = reg.get(run_id)
    return public_report(row), row["exit_code"]


def dispatch(args, machine: bool) -> tuple[dict, int]:
    if args.command == "transfer":
        from .transfer_cli import dispatch as transfer

        record, code = transfer(args)
        return {"schema_version": 2, **record}, code
    if args.command == "application":
        from .application_cli import dispatch as application

        return {"schema_version": 2, **application(args)}, 0
    if args.command == "data":
        from .data_cli import dispatch as dispatch_data

        return dispatch_data(args)
    if args.command == "flow":
        from .discovery_cli import dispatch as dispatch_flow

        return dispatch_flow(args)
    if args.command == "project":
        from .rehearsal import dispatch as dispatch_project

        return dispatch_project(args)
    root = project_root(args.project)
    if args.command == "worker":
        return listen(root, args.client), 0
    if args.command in ("connect", "disconnect"):
        if args.command == "connect" and args.method == "mcp":
            _require_agents()
        return configure(
            root,
            args.client,
            args.method,
            shared=args.shared,
            confirm=args.confirm,
            remove=args.command == "disconnect",
            read_only=getattr(args, "read_only", False),
        ), 0
    if args.command == "revoke":
        return revoke(root, args.client, confirm=args.confirm), 0
    if args.command == "doctor" and args.client:
        from .diagnostics import diagnose

        status = diagnose(root, args.client)
        return status, 0 if status["verified_call"] else 3
    if args.command == "doctor":
        runtime = Sandbox().diagnose()
        return {
            "engine": __version__,
            "runtime": runtime,
            "free_bytes": shutil.disk_usage(root).free,
            "git": True,
            "permissions": "non-root, read-only, no capabilities",
            "flow_adapters": ["pages", "app", "flask"],
            "steps": STEPS,
        }, 0
    if args.command == "init":
        config = {
            "reference": args.reference,
            "candidate": args.candidate or "HEAD",
            "folder": args.store or DEFAULT_STORE,
        }
        if args.target == "flask":
            config["candidate_folder"] = FLASK_STORE
        stores = resolve(root, config)
        if args.write:
            save_profile(
                private_directory(root), {**config, **{k: v.revision for k, v in stores.items()}}
            )
        return {
            "saved": args.write,
            "scope": "private project profile",
            **{side: store.descriptor(True) for side, store in stores.items()},
        }, 0

    reg = Registry(private_directory(root))
    if args.command in ("proposal", "migration"):
        if not machine:
            raise ConfigurationError(f"Use --json for a {args.command} task.")
        content = None
        if args.submit:
            try:
                data = sys.stdin.buffer.read(131073)
                if len(data) > 131072:
                    raise ValueError
                content = data.decode("utf-8-sig").replace("\r\n", "\n")
            except ValueError:
                raise ConfigurationError("Expected a small UTF-8 source file.") from None
        if args.command == "migration":
            from .migration import handoff as migrate

            return migrate(root, reg, args.id, content), 0
        from .repair import handoff

        return handoff(root, reg, (args.id, args.flow), args.attempt, content), 0
    if args.command == "list":
        return {"runs": [public_summary(row) for row in reg.list_runs()]}, 0
    if args.command == "inspect":
        row = reg.get(args.id)
        try:
            report = public_report(row)
        except ConfigurationError:
            reg.audit(args.id, "deny", actor="cli")
            raise
        if args.export:
            if row["state"] == "purged":
                raise ConfigurationError("Evidence is unavailable.")
            _export(root, args.export, report)
        reg.audit(args.id, "export" if args.export else "read", actor="cli")
        return report, 0
    if args.command == "cancel":
        return public_report(reg.cancel(args.id)), 0
    if args.command == "purge":
        return public_report(reg.purge(args.id)), 0
    return _submit(root, reg, args, machine)


def _display(report: dict) -> str:
    if "error" in report:
        return report["error"]
    if report.get("schema_version") == 2:
        if report["schema"].startswith("transfer-"):
            from .transfer_cli import display as display_transfer

            return display_transfer(report)
        if report["schema"].startswith("application-"):
            if report["schema"] == "application-demo/v2":
                first = report["failure"]["differences"][0]
                return (
                    f"Regression in {first['case']} · {first['rule']} · {', '.join(first['files'])}\n"
                    f"Expected {first['expected']} · observed {first['observed']}\n"
                    "Correction passed all checks. Review a new proposal in bisim view."
                )
            return json.dumps(report, indent=2)
        if report["schema"].startswith(("data/", "data-")):
            from .data_cli import display as display_data

            return display_data(report)
        if report.get("schema", "").startswith("flow-"):
            from .discovery_cli import display as display_flow

            return display_flow(report)
        from .rehearsal import display

        return display(report)
    if "id" not in report:
        return json.dumps(report, indent=2)
    lines = [f"{report['id']}  {report['state']}"]
    if report.get("repair"):
        lines.append("Disposable proposal. This result covers only the proposed file.")
    if report.get("plan", {}).get("mode") == "migration":
        lines.append("Migration check. Review both flows in the viewer.")
    result = report.get("result") or {}
    for case in result.get("cases", []):
        line = f"{case['flow']} · {case['verdict'] or 'pending review'}"
        difference = case["first_difference"]
        if difference:
            field = difference["field"]

            def value(raw, field=field):
                if field in ("review", "confirmation", "amount"):
                    return f"USD {raw // 100}" if raw % 100 == 0 else f"USD {raw / 100:.2f}"
                return str(raw)

            verb = "stored" if field == "amount" else "observed"
            line += (
                f" · {difference['step']} · {field} · expected {value(difference['expected'])}"
                f" · {verb} {value(difference['actual'])}"
            )
        if not case["coverage"]["complete"]:
            line += " · incomplete coverage · " + case["reason"]
        lines.append(line)
    if result.get("reason") and not result.get("cases"):
        lines.append(result["reason"])
    if report["state"] not in ("purged", "cancelled"):
        lines.append(f"Inspect evidence with bisim inspect {report['id']} --json")
    return "\n".join(lines)


def _require_agents() -> None:
    from importlib.util import find_spec

    if find_spec("mcp_types") is None:
        raise ConfigurationError("Install the agents extra from a trusted Bisim checkout.")


def _mcp(args) -> int:
    from .connections import Access
    from .protocol import Protocol, serve

    if args.engine != __version__:
        raise ConfigurationError("Incompatible engine. Review the installed connection.")
    access = Access(project_root(args.project), args.client)
    serve(Protocol(access), sys.stdin.buffer, sys.stdout.buffer)
    return 0


def main(argv: list[str] | None = None) -> int:
    tokens = list(sys.argv[1:] if argv is None else argv)
    machine = "--json" in tokens
    clean = [t for t in tokens if t not in ("--json", "--no-color")]
    if clean[:1] == ["repo"]:
        from .repo_cli import main as repo_main

        return repo_main(clean[1:], machine)
    if clean[:1] == ["control"]:
        from .control_cli import main as control_main

        return control_main(clean[1:])
    args = None
    try:
        args = parser().parse_args([t for t in tokens if t not in ("--json", "--no-color")])
        if args.command in ("application", "transfer") and args.action == "mcp":
            if machine:
                raise ConfigurationError("Choose one author transport.")
            _require_agents()
            if args.command == "transfer":
                from .transfer_cli import serve_task
            else:
                from .application_cli import serve_task

            return serve_task(args)
        if args.command == "view":
            from .viewer import serve

            if machine:
                raise ConfigurationError("Use inspect for a JSON report.")
            return serve(args.project, args.id, args.flow, providers=args.session)
        if args.command == "proposal" and args.mcp:
            if machine or args.submit:
                raise ConfigurationError("Choose one proposal transport.")
            _require_agents()
            from .proposal_tools import ProposalTools
            from .protocol import serve

            task = ProposalTools(project_root(args.project), args.id, args.flow, args.attempt)
            serve(task, sys.stdin.buffer, sys.stdout.buffer)
            return 0
        if args.command == "mcp":
            machine = False
            _require_agents()
            return _mcp(args)
        if args.command in ("project", "flow", "data") and getattr(args, "view", False) and machine:
            raise ConfigurationError("Choose either the viewer or JSON.")
        report, code = dispatch(args, machine)
        if args.command in ("project", "flow", "data") and getattr(args, "view", False):
            from .viewer import serve_record

            serve_record(report)
            return code
    except (ConfigurationError, RegistryError) as exc:
        report, code = {"error": str(exc)}, 3
    except KeyboardInterrupt:
        report, code = {"error": "Interrupted."}, 5
    except Exception:  # noqa: BLE001 - never send local tracebacks or private values to callers
        report, code = {"error": "Internal error. Check the private project state and runtime."}, 4
    # Parsing can fail before argparse returns a namespace. Preserve the v2
    # error contract even when the caller supplied global options first.
    if "error" in report and args is None:
        leading = [t for t in tokens if t not in ("--json", "--no-color")]
        while leading and (leading[0] == "--project" or leading[0].startswith("--project=")):
            del leading[: 2 if leading[0] == "--project" else 1]
    if "error" in report and (
        args.command in ("project", "flow", "data", "application", "transfer")
        if args
        else leading[:1] in (["project"], ["flow"], ["data"], ["application"], ["transfer"])
    ):
        from .rehearsal import failure

        report = failure(report["error"], code)
    if machine:
        print(json.dumps({"schema_version": 1, **report}, allow_nan=False))
    else:
        print(_display(report), file=sys.stderr if "error" in report else sys.stdout)
    return code
