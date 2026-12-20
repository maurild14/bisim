"""Terminal and authenticated viewer adapters for the repository service."""

import json
from pathlib import Path

from .cli import Parser
from .registry import RegistryError
from .repo_store import Denied, Store, load, new_output, require
from .source import ConfigurationError


def parser():
    p = Parser(
        prog="bisim repo",
        description="Inspect, compare and migrate pinned trees. Add --json for automation.",
    )
    actions = p.add_subparsers(dest="action", required=True)
    from .auto_cli import register

    register(actions.add_parser("jobs", help="Run or inspect a bounded automatic migration"))
    start = actions.add_parser("open")
    start.add_argument("--mode", choices=["compare", "migrate"], required=True)
    for side in ("source", "target"):
        start.add_argument("--" + side, required=side == "source")
        for part in ("ref", "component"):
            start.add_argument(f"--{side}-{part}")
    start.add_argument("--fetch", action="store_true")
    start.add_argument(
        "--auto",
        action="store_true",
        help="Generate a private draft without running either project",
    )
    for field in ("language", "framework", "runtime", "platform", "store"):
        start.add_argument("--" + field)
    start.add_argument("--data", choices=["retain", "move", "only"], default="retain")
    for name in (
        "inspect",
        "auto",
        "doctor",
        "profile",
        "discover",
        "capture",
        "plan",
        "approve",
        "run",
        "status",
        "show",
        "replay",
        "fix",
        "resume",
        "cancel",
        "accept",
        "export",
        "verify",
        "qualify",
        "transfer",
        "recovery",
        "ci",
        "view",
        "mcp",
        "task",
    ):
        cmd = actions.add_parser(name)
        if name == "task":
            cmd.add_argument("operation", choices=["read", "submit"])
        elif name != "qualify":
            cmd.add_argument("id", nargs="?" if name in ("view", "mcp") else None)
        if name in (
            "capture",
            "approve",
            "run",
            "resume",
            "accept",
            "replay",
            "verify",
            "qualify",
            "transfer",
            "recovery",
        ):
            cmd.add_argument("--confirm", action="store_true")
        if name in ("approve", "accept", "transfer"):
            cmd.add_argument("--digest", required=name != "transfer")
        if name in ("profile", "plan", "transfer", "qualify", "discover"):
            cmd.add_argument("--import", dest="file")
        if name in ("run", "resume", "auto"):
            cmd.add_argument("--client", choices=["cli", "mcp", "claude", "codex"], default="cli")
        if name == "auto":
            cmd.add_argument("--share-context", action="store_true")
        if name == "approve":
            cmd.add_argument(
                "--run",
                action="store_true",
                help="Continue within this exact grant until review or an external handoff",
            )
        if name == "accept":
            cmd.add_argument(
                "--deliver",
                metavar="NEW_DIRECTORY",
                help="Export this accepted run and immediately verify the delivered bytes",
            )
        if name in ("run", "resume"):
            cmd.add_argument("--until", choices=["review"])
        if name in ("replay", "fix", "qualify"):
            cmd.add_argument("--case", required=True)
        if name == "replay":
            cmd.add_argument(
                "--reduce",
                action="store_true",
                help="Allow up to four extra fresh trials to verify a shorter prefix.",
            )
        if name == "transfer":
            cmd.add_argument("--source", required=True)
        if name in ("export", "profile", "recovery"):
            cmd.add_argument("--out", required=name != "profile")
        if name == "export":
            cmd.add_argument("--report-only", action="store_true")
        if name == "ci":
            cmd.add_argument("--junit")
            cmd.add_argument("--project", action="store_true")
        if name == "inspect":
            cmd.add_argument("--page", type=int, default=0)
            cmd.add_argument("--cursor", help="Resume a page on its pinned manifest")
            cmd.add_argument("--side", choices=("source", "target"), default="source")
    return p


def failure(reason, code=3):
    return {
        "schema": "repo/v1",
        "id": None,
        "state": "cancelled" if code == 5 else "needs-input",
        "reason": reason,
        "coverage": {"complete": False},
        "pins": {},
        "verdict": None,
        "blocking": reason,
        "next": "Review the request and current workspace.",
    }, code


def dispatch(args):
    from .repo_service import execute

    try:
        if args.get("action") == "open":
            # Blank text means omitted, so both forms produce the same draft.
            for key, value in args.items():
                if isinstance(value, str) and not value.strip() and key != "mode":
                    args[key] = None
        if args.get("deliver"):
            require(Store().read(args["id"])["schema"] == "decision/v3", "run_required")
            new_output(args["deliver"])
        if args.get("file"):
            with Path(args.pop("file")).open("rb") as f:
                args["document"] = load(f.read(2**20 + 1))
        result, code = execute(args)
        if (
            args["action"] == "open"
            and args.get("auto")
            and args["data"] == "retain"
            and result.get("id")
        ):
            return execute({"action": "auto", "id": result["id"]})
        if not code and args["action"] == "approve" and args.get("run"):
            return execute(
                {
                    "action": "run",
                    "id": result["id"],
                    "confirm": True,
                    "client": result["plan"]["client"],
                    "until": "review",
                    "approved_digest": args["digest"],
                }
            )
        if not code and args["action"] == "accept" and args.get("deliver"):
            delivery, code = execute({"action": "export", "id": args["id"], "out": args["deliver"]})
            if code:
                return delivery, code
            return execute({"action": "verify", "id": delivery["id"], "confirm": True})
        if args.get("out") and args["action"] == "profile":
            with new_output(args["out"]).open("xb") as stream:
                stream.write(json.dumps(result["profile"], indent=2).encode())
        return result, code
    except Denied as exc:
        return failure(str(exc))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        ConfigurationError,
        RegistryError,
    ):
        return failure("invalid_or_unavailable")
    except ImportError:
        return failure("install_repository_extras", 2)


def main(tokens, machine):
    try:
        args = vars(parser().parse_args(tokens))
        if args["action"] == "jobs":
            from .auto_cli import run

            result, code = run(args)
            if result is not None:
                print(json.dumps(result, indent=None if machine else 2, allow_nan=False))
            return code
        if args["action"] in ("task", "mcp"):
            from .repo_agent import transport

            result, code = transport(args)
            if result is None:
                return code
        elif args["action"] == "view":
            from .viewer import Server, _open

            require(not machine)
            with Server(None, repository=WorkspaceViewer(args["id"])) as server:
                _open(server, server.link() + "repo")
            return 0
        else:
            result, code = dispatch(args)
    except (ConfigurationError, ValueError, RegistryError, TypeError, OSError, KeyError):
        result, code = failure("invalid_request")
    except ImportError:
        result, code = failure("install_repository_extras", 2)
    except KeyboardInterrupt:
        result, code = failure("interrupted", 5)
    except Exception:  # noqa: BLE001 - never print untrusted diagnostics.
        result, code = failure("internal_error", 4)
    print(json.dumps(result, indent=None if machine else 2, allow_nan=False))
    return code


class WorkspaceViewer:
    """A tab can open only public URLs or paths selected in the native picker."""

    def __init__(self, key=None):
        self.initial = key
        self.handles = {}
        self.databases = {}

    def automatic(self, body):
        from .auto_jobs import Jobs

        require(type(body) is dict)
        if body.get("action") == "start" and body.get("local"):
            for side in ("source", "target"):
                value = body.get(side)
                if value and not value.startswith("https://"):
                    require(value in self.handles, "choose_folder_again")
                    body[side] = self.handles[value]
        return Jobs().request(body, local=True)

    def request(self, body):
        from .repo_store import uid
        from .viewer import choose_folder

        require(type(body) is dict)
        action = body.get("action")
        if action == "database":
            from tkinter.filedialog import askopenfilename

            path = askopenfilename(title="Choose a frozen synthetic SQLite database")
            if not path:
                return {"handle": None}
            key = uid()
            self.databases[key] = path
            return {"handle": key}
        if action == "transfer":
            require(body.get("source") in self.databases)
            return dispatch(
                {
                    "action": "transfer",
                    "id": body["id"],
                    "source": self.databases[body["source"]],
                    "document": load(body["document"].encode()) if "document" in body else None,
                    "digest": body.get("digest"),
                    "confirm": body.get("confirm") is True,
                }
            )[0]
        if action == "recent":
            store = Store()
            item = store.read(self.initial) if self.initial else {}
            return {
                "ids": store.recent(),
                "initial": item.get("workspace", self.initial),
                "run": item.get("id") if item.get("schema") == "decision/v3" else None,
            }
        if action in ("export", "recovery"):
            from .repo_store import valid

            key = valid(body["id"])
            if action == "recovery":
                require(body.get("confirm") is True)
            path = choose_folder(repository=True)
            if not path:
                return {"state": "cancelled"}
            if action == "recovery":
                return dispatch(
                    {
                        "action": action,
                        "id": key,
                        "confirm": True,
                        "out": str(path / ("bisim-recovery-" + key)),
                    }
                )[0]
            report = body.get("report_only") is True
            return dispatch(
                {
                    "action": "export",
                    "id": key,
                    "report_only": report,
                    "out": str(path / ("bisim-" + key + (".json" if report else ""))),
                }
            )[0]
        if action == "folder":
            path = choose_folder(repository=True)
            if not path:
                return {"handle": None}
            key = uid()
            self.handles[key] = str(path)
            return {"handle": key}
        require(
            action
            in (
                "open",
                "auto",
                "inspect",
                "doctor",
                "discover",
                "status",
                "profile",
                "plan",
                "capture",
                "approve",
                "run",
                "resume",
                "show",
                "accept",
                "fix",
                "cancel",
                "replay",
                "verify",
                "ci",
            )
        )
        # Parse using the same command-specific allowlists and value constraints.
        tokens = [action]
        if action != "open":
            from .repo_store import valid

            tokens.append(valid(body["id"]))
        for key, value in body.items():
            if key in ("action", "id", "document") or value in (False, None, ""):
                continue
            require(
                key
                in (
                    "source",
                    "target",
                    "source_ref",
                    "source_component",
                    "target_ref",
                    "target_component",
                    "mode",
                    "fetch",
                    "auto",
                    "run",
                    "share_context",
                    "until",
                    "language",
                    "framework",
                    "platform",
                    "runtime",
                    "store",
                    "data",
                    "confirm",
                    "digest",
                    "case",
                    "page",
                    "side",
                    "cursor",
                    "project",
                    "reduce",
                    "client",
                )
            )
            if key in ("source", "target"):
                require(action == "open")
                if value in self.handles:
                    value = self.handles[value]
                else:
                    require(value.startswith("https://github.com/"))
            require(value is True or type(value) is str)
            tokens.append("--" + key.replace("_", "-") + ("" if value is True else "=" + value))
        args = vars(parser().parse_args(tokens))
        if "document" in body:
            require(action in ("profile", "plan", "discover"))
            args["document"] = load(body["document"].encode())
        return dispatch(args)[0]
