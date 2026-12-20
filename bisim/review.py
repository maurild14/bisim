"""Project-local actions for a single authenticated review session."""

import hmac
import json
import re
import secrets
import threading
from pathlib import Path

from .application import Applications
from .connections import CLIENTS, configure
from .coordinator import FLOWS
from .diagnostics import diagnose
from .disclosure import check_payload, public_report, public_summary
from .migration import Migrations
from .project import defaults, make_plan, private_directory, resolve, restore, save_profile
from .registry import Registry
from .repair import Repairs
from .sandbox import Sandbox
from .source import ConfigurationError
from .transfer import Transfers
from .worker import launch

RUN_ID = r"[a-f0-9]{32}"
REVISION = r"(?:[a-f0-9]{40}|[a-f0-9]{64})"
SIDES = ("reference", "candidate")


def expect(ok):
    if not ok:
        raise ConfigurationError("Invalid review request.")


def _id(data):
    value = data.get("id")
    expect(isinstance(value, str) and re.fullmatch(RUN_ID, value))
    return value


def _choices(data):
    for k in SIDES:
        expect(type(data.get(k)) is str and 0 < len(data[k]) <= 200)
    flows = data.get("flows")
    expect(
        isinstance(flows, list)
        and 1 <= len(flows) <= 2
        and all(f in FLOWS for f in flows)
        and len(set(flows)) == len(flows)
    )
    missing = data.get("missing")
    expect(
        isinstance(missing, list) and len(missing) <= 2 and all(side in SIDES for side in missing)
    )
    return flows, missing


def _summary(row):
    payload = public_summary(row)
    payload["flows"] = row["plan"]["flows"]
    payload["verdict"] = (row["result"] or {}).get("verdict")
    check_payload(payload)
    return payload


class Review:
    def __init__(self, root: Path, *, providers=()):
        self.root = root
        self.directory = private_directory(root)
        self.registry = Registry(self.directory)
        self.applications = Applications(root, self.registry, providers)
        self.transfers = Transfers(self.registry)
        self.migrations = Migrations(root, self.registry)
        self.repairs = Repairs(root, self.registry, providers=providers)
        self.key = secrets.token_bytes()
        self.lock = threading.Lock()

    def dispatch(self, op: str, data: dict):
        expect(isinstance(data, dict))
        if op == "application":
            return self.applications.dispatch(data)
        if op == "transfer":
            return self.transfers.dispatch(data)
        if op.startswith("migration"):
            return self.migrations.dispatch(op, data)
        if op.startswith("repair"):
            return self.repairs.dispatch(op, data)
        if op == "history":
            expect(not data)
            config = defaults(self.directory)
            pinned = all(re.fullmatch(REVISION, config[k] or "") for k in SIDES)
            return {
                "project": self.root.name
                if re.fullmatch(r"[\w .-]{1,64}", self.root.name)
                else "Current project",
                "runs": [_summary(r) for r in self.registry.list_runs()],
                "pins": {k: config[k] for k in SIDES} if pinned else None,
            }
        if op in ("read", "export", "cancel"):
            key = _id(data)
            if op == "cancel":
                expect(set(data) == {"id"})
                return _summary(self.registry.cancel(key, actor="viewer"))
            expect(set(data) <= {"id", "after"})
            row, events = self.registry.status(key, data.get("after", 0))
            if row["state"] == "purged":
                raise ConfigurationError("This report expired or was removed.")
            try:
                report = public_report(row)
                check_payload(events)
            except ConfigurationError:
                self.registry.audit(key, "deny")
                raise
            if op == "export" and not report.get("result"):
                raise ConfigurationError("No evidence available.")
            if op == "export" or not data.get("after"):
                self.registry.audit(key, op)
            return {"run": report, "events": events}
        if op == "repeat":
            expect(set(data) == {"id", "request"})
            previous = self.registry.get(_id(data))
            expect(previous["exit_code"] is not None and previous["state"] != "purged")
            old = public_report(previous)["plan"]
            expect(old["mode"] == "compare")
            stores, config = restore(self.root, previous["plan"])
            return self.start(
                data["request"],
                stores,
                config,
                old["flows"],
                [s for s in SIDES if not old[s]["reader"]],
                previous["id"],
            )
        if op in ("preview", "start", "pin"):
            expect(
                set(data)
                == {"reference", "candidate", "flows", "missing"}
                | ({"request"} if op == "start" else set())
            )
            flows, missing = _choices(data)
            config = {**defaults(self.directory), **{s: data[s] for s in SIDES}}
            stores = resolve(self.root, config)
            descriptors = {s: stores[s].descriptor(s not in missing) for s in SIDES}
            if op == "preview":
                return descriptors
            # Use only exact IDs resolved by the preview, never rebind a branch.
            expect(all(stores[s].revision == data[s] for s in SIDES))
            if op == "pin":
                expect(not missing)
                with self.lock:
                    save_profile(self.directory, config)
                return {"saved": True}
            return self.start(data["request"], stores, config, flows, missing)
        if op == "diagnose":
            expect(set(data) == {"client"} and data["client"] in CLIENTS)
            return diagnose(self.root, data["client"])
        if op in ("plan", "apply"):
            with self.lock:
                return self.integration(data, apply=op == "apply")
        raise ConfigurationError("Unknown review operation.")

    def start(self, request, stores, config, flows, missing, parent=None):
        expect(type(request) is str and re.fullmatch(r"[0-9a-f-]{32,36}", request))
        runtime = Sandbox().diagnose()
        plan = make_plan(
            stores,
            config["folder"],
            "compare",
            flows,
            missing,
            runtime,
            candidate_folder=config.get("candidate_folder"),
        )
        row, new = self.registry.register(plan, "view-" + request, parent, actor="viewer")
        if new:
            launch(self.root, self.registry, row["id"])
        return _summary(row)

    def integration(self, data, *, apply):
        expect(
            set(data)
            == {"client", "methods", "shared", "remove", "read_only"}
            | ({"proof"} if apply else set())
        )
        client = data["client"]
        methods = data["methods"]
        expect(client in CLIENTS and type(methods) is list and 1 <= len(methods) <= 2)
        expect(all(m in ("skill", "mcp") for m in methods) and len(set(methods)) == len(methods))
        expect(all(type(data[k]) is bool for k in ("remove", "shared", "read_only")))
        expect(not data["shared"] or (client == "claude" and "mcp" in methods))
        expect(not data["read_only"] or ("mcp" in methods and not data["remove"]))
        if "mcp" in methods and not data["remove"]:
            from .cli import _require_agents

            _require_agents()

        def review(method, confirm=False):
            return configure(
                self.root,
                client,
                method,
                confirm=confirm,
                remove=data["remove"],
                shared=data["shared"] and method == "mcp",
                read_only=data["read_only"] and method == "mcp",
            )

        changes = [review(m) for m in methods]
        request = {k: v for k, v in data.items() if k != "proof"}
        proof = hmac.digest(
            self.key, json.dumps([request, changes], sort_keys=True).encode(), "sha256"
        ).hex()
        if not apply:
            return {"changes": changes, "proof": proof}
        if type(data["proof"]) is not str or not secrets.compare_digest(data["proof"], proof):
            raise ConfigurationError("Settings changed. Review changes again.")
        if any(c.get("access_change") == "requires_pinned_revisions" for c in changes):
            raise ConfigurationError("Pin revisions in the project before connecting MCP.")
        # Each installer performs its own conflict checks. If the second write
        # fails, a fresh preview describes exactly what is still outstanding.
        return {"changes": [review(m, True) for m in methods]}
