"""Supervised repair through an operator's own interactive project session."""

import hmac
import json
import re
import secrets
import threading
from contextlib import contextmanager
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path

from . import __version__
from .comparison import compare
from .connections import CLIENTS
from .coordinator import FLOWS, _summary, execute
from .disclosure import public_report
from .project import DEFAULT_STORE, make_plan, restore
from .registry import Registry, RegistryError
from .repair_patch import apply_patch, approved_source, editable, propose
from .sandbox import Sandbox
from .source import ConfigurationError, snapshot

_SECONDS = 900
_ACTIVE = {"proposing", "checking", "suite"}
_PUBLIC = (
    "id",
    "provider",
    "file",
    "state",
    "reason",
    "fingerprint",
    "diff",
    "launch",
    "launched",
    "check",
    "suite",
)
_EXPIRED = "The 15-minute repair window ended."
_INTERRUPTED = "The repair controller was interrupted. No change was applied."
_REVOKED = "Permission to submit and verify this change was revoked."
_INCOMPLETE = "Verification was incomplete. Inspect the linked comparison."
_REPEATED = "The same patch produced the same difference twice."


def _require(ok, message="Invalid repair request."):
    if not ok:
        raise ConfigurationError(message)


def _remaining(attempts, now):
    return max(0, int(attempts[0]["deadline"] - now)) if attempts else _SECONDS


def _limit(attempts, now):
    if any(a["state"] in _ACTIVE for a in attempts):
        return "An attempt is in progress."
    if any(a.get("no_progress") for a in attempts):
        return _REPEATED
    if any(a["state"] == "applied" for a in attempts):
        return "Compare the updated working copy before another repair."
    if len(attempts) >= 3:
        return "All three attempts have been used."
    if not _remaining(attempts, now):
        return _EXPIRED
    return None


def _rechecked(row):
    """Verify the stored decision against the actual observations at review time."""
    report = public_report(row)
    try:
        plan = report["plan"]
        original = report["result"]
        cases = [compare(case["flow"], **case["evidence"]) for case in original["cases"]]
        expected = _summary(cases, plan)
        _require(
            plan["engine"] == __version__
            and [case["flow"] for case in cases] == plan["flows"]
            and json.dumps(expected, sort_keys=True) == json.dumps(original, sort_keys=True),
            "The verification evidence changed. Compare again.",
        )
    except (TypeError, KeyError, ValueError, AttributeError):
        raise ConfigurationError("The verification evidence changed. Compare again.") from None
    return report


def _failure(row, flow):
    report = _rechecked(row)
    plan = report["plan"]
    _require(
        row["state"] == "finished"
        and row["exit_code"] == 1
        and row["plan"]["folder"] == DEFAULT_STORE
        and plan["mode"] == "compare"
        and plan["engine"] == __version__
        and plan["candidate"]["router"] == "app"
        and all(plan[side]["reader"] == "sqlite" for side in ("reference", "candidate")),
        "Repair requires the supported App Router store and both order readers.",
    )
    case = next((c for c in report["result"]["cases"] if c["flow"] == flow), None)
    _require(
        case and case["coverage"]["complete"] and case["verdict"] == "regression",
        "Choose a failing case with complete evidence.",
    )
    diff = dict(case["first_difference"])
    diff["rule"] = diff.pop("field")
    return {"flow": flow, **diff}


def _passed(row, flows):
    if row["state"] != "finished" or row["exit_code"] != 0:
        return False
    result = _rechecked(row)["result"] or {}
    return (
        row["state"] == "finished"
        and row["exit_code"] == 0
        and result.get("verdict") == "pass"
        and result["coverage"]["complete"]
        and [c["flow"] for c in result["cases"]] == list(flows)
        and all(c["coverage"]["complete"] and c["verdict"] == "pass" for c in result["cases"])
    )


def _prompt(scope, key, *, tools=False):
    read = (
        "Use the bisim_repair MCP tool read_repair in this project. "
        if tools
        else f"In this project, run bisim proposal {scope[0]} {scope[1]} {key} --json. "
    )
    submit = (
        "Call submit_repair with the complete replacement source in content. "
        "Use only these two tools. Do not use the shell. "
        if tools
        else "Pipe the complete UTF-8 replacement with its final newline to the same command with --submit. "
    )
    return (
        f"{read}"
        f"The failing purchase goes through {scope[1].title()}, Review, Back, Review, "
        "then Confirm purchase. Save exactly one order for 9000 cents wholesale or "
        "10000 cents retail. Fix only the returned source, which may differ from disk. "
        f"{submit}Do not edit files, apply changes or run purchases. Bisim will test it."
    )


def _find(attempts, key):
    item = next((a for a in attempts if a["id"] == key), None)
    _require(item, "No matching repair in this project.")
    return item


@contextmanager
def _history(registry, scope):
    with registry.repair_history(*scope) as record:
        _, attempts, now, audit, _ = record
        for a in attempts:
            if a["state"] in _ACTIVE and (now - a["renewed"] > 20 or now >= a["deadline"]):
                a.update(state="stopped", reason=_EXPIRED if now >= a["deadline"] else _INTERRUPTED)
                audit("repair_interrupted", a["provider"], "policy")
        yield record


def handoff(root, registry, scope, key, content=None):
    """A one-file inbox. Neither reading nor submitting can authorize a task or apply it."""
    _require(all(re.fullmatch("[a-f0-9]{32}", x) for x in (scope[0], key)) and scope[1] in FLOWS)
    with _history(registry, scope) as (row, attempts, _, _, _):
        a = _find(attempts, key)
        if (
            content is not None
            and a.get("content") == content
            and a["state"] in ("checking", "suite", "verified", "applied", "failed", "conflict")
        ):
            return {"submitted": True}
        _require(a["state"] == "proposing", "This task is closed. Return to the local viewer.")
    failure = _failure(row, scope[1])
    stores, _ = restore(root, row["plan"])
    base = stores["candidate"]
    with _history(registry, scope) as (current, attempts, _, audit, _):
        a = _find(attempts, key)
        _require(
            current == row and a["state"] == "proposing",
            "This task is closed. Return to the local viewer.",
        )
        name = a["file"]
        if content is None:
            audit("task_read", a["provider"], "client")
            return {
                "file": name,
                "provider": a["provider"],
                "source": approved_source(base, name),
                "failure": failure,
            }
        patch = propose(base, name, content)
        _require(
            a.get("fingerprint", patch.fingerprint) == patch.fingerprint,
            "This attempt already received a different change.",
        )
        a.update(content=content, diff=patch.diff, fingerprint=patch.fingerprint)
        audit("proposal_received", a["provider"], "client")
        return {"submitted": True}


class Repairs:
    def __init__(self, root: Path, registry: Registry, *, providers=(), runner=Sandbox):
        _require(all(p in CLIENTS for p in providers))
        self.root, self.registry = root, registry
        self.providers, self.runner = tuple(dict.fromkeys(providers)), runner
        self.key = secrets.token_bytes()
        self.closed = threading.Event()
        self._files = lru_cache(maxsize=16)(self._reviewed_files)

    def _reviewed_files(self, revision, digest):
        store = snapshot(
            self.root, revision, DEFAULT_STORE, worktree=revision.startswith("worktree:")
        )
        return editable(store) if store.digest == digest else []

    def state(self, scope):
        with _history(self.registry, scope) as (row, attempts, now, _, _):
            blocked = _limit(attempts, now)
            history = []
            for a in attempts:
                public = {k: a.get(k) for k in _PUBLIC}
                if a["state"] == "proposing" and a["provider"] in self.providers:
                    public["prompt"] = _prompt(scope, a["id"])
                history.append(public)
        files = []
        if self.providers:
            try:
                failure = _failure(row, scope[1])
                store = row["plan"]["candidate"]
                files = list(self._files(store["revision"], store["sha256"]))
                if failure["rule"] == "count":
                    files.sort(key=lambda file: file != "lib/orders.js")
                if not files:
                    blocked = "This checkout has no reviewed synthetic source to share."
            except ConfigurationError as exc:
                blocked = str(exc)
        return {
            "enabled": bool(self.providers),
            "providers": list(self.providers),
            "files": files,
            "attempts": history,
            "blocked": blocked,
        }

    def dispatch(self, op, data):
        scope = (data.get("id"), data.get("flow"))
        _require(
            type(scope[0]) is str and re.fullmatch("[a-f0-9]{32}", scope[0]) and scope[1] in FLOWS
        )
        fields = {"id", "flow"}
        if op == "repairs":
            _require(set(data) == fields)
        elif op in ("repairpreview", "repairstart"):
            start = op == "repairstart"
            _require(
                set(data)
                == fields | {"provider", "file"} | ({"proof", "launch"} if start else set())
            )
            preview = self.authorize(scope, data, start)
            if not start:
                return preview
        else:
            _require(op in ("repairapply", "repairdiscard", "repairstop"))
            _require(
                set(data)
                == fields
                | {"attempt"}
                | ({"fingerprint", "reviewed"} if op == "repairapply" else set())
            )
            self.review(scope, op, data)
        return self.state(scope)

    def authorize(self, scope, data, start):
        provider, name = data["provider"], data["file"]
        _require(
            provider in self.providers and not self.closed.is_set(),
            "Repair is off for this client.",
        )
        _require(type(name) is str)
        row = self.registry.get(scope[0])
        failure = _failure(row, scope[1])
        stores, _ = restore(self.root, row["plan"])
        source = approved_source(stores["candidate"], name)
        with _history(self.registry, scope) as (current, attempts, now, audit, _):
            _require(current == row, "Comparison changed. Review the scope again.")
            if start:
                _require(
                    type(data["launch"]) is bool
                    and type(data["proof"]) is str
                    and re.fullmatch("[0-9a-f]{64}", data["proof"])
                )
                for a in attempts:
                    if a["proof"] == data["proof"]:
                        _require(
                            (provider, name, data["launch"])
                            == (a["provider"], a["file"], a["launch"])
                        )
                        return
            blocked = _limit(attempts, now)
            _require(not blocked, blocked)
            context = [scope, provider, name, row["plan"], failure, len(attempts)]

            def proof(launch):
                scope_bytes = json.dumps([context, launch], sort_keys=True).encode()
                return hmac.digest(self.key, scope_bytes, "sha256").hex()

            if not start:
                return {
                    "proof": proof(False),
                    "launch_proof": proof(True),
                    "source": source,
                    "failure": failure,
                    "remaining_seconds": _remaining(attempts, now),
                }
            _require(
                secrets.compare_digest(data["proof"], proof(data["launch"])),
                "Review the current repair scope again.",
            )
            key = secrets.token_hex(16)
            deadline = attempts[0]["deadline"] if attempts else now + _SECONDS
            item = {
                "provider": provider,
                "file": name,
                "id": key,
                "proof": data["proof"],
                "launch": data["launch"],
                "launched": False,
                "state": "proposing",
                "created": now,
                "renewed": now,
                "deadline": deadline,
            }
            attempts.append(item)
            audit("repair_authorized", provider)
        threading.Thread(
            target=self._attempt, args=(scope, key, stores, row["plan"]), daemon=True
        ).start()

    def review(self, scope, op, data):
        with _history(self.registry, scope) as (row, attempts, _, audit, read):
            a = _find(attempts, data["attempt"])
            if op == "repairstop":
                if a["state"] in _ACTIVE:
                    a.update(state="stopped", reason=_REVOKED)
                    audit("repair_revoked", a["provider"])
                return
            if op == "repairdiscard":
                _require(a["state"] not in _ACTIVE and a["state"] != "applied")
                a.update(state="discarded", diff=None, content=None, reason=None)
                audit("repair_discarded", a["provider"])
                return
            _require(
                data["reviewed"] is True
                and a.get("fingerprint") == data["fingerprint"]
                and a["provider"] in self.providers
                and not self.closed.is_set()
            )
            if a["state"] == "applied":
                return
            _require(
                a["state"] == "verified"
                and a["content"]
                and not any(x["state"] in _ACTIVE for x in attempts)
            )
            _failure(row, scope[1])
            try:
                stores, _ = restore(self.root, row["plan"])
            except ConfigurationError:
                stores = None
            applied = False
            if stores:
                base = stores["candidate"]
                patch = propose(base, a["file"], a["content"])
                _require(a["fingerprint"] == patch.fingerprint and a["diff"] == patch.diff)
                for stage, flows in (("check", [scope[1]]), ("suite", FLOWS)):
                    child = read(a[stage])
                    _require(
                        child["parent_id"] == scope[0]
                        and _passed(child, flows)
                        and child["plan"]
                        == make_plan(
                            {**stores, "candidate": patch.candidate},
                            DEFAULT_STORE,
                            "repair",
                            flows,
                            [],
                            row["plan"]["runtime"],
                        ),
                        "The verification evidence changed. Compare again.",
                    )
                applied = apply_patch(self.root, base, a["file"], patch)
            a.update(
                state="applied" if applied else "conflict",
                reason=None
                if applied
                else "Save the patch and resolve the differences in a separate copy.",
            )
            audit("repair_" + a["state"], a["provider"])

    @contextmanager
    def _live(self, scope, key):
        with _history(self.registry, scope) as (_, attempts, now, audit, _):
            a = _find(attempts, key)
            if self.closed.is_set() and a["state"] in _ACTIVE:
                a.update(state="stopped", reason=_REVOKED)
                audit("repair_revoked", a["provider"], "policy")
            if a["state"] not in _ACTIVE:
                yield None
                return
            a["renewed"] = now
            yield a, attempts, audit

    def _attempt(self, scope, key, stores, plan):
        try:
            with self._live(scope, key) as live:
                if not live:
                    return
                a, _, _ = live
                launch, provider = a["launch"], a["provider"]
            if launch:
                from .session import launch_session

                @contextmanager
                def permission():
                    with self._live(scope, key) as current:
                        _require(
                            current
                            and current[0]["state"] == "proposing"
                            and not current[0].get("content")
                        )
                        yield

                try:
                    tools = provider == "codex" and find_spec("mcp_types") is not None
                    launch_session(
                        self.root,
                        provider,
                        _prompt(scope, key, tools=tools),
                        proposal=(*scope, key) if tools else None,
                        permission=permission,
                    )
                    message = None
                except ConfigurationError:
                    message = (
                        "Could not open a signed-in terminal. Use this task in your existing chat."
                    )
                with self._live(scope, key) as live:
                    if not live:
                        return
                    a, _, audit = live
                    a.update(launched=message is None, reason=message)
                    audit("launch_failed" if message else "session_opened", provider)
            while True:
                with self._live(scope, key) as live:
                    if not live:
                        return
                    a, _, audit = live
                    if a.get("content"):
                        patch = propose(stores["candidate"], a["file"], a["content"])
                        _require(a["fingerprint"] == patch.fingerprint and a["diff"] == patch.diff)
                        a.update(state="checking", reason=None)
                        audit("repair_checking", provider, "worker")
                        break
                self.closed.wait(0.5)
            self._verify(scope, key, {**stores, "candidate": patch.candidate}, plan)
        except Exception:  # noqa: BLE001 - never expose diagnostics to the viewer
            try:
                with self._live(scope, key) as live:
                    if live:
                        a, _, audit = live
                        a.update(state="stopped", reason=_INTERRUPTED)
                        audit("repair_interrupted", a["provider"], "worker")
            except (RegistryError, ConfigurationError):
                pass  # The parent was purged or the controller lost its lease.

    def _verify(self, scope, key, stores, plan):
        child_id = None

        def cancelled():
            try:
                if child_id and self.registry.cancelled(child_id):
                    return True
                with self._live(scope, key) as live:
                    return not live
            except (ConfigurationError, RegistryError):
                return True

        try:
            runner = self.runner(cancelled)
            _require(runner.diagnose() == plan["runtime"])
        except (ConfigurationError, OSError):
            with self._live(scope, key) as live:
                if live:
                    a, _, audit = live
                    a.update(
                        state="stopped",
                        reason="Checkout runtime unavailable or changed. Run bisim doctor before retrying.",
                    )
                    audit("repair_runtime_unavailable", a["provider"], "worker")
            return
        for stage, flows in (("check", [scope[1]]), ("suite", FLOWS)):
            if cancelled():
                return
            child = make_plan(stores, DEFAULT_STORE, "repair", flows, [], plan["runtime"])
            row, _ = self.registry.register(
                child, "repair-" + key + "-" + stage, scope[0], actor="viewer"
            )
            child_id = row["id"]
            try:
                with self._live(scope, key) as live:
                    if live:
                        a, _, audit = live
                        a[stage] = child_id
                        if stage == "suite":
                            a["state"] = "suite"
                            audit("repair_suite", a["provider"], "worker")
                if not live:
                    self.registry.cancel(child_id, actor="viewer")
                    return
                result = execute(self.registry, child_id, stores, runner, cancelled=cancelled)
            except Exception:
                self.registry.cancel(child_id, actor="viewer")
                raise
            with self._live(scope, key) as live:
                if not live:
                    return
                a, attempts, audit = live
                if not _passed(result, flows):
                    self._failed(a, attempts, result)
                    audit("repair_" + a["state"], a["provider"], "worker")
                    return
                if stage == "suite":
                    a.update(state="verified", reason=None)
                    audit("repair_verified", a["provider"], "worker")

    @staticmethod
    def _failed(a, attempts, row):
        result = public_report(row)["result"] or {}
        diff = result.get("first_difference")
        if row["exit_code"] != 1 or not diff:
            a.update(state="stopped", reason=_INCOMPLETE)
            return
        flow = next(c["flow"] for c in result["cases"] if c["first_difference"])
        violation = {"flow": flow, **diff}
        repeated = any(
            old.get("fingerprint") == a["fingerprint"] and old.get("violation") == violation
            for old in attempts[:-1]
        )
        reason = (
            f"{flow.title()} · {diff['step']} · {diff['field']} · "
            f"expected {diff['expected']}, observed {diff['actual']}"
        )
        if diff["field"] in ("review", "confirmation", "amount"):
            reason += " (USD cents)"
        a.update(state="failed", violation=violation, no_progress=repeated, reason=reason)
